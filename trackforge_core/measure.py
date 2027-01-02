"""Measuring one place: what signal is taken from a track and how far the reality is from the sync model.

The interface is split into what is measured (Signal), the model (Model) and the result (Point).
  - The radar, phase 0 and the rule "legacy" measure like the desktop app since 0.1.0-dev.1 (mix "full" = FFmpeg -ac 1);
    since 0.35.0-dev.3 every piece is read exactly on the timeline of the container (exact_args).
  - Anchors (0.35.0-dev.3, CLAUDE.md 8.5): short windows read sample-exactly on the timeline of the container, several
    signals (without the centre channel, L−R, the whole mix, noise such as laughter) and a robust quality (PSR);
    only places with a clear match count (measure_anchor).
"""
import json
import math
import threading
from collections import OrderedDict
from dataclasses import asdict, dataclass, field

import numpy as np

from .context import Cancelled
from .dsp import (ENV_STEP_FINE, SR_MEASURE, noise_envelope, onset_envelope, radar_offset, stretch_by_resample, wave_peak,
                  xcorr_offset, xcorr_peak)

MIXES = ("full", "no_center", "side", "auto")
FEATURES = ("raw", "onset", "anchor")     # raw = classic, onset = envelope of onsets, anchor = measure_anchor
METHODS = ("resample", "atempo")
ANCHOR_MIN_PSR = 8.0                      # a place with PSR below it does not count (noise is about 3–5)
BANDS = "bands"                           # the signal of align.place


@dataclass(frozen=True)
class Track:
    """One audio track of a file. channels = 0: found out when needed (ffprobe)."""
    path: str
    idx: int            # ffprobe stream index (-map 0:idx)
    channels: int = 0
    lang: str = "und"


@dataclass(frozen=True)
class Model:
    """Sync model: t_good = delay + t_dub / tempo (positive delay = the dub is played later)."""
    tempo: float = 1.0
    delay: float = 0.0

    def t_bad(self, t_good):
        return (t_good - self.delay) * self.tempo


@dataclass(frozen=True)
class Signal:
    """What is measured: mix = how the channels are turned into the measured signal, feature = raw / onset."""
    mix: str = "full"
    feature: str = "raw"
    sr: int = SR_MEASURE

    def __post_init__(self):
        if self.mix not in MIXES:
            raise ValueError(f"mix '{self.mix}' is not available in this version (available: {', '.join(MIXES)})")
        if self.feature not in FEATURES:
            raise ValueError(f"feature '{self.feature}' is unknown (available: {', '.join(FEATURES)})")

    @property
    def envelope(self):
        return self.feature == "onset"


@dataclass
class Point:
    """Result of one measured place. offset = residual against the model in seconds (None = not measurable).
    quality = main peak / strongest side peak. psr, counted and note are for anchors with a robust quality (dev.3):
    in dev.2 psr is empty and every measured point counts."""
    pct: float
    t_good: float
    window: float
    offset: float = None
    quality: float = 0.0
    method: str = None
    psr: float = None
    counted: bool = True
    note: str = None
    extra: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)


def _mix_args(signal):
    # the radar, phase 0 and the rule "legacy": the full downmix like the desktop app (anchors mix in numpy)
    return ["-ac", "1"]


def exact_args(ctx, track, t, duration, tempo=1.0, preroll=3.0):
    """FFmpeg arguments for an exact piece of a track (0.35.0-dev.3, CLAUDE.md 8.5 points 11 and 13a): t is the time
    on the timeline of the container (as mkvmerge --sync sees it), not FFmpeg's -ss, which counts from the start of the
    file (−5.333 ms when a track has CodecDelay); FFmpeg seeks up to `preroll` s earlier and the rest is cut off after
    decoding (its seek alone can land tens of ms off, in an MKV without video even ~200 ms – found in dev.3); a track
    that starts later than t gets silence in front (8.5 point 11). duration is in the time of the source; with atempo
    (tempo ≠ 1) the output is duration / tempo long. Returns (input args, output args, silence in front in seconds of
    the output), or None when less than 0.1 s of the track is left."""
    _ch, first = stream_info(ctx, track)
    start0 = file_start(ctx, track.path)
    pad = max(0.0, first - t)
    dur = duration - pad
    if dur < 0.1:
        return None
    pos = max(0.0, t + pad - start0)
    pre = min(preroll, pos)
    return (["-ss", f"{pos - pre:.6f}"], ["-ss", f"{pre / tempo:.6f}", "-t", f"{dur / tempo:.6f}"], pad / tempo)


