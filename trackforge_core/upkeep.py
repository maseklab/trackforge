"""Repairs of a finished film other than its DTS cores and the start of its sound: an AC-3 for a language without one, tracks that
go away (a commentary, audio description), subtitles, junk in the header, order and names. They work on an unfinished copy; at the
end the whole copy is compared with the film, packet by packet: the picture and every track that was meant to stay must be there
unchanged. Only a header is changed directly in the film, and only when the user wants the film itself to be repaired."""
import os
import shutil
from dataclasses import asdict, dataclass, field, replace

from . import clean, fallback, finish
from .context import ToolError
from .dts.first_frame import same_first_frame
from .dts.merge import _attachments, _chapters, _same_chapters
from .dts.model import BENIGN_STDERR, CHECK_TOL_OTHER, CHECK_TOL_VIDEO, VIDEO_NORMALIZE
from .dts.proof import _ffprobe_full
from .gap import first_packet, last_packet
from .mux import MuxError, temp_folder
from .probe import get_duration, mkvmerge_info, normalize_lang, probe_tracks, safe_float

SHIFT_TOL = 0.0011            # s; the whole track moved by more than the rounding of mkvmerge
SHORT = ("truehd", "mlp")     # more than a thousand packets a second: one hash of the whole track, times only at both ends
CHUNK = 8 * 1024 * 1024


@dataclass
class Upkeep:
    """done: the steps (finish.Finished.done and "drop"). problem: why the copy must not be used (packets, streams, chapters, … or a
    problem of clean.check). changed False = there was nothing to do, no copy was left."""
    done: list = field(default_factory=list)
    changed: bool = False
    problem: str = ""
    detail: str = ""
    warnings: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


# ---------------------------------------------------------------------------------------------------
# The same film?
# ---------------------------------------------------------------------------------------------------
def _real(info):
    return [s for s in info.get("streams", []) if s.get("codec_type") in ("video", "audio", "subtitle") and not (s.get("disposition") or {}).get("attached_pic")]


def _hash(ctx, path, streams, tmp, name, duration):
    """One read of the film. Returns {stream index: file with its packets, or one hash}."""
    seen = os.path.join(tmp, f"{name}_progress.txt")
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", seen, "-copyts", "-i", path]
    out = {}
    for s in streams:
        i, kind = s["index"], s["codec_type"]
        out[i] = os.path.join(tmp, f"{name}_{i}.txt")
        cmd += ["-map", f"0:{i}", "-c", "copy"]
        bsf = VIDEO_NORMALIZE.get(s.get("codec_name")) if kind == "video" else None
        if bsf:
            cmd += ["-bsf:v", bsf]
        cmd += (["-f", "hash", "-hash", "md5"] if s.get("codec_name") in SHORT else ["-f", "framemd5"]) + [out[i]]
    if not streams:
        return out
    rc, _o, err = ctx.run_raw(cmd, tick=ctx.watch_ffmpeg(seen, duration))
    text = err.decode("utf-8", "ignore").strip()
    if rc != 0:
        raise ToolError(rc, text[-400:])
    bad = [x for x in text.splitlines() if x.strip() and not any(b in x for b in BENIGN_STDERR)]
    if bad:
        raise MuxError("read_error", bad[-1][-300:])
    return out


def _packets(path):
    tb = 0.001
    with open(path, encoding="utf-8", errors="ignore") as f:
        for ln in f:
            if ln.startswith("#"):
                if ln.startswith("#tb"):
                    a, b = ln.split(":", 1)[1].strip().split("/")
                    tb = float(a) / float(b)
                continue
            p = ln.split(",")
            if len(p) >= 6:
                yield int(p[2]) * tb, int(p[4]), p[5].strip()


def _differs(a, b, tol, first=None):
    """"" = the same packets at the same times. Reads both lists side by side, a long film does not fit into the memory of a small
    NAS. first: called when only the very first packet differs (mkvmerge copies the header of the picture into it)."""
    x, y, n, moved = _packets(a), _packets(b), 0, {}
    while True:
        p, q = next(x, None), next(y, None)
        if p is None or q is None:
            if p is not q:
                return f"packets {n} != {n + 1}+"
            break
        if p[1:] != q[1:] and not (n == 0 and first and first()):
            return f"packet {n} differs"
        d = q[0] - p[0]
        if abs(d) > tol:
            return f"packet {n}: {p[0]:.3f} s != {q[0]:.3f} s"
        k = round(d * 10000)
        moved[k] = moved.get(k, 0) + 1
        n += 1
    half, seen = n / 2, 0
    for k in sorted(moved):
        seen += moved[k]
        if seen >= half:
            return f"moved by {k / 10:.1f} ms" if abs(k / 10000) > SHIFT_TOL else ""
    return ""


