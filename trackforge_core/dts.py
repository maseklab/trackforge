"""DTS core as a separate track next to DTS-HD: analysis, proof and lossless removal ("merge").

DTS-HD MA / HRA carries the DTS core inside (core + extension, backward compatible). HandBrake and MakeMKV can
also write the core as a track of its own, so the core is in the file twice. Merging = removing that copy:
  1. analysis   – headers only (fast, in parallel): pairs, sizes, savings (exactly from mkvmerge statistics,
                  otherwise estimated from the core bit rate), agreement of frame counts;
  2. proof      – one full read: every frame of the separate core must be bit-identical to the core inside DTS-HD
                  (FFmpeg bitstream filter dca_core), in the same order and time (±1.5 ms); the separate core may
                  be shorter; at most `edge_max` extra frames only at the very start or end are tolerated;
  3. merge      – mkvmerge without the core track(s), everything else unchanged; Default moves to DTS-HD when the
                  core was the default track;
  4. check      – the new file is read in full: every kept stream frame by frame equal to the original (video after
                  removing parameter sets mkvmerge may insert), chapters, attachments, global tags, names, flags;
  5. place      – a new file next to the original, or (in_place) the original is replaced only after a passed check.
Pairing is the rule of HB Cluster (find_redundant_dts_core_indices): same language, 5.1 core to 5.1 and 7.1
DTS-HD, a stereo DTS (commentary) never to 5.1 / 7.1, every DTS-HD at most one core.
"""
import csv
import json
import os
import shutil
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from .context import Cancelled, ToolError
from .probe import normalize_lang, safe_float

CORE_PROFILES = ("DTS", "DTS-ES", "DTS 96/24")
EDGE_MAX = 2                 # extra core frames tolerated at the very start / end (2 × 10.7 ms)
PTS_TOL = 0.0015             # MKV timestamps are rounded to 1 ms (proof inside one file)
CHECK_TOL_VIDEO = 0.0015     # check of the result: video keeps its timestamps
CHECK_TOL_OTHER = 0.0055     # audio / subtitles: mkvmerge re-times frames to whole ms (observed up to 2 ms)
MEDIA_EXT = (".mkv",)

# Parameter sets / access unit delimiters that mkvmerge may add or move (8.5 point 10). SEI stays compared.
VIDEO_NORMALIZE = {
    "hevc": "filter_units=remove_types=32|33|34|35",
    "h264": "filter_units=remove_types=7|8|9",
    "av1": "filter_units=remove_types=1|2",
}
BENIGN_STDERR = ("non monotonically increasing dts", "Non-monotonous DTS", "non monotonically increasing pts")
IGNORED_FORMAT_TAGS = {"encoder", "creation_time", "duration", "_statistics_writing_app", "_statistics_writing_date_utc"}


class DtsError(Exception):
    """Merge of one file refused or failed; .code is the reason code, .detail more information."""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


# ---------------------------------------------------------------------------------------------------
# Analysis (headers only)
# ---------------------------------------------------------------------------------------------------
@dataclass
class DtsTrack:
    idx: int
    lang: str
    channels: int
    profile: str
    bit_rate: int = 0
    frames: int = None
    bytes: int = None
    default: bool = False
    title: str = ""


@dataclass
class DtsPair:
    hd: DtsTrack
    core: DtsTrack
    saving: int = 0
    saving_estimated: bool = False
    frames_equal: bool = None        # None = unknown (no mkvmerge statistics)
    frames_diff: int = None          # core frames − DTS-HD frames


@dataclass
class FileScan:
    path: str
    size: int = 0
    duration: float = 0.0
    pairs: list = field(default_factory=list)
    truehd_ac3: list = field(default_factory=list)   # info only: [(truehd idx, ac3 idx, ac3 bytes, estimated)]
    error: str = None

    @property
    def saving(self):
        return sum(p.saving for p in self.pairs)

    def to_dict(self):
        d = asdict(self)
        d["saving"] = self.saving
        return d


def dts_kind(stream):
    """"hd" for DTS-HD MA / HRA / DTS:X (they carry a core), "core" for a core-only DTS track, else None."""
    if stream.get("codec_type") != "audio" or stream.get("codec_name") != "dts":
        return None
    prof = stream.get("profile") or ""
    if "Express" in prof:
        return None
    if "HD" in prof or "DTS:X" in prof:
        return "hd"
    if prof in CORE_PROFILES:
        return "core"
    return None


