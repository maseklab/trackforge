"""Short samples for a person: a picture of a film at a time, a few seconds of the picture, and the sound of both films as they
will play together. Only reads."""
import io
import wave

import numpy as np

from .context import ToolError
from .measure import Signal, Track, extract_pcm

RATE = 32000
MODES = ("dub", "good", "both")


def _scale(width):
    return f"scale='min({width},iw)':-2:flags=fast_bilinear"


def frame(ctx, path, t, width=640):
    """One picture as JPEG: the first one shown at t or later. b"" = there is none (past the end)."""
    rc, out, err = ctx.run_raw([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-map", "0:V:0", "-an", "-sn",
                                "-frames:v", "1", "-vf", _scale(width), "-pix_fmt", "yuvj420p", "-q:v", "4", "-f", "mjpeg", "-"])
    if rc != 0:
        raise ToolError(rc, err.decode("utf-8", "ignore")[-300:])
    return out


def split_jpegs(data):
    """The pictures of an MJPEG stream."""
    out, pos = [], data.find(b"\xff\xd8")
    while pos >= 0:
        end = data.find(b"\xff\xd9", pos)
        if end < 0:
            break
        out.append(data[pos:end + 2])
        pos = data.find(b"\xff\xd8", end)
    return out


def pictures(ctx, path, t, seconds, fps=10, width=480):
    """A piece of the picture as JPEGs, `fps` of them for every second."""
    rc, out, err = ctx.run_raw([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-t", f"{seconds:.3f}", "-i", path, "-map", "0:V:0",
                                "-an", "-sn", "-vf", f"fps={fps}," + _scale(width), "-pix_fmt", "yuvj420p", "-q:v", "6", "-f", "mjpeg", "-"])
    if rc != 0:
        raise ToolError(rc, err.decode("utf-8", "ignore")[-300:])
    return split_jpegs(out)


def _fit(a, n):
    a = np.zeros(0, dtype=np.float32) if a is None else a[:n]
    return np.concatenate([a, np.zeros(n - len(a), dtype=np.float32)]) if len(a) < n else a


def _level(a):
    """Both films about equally loud, so the ear can compare them."""
    rms = float(np.sqrt(np.mean(np.square(a)))) if len(a) else 0.0
    return a * min(8.0, 3000.0 / rms) if rms > 1.0 else a


def sound(ctx, t, seconds, good=None, dub=None, tempo=1.0, delay=0.0, mode="both"):
    """WAV of `seconds` from the time t of the good film. good, dub: measure.Track. The dub is taken where the sync puts it:
    t_dub = (t − delay) · tempo. both = the good film on the left, the dub on the right."""
    n, sig = int(seconds * RATE), Signal(sr=RATE)
    g = d = None
    if good is not None and mode != "dub":
        g = _fit(extract_pcm(ctx, good, t, seconds, sig), n)
    if dub is not None and mode != "good":
        at, lead = (t - delay) * tempo, 0.0
        if at < 0:                                       # the dub has not begun yet
            lead, at = -at / tempo, 0.0
        left = seconds - lead
        d = _fit(extract_pcm(ctx, dub, at, left * tempo, sig, tempo) if left > 1.0 else None, n)
        if lead:
            k = min(n, int(lead * RATE))
            d = np.concatenate([np.zeros(k, dtype=np.float32), d])[:n]
    if g is None and d is None:
        raise ToolError(1, "no track")
    left, right = _level(g if g is not None else d), _level(d if d is not None else g)
    pcm = np.clip(np.stack([left, right], axis=1), -32000, 32000).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


__all__ = ["frame", "pictures", "sound", "split_jpegs", "Track", "MODES"]
