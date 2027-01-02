"""The picture around the joins of a map: where exactly a scene was cut, what the dub shows instead of it, and where the film begins and ends in the dub.

The sound often knows the place only to a second or two, and a short scene between two cuts may be missed by it altogether. Small pictures of both films from
the surroundings of every join say it to one picture."""
import numpy as np

from .. import picture
from . import evidence as ev
from . import sight
from .ear import COARSE, RATE
from .mapping import QUIET_DB, Join, Part, quiet_near, quiet_place

MARGIN = 1.2                                 # s of the picture before and after the places that are possible
SHIFT = 0.24                                 # s the picture of the dub may be beside its own sound (TV recordings)
FITS, DIFFERS = 0.35, 0.60                   # how different two pictures of one moment may be, and of another one at least
CAP = 0.5                                    # more different than this says nothing more
TIGHT = 0.25                                 # sum of such differences: places this near to the best one are possible too
NARROW = 0.5                                 # s: the pictures know the place when all the possible ones are this near to each other
GROW, TIMES, LONGEST = 8.0, 4, 40.0          # s and how many times more is looked through when the place is not there, s at most
SHARP = 0.35                                 # s: when the sound knows the place this well, the picture only confirms it
PIECE = 2.5                                  # s of picture at one place
INWARD = (0.0, 3.0, 8.0, 18.0, 38.0, 78.0, 158.0, 300.0)      # s from the edge of the film where the pictures are compared
AROUND = 8                                   # so many pictures in a row say which part of the picture is seen
ALIKE = 0.9                                  # the same picture with the same bars is more alike than this where something moves
SOME, BESIDE = 0.15, 0.9                     # s the dub goes on beside the film when it begins or ends in the middle of it, and what is looked through there
STRANGE = 0.5                                # s the dub goes on before the film begins or after it ends: something else may be there
OTHER = 1.5                                  # s of something else in the dub that are left out together with the scene it stands for
FULL = 240.0                                 # s of a stretch that is looked through for short scenes with a delay of their own (path) …
STEP, EDGE, BRIEF = 0.12, 2.0, 1.5           # … s between its pictures, s at both ends that have to fit, and the shortest scene
AROUND_IT = (10.0, 30.0)                     # s of the film on both sides of it
FEW, MOST = 8, 12                            # pictures that have to agree with an offset before it is tried, and how many offsets are
CLOSE, MOVES = 0.07, 0.05                    # s: how exactly one place has to say where the picture is, and how much has to move in it
SURE, ASIDE = 6, 0.045                       # a part with fewer clear places of its sound is moved when its picture is this much (s) beside that of the others
WRONG = 120.0                                # s: a part this short with other pictures is left out, and what is there is looked for
CLEAR = 8.0                                  # quality of a place the pictures confirmed (as in mapping)


