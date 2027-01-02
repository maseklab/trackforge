"""What a film looks like, in small: every picture as 64 × 36 grey points with its time (0.36.0-dev.8).

Two copies of one film differ in the picture as well: black bars, 4:3 cut out of a wide picture, the logo of a television, HDR against
SDR, noise, another size. So first the part of the picture is found that both of them show (common_part); then every picture is described
by NUMBERS numbers in which brightness, contrast and everything that always stays at the same place do not matter (Eye), and the product of
two such rows says how much two pictures are alike."""
import math
import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import picture
from ..mux import from_start

WIDE, HIGH = 64, 36                          # what FFmpeg gives, bars included
COLUMNS, ROWS = 32, 18                       # what is compared, without the bars
NUMBERS = 128
PLAIN = 3.0                                  # a picture with less contrast than this (0–255) says nothing: black, a fade
MOVE = 0.04                                  # step of a part that wanders over the picture (pan and scan), of the whole width or height
KEYS, SOME, ALL = "keys", "some", "all"      # only key pictures (fast, one in 1–10 s), those others are made from (about every second), all
READ = {KEYS: ["-skip_frame", "nokey"], SOME: ["-skip_frame", "noref", "-skip_loop_filter", "all"], ALL: []}


def watch(ctx, path, tmp, what=ALL, duration=0.0):
    """(times, pictures) of a whole film on the timeline of its container. The pictures stay in a file in tmp."""
    name = os.path.join(tmp, f"sight_{uuid.uuid4().hex[:6]}")
    ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", name + ".seen", *from_start(path), *READ[what], "-i", path,
             "-filter_complex", f"[0:V:0]scale={WIDE}:{HIGH}:flags=area,format=gray,split[a][b]", "-map", "[a]", "-fps_mode", "passthrough", "-f", "rawvideo", name + ".raw",
             "-map", "[b]", "-fps_mode", "passthrough", "-c:v", "rawvideo", "-f", "framecrc", name + ".txt"], tick=ctx.watch_ffmpeg(name + ".seen", duration))
    unit, times = 0.001, []
    with open(name + ".txt", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#tb"):
                a, b = line.split(":")[1].strip().split("/")
                unit = int(a) / int(b)
            elif line[:1] != "#":                     # a picture without a time lies behind the one before it: it is left out below
                at = line.split(",")[2].strip()
                times.append(int(at) * unit if at != "N/A" else times[-1] if times else 0.0)
    n = min(len(times), os.path.getsize(name + ".raw") // (WIDE * HIGH))
    t = np.array(times[:n])
    x = np.memmap(name + ".raw", np.uint8, "r", shape=(n, HIGH, WIDE)) if n else np.zeros((0, HIGH, WIDE), np.uint8)
    if n and np.any(np.diff(t) <= 0):                # a damaged place: only pictures that go forward
        keep = np.concatenate([[True], t[1:] > np.maximum.accumulate(t)[:-1]])
        t, x = t[keep], x[keep]
    return t, x


def glance(ctx, path, spans, what=SOME):
    """The same only for some stretches [(from, to)] of the film, one after another: far less has to be decoded than for the whole film."""
    with ThreadPoolExecutor(max_workers=max(1, min(3, ctx.workers or 3))) as ex:
        found = []
        for n, r in enumerate(ex.map(lambda s: picture.frames(ctx, path, s[0], s[1] - s[0], (WIDE, HIGH), READ[what], least=1), spans)):
            ctx.progress((n + 1) / len(spans))
            if r is not None:
                found.append(r)
    if not found:
        return np.zeros(0), np.zeros((0, HIGH, WIDE), np.uint8)
    return together(found)


def together(pieces):
    """[(times, pictures)] in the order of time, every picture once."""
    t = np.concatenate([p[0] for p in pieces])
    keep = np.unique(np.round(t, 4), return_index=True)[1]
    return t[keep], np.concatenate([p[1] for p in pieces])[keep]


def bars(pictures):
    """Where the picture of a film is without its black bars: (top, bottom, left, right) as fractions, from the pictures of the whole film. A row or a
    column is a bar when it is never brighter than black."""
    top = np.percentile(np.asarray(pictures[::max(1, len(pictures) // 2000)]), 99.7, axis=0)
    black = float(top.min())

    def edges(line):
        lit = np.flatnonzero(line > black + picture.BAR_LEVEL)
        if not len(lit):
            return 0.0, 1.0
        a, b = int(lit[0]), int(lit[-1]) + 1                 # the line at the edge of a bar is half black: it is left out
        return (a + (a > 0)) / len(line), (b - (b < len(line))) / len(line)
    y, x = edges(np.percentile(top, 90, axis=1)), edges(np.percentile(top, 90, axis=0))
    return (*y, *x) if y[1] - y[0] > 0.4 and x[1] - x[0] > 0.4 else (0.0, 1.0, 0.0, 1.0)


def small(pictures, box, rows=ROWS, columns=COLUMNS):
    """(pictures inside of the box as rows × columns numbers with the same brightness and contrast, contrast they had)"""
    r, c = (picture._weights(a, b, size, cells).astype(np.float32) for a, b, size, cells in ((box[0], box[1], HIGH, rows), (box[2], box[3], WIDE, columns)))
    out = np.zeros((len(pictures), rows * columns), np.float32)
    for i in range(0, len(pictures), 4000):
        out[i:i + 4000] = (r @ np.asarray(pictures[i:i + 4000], np.float32) @ c.T).reshape(-1, rows * columns)
    out -= out.mean(1, keepdims=True)
    contrast = out.std(1)
    return out / np.maximum(2.0, contrast)[:, None], contrast


def unit(x):
    return x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-6)


class Frames:
    """How the pictures of two films lie over each other."""

    def __init__(self, good, good_info, dub, dub_info):
        """good, dub: boxes without bars; info: picture.video_info"""
        self.good, self.dub = good, dub
        self.a = (good[3] - good[2]) * good_info[0] * good_info[2], (good[1] - good[0]) * good_info[1]
        self.b = (dub[3] - dub[2]) * dub_info[0] * dub_info[2], (dub[1] - dub[0]) * dub_info[1]
        self.ratio = (self.a[0] / self.a[1]) / (self.b[0] / self.b[1])      # height of the dub's picture when it is as wide as the other one and not deformed

    def parts(self, wide, high, x, y):
        """The common part in both films when the picture of the dub is `wide` times as wide and `high` times as high as that of the good film and its
        middle is x, y (of the good film's width and height) away: (box, box); None = they have too little in common."""
        left, top = 0.5 + x - wide / 2, 0.5 + y - high / 2
        l, r, t, b = max(0.0, left), min(1.0, left + wide), max(0.0, top), min(1.0, top + high)
        if r - l < 0.55 * min(1.0, wide) or b - t < 0.55 * min(1.0, high):
            return None

        def cut(box, t, b, l, r):
            h, w = box[1] - box[0], box[3] - box[2]
            return box[0] + h * t, box[0] + h * b, box[2] + w * l, box[2] + w * r
        return cut(self.good, t, b, l, r), cut(self.dub, (t - top) / high, (b - top) / high, (l - left) / wide, (r - left) / wide)

    def guesses(self):
        """Ways two copies of a film usually differ: the same picture, cut at the sides or at the top and the bottom, a little of both, and one
        that is deformed (4:3 stored as 16:9). Each also moved a little."""
        same_height = 1 / self.ratio
        sizes = [(w, w * self.ratio) for w in dict.fromkeys((1.0, same_height, math.sqrt(same_height), 0.94, 1.06, 0.94 * same_height, 1.06 * same_height))]
        if abs(self.ratio - 1) > 0.02:
            sizes += [(1.0, 1.0), (0.94, 0.94), (1.06, 1.06)]
        for w, h in sizes:
            for x, y in ((0, 0), (0, 0.06), (0, -0.06), (0.06, 0), (-0.06, 0), (0.12, 0), (-0.12, 0)):
                yield w, h, x, y

    def places(self, wide, high, x, y):
        """([all the parts of the good film's picture a narrower one may show when it goes after what happens, scene by scene (pan and scan)], the part of the dub's
        picture); ([], None) = it has as wide and as high a picture as the good film"""
        side, up = max(0.0, (1 - wide) / 2), max(0.0, (1 - high) / 2)
        whole = self.parts(wide, high, 0.0 if side >= up else x, y if side >= up else 0.0)
        if max(side, up) < MOVE or whole is None:
            return [], None
        where = np.linspace(-1, 1, 2 * int(math.ceil(max(side, up) / MOVE)) + 1)
        return [p[0] for p in (self.parts(wide, high, v * side, y) if side >= up else self.parts(wide, high, x, v * up) for v in where) if p], whole[1]


def common_part(good, dub, frames, count=60, seconds=0.4, spacing=0.04):
    """Which part of the picture both films show: (box of the good film, box of the dub, how alike the pictures are then). good, dub: pictures of both
    (watch); it is the part in which the pictures of the good film find the most similar ones anywhere in the dub."""
    some = good[np.unique(np.linspace(0, len(good) - 1, count).astype(int))]
    dub = np.asarray(dub[::max(1, int(round(seconds / spacing)))])

    def alike(at):
        p = frames.parts(*at)
        if p is None:
            return -1.0
        (a, ca), (b, cb) = small(some, p[0]), small(dub, p[1])
        ok = ca >= PLAIN
        if ok.sum() < 8 or (cb >= PLAIN).sum() < 8:
            return -1.0
        return float(np.median((unit(a[ok]) @ unit(b[cb >= PLAIN]).T).max(1)))
    tried = {at: alike(at) for at in frames.guesses()}
    some_best = []
    for at in sorted(tried, key=tried.get, reverse=True):    # the best ones that are not the same way with another small move
        if tried[at] > 0 and all(abs(at[0] - o[0]) + abs(at[1] - o[1]) > 0.1 for o in some_best):
            some_best.append(at)
    done = []
    for best in some_best[:5]:
        q = tried[best]
        stretched, step = abs(best[1] / best[0] / frames.ratio - 1) > 0.02, 0.03
        for turn in range(5):
            for move in ((1, frames.ratio, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1), *(((0, 1, 0, 0),) if stretched or turn > 2 else ())):
                for side in (1, -1):
                    while True:
                        at = tuple(v + side * step * m for v, m in zip(best, move))
                        new = alike(at)
                        if new <= q + 1e-4:
                            break
                        best, q = at, new
            step /= 2
            if turn == 1 and done and q < max(d[0] for d in done) - 0.05:
                break
        done.append((q, best))
    if not done:
        return None, None, -1.0, (1.0, 1.0, 0.0, 0.0)
    q, best = max(done)
    return (*frames.parts(*best), q, best)


class Eye:
    """Describes pictures. What is always at the same place of a film (a logo) is left out, and what varies little counts more."""

    def __init__(self, good, dub):
        """good, dub: (pictures, [boxes]); more boxes = the part that is seen may be any of them (Frames.places)"""
        self.box = good[1], dub[1]
        self.mean, cov = ([], []), 0.0
        for n, (x, boxes) in enumerate((good, dub)):
            for box in boxes:
                v, contrast = small(x[::max(1, len(x) // 6000)], box)
                v = v[contrast >= PLAIN] if np.any(contrast >= PLAIN) else v
                self.mean[n].append(v.mean(0))
                v = v - self.mean[n][-1]
                cov = cov + v.T @ v / len(v) / 2 / len(boxes)
        w, q = np.linalg.eigh(cov)
        w, q = w[::-1][:NUMBERS], q[:, ::-1][:, :NUMBERS]
        self.turn = (q / np.sqrt(np.maximum(w, 0) + 0.1 * float(np.trace(cov)) / len(cov))).astype(np.float32)

    def see(self, which, pictures, place=0):
        """(rows of NUMBERS numbers, True where the picture says something); which: 0 = the good film, 1 = the dub; place: number of the box"""
        out, ok = np.zeros((len(pictures), NUMBERS), np.float32), np.zeros(len(pictures), bool)
        for i in range(0, len(pictures), 20000):
            v, contrast = small(pictures[i:i + 20000], self.box[which][place])
            out[i:i + 20000] = unit((v - self.mean[which][place]) @ self.turn)
            ok[i:i + 20000] = contrast >= PLAIN
        out[~ok] = 0.0
        return out, ok
