"""From two tracks to a map: the speed, the parts, milliseconds along them and the places where they are joined."""
import math
from dataclasses import asdict, dataclass, field

import numpy as np

from . import evidence as ev
from .ear import COARSE, RATE, coarse, pairs_of, talk
from .fine import WINDOW, Fine, border, curve
from .search import NOISE, WIN, Field, chain, leaning, runs, search, slope, trend

FPS_23976 = 24000 / 1001
SPEEDS = (1.0, FPS_23976 / 25, 24 / 25, 25 / FPS_23976, 25 / 24, 1000 / 1001, 1001 / 1000)      # as in sync.STANDARD_TEMPOS
FREE = np.exp(np.arange(math.log(0.90), math.log(1.115), 0.0022))      # when none of them fits
FEW = 40                                     # windows for finding the speed
SURE = 7.5                                   # quality of a find that is no chance
ENOUGH = 0.5                                 # share of such windows on one way: no other speed has to be tried
LEAST = 0.10                                 # … and under this the two tracks have nothing in common
# Another episode of the same series has the same music and the same laughter: that finds places too, but nobody speaks there at the
# same time. So few finds (share of the windows, share of the film proved by the parts) are not enough without the voices.
ALIKE, PROVED, VOICES = 0.4, 0.5, 0.25
LITTLE = 0.12                                # … and so little is not even with them
SHORT_FILM = 45 * 60                         # s; up to here a window every 10 s, otherwise every 20 s
SNAP = 3e-5                                  # a speed this near to a usual one is that one
CLEAR = 8.0                                  # quality of a clear place on the curve
SAME = 0.012                                 # s: two neighbouring parts with this small a difference are one
STEPS_LIKE = 1.5e-3                          # a speed this far from a usual one may be a usual one and steps in the sound
STEP_COST = 250.0                            # how much a part has to be split for (levels) …
BIG, BIG_COST = 0.025, 100.0                 # … and for a step of at least so many s, which is no slow drift
QUIET_DB = -50.0
NOT_FOUND, FOUND = "not_found", "found"


@dataclass
class Part:
    """The film from a to b (s) is in the dub: t_film = delay + t_dub / tempo."""
    a: float
    b: float
    delay: float
    quality: float = 0.0                     # median of the pieces measured along it
    clear: int = 0                           # how many of them are clear
    points: int = 0
    curve: list = field(default_factory=list)      # [[s in the film, offset against the delay in s, quality]]
    gain: float = None                       # of a short part: how much better it explains the sound than its neighbours do (evidence.gain)


@dataclass
class Join:
    """Between two parts. a, b: end of the first and beginning of the second part in the film, c, d: the same places in the dub.
    b − a = what the dub has not, (d − c) / tempo = what only the dub has."""
    a: float
    b: float
    c: float
    d: float
    early: float = None                      # the end of the first part is somewhere between these places of the film
    late: float = None
    loud: float = 0.0                        # s of sound of the dub between them: if it is not quiet, the place should be heard
    by: str = "sound"

    @property
    def missing(self):
        return self.b - self.a


@dataclass
class Map:
    status: str = NOT_FOUND
    tempo: float = 1.0
    parts: list = field(default_factory=list)
    joins: list = field(default_factory=list)
    share: float = 0.0                       # of the windows of the film that were found in the dub
    clear: float = 0.0                       # how clear a second of sound is on average (standard deviations of a chance match)
    speech: float = 0.0                      # … of the voices
    film: float = 0.0                        # s
    dub: float = 0.0
    tried: list = field(default_factory=list)      # [[tempo, share of the windows, score]]

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
        d["parts"] = [Part(**p) for p in d.get("parts") or []]
        d["joins"] = [Join(**j) for j in d.get("joins") or []]
        return cls(**d)


