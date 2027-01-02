"""Separate subtitles fitted to a film (0.36.0-dev.3, alpha): subtitles downloaded for another version of the film are early or late,
run at another speed, or a scene is missing in between. Nothing is known about them but when each caption is on the screen.

Two things in the film say when somebody speaks:
  subtitles   another track of subtitles that fits the film (any language, text or pictures): captions of a translation begin and
              end with the same sentences; exact to hundredths of a second
  speech      the sound itself: when there is no such track; exact to about a tenth of a second

Every caption is tried at every offset and every usual speed. The captions then share one offset as long as possible: a change costs
(a scene that is missing or added), so a few captions that would like to be elsewhere are not enough for it. The result is a map
like for a dub (align.Map) and the captions are moved by retime.move.
"""
from dataclasses import dataclass, field

import numpy as np

from .align import Map, Part
from .align.mapping import FPS_23976
from .retime import Along, kind_of, text_blocks

RATE, SEARCH = 50, 25                        # values per second of what is compared; offsets per second while searching
SPEEDS = (1.0, FPS_23976 / 25, 25 / FPS_23976, 24 / 25, 25 / 24, 1000 / 1001, 1001 / 1000)
REACH = 600.0                                # s the subtitles may be away from the film
LONG = 7.0                                   # s: a longer caption (a song, a mistake) counts only so much
PAUSE = 3.0                                  # s after a caption in which nobody should speak
# How surely a caption belongs where it is, as the natural logarithm of (chance that it looks so at its place / anywhere else). Measured on
# made-up films with three styles of captions (the same times as the pattern, usual, loose). b, e: something begins (ends) with the caption,
# 0…1; s: how much of the caption the pattern is on the screen (speech: how loud the voices are, 0 = on average); p: the same for the
# pause after it.
SUBS_FIT = lambda b, e, s, p: -1.33 + 4.19 * b + 2.15 * e + s * (3.47 * s - 2.70) - 1.31 * p                                # noqa: E731
SPEECH_FIT = lambda b, e, s, p: -0.60 + b + 1.05 * np.minimum(b, 0.6) + 1.70 * np.minimum(s, 0) - 0.85 * p                  # noqa: E731
LOWEST, HIGHEST, OUTSIDE = -2.5, 3.0, -2.0
CHANGE, FARTHER = 11.0, 1.6                  # what another offset costs; more for every doubling of (1 + its distance / BLOCK)
BLOCK = 30.0                                 # s
ODD = {1.0: 0.0, 1000 / 1001: 10.0, 1001 / 1000: 10.0}      # in a short part 0.1 % cannot be seen: such a speed has to be clearly better …
SPEED = 4.0                                  # … and every other one a little
LEAST_LINES, LEAST_FIT = 4, 6.0              # a part has so many captions at least, and they fit so well together
LOST, GONE = 0.5, 3.0                        # what it costs to leave a caption out, and that a whole scene is missing in the film
SURE, MAYBE, WHOLE = 0.35, 0.20, 40.0        # a fit is verified: by how much a caption fits better than in the same subtitles from the end to the
FEW = 10, 0.50                               # so few captions find a place in every film sometimes: under this number they have to fit better
SHARE = 0.75                                 # beginning (on average, all together); share of the groups of captions that agree with their place
GROUP = 12                                   # captions measured together afterwards
PER_PART = 40                                # by the speech alone: with fewer captions per part a cut of a few seconds may have been missed
NEAR = {"subs": 0.25, "speech": 0.5}         # s: such a group agrees
SUBS, SPEECH = "subs", "speech"
VERIFIED, UNVERIFIED, NOT_FOUND = "verified", "unverified", "not_found"


@dataclass
class Reference:
    """When somebody speaks in the film, every 1/RATE s. on: subtitles on the screen (0 | 1), speech: how loud the voices are (0 = on
    average); begins, ends: how much something begins and ends there."""
    on: np.ndarray
    begins: np.ndarray
    ends: np.ndarray = None
    kind: str = SUBS
    name: str = ""
    starts: np.ndarray = None                # s, of the captions