def channels_compatible(c_core, c_hd):
    """HB Cluster: 5.1 core goes with 5.1 and 7.1 DTS-HD; stereo DTS never with 5.1/7.1; unknown (0) goes."""
    return c_core == 0 or c_hd == 0 or c_core == c_hd or (c_core >= 5 and c_hd >= 5)


def _tag(stream, name):
    tags = {k.upper(): v for k, v in (stream.get("tags") or {}).items()}
    for k, v in tags.items():
        if k == name or k.startswith(name + "-"):
            return v
    return None


def _track(stream):
    tags = {k.lower(): v for k, v in (stream.get("tags") or {}).items()}
    frames = _tag(stream, "NUMBER_OF_FRAMES")
    nbytes = _tag(stream, "NUMBER_OF_BYTES")
    return DtsTrack(idx=stream["index"], lang=normalize_lang(tags.get("language", "und")),
                    channels=int(stream.get("channels") or 0), profile=stream.get("profile") or "",
                    bit_rate=int(safe_float(stream.get("bit_rate"), 0)),
                    frames=int(safe_float(frames, 0)) if frames else None,
                    bytes=int(safe_float(nbytes, 0)) if nbytes else None,
                    default=(stream.get("disposition") or {}).get("default", 0) == 1,
                    title=tags.get("title", ""))


def find_pairs(streams, duration=0.0):
    """Pairs DTS-HD ↔ its separate core from ffprobe streams. Returns (pairs, truehd_ac3 info)."""
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    hds = [_track(s) for s in audio if dts_kind(s) == "hd"]
    cores = [_track(s) for s in audio if dts_kind(s) == "core"]
    used = set()
    pairs = []
    for c in cores:
        cands = [h for h in hds if h.idx not in used and h.lang == c.lang and channels_compatible(c.channels, h.channels)]
        if not cands:
            continue

        def key(h):
            adj = 0 if h.idx == c.idx - 1 else (1 if h.idx == c.idx + 1 else 2)
            feq = 0 if (h.frames is not None and h.frames == c.frames) else 1
            return (adj, feq, abs(h.idx - c.idx))
        h = sorted(cands, key=key)[0]
        used.add(h.idx)
        if c.bytes:
            saving, est = c.bytes, False
        else:
            saving, est = int(c.bit_rate * duration / 8), True
        if h.frames is not None and c.frames is not None:
            feq, fdiff = h.frames == c.frames, c.frames - h.frames
        else:
            feq, fdiff = None, None
        pairs.append(DtsPair(hd=h, core=c, saving=saving, saving_estimated=est, frames_equal=feq, frames_diff=fdiff))

    info = []
    truehd = [s for s in audio if s.get("codec_name") in ("truehd", "mlp")]
    ac3 = [s for s in audio if s.get("codec_name") == "ac3"]
    used_ac3 = set()
    for t in truehd:
        lang = normalize_lang((t.get("tags") or {}).get("language", "und"))
        for a in ac3:
            if a["index"] in used_ac3:
                continue
            if normalize_lang((a.get("tags") or {}).get("language", "und")) != lang:
                continue
            nb = _tag(a, "NUMBER_OF_BYTES")
            size = int(safe_float(nb, 0)) if nb else int(safe_float(a.get("bit_rate"), 0) * duration / 8)
            info.append({"truehd": t["index"], "ac3": a["index"], "lang": lang, "ac3_bytes": size, "estimated": not nb})
            used_ac3.add(a["index"])
            break
    return pairs, info


def scan_file(ctx, path):
    """Headers of one file → FileScan (pairs, savings). Never raises except Cancelled."""
    fs = FileScan(path=path)
    try:
        fs.size = os.path.getsize(path)
        cmd = [ctx.tools.ffprobe, "-v", "error", "-show_entries",
               "format=duration,size:stream=index,codec_type,codec_name,profile,channels,bit_rate:stream_tags:stream_disposition=default",
               "-of", "json", path]
        rc, out, err = ctx.run_raw(cmd, timeout=120)
        if rc != 0:
            fs.error = (err.decode("utf-8", "ignore").strip() or f"ffprobe {rc}")[-300:]
            return fs
        d = json.loads(out.decode("utf-8", "ignore") or "{}")
        fs.duration = safe_float(d.get("format", {}).get("duration"), 0.0)
        fs.pairs, fs.truehd_ac3 = find_pairs(d.get("streams", []), fs.duration)
    except Cancelled:
        raise
    except Exception as e:
        fs.error = str(e)[-300:]
    return fs


