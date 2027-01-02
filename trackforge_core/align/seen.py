"""A map of the film by its picture alone (0.36.0-dev.8): for two copies whose sound has nothing in common – a recording of a broadcast with only the
dub in it, or another mix of everything.

First only the key pictures of the good film are looked for in the whole dub, which is quick and already says how fast the dub is and which scenes
are where (rough). When it is the same film, the good film is read once more with about ten pictures a second, and every part gets its exact delay, the
small steps hidden in it and the places where it begins and ends (fine).

The picture says nothing about the sound of the dub: how that one lies over its own picture is measured along the map (along.py)."""
import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import picture
from . import evidence as ev
from . import search, sight
from .ear import COARSE
from .mapping import FOUND, FREE, SPEEDS, Join, Map, Part, _gains, _snap, levels

TOP, APART, LEAST = 6, 0.6, 0.35             # finds of one picture, s between them, and how alike they have to be
REACH, NEAR = 150.0, 4.0                     # s: pictures this far agree with each other about the offset; nearer ones are the same scene
LOOSE, SLIP = 0.06, 0.0012                   # s, and s per second of their distance
MOST_KEYS = 4000
AGREE = 0.25                                 # share of the neighbours that say the same offset when the speed is right …
LITTLE = 0.10                                # … and under this the two films have nothing in common
ENOUGH = 0.35                                # share of the film (or of the dub) that has to be proved by the pictures …
PROVES = 0.3                                 # … which is a part with so much evidence in a second
FEWEST = 24                                  # key pictures a film has to have
BIG = 1920 * 1200                            # a dub with a bigger picture is read with fewer pictures too
QUICK = 1280 * 800                           # of a film with a bigger picture only some stretches are decoded the second time:
LOOK, FEW, ROUND = 30.0, 4.5, 12.0           # so many s every so many s, and so many around every join
TORN, ROUNDS = 1.5, 5                        # s without a picture between two such stretches; how many times more of them may be read
WORTH = 1.5                                  # independent pictures in one second of a film at most
WINDOW, HOP, ASIDE = 4.0, 2.0, 3.0           # s: a piece of the curve, the distance of two, how far a step may hide in a part
WIDTH = 0.16                                 # s: a place known this well or better is clear
AGAIN, AGAIN_HOP, FAR = 5.0, 2.5, 100.0      # s: pieces of the film looked for once more, and how far from their neighbours in the dub
BETTER = 0.04                                # how much more alike they have to be there
POOR = 0.7                                   # a piece less alike than this (1 = as usual) may also be seen from another place of a wandering picture
GRID = 0.04                                  # s: step of a long search
BEGIN = 10.0                                 # s: a first or a last part shorter than this has to be clear
CLEAR = 8.0                                  # quality of a clear place (as in mapping)
ALSO = 0.85                                  # the speed by the frame rates of both files wins when so much of the best agreement speaks for it
LEAVE = 4.0                                  # times its uncertainty the speed has to be off before a usual one is left for it
TURNS = 5                                    # how many times the speed is put right at most
PAIR = 15.0, 60.0                            # s: places this far from each other say how the speed differs
SAME_SCENE = 1.0                             # evidence of a second that is no chance: the pictures belong together even when they do not say when exactly
WANDERS = 1.2                                # so many times better has a picture that wanders to explain the film
STEP, JITTER = 40.0, 0.012                   # cost of one more part along the curve, and how exactly a place is known (s)
LIKELY = 1.5                                 # sum of the likeness: places this near to the best one are possible too


def finds(k, t, ok, d, u, ok_d, top=TOP):
    """The places of the dub most like every picture of the film: [(number of the picture, time in the dub, likeness)]. k, d: rows of pictures, t, u: their
    times."""
    out = []
    near = max(1, int(round(APART / max(0.01, float(np.median(np.diff(u)))))))
    some = np.flatnonzero(ok)
    for i in range(0, len(some), 64):
        like = k[some[i:i + 64]] @ d.T
        like[:, ~ok_d] = -1
        for n, r in zip(some[i:i + 64], like):
            for _ in range(top):
                j = int(np.argmax(r))
                if r[j] < LEAST:
                    break
                out.append((int(n), float(u[j]), float(r[j])))
                r[max(0, j - near):j + near + 1] = -1
    return out


