"""The sound of a dub along a map that is already known (0.36.0-dev.8): how much it is beside its own picture.

The picture says which moment of the film every moment of the dub is; the sound of a recording may still be earlier or later than its picture, and
change that somewhere. What both languages have in common is often so little that no single place shows it. Along a known map, however, all of them
say the same offset, so thousands of weak pieces are added up until it stands out (heard). When there is nothing in common at all but the voices,
which speak at the same time in both languages, they at least say whether the dub belongs there (voices), to about a tenth of a second."""
import math

import numpy as np

from .ear import BANDS, COARSE, RATE, pairs_of, talk
from .fine import Fine, border
from .mapping import QUIET_DB, Join, Map, Part, quiet_near, quiet_place

WINDOW, HOP = 16.0, 8.0                      # s of one piece, distance of two
REACH = 1.2                                  # s the sound may be beside the picture
HEARD = 8.0                                  # the sum stands out so many standard deviations: this is no chance
CHANGE = 18.0                                # evidence (natural logarithm) for a change of the offset
STRETCH, CONFIRMED = 600.0, 3.5              # a place is confirmed when a stretch around it stands out by itself, so many standard deviations; s at most
USUAL = 5.0                                  # such a stretch is as long as the sound of this film needs on average to stand out this much
VOICES = 6.0                                 # the same for the voices
LATER = 0.06                                 # s: a dubbed voice begins this much later than the original one on average
ASIDE = 0.08                                 # s: nearer than this the voices cannot say that the dub is beside its picture
NEAR = 12.0                                  # s: a change of the offset this near to a join of the pictures happened there
SOUND, VOICE, NOTHING = "sound", "voices", None


def pieces(film, dub, m, same_lang=False, check=None):
    """(middle of every piece in s of the film, [how well the sound of both agrees when the dub is delayed by every one of `lags` more; one row per
    piece] for every pair of signals, lags in s). In standard deviations of a chance match."""
    pairs = pairs_of(film, dub, same_lang)
    x = {k: Fine(film.onsets[k]) for k in dict.fromkeys(a for a, _b in pairs)}
    y = {k: Fine(dub.onsets[k]) for k in dict.fromkeys(b for _a, b in pairs)}
    n, far = int(WINDOW * RATE), int(REACH * RATE)
    size = 1
    while size < n + 2 * far:
        size *= 2
    at, out = [], [[] for _ in pairs]
    for p in m.parts:
        if p.b - p.a < 4.0:
            continue
        for t in np.arange(p.a, max(p.a, p.b - WINDOW) + 1e-6, HOP):
            if check:
                check()
            long = min(n, int((p.b - t) * RATE))
            at.append(t + long / RATE / 2)
            for row, (a, b) in zip(out, pairs):
                u, v = x[a].at(t, long), y[b].at((t - p.delay) * m.tempo - far / RATE * m.tempo, long + 2 * far, m.tempo)
                r = np.fft.irfft((np.conj(np.fft.rfft(u, size, axis=1)) * np.fft.rfft(v, size, axis=1)).sum(0), size)[:2 * far + 1]
                e = (u * u).sum(0)
                busy = np.fft.irfft(np.conj(np.fft.rfft(e, size)) * np.fft.rfft((v * v).sum(0), size), size)[:2 * far + 1] / BANDS
                row.append((r / np.sqrt(np.maximum(busy, 0) + 0.15 * BANDS * long))[::-1])          # the dub heard later has to be delayed less
    return np.array(at), [np.array(v, np.float32) for v in out], np.arange(-far, far + 1) / RATE


def _even(z, lags):
    """Takes off what changes slowly with the offset (the voices of both languages begin at about the same time), and makes the rest as big as a chance."""
    k = int(0.1 * RATE)
    w = np.ones(2 * k + 1) / (2 * k + 1)
    slow = np.stack([np.convolve(np.pad(r, k, mode="reflect"), w, "valid") for r in z])
    d = z - slow
    return d / (d.std() + 1e-9)