class _Tracks:
    """Features of both tracks, every signal only once."""

    def __init__(self, film, dub, same_lang):
        self.film, self.dub = film, dub
        self.pairs = pairs_of(film, dub, same_lang)
        x = {k: coarse(film.onsets[k]) for k in dict.fromkeys(a for a, _b in self.pairs)}
        y = {k: coarse(dub.onsets[k]) for k in dict.fromkeys(b for _a, b in self.pairs)}
        fields = {k: Field(v) for k, v in y.items()}
        self.x = [x[a] for a, _b in self.pairs]
        self.y = [y[b] for _a, b in self.pairs]
        self.fields = [fields[b] for _a, b in self.pairs]
        self.n = self.x[0].shape[1]

    def blurred(self):
        """The same for an unknown speed: a moment is 0.1 s wide, so that a window fits although the speed is 0.1 % wrong."""
        def blur(v):
            out = v * 3.0
            out[:, 1:] += 2 * v[:, :-1]
            out[:, :-1] += 2 * v[:, 1:]
            out[:, 2:] += v[:, :-2]
            out[:, :-2] += v[:, 2:]
            return (out / 4.36).astype(np.float32)
        return [blur(v) for v in self.x], [Field(blur(v)) for v in self.y]


def _score(way, count):
    """(how good the way is, share of the windows that are on it and certainly are no chance)"""
    return sum(min(25.0, q) - NOISE for _s, _p, q in way), sum(q >= SURE for _s, _p, q in way) / max(1, count)


def find_speed(t, fps, check=None, step=None):
    """(tempo, [[tempo, share, score]]): the usual speeds first, every other one only when none of them fits."""
    last = max(1, t.n - WIN)
    few = sorted({int(x) for x in np.linspace(0, last, FEW)}) if last > 1 else [0]
    wanted = []
    if fps and fps[0] and fps[1]:
        wanted.append(min(SPEEDS, key=lambda s: abs(s - fps[0] / fps[1])))
    tried = []
    for tempo in dict.fromkeys(wanted + list(SPEEDS)):
        way = chain(search(t.x, t.fields, tempo, few, check), tempo)
        score, share = _score(way, len(few))
        tried.append([tempo, round(share, 3), round(score, 1), way])
        if step:
            step(len(tried) / len(SPEEDS))
        if share >= ENOUGH:
            break
    best = max(tried, key=lambda v: v[2])
    x, fields = t.x, t.fields
    if best[1] < LEAST * 2:
        x, fields = t.blurred()
        some = few[1::3]
        for k, tempo in enumerate(FREE):
            way = chain(search(x, fields, float(tempo), some, check), float(tempo))
            score, share = _score(way, len(some))
            tried.append([float(tempo), round(share, 3), round(score * len(few) / len(some), 1), way])
            if step:
                step(1.0)
        best = max(tried, key=lambda v: v[2])
    tempo, way = best[0], best[3]
    for _ in range(6):                               # neighbouring speeds fit a little too: where it leads to
        s, sure = leaning(way, tempo), 0.0
        if not s:
            s, sure = slope(way, tempo)
        guess = abs(s) < 5e-5 or abs(s) > 0.02 or abs(s) < 2 * sure
        if guess and x is not t.x:                   # found in the blurred sound: now exactly
            x, fields = t.x, t.fields
            way = chain(search(x, fields, tempo, few, check), tempo)
            continue
        if guess:
            s = trend(way, tempo)
            if not s or abs(s) > 0.06:
                break
        else:
            x, fields = t.x, t.fields
        new = tempo * (1 + s)
        better = chain(search(x, fields, new, few, check), new)
        if guess and _score(better, len(few))[0] < 1.3 * _score(way, len(few))[0]:
            break
        tempo, way = new, better
    return tempo, [v[:3] for v in sorted(tried, key=lambda v: -v[2])[:8]]


def _snap(tempo, sure):
    near = min(SPEEDS, key=lambda s: abs(tempo / s - 1))
    return near if abs(tempo / near - 1) <= min(SNAP, max(4e-6, 3 * sure)) else tempo