def finds_of(ks, t, oks, d, u, ok_d):
    """The same for several views of the same pictures (sight.Frames.places): [(number of the picture, time in the dub, likeness, view)]"""
    if len(ks) == 1:
        return [(*f, 0) for f in finds(ks[0], t, oks[0], d, u, ok_d)]
    found = [(*f, v) for v, (k, ok) in enumerate(zip(ks, oks)) for f in finds(k, t, ok, d, u, ok_d, TOP // 2)]
    out = []
    for f in sorted(found, key=lambda f: (f[0], -f[2])):
        same = [o for o in out[-TOP:] if o[0] == f[0]]
        if len(same) < TOP and all(abs(f[1] - o[1]) > APART for o in same):
            out.append(f)
    return out


def alike(k, ok, d, u, ok_d, far, n, at):
    """Likeness of the pictures n of the film and those of the dub at the times `at`; −1 = one of them says nothing."""
    j = np.clip(np.searchsorted(u, at), 1, len(u) - 1)
    best = np.full(len(n), -1.0)
    for i in (j - 1, j):
        good = (np.abs(u[i] - at) <= far) & ok_d[i] & ok[n]
        best[good] = np.maximum(best[good], np.einsum("ij,ij->i", k[n[good]], d[i[good]]))
    return best


def view(ks, oks, t, d, u, ok_d, n, at, around=0.0):
    """(k, ok) put together from the view that fits every picture best. n: numbers of the pictures, at: where they are in the dub; the others get the view of
    their neighbours. around: s in which the view does not change."""
    if len(ks) == 1:
        return ks[0], oks[0]
    far = max(0.05, 1.2 * float(np.median(np.diff(u))))
    r = np.array([np.maximum(0.0, alike(k, ok, d, u, ok_d, far, n, at)) for k, ok in zip(ks, oks)])
    if around:
        a, b = np.searchsorted(t[n], t[n] - around), np.searchsorted(t[n], t[n] + around)
        total = np.concatenate([np.zeros((len(r), 1)), np.cumsum(r, 1)], 1)
        r = total[:, b] - total[:, a]
    best = np.argmax(r, 0)
    i = np.clip(np.searchsorted(t[n], t), 1, len(n) - 1)
    i = np.where(np.abs(t[n][i - 1] - t) <= np.abs(t[n][i] - t), i - 1, i)
    best, k, ok = best[i], ks[0].copy(), oks[0].copy()
    for v in range(1, len(ks)):
        at = best == v
        k[at], ok[at] = ks[v][at], oks[v][at]
    return k, ok


def support(found, t, tempo, reach=REACH, near=NEAR):
    """For every find the share of the pictures around it that were found with the same offset, and how many they are."""
    i = np.array([f[0] for f in found])
    at = t[i]
    o = np.array([f[1] for f in found]) / tempo - at
    order = np.argsort(at, kind="stable")
    at, o, i = at[order], o[order], i[order]
    some = np.unique(at)
    share, count = np.zeros(len(found)), np.zeros(len(found), int)
    for n in range(len(at)):
        a, b = np.searchsorted(at, (at[n] - reach, at[n] + reach))
        far = np.abs(at[a:b] - at[n])
        fits = (far >= near) & (np.abs(o[a:b] - o[n]) <= LOOSE + SLIP * far)
        count[n] = len(np.unique(i[a:b][fits]))
        lo, hi = np.searchsorted(some, (at[n] - reach, at[n] + reach))
        share[n] = count[n] / max(1, hi - lo - 1)
    back = np.empty(len(order), int)
    back[order] = np.arange(len(order))
    return share[back], count[back]


def _agree(found, t, tempo):
    """Share of the neighbours that agree with the best find of every picture, on average."""
    if not found:
        return 0.0
    share, count = support(found, t, tempo)
    best = {}
    for f, s, c in zip(found, share, count):
        if c >= 2:
            best[f[0]] = max(best.get(f[0], 0.0), s)
    return float(sum(best.values())) / len({f[0] for f in found})


def find_speed(found, t, fps=None, step=None):
    """(tempo, [[tempo, share, 0]])"""
    wanted = [min(SPEEDS, key=lambda s: abs(s - fps[0] / fps[1]))] if fps and fps[0] and fps[1] else []
    tried = {}
    for v in dict.fromkeys(wanted + list(SPEEDS)):
        tried[v] = _agree(found, t, v)
        if step:
            step(len(tried) / len(SPEEDS))
    if max(tried.values()) < AGREE:
        last, some = -9.0, []                        # fewer pictures: every speed is tried
        for f in found:
            if f[0] in {s[0] for s in some[-3:]} or t[f[0]] - last >= 3.0:
                if not some or some[-1][0] != f[0]:
                    last = t[f[0]]
                if sum(s[0] == f[0] for s in some[-3:]) < 3:
                    some.append(f)
        for v in FREE:
            tried[float(v)] = _agree(some, t, float(v))
    best = max(tried, key=tried.get)
    if wanted and tried[wanted[0]] >= ALSO * tried[best]:
        best = wanted[0]                                 # 24 : 25 and 23.976 : 25 differ by a thousandth, a few pictures cannot tell them apart
    return best, [[float(v), round(s, 3), 0.0] for v, s in sorted(tried.items(), key=lambda x: -x[1])[:8]]


def rising(yes, no):
    """yes / no of every level of likeness, made so that it never falls: neighbours that do are put together (few pictures say little)."""
    out = []                                         # [yes, no, how many levels]
    for y, n in zip(yes, no):
        out.append([float(y), float(n), 1])
        while len(out) > 1 and out[-2][0] * out[-1][1] > out[-1][0] * out[-2][1]:
            last = out.pop()
            out[-1] = [v + w for v, w in zip(out[-1], last)]
    return np.concatenate([np.full(k, y / n) for y, n, k in out])


class Evidence:
    """How much the pictures say, moment by moment, that the dub belongs to the film with a given offset (the same questions as evidence.Evidence answers for
    the sound)."""
    talk_sd = 0.0

    def __init__(self, k, t, ok, d, u, ok_d, tempo, hold, views=()):
        """hold: [(number of a picture of the film, its time in the dub)] that certainly belong together. views: [(k, ok)] of a picture that wanders"""
        self.k, self.t, self.ok, self.d, self.u, self.ok_d, self.tempo, self.views = k, t, ok, d, u, ok_d, tempo, views
        self.n, self.m = int(t[-1] * COARSE) + COARSE, int(u[-1] / tempo * COARSE)
        gap = np.minimum(np.diff(t, prepend=t[0] - 1.0), np.diff(t, append=t[-1] + 1.0))
        self.weight = np.minimum(1.0, gap * WORTH)
        self.far = max(0.05, 1.2 * float(np.median(np.diff(u))))
        rng = np.random.default_rng(1)
        n, at = np.array([h[0] for h in hold]), np.array([h[1] for h in hold])
        few = rng.integers(0, len(n), min(20000, 20 * len(n)))
        same = self.like(n, at)
        aside = self.like(n[few], at[few] + rng.choice([-1, 1], len(few)) * rng.uniform(0.4, 6.0, len(few)))          # another moment of the same scene
        chance = self.like(rng.choice(np.flatnonzero(ok), 20000), rng.uniform(u[0], u[-1], 20000))
        self.edges = np.linspace(-0.5, 1.0, 31)

        def count(x):
            return np.convolve(np.pad(np.histogram(x[x > -1], self.edges)[0].astype(float), 1, "edge"), [0.25, 0.5, 0.25], "valid")
        no = (count(aside) + 0.5) / max(1, len(aside)) + (count(chance) + 0.5) / len(chance)
        no /= no.sum()
        yes = count(same)
        yes = (yes + 6 * no) / (yes.sum() + 6)               # where few pictures were seen it says little
        self.level = np.clip(np.log(0.9 * rising(yes, no) + 0.1), -2.5, 5.0)
        self.table = None                                    # for sweep
        gaps = np.flatnonzero(np.diff(t) > TORN)
        self.blocks = list(zip(t[np.concatenate([[0], gaps + 1])].tolist(), t[np.concatenate([gaps, [len(t) - 1]])].tolist()))      # [(from, to)] read without a break
        self.clear = float(np.median(same[same > -1])) if np.any(same > -1) else 0.0

    def read(self, a, b):
        """s between a and b that were read"""
        return sum(max(0.0, min(b, y) - max(a, x)) for x, y in self.blocks)

    def like(self, n, at):
        return alike(self.k, self.ok, self.d, self.u, self.ok_d, self.far, n, at)

    def slide(self, n, delay, offsets):
        """(offsets, how alike the pictures n of the film and the dub are on average when the delay is greater by every one of them)"""
        total, size = np.zeros(len(offsets)), 0.0
        for i in range(0, len(n), 64):                       # neighbours in the film together: only a little of the dub is compared with them
            some = n[i:i + 64]
            w = self.weight[some][:, None]
            size += float(w.sum())
            want = (self.t[some][:, None] - delay - offsets[None]) * self.tempo
            lo, hi = max(1, int(np.searchsorted(self.u, want.min()))), min(len(self.u) - 1, int(np.searchsorted(self.u, want.max())) + 1)
            if hi - lo < 2:
                continue
            like = self.k[some] @ self.d[lo - 1:hi + 1].T
            like[:, ~self.ok_d[lo - 1:hi + 1]] = 0.0
            j = np.clip(np.searchsorted(self.u, want), lo, hi)
            j = np.where(np.abs(self.u[j - 1] - want) <= np.abs(self.u[j] - want), j - 1, j)
            total += (np.where(np.abs(self.u[j] - want) <= self.far, like[np.arange(len(some))[:, None], j - lo + 1], 0.0) * w).sum(0)
        return offsets, total / max(size, 1e-9)

    def sweep(self, n, first, last, k=None):
        """(delay of the first value, how alike the pictures n are with the dub for every delay from there to `last` in steps of GRID). To GRID / 2."""
        if self.table is None or self.table[0] != self.tempo:
            want = np.arange(int(self.u[-1] / self.tempo / GRID) + 2) * GRID * self.tempo
            j = np.clip(np.searchsorted(self.u, want), 1, len(self.u) - 1)
            j = np.where(np.abs(self.u[j - 1] - want) <= np.abs(self.u[j] - want), j - 1, j)
            self.table = self.tempo, j, (np.abs(self.u[j] - want) <= self.far + GRID) & self.ok_d[j]
        _tempo, j, ok = self.table
        size = int((last - first) / GRID) + 1
        g = np.rint((self.t[n] - first) / GRID).astype(int)                # the delay number i is at the place g − i of the table
        lo, hi = max(0, int(g.min()) - size + 1), min(len(j), int(g.max()) + 1)
        y, w = np.zeros(size), self.weight[n]
        if hi > lo:
            like = (self.k if k is None else k)[n] @ self.d[j[lo:hi]].T
            like[:, ~ok[lo:hi]] = 0.0
            for row, at, v in zip(like, g, w):
                a, b = max(lo, at - size + 1), min(hi, at + 1)             # places of the table
                if b > a:
                    y[at - b + 1:at - a + 1] += v * row[a - lo:b - lo][::-1]
        return first, y / w.sum()

    def at(self, o, a=0, b=None):
        """(numbers of the pictures of the film between the coarse values a and b, evidence of every one for the offset o)"""
        lo, hi = np.searchsorted(self.t, (a / COARSE, (self.n if b is None else b) / COARSE))
        n = np.arange(lo, hi)
        r = self.like(n, (self.t[n] + o / COARSE) * self.tempo)
        return n, np.where(r > -1, self.level[np.clip(np.digitize(r, self.edges) - 1, 0, len(self.level) - 1)], 0.0) * self.weight[n]

    def of(self, o, a=0, b=None, speech=True):
        b = self.n if b is None else b
        out = np.zeros((b - a) // ev.TICK)
        n, e = self.at(o, a, b)
        at = ((self.t[n] * COARSE).astype(int) - a) // ev.TICK
        good = at < len(out)
        np.add.at(out, at[good], e[good])
        return out


def _usual(tempo):
    return min(abs(tempo / s - 1) for s in SPEEDS) < 1e-9


def rough(ks, t, oks, d, u, ok_d, fps=None, step=None):
    """(tempo, parts [(from, to, offset in coarse values)], other offsets worth trying, [[tempo, share, 0]], evidence of one second of the film) from key
    pictures; parts are None when it is another film. ks, oks: one or more views of them."""
    found = finds_of(ks, t, oks, d, u, ok_d)
    if step:
        step(0.5)
    if not found:
        return 1.0, None, None, [], 0.0
    tempo, tried = find_speed(found, t, fps)
    if tried[0][1] < LITTLE:
        return tempo, None, None, tried, 0.0
    sure = 1.0
    for _ in range(4):
        share, count = support(found, t, tempo)
        some = [(t[n] * COARSE, at * COARSE, search.NOISE + 20.0 * s) for (n, at, *_r), s, c in zip(found, share, count) if c >= 2]
        way = search.chain(some, tempo)
        s, sure = search.slope(way, tempo)
        if not way or abs(s) < max(1e-6, (LEAVE if _usual(tempo) else 2) * sure) or abs(s) > 0.003:
            break
        tempo *= 1 + s
    if not way:
        return tempo, None, None, tried, 0.0
    tempo = _snap(tempo, sure)
    number = {float(x) * COARSE: i for i, x in enumerate(t)}
    hold = [(number[s], p / COARSE) for s, p, _q in way]
    k, ok = ks[0], oks[0]
    if len(ks) > 1:
        n, at = np.array([h[0] for h in hold]), np.array([h[1] for h in hold])
        i = np.clip(np.searchsorted(n, np.arange(len(t))), 1, len(n) - 1)
        i = np.where(np.abs(t[n[i - 1]] - t) <= np.abs(t[n[i]] - t), i - 1, i)                # every picture at the offset of its nearest neighbour
        k, ok = view(ks, oks, t, d, u, ok_d, np.arange(len(t)), at[i] + (t - t[n[i]]) * tempo)
    e = Evidence(k, t, ok, d, u, ok_d, tempo, hold)
    share, count = support(found, t, tempo, reach=45.0, near=1.0)
    offsets = {round(2 * float(np.median([f[1] / tempo - f[0] for f in r]))) / 2 for r in search.runs(way, tempo)}
    offsets |= {round(2 * (at / tempo - t[n]) * COARSE) / 2 for (n, at, *_r), s, c in zip(found, share, count) if c >= 3}
    rows = ev.settle(e, ev.second_pass(e, offsets, outside=ev.CHANGE))
    return tempo, rows, offsets, tried, sum(float(e.of(o, a, b).sum()) for a, b, o in rows) / max(1.0, float(t[-1]))


def curve(e, a, b, delay, aside=ASIDE, window=WINDOW, hop=HOP):
    """Where the dub really is along one part (s of the film a … b): [(middle of the piece, offset against the delay in s, quality)]. The offset is the middle
    of the places that fit equally well; a still scene fits at many of them, then it is not clear."""
    out = []
    grid = np.arange(-aside, aside + 0.001, 0.02)
    times = []
    for x, y in e.blocks:
        x, y = (max(a, x), min(b, y)) if len(e.blocks) > 1 else (a, b)
        times += list(np.arange(x, y - window + 1e-6, hop)) if y - x >= window else [max(0.0, (x + y) / 2 - window / 2)] if y - x >= min(window / 2, b - a) else []
    for at in times:
        lo, hi = np.searchsorted(e.t, (max(a, at), min(b, at + window)))
        n = np.arange(lo, hi)
        n = n[e.ok[n]]
        mid = at + window / 2
        if len(n) < 6:
            out.append((float(mid), 0.0, 0.0))
            continue
        x, y = e.slide(n, delay, grid)
        k = int(np.argmax(y))
        x2, y2 = e.slide(n, delay, x[k] + np.arange(-0.1, 0.1001, 0.005))
        best = max(float(y[k]), float(y2.max()))
        least = best - max(0.004, 0.15 * (best - float(np.median(y))))
        fits = np.concatenate([x[y >= least], x2[y2 >= least]])
        near = x2[y2 >= least] if np.any(y2 >= least) else fits
        width = max(0.01, float(fits.max() - fits.min()))
        out.append((float(mid), float((near.min() + near.max()) / 2), min(40.0, CLEAR * WIDTH / width) * (best > 0.2)))
    return out


def proved(e, p, window=WINDOW):
    """The curve of a finished part: [[place, offset in s, quality]]. A scene in which little moves does not say when exactly, only that it is the same one – then
    the offset is 0 when the delay of the part is one of those that fit."""
    out = []
    for at, off, q in curve(e, p.a, p.b, p.delay, 0.3):
        if q < CLEAR:
            n = np.arange(*np.searchsorted(e.t, (max(p.a, at - window / 2), min(p.b, at + window / 2))))
            n = n[e.ok[n]]
            if len(n) >= 6:
                x, y = e.slide(n, p.delay, np.arange(-0.3, 0.301, 0.02))
                here, best = float(y[len(y) // 2]), float(y.max())
                much = float(e.of(-p.delay * COARSE, int(max(p.a, at - window / 2) * COARSE), int(min(p.b, at + window / 2) * COARSE)).sum())
                if here >= best - max(0.01, 0.2 * (best - float(np.median(y)))) and much >= SAME_SCENE * window:
                    off, q = 0.0, CLEAR
        out.append([round(at, 2), round(off, 5), round(q, 1)])
    return out


def whole(e, a, b, delay, most=1500):
    """The offset of a whole part against the delay (s), from its pictures together."""
    n = np.arange(*np.searchsorted(e.t, (a, b)))
    n = n[e.ok[n]]
    if len(n) < 6:
        return 0.0
    x, y = e.slide(n[np.unique(np.linspace(0, len(n) - 1, most).astype(int))], delay, np.arange(-0.12, 0.1201, 0.005))
    best = float(y.max())
    fits = x[y >= best - max(5e-4, 0.15 * (best - float(y[0] + y[-1]) / 2))]
    return float((fits.min() + fits.max()) / 2) if fits.max() - fits.min() <= WIDTH else 0.0


def again(e, rows):
    """Pieces of the film that fit better somewhere else near the places of their neighbours: [(from, offset, 9)] in coarse values. A few seconds of pictures in a
    row are much clearer than single ones."""
    out = []
    count = max(1, int(round(0.15 / max(0.01, float(np.median(np.diff(e.t)))))))           # seven pictures a second are enough
    for at in np.arange(0.0, max(0.1, e.n / COARSE - AGAIN), AGAIN_HOP):
        lo, hi = np.searchsorted(e.t, (at, at + AGAIN))
        n = np.arange(lo, hi, count)
        n = n[e.ok[n]]
        if len(n) < 6 or len(e.blocks) > 1 and e.read(at, at + AGAIN) < 0.7 * AGAIN:
            continue
        mid = (at + AGAIN / 2) * COARSE
        k = min(range(len(rows)), key=lambda i: max(rows[i][0] - mid, mid - rows[i][1], 0))
        near = [-rows[i][2] / COARSE for i in (k - 1, k, k + 1) if 0 <= i < len(rows)]
        first, y = e.sweep(n, min(near) - FAR, max(near) + FAR)
        now = float(e.slide(n, -rows[k][2] / COARSE, np.array([-0.02, 0.0, 0.02]))[1].max())
        if e.views and now < POOR * e.clear:
            best = max(((e.sweep(n, min(near) - FAR, max(near) + FAR, k_)[1], k_, ok_) for k_, ok_ in e.views), key=lambda v: v[0].max())
            if best[0].max() > max(0.4, y.max(), now) + BETTER:
                y, e.k[lo:hi], e.ok[lo:hi] = best[0], best[1][lo:hi], best[2][lo:hi]
        i = int(np.argmax(y))
        if y[i] > max(0.4, now + BETTER):
            base = first + i * GRID
            x, y = e.slide(n, base, np.arange(-GRID, GRID + 0.001, 0.01))
            good = x[y >= y.max() - 0.002]
            out.append((int(at * COARSE), -(base + float(good.min() + good.max()) / 2) * COARSE, 9.0))
    return out


def ends(e, rows):
    """The dub may have something of its own before the film begins and after it ends (an advert, another logo) at the same time as the film: what speaks against
    a first or a last part at its edge does not belong to it, and a short one has to be clear."""
    rows = list(rows)
    for last in (False, True):
        while rows:
            a, b, o = rows[-1 if last else 0]
            v = e.of(o, a, b)
            c = np.cumsum(v[::-1] if last else v)
            k = int(np.argmin(c)) if len(c) else 0
            cut = (k + 1) * ev.TICK if len(c) and c[k] < -ev.CHANGE / 3 else 0
            a, b = (a, b - cut) if last else (a + cut, b)
            if len(rows) > 1 and (b - a < 2 * ev.TICK or b - a < BEGIN * COARSE and float(e.of(o, a, b).sum()) < 2 * ev.CHANGE):
                rows.pop(-1 if last else 0)
                continue
            rows[-1 if last else 0] = (a, b, o)
            break
    return rows


def border(e, p, q, reach=8.0):
    """Where part p of the film goes over to part q: (end of p, earliest and latest possible place), in s. q begins as much later as its delay is greater."""
    lost = max(0.0, q.delay - p.delay)
    lo, hi = max(p.a + 0.1, p.b - reach), min(q.b - lost - 0.1, p.b + reach)
    if hi - lo < 0.2:
        return p.b, p.b, p.b
    i, j = np.searchsorted(e.t, (lo, hi + lost))
    n = np.arange(i, j)
    if len(n) < 4:
        return p.b, lo, hi
    t = e.t[n]
    w = np.minimum(0.5, np.diff(t, append=t[-1] + 0.1)) * 10                # a picture that stands for a longer time counts more
    one, two = (w * np.maximum(0.0, e.like(n, (t - x.delay) * e.tempo)) for x in (p, q))
    cuts = np.concatenate([t[t <= hi], [hi]])
    first = np.concatenate([[0.0], np.cumsum(one)])[np.searchsorted(t, cuts)]
    rest = np.concatenate([np.cumsum(two[::-1])[::-1], [0.0]])[np.searchsorted(t, cuts + lost - 1e-6)]
    total = first + rest
    k = int(np.argmax(total))
    near = np.flatnonzero(total >= total[k] - LIKELY)
    return float(cuts[k]), float(cuts[near[0]]), float(cuts[near[-1]])


def fits(e, parts, tempo, tries=1200):
    """Evidence of all parts together when the dub has the speed `tempo`: every part at the delay that suits it best, and something off for every one that
    does not go on with the delay of the one before it. parts: [(from, to, delay)] as they were found with the speed e.tempo."""
    total, steps, before = 0.0, 0, None
    for a, b, delay in parts:
        n = np.arange(*np.searchsorted(e.t, (a, b)))
        n = n[e.ok[n]]
        if len(n) < 6:
            continue
        n = n[np.unique(np.linspace(0, len(n) - 1, tries).astype(int))]
        mid = (a + b) / 2
        d = delay + (mid - delay) * (1 - e.tempo / tempo)      # the middle of the part stays where it was in the dub
        best = None
        for x in np.arange(-0.24, 0.2401, 0.03):
            r = e.like(n, (e.t[n] - d - x) * tempo)
            much = float((np.where(r > -1, e.level[np.clip(np.digitize(r, e.edges) - 1, 0, len(e.level) - 1)], 0.0) * e.weight[n]).sum()) * max(1.0, (b - a) * WORTH / max(1e-9, float(e.weight[n].sum())))
            if best is None or much > best[0]:
                best = much, d + x
        total, steps = total + best[0], steps + (before is not None and abs(best[1] - before) > 0.045)
        before = best[1]
    return total - ev.CHANGE * steps


def usual_speed(e, parts):
    """The usual speed the pictures of the whole film agree with, or the one that was found when they agree with it clearly better. The pictures of one scene say
    where they are only to a few hundredths of a second, so the slope of a short part can be wrong by a thousandth – as much as two usual speeds differ."""
    near = [s for s in SPEEDS if abs(s / e.tempo - 1) < 0.0025]
    if not near:
        return e.tempo
    said = {s: fits(e, parts, s) for s in dict.fromkeys([*near, e.tempo])}
    best = max(near, key=said.get)
    return best if _usual(e.tempo) or said[best] >= said[e.tempo] - ev.CHANGE else e.tempo


def lean(curves):
    """How the offset changes along the parts because the speed is not exact: (s per second of the film, its uncertainty, on the safe side) from pairs of places that
    are not far from each other – most of them have no step of the offset between them, so a step hidden in a part does not look like another speed.
    curves: clear places [(s, offset, quality)] of every part."""
    slope, long = [], 0.0
    for c in curves:
        if len(c) < 10:
            continue
        x, y = np.array([(p[0], p[1]) for p in c]).T
        i, j = np.triu_indices(len(x), 1) if len(x) <= 400 else [v.ravel() for v in np.broadcast_arrays(np.arange(len(x) - 30)[:, None], np.arange(len(x) - 30)[:, None] + np.arange(5, 31))]
        far = (x[j] - x[i] >= PAIR[0]) & (x[j] - x[i] <= PAIR[1])
        slope.append((y[j] - y[i])[far] / (x[j] - x[i])[far])
        long += float(x[-1] - x[0])
    s = np.concatenate(slope) if slope else np.zeros(0)
    if len(s) < 10:
        return 0.0, 1.0
    middle = float(np.median(s))
    return middle, 1.85 * float(np.median(np.abs(s - middle))) / math.sqrt(max(1.0, long / 25.0))


def _taken(tempo, sure):
    """A usual speed when the measured one may be it: in a short film the pictures do not say it to a few millionths."""
    near = min(SPEEDS, key=lambda s: abs(tempo / s - 1))
    return near if abs(tempo / near - 1) <= 3 * sure else _snap(tempo, sure)


def fine(e, rows, offsets=(), check=None):
    """(tempo, [Part], [Join]) from a rough map and about ten pictures a second. rows: [(from, to, offset)] in coarse values; offsets: others worth trying."""
    rows = ev.settle(e, ev.second_pass(e, {r[2] for r in rows} | set(offsets), outside=ev.CHANGE))
    for _ in range(4):
        if check:
            check()
        new = ev.worth(e, again(e, rows), rows)
        now = ev.settle(e, ev.second_pass(e, {r[2] for r in rows} | set(new), outside=ev.CHANGE)) if new else rows
        if now == rows:
            break
        rows = now
    rows = ends(e, rows)
    parts = [(a / COARSE, b / COARSE, -o / COARSE) for a, b, o in rows]
    new = usual_speed(e, parts)
    parts, e.tempo = [(a, b, d + ((a + b) / 2 - d) * (1 - e.tempo / new)) for a, b, d in parts], new
    for turn in range(TURNS + 1):
        out, num, den, curves, left = [], 0.0, 0.0, [], []
        for a, b, delay in parts:
            c = curve(e, a, b, delay, ASIDE if not turn else 0.3)
            good = [x for x in c if x[2] >= CLEAR]
            curves.append(good)
            lv = levels(good, STEP, JITTER, 0.01)
            for n, (i, off) in enumerate(lv):
                u = a if n == 0 else (good[i - 1][0] + good[i][0]) / 2
                v = b if n == len(lv) - 1 else (good[lv[n + 1][0] - 1][0] + good[lv[n + 1][0]][0]) / 2
                own = [[round(x[0], 2), round(x[1] - off, 5), round(x[2], 1)] for x in c if u <= x[0] < v or len(lv) == 1]
                more = whole(e, u, v, delay + off)
                off, own = off + more, [[x, round(y - more, 5), z] for x, y, z in own]
                clear = [x for x in own if x[2] >= CLEAR and abs(x[1]) < 0.1]
                if len(clear) >= 10:
                    x, y = np.array([v[0] for v in clear]), np.array([v[1] for v in clear])
                    num, den = num + float(((x - x.mean()) * (y - y.mean())).sum()), den + float(((x - x.mean()) ** 2).sum())
                    left += (y - np.median(y)).tolist()
                out.append(Part(u, v, delay + off, round(float(np.median([x[2] for x in own])), 1) if own else 0.0, len(clear), len(own), own))
        joined = []
        for p in out:
            if joined and abs(p.delay - joined[-1].delay) < 0.015 and p.a - joined[-1].b < 0.1:
                q = joined[-1]
                q.curve += [[x, round(y + p.delay - q.delay, 5), z] for x, y, z in p.curve]
                q.b, q.clear, q.points = p.b, q.clear + p.clear, q.points + p.points
            else:
                joined.append(p)
        slope, sure = lean(curves)
        if abs(slope) > 2 * sure:                            # a leaning part was described by steps: they have to go first
            wrong = -slope
        elif den:                                            # two: the neighbours are from the same scene
            wrong, sure = -num / den, 2 * max(JITTER, 1.5 * float(np.median(np.abs(left)))) / math.sqrt(den)
        else:
            wrong, sure = 0.0, 1.0
        if check:
            check()
        longest = max(p.b - p.a for p in joined)
        # the first turn looks three seconds around every place and seldom sees it clearly enough to say anything about the speed
        if turn == TURNS or (abs(wrong) * longest < 0.004 or _usual(e.tempo) and abs(wrong) < max(4e-5, 3 * sure) if sure < 1.0 else turn):
            break
        new = _taken(e.tempo * (1 + wrong), sure) if sure < 1.0 else e.tempo
        parts = [(p.a, p.b, p.delay + ((p.a + p.b) / 2 - p.delay) * (1 - e.tempo / new)) for p in joined]
        e.tempo = new
    joins = []
    for p, q in zip(joined, joined[1:]):
        lost = max(0.0, q.delay - p.delay)
        at, early, late = border(e, p, q)
        p.b, q.a = at, at + lost
        joins.append(Join(at, q.a, (at - p.delay) * e.tempo, (q.a - q.delay) * e.tempo, early, late, 0.0, "picture" if late - early <= 0.35 else "sound"))
    return e.tempo, joined, joins


def places(rows, film):
    """Stretches of the film that have to be seen to measure a rough map [(from, to) in s]: around its joins, short parts as a whole, and a few seconds every
    LOOK s of the long ones."""
    out = []
    for a, b in rows:
        if b - a <= 2 * ROUND + LOOK:
            out.append((a - ROUND / 2, b + ROUND / 2))
            continue
        out += [(a - ROUND, a + ROUND), (b - ROUND, b + ROUND)]
        out += [(x, x + FEW) for x in np.arange(a + ROUND + LOOK / 2, b - ROUND - FEW, LOOK)]
    return merged(out, film)


def merged(spans, film):
    out = []
    for a, b in sorted((max(0.0, a), min(film, b)) for a, b in spans):
        if out and a - out[-1][1] < 2.0:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        elif b - a > 0.2:
            out.append((a, b))
    return out


def unread(e, parts, joins, film):
    """Stretches that have to be read as well: around the joins when the place may be in them, around the pictures that do not belong where the map has them,
    and what is before the first and after the last part when they begin or end where the reading did: [(from, to)] in s."""
    out = []
    for p in parts:
        for n, (x, y) in enumerate(e.blocks):
            a, b = max(x, p.a + 0.5), min(y, p.b - 0.5)
            if b - a >= FEW / 2 and float(e.of(-p.delay * COARSE, int(a * COARSE), int(b * COARSE)).sum()) < PROVES * (b - a):
                out += [(u, v) for u, v in ((e.blocks[n - 1][1] if n else 0.0, x), (y, e.blocks[n + 1][0] if n + 1 < len(e.blocks) else film)) if TORN < v - u <= LOOK + 2 * ROUND]
    for at in (parts[0].a, parts[-1].b):
        for (_x, a), (b, _y) in zip([(0.0, 0.0), *e.blocks], [*e.blocks, (film, film)]):
            if b - a > TORN and a - 0.5 <= at <= b + 0.5:
                out.append((max(a, at - LOOK), min(b, at + LOOK)))
    for p, q, j in zip(parts, parts[1:], joins):
        for d in {0.0, max(0.0, q.delay - p.delay)}:
            lo, hi = (min(j.early, j.a) if j.early is not None else j.a) + d - 1.0, (max(j.late, j.a) if j.late is not None else j.a) + d + 1.0
            for (_x, a), (b, _y) in zip([(0.0, 0.0), *e.blocks], [*e.blocks, (film, film)]):
                if b - a > TORN and min(b, hi) - max(a, lo) > 0:
                    out += [(a, b)] if b - a <= LOOK + 2 * ROUND else [(x, x + FEW) for x in np.linspace(a, b, 10)[1:-1]]
    return merged(out, film)


def find(ctx, good, dub, tmp, fps=None, film=0.0, length=0.0):
    """(Map of the good film in the dub by their pictures, the part of the picture they have in common as cuts.Eyes.boxes) – status not_found = another film, or
    nothing to be seen. film, length: seconds of both files. Reads the key pictures of the good film and all of the dub, and the good film once more when it
    is the same one."""
    m = Map(film=film, dub=length)
    info = picture.video_info(ctx, good), picture.video_info(ctx, dub)
    if not all(info):
        return m, None
    ctx.emit("seen.look", part="rough")
    with ThreadPoolExecutor(max_workers=2) as two, ctx.span(0.0, 0.4):
        keys = two.submit(sight.watch, ctx, good, tmp, sight.KEYS)
        rest = two.submit(sight.watch, ctx, dub, tmp, sight.SOME if info[1][0] * info[1][1] > BIG else sight.ALL, length)
        (t, x), (u, y) = keys.result(), rest.result()
    if len(t) < FEWEST or len(u) < 10 * FEWEST:
        return m, None
    frames = sight.Frames(sight.bars(x), info[0], sight.bars(y), info[1])
    a, b, like, how = sight.common_part(x, y, frames, spacing=float(np.median(np.diff(u))))
    ctx.emit("seen.frame", alike=round(like, 3), wide=round(how[0], 3), high=round(how[1], 3), x=round(how[2], 3), y=round(how[3], 3))
    if a is None:
        return m, None
    best = None
    for boxes, b in (([a], b), frames.places(*how)):         # the same part of the picture all the time, or one that wanders
        ctx.check()
        if not boxes:
            break
        eye = sight.Eye((x, boxes), (y, [b]))
        ks, oks = zip(*(eye.see(0, x, v) for v in range(len(boxes))))
        d, ok_d = eye.see(1, y)
        if oks[0].sum() < FEWEST:
            break
        tempo, rows, offsets, tried, much = rough(ks, t, oks, d, u, ok_d, fps)
        ctx.emit("seen.rough", tempo=round(tempo, 6), parts=len(rows or []), views=len(boxes), evidence=round(much, 3), tried=tried[:3])
        m.tried = m.tried or tried
        if rows and (best is None or much > WANDERS * best[0]):
            best = much, tempo, rows, offsets, tried, (boxes, b), eye, d, ok_d
    if best is None:
        return m, None
    _much, tempo, rows, offsets, m.tried, common, eye, d, ok_d = best
    spans = places([(a_ / COARSE, b_ / COARSE) for a_, b_, _o in rows], film) if info[0][0] * info[0][1] > QUICK else []
    if sum(b_ - a_ for a_, b_ in spans) > 0.5 * film:
        spans = []
    with ctx.span(0.4, 0.9):
        t, x = sight.glance(ctx, good, spans) if spans else sight.watch(ctx, good, tmp, sight.SOME, film)
    for turn in range(ROUNDS):
        ks, oks = zip(*(eye.see(0, x, v) for v in range(len(common[0]))))
        hold = [(n, (t[n] + o / COARSE) * tempo) for a_, b_, o in rows for n in range(*np.searchsorted(t, (a_ / COARSE + 1, b_ / COARSE - 1)))]
        if len(hold) < (2 if spans else 10) * FEWEST:
            return m, None
        k, ok = view(ks, oks, t, d, u, ok_d, np.array([h[0] for h in hold]), np.array([h[1] for h in hold]), 0.35)
        e = Evidence(k, t, ok, d, u, ok_d, tempo, hold, list(zip(ks, oks)) if len(ks) > 1 else ())
        tempo, parts, joins = fine(e, rows, offsets, ctx.check)
        more = unread(e, parts, joins, film) if spans and turn < ROUNDS - 1 else []
        ctx.emit("seen.fine", parts=len(parts), read=round(float(sum(b_ - a_ for a_, b_ in e.blocks)), 1), more=round(float(sum(b_ - a_ for a_, b_ in more)), 1))
        if not more:
            break
        with ctx.span(0.9, 0.95):
            t, x = sight.together([(t, x), sight.glance(ctx, good, more)])
        offsets = set(offsets) | {r[2] for r in rows}
        rows = [(int(p.a * COARSE), int(p.b * COARSE), round(-2 * p.delay * COARSE) / 2) for p in parts]
    sure = sum(p.b - p.a for p in parts if float(e.of(-p.delay * COARSE, int(p.a * COARSE), int(p.b * COARSE)).sum()) >= PROVES * min(p.b - p.a, max(1.0, e.read(p.a, p.b))))
    m.share = round(sure / max(1.0, min(film, length / tempo)), 3)
    ctx.progress(1.0)
    if m.share < ENOUGH:
        return m, None
    first, last = parts[0], parts[-1]
    if abs(first.a - max(0.0, first.delay)) <= 0.5:
        first.a = max(0.0, first.delay)
    end = min(film, last.delay + length / tempo)
    if abs(last.b - end) <= 1.0:
        last.b = end
    _gains(e, parts)
    for p in parts:
        p.curve = proved(e, p)
        p.clear, p.points = sum(c[2] >= CLEAR for c in p.curve), len(p.curve)
    m.status, m.tempo, m.parts, m.joins, m.clear = FOUND, tempo, parts, joins, round(e.clear, 3)
    return m, common