def heard(film, dub, m, same_lang=False, check=None):
    """([{"from", "to", "offset", "quality"}] in s of the film: how much more the dub has to be delayed than the picture says, found by music and effects, [] =
    they have nothing in common; [(from, to)]: stretches in which the sound around does not say it by itself)"""
    at, rows, lags = pieces(film, dub, m, same_lang, check)
    if len(at) < 4:
        return [], []
    rows = [_even(z, lags) for z in rows]
    # a signal counts as much as it shows by itself
    top = []
    for z in rows:
        s = z.sum(0) / math.sqrt(len(z))
        top.append(max(0.0, float(s.max()) - 3.5))
    w = np.array(top) if max(top) > 0 else np.ones(len(rows))
    z = sum(v * r for v, r in zip(w, rows)) / math.sqrt(float((w ** 2).sum()))
    z = np.apply_along_axis(lambda r: np.convolve(r, [0.25, 0.5, 0.25], "same"), 1, z)
    z /= z.std() + 1e-9
    total = z.sum(0) / math.sqrt(len(z))
    c = max(0.6, min(4.0, float(total.max()) / math.sqrt(len(z))))          # how clear one piece is on average
    gain = np.maximum(-2.0, np.minimum(8.0, c * z - c * c / 2)) * min(1.0, HOP / WINDOW * 1.3)
    best, back = gain[0].copy(), np.zeros((len(z), len(lags)), np.int32)
    own = np.arange(len(lags))
    for i in range(1, len(z)):
        k = int(np.argmax(best))
        stay = best >= best[k] - CHANGE
        back[i] = np.where(stay, own, k)
        best = np.where(stay, best, best[k] - CHANGE) + gain[i]
    way = [int(np.argmax(best))]
    for i in range(len(z) - 1, 0, -1):
        way.append(int(back[i][way[-1]]))
    way = way[::-1]
    out, a = [], 0
    alike = math.sqrt(WINDOW / HOP / 1.3)            # neighbouring pieces share half of their sound
    own = np.zeros(len(z))
    for b in range(1, len(way) + 1):
        if b < len(way) and way[b] == way[a]:
            continue
        s = z[a:b].sum(0) / math.sqrt(b - a)
        k = way[a]
        lo, hi = max(1, k - 6), min(len(lags) - 1, k + 7)
        k = lo + int(np.argmax(s[lo:hi]))
        u, v, x = float(s[k - 1]), float(s[k]), float(s[k + 1]) if k + 1 < len(s) else float(s[k])
        bend = u - 2 * v + x
        d = float(np.clip(0.5 * (u - x) / bend, -0.5, 0.5)) if bend < 0 else 0.0
        out.append({"from": 0.0 if a == 0 else float(at[a - 1] + at[a]) / 2, "to": float(at[-1]) + WINDOW if b == len(way) else float(at[b - 1] + at[b]) / 2,
                    "offset": float(lags[k]) + d / RATE, "quality": v / alike})
        own[a:b] = z[a:b, k]
        a = b
    if math.sqrt(sum(max(0.0, x["quality"]) ** 2 for x in out)) < HEARD:
        return [], []
    n = min(len(z), max(4, min(int(STRETCH / HOP), math.ceil((USUAL * alike / c) ** 2))))
    total, sure = np.concatenate([[0.0], np.cumsum(own)]), np.zeros(len(z) + 2, bool)
    for i in range(len(z) - n + 1):
        if (total[i + n] - total[i]) / math.sqrt(n) / alike >= CONFIRMED:
            sure[i + 1:i + n + 1] = True
    edge = np.flatnonzero(np.diff(sure.astype(int)))             # … True | False …
    edge = [0, *edge, len(z)] if len(edge) else [0, len(z)]
    weak = [(float(at[i]) - WINDOW / 2, float(at[j - 1]) + WINDOW / 2) for i, j in zip(edge[::2], edge[1::2]) if j > i]
    return [x for x in out if x["quality"] >= CONFIRMED], weak


def voices(film, dub, m, check=None):
    """(offset in s, quality): when the voices of both languages speak at the same time most; quality 0 = cannot be said."""
    x, y = talk(film)[0], talk(dub)[0]
    far = int(REACH * COARSE)
    total, size = np.zeros(2 * far + 1), 0.0
    chance = []
    for p in m.parts:
        a, b = int(p.a * COARSE), min(int(p.b * COARSE), len(x))
        if b - a < 8 * COARSE:
            continue
        if check:
            check()
        u = x[a:b]
        for s in (0.0, 7.0, -7.0, 13.0, -13.0, 23.0, -23.0):
            want = ((np.arange(a - far, b + far) / COARSE) - p.delay + s) * m.tempo * COARSE
            i = np.floor(want).astype(int)
            f = want - i
            ok = (i >= 0) & (i < len(y) - 1)
            v = np.zeros(len(want))
            v[ok] = y[i[ok]] * (1 - f[ok]) + y[i[ok] + 1] * f[ok]
            n = 1 << int(math.ceil(math.log2(len(v) + 1)))
            r = np.fft.irfft(np.conj(np.fft.rfft(u, n)) * np.fft.rfft(v, n), n)[:2 * far + 1][::-1]
            if s == 0.0:
                total += r
                size += float(b - a)
            else:
                chance.append((r, b - a))
    if size < 60 * COARSE or not chance:
        return 0.0, 0.0
    var = sum(float((r ** 2).mean()) for r, _n in chance) / 6
    k = int(np.argmax(total))
    return float((k - far) / COARSE), float(total[k] / math.sqrt(var + 1e-9))