@dataclass
class Fit:
    status: str = NOT_FOUND
    tempo: float = 1.0
    parts: list = field(default_factory=list)      # [{"first", "last": numbers of captions, "delay": s, "fit"}], t_film = delay + t / tempo
    lost: list = field(default_factory=list)       # captions of scenes that are not in the film
    share: float = 0.0
    lines: int = 0
    kind: str = ""
    name: str = ""
    sure: float = 0.0                        # how much better than chance, per caption (natural logarithm)

    def to_dict(self):
        return {"status": self.status, "tempo": float(self.tempo), "parts": [{"first": int(p["first"]), "last": int(p["last"]), "delay": round(float(p["delay"]), 3),
                                                                            "fit": round(float(p["fit"]), 1)} for p in self.parts],
                "lost": len(self.lost), "share": round(float(self.share), 3), "lines": int(self.lines), "kind": self.kind, "name": self.name, "sure": round(float(self.sure), 2)}


# ---------------------------------------------------------------------------------------------------
# What is compared
# ---------------------------------------------------------------------------------------------------
def spans_of(path):
    """[(start s, end s)] of the captions of a file, sorted: text (retime.text_blocks), ASS, PGS (.sup), VobSub (.idx)."""
    from . import subs
    kind = kind_of(path)
    if kind in ("srt", "text"):
        ev = [(a, b) for a, b, _rest, lines in text_blocks(path) if any(x.strip() for x in lines)]
    elif kind == "pgs":
        ev = [(e[0], e[1]) for e in subs.pgs_events(subs.pgs_read(path))]
    elif kind == "vobsub":
        ev = [(e[0], e[1]) for e in subs.vobsub_events(path)]
    else:
        ev = [(e[0], e[1]) for e in subs.text_events(path)]
    return sorted((a, max(a + 0.2, b)) for a, b in ev if b >= a)


def _level(spans, n):
    on = np.zeros(n + 1)
    for a, b in spans:
        i, j = max(0, int(round(a * RATE))), min(n, int(round(min(b, a + LONG) * RATE)))
        if j > i:
            on[i:j] = 1.0
    return on[:n]


def _bumps(times, n, width=0.12):
    """A hill of height 1 at every time."""
    out = np.zeros(n)
    k = np.arange(-int(4 * width * RATE), int(4 * width * RATE) + 1)
    hill = np.exp(-0.5 * (k / (width * RATE)) ** 2)
    for t in times:
        i = int(round(t * RATE))
        a, b = max(0, i + k[0]), min(n, i + k[-1] + 1)
        if b > a:
            out[a:b] = np.maximum(out[a:b], hill[a - i - k[0]:b - i - k[0]])
    return out


def by_subtitles(spans, duration, name=""):
    """Reference from subtitles that fit the film."""
    n = int(duration * RATE) + 1
    return Reference(_level(spans, n), _bumps([a for a, _b in spans], n, 0.12), _bumps([b for _a, b in spans], n, 0.25), SUBS, name, np.array([a for a, _b in spans]))


def by_speech(ear, name=""):
    """Reference from the sound of the film. ear: align.Ear of the track in the original language (with a centre channel, if there is one)"""
    return by_voices(ear.speech, name)


def by_voices(speech, name=""):
    """The same from the level of the voices alone: dB in every 1/50 s (Ear.speech, captions.voices)."""
    from .align.ear import Ear, talk
    v = np.asarray(talk(Ear({}, np.zeros(0), np.asarray(speech, np.float32))), float).ravel()
    sd = float(v.std()) + 1e-9
    on = np.clip((v - v.mean()) / sd, -2.5, 2.5)
    k = int(0.30 * RATE)
    c = np.concatenate([[0.0], np.cumsum(on)])
    i = np.arange(len(on))
    after, before = c[np.minimum(len(on), i + k)] - c[i], c[i] - c[np.maximum(0, i - k)]
    begins = np.maximum(0.0, (after - before) / k)
    return Reference(on - on.mean(), begins, None, SPEECH, name)


