"""Which files belong together, by their sound (0.36.0-dev.5, alpha).

Episodes whose names say nothing, a series that somebody numbered in another way, another copy of a film somewhere in a folder: a few
windows of every film are looked for in whole dubs. The features are those of align/, so another language, a worn recording, another speed
or cuts do not matter. What all episodes have in common – the theme, the same laughter – finds its place too, therefore one window says
nothing: several of them have to agree, in the same order and at about the same distances. Films that stay without a dub (nearly nothing
but dialogue) are compared as a whole, which also hears when somebody speaks.
"""
import math
import os
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, field

import numpy as np

from .align.ear import COARSE, Ear, coarse, listen
from .align.mapping import FOUND, SPEEDS, SURE
from .align.mapping import find as whole_map
from .align.search import NOISE, WIN, Field, chain, peaks, together, window
from .context import ToolError
from .measure import SR_MEASURE, Track, extract_window

WINDOWS = 10                                 # of every film
SPARE = 4 * COARSE                           # around a window, so that its edges are treated as in the whole film
LONG = int(WIN * 1.06)                       # a window for a faster dub needs a longer piece of the film
ENOUGH, LEAST = 0.4, 4                       # share and number of windows that have to agree
AHEAD, HALF = 3, 0.5                         # windows more than in any other file and share of all windows: then it is sure
WHOLE = 60                                   # pairs at most that are compared as a whole


@dataclass
class Sample:
    """A few windows of a film."""
    seconds: float
    starts: list                             # coarse values from the beginning of the film
    x: dict = field(default_factory=dict)    # signal → [features of the window, or None]


@dataclass
class Match:
    hits: int = 0                            # windows that agree
    of: int = 0                              # windows that were looked for
    tempo: float = 1.0
    score: float = 0.0
    places: list = field(default_factory=list)      # [(s of the film, s of the dub, quality)]

    @property
    def same(self):
        return self.hits >= max(LEAST, ENOUGH * self.of)


def starts_of(seconds, count=WINDOWS):
    """Where the windows begin: not at the very beginning and end, where all episodes sound the same."""
    last = seconds * COARSE - LONG
    if last <= 0:
        return []
    a, b = 0.1 * last, 0.92 * last
    return sorted({int(x) for x in np.linspace(a, b, count)}) if b - a > WIN else [int(last / 2)]


def sample(read, seconds, count=WINDOWS, check=None):
    """Sample of a film. read(a, b) gives the samples a…b as for align.ear.listen, or None when they cannot be read."""
    s = Sample(seconds, starts_of(seconds, count))
    unit = SR_MEASURE // COARSE
    for n, at in enumerate(s.starts):
        if check:
            check()
        before = min(at, SPARE)
        size = LONG + before + SPARE
        x = read((at - before) * unit, (at + LONG + SPARE) * unit)
        if x is None:
            continue
        e = listen(lambda a, b, x=x: np.pad(x[max(0, a):max(0, b)], ((max(0, -a), max(0, b - max(len(x), max(0, a)))), (0, 0))), size * unit)
        for k, v in e.onsets.items():
            s.x.setdefault(k, [None] * len(s.starts))[n] = coarse(v)[:, before:before + LONG]
    return s


def taste(ctx, track, seconds, count=WINDOWS):
    """Sample of an audio track of a file (measure.Track): only the windows are read."""
    return sample(lambda a, b: extract_window(ctx, track, a / SR_MEASURE, (b - a) / SR_MEASURE), seconds, count, ctx.check)


class Whole:
    """A whole dub, ready for looking for windows in it."""

    def __init__(self, ear):
        self.seconds = ear.seconds
        self.fields = {k: Field(coarse(v)) for k, v in ear.onsets.items()}

    def pairs(self, s):
        out = [(k, k) for k in ("no_center", "side") if k in s.x and k in self.fields]
        if "no_center" in s.x and "no_center" not in self.fields:
            out.append(("no_center", "full"))
        if "no_center" in self.fields and "no_center" not in s.x:
            out.append(("full", "no_center"))
        return out + [("full", "full")] if "full" in s.x and "full" in self.fields else out

    def find(self, s, tempos=SPEEDS, check=None):
        """Match of a film (Sample) with this dub."""
        pairs, best = self.pairs(s), Match(of=len(s.starts))
        rows = [n for n in range(len(s.starts)) if pairs and all(s.x[a][n] is not None for a, _b in pairs)]
        if not rows:
            return best
        for tempo in tempos:
            if check:
                check()
            z = together([self.fields[b].look(np.stack([window(s.x[a][n], 0, tempo) for n in rows])) for a, b in pairs])
            way = chain([(s.starts[n], p - WIN, q) for n, row in zip(rows, z) for p, q in peaks(row)], tempo)
            m = Match(sum(q >= SURE for _s, _p, q in way), len(s.starts), tempo, round(sum(min(25.0, q) - NOISE for _s, _p, q in way), 1),
                      [(round(a / COARSE, 1), round(p / COARSE, 1), round(q, 1)) for a, p, q in way])
            if (m.hits, m.score) > (best.hits, best.score):
                best = m
            if best.hits >= 0.8 * best.of:
                break
        return best


