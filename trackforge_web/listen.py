"""Samples of a pair for a person: pictures and the sound of both films as they will play together. A request reads a few seconds of the
films itself; no more than two at once, and none for longer than a page can wait."""
import base64
import os
import threading
import time

from trackforge_core import Cancelled, Ctx, ToolError
from trackforge_core import preview
from trackforge_core.sync import track_of

from . import config, tools
from .db import Dub, read

LIMIT = 40.0
MAX_SECONDS = 20.0
_turn = threading.BoundedSemaphore(2)


class NoSample(Exception):
    """args[0]: err_<code> of locales.js"""


def _pair(dub_id):
    with read() as s:
        d = s.get(Dub, dub_id)
    if d is None or not d.info:
        raise NoSample("not_found")
    return d


def _run(fn):
    if not tools.ready.is_set():
        raise NoSample("tools_missing")
    if not _turn.acquire(timeout=15):
        raise NoSample("busy")
    end = time.time() + LIMIT
    try:
        return fn(Ctx(tools=tools.get(), cancel=lambda: time.time() > end))
    except Cancelled as e:
        raise NoSample("slow") from e
    except (ToolError, OSError, RuntimeError, ValueError) as e:
        raise NoSample("no_sample") from e
    finally:
        _turn.release()


def _path(d, side):
    p = config.readable(d.dub if side == "dub" else d.good)
    if p and side in (d.info.get("recordings") or {}):
        p = d.info[side]                                  # its tracks are those of the Matroska file made of the recording
    if not p or not os.path.exists(p):
        raise NoSample("film_gone")
    return p


def _span(seconds):
    return max(0.5, min(MAX_SECONDS, float(seconds)))


def frame(dub_id, side, t, width=640):
    p = _path(_pair(dub_id), side)
    out = _run(lambda ctx: preview.frame(ctx, p, float(t), max(160, min(1280, int(width)))))
    if not out:
        raise NoSample("no_sample")
    return out


def pictures(dub_id, side, t, seconds, fps=10):
    p = _path(_pair(dub_id), side)
    fps = max(2, min(25, int(fps)))
    return {"fps": fps, "frames": [base64.b64encode(x).decode("ascii") for x in _run(lambda ctx: preview.pictures(ctx, p, float(t), _span(seconds), fps))]}


def sound(dub_id, t, seconds, mode="both", good=None, dub=None, tempo=None, delay_ms=None, parts=""):
    """good, dub: FFprobe indexes of the tracks (None = the measured pair). tempo, delay_ms: set by hand and not saved yet; parts: the same for
    the parts of the film ("from,to,delay;…" in s)."""
    d = _pair(dub_id)
    from .dubs import reference
    ref = reference(d) or (None, None)
    pick = {}
    for side, own, default in (("good", good, ref[0]), ("dub", dub, ref[1])):
        tracks = (d.info.get("tracks_" + side) or {}).get("audio", [])
        pick[side] = next((a for a in tracks if a["idx"] == (default if own is None else own)), None)
        if pick[side] is None and own is None and default is None and side == "good" and tracks:
            pick[side] = tracks[0]                        # a film without a dub: nothing was compared
    s, own = d.sync or {}, tempo is not None or delay_ms is not None
    tp = float(tempo if tempo is not None else s.get("tempo") or 1.0)
    dl = float(delay_ms) / 1000 if delay_ms is not None else float(s.get("delay") or 0.0)
    g = track_of(_path(d, "good"), pick["good"]) if pick["good"] else None
    b = track_of(_path(d, "dub"), pick["dub"]) if pick["dub"] and d.dub else None
    if b is not None and not own:                         # as the track will be in the film: moved by its own offset, or the repaired one
        a = next((a for a in s.get("added") or [] if a["track"] == b.idx), None)
        if a and a.get("repaired") and os.path.exists(a.get("path") or ""):
            b, tp, dl = preview.Track(a["path"], 0, b.channels, b.lang), 1.0, a["delay_ms"] / 1000
        elif a:
            dl += a.get("extra") or 0.0
    if mode not in preview.MODES or g is None and b is None:
        raise NoSample("no_sample")
    if s.get("parts") and not own and g is not None and b is not None and mode != "good":
        return _along(d, s, t, seconds, g, b, parts, mode)
    if g is None or b is None:
        mode = "dub" if g is None else "good"
    return _run(lambda ctx: preview.sound(ctx, float(t), _span(seconds), g, b, tp, dl, mode))


def _along(d, s, t, seconds, g, b, rows, mode):
    """The dub as it is put together for the film."""
    from trackforge_core import parts
    from trackforge_core.align import Map
    from .dubs import fill_of
    tracks = s["whole"]["tracks"]
    m = Map.from_dict(next((x for x in tracks if x["track"] == b.idx), tracks[0])["map"])
    if rows:
        try:
            m = parts.edited(m, [dict(zip(("a", "b", "delay"), map(float, x.split(",")))) for x in rows.split(";")])
        except (ValueError, KeyError) as e:
            raise NoSample("bad_numbers") from e
    return _run(lambda ctx: preview.sound_by_map(ctx, float(t), _span(seconds), g, b, m, d.info["duration_good"], fill_of(d), mode))