def levels(points, cost=STEP_COST, sd=0.006, grid=0.004, big=None):
    """A curve that is not flat (slow drift, a step too small to be a part): [(index of the first point, offset)] – as few steady
    levels as describe it. big: what a step of at least BIG s costs when it is less."""
    if big is not None and big < cost:               # a small step has to be worth the whole price
        raw = np.array([p[1] for p in points])
        lv = levels(points, big, sd, grid)
        while len(lv) > 1:
            ends = [i for i, _d in lv[1:]] + [len(raw)]
            worst = []
            for n in range(len(lv) - 1):
                i, j, k = lv[n][0], lv[n + 1][0], ends[n + 1]
                if abs(lv[n + 1][1] - lv[n][1]) < BIG:
                    one = float(np.median(raw[i:k]))
                    worst.append((_left(raw[i:k], one, sd) - _left(raw[i:j], lv[n][1], sd) - _left(raw[j:k], lv[n + 1][1], sd), n, one))
            if not worst or min(worst)[0] >= cost:
                break
            _much, n, one = min(worst)
            lv[n:n + 2] = [(lv[n][0], one)]
        return lv
    o = np.array([p[1] for p in points])
    if not len(o):
        return [(0, 0.0)]
    o = np.array([np.median(o[max(0, i - 2):i + 3]) for i in range(len(o))])
    k = np.arange(math.floor(o.min() / grid), math.ceil(o.max() / grid) + 1) * grid
    c = np.minimum(9.0, ((o[:, None] - k[None]) / sd) ** 2)
    total, back = c[0].copy(), np.zeros(c.shape, int)
    own = np.arange(len(k))
    for i in range(1, len(o)):
        m = int(np.argmin(total))
        stay = total <= total[m] + cost
        back[i] = np.where(stay, own, m)
        total = np.where(stay, total, total[m] + cost) + c[i]
    path = [int(np.argmin(total))]
    for i in range(len(o) - 1, 0, -1):
        path.append(int(back[i][path[-1]]))
    path = path[::-1]
    starts = [0] + [i for i in range(1, len(o)) if path[i] != path[i - 1]]
    return [(a, float(np.median(o[a:b]))) for a, b in zip(starts, starts[1:] + [len(o)])]


def _left(o, d, sd):
    """What is left of a piece of a curve after taking off the level d"""
    return float(np.minimum(9.0, ((o - d) / sd) ** 2).sum())


def _steps(t, o, cost, sd, grid):
    """How badly a curve is described by steady levels: every step between them costs something, and what is left of it too."""
    lv = levels(list(zip(t, o)), cost, sd, grid)
    ends = [i for i, _d in lv[1:]] + [len(o)]
    return cost * (len(lv) - 1) + sum(_left(o[i:k], d, sd) for (i, d), k in zip(lv, ends))


def tilt(curves, tempo, cost=STEP_COST, sd=0.006, grid=0.004):
    """How much slower (relatively) the dub is than `tempo`, so that the curves of all parts, [(s in the film, offset in s)], are steady levels with as few steps as
    possible. A step looks like a slope and a slope like many small steps: a usual speed with a step or two is likelier than any other speed with more."""
    curves = [(np.array([p[0] for p in c]), np.array([p[1] for p in c])) for c in curves if len(c) >= 10]
    if not curves:
        return 0.0

    def much(b):
        return sum(_steps(t, o - b * (t - t.mean()), cost, sd, grid) for t, o in curves)
    usual = [1.0 - s / tempo for s in SPEEDS if abs(s / tempo - 1) < STEPS_LIKE]
    lines = []
    for t, o in curves:
        x = t - t.mean()
        lines.append((float((x * x).sum()), float((x * (o - o.mean())).sum() / max(1e-9, (x * x).sum()))))
        i, k = np.triu_indices(len(t), 1) if len(t) <= 300 else (np.arange(len(t) - 15), np.arange(15, len(t)))
        near = (t[k] - t[i] >= 20) & (t[k] - t[i] <= 90)               # most of such pairs have no step between them
        if near.sum() >= 10:
            lines.append((float((x * x).sum()) * 1.01, float(np.median((o[k] - o[i])[near] / (t[k] - t[i])[near]))))
    free = [b for _w, b in sorted(lines, reverse=True)[:4]]
    said = {b: much(b) - (cost / 2 if b in usual else 0.0) for b in dict.fromkeys([*usual, 0.0, *free])}
    best = min(said, key=said.get)
    if best not in usual:                            # nearer and nearer
        step = grid / max(float(np.ptp(t)) for t, _o in curves)
        for _ in range(4):
            for b in (best - 2 * step, best - step, best + step, best + 2 * step):
                said[b] = much(b)
            best, step = min(said, key=said.get), step / 2.5
    return best


