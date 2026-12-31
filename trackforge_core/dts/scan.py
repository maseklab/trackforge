"""DTS cores – analysis (headers only, fast, in parallel): pairs DTS-HD ↔ separate core, sizes, savings."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

from ..context import Cancelled
from ..probe import FAR, no_profile, normalize_lang, safe_float
from .model import CORE_PROFILES, MEDIA_EXT, DtsPair, DtsTrack, FileScan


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


PROBE_TIMEOUT = 120           # s; headers take a moment, only a stalled network drive needs longer
TIMEOUT_ERROR = "timeout"      # FileScan.error of such a file


def scan_file(ctx, path):
    """Headers of one file → FileScan (pairs, savings). Never raises except Cancelled."""
    fs = FileScan(path=path)
    try:
        fs.size = os.path.getsize(path)
        cmd = [ctx.tools.ffprobe, "-v", "error", "-show_entries",
               "format=duration,size:stream=index,codec_type,codec_name,profile,channels,bit_rate:stream_tags:stream_disposition=default",
               "-of", "json", path]
        rc, out, err = ctx.run_raw(cmd, timeout=PROBE_TIMEOUT)
        if rc == -9:
            fs.error = TIMEOUT_ERROR
            return fs
        if rc != 0:
            fs.error = (err.decode("utf-8", "ignore").strip() or f"ffprobe {rc}")[-300:]
            return fs
        d = json.loads(out.decode("utf-8", "ignore") or "{}")
        if any(no_profile(x) for x in d.get("streams", [])):
            rc, out, err = ctx.run_raw([cmd[0], *FAR, *cmd[1:]], timeout=PROBE_TIMEOUT)
            if rc == 0:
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
                     error="" if fs.error == TIMEOUT_ERROR else fs.error)
            ctx.progress(done[0] / max(1, len(files)))
    # a network drive that stalled for a moment stops all files read just then: they get a second chance, one by one
    failed = 0
    for i, fs in enumerate(results):
        if fs.error == TIMEOUT_ERROR and failed < 3:        # three in a row: the drive is gone, no use in waiting on
            ctx.emit("dts.scan.again", path=fs.path)
            results[i] = again = scan_file(ctx, fs.path)
            ctx.emit("dts.scan.again_done", path=fs.path, pairs=len(again.pairs), saving=again.saving, error=again.error)
            failed = failed + 1 if again.error == TIMEOUT_ERROR else 0
    totals = summarize(results, [t for t in targets if os.path.isdir(t)])
    ctx.emit("dts.scan.done", **{k: v for k, v in totals.items() if k != "groups"})
    return {"files": results, "totals": totals, "seconds": time.time() - t0}
