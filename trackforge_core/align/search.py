"""Where every window of the film is in the whole dub, the best way through these finds and the exact speed of the dub."""
import math

import numpy as np

from .ear import COARSE, next_fast_len

WIN = 2048                                   # coarse values: 41 s
TOP = 5                                      # finds kept from every window
NOISE = 5.0                                  # a chance find has about this quality
HUSH = 0.02                                  # of what goes on in both at once on average: less counts as this much
JUMP = 7.0                                   # what a change of the offset costs on the way through the finds


class Field:
    """The whole dub prepared for looking for windows of the film in it."""

    def __init__(self, x):
        self.x = np.concatenate([x, (x * x).sum(0, keepdims=True)])            # the last row: how much happens in every moment
        self.n = x.shape[1]
        self.blocks = -(-self.n // WIN)
        b = np.pad(self.x, ((0, 0), (0, self.blocks * WIN - self.n))).reshape(len(self.x), self.blocks, WIN)
        self.f = np.conj(np.fft.rfft(b, 2 * WIN, axis=2).astype(np.complex64)).transpose(2, 0, 1)      # frequency, band, block

    def _sums(self, f, g, count):
        """Sums of products of the windows f with the blocks g for every place: [window, WIN + p]"""
        c = np.fft.irfft(np.matmul(f, g).transpose(1, 2, 0), 2 * WIN, axis=2).astype(np.float32)        # window, block, lag
        out = np.zeros((count, self.n + 3 * WIN), np.float32)
        for b in range(self.blocks):                 # lag = place in the window − place in the block: the window begins at b · WIN − lag
            o = (b + 1) * WIN
            out[:, o - WIN + 1:o + 1] += c[:, b, WIN - 1::-1]
            out[:, o + 1:o + WIN] += c[:, b, :WIN:-1]
        return out[:, :self.n + WIN]

    def look(self, windows, used=WIN):
        """windows: (how many, band, up to WIN values). For every one the quality of every place of the dub: [k, WIN + p] = the
        window begins at p of the dub; in standard deviations of a chance match with just as much going on in both at once."""
        w = np.pad(windows, ((0, 0), (0, 0), (0, WIN - windows.shape[2])))
        w = np.concatenate([w, (w * w).sum(1, keepdims=True)], axis=1)
        f = np.fft.rfft(w, 2 * WIN, axis=2).astype(np.complex64).transpose(2, 0, 1)                    # frequency, window, band
        r = self._sums(f[:, :, :-1], self.f[:, :-1], len(w))
        size = self._sums(f[:, :, -1:], self.f[:, -1:], len(w)) / (len(self.x) - 1)
        return self._quality(r, size, np.arange(self.n + WIN) - WIN, used)

    def near(self, windows, used, lo, hi):
        """The same only for the places lo … hi of the dub: [k, p − lo]. Much less work than the whole dub."""
        if hi + used <= 0 or lo >= self.n:
            return np.zeros((len(windows), hi - lo), np.float32)
        w = np.concatenate([windows, (windows * windows).sum(1, keepdims=True)], axis=1)
        a, b = max(0, lo), min(self.n, hi + used)
        y = np.pad(self.x[:, a:b], ((0, 0), (a - lo, hi + used - b)))
        n = next_fast_len(y.shape[1] + used)
        f = np.conj(np.fft.rfft(w, n, axis=2)) * np.fft.rfft(y, n, axis=1)[None]
        r = np.fft.irfft(f[:, :-1].sum(1), n, axis=1)[:, :hi - lo].astype(np.float32)
        size = np.fft.irfft(f[:, -1], n, axis=1)[:, :hi - lo].astype(np.float32) / (len(self.x) - 1)
        return self._quality(r, size, np.arange(lo, hi), used)

    def _quality(self, r, size, p, used):
        good = np.minimum(p + used, self.n) - np.maximum(p, 0) >= used / 2
        if not good.any():
            return np.zeros_like(r)
        # a signal that is silent nearly everywhere (the sides of a mono film) must not find itself in the little that is left of it
        least = np.maximum(np.median(size[:, good][:, ::7], axis=1, keepdims=True) * 0.05, HUSH * used * (len(self.x) - 1))
        r /= np.sqrt(np.maximum(size, least))
        r[:, ~good] = 0
        some = r[:, good][:, ::7]
        m = np.median(some, axis=1, keepdims=True)
        s = np.maximum(1.4826 * np.median(np.abs(some - m), axis=1, keepdims=True), 0.5)
        r = (r - m) / s
        r[:, ~good] = 0
        return r


def groups(starts, ranges, tempo, most=16, reach=40000):
    """Windows that are looked for in about the same part of the dub, so that it has to be prepared only once. starts: sorted, ranges:
    {start: (lowest, highest offset)}. Returns [([start], lowest place, highest place)]."""
    out = []
    for s in starts:
        lo, hi = (int((s + v) * tempo) for v in ranges[s])
        if out and len(out[-1][0]) < most and max(hi, out[-1][2]) - min(lo, out[-1][1]) <= reach:
            g = out[-1]
            out[-1] = (g[0] + [s], min(lo, g[1]), max(hi, g[2]))
        else:
            out.append(([s], lo, hi))
    return out


def together(fields):
    """The same places seen by several signals: the best one alone, or all together when they agree."""
    if len(fields) == 1:
        return fields[0]
    n = len(fields)
    return np.maximum(np.max(fields, axis=0), np.sum(fields, axis=0) / math.sqrt(n * (1 + 0.5 * (n - 1))))


def peaks(z, top=TOP, apart=15, least=NOISE - 0.5):
    """The best places of one row: [(place, quality)]"""
    out, z = [], z.copy()
    for _ in range(top):
        i = int(np.argmax(z))
        q = float(z[i])
        if q < least:
            break
        d = 0.0
        if 0 < i < len(z) - 1:
            u, v, w = float(z[i - 1]), q, float(z[i + 1])
            bend = u - 2 * v + w
            d = max(-0.5, min(0.5, 0.5 * (u - w) / bend)) if bend < 0 else 0.0
        out.append((i + d, q))
        z[max(0, i - apart):i + apart + 1] = -99
    return out


def window(x, at, tempo, size=WIN):
    """size values of the film from `at` (coarse, may be a fraction) as they are in a dub of this speed: (bands, values)"""
    if abs(tempo - 1) < 1e-9 and float(at).is_integer():
        at = int(at)
        v = x[:, max(0, at):at + size]
        return np.pad(v, ((0, 0), (max(0, -at), size - v.shape[1] - max(0, -at)))) if v.shape[1] < size else v
    t = at + np.arange(size) / tempo
    i = np.floor(t).astype(np.int64)
    w = (t - i).astype(np.float32)
    ok = (i >= 0) & (i < x.shape[1] - 1)
    i = np.where(ok, i, 0)
    return (x[:, i] * (1 - w) + x[:, i + 1] * w) * ok


def search(film, fields, tempo, starts, check=None, batch=16):
    """Finds of the windows of the film that begin at `starts` (coarse values): [(start, place in the dub, quality)].
    film: [features of the film per pair], fields: [Field of the dub per pair]"""
    out = []
    for k in range(0, len(starts), batch):
        if check:
            check()
        some = starts[k:k + batch]
        z = together([f.look(np.stack([window(x, s, tempo) for s in some])) for x, f in zip(film, fields)])
        for s, row in zip(some, z):
            out += [(s, p - WIN, q) for p, q in peaks(row)]
    return out


def chain(finds, tempo, jump=JUMP):
    """The best way through the finds: both files go only forward, a change of the offset costs. Returns the finds on it."""
    if not finds:
        return []
    finds = sorted(finds)
    t = np.array([f[0] for f in finds], float)
    d = np.array([f[1] for f in finds]) / tempo                       # in the time of the film
    q = np.minimum(np.array([f[2] for f in finds]), 25.0) - NOISE
    off = d - t
    best, back = q.copy(), np.full(len(q), -1)
    for i in range(len(q)):
        m = np.searchsorted(t, t[i])
        if not m:
            continue
        dt = t[i] - t[:m]
        change = np.abs(off[i] - off[:m])
        cost = np.where(change <= 2.0 + 0.004 * dt, 0.35 * change, jump + 0.8 * np.log2(1 + change / COARSE))
        cost = np.where(d[i] - d[:m] < np.minimum(dt, 0) - 1, 1e9, cost)
        v = best[:m] - cost
        k = int(np.argmax(v))
        if v[k] > 0:
            best[i] += v[k]
            back[i] = k
    i = int(np.argmax(best))
    way = []
    while i >= 0:
        way.append(finds[i])
        i = back[i]
    return way[::-1]


def runs(way, tempo):
    """The way split where the offset changes: [[finds]]."""
    out = []
    for f in way:
        o = f[1] / tempo - f[0]
        if out:
            g = out[-1][-1]
            if abs(o - (g[1] / tempo - g[0])) <= 2.0 + 0.004 * (f[0] - g[0]):
                out[-1].append(f)
                continue
        out.append([f])
    return out


def leaning(way, tempo):
    """Roughly how much the speed is wrong when nearly every find is further away than the one before it: a window finds its place
    (the middle of it fits) although the speed is half a percent wrong. 0 = no such thing."""
    if len(way) < 8:
        return 0.0
    o = np.array([f[1] / tempo - f[0] for f in way])
    t = np.array([f[0] for f in way], float)
    k = min(5, len(way) // 3)
    s = (o[k:] - o[:-k]) / np.maximum(1, t[k:] - t[:-k])
    m = float(np.median(s))
    return m if abs(m) > 2e-4 and np.mean(np.abs(s - m) <= max(2e-4, 0.2 * abs(m))) >= 0.5 else 0.0


def trend(way, tempo):
    """The same seen from far: a window may also hold on to the strongest thing in it, then the offsets go up in stairs. Only a guess, to be
    tried out. 0 = they do not follow a line."""
    if len(way) < 8:
        return 0.0
    o = np.array([f[1] / tempo - f[0] for f in way])
    t = np.array([f[0] for f in way], float)
    k = len(way) // 2
    m = float(np.median((o[k:] - o[:-k]) / np.maximum(1, t[k:] - t[:-k])))
    left = o - m * t
    span = abs(m) * (t[-1] - t[0])
    return m if span > COARSE / 2 and np.median(np.abs(left - np.median(left))) < 0.1 * span else 0.0


def slope(way, tempo):
    """How much faster or slower the dub really is than `tempo`: (relative change, its uncertainty), from the longer runs."""
    num = den = 0.0
    left = []
    for r in runs(way, tempo):
        if len(r) < 6:
            continue
        t = np.array([f[0] for f in r], float)
        o = np.array([f[1] / tempo - f[0] for f in r])
        for _ in range(3):                           # the few mistaken ones out
            k = np.polyfit(t, o, 1)
            e = np.abs(o - np.polyval(k, t))
            ok = e <= max(0.6, 2.5 * float(np.median(e)))
            if ok.all() or ok.sum() < 5:
                break
            t, o = t[ok], o[ok]
        x = t - t.mean()
        num += float((x * (o - o.mean())).sum())
        den += float((x * x).sum())
        left += list(o - np.polyval(np.polyfit(t, o, 1), t))
    if not den:
        return 0.0, 1.0
    # neighbouring windows overlap: a quarter of them is independent
    return num / den, max(0.1, float(np.std(left))) * 2 / math.sqrt(den)