def list_media(targets, recursive=True):
    """MKV files of the given files / folders (sorted, without TrackForge temporary files)."""
    out = []
    for t in targets:
        if os.path.isfile(t):
            out.append(t)
            continue
        if not os.path.isdir(t):
            continue
        if recursive:
            for root, dirs, files in os.walk(t):
                dirs.sort()
                for f in sorted(files):
                    if f.lower().endswith(MEDIA_EXT) and not f.startswith("_dts_tmp_"):
                        out.append(os.path.join(root, f))
        else:
            for f in sorted(os.listdir(t)):
                p = os.path.join(t, f)
                if os.path.isfile(p) and f.lower().endswith(MEDIA_EXT) and not f.startswith("_dts_tmp_"):
                    out.append(p)
    return out


def _group_of(path, roots):
    for r in roots:
        if os.path.isdir(r):
            rel = os.path.relpath(path, r)
            if not rel.startswith(".."):
                parts = rel.split(os.sep)
                return os.path.join(os.path.basename(os.path.normpath(r)), parts[0]) if len(parts) > 1 else os.path.basename(os.path.normpath(r))
    return os.path.dirname(path)


def summarize(files, roots=()):
    tot = {"files": len(files), "bytes": sum(f.size for f in files), "errors": sum(1 for f in files if f.error),
           "files_with_pairs": 0, "pairs": 0, "bytes_with_pairs": 0, "saving": 0, "saving_estimated_files": 0,
           "frames_mismatch_pairs": 0, "frames_unknown_pairs": 0, "truehd_ac3_files": 0, "truehd_ac3_bytes": 0}
    groups = {}
    for f in files:
        if f.truehd_ac3:
            tot["truehd_ac3_files"] += 1
            tot["truehd_ac3_bytes"] += sum(x["ac3_bytes"] for x in f.truehd_ac3)
        if not f.pairs:
            continue
        tot["files_with_pairs"] += 1
        tot["pairs"] += len(f.pairs)
        tot["bytes_with_pairs"] += f.size
        tot["saving"] += f.saving
        tot["saving_estimated_files"] += 1 if any(p.saving_estimated for p in f.pairs) else 0
        tot["frames_mismatch_pairs"] += sum(1 for p in f.pairs if p.frames_equal is False)
        tot["frames_unknown_pairs"] += sum(1 for p in f.pairs if p.frames_equal is None)
        g = groups.setdefault(_group_of(f.path, roots), {"files": 0, "bytes": 0, "saving": 0})
        g["files"] += 1
        g["bytes"] += f.size
        g["saving"] += f.saving
    tot["groups"] = dict(sorted(groups.items(), key=lambda kv: -kv[1]["saving"]))
    return tot


def scan(ctx, targets, recursive=True, workers=4):
    """Analysis of files / folders. Returns {"files": [FileScan], "totals": {...}, "seconds": t}.
    Emits dts.scan.file per file (i, n, path, pairs, saving) and progress."""
    t0 = time.time()
    files = list_media(targets, recursive)
    ctx.emit("dts.scan.start", files=len(files))
    results = [None] * len(files)
    done = [0]

    def _one(i):
        if ctx.cancelled():
            return i, None
        return i, scan_file(ctx, files[i])

    n_workers = max(1, min(int(workers or 4), 16))
    with ThreadPoolExecutor(max_workers=n_workers) as ex:
        for i, fs in ex.map(_one, range(len(files))):
            if fs is None or ctx.cancelled():
                raise Cancelled()
            results[i] = fs
            done[0] += 1
            ctx.emit("dts.scan.file", i=done[0], n=len(files), path=fs.path, pairs=len(fs.pairs), saving=fs.saving,
                     error=fs.error)
            ctx.progress(done[0] / max(1, len(files)))
    totals = summarize(results, [t for t in targets if os.path.isdir(t)])
    ctx.emit("dts.scan.done", **{k: v for k, v in totals.items() if k != "groups"})
    return {"files": results, "totals": totals, "seconds": time.time() - t0}


# ---------------------------------------------------------------------------------------------------
# Proof and check (full read)
# ---------------------------------------------------------------------------------------------------
def ffmpeg_has_bsf(ctx, name):
    try:
        out = ctx.run([ctx.tools.ffmpeg, "-hide_banner", "-bsfs"])
    except Cancelled:
        raise
    except Exception:
        return False
    return any(line.strip() == name for line in out.splitlines())


