"""The offset and the speed of a dub from a few short pieces, before anything else is read (0.36.0-dev.9).

The radar reads pieces of up to five minutes at ten places: more than a third of both files, most of it picture that nobody needs. With all the
bands together (align.place) forty seconds of sound are enough to find the same moment in the dub when it is within a minute and a half of
its place. Three places that say the same are a suggestion, nothing more: it is verified over the whole film like any other, and when it does
not pass, the radar follows as if nothing had happened."""
import math

import numpy as np

from .align import place
from .align.ear import BANDS, RATE
from .dsp import next_fast_len, stretch_by_resample
from .measure import channel_mixes, extract_window

PLACES = (0.30, 0.50, 0.70, 0.22, 0.60, 0.40, 0.78, 0.35, 0.55, 0.65)      # of the film, one after another
WINDOW = 40.0                                # s of the film at one place
REACH, NEAR = 90.0, 8.0                      # s: how far from its place the dub is looked for: at first, and when two places agree
CLEAR = 9.0                                  # quality of a place that counts (as in dsp.xcorr_peak)
AGREE = 0.08                                 # s: so near to each other the places have to be
ENOUGH, GIVE_UP = 3, 5                       # places that have to agree; when no two of so many do, this speed is not the right one
ALIKE = 0.0015                               # speeds this near to each other are told apart by the places themselves
ASIDE = int(0.3 * RATE)


def _pairs(film, dub, same_lang):
    """Which signals are compared (as in ear.pairs_of)."""
    out = [(k, k) for k in ("no_center", "side") if k in film and k in dub]
    if not same_lang:
        out += [("no_center", "full")] if "no_center" in film and "no_center" not in dub else []
        out += [("full", "no_center")] if "no_center" in dub and "no_center" not in film else []
    return out + [("full", "full")]