# ---------------------------------------------------------------------------------------------------
# Fitting
# ---------------------------------------------------------------------------------------------------
class _Rater:
    """How well every caption fits at every offset (SUBS_FIT, SPEECH_FIT). Offsets −reach … reach in 1/SEARCH s are added to the time of the
    caption in the film (time / tempo); index k = offset · SEARCH + m. Rows are made when they are needed: all of them would be hundreds
    of MB."""

    def __init__(self, spans, ref, tempo, reach):
        self.m = m = int(reach * SEARCH)
        self.w = 2 * m + 1
        self.fit = SUBS_FIT if ref.kind == SUBS else SPEECH_FIT
        pad = m + int((LONG + PAUSE) * SEARCH) + SEARCH
        thin = RATE // SEARCH
        size = len(ref.on) // thin
        n = int(max(spans[-1][1] / tempo, size / SEARCH) * SEARCH) + 2 * pad + SEARCH

        def grid(x):
            out = np.zeros(n, np.float32)
            if x is not None:
                out[pad:pad + size] = x[:size * thin].reshape(size, thin).mean(1)
            return out
        self.begins, self.ends = grid(ref.begins), grid(ref.ends)
        self.total = np.concatenate([[0.0], np.cumsum(grid(ref.on), dtype=np.float64)])
        self.first, self.last = pad, pad + size      # the film
        a = np.array([x[0] for x in spans]) / tempo
        b = np.minimum(np.array([x[1] for x in spans]) / tempo, a + LONG)
        gap = np.clip(np.append(a[1:], a[-1] + LONG), b, b + PAUSE)
        self.t = a
        self.i, self.j, self.k = (np.round(x * SEARCH).astype(int) + pad - m for x in (a, b, gap))
        self.j = np.maximum(self.j, self.i + 1)
        self.k = np.maximum(self.k, self.j)
        steps = np.arange(self.w // int(BLOCK * SEARCH) + 1)
        self.cost = CHANGE + FARTHER * np.log2(1 + np.abs(steps[:, None] - steps[None]))

    def row(self, r, lo=0, hi=None):
        """Ratings of one caption for the offsets lo … hi."""
        hi = self.w if hi is None else hi
        i, j, k = self.i[r], self.j[r], self.k[r]
        t = self.total
        s = (t[j + lo:j + hi] - t[i + lo:i + hi]) / (j - i)
        p = (t[k + lo:k + hi] - t[j + lo:j + hi]) / (k - j) if k > j + 2 else 0.0
        x = np.clip(self.fit(self.begins[i + lo:i + hi], self.ends[j + lo:j + hi], s, p), LOWEST, HIGHEST)
        x[:max(0, self.first - i - lo)] = OUTSIDE
        x[max(0, self.last - j - lo):] = OUTSIDE
        return x.astype(np.float32)

    def sum(self, rows, lo=0, hi=None):
        out = np.zeros((self.w if hi is None else hi) - lo)
        for r in rows:
            out += self.row(r, lo, hi)
        return out

    def at(self, rows, k):
        """Ratings of some captions at one offset."""
        return np.array([self.row(r, k, k + 1)[0] for r in rows])

    def path(self):
        """The best offsets of all captions: ([first, last, index of the offset or None = not in the film], score). A change has its price
        by how far the new offset is, by blocks of offsets; a scene that is not in the film costs something for each of its captions.
        The captions stay in order: an offset falls only by as much as was left out (or was a pause)."""
        n, size = len(self.t), int(BLOCK * SEARCH)
        down = (np.arange(len(self.cost))[:, None] - np.arange(len(self.cost))[None] - 1) * size + 1       # from a block to another one: at least
        blocks = len(self.cost)
        whole = np.full(blocks * size, -1e9)
        at, own = np.arange(blocks) * size, np.arange(blocks)
        best = self.row(0).astype(np.float64)
        lost, last, since = -GONE - LOST, self.m, -1e9       # nobody knows where we are; where we were before, and when
        moved, came, out_from = [], np.zeros((n, blocks), np.int32), np.full(n, -1)
        for r in range(1, n):
            whole[:self.w] = best
            v = whole.reshape(blocks, size)
            i = np.argmax(v, axis=1)
            tops = v[own, i]
            ways = np.where(down > (self.t[r] - self.t[r - 1]) * SEARCH, -1e9, tops[:, None] - self.cost)
            source = np.argmax(ways, axis=0)
            other = ways[source, own]
            came[r] = (at + i)[source]
            back = np.where(last - at - size + 1 > (self.t[r] - since) * SEARCH, -1e9, lost - self.cost[last // size])
            k = int(np.argmax(tops))
            from_lost = back > other
            came[r][from_lost] = -1
            other = np.repeat(np.maximum(other, back), size)[:self.w]
            moved.append(np.packbits(best < other))
            if tops[k] - GONE > lost:                # the scene begins here
                lost, last, since = tops[k] - GONE, int(at[k] + i[k]), self.t[r - 1]
                out_from[r] = last
            lost -= LOST
            np.maximum(best, other, out=best)
            best += self.row(r)
        k = int(np.argmax(best))
        score, out = float(best[k]), [[n - 1, n - 1, k]]
        if lost > score:
            score, k, out = float(lost), None, [[n - 1, n - 1, None]]
        for r in range(n - 1, 0, -1):
            before = k
            if k is None:
                if out_from[r] >= 0:
                    before = int(out_from[r])
            elif moved[r - 1][k >> 3] >> (7 - (k & 7)) & 1:
                before = int(came[r][k // size])
                before = None if before < 0 else before
            if before != k or (k is None) != (before is None):
                out.append([r - 1, r - 1, before])
                k = before
            out[-1][0] = r - 1
        return out[::-1], score


def _settled(rate, rows):
    """Parts of the best way that say something; what was in the others is decided later (_between)."""
    parts = [{"first": a, "last": b, "k": k, "fit": float(rate.at(range(a, b + 1), k).sum())} for a, b, k in rows if k is not None]
    parts = [p for p in parts if p["fit"] >= LEAST_FIT and p["last"] - p["first"] + 1 >= LEAST_LINES]

    def place(p, r):
        return rate.t[p[r]] + p["k"] / SEARCH
    n = 1
    while n < len(parts):                            # two parts cannot be in the same place of the film
        a, b = parts[n - 1], parts[n]
        if place(b, "first") < place(a, "last") - 1.0 and min(a["fit"], b["fit"]) < 0.25 * max(a["fit"], b["fit"]):
            del parts[n - 1 if a["fit"] < b["fit"] else n]
            n = max(1, n - 1)
        else:
            n += 1
    n = 1
    while n < len(parts):                            # the same offset on both sides of a part that was none
        a, b = parts[n - 1], parts[n]
        if abs(a["k"] - b["k"]) <= 1 and not any(k is None and a["last"] < x and y < b["first"] for x, y, k in rows):
            a["last"], a["fit"] = b["last"], a["fit"] + b["fit"]
            del parts[n]
        else:
            n += 1
    return parts


def _between(rate, p, q):
    """Which captions belong to the part p and which to the next one q; the ones in the middle may belong to a scene that is not in the
    film. Changes the parts, returns the captions that are left out."""
    t, step = rate.t, max(0.0, (p["k"] - q["k"]) / SEARCH)                       # > 0: the scene is in the subtitles and not in the film
    lo, far = p["last"] + 1, q["first"] - 1                                      # nobody knows about the captions between them
    while far + 1 < q["last"] and t[far + 1] - t[p["last"]] <= 30:
        far += 1                                                                 # the last one the first part could have
    while lo - 1 > p["first"] and t[q["first"]] - t[lo - 1] <= step + 30:
        lo -= 1
    hi = far
    while hi + 1 < q["last"] and t[hi + 1] <= t[far] + step + 1:
        hi += 1                                                                  # … and what would then be in its way
    if lo > hi:
        return []                                                                # a long pause at the cut: nothing to decide
    rows = list(range(lo, hi + 1))
    u = np.concatenate([[0.0], np.cumsum(rate.at(rows, p["k"]))])                # the first part has rows[:i]
    v = np.concatenate([np.cumsum(rate.at(rows, q["k"])[::-1])[::-1], [0.0]])    # the second one rows[k:]
    best = None
    for i in range(far - lo + 2):
        last = t[lo + i - 1] + (p["k"] - rate.m) / SEARCH
        k = i
        while k < len(rows) and t[rows[k]] + (q["k"] - rate.m) / SEARCH < last + 0.2:
            k += 1                                                               # it would be before the last one of the first part
        s = u[i] + v[k] - LOST * (k - i)
        if best is None or s > best[0]:
            best = (s, i, k)
    _s, i, k = best
    p["last"], q["first"] = rows[0] + i - 1, rows[0] + k
    return rows[i:k]


def _fine(rate, spans, rows, ref, tempo, k):
    """The offset in s to hundredths of a second. Subtitles: where most of the captions begin together with one of the reference; speech:
    the top of the curve."""
    delay = (k - rate.m) / SEARCH
    a = np.array([spans[r][0] for r in rows]) / tempo + delay
    if ref.starts is not None and len(ref.starts) > 1:
        i = np.clip(np.searchsorted(ref.starts, a), 1, len(ref.starts) - 1)
        x = np.where(a - ref.starts[i - 1] <= ref.starts[i] - a, ref.starts[i - 1], ref.starts[i]) - a
        x = x[np.abs(x) <= 0.6]
        if len(x) < 4:
            return delay
        grid = np.arange(-0.6, 0.601, 0.005)
        c = float(grid[int(np.argmax(np.exp(-0.5 * ((grid[:, None] - x[None]) / 0.05) ** 2).sum(1)))])
        x = x[np.abs(x - c) <= 0.12]
        return delay + (float(np.median(x)) if len(x) else c)
    v = rate.sum(rows, max(0, k - 2), min(rate.w, k + 3))
    i = int(np.argmax(v))
    if 0 < i < len(v) - 1:
        bend = v[i - 1] - 2 * v[i] + v[i + 1]
        i += float(np.clip(0.5 * (v[i - 1] - v[i + 1]) / bend, -0.5, 0.5)) if bend < 0 else 0.0
    return (max(0, k - 2) + i - rate.m) / SEARCH


def fit(spans, ref, duration, speeds=SPEEDS, reach=REACH, check=None):
    """Fit of captions [(start, end)] to a film of `duration` s."""
    f = Fit(lines=len(spans), kind=ref.kind, name=ref.name)
    if len(spans) < LEAST_LINES or not np.any(ref.on):
        return f
    reach = min(reach, max(duration, 60.0))
    best = None
    for tempo in speeds:
        if check:
            check()
        rate = _Rater(spans, ref, tempo, reach)
        rows, score = rate.path()
        if best is None or score - ODD.get(tempo, SPEED) > best[0] - ODD.get(best[1], SPEED):
            best = (score, tempo, rows, rate)
    score, tempo, rows, rate = best
    f.tempo = tempo
    # the same captions from the end to the beginning fit only by chance: what that gives is the measure
    end = spans[-1][1]
    chance = _Rater(sorted((end - b, end - a) for a, b in spans), ref, tempo, reach).path()[1]
    f.sure = (score - chance) / len(spans)
    parts = _settled(rate, rows) if f.sure >= (MAYBE if len(spans) >= FEW[0] else FEW[1]) else []
    if not parts:
        return f
    lost = []
    for p, q in zip(parts, parts[1:]):
        lost += _between(rate, p, q)
    parts[0]["first"], parts[-1]["last"] = 0, len(spans) - 1
    for p in parts:
        own = range(p["first"], p["last"] + 1)
        p["fit"] = float(rate.at(own, p["k"]).sum())
        p["delay"] = _fine(rate, spans, own, ref, tempo, p["k"])
    parts = _joined(parts)
    f.share = _agreement(rate, parts, NEAR[ref.kind])
    f.parts, f.lost = [{k: p[k] for k in ("first", "last", "delay", "fit")} for p in parts], sorted(lost)
    enough = ref.kind == SUBS or len(spans) >= PER_PART * len(parts) or len(parts) == 1
    f.status = VERIFIED if f.sure >= SURE and score - chance >= WHOLE and f.share >= SHARE and enough else UNVERIFIED if f.share >= 0.5 else NOT_FOUND
    return f


def _joined(parts):
    """Neighbours with the same offset are one part."""
    out = [dict(parts[0])]
    for p in parts[1:]:
        q = out[-1]
        if abs(p["delay"] - q["delay"]) <= 0.06:
            n = q["last"] - q["first"] + 1, p["last"] - p["first"] + 1
            q["delay"] = (q["delay"] * n[0] + p["delay"] * n[1]) / sum(n)
            q["fit"] += p["fit"]
            q["last"] = p["last"]
        else:
            out.append(dict(p))
    return out


def _agreement(rate, parts, near):
    """Share of the groups of captions whose own best offset within some seconds is the one they got. Where no part has enough captions for a group (forced
    captions of a film), every part is one."""
    good = total = 0
    w = int(6 * SEARCH)
    few = all(p["last"] - p["first"] + 2 <= GROUP // 2 for p in parts)
    for p in parts:
        k = int(round(p["delay"] * SEARCH)) + rate.m
        for i in [p["first"]] if few else range(p["first"], p["last"] + 2 - GROUP // 2, GROUP):
            a, b = max(0, k - w), min(rate.w, k + w + 1)
            v = rate.sum(range(i, min(p["last"] + 1, i + GROUP)), a, b)
            total += 1
            good += abs(int(np.argmax(v)) + a - k) <= near * SEARCH
    return good / total if total else 0.0


def to_map(f, spans, duration):
    """The fit as align.Map, for retime.Along: every caption goes where its part goes."""
    m = Map(status="found" if f.parts else "not_found", tempo=f.tempo, film=duration, dub=spans[-1][1] if spans else 0.0)
    for n, p in enumerate(f.parts):
        a, b = spans[p["first"]][0] / f.tempo + p["delay"] - 0.01, spans[p["last"]][1] / f.tempo + p["delay"] + 0.01
        m.parts.append(Part(max(0.0, a) if n else 0.0, min(duration, b) if n + 1 < len(f.parts) else duration, p["delay"], p.get("fit") or 0.0))
    return m


def moves(f, spans, duration):
    """What retime.move needs."""
    return Along(to_map(f, spans, duration))
