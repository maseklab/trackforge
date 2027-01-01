"""The picture as the referee (0.35.0-dev.9): do two files show the same film with one constant offset?

Used only when the sound cannot say it (another mix, only a few clear places). Small grey pictures of a few seconds from
several places of both files are compared; black bars are cut off first, and brightness and contrast do not matter, so HDR
can be compared with SDR. The picture says how the two files fit together. It says nothing about a dub – that is always
measured by sound, against the good file or against the reference track of its own file.
"""
import math
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .context import Cancelled
from .measure import Point, _num, _probe_json, file_start
from .verify import CheckResult

ROLE = "picture"
WIDTH, HEIGHT = 192, 108      # what FFmpeg gives, bars included
W, H = 32, 18                 # what is compared, without the bars
WINDOW = 6.0                  # seconds of one place
REACH = 3.0                   # how far from the expected offset is searched (s)
PLACES = (0.10, 0.21, 0.32, 0.43, 0.54, 0.65, 0.76, 0.87)
MORE_PLACES = (0.155, 0.265, 0.375, 0.485, 0.595, 0.705, 0.815, 0.92)   # only when the first ones are not enough
MIN_PLACES = 4                # clear places needed
MIN_SHARE = 0.8               # of them that agree
TOL = 0.045                   # s, about one frame
MIN_R = 0.5                   # correlation of the moving picture
WORSE = 2.0                   # every other offset must differ this many times more (a still or repeating scene does not count)
BAR_LEVEL = 10                # above the darkest value of the film (0–255)


def video_info(ctx, path):
    """(width, height, shape of a pixel) of the first real video, None = there is none."""
    s = (_probe_json(ctx, ["-select_streams", "V:0", "-show_entries", "stream=width,height,sample_aspect_ratio", path]).get("streams") or [{}])[0]
    w, h = _num(s.get("width")), _num(s.get("height"))
    if not w or not h:
        return None
    a, _, b = str(s.get("sample_aspect_ratio") or "1:1").partition(":")
    sar = (_num(a) or 1.0) / (_num(b) or 1.0)
    return w, h, sar


