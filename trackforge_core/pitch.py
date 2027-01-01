"""Is the pitch of a dub with another speed changed with the speed, or was it kept? (0.36.0-dev.3)

A film played faster (25 instead of 23.976 pictures a second) sounds 4 % higher. Some releases have the pitch put back, so slowing
them down by resampling would make them 4 % lower than the original. The music and the other tones of both films are compared at
the same places: on a logarithmic scale of frequencies one spectrum is the other one moved by exactly the change of the speed, or
not moved at all.
"""
import math

import numpy as np

from .compose import ATEMPO, RESAMPLE
from .measure import extract_window

SR, SIZE, HOP = 8000, 8192, 2048
LOW, HIGH = 110.0, 3400.0
STEPS = 480                                  # of an octave
WINDOW = 12.0                                # s of one place
PLACES = 24
REACH = 0.12                                 # octaves
SMOOTH = STEPS // 8
CLEAR = 1.25                                 # how much stronger one answer has to be than the other
NOISE = 6.0                                  # standard deviations over the other shifts


def _tones(x):
    """The tones of a piece on the logarithmic scale, without the overall shape of the spectrum: [moment, step]"""
    n = (len(x) - SIZE) // HOP + 1
    if n < 2:
        return None
    f = np.fft.rfftfreq(SIZE, 1 / SR)
    at = np.exp2(np.arange(int(STEPS * math.log2(HIGH / LOW))) / STEPS) * LOW
    w = np.hanning(SIZE)
    p = np.abs(np.fft.rfft(np.stack([x[k * HOP:k * HOP + SIZE] for k in range(n)]) * w, axis=1))
    level = 20 * np.log10(np.stack([np.interp(at, f, v) for v in p]) + 1e-3)
    k = np.ones(SMOOTH) / SMOOTH
    base = np.stack([np.convolve(np.pad(v, SMOOTH // 2, mode="edge"), k, "valid")[:len(at)] for v in level])
    return np.clip(level - base, 0, 25)


def _mixes(a):
    """Signals without the dialogue where there are any: every language has its own voices."""
    if a.shape[1] >= 3:
        return a[:, [0, 1] + list(range(4, a.shape[1]))].sum(1)
    if a.shape[1] == 2 and np.std(a[:, 0] - a[:, 1]) > 0.1 * np.std(a[:, 0] + a[:, 1]):
        return a[:, 0] - a[:, 1]
    return a.mean(1)


def shifts(ctx, film, dub, m, places=PLACES):
    """(octaves, how well the tones of the dub moved by so much agree with the film): over the clearest places of a map."""
    best = sorted(((c[2], c[0], p.delay) for p in m.parts for c in p.curve if p.b - p.a > WINDOW), reverse=True)
    chosen = []
    for q, t, d in best:
        if all(abs(t - x[0]) > WINDOW * 1.5 for x in chosen):
            chosen.append((t, d))
        if len(chosen) == places:
            break
    r = int(REACH * STEPS)
    total = np.zeros(2 * r + 1)
    for t, d in chosen:
        ctx.check()
        a = extract_window(ctx, film, max(0.0, t - WINDOW / 2), WINDOW, SR)
        b = extract_window(ctx, dub, max(0.0, (t - WINDOW / 2 - d) * m.tempo), WINDOW * m.tempo, SR)
        if a is None or b is None:
            continue
        x, y = _tones(_mixes(a)), _tones(_mixes(b))
        if x is None or y is None:
            continue
        # the same moment of both: as many lines of each
        n = min(len(x), len(y))
        i = np.round(np.linspace(0, len(x) - 1, n)).astype(int)
        j = np.round(np.linspace(0, len(y) - 1, n)).astype(int)
        x, y = x[i], y[j]
        x, y = x - x.mean(1, keepdims=True), y - y.mean(1, keepdims=True)
        norm = math.sqrt(float((x * x).sum()) * float((y * y).sum())) + 1e-9
        total += np.array([float((x[:, r:-r] * y[:, r + k:y.shape[1] - r + k]).sum()) / norm for k in range(-r, r + 1)])
    return np.arange(-r, r + 1) / STEPS, total


def decide(ctx, film, dub, m):
    """{"method": how the speed of this dub should be changed, "sure", "moved": octaves found, "kept", "changed": strength of both answers}"""
    want = math.log2(1 / m.tempo)                    # a dub that is played faster is higher
    if abs(want) < 0.005:
        return {"method": RESAMPLE, "sure": True, "moved": 0.0, "kept": 0.0, "changed": 0.0}
    o, v = shifts(ctx, film, dub, m)
    near = 0.006

    def peak(at):
        return float(v[np.abs(o - at) <= near].max())
    far = v[(np.abs(o) > 2 * near) & (np.abs(o - want) > 2 * near)]
    sd, mid = float(np.std(far)) + 1e-9, float(np.median(far))
    kept, changed = (peak(0.0) - mid) / sd, (peak(want) - mid) / sd
    sure = max(kept, changed) >= NOISE and (kept >= CLEAR * changed or changed >= CLEAR * kept)
    return {"method": ATEMPO if sure and kept > changed else RESAMPLE, "sure": bool(sure), "moved": round(float(o[int(np.argmax(v))]), 4),
            "kept": round(kept, 1), "changed": round(changed, 1)}
