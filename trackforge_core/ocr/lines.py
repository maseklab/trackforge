"""Pictures of captions → lines of text in one size: what is written in them (ink), which ink belongs to which line, and all lines resampled
so that the small letters are as high as the recogniser knows them."""
from dataclasses import dataclass

import numpy as np

HEIGHT, BASE, SMALL = 36, 26, 12.0           # rows of a line for the recogniser, row under which the letters stand, height of an "x"
SEEN, FAINT = 0.35, 0.12                     # ink that is a part of a letter; … that can be its soft edge


@dataclass
class Row:
    """One line of a picture: only its own ink, where its letters stand and where it lies in the picture."""
    img: np.ndarray
    base: int                                # row of img under the letters
    top: int                                 # row of the picture where img begins
    left: int                                # first and last column with ink
    right: int


def ink(pic, colours):
    """Coverage of every pixel by the letters, 0 … 1. pic: numbers of colours; colours: (n, 4) Y, Cr, Cb, alpha (0 … 255)."""
    used = np.bincount(pic.ravel(), minlength=len(colours))[:len(colours)].astype(float)
    c, a = colours[:, :3].astype(float), colours[:, 3].astype(float)
    top = a[used > 0].max() if (used > 0).any() else 0
    if top < 8:
        return np.zeros(pic.shape, np.float32)
    solid = (a >= 0.6 * top) & (used > 0)
    share = used / used[solid].sum()
    some = [i for i in np.nonzero(solid)[0] if share[i] >= 0.06] or [int(np.argmax(np.where(solid, used, 0)))]
    dark = min(some, key=lambda i: c[i, 0])
    far = ((c - c[dark]) ** 2).sum(axis=1)
    fill = max(some, key=lambda i: far[i])
    value = a / top
    if far[fill] > 30 ** 2:                                  # letters with an outline: how far from its colour towards theirs
        value = value * np.clip(((c - c[dark]) @ (c[fill] - c[dark])) / far[fill], 0, 1)
    return value.astype(np.float32)[pic]


def runs(on):
    """[(from, to)] of uninterrupted places that are true."""
    edge = np.nonzero(np.diff(np.concatenate([[False], on, [False]]).astype(np.int8)))[0]
    return [(int(a), int(b)) for a, b in zip(edge[::2], edge[1::2])]


