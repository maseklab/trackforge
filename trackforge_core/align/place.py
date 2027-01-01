"""One place of the film measured by the onsets in bands: the same features as for the whole film, from two pieces of some seconds."""
import math

import numpy as np

from ..dsp import SR_MEASURE, next_fast_len
from .ear import BANDS, NFFT, PACE, POWER, QUIET, RATE, SPREAD, STEP, UNIT, onsets

LEAST = 4 * RATE                             # values: a shorter piece says nothing


def features(x):
    """Onsets of a mono piece (±32768, 8 kHz) every 5 ms, made even in the bands and in time (align.ear.coarse); None = silence"""
    n = len(x) // STEP
    if n < LEAST:
        return None
    v = onsets(np.concatenate([np.zeros(NFFT // 2), np.asarray(x, np.float64) / 32768, np.zeros(NFFT)]), n)
    if not v.any():
        return None
    v = (v.astype(np.float32) * UNIT) ** POWER
    v -= v.mean(1, keepdims=True)
    v /= v.std(1, keepdims=True) + 1e-9
    e = np.concatenate([[0.0], np.cumsum((v * v).mean(0), dtype=np.float64)])
    i = np.arange(n)
    lo, hi = np.maximum(0, i - RATE), np.minimum(n, i + RATE)
    v /= np.sqrt((e[hi] - e[lo]) / np.maximum(1, hi - lo) + QUIET).astype(np.float32)
    w, q = np.linalg.eigh(v @ v.T / n)
    v = ((q / np.sqrt(np.maximum(w, 0) + SPREAD)) @ q.T).astype(np.float32) @ v
    f = np.fft.rfft(v, 2 * n, axis=1)
    p = (np.abs(f) ** 2).mean(0)
    k = max(1, len(p) // 60)
    c = np.concatenate([[0.0], np.cumsum(np.pad(p, k, "edge"))])
    p = (c[2 * k + 1:] - c[:-2 * k - 1]) / (2 * k + 1)
    return np.fft.irfft(f / np.sqrt(p / (p.mean() + 1e-12) + PACE), 2 * n, axis=1)[:, :n]


def _agreement(a, b, m):
    """How well b moved by −m…m values agrees with a, in standard deviations of a chance match with as much going on."""
    n = next_fast_len(a.shape[1] + b.shape[1])
    c = np.fft.irfft((np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n))).sum(0), n)
    e = np.fft.irfft(np.fft.rfft((a * a).sum(0), n) * np.conj(np.fft.rfft((b * b).sum(0), n)), n)
    c, e = (np.concatenate([v[-m:], v[:m + 1]]) for v in (c, e))
    return c / np.sqrt(np.maximum(e, max(float(e.max()), 0.0) * 0.05) / BANDS + 1e-6)


def measure(film, dub, pairs, max_lag=1.5, exclude=0.3):
    """film, dub: {mix: samples} of the same length, pairs: [(mix of the film, mix of the dub)]. (offset in s, quality, which pair):
    offset = how much later the film is than the dub, quality = height of the peak over the other offsets (dsp.xcorr_peak); None =
    nothing to measure."""
    x = {k: features(film[k]) for k in dict.fromkeys(a for a, _b in pairs)}
    y = {k: features(dub[k]) for k in dict.fromkeys(b for _a, b in pairs)}
    m = int(max_lag * RATE)
    rows = {f"{a}-{b}" if a != b else a: _agreement(x[a], y[b], m) for a, b in pairs if x[a] is not None and y[b] is not None}
    if not rows:
        return None
    if len(rows) > 1:
        rows["all"] = sum(rows.values()) / math.sqrt(len(rows))
    lag = np.arange(-m, m + 1)
    best = None
    for name, v in rows.items():
        k = int(np.argmax(v))
        far = v[np.abs(lag - lag[k]) > exclude * RATE]
        if len(far) < 10:
            continue
        q = float((v[k] - np.median(far)) / (np.std(far) + 1e-9))
        if best is None or q > best[1]:
            d = 0.0
            if 0 < k < len(v) - 1:
                bend = v[k - 1] - 2 * v[k] + v[k + 1]
                d = float(np.clip(0.5 * (v[k - 1] - v[k + 1]) / bend, -0.5, 0.5)) if bend < 0 else 0.0
            best = ((int(lag[k]) + d) / RATE, q, name)
    return best


__all__ = ["measure", "features", "SR_MEASURE"]
