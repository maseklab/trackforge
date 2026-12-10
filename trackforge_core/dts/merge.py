"""DTS cores – merge: mkvmerge without the proven core track(s), full check of the result, new file or in place.
A file with several pairs where only some pass the proof is merged partly: the other cores stay (MergeResult.skipped).
A pair whose core has the same sound at another time is judged by the witness (witness.py); its proposal is carried out
only when confirmed (accept_witness), otherwise the whole file waits for the confirmation and nothing is written."""
import json
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import asdict

from ..context import Cancelled, ToolError
from ..probe import safe_float
from .model import CHECK_TOL_OTHER, CHECK_TOL_VIDEO, EDGE_MAX, IGNORED_FORMAT_TAGS, VIDEO_NORMALIZE, DtsError, MergeResult
from .proof import _ffprobe_full, ffmpeg_has_bsf, hash_streams, prove
from .scan import scan, scan_file
from .witness import accepted, assess, proposal_of


def _mkvmerge_json(ctx, path):
    rc, out, err = ctx.run_raw([ctx.tools.mkvmerge, "-J", path], timeout=300)
    if rc not in (0, 1):
        raise ToolError(rc, err.decode("utf-8", "ignore"))
    t = out.decode("utf-8", "ignore")
    return json.loads(t[t.find("{"):t.rfind("}") + 1])