class Eyes:
    """Small pictures of both films, without black bars. boxes: ([parts of the good film's picture the dub may show – more of them when it goes after what
    happens], part of the dub's picture)"""

    def __init__(self, ctx, good, dub):
        self.ctx, self.good, self.dub = ctx, good, dub
        self.info = picture.video_info(ctx, good), picture.video_info(ctx, dub)
        self.boxes, self.shift, self.seen = None, 0.0, []

    def ready(self, places, tempo=1.0):
        """places: [(s in the film, s in the dub)] from the whole film, to see where the black bars are and how far the picture of
        the dub is from its own sound (self.shift, s; a recording of a broadcast). False = the pictures cannot be compared. self.seen: [(s in the film, how
        different the pictures are there, how far they are from the place the sound says, None = nothing moves)]"""
        if not all(self.info):
            return False
        got = []
        for t, u in places:
            a, b = picture.frames(self.ctx, self.good, t, PIECE), picture.frames(self.ctx, self.dub, max(0.0, u - SHIFT - 0.1), PIECE * tempo + 2 * SHIFT + 0.2)
            if a and b:
                got.append((t, u, a, b))
        if len(got) < 3:
            return False
        whole = picture.content_box([g[2][1] for g in got]), picture.content_box([g[3][1] for g in got])

        def fits(boxes):
            """(how alike the better half of the places is, at how many of them something can be seen)"""
            r = []
            for t, u, a, b in got:
                y = picture.thumbnails(b[1], boxes[1])
                r.append(max(picture.match(a[0], picture.thumbnails(a[1], x), (b[0] - u) / tempo + t, y, reach=SHIFT + 0.05)[1] for x in boxes[0]))
            return float(np.mean(sorted(r)[len(r) // 2:])), sum(x >= 0.5 for x in r)
        a, b = picture.same_shape(whole[0], self.info[0], whole[1], self.info[1])
        self.boxes = [a], b
        like, found = fits(self.boxes)
        if like < ALIKE:                                     # cut out in another way than in the middle, or deformed
            frames = sight.Frames(whole[0], self.info[0], whole[1], self.info[1])
            a, b, _like, how = sight.common_part(*(np.concatenate([_shrink(g[n][1]) for g in got]) for n in (2, 3)), frames, seconds=0.04)
            for boxes, more in ((([a], b), 0.0), (frames.places(*how), 0.05)) if a is not None else ():
                other = fits(boxes) if boxes[0] and like < ALIKE else (0.0, 0)
                if other[0] > like + more:
                    self.boxes, (like, found) = boxes, other
        if found < 3:
            return False
        # how far the picture is from its sound: all places together, a scene in which little moves would say anything
        far = np.arange(-SHIFT, SHIFT + 0.005, 0.01)
        each = []
        for t, u, a, b in got:
            x, y = [picture.thumbnails(a[1], box) for box in self.boxes[0]], [picture.thumbnails(b[1], self.boxes[1])]
            each.append([np.mean(np.nan_to_num(_difference(a[0] - s, x, (b[0] - u) / tempo + t, y), nan=1.0)) for s in far])

        def middle(v):
            best = far[v <= v.min() + 0.05 * (np.median(v) - v.min())]
            return float(best.min() + best.max()) / 2, float(best.max() - best.min())
        each = np.array(each)
        self.shift = round(middle(each.sum(0))[0], 4)
        here = int(np.argmin(np.abs(far - self.shift)))
        for (t, *_), v in zip(got, each):
            off, width = middle(v)
            self.seen.append((t, float(v[here]), off if width <= CLOSE and np.median(v) - v.min() >= MOVES and v.min() <= FITS else None))
        return True

    def see(self, which, t, duration):
        """(times, [pictures of every box]) of the good film (0) or the dub (1); None = nothing to see there"""
        lead = max(0.0, -t)
        if duration - lead < 1.0:
            return None
        f = picture.frames(self.ctx, self.dub if which else self.good, t + lead, duration - lead)
        return (f[0], [picture.thumbnails(f[1], box) for box in ([self.boxes[1]] if which else self.boxes[0])]) if f else None


def _shrink(pictures):
    """The pictures of picture.frames as small as those of sight.watch."""
    n, h, w = pictures.shape
    return pictures.reshape(n, sight.HIGH, h // sight.HIGH, sight.WIDE, w // sight.WIDE).mean((2, 4))


def _difference(tx, x, ty, y):
    """How different every picture of x is from the nearest one of y (0 = the same, 1 = nothing in common); NaN = there is none. x, y: [pictures of every
    box]; of more of them the one that fits best just before or just after is taken (the scene may be cut here)."""
    k = np.clip(np.searchsorted(ty, tx), 1, len(ty) - 1)
    k = np.where(np.abs(ty[k - 1] - tx) <= np.abs(ty[k] - tx), k - 1, k)
    d = np.minimum(np.array([np.mean((a - b[k]) ** 2, axis=1) / 2 for a in x for b in y]), 1.5)
    if len(d) > 1:
        total = np.concatenate([np.zeros((len(d), 1)), np.cumsum(d, 1)], 1)
        n = np.arange(d.shape[1])
        sides = (np.maximum(0, n - AROUND), n + 1), (n, np.minimum(len(n), n + AROUND + 1))
        d = np.min([d[np.argmin((total[:, b] - total[:, a]) / (b - a), 0), n] for a, b in sides], 0)
    else:
        d = d[0]
    d[np.abs(ty[k] - tx) > 0.05] = np.nan
    return d


def _bound(d):
    """How different a picture may be to belong to a part whose pictures are as different as d where they surely fit"""
    return min((FITS + DIFFERS) / 2, max(0.12, 0.05 + 2.5 * float(np.median(d))))


def _hole(u, v, least):
    """(where the first part ends, where the second one begins) when there are at least so many pictures between them that belong to neither; u, v: how
    different the pictures are with the delay of the first and of the second part. None = there is nothing like that."""
    n = 10
    if len(u) < 2 * n + least or float(np.median(u[:n])) > FITS or float(np.median(v[-n:])) > FITS:
        return None
    i = int(np.argmax(np.concatenate([[0.0], np.cumsum(_bound(u[:n]) - np.minimum(u, CAP))])))
    j = len(v) - int(np.argmax(np.concatenate([[0.0], np.cumsum((_bound(v[-n:]) - np.minimum(v, CAP))[::-1])])))
    if j - i < least or i < n // 2 or len(v) - j < n // 2 or float(np.median(np.minimum(u, v)[i:j])) <= FITS:
        return None
    return i, j


def turn(eyes, tempo, before, after, lo, hi):
    """Where the picture of the dub goes over from the delay `before` to `after`, looked for between lo and hi (s of the film: the end of the first part).
    {"at": the likeliest place, "from", "to": it may be anywhere between them – the scene goes on there without a move, or (strange) the dub shows something
    else –, "sure": both sides of it were seen, "further": [before, after what was looked through there may be more of it], "shift": s the picture is beside
    its sound there, "differ": how different the pictures of the first part are just before it and those of the second one just after it}; None = cannot be
    read."""
    a, b = lo - MARGIN, hi + MARGIN
    lost = after > before
    if lost:                                         # one place in the dub, two in the film
        one = eyes.see(1, (a - before) * tempo, (b - a) * tempo)
        two = eyes.see(0, a - SHIFT, b - a + 2 * SHIFT), eyes.see(0, a + after - before - SHIFT, b - a + 2 * SHIFT)
    else:                                            # one place in the film, two in the dub
        one = eyes.see(0, a, b - a)
        two = [eyes.see(1, (a - d - SHIFT) * tempo, (b - a + 2 * SHIFT) * tempo) for d in (before, after)]
    if one is None or any(x is None for x in two):
        return None
    t, x = one
    best = None
    for shift in eyes.shift + np.array([0.0, -0.02, 0.02, -0.04, 0.04]):
        e = []
        for d, (u, y) in zip((before, after), two):
            # the time of the other film for every picture of the first one
            want = t / tempo + d + shift if lost else (t - d - shift) * tempo
            e.append(_difference(want, x, u, y))
        ok = ~np.isnan(e[0]) & ~np.isnan(e[1])
        if ok.sum() < 20:
            continue
        u, v = e[0][ok], e[1][ok]
        total = np.concatenate([[0.0], np.cumsum(np.minimum(u, CAP))]) + np.concatenate([np.cumsum(np.minimum(v, CAP)[::-1])[::-1], [0.0]])
        k = int(np.argmin(total))
        if best is None or total[k] < 0.8 * best[0] - 0.01:      # the usual shift first, another one only when it is clearly better
            best = (float(total[k]), k, t[ok], u, v, float(shift), total)
    if best is None:
        return None
    _q, k, t, u, v, shift, total = best
    near = np.flatnonzero(total <= total[k] + TIGHT)
    i, j, n = int(near[0]), int(near[-1]), 10
    hole = _hole(u, v, int(OTHER / max(0.01, float(np.median(np.diff(t))))))
    if hole:                                         # nothing of the first part any more and nothing of the second one yet
        i, j = hole
        k = min(max(k, i), j)
    left, right = (float(np.median(x)) if len(x) >= 4 else 9.0 for x in (u[max(0, i - n):i], v[j:j + n]))
    strange = bool(hole) or j - i >= 4 and float(np.median(np.minimum(u, v)[i:j])) > FITS
    film = np.append(t, t[-1] + float(np.median(np.diff(t))))
    film = film / tempo + before + shift if lost else film
    further = [i <= 3 or left > FITS, j >= len(t) - 3 or right > FITS]
    return {"at": round(float(film[k]), 3), "from": round(float(film[i]), 3), "to": round(float(film[j]), 3), "sure": not any(further), "further": further, "strange": strange,
            "shift": round(shift, 3), "differ": [round(left, 3), round(right, 3)]}


class _Near:
    """How much the pictures of a short stretch say for an offset, in the form evidence.second_pass asks for it: the film and the dub both begin at 0."""
    talk_sd = 0.0

    def __init__(self, t, u, table, level, length, dub):
        self.t, self.u, self.table, self.level = t, u, table, level
        self.n, self.m = int(length * COARSE), int(dub * COARSE)
        self.far = 1.2 * float(np.median(np.diff(u)))

    def cost(self, o):
        """How different every picture of the film is from the one of the dub o s later; NaN = the dub has none"""
        want = self.t + o
        k = np.clip(np.searchsorted(self.u, want), 1, len(self.u) - 1)
        k = np.where(np.abs(self.u[k - 1] - want) <= np.abs(self.u[k] - want), k - 1, k)
        return np.where(np.abs(self.u[k] - want) <= self.far, self.table[np.arange(len(want)), k], np.nan)

    def of(self, o, a=0, b=None, speech=True):
        out = np.zeros((self.n if b is None else b) // ev.TICK + 1)
        e = self.level(np.nan_to_num(self.cost(o / COARSE), nan=9.0))
        np.add.at(out, np.minimum((self.t * COARSE).astype(int) // ev.TICK, len(out) - 1), e)
        return out[a // ev.TICK:(self.n if b is None else b) // ev.TICK]


def path(eyes, tempo, before, after, a, b):
    """The parts of the film between a and b (s), when it begins there with the delay `before` and ends with `after`, by the pictures alone: [(from, to, delay)].
    A short scene with a delay of its own is found too. None = the pictures do not say it. All delays are those of the picture."""
    c, d = (a - before) * tempo, (b - after) * tempo
    if d - c < 2.0 or b - a > FULL or d - c > FULL:
        return None
    one, two = eyes.see(0, a, b - a), eyes.see(1, c, d - c)
    if one is None or two is None:
        return None
    every = max(1, int(round(STEP / max(0.01, float(np.median(np.diff(one[0])))))))
    t, u, y = one[0][::every] - a, (two[0] - c) / tempo, two[1][0].astype(np.float32)
    table = np.min([(np.mean(v ** 2, 1)[:, None] + np.mean(y ** 2, 1)[None]) / 2 - v @ y.T / y.shape[1] for v in (x[::every].astype(np.float32) for x in one[1])], 0)
    last = (a - c / tempo - after)                           # offset of the last part, s; that of the first one is 0
    e = _Near(t, u, table, None, b - a, (d - c) / tempo)
    edge = [e.cost(o)[part] for o, part in ((0.0, t < EDGE), (last, t > b - a - EDGE))]
    if any(np.isnan(x).mean() > 0.5 or np.nanmedian(x) > FITS for x in edge):
        return None
    own = float(np.nanmedian(np.concatenate(edge)))
    e.level = lambda x: np.clip(1 - (x - own) / max(0.06, 1.5 * own), -1.0, 1.0)
    votes = {}
    for i in range(len(t)):                                  # offsets many pictures agree on
        r = table[i].copy()
        for _ in range(3):
            k = int(np.argmin(r))
            if r[k] > own + 0.5 * max(0.06, 1.5 * own):
                break
            o = round((u[k] - t[i]) * 10)
            votes[o] = votes.get(o, 0) + 1
            r[max(0, k - 12):k + 13] = 9.0
    some = sorted((o for o, n in votes.items() if n >= FEW), key=lambda o: -votes[o])[:MOST]
    offsets = {0.0, last * COARSE} | {o / 10 * COARSE for o in some if min(abs(o / 10), abs(o / 10 - last)) > 0.15}
    rows = ev.settle(e, ev.second_pass(e, offsets))
    if abs(rows[0][2]) > 0.1 * COARSE or abs(rows[-1][2] - last * COARSE) > 0.1 * COARSE or rows[0][0] > 0:
        return None
    out = []
    for n, (i, j, o) in enumerate(rows):
        o /= COARSE
        here = (t >= i / COARSE) & (t < j / COARSE)
        if n in (0, len(rows) - 1):
            o = 0.0 if n == 0 else last
        else:
            near = o + np.arange(-0.06, 0.0601, 0.005)
            q = np.array([float(np.nanmean(e.cost(v)[here])) if np.isfinite(e.cost(v)[here]).any() else 9.0 for v in near])
            o = float(np.mean(near[q <= q.min() + 0.02]))
            if q.min() > FITS or j - i < BRIEF * COARSE:
                return None
        out.append([a + i / COARSE, a + j / COARSE, a - c / tempo - o, o])
    bound, least = own + max(0.06, 1.5 * own), int(OTHER / STEP)
    for p, q in zip(out, out[1:]):                           # something else in the dub between them belongs to neither
        k = (t + a >= p[0]) & (t + a < q[1])
        u_, v_ = (np.nan_to_num(e.cost(x[3])[k], nan=CAP) for x in (p, q))
        i = int(np.argmax(np.concatenate([[0.0], np.cumsum(bound - np.minimum(u_, CAP))])))
        j = len(v_) - int(np.argmax(np.concatenate([[0.0], np.cumsum((bound - np.minimum(v_, CAP))[::-1])])))
        if j - i >= least:
            at = np.append(t[k], t[k][-1] + STEP) + a
            p[1], q[0] = float(at[i]), float(at[j])
            if len(out) == 2 or p[1] <= p[0] or q[0] >= q[1]:
                return None                                  # no scene of its own: the place is looked for by all the pictures (turn)
    return [(x, y, z) for x, y, z, _o in out]


def strange_edges(m):
    """(may the dub have something else where the film begins, … where it ends): one of them goes on there although the other one does not. Only where both begin
    or end together nothing has to be looked at."""
    first, last = m.parts[0], m.parts[-1]
    return (first.a > STRANGE or (first.a - first.delay) * m.tempo > STRANGE,
            m.film - last.b > 2 * STRANGE or m.dub - (last.b - last.delay) * m.tempo > STRANGE)


def _unlike(eyes, m, p, a, b, sure=None):
    """(times of the film between a and b, how different the picture of the dub is there when it has the delay of part p); None = cannot be read. sure: (from, to)
    where it is the film for certain: the pictures of both files are put over each other there, otherwise one more would fit at the edge."""
    x, y = eyes.see(0, a, b - a), eyes.see(1, (a - p.delay - eyes.shift - 0.3) * m.tempo, (b - a + 0.6) * m.tempo)
    if x is None or y is None:
        return None
    some = (x[0] >= sure[0]) & (x[0] <= sure[1]) if sure else np.ones(len(x[0]), bool)
    d = min((_difference((x[0] - p.delay - eyes.shift - s) * m.tempo, x[1], *y) for s in (0.0, -0.02, 0.02, -0.04, 0.04)),
            key=lambda d: float(np.nanmean(d[some])) if np.any(~np.isnan(d[some])) else 9.0)
    ok = ~np.isnan(d)
    return (x[0][ok], d[ok]) if ok.sum() >= 20 else None


def _edge(t, d, side):
    """The first picture that is the same in both films (side: the last one and the picture after it), by the difference d of every picture."""
    left, right = np.concatenate([[0.0], np.cumsum(d)]), np.concatenate([np.cumsum(d[::-1])[::-1], [0.0]])
    each = (FITS + DIFFERS) / 2 * np.arange(len(t) + 1)
    return int(np.argmin(left + each[::-1] if side else each + right))


def _sharp_edges(m):
    """(does the film begin inside of the dub, … does it end there): something else is next to it, so it can be seen where exactly"""
    first, last = m.parts[0], m.parts[-1]
    return (first.a > 0.02 and (first.a - first.delay) * m.tempo > SOME, m.film - last.b > 0.02 and m.dub - (last.b - last.delay) * m.tempo > SOME)


def sharp(eyes, m):
    """The beginning of the first part and the end of the last one put to the very picture, when what is next to them in the dub clearly is not the film. Changes the
    map, returns by how much (s)."""
    out = [0.0, 0.0]
    for side, p in enumerate((m.parts[0], m.parts[-1])):
        if not _sharp_edges(m)[side]:
            continue
        at = p.b if side else p.a
        r = _unlike(eyes, m, p, max(0.0, at - BESIDE), min(m.film, at + BESIDE), (at - BESIDE, at - 0.2) if side else (at + 0.2, at + BESIDE))
        if r is None:
            continue
        t, d = r
        k = _edge(t, d, side)
        inside, outside = (d[:k], d[k:]) if side else (d[k:], d[:k])
        if min(len(inside), len(outside)) < 3 or float(np.median(inside)) > FITS or float(np.median(outside)) < DIFFERS:
            continue
        new = float(t[k])
        if side and new <= p.a or not side and new >= p.b:
            continue
        out[side] = round(new - at, 3)
        if side:
            p.b = new
        else:
            p.a = new
    return out


def edges(eyes, m, level=None):
    """A recording often has something else where the film begins or ends (an advert, the logo of the television, another programme), and the sound does
    not say so. The picture of the first and of the last part is compared from the edge of the film inwards until it is the same; what was
    before is left out. Changes the map, returns the s left out at both sides."""
    out = [0.0, 0.0]
    for side, p in enumerate((m.parts[0], m.parts[-1])):
        if not strange_edges(m)[side]:
            continue

        def place(t):
            """1 = the same picture, −1 = another one, 0 = cannot be said"""
            r = _unlike(eyes, m, p, t, t + PIECE)               # noqa: B023
            q = float(np.median(r[1])) if r else 0.5
            return 1 if q <= FITS else -1 if q >= DIFFERS else 0
        strange = same = clearly = None
        for far in INWARD:
            t = p.b - far - PIECE if side else p.a + far
            if t < p.a or t + PIECE > p.b:
                break
            v = place(t)
            if far == 0:                                     # the change may be in the very first piece
                strange, clearly = t, v < 0
            elif v < 0:
                strange, clearly = t, True
            if v > 0:
                same = t
                break
        if strange is None or same is None:
            continue
        while abs(same - strange) > 10.0:                    # nearer and nearer
            t = (same + strange) / 2
            v = place(t)
            if v == 0:
                break
            strange, same = (strange, t) if v > 0 else (t, same)
        r = _unlike(eyes, m, p, min(strange, same), max(strange, same) + PIECE, (same, same + PIECE)) if abs(same - strange) <= LONGEST else None
        if r is None:
            continue
        t, d = r
        k = _edge(t, d, side)
        outside = d[k:] if side else d[:k]
        if not clearly and (len(outside) < 5 or float(np.median(outside)) < DIFFERS):
            continue
        at = float(t[min(k, len(t) - 1)])
        if level is not None:
            at = min(max(quiet_near(level, m, p.delay, at, at - eyes.shift), p.a), p.b)
        out[side] = round(p.b - at if side else at - p.a, 3)
        if side:
            p.b = at
        else:
            p.a = at
        p.curve = [c for c in p.curve if p.a <= c[0] <= p.b] or p.curve[-1:]
        p.clear, p.points = sum(c[2] >= 8.0 for c in p.curve), len(p.curve)
    return out


def _join(m, p, q, early, late, by, level=None):
    """The join between two parts as they are now."""
    loud = 0.0
    if by == "sound" and level is not None:
        i, j = (max(0, int((x - p.delay) * m.tempo * RATE)) for x in (early, late))
        loud = float(np.count_nonzero(level[i:j] > QUIET_DB)) / RATE
    return Join(p.b, q.a, (p.b - p.delay) * m.tempo, (q.a - q.delay) * m.tempo, early, late, round(loud, 2), by)


def _place(eyes, m, p, q, j, level, deep=True):
    """Looks for one join and moves the ends of its parts. Returns (True when the picture confirmed or moved it, None = it does not agree, [parts from p to q],
    [joins between them])."""
    lost = max(0.0, q.delay - p.delay)
    lo, hi = min(j.early, j.a), max(j.late, j.a)
    floor, ceiling = p.a + 0.3, q.b - lost - 0.3
    r = None
    for _ in range(TIMES if deep else 2):
        lo, hi = max(floor, lo), min(ceiling, hi)
        r = turn(eyes, m.tempo, p.delay, q.delay, lo, hi) if hi - lo >= 0 else None
        if r is None or r["sure"]:
            break
        before = lo, hi
        lo, hi = max(floor, lo - GROW * r["further"][0]), min(ceiling, hi + GROW * r["further"][1])
        if (lo, hi) == before:
            break
    eyes.ctx.emit("align.picture", at=round(float(j.a), 2), sound=[round(float(j.early), 2), round(float(j.late), 2)], result=r)
    wide = r is not None and r["strange"] and r["to"] - r["from"] >= OTHER
    if deep and r and (wide or not r["sure"]):
        new = _between(eyes, m, p, q, r, level)
        if new:
            return new
    if not r or not r["sure"]:
        return None if r else False, [p, q], [j]
    if j.late - j.early <= SHARP and deep and not max(j.early - 0.15, r["from"]) <= min(j.late + 0.15, r["to"]):
        return False, [p, q], [j]                # the sound is cut somewhere else than the picture: what is heard decides
    if wide:                                     # the dub shows something else there
        p.b, q.a = max(floor, r["from"]), min(ceiling, r["to"]) + lost
        if level is not None:
            p.b = max(floor, quiet_near(level, m, p.delay, p.b, p.b - r["shift"]))
            q.a = min(q.b - 0.3, quiet_near(level, m, q.delay, q.a, q.a - r["shift"]))
        return True, [p, q], [_join(m, p, q, p.b, p.b, "picture")]
    if r["to"] - r["from"] <= NARROW or r["strange"]:
        at, by, early, late = r["at"], "picture", r["at"], r["at"]
        if level is not None:
            at = quiet_near(level, m, p.delay, at, at - r["shift"])
    else:                                        # a scene in which nothing moves: between its edges the sound decides
        early, late = max(r["from"], float(j.early)), min(r["to"], float(j.late))
        early, late = (early, late) if early <= late else (r["from"], r["to"])
        at, by = min(max(j.a, early), late), "sound"
        if level is not None:
            at = quiet_place(level, (at - p.delay) * m.tempo, (early - p.delay) * m.tempo, (late - p.delay) * m.tempo, 0.06 + 0.25 * (late - early)) / m.tempo + p.delay
    at = min(max(at, floor), ceiling)
    p.b, q.a = at, at + lost
    return True, [p, q], [_join(m, p, q, early, late, by, level)]


def _between(eyes, m, p, q, r, level):
    """The same when the pictures around the join do not fit to either part: maybe there is a short scene of its own, or the film goes on with the same delay.
    None = nothing better was found."""
    lost = max(0.0, q.delay - p.delay)
    for more in AROUND_IT:
        a, b = max(p.a, min(r["from"], p.b) - more), min(q.b, max(r["to"] + lost, q.a) + more)
        rows = path(eyes, m.tempo, p.delay + eyes.shift, q.delay + eyes.shift, a, b)
        if rows:
            break
    else:
        return None
    if len(rows) == 1:
        p.b, p.curve, p.clear, p.points = q.b, p.curve + [[x, round(y + q.delay - p.delay, 5), z] for x, y, z in q.curve], p.clear + q.clear, p.points + q.points
        return True, [p], []
    parts = [p] + [Part(x, y, d - eyes.shift) for x, y, d in rows[1:-1]] + [q]
    p.b, q.a = rows[0][1], rows[-1][0]
    holes = [(x[1], max(x[1], y[0] - max(0.0, y[2] - x[2]))) for x, y in zip(rows, rows[1:])]
    for x in parts[1:-1]:
        eyes.ctx.emit("align.scene", begin=round(x.a, 2), end=round(x.b, 2), delay=round(x.delay, 3))
    joins = [_place(eyes, m, x, y, _join(m, x, y, *h, "picture"), level, deep=False)[2][0] for x, y, h in zip(parts, parts[1:], holes)]
    for x in parts[1:-1]:
        x.curve = [[round(float(v), 2), 0.0, CLEAR] for v in np.arange(x.a + 1.0, x.b - 0.5, 2.0)]
        x.clear = x.points = len(x.curve)
        x.quality = CLEAR
    return True, parts, joins


def look(ctx, good, dub, m, level=None, boxes=None):
    """Lets the picture decide where the joins of a map are, and where the film begins and ends in the dub; scenes between two parts that the sound missed
    are added. level: dB of the dub every 5 ms, for a pause near the place. boxes: as in Eyes, when they are known already (seen.find). Returns (how many
    joins it confirmed or moved, how many joins and parts it does not agree with: the map is wrong there, or the dub has another picture)."""
    wanted = [abs(q.delay - p.delay) >= 0.25 for p, q in zip(m.parts, m.parts[1:])]
    if not any(wanted) and not any(strange_edges(m)) and not any(_sharp_edges(m)):
        return 0, 0
    eyes = Eyes(ctx, good, dub)
    eyes.boxes = boxes
    places = []
    for n, p in enumerate(sorted(m.parts, key=lambda p: p.a - p.b)):
        for f in (0.25, 0.5, 0.75) if n < 4 else (0.5,) if p.b - p.a > 2 * PIECE else ():
            t = p.a + f * (p.b - p.a)
            places.append((t, (t - p.delay) * m.tempo))
    if boxes is None and not eyes.ready(places, m.tempo):
        return 0, 0
    at = [[s for s in eyes.seen if p.a <= s[0] < p.b] for p in m.parts]
    false = [p for p, some in zip(m.parts, at) if p.b - p.a > 2 * PIECE and min((d for _t, d, _o in some), default=0.0) > DIFFERS]
    for p, some in zip(m.parts, at):                     # a short part the sound could not say exactly
        move = [o - eyes.shift for _t, _d, o in some if o is not None]
        if move and p.clear < SURE and abs(np.median(move)) >= ASIDE:
            move = float(np.median(move))
            ctx.emit("align.moved", begin=round(p.a, 2), end=round(p.b, 2), by=round(move, 3))
            p.delay, p.curve = p.delay + move, [[x, round(y - move, 5), z] for x, y, z in p.curve if abs(y - move) < 0.1]
            p.clear, p.points = sum(c[2] >= CLEAR for c in p.curve), len(p.curve)
    done, doubt, parts, joins, gone = 0, len(false), m.parts[:1], [], False
    for n, (j, q) in enumerate(zip(m.joins, m.parts[1:])):
        ctx.check()
        p = parts[-1]
        if q in false and q is not m.parts[-1] and p not in false and q.b - q.a < WRONG:          # another scene sounded like this one
            ctx.emit("align.false", begin=round(q.a, 2), end=round(q.b, 2), delay=round(q.delay, 3))
            gone = True
            doubt -= 1
            continue
        if gone:
            j = _join(m, p, q, p.b, p.b, "sound")
        yes, some, between = _place(eyes, m, p, q, j, level) if wanted[n] or gone else (False, [p, q], [j])
        done += bool(yes)
        doubt += yes is None or gone and not yes
        gone = False
        parts += some[1:]
        joins += between
        ctx.progress((n + 1) / len(wanted))
    m.parts, m.joins = parts, joins
    gone = edges(eyes, m, level)
    if any(gone):
        ctx.emit("align.edges", begin=gone[0], end=gone[1])
    moved = sharp(eyes, m)
    if any(moved):
        ctx.emit("align.sharp", begin=moved[0], end=moved[1])
    return done, doubt