def match(film, dub, same_lang=False, at=None):
    """Where a short piece of the film lies in a longer piece of the dub: (s from the beginning of the dub's piece, quality) by the clearest pair of
    signals; at least half of it has to be there. film, dub: {mix: features} (align.place). None = nothing but silence. at: where it should be (s) –
    then of more places that are nearly as good (bars of music that are repeated) the nearest one is meant, and it is said how well it fits where it should
    be and by which signals: (s, quality, quality at its place, (mix of the film, mix of the dub))."""
    rows, names = [], []
    for a, b in _pairs(film, dub, same_lang):
        x, y = film[a], dub[b]
        if x is None or y is None:
            continue
        n, half = next_fast_len(x.shape[1] + y.shape[1]), x.shape[1] // 2
        c = np.fft.irfft((np.conj(np.fft.rfft(x, n)) * np.fft.rfft(y, n)).sum(0), n)
        e = np.fft.irfft(np.conj(np.fft.rfft((x * x).sum(0), n)) * np.fft.rfft((y * y).sum(0), n), n)
        c, e = (np.concatenate([v[-half:], v[:y.shape[1] - half]]) for v in (c, e))
        rows.append(c / np.sqrt(np.maximum(e, max(float(e.max()), 0.0) * 0.05) / BANDS + 1e-6))
        names.append((a, b))
    if not rows:
        return None
    if len(rows) > 1:
        size = min(len(r) for r in rows)
        rows.append(sum(r[:size] for r in rows) / math.sqrt(len(rows)))
        names.append(names[int(np.argmax([float(r.max()) for r in rows[:-1]]))])
    best = None
    for v, name in zip(rows, names):
        k = int(np.argmax(v))
        far = np.concatenate([v[:max(0, k - ASIDE)], v[k + ASIDE + 1:]])
        if len(far) < 10 * RATE:
            continue
        q = float((v[k] - np.median(far)) / (np.std(far) + 1e-9))
        if best is None or q > best[1]:
            best = (k - half) / RATE, q
            if at is not None:
                i = int(round(at * RATE)) + half
                near = v[max(0, i - RATE // 20):max(0, i + RATE // 20 + 1)]
                good = np.flatnonzero(v >= 0.9 * v[k])
                j = int(good[np.argmin(np.abs(good - i))])
                j = max(0, j - RATE // 20) + int(np.argmax(v[max(0, j - RATE // 20):j + RATE // 20 + 1]))
                best = ((j - half) / RATE, q, float((near.max() - np.median(far)) / (np.std(far) + 1e-9)) if len(near) else 0.0, name)
    return best


def agreed(found, tempo, standard):
    """(tempo, delay, [number of a place]) of the largest group of places that say the same. found: [(s in the film, delay, quality)] measured with
    the speed `tempo`; of two usual speeds that are nearly the same the one that puts the places together is the right one."""
    best = None
    for s in dict.fromkeys([tempo, *(x for _c, x in standard)]):
        if abs(s / tempo - 1) > ALIKE:
            continue
        d = np.array([t - (t - o) * tempo / s for t, o, _q in found])
        for o in d:
            some = np.flatnonzero(np.abs(d - o) <= AGREE)
            key = len(some), -float(np.ptp(d[some]))
            if best is None or key > best[0]:
                best = key, s, float(np.median(d[some])), some.tolist()
    return best[1:] if best else None


def find(ctx, good, bad, dur_g, dur_b, fps, standard, same_lang=False):
    """(tempo, delay, [[s in the film, delay, quality]]) that at least ENOUGH places agree on, otherwise None. good, bad: measure.Track; fps: frame
    rates of both files or None; standard: [(code, tempo)] of the usual speeds."""
    heard = {}
    for _code, tempo in likely(dur_g, dur_b, fps, standard):
        found, tried, best = [], 0, None
        for p in PLACES:
            ctx.check()
            t = dur_g * p
            if p not in heard:
                x = extract_window(ctx, good, t, min(WINDOW, dur_g - t))
                heard[p] = {k: place.features(v) for k, v in channel_mixes(x).items()} if x is not None else None
            if heard[p] is None:
                continue
            near = best is not None and len(best[2]) > 1
            if tried >= GIVE_UP and not near:
                break
            at, reach = (t - (t - best[1]) * best[0] / tempo, NEAR) if near else (0.0, REACH)      # in the time of the speed that is tried here
            a, b = max(0.0, t - at - reach), min(dur_b / tempo, t - at + WINDOW + reach)
            y = extract_window(ctx, bad, a * tempo, (b - a) * tempo) if b - a > WINDOW else None
            if y is None:
                continue
            y = channel_mixes(y)
            if abs(1.0 - tempo) > 1e-9:
                y = {k: np.asarray(stretch_by_resample(v.astype(np.float32), tempo), np.float64) for k, v in y.items()}
            tried += 1
            r = match(heard[p], {k: place.features(v) for k, v in y.items()}, same_lang)
            if r is None or r[1] < CLEAR:
                continue
            found.append((t, t - a - r[0], r[1]))
            best = agreed(found, tempo, standard)
            if len(best[2]) >= ENOUGH:
                return best[0], best[1], [[round(v, 4) for v in found[i]] for i in best[2]]
    return None


def likely(dur_g, dur_b, fps, standard):
    """Speeds worth trying, the likeliest first: what the frame rates of the two files say, what their lengths say, and none."""
    want = []
    if fps and fps[0] and fps[1]:
        want.append(float(fps[0]) / float(fps[1]))
        if abs(float(fps[0]) - float(fps[1])) < 0.01:
            return [(c, t) for c, t in standard if t == 1.0]
    want.append(dur_b / max(1.0, dur_g))
    out = [min(standard, key=lambda x: abs(x[1] / w - 1)) for w in want if min(abs(x[1] / w - 1) for x in standard) < 0.02]
    return list(dict.fromkeys(out + [x for x in standard if x[1] == 1.0]))[:3]
