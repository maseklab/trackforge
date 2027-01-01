"""Milliseconds along every part of the map, and where exactly one part ends and the next one begins."""
import math

import numpy as np

from ..dsp import next_fast_len
from .ear import BANDS, PACE, POWER, QUIET, RATE, SPREAD, UNIT

TAPS = 100                                   # values of the filter on each side: 0.5 s
WINDOW, HOP, REACH = 16.0, 4.0, 0.15         # s
AROUND = 6.0                                 # s looked at on both sides of a border
LIKELY = 3.0                                 # natural logarithm: places this much less likely than the best one still count as possible


class Fine:
    """The onsets of a track (Ear.onsets) as the same kind of features as align.coarse, but every 5 ms, made piece by piece."""

    def __init__(self, v):
        self.v = v
        self.n = v.shape[1]
        level = (np.arange(256) * UNIT) ** POWER
        count = np.stack([np.bincount(row, minlength=256) for row in v]).astype(np.float64)
        mean = count @ level / self.n
        sd = np.sqrt(np.maximum(count @ level ** 2 / self.n - mean ** 2, 1e-9))
        self.table = ((level[None] - mean[:, None]) / sd[:, None]).astype(np.float32)
        e = np.zeros(self.n + 1)
        for k in range(BANDS):
            e[1:] += (self.table[k] ** 2)[v[k]]
        e = np.cumsum(e) / BANDS
        i, h = np.arange(self.n), RATE
        lo, hi = np.maximum(0, i - h), np.minimum(self.n, i + h)
        self.gain = (1 / np.sqrt((e[hi] - e[lo]) / np.maximum(1, hi - lo) + QUIET)).astype(np.float32)
        x = self._flat(slice(0, self.n, 7))
        w, q = np.linalg.eigh(x @ x.T / max(1, x.shape[1]))
        self.mix = ((q / np.sqrt(np.maximum(w, 0) + SPREAD)) @ q.T).astype(np.float32)
        size = 4096
        starts = np.unique(np.linspace(0, max(0, self.n - size), 40).astype(int))
        p = np.mean([(np.abs(np.fft.rfft(self.mix @ self._flat(slice(s, s + size)), size, axis=1)) ** 2).mean(0) for s in starts], axis=0)
        k = 12
        c = np.concatenate([[0.0], np.cumsum(np.pad(p, k, "edge"))])
        p = (c[2 * k + 1:] - c[:-2 * k - 1]) / (2 * k + 1)
        h = np.fft.irfft(1 / np.sqrt(p / (p.mean() + 1e-12) + PACE), size)
        self.filter = np.concatenate([h[-TAPS:], h[:TAPS + 1]]) * np.hanning(2 * TAPS + 3)[1:-1]
        self.scale = 1.0
        self.scale = 1 / (math.sqrt(float(np.mean([(self.get(s, s + 2000) ** 2).mean() for s in starts[::4]]))) + 1e-9)

    def _flat(self, at):
        v = self.v[:, at]
        return np.stack([self.table[k][v[k]] for k in range(BANDS)]) * self.gain[at]

    def get(self, a, b):
        """Features of the values a…b (zeros outside of the track)."""
        lo, hi = max(0, a - TAPS), min(self.n, b + TAPS)
        out = np.zeros((BANDS, b - a), np.float32)
        if hi - lo < 2 * TAPS:
            return out
        x = self.mix @ self._flat(slice(lo, hi))
        size = next_fast_len(x.shape[1] + 2 * TAPS + 1)
        y = np.fft.irfft(np.fft.rfft(x, size, axis=1) * np.fft.rfft(self.filter, size), size, axis=1)[:, TAPS:TAPS + x.shape[1]]
        u, w = max(a, lo), min(b, hi)
        out[:, u - a:w - a] = y[:, u - lo:w - lo] * self.scale
        return out

    def at(self, t, n, tempo=1.0):
        """n values from the time t (s of this track) for every 5 ms of the time of a film that this track plays `tempo` times faster."""
        p = t * RATE + np.arange(n) * tempo
        a = int(math.floor(p[0]))
        x = self.get(a, int(math.floor(p[-1])) + 2)
        i = np.floor(p).astype(np.int64) - a
        w = (p - np.floor(p)).astype(np.float32)
        return x[:, i] * (1 - w) + x[:, i + 1] * w


def _pairs(film, dub, pairs):
    return [(film[a], dub[b]) for a, b in pairs]


