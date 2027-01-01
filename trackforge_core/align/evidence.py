"""How much the sound says for an offset in every moment, and the parts of the film that follow from it.

Two versions of a film differ by whole scenes: where the dub has less than the film, the offset falls by exactly the length of the
missing scene, where it has more, the offset rises. second_pass finds the order of the offsets that explains the sound of the
whole film best; the offsets to choose from come from the first search (search.chain) and from looking again, in shorter pieces
and by the speech, at everything that is not explained yet."""
import math

import numpy as np

from .ear import BANDS, COARSE
from .search import Field, groups, peaks, runs, together, window, WIN

CHANGE = 14.0                                # evidence (natural logarithm) needed for one more part
BACK = 4                                     # times as much for a part between two parts with the same offset
BRIEF = 30 * COARSE                          # … and twice as much for a part shorter than this
TICK = 5                                     # coarse values in one step of the second pass: 0.1 s
LEVELS = ((0.0, 0.4), (1.5, 0.2), (3.0, 0.2), (6.0, 0.2))      # how clear a second of sound may be, and how often it is
MOST = 6.0                                   # evidence of one second at most
TALK_LEVELS, TALK_MOST = ((0.0, 0.3), (1.0, 0.4), (2.0, 0.3)), 2.0


def retimed(x, tempo):
    """Features of the dub in the time of the film."""
    if abs(tempo - 1) < 1e-9:
        return x
    return window(x, 0, 1 / tempo, int(x.shape[1] / tempo))