def _same_ends(ctx, a, i, b, k, duration):
    for t, u in ((first_packet(ctx, a, i)[0], first_packet(ctx, b, k)[0]), (last_packet(ctx, a, i, duration), last_packet(ctx, b, k, duration))):
        if (t is None) != (u is None) or t is not None and abs(t - u) > CHECK_TOL_OTHER * 1000:
            return f"{t} ms != {u} ms"
    return ""


def _meta(s):
    tags, disp = {k.lower(): v for k, v in (s.get("tags") or {}).items()}, s.get("disposition") or {}
    return (tags.get("title", ""), *(disp.get(k, 0) for k in ("forced", "comment", "visual_impaired", "hearing_impaired")))


def compare(ctx, film, copy, gone=(), lost_subs=0, pictures=0, names=False, attachments=False):
    """Everything of the film but the audio tracks in gone (FFprobe indexes), lost_subs subtitle tracks and pictures (covers stored as
    video) must be in the copy, unchanged. names: the names may differ; attachments: some may be missing. Returns "" or what is wrong."""
    a, b = _ffprobe_full(ctx, film), _ffprobe_full(ctx, copy)
    old, new = [s for s in _real(a) if s["index"] not in set(gone)], _real(b)
    dur = safe_float((a.get("format") or {}).get("duration"), 0.0)
    tmp = temp_folder(ctx, "tf_same_")
    try:
        with ctx.span(0.0, 0.5):
            h = _hash(ctx, film, old, tmp, "a", dur)
        with ctx.span(0.5, 1.0):
            g = _hash(ctx, copy, new, tmp, "b", dur)
        free, missing = list(new), {"video": [], "audio": [], "subtitle": []}
        for s in old:
            i, why = s["index"], "no such track"
            for n in [x for x in free if (x["codec_type"], x.get("codec_name")) == (s["codec_type"], s.get("codec_name"))]:
                k = n["index"]
                if s.get("codec_name") in SHORT:
                    with open(h[i], encoding="utf-8") as f1, open(g[k], encoding="utf-8") as f2:
                        w = "" if f1.read() == f2.read() else "content differs"
                    w = w or _same_ends(ctx, film, i, copy, k, dur)
                else:
                    video = s["codec_type"] == "video"
                    w = _differs(h[i], g[k], CHECK_TOL_VIDEO if video else CHECK_TOL_OTHER, (lambda: same_first_frame(ctx, film, i, copy, k)) if video else None)  # noqa: B023
                if not w and not names and _meta(s) != _meta(n):
                    w = "name or flags differ"
                if not w and normalize_lang((s.get("tags") or {}).get("language", "und")) != normalize_lang((n.get("tags") or {}).get("language", "und")):
                    w = "language differs"
                if not w:
                    free.remove(n)
                    why = ""
                    break
                why = w
            if why:
                missing[s["codec_type"]].append(f"[{i}] {s.get('codec_name')}: {why}")
        if len(missing["video"]) > pictures or missing["audio"] or len(missing["subtitle"]) > lost_subs:
            return "; ".join(missing["video"] + missing["audio"] + missing["subtitle"])
        if not _same_chapters(_chapters(a), _chapters(b)):
            return "chapters"
        if not attachments and _attachments(mkvmerge_info(ctx, film)) != _attachments(mkvmerge_info(ctx, copy)):
            return "attachments"
        return ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------
# The repairs
# ---------------------------------------------------------------------------------------------------
def copy_file(ctx, src, dst):
    """A plain copy with progress; nothing is left behind when it is stopped."""
    if os.path.exists(dst) and os.path.samefile(src, dst):    # opening it for writing would empty the film
        raise OSError(f"a film cannot be copied over itself: {src}")
    size, done = os.path.getsize(src), 0
    ctx.emit("work.copy", path=src)
    try:
        with open(src, "rb") as a, open(dst, "wb") as b:
            while True:
                ctx.check()
                x = a.read(CHUNK)
                if not x:
                    break
                b.write(x)
                done += len(x)
                ctx.progress(min(0.99, done / max(1, size)))
    except BaseException:
        try:
            os.remove(dst)
        except OSError:
            pass
        raise