def pair_up(table):
    """Which film belongs to which dub. table: [[Match of film i in dub k, None = not compared]]. Returns [(film, dub, sure)], every film
    at most once. A dub may have two films (a double episode) when they lie in different parts of it."""
    found = sorted(((m.hits / max(1, m.of), m.score, i, k) for i, row in enumerate(table) for k, m in enumerate(row) if m is not None and m.same), reverse=True)
    out, films, used = [], set(), {}
    for _share, _score, i, k in found:
        m = table[i][k]
        mine = (m.places[0][1], m.places[-1][1])
        if i in films or any(mine[0] < b and a < mine[1] for a, b in used.get(k, [])):
            continue
        films.add(i)
        used.setdefault(k, []).append(mine)
        others = [x.hits for n, x in enumerate(table[i]) if n != k and x is not None] + [
            row[k].hits for n, row in enumerate(table) if n != i and row[k] is not None and row[k].places and row[k].places[0][1] < mine[1] and mine[0] < row[k].places[-1][1]]
        out.append((i, k, m.hits - max(others, default=0) >= AHEAD and m.hits >= HALF * m.of))
    return sorted(out)


def tempos_for(film, dub, known=()):
    """Usual speeds: first those that other pairs of the same series have, then those that explain the lengths (s) of both files."""
    return tuple(sorted(SPEEDS, key=lambda s: (s not in known, abs(math.log(dub / s / film)) > 0.02 if film and dub else 0)))


class Quiet:
    """Stands for a Ctx where nothing is told and nothing can be stopped."""

    def check(self):
        pass

    def progress(self, x):
        pass

    def emit(self, code, **data):
        pass

    def span(self, a, b):
        return nullcontext()


def match(films, dubs, take, hear, maybe=None, whole=None, ctx=None):
    """Pairs of films and dubs: [(film, dub, sure)], and the table of what was compared. films, dubs: lengths in seconds.
      take(i)      Sample of a film, None = cannot be read
      hear(k)      Ear of a whole dub (align.ear), None = cannot be read
      maybe(i, k)  False = they are not compared at all (another length, another year)
      whole(i)     Ear of a whole film, for those that stay without a dub; None = such films are left alone
    Both lists should be sorted by the names: the order decides what is tried first."""
    ctx = ctx or Quiet()
    table = [[None] * len(dubs) for _ in films]
    ok = maybe or (lambda i, k: True)
    first, second = 0.25, 0.85 if whole else 1.0
    samples = {}
    for i in range(len(films)):
        ctx.check()
        if any(ok(i, k) for k in range(len(dubs))):
            ctx.emit("alike.film", n=i + 1, of=len(films))
            with ctx.span(first * i / len(films), first * (i + 1) / len(films)):
                samples[i] = take(i)
        ctx.progress(first * (i + 1) / len(films))
    samples = {i: s for i, s in samples.items() if s is not None and s.x}
    known = Counter()                                        # speed → how many pairs have it
    for k in range(len(dubs)):
        ctx.check()
        mine, ear = [i for i in samples if ok(i, k)], None
        if mine:
            ctx.emit("alike.dub", n=k + 1, of=len(dubs))
            with ctx.span(first + (second - first) * k / len(dubs), first + (second - first) * (k + 0.9) / len(dubs)):
                ear = hear(k)
        if ear is not None:
            w = Whole(ear)
            usual = max(known, key=known.get, default=None)
            settled = usual is not None and known[usual] >= 2
            for i in sorted(mine, key=lambda i: abs(i - k)):
                m = table[i][k] = w.find(samples[i], (usual,) if settled else tempos_for(films[i], dubs[k], known), ctx.check)
                known[m.tempo] += m.same
            if settled and not any(table[i][k].same for i in mine):
                for i in mine:                               # one file may have another speed than the rest
                    m = w.find(samples[i], [t for t in tempos_for(films[i], dubs[k]) if t != usual], ctx.check)
                    table[i][k] = max(table[i][k], m, key=lambda m: (m.hits, m.score))
        ctx.progress(first + (second - first) * (k + 1) / len(dubs))
    pairs = pair_up(table)
    if whole:
        with ctx.span(second, 1.0):
            pairs = _as_a_whole(films, dubs, table, pairs, hear, whole, ok, known, ctx)
    ctx.progress(1.0)
    return pairs, table


