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
    return _wav(_level(g if g is not None else d), _level(d if d is not None else g))


def _wav(left, right):
    pcm = np.clip(np.stack([left, right], axis=1), -32000, 32000).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


def _piece(ctx, track, at, seconds, sig, tempo=1.0):
    """A piece of a track, also a very short one (read longer and cut)."""
    n = int(round(seconds * RATE))
    lead = max(0.0, -at) / tempo
    left = seconds - lead
    x = _fit(extract_pcm(ctx, track, max(0.0, at), max(1.5, left) * tempo, sig, tempo) if left > 0 else None, max(0, n - int(lead * RATE)))
    return np.concatenate([np.zeros(n - len(x), dtype=np.float32), x])


def sound_by_map(ctx, t, seconds, good, dub, m, duration, fill="original", mode="both"):
    """The same along a map: the dub as it will be in the film, with the original (good) where the dub has nothing. m: align.Map"""
    from . import compose
    sig, n = Signal(sr=RATE), int(seconds * RATE)
    g = _fit(extract_pcm(ctx, good, t, seconds, sig), n)
    d = np.zeros(n, dtype=np.float32)
    parts, other = [], []
    for p in compose.pieces(m, duration, fill):
        a, b = max(t, p.a), min(t + seconds, p.b)
        if b - a < 0.002:
            continue
        i = int(round((a - t) * RATE))
        if p.kind == compose.DUB:
            x = _piece(ctx, dub, (a - p.delay) * m.tempo, b - a, sig, m.tempo)[:n - i]
            parts.append((i, x))
        elif p.kind == compose.ORIGINAL:
            other.append((i, g[i:i + int(round((b - a) * RATE))]))
    # the dub at its own loudness, the original as loud as the dub
    mine = np.concatenate([x for _i, x in parts]) if parts else np.zeros(0, dtype=np.float32)
    rms = float(np.sqrt(np.mean(np.square(mine)))) if len(mine) else 0.0
    k = min(8.0, 3000.0 / rms) if rms > 1.0 else 1.0
    for i, x in parts:
        d[i:i + len(x)] = x * k
    for i, x in other:
        d[i:i + len(x)] = _level(x)
    left = _level(g) if mode != "dub" else d
    right = d if mode != "good" else left
    return _wav(left, right)


__all__ = ["frame", "pictures", "sound", "sound_by_map", "split_jpegs", "Track", "MODES"]