def lead(film, dub, m, same_lang=False, check=None):
    """(map for the sound of the dub, what led it, stretches of the film in which the sound does not confirm it): m is the map of the pictures; the sound gets
    the offset it has against its own picture, and where that changes, a part is split. SOUND = by music and effects, to milliseconds; VOICE = only the
    voices of both languages agree; NOTHING.

    A recording whose sound is beside its picture was cut either in both at once or in the sound that much later; the quieter place of the two is taken."""
    found, weak = heard(film, dub, m, same_lang, check)
    led = SOUND
    if not found:
        offset, quality = voices(film, dub, m, check)
        led = VOICE if quality >= VOICES else NOTHING
        offset = offset + LATER if led == VOICE and abs(offset + LATER) > ASIDE else 0.0
        found = [{"from": 0.0, "to": 1e9, "offset": offset}]
    changes = _changes(film, dub, m, found, same_lang)
    edges = [0.0, *(c[0] for c in changes), max(film.seconds, m.film) + 1.0]
    parts, joins, before = [], [], None
    for n, p in enumerate(m.parts):
        for x, a, b in zip(found, edges, edges[1:]):
            lo, hi = max(p.a, a), min(p.b, b)
            if hi - lo < 0.05:
                continue
            curve = [c for c in p.curve if lo <= c[0] <= hi]
            q = Part(lo, hi, p.delay + x["offset"], p.quality, sum(c[2] >= 8.0 for c in curve), len(curve), curve, p.gain)
            if parts:
                last, old = parts[-1], m.joins[n - 1] if before != n else None
                lost, at = max(0.0, q.delay - last.delay), last.b
                if old is None:                          # only the sound changes here
                    early, late = next(c[1:] for c in changes if abs(c[0] - at) < 0.01)
                    by, gap = "sound", 0.0
                else:
                    early, late, by, gap = old.early, old.late, old.by, old.b - old.a
                    at = min(max(quiet_near(dub.level, m, last.delay, at, at + last.delay - m.parts[n - 1].delay), last.a + 0.05), hi - lost - 0.05)
                last.b = at
                q.a = min(hi - 0.05, at + max(gap, lost))
                i, j = (max(0, int((v - last.delay) * m.tempo * RATE)) for v in (early, late))
                joins.append(Join(at, q.a, (at - last.delay) * m.tempo, (q.a - q.delay) * m.tempo, early, late,
                                  round(float(np.count_nonzero(dub.level[i:j] > QUIET_DB)) / RATE, 2) if by == "sound" else 0.0, by))
            parts.append(q)
            before = n
    if parts:
        q, u = parts[0], m.parts[0].delay
        if q.a > 0.5 and (q.a - u) * m.tempo > 0.5:              # something else is before the film
            q.a = max(0.0, quiet_near(dub.level, m, q.delay, q.a, q.a + q.delay - u))
        q, u = parts[-1], m.parts[-1].delay
        if m.film - q.b > 1.0 and m.dub - (q.b - u) * m.tempo > 0.5:
            q.b = min(m.film, quiet_near(dub.level, m, q.delay, q.b, q.b + q.delay - u))
    new = Map.from_dict(m.to_dict())
    new.parts, new.joins = parts, joins
    return new, led, weak


def _changes(film, dub, m, found, same_lang):
    """Where one offset goes over to the next one: [(place, earliest, latest)] in s of the film – at a join of the pictures when there is one near, otherwise
    where the sound says."""
    out, signals, pairs = [], None, pairs_of(film, dub, same_lang)
    for x, y in zip(found, found[1:]):
        at = (x["to"] + y["from"]) / 2
        near = min((j.a for j in m.joins), key=lambda a: abs(a - at), default=None)
        p = next((p for p in m.parts if p.a + NEAR < at < p.b - NEAR), None)
        if near is not None and abs(near - at) <= NEAR or p is None:
            out.append((at if near is None else near,) * 3)
            continue
        if signals is None:
            signals = {k: Fine(film.onsets[k]) for k in {a for a, _b in pairs}}, {k: Fine(dub.onsets[k]) for k in {b for _a, b in pairs}}
        place, early, late, _all = border(*signals, pairs, [1.0] * len(pairs), 1.0, m.tempo, p.delay + x["offset"], p.delay + y["offset"], at - NEAR, at + NEAR)
        place = quiet_place(dub.level, (place - p.delay - x["offset"]) * m.tempo, (min(early, place - 0.1) - p.delay - x["offset"]) * m.tempo,
                            (max(late, place + 0.1) - p.delay - x["offset"]) * m.tempo, 0.3) / m.tempo + p.delay + x["offset"]
        out.append((place, min(early, place), max(late, place)))
    return out