def _parse_framemd5(path):
    """[(pts_seconds, size, md5)] from a framemd5 file."""
    tb = 1.0 / 1000
    out = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("#"):
                if line.startswith("#tb"):
                    num, den = line.split(":", 1)[1].strip().split("/")
                    tb = float(num) / float(den)
                continue
            parts = [x.strip() for x in line.split(",")]
            if len(parts) < 6:
                continue
            try:
                out.append((int(parts[2]) * tb, int(parts[4]), parts[5]))
            except ValueError:
                continue
    return out


def hash_streams(ctx, path, specs, tmpdir):
    """One read of the file: framemd5 of the given streams. specs: [(key, stream index, media type, bsf or None)].
    Returns ({key: [(pts, size, md5)]}, stderr text). FFmpeg errors (exit code) raise ToolError."""
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-i", path]
    files = {}
    for key, idx, mtype, bsf in specs:
        fn = os.path.join(tmpdir, f"h_{key}.txt")
        files[key] = fn
        cmd += ["-map", f"0:{idx}", "-c", "copy"]
        if bsf:
            cmd += [f"-bsf:{mtype[0]}", bsf]
        cmd += ["-f", "framemd5", "-y", fn]
    rc, _out, err = ctx.run_raw(cmd)
    err_t = err.decode("utf-8", "ignore").strip()
    if rc != 0:
        raise ToolError(rc, err_t)
    # Muxer remarks about timestamps of the hash output are not read errors of the file
    serious = [ln for ln in err_t.splitlines() if ln.strip() and not any(b in ln for b in BENIGN_STDERR)]
    return {k: _parse_framemd5(fn) for k, fn in files.items()}, "\n".join(serious)


def compare_core(hd_core, core, edge_max=EDGE_MAX, tol=PTS_TOL):
    """Is every frame of the separate core inside the core of DTS-HD (same bits, same time)?
    Returns dict: ok, matched, mismatched, core_frames, hd_frames, lead_extra, trail_extra, interior_missing, hd_extra."""
    i = 0
    matched = mismatched = 0
    missing = []
    for j, (cp, csz, ch) in enumerate(core):
        while i < len(hd_core) and hd_core[i][0] < cp - tol:
            i += 1
        if i < len(hd_core) and abs(hd_core[i][0] - cp) <= tol:
            if hd_core[i][1] == csz and hd_core[i][2] == ch:
                matched += 1
            else:
                mismatched += 1
            i += 1
        else:
            missing.append(j)
    lead = 0
    while lead < len(missing) and missing[lead] == lead:
        lead += 1
    trail = 0
    while trail < len(missing) - lead and missing[len(missing) - 1 - trail] == len(core) - 1 - trail:
        trail += 1
    interior = len(missing) - lead - trail
    ok = matched > 0 and mismatched == 0 and interior == 0 and (lead + trail) <= edge_max
    return {"ok": ok, "matched": matched, "mismatched": mismatched, "core_frames": len(core), "hd_frames": len(hd_core),
            "lead_extra": lead, "trail_extra": trail, "interior_missing": interior, "hd_extra": len(hd_core) - matched}


def _ffprobe_full(ctx, path):
    cmd = [ctx.tools.ffprobe, "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json", path]
    rc, out, err = ctx.run_raw(cmd, timeout=300)
    if rc != 0:
        raise ToolError(rc, err.decode("utf-8", "ignore"))
    return json.loads(out.decode("utf-8", "ignore") or "{}")


def _mkvmerge_json(ctx, path):
    rc, out, err = ctx.run_raw([ctx.tools.mkvmerge, "-J", path], timeout=300)
    if rc not in (0, 1):
        raise ToolError(rc, err.decode("utf-8", "ignore"))
    t = out.decode("utf-8", "ignore")
    return json.loads(t[t.find("{"):t.rfind("}") + 1])


def _stream_specs(streams, drop=()):
    """framemd5 specs for every stream that is a real stream (not an attachment)."""
    specs = []
    for s in streams:
        if s["index"] in drop:
            continue
        mtype = s.get("codec_type")
        if mtype not in ("video", "audio", "subtitle"):
            continue
        if (s.get("disposition") or {}).get("attached_pic"):
            continue
        bsf = VIDEO_NORMALIZE.get(s.get("codec_name")) if mtype == "video" else None
        specs.append((f"s{s['index']}", s["index"], mtype, bsf))
    return specs