def _as_a_whole(films, dubs, table, pairs, hear, whole, ok, known, ctx):
    """Films without a dub against dubs without a film, the most likely pairs first."""
    lone = [i for i in range(len(films)) if i not in {p[0] for p in pairs}]
    free = [k for k in range(len(dubs)) if k not in {p[1] for p in pairs}]
    usual, left, out = max(known, key=known.get, default=0), WHOLE, list(pairs)
    usual = usual if known[usual] else None
    for n, i in enumerate(lone):
        some = sorted((k for k in free if ok(i, k)), key=lambda k: (-(table[i][k].score if table[i][k] else 0), abs(i - k)))
        if not some or left <= 0:
            continue
        ctx.emit("alike.whole", n=n + 1, of=len(lone))
        with ctx.span(n / len(lone), (n + 0.5) / len(lone)):
            film = whole(i)
        for k in some if film is not None else []:
            ctx.check()
            dub = hear(k) if left > 0 else None
            left -= 1
            m = whole_map(film, dub, (usual, 1.0) if usual else None, check=ctx.check) if dub is not None else None
            if m is not None and m.status == FOUND:
                out.append((i, k, True))
                free.remove(k)
                hits = table[i][k].hits if table[i][k] else 0
                table[i][k] = Match(hits, WINDOWS, m.tempo, round(100 * m.share, 1), [(round(p.a, 1), round((p.a - p.delay) * m.tempo, 1), p.quality) for p in m.parts])
                break
        ctx.progress((n + 1) / len(lone))
    return sorted(out)


# --- files --------------------------------------------------------------------------------------------
def _sound(tracks):
    return [t for t in tracks["audio"] if not t.get("is_comm") and not t.get("is_ad")] or tracks["audio"]


def tracks_to_compare(films, dubs, langs=()):
    """Which track of every file is heard. films, dubs: lists of probe.probe_tracks or None. A language that most of both sides have says the
    most; otherwise the original of the film and the dub (a track in one of `langs`, or the first one)."""
    def langs_of(side):
        return Counter(x for t in side if t for x in {a["lang_raw"] for a in _sound(t)} if x != "und")
    a, b = langs_of(films), langs_of(dubs)
    n, m = max(1, sum(t is not None for t in films)), max(1, sum(t is not None for t in dubs))
    both = [x for x in a if a[x] >= 0.5 * n and b[x] >= 0.5 * m]
    common = max(both, key=lambda x: (x not in langs, a[x] / n + b[x] / m), default=None)

    def pick(tracks, wanted):
        if not tracks or not tracks["audio"]:
            return None
        sound = _sound(tracks)
        return next((t for x in wanted for t in sound if t["lang_raw"] == x), sound[0])["idx"]
    return [pick(t, [common] if common else []) for t in films], [pick(t, ([common] if common else []) + list(langs)) for t in dubs]


def match_files(ctx, films, dubs, tmp, langs=(), maybe=None, whole=True):
    """Which dub file belongs to which film. films, dubs: paths sorted by name; langs: languages of the dubs; maybe(film, dub) as in match();
    whole: films that stay alone are compared from the beginning to the end.
    Returns {"pairs": [{"film", "dub", "sure", "tempo", "hits", "of"}], "errors": {path: why}}. tmp: a folder for what was heard."""
    from .align.files import hear
    from .probe import ProbeError, get_duration, probe_tracks
    info, errors = {}, {}
    for p in [*films, *dubs]:
        ctx.check()
        try:
            info[p] = probe_tracks(ctx, p, estimate=False), get_duration(ctx, p)
        except (ToolError, ProbeError, OSError, ValueError) as e:
            info[p], errors[p] = (None, 0.0), str(e)[:200]
    ia, ib = tracks_to_compare([info[p][0] for p in films], [info[p][0] for p in dubs], langs)

    def track(path, idx):
        t = next(t for t in info[path][0]["audio"] if t["idx"] == idx)
        return Track(path, idx, int(t["channels"] or 0), t["lang_raw"])

    def guard(path, idx, fn):
        if idx is None:
            errors.setdefault(path, "no audio")
            return None
        try:
            return fn(track(path, idx))
        except (ToolError, ProbeError, OSError, ValueError) as e:
            errors[path] = str(e)[:200]
            return None

    def keep(name, path, idx):
        """What was heard of a whole track; kept on the disk, because it may be needed once more."""
        f = os.path.join(tmp, name + ".npz")
        if not os.path.exists(f):
            e = guard(path, idx, lambda t: hear(ctx, [t], tmp)[0])
            if e is None:
                return None
            np.savez(f, _level=e.level.astype(np.float32), _speech=e.speech.astype(np.float32), **e.onsets)
            return e
        with np.load(f) as d:
            return Ear({k: d[k] for k in d.files if k[0] != "_"}, d["_level"], d["_speech"])

    pairs, table = match([info[p][1] for p in films], [info[p][1] for p in dubs],
                         lambda i: guard(films[i], ia[i], lambda t: taste(ctx, t, info[films[i]][1])), lambda k: keep(f"dub{k}", dubs[k], ib[k]),
                         (lambda i, k: maybe(films[i], dubs[k])) if maybe else None, (lambda i: keep(f"film{i}", films[i], ia[i])) if whole else None, ctx)
    return {"pairs": [{"film": films[i], "dub": dubs[k], "sure": sure, "tempo": table[i][k].tempo, "hits": table[i][k].hits, "of": table[i][k].of} for i, k, sure in pairs], "errors": errors}
