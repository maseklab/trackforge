"""DTS cores – proof (one full read): is the separate core a bit-exact copy of the core inside DTS-HD?"""
import json
import os
import shutil
import tempfile

from ..context import Cancelled, ToolError
from ..probe import get_duration
from .model import (BENIGN_STDERR, EDGE_MAX, END_MAX, PTS_TOL, SEG_MIN_COVER, SEG_MIN_FRAMES, SEG_TOL, SHIFT_MAX_LOST,
                    SHIFT_MIN_SHARE, VIDEO_NORMALIZE, DtsError)
from .scan import scan_file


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


def hash_streams(ctx, path, specs, tmpdir, duration=0.0, timeline=False, more=()):
    """One read of the file: framemd5 of the given streams. specs: [(key, stream index, media type, bsf or None)].
    Returns ({key: [(pts, size, md5)]}, stderr text). FFmpeg errors (exit code) raise ToolError.
    duration: seconds, for the progress; timeline: times as they are in the container; more: further FFmpeg outputs written in
    the same read (list of arguments)."""
    seen = os.path.join(tmpdir, "progress.txt")
    if os.path.exists(seen):
        os.remove(seen)
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", seen] + (["-copyts"] if timeline else []) + ["-i", path]
    files = {}
    for key, idx, mtype, bsf in specs:
        fn = os.path.join(tmpdir, f"h_{key}.txt")
        files[key] = fn
        cmd += ["-map", f"0:{idx}", "-c", "copy"]
        if bsf:
            cmd += [f"-bsf:{mtype[0]}", bsf]
        cmd += ["-f", "framemd5", fn]
    rc, _out, err = ctx.run_raw(cmd + list(more), tick=ctx.watch_ffmpeg(seen, duration))
    err_t = err.decode("utf-8", "ignore").strip()
    if rc != 0:
        raise ToolError(rc, err_t)
    # Muxer remarks about timestamps of the hash output are not read errors of the file
    serious = [ln for ln in err_t.splitlines() if ln.strip() and not any(b in ln for b in BENIGN_STDERR)]
    return {k: _parse_framemd5(fn) for k, fn in files.items()}, "\n".join(serious)


def compare_core(hd_core, core, edge_max=EDGE_MAX, tol=PTS_TOL, end_max=END_MAX):
    """Is every frame of the separate core inside the core of DTS-HD (same bits, same time)? Tolerated: edge_max frames more
    at the very start, end_max at the very end, and other bits in the very last frame of the core (last_differs) – the last
    packet of a track is often cut or padded by the program that wrote it; DTS-HD has its own sound at that time.
    Returns dict: ok, matched, mismatched, core_frames, hd_frames, lead_extra, trail_extra, interior_missing, hd_extra, last_differs."""
    i = 0
    matched = mismatched = 0
    missing = []
    last_differs = False
    for j, (cp, csz, ch) in enumerate(core):
        while i < len(hd_core) and hd_core[i][0] < cp - tol:
            i += 1
        if i < len(hd_core) and abs(hd_core[i][0] - cp) <= tol:
            if hd_core[i][1] == csz and hd_core[i][2] == ch:
                matched += 1
            else:
                mismatched += 1
                last_differs = j == len(core) - 1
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
    ok = matched > 0 and mismatched == int(last_differs) and interior == 0 and lead <= edge_max and trail <= end_max
    return {"ok": ok, "matched": matched, "mismatched": mismatched, "core_frames": len(core), "hd_frames": len(hd_core),
            "lead_extra": lead, "trail_extra": trail, "interior_missing": interior, "hd_extra": len(hd_core) - matched,
            "last_differs": last_differs}


def _unique_deltas(hd_core, core):
    """(core time, core time − DTS-HD time) of the core frames whose content (size + MD5) is only once in the core of
    DTS-HD (silence repeats), in the order of the core; and the number of core frames found anywhere in DTS-HD."""
    count = {}
    for _t, sz, h in hd_core:
        count[(sz, h)] = count.get((sz, h), 0) + 1
    unique_t = {(sz, h): t for t, sz, h in hd_core if count[(sz, h)] == 1}
    found = sum(1 for _t, sz, h in core if (sz, h) in count)
    seq = [(t, t - unique_t[(sz, h)]) for t, sz, h in core if (sz, h) in unique_t]
    return seq, found