def _same_packets(a, b, tol, shift_tol=0.0011):
    """Same frames (size + MD5) in the same order; times may differ only by rounding (mkvmerge re-times audio
    frames to whole milliseconds), never by a shift of the whole stream."""
    if len(a) != len(b):
        return False, f"frames {len(a)} != {len(b)}"
    deltas = []
    for k, (x, y) in enumerate(zip(a, b)):
        if x[1] != y[1] or x[2] != y[2]:
            return False, f"frame {k} differs"
        d = y[0] - x[0]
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


def prove(ctx, path, pairs=None, edge_max=EDGE_MAX, streams=None, tmpdir=None):
    """Read-only proof for one file (one full read): is every separate core a bit-exact copy of the core inside its
    DTS-HD? Returns (proofs, hashes of all streams of the file, ffprobe streams). Raises DtsError on a read error."""
    own_tmp = tmpdir is None
    tmpdir = tmpdir or tempfile.mkdtemp(prefix="tf_dts_", dir=ctx.temp_dir if ctx.temp_dir and os.path.isdir(ctx.temp_dir) else None)
    try:
        if pairs is None:
            fs = scan_file(ctx, path)
            if fs.error:
                raise DtsError("probe_failed", fs.error)
            pairs = fs.pairs
        if streams is None:
            streams = _ffprobe_full(ctx, path).get("streams", [])
        specs = _stream_specs(streams)
        for n, p in enumerate(pairs):
            specs.append((f"hdcore{n}", p.hd.idx, "audio", "dca_core"))
        hashes, err_t = hash_streams(ctx, path, specs, tmpdir)
        if err_t:
            raise DtsError("read_error", err_t[-300:])
        proofs = []
        for n, p in enumerate(pairs):
            cmpr = compare_core(hashes[f"hdcore{n}"], hashes[f"s{p.core.idx}"], edge_max=edge_max)
            cmpr.update(hd=p.hd.idx, core=p.core.idx)
            proofs.append(cmpr)
        return proofs, hashes, streams
    finally:
        if own_tmp:
            shutil.rmtree(tmpdir, ignore_errors=True)


@dataclass
class MergeResult:
    path: str
    status: str = "pending"          # merged | nothing | refused | error | cancelled
    reason: str = None               # code
    detail: str = ""
    out_path: str = None
    in_place: bool = False
    size_before: int = 0
    size_after: int = 0
    saved: int = 0
    pairs: list = field(default_factory=list)
    proof: list = field(default_factory=list)
    default_moved: list = field(default_factory=list)
    seconds: float = 0.0

    def to_dict(self):
        return asdict(self)


def output_path(path, suffix=".dts_slouceno"):
    stem, ext = os.path.splitext(path)
    return stem + suffix + (ext or ".mkv")


def merge_file(ctx, path, in_place=False, suffix=".dts_slouceno", edge_max=EDGE_MAX, pairs=None):
    """Proof → mkvmerge without the separate core(s) → full check → new file or replaced original.
    Returns MergeResult (never raises except Cancelled)."""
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
        core_idx = [p.core.idx for p in pairs]

        # 1) proof + hashes of the original, one read
        ctx.emit("dts.merge.phase", path=path, phase="proof")
        proofs, h_orig, _ = prove(ctx, path, pairs, edge_max=edge_max, streams=streams, tmpdir=tmpdir)
        res.proof = proofs
        for cmpr in proofs:
            if not cmpr["ok"]:
                raise DtsError("core_differs", json.dumps(cmpr))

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
            same, why = _same_packets(h_orig[f"s{old_i}"], h_new[f"s{new_i}"], tol)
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


def merge(ctx, targets, in_place=False, recursive=True, suffix=".dts_slouceno", workers=4):
    """Analysis + merge of every file with a pair. Returns {"results": [MergeResult], "totals": {...}}."""
    rep = scan(ctx, targets, recursive=recursive, workers=workers)
    todo = [f for f in rep["files"] if f.pairs and not f.error]
    results = []
    for n, f in enumerate(todo, 1):
        ctx.check()
        ctx.emit("dts.merge.file", i=n, n=len(todo), path=f.path)
        results.append(merge_file(ctx, f.path, in_place=in_place, suffix=suffix, pairs=f.pairs))
    tot = {"files": len(todo), "merged": sum(1 for r in results if r.status == "merged"),
           "refused": sum(1 for r in results if r.status == "refused"), "errors": sum(1 for r in results if r.status == "error"),
           "saved": sum(r.saved for r in results if r.status == "merged")}
    return {"scan": rep, "results": results, "totals": tot}


# ---------------------------------------------------------------------------------------------------
# Report (md / csv / json)
# ---------------------------------------------------------------------------------------------------
def fmt_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}".replace(".", ",")
        n /= 1000.0