def _speech(e):
    """Evidence of the voices for border(): function(delay, from, values) in every 5 ms."""
    if not e.talk_sd:
        return None
    x, y = e.talks
    h = COARSE // 2 * (RATE // COARSE)

    def of(delay, t, n):
        at = (t + np.arange(-h, n + h) / RATE) * COARSE
        i = np.floor(at).astype(int)
        j = i + int(round(-delay * COARSE)) + e.talk_lag
        ok = (i >= 0) & (i < x.shape[1]) & (j >= 0) & (j < y.shape[1])
        c = np.zeros(n + 2 * h)
        c[ok] = x[0, i[ok]] * y[0, j[ok]] * COARSE / RATE
        c = np.concatenate([[0.0], np.cumsum(c)])
        return (ev._judge((c[2 * h:] - c[:-2 * h])[:n] / e.talk_sd, ev.TALK_LEVELS, ev.TALK_MOST) - e.talk_idle) / RATE
    return of


def quiet_place(level, t, lo, hi, far=0.06):
    """The quietest place (s) of a track near t, between lo and hi; level: dB of every 5 ms."""
    a, b = max(0, int(lo * RATE)), min(len(level), int(hi * RATE) + 1)
    if b - a < 3:
        return t
    x = np.convolve(np.pad(level, 3, mode="edge"), np.ones(7) / 7, "valid")[a:b]
    at = (np.arange(a, b) + 0.5) / RATE
    return float(at[int(np.argmin(np.maximum(x, -70) + 3.0 * np.abs(at - t) / far))])


def quiet_near(level, m, delay, *places):
    """The quietest place of the dub (as a time of the film) around the places that are possible."""
    lo, hi = min(places), max(places)
    return quiet_place(level, ((lo + hi) / 2 - delay) * m.tempo, (lo - 0.06 - delay) * m.tempo, (hi + 0.06 - delay) * m.tempo, max(0.04, hi - lo)) / m.tempo + delay