def drop_audio(ctx, film, copy, idx, started=False, gone=()):
    """Removes audio tracks (FFprobe indexes in the film). started: copy already exists and lacks only the tracks in gone."""
    was = [a["idx"] for a in probe_tracks(ctx, film, estimate=False)["audio"]]
    left = [i for i in was if i not in set(gone)]
    now = probe_tracks(ctx, copy if started else film, estimate=False)["audio"]
    if len(now) != len(left if started else was) or not set(idx) <= set(was) or not set(was) - set(gone) - set(idx):
        raise MuxError("track_map", f"{len(now)} / {len(left)}")
    ids = [a["mkv_id"] for i, a in zip(left if started else was, now) if i in set(idx)]
    if started:
        clean.drop_tracks(ctx, copy, audio=ids, tag="drop")
    else:
        finish.make_copy(ctx, film, copy, drop_audio=ids)


def header_only(kinds, found):
    """Can the repair be done by writing into the header alone? found: look.look of the film."""
    return not set(kinds) - {"clean", "style", "mark"} and not (found.get("clean") or {}).get("pictures") and not (found.get("style") or {}).get("order")


def run(ctx, film, copy, opt, dropped=(), gone=(), started=False, changed_subs=0):
    """opt: finish.Finish with the wanted steps. copy == film: only for header_only repairs. started: copy already holds the film (its
    cores, dubs, start of sound or tracks were repaired; gone = tracks of the film that are not the same in it any more, changed_subs =
    how many subtitle tracks have got more captions). Returns Upkeep."""
    r = Upkeep()
    dur, direct = get_duration(ctx, film), copy == film
    if dropped:
        r.done.append({"step": "drop", "status": "changed", "tracks": list(dropped)})
    r.changed = started
    with ctx.span(0.0, 0.6):
        if not started and not direct:
            specs = finish.specs_of(ctx, film, opt)
            with ctx.span(0.0, 0.6):
                if specs:                                 # the first step that writes the film makes the copy
                    fallback.add_tracks(ctx, film, specs, copy)
                    r.done.append({"step": "fallback", "status": "changed", "added": [{"lang": s.track["lang_raw"], "source": s.track.get("codec", ""), "codec": s.codec,
                                                                                       "rate": s.bitrate} for s in specs]})
                    r.changed = True
                else:
                    copy_file(ctx, film, copy)
            opt = replace(opt, fallback="", ac3=None)
        with ctx.span(0.0 if started or direct else 0.6, 1.0):
            f = finish.run(ctx, copy, opt, expected_duration=dur)
    r.done += f.done
    r.changed = r.changed or f.changed
    r.problem, r.detail, r.warnings = f.problem, f.detail, f.warnings
    if r.problem in ("no_video", "no_audio") and (direct or clean.check(ctx, film).problem == r.problem):
        r.problem = r.detail = ""                         # the film was like that before
    failed = next((d for d in f.done if d["status"] == "failed"), None)
    if failed and not r.problem:
        r.problem, r.detail = "step_" + failed["step"], failed.get("detail") or failed.get("reason") or ""
    if direct or r.problem or not r.changed:
        return r
    steps = {d["step"]: d for d in r.done if d["status"] == "changed"}
    remuxed = started or set(steps) & {"fallback", "forced", "text", "ass", "empty", "dedup"} or steps.get("clean", {}).get("pictures") or steps.get("style", {}).get("reordered")
    if remuxed:
        ctx.emit("upkeep.check", path=film)
        with ctx.span(0.6, 1.0):
            wrong = compare(ctx, film, copy, gone=set(gone) | set(dropped), lost_subs=changed_subs + sum(steps.get(k, {}).get("removed", 0) for k in ("text", "ass", "empty", "dedup")),
                            pictures=steps.get("clean", {}).get("pictures", 0), names=bool({"style", "forced", "mark"} & set(steps)), attachments=bool({"clean", "ass"} & set(steps)))
        if wrong:
            r.problem, r.detail = "packets", wrong
    return r