def frames(ctx, path, t, duration, size=(WIDTH, HEIGHT), read=(), least=20):
    """(times, pictures) of the video from t on, on the timeline of the container. None = cannot be read, or fewer than `least` pictures. read: options for
    the decoder."""
    ctx.check()
    pos = max(0.0, t - file_start(ctx, path))
    cmd = [ctx.tools.ffmpeg, "-hide_banner", "-nostats", "-nostdin", "-v", "info", "-copyts", *read, "-ss", f"{pos:.3f}", "-t", f"{duration:.3f}", "-i", path,
           "-map", "0:V:0", "-an", "-sn", "-dn", "-vf", f"scale={size[0]}:{size[1]}:flags=area,format=gray,showinfo", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    try:
        rc, out, err = ctx.run_raw(cmd)
    except Cancelled:
        raise
    except Exception:
        return None
    times = [float(x) for x in re.findall(rb"\bn:\s*\d+\s.*?\bpts_time:\s*(-?[\d.]+)", err)]
    n = min(len(times), len(out) // (size[0] * size[1]))
    if rc != 0 or n < least:
        return None
    return np.array(times[:n]), np.frombuffer(out[:n * size[0] * size[1]], dtype=np.uint8).reshape(n, size[1], size[0])


def content_box(pictures):
    """Part of the picture without black bars, from all pictures of the film together: (top, bottom, left, right) as
    fractions. A row or a column is a bar when nothing in it is ever brighter than black."""
    top = np.max(np.stack([np.percentile(p, 99, axis=0) for p in pictures]), axis=0)
    black = float(np.min(top))

    def edges(line):
        lit = np.nonzero(line > black + BAR_LEVEL)[0]
        return (lit[0] / len(line), (lit[-1] + 1) / len(line)) if len(lit) else (0.0, 1.0)
    y0, y1 = edges(np.percentile(top, 90, axis=1))
    x0, x1 = edges(np.percentile(top, 90, axis=0))
    return (y0, y1, x0, x1) if (y1 - y0) > 0.4 and (x1 - x0) > 0.4 else (0.0, 1.0, 0.0, 1.0)


def same_shape(box_a, info_a, box_b, info_b):
    """When the pictures without bars have another shape (open matte), the bigger one is cut in the middle to the other."""
    def shape(b, i):
        return (b[3] - b[2]) * i[0] * i[2] / ((b[1] - b[0]) * i[1])

    def cut(b, factor_h, factor_w):
        cy, cx = (b[0] + b[1]) / 2, (b[2] + b[3]) / 2
        h, w = (b[1] - b[0]) * factor_h / 2, (b[3] - b[2]) * factor_w / 2
        return cy - h, cy + h, cx - w, cx + w
    a, b = shape(box_a, info_a), shape(box_b, info_b)
    if abs(a / b - 1) < 0.03:
        return box_a, box_b
    return (box_a, cut(box_b, b / a, 1.0)) if a > b else (cut(box_a, a / b, 1.0), box_b)


def _weights(lo, hi, size, cells):
    """Matrix that averages `size` lines between the fractions lo and hi into `cells` values."""
    edge = np.linspace(lo * size, hi * size, cells + 1)
    m = np.zeros((cells, size))
    for k in range(cells):
        a, b = edge[k], edge[k + 1]
        for i in range(int(math.floor(a)), min(size, int(math.ceil(b)))):
            m[k, i] = max(0.0, min(b, i + 1) - max(a, i))
    return m / np.maximum(1e-9, m.sum(axis=1, keepdims=True))


def thumbnails(pictures, box):
    """Pictures without bars as 32×18 with the brightness and contrast of every picture made equal."""
    rows, cols = _weights(box[0], box[1], HEIGHT, H), _weights(box[2], box[3], WIDTH, W)
    x = np.einsum("ki,nij,lj->nkl", rows, pictures.astype(np.float64), cols, optimize=True).reshape(len(pictures), -1)
    x -= x.mean(axis=1, keepdims=True)
    return x / np.maximum(2.0, x.std(axis=1, keepdims=True))


def match(tg, g, tb, b, reach=REACH, step=0.01):
    """Offset of two pieces: (seconds, correlation, correlation of the best other offset). tb is already in the time of the
    good file. Every picture is compared with the nearest one in time; a common still part does not count."""
    best = []
    for d in np.arange(-reach, reach + step / 2, step):
        want = tg - d                                 # content of the good file at tg is in the other one at tg − d
        k = np.clip(np.searchsorted(tb, want), 1, len(tb) - 1)
        k = np.where(np.abs(tb[k - 1] - want) <= np.abs(tb[k] - want), k - 1, k)
        ok = np.abs(tb[k] - want) <= 0.03
        if ok.sum() < 0.7 * len(tg):
            best.append((d, -1.0, None))
            continue
        x, y = g[ok], b[k[ok]]
        x, y = x - x.mean(axis=0), y - y.mean(axis=0)
        den = math.sqrt(float((x * x).sum()) * float((y * y).sum()))
        best.append((d, float((x * y).sum()) / den if den > 1e-6 * x.size else 0.0, float(np.median(tg[ok] - tb[k[ok]]))))
    r = np.array([v[1] for v in best])
    n = int(np.argmax(r))
    if best[n][2] is None:
        return None, 0.0, 1.0
    far = r[np.abs(np.array([v[0] for v in best]) - best[n][0]) > 0.2]
    return best[n][2], float(r[n]), float(np.max(far)) if len(far) else -1.0


def check_picture(ctx, good_path, bad_path, model, dur_good, dur_bad):
    """The offset of the pictures against the model at several places. Returns CheckResult (role "picture"); median = what has to
    be added to the delay. Reasons: no_picture, few_places, picture_differs."""
    info = video_info(ctx, good_path), video_info(ctx, bad_path)
    limits = {"min_points": MIN_PLACES, "min_share": MIN_SHARE, "window": WINDOW}
    if not all(info):
        return CheckResult(ROLE, "picture", False, TOL, 0, 0, reason="no_picture", limits=limits)
    ctx.emit("picture.start", places=len(PLACES))
    read = {}

    def one(p):
        t = dur_good * p
        t_b = model.t_bad(t - REACH)
        length = (WINDOW + 2 * REACH) * model.tempo
        if t + WINDOW > dur_good or t_b + length > dur_bad or t_b < -REACH * model.tempo:
            return p, None
        a = frames(ctx, good_path, t, WINDOW)
        b = frames(ctx, bad_path, max(0.0, t_b), length + min(0.0, t_b)) if a else None
        return p, (a, b) if a and b else None

    def evaluate():
        have = {p: v for p, v in read.items() if v}
        points = [Point(p, dur_good * p, WINDOW, counted=False, note="read_error") for p, v in read.items() if not v]
        if have:
            boxes = same_shape(content_box([v[0][1] for v in have.values()]), info[0], content_box([v[1][1] for v in have.values()]), info[1])
            for p, ((tg, g), (tb, b)) in have.items():
                off, r, other = match(tg, thumbnails(g, boxes[0]), tb / model.tempo + model.delay, thumbnails(b, boxes[1]))
                clear = off is not None and r >= MIN_R and 1.0 - other >= WORSE * (1.0 - r) + 0.02
                points.append(Point(p, dur_good * p, WINDOW, None if off is None else round(off, 4), round(r, 3), "picture", None, clear,
                                    None if clear else "unclear", {"other": round(other, 3)}))
        points.sort(key=lambda x: x.pct)
        clear = [x for x in points if x.counted]
        med = float(np.median([x.offset for x in clear])) if clear else None
        ok = [x for x in clear if abs(x.offset - med) <= TOL]
        reason = None
        if len(clear) < MIN_PLACES or len({x.pct > 0.5 for x in clear}) < 2:
            reason = "few_places"
        elif len(ok) < max(MIN_PLACES, math.ceil(MIN_SHARE * len(clear))):
            reason = "picture_differs"
        return CheckResult(ROLE, "picture", reason is None, TOL, len(ok), len(clear), float(np.median([x.offset for x in ok])) if ok else None,
                           points, total=len(points), reason=reason, limits=limits)
    res = None
    for places in (PLACES, MORE_PLACES):
        with ThreadPoolExecutor(max_workers=max(1, min(3, ctx.workers or 3))) as ex:
            read.update(dict(ex.map(one, places)))
        res = evaluate()
        if res.reason != "few_places":
            break
    return res