def find(film, dub, fps=None, same_lang=False, check=None, progress=None):
    """Map of the film (Ear of its track) in the dub (Ear). fps: (film, dub) helps to try the right speed first."""
    step = progress or (lambda _x: None)
    m = Map(film=film.seconds, dub=dub.seconds)
    if not film.onsets or not dub.onsets or min(film.seconds, dub.seconds) < WIN / COARSE:
        return m
    t = _Tracks(film, dub, same_lang)
    tempo, m.tried = find_speed(t, fps, check, lambda x: step(0.25 * x))
    step(0.25)
    hop = 512 if film.seconds <= SHORT_FILM else 1024
    starts = list(range(0, max(1, t.n - WIN // 2), hop))
    way = chain(search(t.x, t.fields, tempo, starts, check), tempo)
    score, m.share = _score(way, len(starts))
    if m.share < LEAST or sum(q >= SURE for _s, _p, q in way) < 3:
        m.share = round(m.share, 3)
        return m
    s, sure = slope(way, tempo)
    if abs(s) < 1e-3 and sure < 1e-3:
        tempo *= 1 + s
    tempo = _snap(tempo, sure)
    step(0.45)
    e, parts = ev.parts_of_film(t.x, t.fields, t.y, (talk(film), talk(dub)), way, tempo, check,
                                same=lambda e: m.share >= ALIKE or e.talk_clear >= VOICES)
    m.clear, m.speech, m.share = round(e.clear, 2), round(e.talk_clear, 2), round(m.share, 3)
    if not parts:
        return m
    step(0.75)
    parts = [(a / COARSE, b / COARSE, -o / COARSE) for a, b, o in parts]
    found = tempo
    for turn in range(5):                            # the parts are measured to the millisecond, so the speed to a millionth
        # the middle of every part stays where it is; where a small step is, is looked for anew with every speed
        out, wrong = _fine(t, e, [(a, b, d + ((a + b) / 2 - d) * (1 - found / tempo)) for a, b, d in parts], tempo, check)
        if not wrong or turn == 4:
            break
        tempo *= 1 + wrong
    proved = sum((p.b - p.a) * p.clear / max(1, p.points) for p in out) / min(film.seconds, dub.seconds / tempo)
    if proved < LITTLE or (proved < PROVED and e.talk_clear < VOICES):
        return m
    first, last = out[0], out[-1]
    if abs(first.a - max(0.0, first.delay)) <= 0.3:
        first.a = max(0.0, first.delay)
    end = min(film.seconds, last.delay + dub.seconds / tempo)
    if abs(last.b - end) <= 0.3:
        last.b = end
    m.status, m.tempo, m.parts = FOUND, tempo, out
    _gains(e, out)
    step(0.9)
    m.joins = _joins(t, e, m, check)
    step(1.0)
    return m


def _fine(t, e, parts, tempo, check):
    """The parts [(from, to, delay)] with exact delays and curves, and how much the speed is still wrong (0 = it is not)."""
    film = {k: Fine(t.film.onsets[k]) for k in dict.fromkeys(a for a, _b in t.pairs)}
    dub = {k: Fine(t.dub.onsets[k]) for k in dict.fromkeys(b for _a, b in t.pairs)}
    t.fine = film, dub
    weights = list(e.weight * e.scale)
    out, curves = [], []
    for a, b, delay in parts:
        c = curve(film, dub, t.pairs, weights, tempo, a, b, delay, check)
        good = [p for p in c if p[2] >= CLEAR]
        if good:                                 # a single place may say nonsense, but not several in a row: they are another level
            o = np.array([p[1] for p in good])
            good = [p for i, p in enumerate(good) if abs(p[1] - np.median(o[max(0, i - 3):i + 4])) < 0.05]
        curves.append(good)
        for n, (i, d) in enumerate(lv := levels(good, big=BIG_COST)):
            u = a if n == 0 else (good[i - 1][0] + good[i][0]) / 2
            v = b if n == len(lv) - 1 else (good[lv[n + 1][0] - 1][0] + good[lv[n + 1][0]][0]) / 2
            own = [[round(p[0], 2), round(p[1] - d, 5), round(p[2], 1)] for p in c if u <= p[0] < v or len(lv) == 1]
            clear = [p for p in own if p[2] >= CLEAR]
            out.append(Part(u, v, delay + d, round(float(np.median([p[2] for p in own])), 1) if own else 0.0, len(clear), len(own), own))
    joined = []
    for p in out:
        if joined and abs(p.delay - joined[-1].delay) <= SAME and p.a - joined[-1].b < 0.05:
            q = joined[-1]
            w = max(1, q.clear), max(1, p.clear)
            d = (q.delay * w[0] + p.delay * w[1]) / sum(w)
            q.curve = [[x, round(y + q.delay - d, 5), z] for x, y, z in q.curve] + [[x, round(y + p.delay - d, 5), z] for x, y, z in p.curve]
            q.b, q.delay, q.clear, q.points, q.quality = p.b, d, q.clear + p.clear, q.points + p.points, round((q.quality * w[0] + p.quality * w[1]) / sum(w), 1)
        else:
            joined.append(p)
    for p, q in zip(joined, joined[1:]):
        _divide(p, q)
    wrong = tilt(curves, tempo) if min(abs(tempo / s - 1) for s in SPEEDS) > 1e-9 else 0.0
    return joined, -wrong if abs(wrong) * max(b - a for a, b, _d in parts) > 0.001 else 0.0


def _divide(p, q):
    """The place where a small step is between two parts was known to a window only; the places measured along both of them say it better."""
    if not 0 < abs(q.delay - p.delay) < 0.1 or q.a - p.b > 0.05:
        return
    seen = [(x, y + r.delay, z) for r in (p, q) for x, y, z in r.curve]
    clear = [v for v in seen if v[2] >= CLEAR]
    if len(clear) < 4:
        return
    t, o = np.array([v[0] for v in clear]), np.array([v[1] for v in clear])
    one, two = (np.minimum(9.0, ((o - r.delay) / 0.006) ** 2) for r in (p, q))
    total = np.concatenate([[0.0], np.cumsum(one)]) + np.concatenate([np.cumsum(two[::-1])[::-1], [0.0]])
    k, now = int(np.argmin(total)), int(np.searchsorted(t, p.b))
    if not 0 < k < len(t) or total[now] - total[k] < 27:                       # three places have to say so
        return
    at = float((t[k - 1] + t[k]) / 2)
    if not p.a + 1 < at < q.b - 1:
        return
    p.b = q.a = at
    for r, some in ((p, [v for v in seen if v[0] < at]), (q, [v for v in seen if v[0] >= at])):
        r.curve = [[x, round(y - r.delay, 5), z] for x, y, z in some]
        r.clear, r.points = sum(v[2] >= CLEAR for v in some), len(some)


def _gains(e, parts):
    """Short parts remember how sure they are; a small step has no evidence of its own here, it is seen in milliseconds."""
    rows = [(int(p.a * COARSE), int(p.b * COARSE), -p.delay * COARSE) for p in parts]
    for k, p in enumerate(parts):
        near = [abs(p.delay - parts[i].delay) for i in (k - 1, k + 1) if 0 <= i < len(parts)]
        if near and p.b - p.a < ev.BRIEF / COARSE and min(near) > 0.06:
            p.gain = round(ev.gain(e, [(a, b, round(2 * o) / 2) for a, b, o in rows], k), 1)


def _joins(t, e, m, check):
    """Exact places between the parts; the parts are changed to them."""
    film, dub = t.fine
    weights = list(e.weight * e.scale)
    speech = _speech(e)
    out = []
    for p, q in zip(m.parts, m.parts[1:]):
        if check:
            check()
        lost = max(0.0, q.delay - p.delay)
        reach = 6.0
        lo, hi = max(p.a + 0.5, p.b - reach), min(q.b - lost - 0.5, p.b + reach)
        small = abs(q.delay - p.delay) < 0.06
        if hi - lo < 0.5:
            at = early = late = p.b
        else:
            at, early, late, total = border(film, dub, t.pairs, weights, e.clear, m.tempo, p.delay, q.delay, lo, hi, speech)
            for _ in range(2):                       # at the edge: it may be further
                if lo + 0.3 < early and late < hi - 0.3 or hi - lo > 60:
                    break
                lo = max(p.a + 0.5, lo - 12) if early <= lo + 0.3 else lo
                hi = min(q.b - lost - 0.5, hi + 12) if late >= hi - 0.3 else hi
                at, early, late, total = border(film, dub, t.pairs, weights, e.clear, m.tempo, p.delay, q.delay, lo, hi, speech)
        # a pause near the place, in the dub
        u = quiet_place(t.dub.level, (at - p.delay) * m.tempo, (min(early, at - 0.06) - p.delay) * m.tempo, (max(late, at + 0.06) - p.delay) * m.tempo,
                        0.5 if small else 0.06 + 0.25 * (late - early))
        at = u / m.tempo + p.delay
        i, j = (max(0, int((x - p.delay) * m.tempo * RATE)) for x in (early, late))
        loud = float(np.count_nonzero(t.dub.level[i:j] > QUIET_DB)) / RATE
        p.b = at
        q.a = at + lost
        out.append(Join(at, q.a, (at - p.delay) * m.tempo, (q.a - q.delay) * m.tempo, early, late, round(loud, 2)))
    return out


def describe(m):
    """Short text for a log in development."""
    return [f"{p.a:8.2f}–{p.b:8.2f}  {p.delay:+9.3f}  q {p.quality:5.1f}  {p.clear}/{p.points}" for p in m.parts]


__all__ = ["Join", "Map", "Part", "find", "describe", "levels", "quiet_place", "WINDOW", "runs"]