class Evidence:
    """How much the sound says, moment by moment, that the dub belongs to the film with a given offset."""

    def __init__(self, film, dub, talks, way, tempo, seed=1):
        """film, dub: [features per pair], the dub already in the time of the film; talks: (film, dub) – talk(); way: finds that
        hold (chain)"""
        self.film, self.dub = film, dub
        self.busy = [((x * x).sum(0), (y * y).sum(0)) for x, y in zip(film, dub)]
        self.n, self.m = film[0].shape[1], dub[0].shape[1]
        self.talks = talks
        rng = np.random.default_rng(seed)
        hold = [(max(0, int(s)), min(self.n, int(s) + WIN), int(round(p / tempo - s))) for s, p, _q in way]
        chance = []                                  # places where nothing belongs together
        for _ in range(80):
            a = int(rng.integers(0, max(1, self.n - 1000)))
            chance.append((a, min(self.n, a + 1000), int(rng.integers(-a, max(-a + 1, self.m - a - 1000)))))

        def seconds(of, places):
            at = [(o, np.arange(a + COARSE // 2, b - COARSE // 2, COARSE)) for a, b, o in places if b - a > COARSE]
            return np.concatenate([of(o, t) for o, t in at], axis=1) if at else np.zeros((len(of(0, np.zeros(1, int))), 2))
        no, yes = seconds(self._sound, chance), seconds(self._sound, hold or chance)
        self.noise, self.scale = no.mean(1), no.std(1) + 1e-9
        gain = np.maximum(0, (yes.mean(1) - self.noise) / self.scale)
        cov = np.atleast_2d(np.cov((no - self.noise[:, None]) / self.scale[:, None])) + 0.05 * np.eye(len(gain))
        use = np.ones(len(gain), bool)
        while True:                                  # a signal that only disturbs is left out
            w = np.zeros(len(gain))
            if use.any():
                w[use] = np.linalg.solve(cov[np.ix_(use, use)], gain[use])
            if (w >= 0).all():
                break
            use &= w > 0
        self.weight = (w if w.any() else np.ones(len(gain))) / self.scale
        sums = self.weight @ (no - self.noise[:, None])
        self.sd = float(np.std(sums)) + 1e-9
        self.idle = float(np.mean(_judge(sums / self.sd, LEVELS, MOST)))
        self.clear = float(np.mean(self.weight @ (yes - self.noise[:, None]))) / self.sd                # of a second on average
        self.talk_sd = self.talk_idle = self.talk_clear = 0.0
        self.talk_lag = 0                            # the voices of the dub are a little later than the original ones
        if talks is not None:
            if hold:
                by = {}
                for self.talk_lag in range(-10, 21):
                    by[self.talk_lag] = float(np.mean(seconds(self._both, hold)))
                self.talk_lag = max(by, key=by.get)
            no, yes = seconds(self._both, chance)[0], seconds(self._both, hold or chance)[0]
            sd = float(np.std(no)) * 1.25 + 1e-9                                                          # neighbouring seconds are alike
            self.talk_clear = float(np.mean(yes)) / sd
            if self.talk_clear > 0.3:
                self.talk_sd, self.talk_idle = sd, float(np.mean(_judge(no / sd, TALK_LEVELS, TALK_MOST)))

    def _sum(self, x, y, o, at):
        """Sum of the products x[…, t] · y[…, t + o] in the second around every moment `at` (coarse values of the film)."""
        h = COARSE // 2
        lo, hi = int(at[0]) - h, int(at[-1]) + h
        v = np.zeros(hi - lo + 1)
        u, w = max(lo, -o, 0), min(hi, y.shape[-1] - o, x.shape[-1])
        if w > u:
            p = x[..., u:w] * y[..., u + o:w + o] if x.ndim == 1 else np.einsum("ij,ij->j", x[:, u:w], y[:, u + o:w + o])
            v[u - lo + 1:w - lo + 1] = p
        c = np.cumsum(v)
        return c[at + h - lo] - c[at - h - lo]

    def _sound(self, o, at):
        """For every pair the sound of the second around `at` in standard deviations of a chance match. An offset between two values
        is seen by both of them."""
        k = math.floor(o)
        if o - k > 0.25:
            return (self._sound(k, at) + self._sound(k + 1, at)) / math.sqrt(2)
        out = []
        for x, y, (bx, by) in zip(self.film, self.dub, self.busy):
            out.append(self._sum(x, y, k, at) / np.sqrt(np.maximum(self._sum(bx, by, k, at), 0) / BANDS + 0.15 * BANDS * COARSE))
        return np.stack(out)

    def _both(self, o, at):
        x, y = self.talks
        return self._sum(x[0], y[0], int(round(o)) + self.talk_lag, at)[None]

    def _weigh(self, sound, both):
        e = _judge((np.tensordot(self.weight, sound, 1) - float(self.weight @ self.noise)) / self.sd, LEVELS, MOST) - self.idle
        if both is not None:
            e = e + _judge(both / self.talk_sd, TALK_LEVELS, TALK_MOST) - self.talk_idle
        return e * TICK / COARSE

    def of(self, o, a=0, b=None, speech=True):
        """Evidence for the offset o (coarse values, dub − film; whole or a half) in every step between a and b; 0 = says nothing."""
        b = self.n if b is None else b
        t = a + np.arange((b - a) // TICK) * TICK + TICK // 2
        if not len(t):
            return np.zeros(0)
        e = self._weigh(self._sound(o, t), self._both(o, t)[0] if self.talk_sd and speech else None)
        return np.where((t + o >= 0) & (t + o < self.m), e, 0.0)


def _judge(x, levels, most):
    """x: a second of sound in standard deviations of a chance one → evidence (natural logarithm of the odds)"""
    return np.minimum(most, np.log(sum(p * np.exp(np.minimum(60.0, d * x - d * d / 2)) for d, p in levels)))


def second_pass(ev, offsets, change=CHANGE, outside=None):
    """The best order of the offsets over the whole film: [(from, to, offset)] in coarse values; between two parts the film may
    have something the dub has not (the offset falls by exactly that much) or the other way round (it rises). outside: what it costs that
    the dub has something else at the beginning or at the end of the film (None = it has not)."""
    offs = sorted(set(round(2 * float(o)) / 2 for o in offsets))
    j = len(offs)
    n = ev.n // TICK
    o = np.array(offs)
    e = np.empty((n, j), np.float32)                                                        # step, offset
    for q, x in enumerate(offs):
        e[:, q] = ev.of(x, 0, n * TICK)
    stop = np.minimum(n, np.maximum(1, (ev.m - o) // TICK)).astype(int)                     # the last step of every offset inside of the dub
    # a part before this one: with a lower offset (the dub has something more there) it ended at this place of the film, with a higher
    # one (the film has something more) at this place of the dub. Offsets that are the same in whole steps make one group.
    place, of = np.unique(np.rint(o / TICK).astype(int), return_inverse=True)
    start = np.flatnonzero(np.diff(of, prepend=-1))
    place = place - place[0]
    g = np.arange(len(place))
    far = np.diff(place)                                                                    # steps after which a group meets what the next higher one had
    line, whose = np.full(int(place[-1]), -1e9), np.zeros(int(place[-1]), np.int16)         # what is on its way between them, and which offset it was
    low_end = place[:-1]
    back = np.full((n + 1, j), -1, np.int16)                                                # −1 = goes on, −2 = begins here, otherwise the part before
    best, top, whom = np.zeros(j), np.zeros(len(g)), start.astype(np.int16)                 # of every offset; of every group, and which one it is
    high, by = np.full(len(g), -1e9), np.zeros(len(g), np.int16)                            # the best of all the higher groups at a place of the dub
    ended, most, was = np.zeros(j), (-np.inf, 0, 0), np.zeros(j, bool)
    for k in range(1, n + 1):
        t = (k - 1) * TICK + o
        inside = (t >= -TICK) & (t <= ev.m)
        if len(far):
            at = low_end + k % far
            high[:-1], by[:-1] = line[at], whose[at]
            own = top[1:] >= high[1:]
            line[at], whose[at] = np.where(own, top[1:], high[1:]), np.where(own, whom[1:], by[1:])
        low = np.maximum.accumulate(top)
        i = whom[np.maximum.accumulate(np.where(top >= low, g, 0))]
        v = np.maximum(low, high)[of] - change
        i = np.where(high > low, by, i)[of]
        other = v > best
        new = np.where(other, v, best)
        fresh = inside & ~was & (new < 0)                                                   # the dub may begin later than the film: a free start
        begin = np.where(fresh, 0.0, new)
        if outside is not None:
            late = inside & (begin < -outside)
            fresh, begin = fresh | late, np.where(late, -outside, begin)
        best = begin + np.where(inside, e[k - 1], -1e6)
        back[k] = np.where(fresh, -2, np.where(other, i, -1))
        top = np.maximum.reduceat(best, start)
        hit = np.flatnonzero(best >= top[of])
        whom = np.zeros(len(g), np.int16)
        whom[of[hit]] = hit
        was = inside
        ended = np.where(stop == k, best, ended)
        if top.max() > most[0]:
            most = float(top.max()), k, int(np.argmax(best))
    # the end: any part that is inside the dub up to its end or to the end of the film
    ends = [(ended[q], int(stop[q]), q) for q in range(j)]
    if outside is not None:
        ends.append((most[0] - outside, most[1], most[2]))
    _v, k, q = max(ends)
    out = []
    end = k
    while k > 0:
        i = int(back[k, q])
        if i == -2:
            out.append((k - 1, end, offs[q]))
            break
        if i >= 0:
            out.append((k - 1, end, offs[q]))
            k = k - 1 - max(0, int(place[of[i]] - place[of[q]]))                            # as much of the film the dub has not before it
            q, end = i, k
            continue
        k -= 1
    else:
        out.append((0, end, offs[q]))
    return [(a * TICK, b * TICK, x) for a, b, x in out[::-1] if b > a]


SHORT, SHORT_HOP = 800, 200                  # coarse values: 16 s, 4 s
AROUND = 40 * COARSE                         # looked at on both sides of a border
ASIDE = 100 * COARSE                         # how far from the offsets of the neighbours a short part may be
WEAK = 0.12                                  # evidence per step under which a stretch is looked at once more


def second_look(film, fields, ev, tempo, parts, check=None):
    """Offsets of shorter parts: around the borders and where the sound does not support the part it belongs to now."""
    ask = {}

    def add(a, b, lo, hi):
        for s in range(max(0, int(a)) // SHORT_HOP * SHORT_HOP, max(1, min(int(b), ev.n) - SHORT // 2), SHORT_HOP):
            u, v = ask.get(s, (lo, hi))
            ask[s] = (min(u, lo), max(v, hi))
    for k, (a, b, o) in enumerate(parts):
        after = parts[k + 1] if k + 1 < len(parts) else None
        if k == 0:
            add(0, a + AROUND, o - ASIDE, o + ASIDE)
        if after:
            add(b - AROUND, after[0] + AROUND, min(o, after[2]) - ASIDE, max(o, after[2]) + ASIDE)
        else:
            add(b - AROUND, ev.n, o - ASIDE, o + ASIDE)
        e = ev.of(o, a, b)
        w = SHORT // TICK
        for i in range(0, max(1, len(e) - w), w // 2):
            if e[i:i + w].mean() < WEAK:
                add(a + i * TICK, a + (i + w) * TICK, o - ASIDE, o + ASIDE)
    found = []
    for some, first, last in groups(sorted(ask), ask, tempo):
        if check:
            check()
        z = together([f.near(np.stack([window(x, s, tempo, SHORT) for s in some]), SHORT, first, last + 1) for x, f in zip(film, fields)])
        for s, row in zip(some, z):
            lo, hi = (int((s + v) * tempo) - first for v in ask[s])
            if hi - lo > 50:
                found += [(s, (p + lo + first) / tempo - s, q) for p, q in peaks(row[lo:hi], top=6, least=4.8)]
    return found


def joint(ev, a, b, o, p):
    """The best place between a and b for the change of the offset from o to p: (time of the film where the first part ends, where the
    second one begins, evidence of both). Exactly as much of the film is missing as the offset falls."""
    lost = int(max(0, o - p) // TICK)
    u, v = (np.concatenate([[0.0], np.cumsum(ev.of(x, a, b))]) for x in (o, p))
    n = len(u) - 1
    if lost > n:
        return a, b, -1e9
    total = u[:n + 1 - lost] + (v[-1] - v[lost:])
    k = int(np.argmax(total))
    return a + k * TICK, a + (k + lost) * TICK, float(total[k])


def gain(ev, parts, k):
    """How much better the sound is explained with part k than without it, when its neighbours meet in the best place instead (at the
    beginning and at the end: when its only neighbour goes on)."""
    a, b, o = parts[k]
    mine = float(ev.of(o, a, b).sum())
    if k == 0 or k == len(parts) - 1:
        if len(parts) == 1:
            return mine
        return mine - max(0.0, float(ev.of(parts[1 if k == 0 else k - 1][2], a, b).sum()))
    (x, y, p), (u, v, q) = parts[k - 1], parts[k + 1]
    _x, _y, without = joint(ev, x, v, p, q)
    return mine + float(ev.of(p, x, y).sum()) + float(ev.of(q, u, v).sum()) - without


def returns(o, p, q):
    """Does the offset mostly come back after a part with p: from o to p and then to q?"""
    return abs(q - o) <= 0.5 * min(abs(p - o), abs(p - q))


def settle(ev, parts, reach=6):
    """Every part gets the offset its whole sound agrees with best; neighbours with the same one are joined, and so are two parts with
    the same offset when there is not much to say for what is between them: after a scene is cut, the offset never comes back. A
    short part has to be clearer than a long one, and much clearer when the offset mostly comes back after it."""
    out = []
    for a, b, o in parts:
        o = max((o + d / 2 for d in range(-reach, reach + 1)), key=lambda x: (float(ev.of(x, a, b, speech=False).sum()), -abs(x - o)))
        if out and out[-1][2] == o:
            out[-1] = (out[-1][0], b, o)
        else:
            out.append((a, b, o))
    k = 1
    while k < len(out) - 1:
        (a, b, o), (c, d, p), (e, f, q) = out[k - 1:k + 2]
        if abs(o - q) <= 1:
            if float(ev.of(p, c, d).sum() - ev.of(o, c, d).sum()) < BACK * CHANGE:
                out[k - 1:k + 2] = [(a, f, o)]
                k = max(1, k - 1)
                continue
        elif d - c < BRIEF:
            x, y, _w = joint(ev, a, f, o, q)
            if gain(ev, out, k) < (BACK if returns(o, p, q) else 2) * CHANGE:
                out[k - 1:k + 2] = [(a, x, o), (y, f, q)]
                k = max(1, k - 1)
                continue
        k += 1
    return [x for x in out if x[1] > x[0]]


def worth(ev, found, parts, size=8 * COARSE // TICK):
    """Offsets from the second look worth trying: in a stretch of 8 s near the place where they were found they explain the sound
    clearly better than what is there now. The best of every group of neighbours."""
    now = np.zeros(ev.n // TICK)
    for a, b, o in parts:
        now[a // TICK:b // TICK] = ev.of(o, a, b)[:b // TICK - a // TICK]
    seen = {}
    for s, o, q in found:
        seen.setdefault(round(2 * o) / 2, []).append((int(s), q))
    known = {p[2] for p in parts}
    score = {}
    for k, got in seen.items():
        near = [x for d in (-1, -0.5, 0, 0.5, 1) for x in seen.get(k + d, [])]
        if k in known or (max(q for _s, q in near) < 6.5 and len({s for s, _q in near}) < 2):
            continue
        best = 0.0
        for s in sorted({s for s, _q in got}):
            a, b = max(0, s - SHORT // 4), min(ev.n, s + SHORT + SHORT // 4)
            c = np.concatenate([[0.0], np.cumsum(ev.of(k, a, b) - np.maximum(0, now[a // TICK:a // TICK + (b - a) // TICK]))])
            if len(c) > size:
                best = max(best, float(np.max(c[size:] - c[:-size])))
        score[k] = best
    out = []
    for k in sorted(score, key=score.get, reverse=True):
        if score[k] >= CHANGE * 0.5 and all(abs(k - x) > 2 for x in out):
            out.append(k)
    return out[:80]


LONG, LONG_HOP = 1500, 400                   # coarse values: 30 s, 8 s


def closest_look(film, fields, voices, ev, tempo, parts, check=None):
    """What is still not explained is looked for once more in longer pieces, and by the speech too: in a scene with nothing but
    dialogue both languages speak at the same time. voices: (talk of the film, Field of the talk of the dub)"""
    ask = []
    for k, (a, b, o) in enumerate(parts):
        before, after = (parts[k - 1] if k else None), (parts[k + 1] if k + 1 < len(parts) else None)
        lo = min(x[2] for x in (before, parts[k], after) if x) - ASIDE
        hi = max(x[2] for x in (before, parts[k], after) if x) + ASIDE
        e = ev.of(o, a, b)
        w = 12 * COARSE // TICK
        if len(e) > w:                               # the weakest stretches of a part
            c = np.concatenate([[0.0], np.cumsum(e)])
            bad = (c[w:] - c[:-w]) / w < WEAK * 0.5
            edges = np.flatnonzero(np.diff(np.concatenate([[0], bad.astype(int), [0]])))
            ask += [(a + i * TICK, a + (j + w) * TICK, lo, hi) for i, j in zip(edges[::2], edges[1::2]) if j - i > w // 2]
        if before is None and a > 6 * COARSE:
            ask.append((0, a, lo, hi))
        if before is not None and a - before[1] > 12 * COARSE:
            ask.append((before[1], a, lo, hi))
        if after is None and ev.n - b > 12 * COARSE and b + o < ev.m - 12 * COARSE:
            ask.append((b, ev.n, lo, hi))
    want = {}
    for a, b, lo, hi in ask:
        mid = (a + b) / 2
        for s in {int(x) for x in np.arange(a - LONG // 4, max(a, b - 3 * LONG // 4) + 1, LONG_HOP)} | {int(mid - LONG / 2)}:
            u, v = want.get(s, (lo, hi))
            want[s] = (min(u, lo), max(v, hi))
    out = []
    for some, first, last in groups(sorted(want), want, tempo):
        if check:
            check()
        z = [f.near(np.stack([window(x, s, tempo, LONG) for s in some]), LONG, first, last + 1) for x, f in zip(film, fields)]
        if voices is not None and ev.talk_sd:
            z.append(voices[1].near(np.stack([window(voices[0], s, tempo, LONG) for s in some]), LONG, first, last + 1))
        for s, row in zip(some, together(z)):
            lo, hi = (int((s + v) * tempo) - first for v in want[s])
            if hi - lo > 50:
                out += [(s, (p + lo + first) / tempo - s, 9.0) for p, _q in peaks(row[lo:hi], top=8, apart=10, least=2.5)]
    return out


def parts_of_film(film, fields, dub, voices, way, tempo, check=None, rounds=4, same=None):
    """The evidence and the parts of the whole film: [(from, to, offset)] in coarse values. film, dub: [features per pair], fields:
    [Field of the dub per pair], voices: talk() of the film and of the dub, or None; same(evidence): is it the same film at all?"""
    dub = [retimed(v, tempo) for v in dub]
    if voices is not None:
        voices = [np.pad(v, ((0, 0), (0, max(0, n - v.shape[1]))))[:, :n] for v, n in zip(voices, (film[0].shape[1], fields[0].n))]
    ev = Evidence(film, dub, None if voices is None else (voices[0], retimed(voices[1], tempo)), way, tempo)
    if same and not same(ev):
        return ev, []
    if voices is not None:
        voices = (voices[0], Field(voices[1]))
    parts = settle(ev, second_pass(ev, [np.median([f[1] / tempo - f[0] for f in r]) for r in runs(way, tempo)]))
    close = False
    for _ in range(rounds + 2):
        new = worth(ev, second_look(film, fields, ev, tempo, parts, check) if not close else closest_look(film, fields, voices, ev, tempo, parts, check), parts)
        now = settle(ev, second_pass(ev, {p[2] for p in parts} | set(new))) if new else parts
        if now == parts:
            if close:
                break
            close = True
        parts = now
    return ev, parts
