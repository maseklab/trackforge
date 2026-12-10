"""Measuring one place: what signal is taken from a track and how far the reality is from the sync model.

The interface is split into what is measured (Signal), the model (Model) and the result (Point), so that later
versions can measure without the centre channel or judge points by a robust quality without changing callers.
In 0.35.0-dev.2 only the behaviour of the desktop app exists (mix "full" = FFmpeg -ac 1).
"""
from dataclasses import asdict, dataclass, field

import numpy as np

from .context import Cancelled
from .dsp import SR_MEASURE, radar_offset, stretch_by_resample, xcorr_offset

MIXES = ("full",)               # dev.3: "no_center", "side", "auto"
FEATURES = ("raw", "onset")     # raw = classic, onset = envelope of onsets
METHODS = ("resample", "atempo")


@dataclass(frozen=True)
class Track:
    """One audio track of a file. channels is here for measuring without the centre channel (dev.3)."""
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
    # dev.2: only the full downmix (like the desktop app); other mixes come with measuring without the centre
    return ["-ac", "1"]


def extract_pcm(ctx, track, start, duration, signal=Signal(), atempo=None):
    """Piece of a track as mono float32 at signal.sr (through a pipe, without temporary files).
    None = failed or shorter than 1 s. (The desktop app's extract_mono_pcm.)"""
    ctx.check()
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, duration):.3f}",
           "-i", track.path, "-map", f"0:{track.idx}"]
    if atempo and abs(1.0 - atempo) > 1e-6:
        cmd.extend(["-filter:a", f"atempo={atempo:.8f}"])
    cmd.extend(_mix_args(signal) + ["-ar", str(signal.sr), "-f", "s16le", "-"])
    try:
        rc, out, _err = ctx.run_raw(cmd)
    except Cancelled:
        raise
    except Exception:
        return None
    if rc != 0 or len(out) < signal.sr * 2:
        return None
    return np.frombuffer(out, dtype=np.int16).astype(np.float32)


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
    the dub optionally pre-stretched with atempo. Returns seconds or None (silence, read error).
    A tool failure raises ToolError (the caller reports it and skips the point)."""
    from .context import ToolError
    cmd_g = [ctx.tools.ffmpeg, "-y", "-v", "error", "-ss", f"{start_g:.3f}", "-t", f"{duration:.3f}", "-i", good.path,
             "-map", f"0:{good.idx}"] + _mix_args(signal) + ["-ar", str(signal.sr), "-f", "s16le", "-"]
    out_g = ctx.run(cmd_g, text=False)
    stretched = abs(1.0 - pre_tempo) > 0.0005
    dur_b = duration / pre_tempo if stretched else duration
    cmd_b = [ctx.tools.ffmpeg, "-y", "-v", "error", "-ss", f"{max(0.0, start_b):.3f}", "-t", f"{dur_b:.3f}", "-i", bad.path,
             "-map", f"0:{bad.idx}"]
    if stretched:
        cmd_b.extend(["-filter:a", f"atempo={pre_tempo:.6f}"])
    cmd_b.extend(_mix_args(signal) + ["-ar", str(signal.sr), "-f", "s16le", "-"])
    out_b = ctx.run(cmd_b, text=False)
    if not isinstance(out_g, (bytes, bytearray)) or not isinstance(out_b, (bytes, bytearray)):
        raise ToolError(-1, "no data")
    ag = np.frombuffer(out_g[:len(out_g) // 2 * 2], dtype=np.int16).astype(np.float32)
    ab = np.frombuffer(out_b[:len(out_b) // 2 * 2], dtype=np.int16).astype(np.float32)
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