def curve(film, dub, pairs, weights, tempo, a, b, delay, check=None):
    """Offset against the delay all along one part (s of the film a…b): [(middle of the piece, offset in s, quality)]"""
    out = []
    n, m = int(WINDOW * RATE), int(REACH * RATE)
    times = np.arange(a, max(a, b - WINDOW) + 1e-6, HOP) if b - a >= WINDOW else [max(0.0, (a + b) / 2 - WINDOW / 2)]
    for t in times:
        if check:
            check()
        total = np.zeros(2 * m + 1)
        for (x, y), w in zip(_pairs(film, dub, pairs), weights):
            if w <= 0:
                continue
            u = x.at(t, n)
            v = y.at((t - delay) * tempo - REACH * tempo, n + 2 * m, tempo)
            size = next_fast_len(n + 2 * m)
            r = np.fft.irfft((np.conj(np.fft.rfft(u, size, axis=1)) * np.fft.rfft(v, size, axis=1)).sum(0), size)[:2 * m + 1]
            e = float(((u * u).sum(0) * (v[:, m:m + n] ** 2).sum(0)).sum()) / BANDS
            total += w * r / math.sqrt(e + 0.15 * BANDS * n)
        total /= math.sqrt(sum(w * w for w in weights)) or 1.0
        k = int(np.argmax(total))
        d = 0.0
        if 0 < k < 2 * m:
            p, q, r = total[k - 1], total[k], total[k + 1]
            bend = p - 2 * q + r
            d = float(np.clip(0.5 * (p - r) / bend, -0.5, 0.5)) if bend < 0 else 0.0
        # the place k of the dub's piece fits: the dub is heard (k − m) · 5 ms later than the delay says → it has to be delayed less
        out.append((float(t + WINDOW / 2), -(k + d - m) / RATE, float(total[k])))
    return out


BLOCK = 20                                   # values (0.1 s) judged together
DECOYS = (-4.1, -2.9, -1.9, -1.1, 0.9, 1.7, 2.7, 3.7)          # s: what the same sound says about places where it does not belong


def border(film, dub, pairs, weights, clear, tempo, before, after, lo, hi, speech=None):
    """Where between lo and hi (s of the film: the end of the first part) the dub goes from the delay `before` to `after`:
    (end of the first part, earliest and latest likely place). The second part begins max(0, after − before) later. Where the sound
    says nothing for a while, every place there is as likely as the others.
    clear: Evidence.clear; speech: function(delay, from, values) → evidence of the voices in every 5 ms, or None"""
    lost = max(0.0, after - before)
    n, m = int(round((hi - lo) * RATE)), int(round(lost * RATE))
    norm = math.sqrt(sum(w * w for w in weights)) or 1.0

    def sound(t, delays):
        """Agreement of the film from t on with the dub at every delay: [delay, block around every value]"""
        out = np.zeros((len(delays), n + BLOCK))
        for (x, y), w in zip(_pairs(film, dub, pairs), weights):
            if w <= 0:
                continue
            u = x.at(t - BLOCK / 2 / RATE, n + BLOCK)
            e = (u * u).sum(0)
            for k, d in enumerate(delays):
                v = y.at((t - BLOCK / 2 / RATE - d) * tempo, n + BLOCK, tempo)
                out[k] += w / norm * np.clip((u * v).sum(0) / np.sqrt(e * (v * v).sum(0) / BANDS + 0.3 * BANDS), -6, 6)
        c = np.cumsum(np.pad(out, ((0, 0), (1, 0))), axis=1)
        return c[:, BLOCK:BLOCK + n] - c[:, :n]
    level = clear * math.sqrt(BLOCK / RATE)
    levels = ((0.0, 0.4), (0.5 * level, 0.2), (level, 0.2), (2 * level, 0.2))
    e = []
    for t, d in ((lo, before), (lo + m / RATE, after)):
        r = sound(t, [d] + [d + x for x in DECOYS])
        sd = max(float(np.std(r[1:])), 1e-6)
        x = r / sd
        judged = np.minimum(6.0, np.log(sum(q * np.exp(np.minimum(60.0, v * x - v * v / 2)) for v, q in levels)))
        e.append((judged[0] - float(np.mean(judged[1:]))) / BLOCK)
        if speech:
            e[-1] = e[-1] + speech(d, t, n)
    total = np.concatenate([[0.0], np.cumsum(e[0])]) + np.concatenate([np.cumsum(e[1][::-1])[::-1], [0.0]])
    k = int(np.argmax(total))
    near = np.flatnonzero(total >= total[k] - LIKELY)
    return lo + k / RATE, lo + near[0] / RATE, lo + near[-1] / RATE, total