def _same_packets(a, b, tol, shift_tol=0.0011, expect=0.0):
    """Same frames (size + MD5) in the same order; times may differ only by rounding (mkvmerge re-times audio
    frames to whole milliseconds), never by a shift of the whole stream. expect = the confirmed shift of the stream
    (seconds, mkvmerge --sync); with a negative one mkvmerge leaves out the frames that would start before 0."""
    if expect and len(b) < len(a):
        k = len(a) - len(b)
        if any(x[0] + expect > 0.0015 for x in a[:k]):
            return False, f"frames {len(a)} != {len(b)}"
        a = a[k:]
    if len(a) != len(b):
        return False, f"frames {len(a)} != {len(b)}"
    deltas = []
    for k, (x, y) in enumerate(zip(a, b)):
        if x[1] != y[1] or x[2] != y[2]:
            return False, f"frame {k} differs"
        d = y[0] - x[0] - expect
        if abs(d) > tol:
            return False, f"frame {k} time {x[0]:.3f} != {y[0]:.3f}"
        deltas.append(d)
    if deltas:
        deltas.sort()
        med = deltas[len(deltas) // 2]
        if abs(med) > shift_tol:
            return False, f"whole stream shifted by {med * 1000:.1f} ms"
    return True, ""


def _stream_meta(s):
    tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
    disp = s.get("disposition") or {}
    return {"type": s.get("codec_type"), "codec": s.get("codec_name"), "lang": tags.get("language", ""),
            "title": tags.get("title", ""), "default": disp.get("default", 0), "forced": disp.get("forced", 0),
            "comment": disp.get("comment", 0), "visual_impaired": disp.get("visual_impaired", 0),
            "hearing_impaired": disp.get("hearing_impaired", 0)}


def _format_tags(d):
    return {k: v for k, v in ((d.get("format") or {}).get("tags") or {}).items() if k.lower() not in IGNORED_FORMAT_TAGS}


def _chapters(d):
    """Chapter UID, start and title. The end of the last chapter is left out: without ChapterTimeEnd FFmpeg derives it
    from the file duration, which moves by a millisecond when mkvmerge re-times the audio."""
    return [(c.get("id"), round(safe_float(c.get("start_time")), 3), (c.get("tags") or {}).get("title", ""))
            for c in d.get("chapters", [])]


def _attachments(j):
    return sorted((a.get("file_name"), a.get("size"), a.get("content_type")) for a in j.get("attachments", []))


def output_path(path, suffix=".dts_slouceno"):
    stem, ext = os.path.splitext(path)
    return stem + suffix + (ext or ".mkv")


def merge_file(ctx, path, in_place=False, suffix=".dts_slouceno", edge_max=EDGE_MAX, pairs=None, accept_witness=False):
    """Proof → (witness) → mkvmerge without the separate core(s) → full check → new file or replaced original.
    accept_witness: False = a proposal of the witness only waits (status "waiting", nothing written), True = carry out
    every proposal, a list of proposals = only these (what the user confirmed). Returns MergeResult (never raises
    except Cancelled)."""
    t0 = time.time()
    res = MergeResult(path=path, in_place=in_place)
    tmpdir = None
    tmp_mkv = None
    try:
        st = os.stat(path)
        res.size_before = st.st_size
        ctx.emit("dts.merge.start", path=path)
        if pairs is None:
            fs = scan_file(ctx, path)
            if fs.error:
                raise DtsError("probe_failed", fs.error)
            pairs = fs.pairs
        if not pairs:
            res.status, res.reason = "nothing", "no_pairs"
            return res
        res.pairs = [asdict(p) for p in pairs]
        if not ffmpeg_has_bsf(ctx, "dca_core"):
            raise DtsError("ffmpeg_without_dca_core")
        out_final = path if in_place else output_path(path, suffix)
        if not in_place and os.path.exists(out_final):
            raise DtsError("output_exists", out_final)
        folder = os.path.dirname(os.path.abspath(path))
        need = st.st_size - sum(p.saving for p in pairs) + 64 * 1024 * 1024
        free = shutil.disk_usage(folder).free
        if free < need:
            raise DtsError("no_space", f"free {free} < need {need}")

        tmpdir = tempfile.mkdtemp(prefix="tf_dts_", dir=ctx.temp_dir if ctx.temp_dir and os.path.isdir(ctx.temp_dir) else None)
        info = _ffprobe_full(ctx, path)
        streams = info.get("streams", [])

        # 1) proof + hashes of the original, one read; only the proven pairs are merged, the others stay as they are
        ctx.emit("dts.merge.phase", path=path, phase="proof")
        proofs, h_orig, _ = prove(ctx, path, pairs, edge_max=edge_max, streams=streams, tmpdir=tmpdir)
        res.proof = proofs
        duration = safe_float((info.get("format") or {}).get("duration"), 0.0)
        good, shifts = [], {}
        for n, (p, cmpr) in enumerate(zip(pairs, proofs)):
            if cmpr["ok"]:
                good.append(p)
                continue
            w = None
            if cmpr.get("verdict") in ("core_shifted", "core_segments"):
                # 1b) the same sound at another time: which track is out of sync – the witness
                ctx.emit("dts.merge.phase", path=path, phase="witness")
                w = assess(ctx, path, streams, duration, p, cmpr, h_orig.get(f"hdcore{n}"), h_orig.get(f"s{p.core.idx}"),
                           pairs=pairs)
                res.witness.append(w)
            prop = proposal_of(w)
            if prop and accepted(prop, accept_witness):
                good.append(p)
                res.applied.append(prop)
                if prop["action"] == "shift_hd":
                    shifts[p.hd.idx] = prop["sync_ms"]
                continue
            if prop:
                res.proposals.append(prop)
            res.skipped.append({"hd": p.hd.idx, "core": p.core.idx, "lang": p.core.lang,
                                "reason": "needs_confirmation" if prop else cmpr.get("verdict") or "core_differs",
                                "shift_ms": cmpr.get("shift_ms"), "segments": cmpr.get("segments") or [],
                                "witness_reason": (w or {}).get("reason")})
        if res.proposals:
            # nothing is written until the proposal is confirmed; then the whole file is done in one go
            res.status, res.reason = "waiting", "needs_confirmation"
            ctx.emit("dts.merge.waiting", path=path, proposals=len(res.proposals))
            return res
        if not good:
            codes = {s["reason"] for s in res.skipped}
            code = codes.pop() if len(codes) == 1 else "core_differs"
            raise DtsError(code, json.dumps([c for c in proofs if not c["ok"]]))
        if res.skipped or res.applied:
            need = st.st_size - sum(p.saving for p in good) + 64 * 1024 * 1024
            free = shutil.disk_usage(folder).free
            if free < need:
                raise DtsError("no_space", f"free {free} < need {need}")
            if res.skipped:
                ctx.emit("dts.merge.partial", path=path, merged=len(good), skipped=len(res.skipped))
        pairs = good
        core_idx = [p.core.idx for p in pairs]

        # 2) mkvmerge without the core tracks
        j = _mkvmerge_json(ctx, path)
        a_ids = [t["id"] for t in j.get("tracks", []) if t["type"] == "audio"]
        a_idx = [s["index"] for s in streams if s.get("codec_type") == "audio"]
        if len(a_ids) != len(a_idx):
            raise DtsError("track_map_failed", f"mkvmerge {len(a_ids)} audio, ffprobe {len(a_idx)}")
        id_of = dict(zip(a_idx, a_ids))
        tmp_mkv = os.path.join(folder, f"_dts_tmp_{uuid.uuid4().hex[:8]}.mkv")
        cmd = [ctx.tools.mkvmerge, "-o", tmp_mkv, "--audio-tracks", "!" + ",".join(str(id_of[i]) for i in core_idx)]
        for p in pairs:
            if p.core.default and not p.hd.default:
                cmd += ["--default-track-flag", f"{id_of[p.hd.idx]}:1"]
                res.default_moved.append(p.hd.idx)
        for hd_idx, ms in shifts.items():
            cmd += ["--sync", f"{id_of[hd_idx]}:{ms}"]
        cmd.append(path)
        ctx.emit("dts.merge.phase", path=path, phase="mux")
        ctx.run(cmd)
        if not os.path.exists(tmp_mkv) or os.path.getsize(tmp_mkv) < 10240:
            raise DtsError("mux_failed", "mkvmerge did not write the output")

        # 3) check of the new file, one read
        ctx.emit("dts.merge.phase", path=path, phase="check")
        info2 = _ffprobe_full(ctx, tmp_mkv)
        streams2 = info2.get("streams", [])
        kept = [s for s in streams if s["index"] not in core_idx and s.get("codec_type") in ("video", "audio", "subtitle", "attachment")]
        kept_real = [s for s in kept if s.get("codec_type") != "attachment"]
        new_real = [s for s in streams2 if s.get("codec_type") in ("video", "audio", "subtitle")]
        if len(kept_real) != len(new_real):
            raise DtsError("check_streams", f"{len(kept_real)} != {len(new_real)}")
        specs2 = []
        pairs_map = []
        for s_old, s_new in zip(kept_real, new_real):
            if (s_old.get("codec_type"), s_old.get("codec_name")) != (s_new.get("codec_type"), s_new.get("codec_name")):
                raise DtsError("check_streams", f"stream {s_old['index']} → {s_new['index']}: codec")
            if (s_new.get("disposition") or {}).get("attached_pic"):
                continue
            bsf = VIDEO_NORMALIZE.get(s_new.get("codec_name")) if s_new.get("codec_type") == "video" else None
            specs2.append((f"s{s_new['index']}", s_new["index"], s_new.get("codec_type"), bsf))
            pairs_map.append((s_old["index"], s_new["index"]))
        h_new, err2 = hash_streams(ctx, tmp_mkv, specs2, tmpdir)
        if err2:
            raise DtsError("read_error_output", err2[-300:])
        problems = []
        types = {s["index"]: s.get("codec_type") for s in streams}
        for old_i, new_i in pairs_map:
            tol = CHECK_TOL_VIDEO if types.get(old_i) == "video" else CHECK_TOL_OTHER
            same, why = _same_packets(h_orig[f"s{old_i}"], h_new[f"s{new_i}"], tol, expect=shifts.get(old_i, 0) / 1000.0)
            if not same:
                problems.append(f"stream {old_i}: {why}")
        if problems:
            raise DtsError("check_packets", "; ".join(problems))
        for s_old, s_new in zip(kept_real, new_real):
            m_old, m_new = _stream_meta(s_old), _stream_meta(s_new)
            if s_old["index"] in res.default_moved:
                m_old["default"] = 1
            if m_old != m_new:
                raise DtsError("check_meta", f"stream {s_old['index']}: {m_old} != {m_new}")
        if _chapters(info) != _chapters(info2):
            raise DtsError("check_chapters")
        if _format_tags(info) != _format_tags(info2):
            raise DtsError("check_tags", f"{_format_tags(info)} != {_format_tags(info2)}")
        j2 = _mkvmerge_json(ctx, tmp_mkv)
        if _attachments(j) != _attachments(j2):
            raise DtsError("check_attachments")

        # 4) the original must not have changed meanwhile
        st2 = os.stat(path)
        if (st2.st_size, st2.st_mtime) != (st.st_size, st.st_mtime):
            raise DtsError("source_changed")
        ctx.check()

        # 5) place the result
        os.replace(tmp_mkv, out_final)
        tmp_mkv = None
        res.out_path = out_final
        res.size_after = os.path.getsize(out_final)
        res.saved = res.size_before - res.size_after
        res.status = "merged"
        return res
    except Cancelled:
        res.status, res.reason = "cancelled", "cancelled"
        raise
    except DtsError as e:
        res.status = "refused" if e.code not in ("mux_failed", "no_space", "ffmpeg_without_dca_core", "track_map_failed") else "error"
        res.reason, res.detail = e.code, e.detail
        return res
    except ToolError as e:
        res.status, res.reason, res.detail = "error", "tool_failed", str(e)[-500:]
        return res
    except OSError as e:
        res.status, res.reason, res.detail = "error", "os_error", str(e)
        return res
    finally:
        res.seconds = time.time() - t0
        if tmp_mkv and os.path.exists(tmp_mkv):
            try:
                os.remove(tmp_mkv)
            except OSError:
                pass
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        ctx.emit("dts.merge.done", path=path, status=res.status, reason=res.reason, saved=res.saved, out=res.out_path,
                 seconds=round(res.seconds, 1))


def merge(ctx, targets, in_place=False, recursive=True, suffix=".dts_slouceno", workers=4, accept_witness=False):
    """Analysis + merge of every file with a pair. accept_witness as in merge_file (True = the command line
    --accept-witness). Returns {"results": [MergeResult], "totals": {...}}."""
    rep = scan(ctx, targets, recursive=recursive, workers=workers)
    todo = [f for f in rep["files"] if f.pairs and not f.error]
    results = []
    for n, f in enumerate(todo, 1):
        ctx.check()
        ctx.emit("dts.merge.file", i=n, n=len(todo), path=f.path)
        results.append(merge_file(ctx, f.path, in_place=in_place, suffix=suffix, pairs=f.pairs, accept_witness=accept_witness))
    tot = {"files": len(todo), "merged": sum(1 for r in results if r.status == "merged"),
           "partial": sum(1 for r in results if r.status == "merged" and r.skipped),
           "waiting": sum(1 for r in results if r.status == "waiting"),
           "refused": sum(1 for r in results if r.status == "refused"), "errors": sum(1 for r in results if r.status == "error"),
           "saved": sum(r.saved for r in results if r.status == "merged")}
    return {"scan": rep, "results": results, "totals": tot}
