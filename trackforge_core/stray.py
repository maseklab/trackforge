"""Does a part of the film lie elsewhere in the dub than the rest of it? (0.36.0-dev.9)

A check by single places passes when the places that say something agree. A place that says nothing is nothing unusual: people talk there, or it is
quiet. But it says nothing also where the dub is quite somewhere else – and the first and the last three percent of the film are not looked at at all,
although the versions of a film differ there most often: a shorter intro, titles cut another way.

So the beginning, the end and the long stretches without a single clear place are listened to once more, this time in a wide surroundings of the dub.
Only when neighbouring pieces of the film are clearly found somewhere else, all of them by the same offset, and nothing of them where they should be,
the dub does not fit there. Where there is silence, other music or only speech, nothing is claimed."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import start
from .align import place
from .align.ear import BANDS, RATE
from .dsp import stretch_by_resample
from .measure import channel_mixes, extract_window, measure_anchor

PIECE, HOP = 30.0, 15.0                      # s: pieces of the film that are looked for
REACH = 90.0                                 # s: how far from its place
BLOCK = 240.0                                # s that are read at once
FROM = 25.0                                  # s: a shorter beginning or end cannot be judged
PROBE, WINDOW = 60.0, 20.0                   # s: how far apart the edges are asked first whether they simply fit, and by how much sound
INSIDE, SHARE, MOST = 240.0, 0.08, 4         # s, share of the film: how long nothing has to be heard inside of the film, and how many such stretches
HERE, NOT_HERE = 0.5, 0.35                   # a piece that fits at its place at least so well (share of the best place) is not elsewhere; so badly = surely not here
ROW = 3                                      # so many clear pieces in a row that are not here are enough, whatever each of them says (bars that are repeated)
APART, AGREE = 0.06, 0.08                    # s: a smaller difference is not worth it; so near to each other the pieces have to be
WEAK, CLEAR = 5.0, 10.0                      # quality of a single piece that is taken, and of all of them together
BIT, SAYS, BITS = 7.5, 2.5, 4                # s, quality, count: short bits of sound that have to agree one by one (one repeated jingle is not enough)


def zones(places, window, duration):
    """Stretches where nothing was heard: [(from, to, "start" | "end" | "inside")]. places: s where clear places begin."""
    places = sorted(places)
    inside = sorted(((b - a - window, a + window, b) for a, b in zip(places, places[1:]) if b - a - window >= max(INSIDE, SHARE * duration)), reverse=True)[:MOST]
    return [(0.0, places[0], "start"), *((a, b, "inside") for _n, a, b in sorted(inside, key=lambda x: x[1])), (places[-1] + window, duration, "end")]


def _shrink(ctx, model, check, a, b, kind, tol, duration):
    """The edges without what fits: places right at the edge are asked first, that is cheap and mostly enough."""
    if b - a < WINDOW + 3:
        return a, b
    n = int((b - a - WINDOW - 3) // PROBE) + 1
    times = [a + 3 + PROBE * k for k in range(n)] if kind == "start" else [b - WINDOW - 3 - PROBE * k for k in range(n)]
    with ThreadPoolExecutor(max_workers=max(1, min(n, ctx.workers or 4))) as ex:
        pts = list(ex.map(lambda t: measure_anchor(ctx, check.good, check.bad, model, t, WINDOW, pct=t / duration, same_lang=check.is_same_lang()), times))
    fits = [p.t_good for p in pts if p.offset is not None and p.counted and abs(p.offset) <= tol]
    if not fits:
        return a, b
    return (a, min(fits)) if kind == "start" else (max(fits) + WINDOW, b)


def _bits(x, y, k):
    """Which short bits of the piece x (bands × values) say that it lies at the value k of y: [number of the bit]"""
    n, good = int(BIT * RATE), []
    for i in range(0, x.shape[1] - n + 1, n):
        if k + i < 8 or k + i + n + 8 > y.shape[1]:
            continue
        p, best = x[:, i:i + n], 0.0
        for d in range(-4, 5, 2):                        # ±20 ms
            q = y[:, k + i + d:k + i + d + n]
            e = float(((p * p).sum(0) * (q * q).sum(0)).sum()) / BANDS
            best = max(best, float((p * q).sum()) / (e + 1e-6) ** 0.5)
        if best >= SAYS:
            good.append(i // n)
    return good


def _listen(ctx, model, check, a, b, dur_bad):
    """[[from, to, offset against the model, quality, quality at its place, [s of the film where the bits that say so begin]]] of the pieces of the film
    between a and b."""
    t, d = model.tempo, model.delay
    lo, hi = max(0.0, a - d - REACH), min(dur_bad / t, b - d + REACH)
    if hi - lo < PIECE:
        return []
    film, dub = extract_window(ctx, check.good, a, b - a), extract_window(ctx, check.bad, lo * t, (hi - lo) * t)
    if film is None or dub is None:
        return []
    film, dub, same = channel_mixes(film), channel_mixes(dub), check.is_same_lang()
    if abs(1.0 - t) > 1e-9:
        dub = {k: np.asarray(stretch_by_resample(v.astype(np.float32), t), np.float64) for k, v in dub.items()}
    y, out, sr = {k: place.features(v) for k, v in dub.items()}, [], RATE * 40
    at = np.arange(0.0, max(0.0, b - a - PIECE) + 0.01, HOP)
    if b - a - PIECE - at[-1] > 2:
        at = np.append(at, b - a - PIECE)
    for s in at:
        ctx.check()
        x = {k: place.features(v[int(s * sr):int((s + PIECE) * sr)]) for k, v in film.items()}
        r = start.match(x, y, same, at=a + s - d - lo)
        if r is None:
            continue
        where, q, here, (m, n) = r
        out.append([a + s, a + s + PIECE, a + s - lo - where - d, q, here, [a + s + k * BIT for k in _bits(x[m], y[n], int(round(where * RATE)))]])
    return out


def _together(run):
    """Quality of neighbouring pieces that say the same, as one: what two of them have in common counts once."""
    total = sum(p[3] ** 2 for p in run)
    for p, q in zip(run, run[1:]):
        total -= max(0.0, p[1] - q[0]) / PIECE * min(p[3], q[3]) ** 2
    return max(0.0, total) ** 0.5


def elsewhere(pieces):
    """[{"from", "to", "by"}] – runs of neighbouring pieces that lie at another place, all by the same offset."""
    out, run = [], []

    def close():
        bits = []
        for t in sorted(t for p in run for t in p[5]):
            if not bits or t - bits[-1] > BIT / 2:
                bits.append(t)
        if len(run) > 1 and run[-1][1] - run[0][0] >= PIECE + HOP - 0.1 and len(bits) >= BITS and _together(run) >= CLEAR:
            out.append({"from": round(run[0][0], 1), "to": round(run[-1][1], 1), "by": round(float(np.median([p[2] for p in run])), 4)})
        run.clear()
    for p in pieces:
        moved = p[3] >= WEAK and p[4] < HERE * p[3] and abs(p[2]) > APART
        if moved and (not run or abs(p[2] - run[-1][2]) <= AGREE and p[0] - run[-1][0] <= 2 * HOP + 0.1):
            run.append(p)
        elif moved and p[3] >= start.CLEAR or p[4] >= start.CLEAR:      # clearly at a third place, or just where it should be
            close()
            if moved:
                run.append(p)
        elif moved:
            # it says something else, but not clearly: what it begins is tried as well
            if len(run) < 2:
                run[:] = [p]
    close()
    row = []
    for p in [*pieces, None]:
        if p and p[3] >= start.CLEAR and p[4] < NOT_HERE * p[3] and abs(p[2]) > APART and len(p[5]) >= BITS - 1:
            row.append(p)
            continue
        if len(row) >= ROW and not any(x["from"] < row[-1][1] and row[0][0] < x["to"] for x in out):
            out.append({"from": round(row[0][0], 1), "to": round(row[-1][1], 1), "by": round(min((q[2] for q in row), key=abs), 4)})
        row = []
    return sorted(out, key=lambda x: x["from"])


def look(ctx, model, check, result, dur_good, dur_bad):
    """What of the film lies elsewhere in the dub, [{"from", "to": s of the film, "by": s}] (by = how much later than the model says). model: with the final
    offset, check and result: a check by places that passed (verify.Check, CheckResult)."""
    clear = [p.t_good for p in result.points if p.offset is not None and p.counted and abs(p.offset - (result.median or 0.0)) <= result.tol]
    if len(clear) < 2:
        return []
    window, found = result.limits.get("window") or WINDOW, []
    for a, b, kind in zones(clear, window, dur_good):
        if kind != "inside":
            a, b = _shrink(ctx, model, check, a, b, kind, max(result.tol, APART), dur_good)
            if b - a < FROM:
                continue
            # a little of what fits belongs to it: the change may be right at its beginning
            a, b = (a, min(b + HOP, dur_good)) if kind == "start" else (max(0.0, a - HOP), b)
            blocks = [(s, min(b, s + BLOCK)) for s in np.arange(a, b - PIECE + 1, BLOCK - HOP)] if b - a <= 3 * BLOCK else \
                [(a, a + BLOCK), (b - BLOCK, b)]
        else:
            third = (b - a) / 3
            blocks = [(a + k * third - 30, a + k * third + 30) for k in (1, 2)]
        for s, e in blocks:
            if e - s < PIECE:
                continue
            found += elsewhere(_listen(ctx, model, check, float(s), float(e), dur_bad))
    found.sort(key=lambda x: x["from"])
    return found


def mark(ctx, model, check, result, dur_good, dur_bad):
    """A check that passed fails when a part of the film lies elsewhere: the offset jumps there. Returns what look found."""
    ctx.emit("stray.look")
    found = look(ctx, model, check, result, dur_good, dur_bad)
    if not found:
        return found
    jumps = []
    for x in found:
        first = x["from"] < 1 or x["to"] < min(p.t_good for p in result.points if p.offset is not None and p.counted) + PIECE
        at, before, after = (x["to"], x["by"], 0.0) if first else (x["from"], 0.0, x["by"])
        jumps.append({"pct": round(at / dur_good, 4), "t": at, "before": before, "after": after, "size": round(after - before, 4), "n_before": 0, "n_after": 0,
                      "consistent": True})
    result.passed, result.reason, result.jumps = False, "jump", jumps
    result.limits["stray"] = found
    ctx.emit("stray.found", level="warn", track=result.track, parts=found)
    return found