def extract_pcm(ctx, track, start, duration, signal=Signal(), atempo=None):
    """Piece of a track as mono float32 at signal.sr (through a pipe, without temporary files), read exactly
    (exact_args – since 0.35.0-dev.3). None = failed or shorter than 1 s. (The desktop app's extract_mono_pcm.)"""
    ctx.check()
    tempo = atempo if (atempo and abs(1.0 - atempo) > 1e-6) else 1.0
    args = exact_args(ctx, track, max(0.0, start), max(0.1, duration), tempo)
    if args is None:
        return None
    pre_a, post_a, pad = args
    cmd = [ctx.tools.ffmpeg, "-v", "error"] + pre_a + ["-i", track.path, "-map", f"0:{track.idx}"]
    if tempo != 1.0:
        cmd.extend(["-filter:a", f"atempo={atempo:.8f}"])
    cmd.extend(_mix_args(signal) + ["-ar", str(signal.sr)] + post_a + ["-f", "s16le", "-"])
    try:
        rc, out, _err = ctx.run_raw(cmd)
    except Cancelled:
        raise
    except Exception:
        return None
    if rc != 0 or len(out) < signal.sr * 2:
        return None
    a = np.frombuffer(out[:len(out) // 2 * 2], dtype=np.int16).astype(np.float32)
    if pad > 0:
        a = np.concatenate([np.zeros(int(round(pad * signal.sr)), dtype=np.float32), a])
    return a


def measure_point(ctx, good, bad, model, t_good, window, signal=Signal(), method="resample", pct=None):
    """How much the reality differs from the model in the window starting at t_good of the good file.
    method = 'resample' (also restores the pitch, typical for PAL) or 'atempo' (keeps the pitch).
    Returns Point (offset None = not measurable). (The desktop app's measure_residual.)"""
    p = Point(pct=pct if pct is not None else 0.0, t_good=t_good, window=window, method=method)
    tempo = model.tempo
    t_b = model.t_bad(t_good)
    if t_b < 0:
        return p
    ag = extract_pcm(ctx, good, t_good, window, signal)
    if ag is None:
        return p
    if method == "atempo" and abs(1.0 - tempo) > 1e-6:
        ab = extract_pcm(ctx, bad, t_b, window * tempo, signal, atempo=tempo)
    else:
        ab = extract_pcm(ctx, bad, t_b, window * tempo, signal)
        if ab is not None:
            ab = stretch_by_resample(ab, tempo)
    off, q = xcorr_offset(ag, ab, envelope=signal.envelope, sr=signal.sr)
    p.offset, p.quality = off, q
    return p


def radar_window(ctx, good, bad, start_g, start_b, duration, signal=Signal(), pre_tempo=1.0):
    """Offset of one radar window (the desktop app's compute_audio_offset): the same piece of both files,
    the dub optionally pre-stretched with atempo, read exactly (exact_args – since 0.35.0-dev.3).
    Returns seconds or None (silence, read error). A tool failure raises ToolError (the caller reports it and skips
    the point)."""
    from .context import ToolError

    def read(track, t, dur, tempo):
        args = exact_args(ctx, track, max(0.0, t), dur, tempo)
        if args is None:
            return np.zeros(0, dtype=np.float32)
        pre_a, post_a, pad = args
        cmd = [ctx.tools.ffmpeg, "-y", "-v", "error"] + pre_a + ["-i", track.path, "-map", f"0:{track.idx}"]
        if tempo != 1.0:
            cmd.extend(["-filter:a", f"atempo={tempo:.6f}"])
        cmd.extend(_mix_args(signal) + ["-ar", str(signal.sr)] + post_a + ["-f", "s16le", "-"])
        out = ctx.run(cmd, text=False)
        if not isinstance(out, (bytes, bytearray)):
            raise ToolError(-1, "no data")
        a = np.frombuffer(out[:len(out) // 2 * 2], dtype=np.int16).astype(np.float32)
        if pad > 0 and len(a):
            a = np.concatenate([np.zeros(int(round(pad * signal.sr)), dtype=np.float32), a])
        return a

    ag = read(good, start_g, duration, 1.0)
    stretched = abs(1.0 - pre_tempo) > 0.0005
    dur_b = duration * pre_tempo if stretched else duration       # of the dub's own time: played with the new speed it is as long as the film's piece
    ab = read(bad, start_b, dur_b, pre_tempo if stretched else 1.0)
    return radar_offset(ag, ab, envelope=signal.envelope, sr=signal.sr)


def optical_offset(ctx, good_path, bad_path, start_time, duration):
    """Offset from scene cuts of the picture (the desktop app's compute_optical_offset): 16×16 grey frames at
    25 fps, mean absolute difference between frames. Returns seconds or None."""
    fps_opt = 25.0
    w, h = 16, 16
    frame_bytes = w * h

    def get_scene_cut_signal(filepath):
        cmd = [ctx.tools.ffmpeg, "-v", "error", "-ss", f"{start_time:.3f}", "-t", f"{duration:.3f}",
               "-i", filepath, "-vf", f"scale={w}:{h},fps={fps_opt}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        _rc, out, _err = ctx.run_raw(cmd)
        raw = np.frombuffer(out, dtype=np.uint8)
        n_frames = len(raw) // frame_bytes
        if n_frames < 10:
            return np.array([], dtype=np.float32)
        frames = raw[:n_frames * frame_bytes].reshape((n_frames, frame_bytes)).astype(np.float32)
        diffs = np.mean(np.abs(np.diff(frames, axis=0)), axis=1)
        return np.maximum(0, diffs - np.median(diffs))

    from .dsp import correlate_full
    sig_g = get_scene_cut_signal(good_path)
    sig_b = get_scene_cut_signal(bad_path)
    if len(sig_g) == 0 or len(sig_b) == 0:
        return None
    corr = correlate_full(sig_g, sig_b)
    return float((np.argmax(corr) - (len(sig_b) - 1)) / fps_opt)


# ---------------------------------------------------------------------------------------------------
# Anchors: exact reading on the timeline of the container (0.35.0-dev.3, CLAUDE.md 8.5 points 1, 2, 11, 13, 15)
# ---------------------------------------------------------------------------------------------------
_INFO_CACHE = OrderedDict()
_INFO_LOCK = threading.Lock()


def _cached(key, fn):
    with _INFO_LOCK:
        if key in _INFO_CACHE:
            _INFO_CACHE.move_to_end(key)
            return _INFO_CACHE[key]
    val = fn()
    with _INFO_LOCK:
        _INFO_CACHE[key] = val
        while len(_INFO_CACHE) > 512:
            _INFO_CACHE.popitem(last=False)
    return val


def _file_key(path):
    import os
    try:
        st = os.stat(path)
        return (path, st.st_size, int(st.st_mtime))
    except OSError:
        return (path, None, None)


def _num(value):
    """A finite number from ffprobe's JSON, or None ("N/A", missing)."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _probe_json(ctx, args):
    """ffprobe with JSON output; {} on any failure. JSON keeps its shape across FFmpeg versions (the CSV text did not:
    FFmpeg 9.1 on Windows gave no usable start of a track from it – found by the workflow Tests in dev.3)."""
    try:
        _rc, out, _err = ctx.run_raw([ctx.tools.ffprobe, "-v", "error"] + list(args) + ["-of", "json"])
        return json.loads(out.decode("utf-8", "ignore") or "{}")
    except Cancelled:
        raise
    except Exception:
        return {}


def file_start(ctx, path):
    """Start time of the file as FFmpeg sees it (seconds; e.g. −0.005333 when a track has CodecDelay, in FFmpeg 6.1).
    FFmpeg's -ss counts from it, so without it a whole file would be read shifted by the codec delay of its AC-3 track."""
    def _probe():
        v = _num((_probe_json(ctx, ["-show_entries", "format=start_time", path]).get("format") or {}).get("start_time"))
        return v if v is not None else 0.0
    return _cached(("start",) + _file_key(path), _probe)


def track_start_sources(ctx, track):
    """Start of a track by every source (seconds or None): the first packets by ffprobe, the first packet copied by
    ffmpeg into framecrc with the original timestamps (-copyts; the format FFmpeg's own tests rely on), the stream
    start_time and the format start_time. For a check of an FFmpeg version; stream_info picks from them."""
    out = {"packet": None, "framecrc": None, "stream_start": None, "format_start": None}
    d = _probe_json(ctx, ["-select_streams", str(track.idx), "-show_entries", "stream=start_time:format=start_time",
                          track.path])
    out["stream_start"] = _num(((d.get("streams") or [{}])[0]).get("start_time"))
    out["format_start"] = _num((d.get("format") or {}).get("start_time"))
    d = _probe_json(ctx, ["-select_streams", str(track.idx), "-show_packets", "-read_intervals", "%+#5",
                          "-show_entries", "packet=pts_time,dts_time", track.path])
    times = [t for t in (_num(p.get("pts_time")) if _num(p.get("pts_time")) is not None else _num(p.get("dts_time"))
                         for p in (d.get("packets") or [])) if t is not None]
    out["packet"] = min(times) if times else None
    if out["packet"] is None:
        out["framecrc"] = _framecrc_first(ctx, track)
    return out


def _framecrc_first(ctx, track):
    """Timestamp of the first packet of the track as ffmpeg copies it (s) or None."""
    try:
        _rc, out, _err = ctx.run_raw([ctx.tools.ffmpeg, "-v", "error", "-copyts", "-i", track.path, "-map",
                                      f"0:{track.idx}", "-c", "copy", "-frames:a", "1", "-f", "framecrc", "-"])
    except Cancelled:
        raise
    except Exception:
        return None
    tb = None
    for ln in out.decode("utf-8", "ignore").splitlines():
        ln = ln.strip()
        if ln.startswith("#tb 0:"):
            try:
                num, den = ln.split(":", 1)[1].strip().split("/")
                tb = int(num) / int(den)
            except (ValueError, ZeroDivisionError):
                tb = None
        elif ln and not ln.startswith("#") and tb:
            parts = [x.strip() for x in ln.split(",")]
            try:
                return int(parts[2]) * tb
            except (IndexError, ValueError):
                return None
    return None


def stream_info(ctx, track):
    """(channels, first timestamp) of the track. The first timestamp comes from the first packet – the stream
    start_time of ffprobe can be 0 even for a track that starts at 11.84 s (CLAUDE.md 8.5 point 11); when ffprobe
    gives no packet, from ffmpeg's copy of the first packet, then the stream start_time, else 0."""
    def _probe():
        d = _probe_json(ctx, ["-select_streams", str(track.idx), "-show_entries", "stream=channels", track.path])
        ch = int(_num(((d.get("streams") or [{}])[0]).get("channels")) or 0)
        src = track_start_sources(ctx, track)
        first = next((src[k] for k in ("packet", "framecrc", "stream_start") if src[k] is not None), 0.0)
        return ch, first
    ch, first = _cached(("stream", track.idx) + _file_key(track.path), _probe)
    return (track.channels or ch or 1), first


def extract_window(ctx, track, t, duration, sr=SR_MEASURE, preroll=3.0):
    """Piece of a track with all its channels, as float64 array (samples × channels), read sample-exactly:
    t is the time on the timeline of the container (as mkvmerge --sync sees it), not FFmpeg's -ss;
    seeking goes to a place up to `preroll` s earlier and the rest is cut after decoding (FFmpeg's seek alone can
    land a frame or more off, tens of ms – found in dev.3); a track starting later than t gets silence in front
    (8.5 point 11). None = read error or less than 1 s."""
    ctx.check()
    channels, _first = stream_info(ctx, track)
    args = exact_args(ctx, track, t, duration, 1.0, preroll)
    if args is None or duration - args[2] < 1.0:
        return None
    pre_a, post_a, pad = args
    cmd = [ctx.tools.ffmpeg, "-v", "error"] + pre_a + ["-i", track.path, "-map", f"0:{track.idx}",
                                                       "-ar", str(sr)] + post_a + ["-f", "s16le", "-"]
    try:
        rc, out, _err = ctx.run_raw(cmd)
    except Cancelled:
        raise
    except Exception:
        return None
    if rc != 0:
        return None
    a = np.frombuffer(out[:len(out) // (2 * channels) * 2 * channels], dtype=np.int16).astype(np.float64)
    a = a.reshape(-1, channels)
    if len(a) < sr:
        return None
    if pad > 0:
        a = np.concatenate([np.zeros((int(round(pad * sr)), channels)), a])
    return a


def channel_mixes(a):
    """Measured signals of one piece (FFmpeg channel order: FL FR FC LFE …): full = all channels,
    no_center = without FC (dialogue) for 3+ channels, side = L − R when the stereo has a stereo content."""
    ch = a.shape[1]
    out = {"full": a.mean(axis=1)}
    if ch >= 3:
        out["no_center"] = a[:, [i for i in range(ch) if i != 2]].sum(axis=1)
    if ch >= 2:
        side = a[:, 0] - a[:, 1]
        if np.std(side) > 0.05 * max(1e-9, float(np.std(a[:, 0] + a[:, 1]))):
            out["side"] = side
    return out


def pair_signals(mg, mb, same_lang):
    """Which signals are compared for a pair of pieces: without the centre / L−R when both pieces have them, the whole
    mix for the same language (or when nothing else is there), noise (laughter, applause) always."""
    names = [n for n in ("no_center", "side") if n in mg and n in mb]
    if same_lang or not names:
        names.append("full")
    return names + ["noise"]


def measure_anchor(ctx, good, bad, model, t_good, window=20.0, pct=None, same_lang=True, min_psr=ANCHOR_MIN_PSR,
                   max_lag=1.5):
    """One anchor: the piece of the good file at t_good against the piece of the dub where the model puts it.
    Every signal of pair_signals is compared as an envelope of onsets at 200 values per second (5 ms) and the one with
    the highest PSR wins; when the waveforms of the winning signal agree (the same recording), the offset is refined
    to a fraction of a millisecond (method "…+wave"). Point.offset = residual against the model (s), psr = robust
    quality, method = signal, counted = psr ≥ min_psr. The dub is stretched to the time of the good file by
    resampling (tempo ≠ 1)."""
    p = Point(pct=pct if pct is not None else 0.0, t_good=t_good, window=window, method=None, quality=0.0)
    t_b = model.t_bad(t_good)
    if t_b < 0:
        p.counted, p.note = False, "before_start"
        return p
    g = extract_window(ctx, good, t_good, window)
    b = extract_window(ctx, bad, t_b, window * model.tempo)
    if g is None or b is None:
        p.counted, p.note = False, "read_error"
        return p
    mg, mb = channel_mixes(g), channel_mixes(b)
    rate = SR_MEASURE / ENV_STEP_FINE
    variants, stretched = {}, {}
    for name in pair_signals(mg, mb, same_lang):
        src = "full" if name == "noise" else name
        sg, sb = mg[src], mb[src]
        if abs(1.0 - model.tempo) > 1e-9:
            if src not in stretched:
                stretched[src] = np.asarray(stretch_by_resample(sb.astype(np.float32), model.tempo), dtype=np.float64)
            sb = stretched[src]
        else:
            stretched[src] = sb
        if name == "noise":
            fg, fb = noise_envelope(sg), noise_envelope(sb)
        else:
            fg, fb = onset_envelope(sg, step=ENV_STEP_FINE), onset_envelope(sb, step=ENV_STEP_FINE)
        if fg is None or fb is None:
            continue
        n = min(len(fg), len(fb))
        off, psr, r = xcorr_peak(fg[:n], fb[:n], rate, max_lag=max_lag)
        if off is not None:
            variants[name] = {"offset": round(off, 5), "psr": round(psr, 2), "r": round(r, 3)}
    # all the bands together (0.36.0-dev.3): the best signal by far, and it has never been seen to be wrong where it is clear
    from .align import place
    for src in {"full"} | {n for n in mb if n in mg}:
        if src not in stretched:
            stretched[src] = mb[src] if abs(1.0 - model.tempo) <= 1e-9 else np.asarray(stretch_by_resample(mb[src].astype(np.float32), model.tempo), dtype=np.float64)
    n = min(len(mg["full"]), len(stretched["full"]))
    names = [k for k in ("no_center", "side") if k in mg and k in mb] + ["full"]
    cross = [("no_center", "full")] if "no_center" in mg and "no_center" not in mb and not same_lang else []
    got = place.measure({k: v[:n] for k, v in mg.items()}, {k: v[:n] for k, v in stretched.items()}, [(k, k) for k in names] + cross, max_lag=max_lag)
    if got:
        variants[BANDS] = {"offset": round(got[0], 5), "psr": round(got[1], 2), "r": 0.0, "pair": got[2]}
    if not variants:
        p.counted, p.note = False, "silence"
        return p
    best = max(variants, key=lambda k: variants[k]["psr"])
    if variants.get(BANDS, {}).get("psr", 0.0) >= 0.8 * min_psr:
        best = BANDS
    v = variants[best]
    p.offset, p.psr, p.quality, p.method = v["offset"], v["psr"], v["psr"], best
    p.counted = v["psr"] >= min_psr
    p.note = None if p.counted else "low_psr"
    p.extra = {"r": v["r"], "variants": variants}
    if p.counted:
        src = v["pair"] if v.get("pair") in stretched and v["pair"] in mg else "full" if best in ("noise", BANDS) else best
        w_off, w_r = wave_peak(mg[src], stretched[src], SR_MEASURE, v["offset"])
        p.extra["wave_r"] = round(w_r, 3)
        if w_off is not None:
            p.offset, p.method = round(w_off, 6), best + "+wave"
    return p