def _baseline(p, small, usual=()):
    """Row under the letters of one line: much ink in the `small` rows above it and little in those below, and it ends there suddenly.
    p: ink of every row; usual: rows where lines of this film often stand, they decide where a line has too few letters."""
    n, k, low = len(p), max(2, int(round(small))), max(2, int(round(0.35 * small)))
    edge = max(1, int(round(0.15 * small)))
    s = np.concatenate([[0.0], np.cumsum(p)])

    def mean(a, b, wide):
        return (s[np.clip(b, 0, n)] - s[np.clip(a, 0, n)]) / wide
    b = np.arange(min(n, max(2, k // 2)), n + 1)
    score = mean(b - k, b, k) - mean(b, b + low, low) + 0.5 * (mean(b - edge, b, edge) - mean(b, b + edge, edge))
    at = int(b[np.argmax(score)])
    near = [u for u in usual if abs(u - at) <= 0.9 * small]
    if near and n < 1.2 * small:                              # a dash, dots: nothing says where the line stands
        return min(near, key=lambda u: abs(u - at))
    return at


def _steepest(p):
    """First guess of the same when the size of the letters is not known: where the ink ends most suddenly."""
    q = np.concatenate([[0, 0], p, [0, 0]])
    return int(np.argmax(q[:-3] + q[1:-2] - q[2:-1] - q[3:]))


def size_of(profiles):
    """Height of the small letters (rows) from the rows of many lines: laid over each other by their baselines, the ink falls where the small
    letters end. profiles: [ink of every row of one line]"""
    small = None
    for _ in range(3):
        total = np.zeros(120)
        for p in profiles:
            b = _steepest(p) if small is None else _baseline(p, small)
            up = p[:b][::-1][:120]
            if len(up) and up.sum() > 0:
                total[:len(up)] += up / up.sum()
        if not total.any():
            return None
        t = np.convolve(np.concatenate([total[:1], total, np.zeros(3)]), np.ones(2) / 2, "valid")
        fall = t[1:-2] - t[3:]                                # between two rows further up
        high = max(8, int((total > 0.02 * total.max()).sum()))
        lo, hi = max(4, int(0.3 * high)), min(len(fall), int(0.95 * high))
        small = float(lo + np.argmax(fall[lo:hi])) + 1.0 if hi > lo else 0.7 * high
    return small


def rough(img, small=None):
    """[(from, to)] rows of the lines of a picture, roughly: marks over the letters of one line can be counted to the line above it."""
    some = runs((img > SEEN).any(axis=1))
    if not some:
        return []
    size = small or max(b - a for a, b in some) * 0.5
    out = []
    for a, b in some:                                         # dots, hooks and quotation marks have an empty row under them
        if out and (out[-1][1] - out[-1][0] < 0.55 * size or b - a < 0.3 * size) and a - out[-1][1] <= 0.45 * size:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    if small is None:
        return out
    done = []
    for a, b in out:                                          # lines so near each other that no empty row is between them
        n = max(1, int(round((b - a) / (2.45 * small))))
        if n == 1 or b - a < 2.5 * small:
            done.append((a, b))
            continue
        p, cut, step = img[a:b].sum(axis=1), [0], (b - a) / n
        for k in range(1, n):
            m = int(round(k * step))
            r = range(max(cut[-1] + int(small), m - int(0.5 * small)), min(b - a - int(small), m + int(0.5 * small) + 1))
            cut.append(min(r, key=lambda y: p[y]) if len(r) else m)
        cut.append(b - a)
        done += [(a + x, a + y) for x, y in zip(cut, cut[1:])]
    return done


def _hanging(mask, base):
    """Which ink from the row `base` down hangs on the letters above it (tails, commas, lower quotation marks)."""
    out = np.zeros_like(mask)
    rows = list(range(base, len(mask)))
    for order, step in ((rows, -1), (rows[::-1], 1)):          # down, then once up for tails that turn back
        for r in order:
            other = r + step
            if other >= len(mask):
                continue
            near = (out[other] | (mask[other] if other == base - 1 else False)) if other >= 0 else np.zeros(mask.shape[1], bool)
            if not near.any():
                continue
            near = near | np.concatenate([near[1:], [False]]) | np.concatenate([[False], near[:-1]])
            for a, b in runs(mask[r]):
                if near[a:b].any():
                    out[r, a:b] = True
    return out


def split(img, small, usual=()):
    """[Row] of a picture, from the top. usual: rows of the picture where lines of this film often stand."""
    some = [(a, b, a + _baseline(img[a:b].sum(axis=1), small, [u - a for u in usual])) for a, b in rough(img, small)]
    out, rest = [], None                                      # rest: ink above the line that belongs to the line before
    for n, (a, b, base) in enumerate(some):
        top = max(0, int(base - 2.2 * small))
        end = min(len(img), int(base + 0.9 * small) + 1)
        after = some[n + 1] if n + 1 < len(some) else None
        part = img[top:end].copy()
        if rest is not None:
            r0, used = rest
            k = max(0, top - r0)
            m = used[k:k + len(part)]
            part[max(0, r0 - top):max(0, r0 - top) + len(m)][m] = 0
            part[:max(0, r0 - top)] = 0                        # the letters of the line before
        rest = None
        if after and after[2] - base < 3.5 * small:
            stop = min(len(img), max(base + 1, int(after[2] - 1.1 * small)))
            first = max(0, base - 2)
            hang = _hanging(img[first:stop] > FAINT, base - first)[base - first:]
            below = part[base - top:]
            keep = np.zeros(below.shape, bool)
            k = min(len(below), len(hang))
            keep[:k] = hang[:k]
            below[~keep] = 0
            rest = (base, hang)
        cols = np.nonzero((part > 0.3).any(axis=0))[0]
        if len(cols):
            out.append(Row(part, base - top, top, int(cols[0]), int(cols[-1]) + 1))
    return out


def weights(n, out, scale, shift):
    """Matrix (out, n) that resamples n values: value k of the result lies at (k + 0.5) / scale + shift of the source."""
    x = (np.arange(out) + 0.5) / scale + shift - 0.5
    wide = max(1.0, 1.0 / scale)
    w = np.maximum(0.0, 1.0 - np.abs(x[:, None] - np.arange(n)[None, :]) / wide)
    return (w / wide).astype(np.float32)


def normal(row, small, base=None):
    """One line as the recogniser wants it: (HEIGHT, width), 0 … 1."""
    s, l, r = SMALL / small, row.left, row.right
    width = int(np.ceil((r - l) * s)) + 12
    first, last = max(0, int(l - 1 - 1 / s)), min(row.img.shape[1], int(r + 2 + 1 / s))
    part = row.img[:, first:last]
    base = row.base if base is None else base
    x = weights(len(part), HEIGHT, s, base - BASE / s) @ part @ weights(part.shape[1], width, s, l - first - 6 / s).T
    strong = np.percentile(x[x > 0.2], 90) if (x > 0.2).any() else 1.0
    return np.clip(x / max(0.35, strong), 0, 1).astype(np.float32)