def write_report(rep, out_dir, roots=(), lang="cs"):
    """dts_report.md, dts_report.csv, dts_report.json into out_dir. Returns the paths."""
    os.makedirs(out_dir, exist_ok=True)
    tot = rep["totals"]
    files = rep["files"]
    p_json = os.path.join(out_dir, "dts_report.json")
    with open(p_json, "w", encoding="utf-8") as fh:
        json.dump({"totals": tot, "seconds": rep.get("seconds"), "roots": list(roots),
                   "files": [f.to_dict() for f in files if f.pairs or f.error or f.truehd_ac3]}, fh, ensure_ascii=False, indent=1)
    p_csv = os.path.join(out_dir, "dts_report.csv")
    with open(p_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["soubor", "velikost_B", "dvojice", "dts_hd", "jadro", "jazyk", "kanaly_hd", "kanaly_jadro", "uspora_B",
                    "odhad", "ramce_hd", "ramce_jadro", "ramce_sedi"])
        for f in files:
            for p in f.pairs:
                w.writerow([f.path, f.size, len(f.pairs), p.hd.idx, p.core.idx, p.core.lang, p.hd.channels, p.core.channels,
                            p.saving, "ano" if p.saving_estimated else "", p.hd.frames if p.hd.frames is not None else "",
                            p.core.frames if p.core.frames is not None else "",
                            "" if p.frames_equal is None else ("ano" if p.frames_equal else "ne")])
    p_md = os.path.join(out_dir, "dts_report.md")
    pct_files = (100.0 * tot["saving"] / tot["bytes_with_pairs"]) if tot["bytes_with_pairs"] else 0.0
    pct_all = (100.0 * tot["saving"] / tot["bytes"]) if tot["bytes"] else 0.0
    lines = [
        "# Jádra DTS – analýza",
        "",
        f"- Prohledáno: **{tot['files']}** souborů, {fmt_bytes(tot['bytes'])}" + (f" (chyby čtení: {tot['errors']})" if tot["errors"] else ""),
        f"- Se samostatným jádrem DTS: **{tot['files_with_pairs']}** souborů ({tot['pairs']} dvojic), {fmt_bytes(tot['bytes_with_pairs'])}",
        f"- Uvolní se: **{fmt_bytes(tot['saving'])}** ({pct_files:.1f} % jejich velikosti, {pct_all:.1f} % všeho prohledaného)".replace(".", ","),
        f"- Počet rámců jádra a DTS-HD nesedí: {tot['frames_mismatch_pairs']} dvojic, neznámý (bez statistik): {tot['frames_unknown_pairs']}",
        f"- Odhad z datového toku (bez statistik mkvmerge): {tot['saving_estimated_files']} souborů",
        f"- Jen pro přehled – TrueHD + AC3 stejného jazyka (sloučit nejde): {tot['truehd_ac3_files']} souborů, AC3 {fmt_bytes(tot['truehd_ac3_bytes'])}",
        f"- Doba analýzy: {rep.get('seconds', 0):.0f} s",
        "",
        "## Podle složek",
        "",
        "| Složka | Souborů | Velikost | Úspora |",
        "|---|---:|---:|---:|",
    ]
    for g, v in list(tot.get("groups", {}).items())[:60]:
        lines.append(f"| {g} | {v['files']} | {fmt_bytes(v['bytes'])} | {fmt_bytes(v['saving'])} |")
    lines += ["", "## Soubory (od největší úspory)", "", "| Soubor | Velikost | Dvojice | Úspora | Rámce |", "|---|---:|---|---:|---|"]
    for f in sorted([f for f in files if f.pairs], key=lambda f: -f.saving):
        desc = ", ".join(f"[{p.hd.idx}] {p.hd.profile} {p.hd.channels}ch ← [{p.core.idx}] {p.core.lang}" for p in f.pairs)
        fr = ", ".join("?" if p.frames_equal is None else ("sedí" if p.frames_equal else f"{p.frames_diff:+d}") for p in f.pairs)
        lines.append(f"| {f.path} | {fmt_bytes(f.size)} | {desc} | {fmt_bytes(f.saving)}{' (odhad)' if any(p.saving_estimated for p in f.pairs) else ''} | {fr} |")
    errs = [f for f in files if f.error]
    if errs:
        lines += ["", "## Chyby čtení", ""] + [f"- {f.path}: {f.error}" for f in errs]
    with open(p_md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return {"md": p_md, "csv": p_csv, "json": p_json}
