"""The map of two films: reads their tracks once, and lets the picture say exactly where a scene was cut."""
import os
import uuid

import numpy as np

from ..measure import SR_MEASURE, stream_info
from ..mux import TIMELINE_FILTER
from ..probe import get_duration
from .ear import listen

MARGIN = 1.2                                 # s of the picture before and after the places that are possible
SHIFT = 0.24                                 # s the picture of the dub may be beside its own sound (TV recordings)
FITS, DIFFERS = 0.35, 0.60                   # how different two pictures of one moment may be, and of another one at least
SHARP = 0.35                                 # s: when the sound knows the place this well, the picture only confirms it
LONGEST = 40.0                               # s of picture looked through at most


def hear(ctx, tracks, tmp, keep=False):
    """[Ear] of whole tracks, in the time of the container; every file is read once. keep: also the decoded tracks (8 kHz, 16 bit)
    stay: [(Ear, path, channels)]"""
    names, by_path = [], {}
    for n, t in enumerate(tracks):
        names.append(os.path.join(tmp, f"ear_{uuid.uuid4().hex[:6]}.raw"))
        by_path.setdefault(t.path, []).append(n)
    seen = os.path.join(tmp, "ear_progress.txt")
    for k, (path, items) in enumerate(by_path.items()):
        if os.path.exists(seen):
            os.remove(seen)
        cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", seen, "-copyts", "-i", path]
        for n in items:
            cmd += ["-map", f"0:{tracks[n].idx}", "-af", TIMELINE_FILTER, "-ar", str(SR_MEASURE), "-c:a", "pcm_s16le", "-f", "s16le", names[n]]
        with ctx.span(0.8 * k / len(by_path), 0.8 * (k + 1) / len(by_path)):
            ctx.run(cmd, tick=ctx.watch_ffmpeg(seen, get_duration(ctx, path)))
    out = []
    for n, t in enumerate(tracks):
        channels = stream_info(ctx, t)[0]
        size = 2 * channels
        total = os.path.getsize(names[n]) // size
        with open(names[n], "rb") as fh:
            def read(a, b):
                x = np.zeros((b - a, channels), np.float32)
                lo, hi = max(0, a), min(total, b)
                if hi > lo:
                    fh.seek(lo * size)
                    x[lo - a:hi - a] = np.frombuffer(fh.read((hi - lo) * size), dtype=np.int16).reshape(-1, channels)
                return x
            e = listen(read, total, ctx.check)
        ctx.progress(0.8 + 0.2 * (n + 1) / len(tracks))
        if keep:
            out.append((e, names[n], channels))
        else:
            os.remove(names[n])
            out.append(e)
    return out


class Eyes:
    """Small pictures of both films, without black bars."""

    def __init__(self, ctx, good, dub):
        from .. import picture
        self.p, self.ctx, self.good, self.dub = picture, ctx, good, dub
        self.info = picture.video_info(ctx, good), picture.video_info(ctx, dub)
        self.boxes, self.shift = None, 0.0

    def ready(self, places, tempo=1.0):
        """places: [(s in the film, s in the dub)] from the whole film, to see where the black bars are and how far the picture of
        the dub is from its own sound (self.shift, s; a recording of a broadcast). False = the pictures cannot be compared."""
        if not all(self.info):
            return False
        got = []
        for t, u in places:
            a, b = self.p.frames(self.ctx, self.good, t, 2.5), self.p.frames(self.ctx, self.dub, max(0.0, u - SHIFT - 0.1), 2.5 * tempo + 2 * SHIFT + 0.2)
            if a and b:
                got.append((t, u, a, b))
        if len(got) < 3:
            return False
        self.boxes = self.p.same_shape(self.p.content_box([g[2][1] for g in got]), self.info[0], self.p.content_box([g[3][1] for g in got]), self.info[1])
        found = []
        for t, u, a, b in got:
            d, r, other = self.p.match(a[0], self.p.thumbnails(a[1], self.boxes[0]), (b[0] - u) / tempo + t, self.p.thumbnails(b[1], self.boxes[1]), reach=SHIFT + 0.05)
            if d is not None and r >= 0.5:
                found.append(d)
        if len(found) < 3:
            return False
        self.shift = float(np.median(found))
        return True

    def see(self, which, t, duration):
        """(times, pictures) of the good film (0) or the dub (1); None = nothing to see there"""
        lead = max(0.0, -t)
        if duration - lead < 1.0:
            return None
        f = self.p.frames(self.ctx, self.dub if which else self.good, t + lead, duration - lead)
        return (f[0], self.p.thumbnails(f[1], self.boxes[which])) if f else None