def shift_segments(seq, tol=SEG_TOL, min_frames=SEG_MIN_FRAMES):
    """Shift of the core against DTS-HD by parts of the film (0.35.0-dev.3, CLAUDE.md 8.6): consecutive frames with the
    same shift (±tol) form a segment; segments shorter than min_frames are left out as noise and neighbours with the same
    shift joined. Returns [{start, end (core time, s), shift_ms, frames}] in the order of the film. Example: a frame
    missing in the core in the middle → [0 ms up to the middle, −10.7 ms after it]."""
    runs = []
    for t, d in seq:
        if runs and abs(d - runs[-1]["ref"]) <= tol:
            r = runs[-1]
            r["end"] = t
            r["ds"].append(d)
        else:
            runs.append({"start": t, "end": t, "ref": d, "ds": [d]})
    segs = []
    for r in runs:
        if len(r["ds"]) < min_frames:
            continue
        med = sorted(r["ds"])[len(r["ds"]) // 2]
        if segs and abs(med - segs[-1]["med"]) <= tol:
            segs[-1]["end"] = r["end"]
            segs[-1]["ds"] += r["ds"]
            segs[-1]["med"] = sorted(segs[-1]["ds"])[len(segs[-1]["ds"]) // 2]
        else:
            segs.append({"start": r["start"], "end": r["end"], "ds": list(r["ds"]), "med": med})
    return [{"start": round(g["start"], 3), "end": round(g["end"], 3), "shift_ms": round(g["med"] * 1000.0, 1),
             "frames": len(g["ds"])} for g in segs]


def find_shift(hd_core, core, tol=PTS_TOL):
    """Is the content of the separate core inside DTS-HD at another time? Used when the proof failed.
    found_pct: share of core frames whose content (size + MD5) is anywhere in the core of DTS-HD.
    shift_ms: constant shift (core time − DTS-HD time, positive = the separate core plays later), when at least 90 % of
    the core frames that occur only once in DTS-HD (silence repeats) share it within ±1.5 ms; otherwise None.
    segments: the shift by parts of the film (shift_segments) and cover_pct = how many unique frames they explain.
    not_found: how many core frames are nowhere in DTS-HD (their sound would be lost with the core)."""
    seq, found = _unique_deltas(hd_core, core)
    res = {"found_pct": round(100.0 * found / len(core), 1) if core else 0.0, "shift_ms": None, "segments": [],
           "cover_pct": 0.0, "not_found": len(core) - found}
    if len(seq) < 50:
        return res
    deltas = sorted(d for _t, d in seq)
    med = deltas[len(deltas) // 2]
    near = sum(1 for d in deltas if abs(d - med) <= 0.0015)
    if near >= SHIFT_MIN_SHARE * len(deltas) and abs(med) > tol:
        res["shift_ms"] = round(med * 1000.0, 1)
    segs = shift_segments(seq)
    res["segments"] = segs
    res["cover_pct"] = round(100.0 * sum(g["frames"] for g in segs) / len(seq), 1)
    return res


def verdict(cmpr, tol=PTS_TOL):
    """Verdict of one pair from compare_core + find_shift: ok; core_shifted (the same sound at a constant other time);
    core_segments (the same sound, the shift changes along the film – e.g. a frame missing in one of the tracks);
    core_differs (another track, or a frame with other bits). "The same sound" is strict, because a shifted core can be
    removed after a confirmation: at most SHIFT_MAX_LOST of its frames may be missing in DTS-HD."""
    if cmpr.get("ok"):
        return "ok"
    segs = cmpr.get("segments") or []
    if (cmpr.get("not_found") or 0) > SHIFT_MAX_LOST or not segs or (cmpr.get("cover_pct") or 0) < 100.0 * SEG_MIN_COVER:
        return "core_differs"
    if cmpr.get("shift_ms") is not None:
        return "core_shifted"
    if len(segs) >= 2 and any(abs(g["shift_ms"]) > tol * 1000.0 for g in segs):
        return "core_segments"
    return "core_differs"


def _ffprobe_full(ctx, path):
    cmd = [ctx.tools.ffprobe, "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json", path]
    rc, out, err = ctx.run_raw(cmd, timeout=300)
    if rc != 0:
        raise ToolError(rc, err.decode("utf-8", "ignore"))
    return json.loads(out.decode("utf-8", "ignore") or "{}")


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


def prove(ctx, path, pairs=None, edge_max=EDGE_MAX, streams=None, tmpdir=None):
    """Read-only proof for one file (one full read): is every separate core a bit-exact copy of the core inside its
    DTS-HD? Returns (proofs, hashes of all streams of the file, ffprobe streams). A failed pair also gets found_pct,
    shift_ms and segments (find_shift); every pair its verdict. The hashes of the core inside each DTS-HD are under
    "hdcore<n>" (n = order of the pair). Raises DtsError on a read error."""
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
        hashes, err_t = hash_streams(ctx, path, specs, tmpdir, duration=get_duration(ctx, path), timeline=True)
        if err_t:
            raise DtsError("read_error", err_t[-300:])
        proofs = []
        for n, p in enumerate(pairs):
            hd_core, core = hashes[f"hdcore{n}"], hashes[f"s{p.core.idx}"]
            cmpr = compare_core(hd_core, core, edge_max=edge_max)
            cmpr.update(find_shift(hd_core, core) if not cmpr["ok"] else
                        {"found_pct": 100.0, "shift_ms": None, "segments": [], "cover_pct": 100.0, "not_found": 0})
            cmpr.update(hd=p.hd.idx, core=p.core.idx, verdict=verdict(cmpr))
            proofs.append(cmpr)
        return proofs, hashes, streams
    finally:
        if own_tmp:
            shutil.rmtree(tmpdir, ignore_errors=True)