def _difference(tx, x, ty, y):
    """How different every picture of x is from the nearest one of y (0 = the same, 1 = nothing in common); NaN = there is none."""
    k = np.clip(np.searchsorted(ty, tx), 1, len(ty) - 1)
    k = np.where(np.abs(ty[k - 1] - tx) <= np.abs(ty[k] - tx), k - 1, k)
    d = np.mean((x - y[k]) ** 2, axis=1) / 2
    d[np.abs(ty[k] - tx) > 0.05] = np.nan
    return np.minimum(d, 1.5)


def turn(eyes, tempo, before, after, lo, hi):
    """The place of the film (s) where the picture of the dub goes over from the delay `before` to `after`, looked for between lo and
    hi: {"at", "sure", "side", "shift"}. side: −1 / 1 = the whole stretch belongs to the part after / before it, so the place is
    further; None = cannot be read."""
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
        total = np.concatenate([[0.0], np.cumsum(u)]) + np.concatenate([np.cumsum(v[::-1])[::-1], [0.0]])
        k = int(np.argmin(total))
        if best is None or total[k] < best[0] - 1e-9:
            best = (float(total[k]), k, t[ok], u, v, float(shift))
    if best is None:
        return None
    _q, k, t, u, v, shift = best
    n = 10
    first, second = (u[max(0, k - n):k], v[max(0, k - n):k]), (u[k:k + n], v[k:k + n])
    good = [len(p[0]) >= 4 and float(np.median(p[i])) <= FITS and float(np.median(p[1 - i])) >= DIFFERS for i, p in enumerate((first, second))]
    film = (t / tempo + before + (shift if lost else 0.0)) if lost else t
    at = float(film[min(k, len(film) - 1)])
    side = 0
    if k >= len(t) - 3 and good[0]:
        side = 1
    elif k <= 3 and good[1]:
        side = -1
    return {"at": round(at, 3), "sure": bool(all(good)), "side": side, "shift": round(shift, 3)}


def look(ctx, good, dub, m, level=None):
    """Lets the picture decide where the joins of a map are. level: dB of the dub every 5 ms, for a pause near the place. Returns how
    many joins it confirmed or moved."""
    from .mapping import quiet_place
    joins = [(k, j) for k, j in enumerate(m.joins) if abs(m.parts[k + 1].delay - m.parts[k].delay) >= 0.25]
    if not joins:
        return 0
    eyes = Eyes(ctx, good, dub)
    places = []
    for p in sorted(m.parts, key=lambda p: p.a - p.b)[:4]:
        for f in (0.25, 0.5, 0.75):
            t = p.a + f * (p.b - p.a)
            places.append((t, (t - p.delay) * m.tempo))
    if not eyes.ready(places[:12], m.tempo):
        return 0
    done = 0
    for n, (k, j) in enumerate(joins):
        ctx.check()
        p, q = m.parts[k], m.parts[k + 1]
        lost = max(0.0, q.delay - p.delay)
        lo, hi = min(j.early, j.a), max(j.late, j.a)
        floor, ceiling = p.a + 0.3, q.b - lost - 0.3
        for _ in range(4):
            lo, hi = max(floor, lo), min(ceiling, hi)
            r = turn(eyes, m.tempo, p.delay, q.delay, lo, hi) if hi - lo >= 0 else None
            if r is None or r["sure"] or not r["side"]:
                break
            if r["side"] > 0:                        # the picture goes on as before: further
                lo, hi = hi, hi + 8.0
            else:
                lo, hi = lo - 8.0, lo
        ctx.emit("align.picture", at=round(j.a, 2), sound=[round(j.early, 2), round(j.late, 2)], result=r)
        ctx.progress((n + 1) / len(joins))
        if not r or not r["sure"]:
            continue
        at = r["at"]
        if j.late - j.early <= SHARP and not j.early - 0.15 <= at <= j.late + 0.15:
            continue                                 # the sound is cut somewhere else than the picture: what is heard decides
        done += 1
        if level is not None:
            u = quiet_place(level, (at - p.delay) * m.tempo, (at - 0.06 - p.delay) * m.tempo, (at + 0.06 - p.delay) * m.tempo, 0.04)
            at = u / m.tempo + p.delay
        at = min(max(at, floor), ceiling)
        p.b, q.a = at, at + lost
        j.a, j.b, j.c, j.d = at, q.a, (at - p.delay) * m.tempo, (q.a - q.delay) * m.tempo
        j.early = j.late = r["at"]
        j.loud, j.by = 0.0, "picture"
    return done
