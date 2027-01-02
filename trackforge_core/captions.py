"""Separate subtitles in a film they were not made for (0.36.0-dev.3, alpha): what they are compared with, how good they are, and the
copy that goes into the film. How they are fitted is in subsync.py.

They are compared with subtitles that are already in the film, in any language: the times of their captions are in the index of the
file, so that takes a moment even with a film of 80 GB. Without them, or when they do not help, with the voices in the sound – for
that the whole track has to be read once.
"""
import os
import re
import shutil
import uuid

import numpy as np

from . import subsync as sy
from .context import ToolError
from .measure import SR_MEASURE
from .mux import TIMELINE_FILTER, temp_folder
from .probe import get_duration, mkvmerge_info
from .retime import kind_of, move, text_blocks
from .subs import group, text_events

ENOUGH = 40                                  # captions a track needs to be a pattern
TRIES = 6                                    # patterns that are tried
PREFER = ("eng", "cze", "slo")               # … in this order, then the rest
CLEARS = 80                                  # bytes: so small are the blocks of a PGS track that only clear the screen
LATE = 30.0                                  # s without any caption of the film …
SOME = 4                                     # … and so many captions of the pattern in them: a place without a translation
QUICK_TEXT = 17.0                            # characters per second that can be read without hurry
BRIEF = 1.0                                  # s
CHARS = 2.0                                  # … but a caption as short as this may be brief
BY_HAND = "by_hand"
# Adverts in subtitles from the internet. Names of such pages anywhere, any other address only at the beginning or at the end.
PAGES = re.compile(r"titulky\.(com|cz)|opensubtitles|osdb\.link|subscene|addic7ed|podnapisi|yify|yts\.|subdl|edna\.cz|serialzone|"
                   r"advertise your (product|brand)|become (a )?vip member|support us and|remove all ads|watch (any|your) (video|movie)s? online", re.I)
ADDRESS = re.compile(r"(https?://|www\.)\S|\b[\w-]+\.(com|net|org|cz|sk|tv|info)\b", re.I)
EDGE = 3                                     # captions at each end


# ---------------------------------------------------------------------------------------------------
# What is in the film
# ---------------------------------------------------------------------------------------------------
def _clock(text):
    h, m, s = text.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _vint(data, at):
    """(number, length) of a size in Matroska"""
    first = data[at]
    n = 1
    while n <= 8 and not first & (0x80 >> (n - 1)):
        n += 1
    v = first & (0xFF >> n)
    for b in data[at + 1:at + n]:
        v = v << 8 | b
    return v, n


def _segment_start(fh):
    """Where the data of the segment begin in a Matroska file."""
    fh.seek(0)
    head = fh.read(4096)
    if head[:4] != b"\x1a\x45\xdf\xa3":
        raise ValueError("no Matroska")
    size, n = _vint(head, 4)
    at = 4 + n + size
    while head[at:at + 4] != b"\x18\x53\x80\x67":
        if head[at:at + 1] != b"\xec":               # Void
            raise ValueError("no segment")
        size, n = _vint(head, at + 1)
        at += 1 + n + size
    return at + 4 + _vint(head, at + 4)[1]


def _picture_sizes(path, entries):
    """Sizes of the blocks the index points at: [(cluster, place in it)] → bytes. mkvextract counts the clusters from the beginning of the
    file and the places from the beginning of the cluster; by the standard both begin behind a header, so that is tried too."""
    out = []
    with open(path, "rb") as fh:
        base = 0
        fh.seek(entries[0][0])
        if fh.read(4) != b"\x1f\x43\xb6\x75":
            base = _segment_start(fh)
        for cluster, place in entries:
            fh.seek(base + cluster)
            head = fh.read(12)
            if head[:4] != b"\x1f\x43\xb6\x75":
                raise ValueError("no cluster")
            for skip in (0, 4 + _vint(head, 4)[1]):
                fh.seek(base + cluster + skip + place)
                block = fh.read(12)
                if block[:1] in (b"\xa0", b"\xa3"):       # BlockGroup, SimpleBlock
                    break
            else:
                raise ValueError("no block")
            out.append(_vint(block, 1)[0])
    return out


def from_index(ctx, path, tracks, tmp):
    """Times of the captions of tracks of a Matroska file from its index: {mkv_id: [(start, end)]}. A track that is not in the index is
    missing in the answer. tracks: [{"mkv_id", "codec"}]"""
    have = {t["id"]: t["properties"].get("num_index_entries") or 0 for t in mkvmerge_info(ctx, path).get("tracks", []) if t.get("type") == "subtitles"}
    ask = [t for t in tracks if have.get(t["mkv_id"], 0) >= sy.LEAST_LINES]
    if not ask:
        return {}
    files = {t["mkv_id"]: os.path.join(tmp, f"cues_{uuid.uuid4().hex[:6]}.txt") for t in ask}
    try:
        ctx.run([ctx.tools.mkvextract, path, "cues", *(f"{i}:{f}" for i, f in files.items())], ok_codes=(0, 1))
    except ToolError:
        return {}
    out = {}
    for t in ask:
        rows = []
        try:
            with open(files[t["mkv_id"]], encoding="utf-8") as fh:
                for line in fh:
                    v = dict(x.split("=", 1) for x in line.split() if "=" in x)
                    rows.append((_clock(v["timestamp"]), None if v["duration"] == "-" else _clock(v["duration"]), int(v["cluster_position"]), int(v["relative_position"])))
        except (OSError, ValueError, KeyError):
            continue
        rows.sort()
        try:
            if group(t["codec"]) == "pgs":
                sizes = _picture_sizes(path, [r[2:] for r in rows])
                least = min(sizes) * 1.5 if min(sizes) < CLEARS else 0
                spans = [(r[0], rows[n + 1][0] if n + 1 < len(rows) else r[0] + 3.0) for n, r in enumerate(rows) if sizes[n] > least]
            else:
                spans = [(r[0], r[0] + r[1] if r[1] and r[1] < 60 else min(r[0] + 4.0, rows[n + 1][0] if n + 1 < len(rows) else r[0] + 4.0)) for n, r in enumerate(rows)]
        except (OSError, ValueError, IndexError):
            continue
        out[t["mkv_id"]] = [(a, max(a + 0.2, b)) for a, b in spans]
    return out


def patterns(tracks):
    """Tracks of subtitles of a film (probe.probe_tracks) that may be a pattern, the best first."""
    rows = [t for t in tracks if not t.get("is_comm") and not t.get("forced") and group(t["codec"]) != "other" and not 0 < (t.get("frames") or 0) < ENOUGH]
    rank = {lang: n for n, lang in enumerate(PREFER)}
    return sorted(rows, key=lambda t: (rank.get(t["lang_raw"], len(PREFER)), group(t["codec"]) != "text", bool(t.get("is_sdh")), t["idx"]))


def spans_of_film(ctx, path, tracks, tmp):
    """{idx: [(start, end)]} of tracks of the film: from the index, otherwise (or when only tracks with a few captions are in it) the tracks are taken out, for
    which the whole file is read."""
    got = from_index(ctx, path, tracks, tmp)
    out = {t["idx"]: got[t["mkv_id"]] for t in tracks if t["mkv_id"] in got}
    left = [t for t in tracks if t["idx"] not in out]
    if any(len(x) >= ENOUGH for x in out.values()) or not left:
        return out
    names = {t["idx"]: os.path.join(tmp, f"sub_{t['idx']}" + {"pgs": ".sup", "vobsub": ".idx"}.get(group(t["codec"]), ".ass" if "ass" in t["codec"] or "ssa" in t["codec"] else ".srt"))
             for t in left[:3]}
    ctx.emit("captions.read", tracks=len(names))
    ctx.run([ctx.tools.mkvextract, "tracks", path, *(f"{t['mkv_id']}:{names[t['idx']]}" for t in left[:3])], ok_codes=(0, 1))
    for i, name in names.items():
        try:
            out[i] = sy.spans_of(name)
        except (OSError, ValueError, IndexError):
            continue
    return out


def voices(ctx, track, tmp, kept=None):
    """How loud the voices are in every 1/50 s of a track (dB), the centre channel when there is one. kept: a file (.npy) from an
    earlier listening; written when it is not there."""
    if kept and os.path.exists(kept):
        try:
            return np.load(kept).astype(np.float32)
        except (OSError, ValueError):
            pass
    from .align.ear import TALK, _speech
    raw, seen = (os.path.join(tmp, f"voice_{uuid.uuid4().hex[:6]}.{x}") for x in ("raw", "txt"))
    mix = ",pan=mono|c0=c2" if (track.channels or 2) >= 3 else ""
    ctx.emit("captions.listen", idx=track.idx, lang=track.lang)
    ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", seen, "-copyts", "-i", track.path, "-map", f"0:{track.idx}", "-af", TIMELINE_FILTER + mix, "-ac", "1",
             "-ar", str(SR_MEASURE), "-c:a", "pcm_s16le", "-f", "s16le", raw], tick=ctx.watch_ffmpeg(seen, get_duration(ctx, track.path)))
    x = np.fromfile(raw, np.int16)
    os.remove(raw)
    out = []
    for a in range(0, len(x), SR_MEASURE * 60):
        ctx.check()
        b = min(len(x), a + SR_MEASURE * 60)
        y = x[max(0, a - TALK // 2):b + 2 * TALK].astype(np.float64) / 32768
        y = np.concatenate([np.zeros(max(0, TALK // 2 - a)), y, np.zeros(2 * TALK)])
        out.append(_speech(y, -(-(b - a) // TALK)))
    v = np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)
    if kept:
        keep_voices(kept, v)
    return v


def voices_file(folder, idx):
    """Where the voices of a track are kept between two measurements of a film."""
    return os.path.join(folder, f"voices_{idx}.npy")


def keep_voices(path, v):
    """The voices for later (.npy, half precision: 0.7 MB for a film of two hours)."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        part = path + ".part"
        with open(part, "wb") as fh:
            np.save(fh, np.asarray(v, np.float16))
        os.replace(part, path)
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------------
# How good they are
# ---------------------------------------------------------------------------------------------------
def texts_of(path):
    """[(start, end, text)] as spans_of numbers the captions; [] for pictures."""
    kind = kind_of(path)
    if kind in ("srt", "text"):
        rows = [(a, max(a + 0.2, b), "\n".join(x for x in lines if x.strip())) for a, b, _r, lines in text_blocks(path) if b >= a and any(x.strip() for x in lines)]
    elif kind == "ass":
        rows = [(e[0], max(e[0] + 0.2, e[1]), e[3] or "") for e in text_events(path) if e[1] >= e[0]]
    else:
        return []
    return sorted(rows, key=lambda r: (r[0], r[1]))


def _bare(text):
    return re.sub(r"<[^>]*>|\{[^}]*\}", "", text).replace("\\N", "\n").strip()


def adverts(rows):
    """Numbers of the captions that are adverts of a page with subtitles."""
    n = len(rows)
    return [i for i, r in enumerate(rows) if PAGES.search(r[2]) or (i < EDGE or i >= n - EDGE) and ADDRESS.search(r[2])]


def holes(spans, pattern, duration):
    """Places of the film with captions of the pattern and none of these: [(from, to)] in s."""
    out, last = [], 0.0
    for a, b in [*sorted(spans), (duration, duration)]:
        if a - last >= LATE:
            inside = [p for p in pattern if p[0] >= last + 1 and p[1] <= a - 1]
            if len(inside) >= SOME and inside[-1][1] - inside[0][0] >= LATE / 2:
                out.append((inside[0][0], inside[-1][1]))
        last = max(last, b)
    return out


def quality(path, rows, fit, spans, pattern, duration):
    """What a person would complain about: {"fast": share of captions nobody can read in time, "brief": captions that are too short,
    "ads": numbers of adverts, "missing": places of the film without a translation}."""
    gone = set(fit.lost)
    fast = brief = total = 0
    for n, (a, b, text) in enumerate(rows):
        if n in gone:
            continue
        size, last = len(_bare(text).replace("\n", " ")), (b - a) / fit.tempo
        total += 1
        fast += size / last > QUICK_TEXT
        brief += last < BRIEF and size > 8
    moved = [(a / fit.tempo + p["delay"], b / fit.tempo + p["delay"]) for p in fit.parts for n, (a, b) in enumerate(spans[p["first"]:p["last"] + 1], p["first"]) if n not in gone]
    return {"fast": round(fast / total, 3) if total else None, "brief": brief if total else None, "ads": adverts(rows),
            "missing": [[round(a, 1), round(b, 1)] for a, b in holes(moved, pattern, duration)] if pattern and fit.parts else []}


# ---------------------------------------------------------------------------------------------------
# The whole work
# ---------------------------------------------------------------------------------------------------
def fit_files(ctx, film, duration, tracks, files, audio=None, kept=None, by="auto"):
    """How separate files with subtitles fit the film: {path: {…}}. tracks: probe.probe_tracks(film)["subs"]; audio: measure.Track with the
    original voices, for the case that the subtitles of the film do not help; kept: file for what was heard in it. by: auto | subs |
    speech. The answer is plain data: subsync.Fit.to_dict(), what quality() says, or {"status": "unreadable"}."""
    tmp = temp_folder(ctx, "tf_subs_")
    try:
        out, refs, heard = {}, {}, None
        if by != sy.SPEECH:
            ctx.emit("captions.index")
            some = patterns(tracks)[:TRIES]
            for i, spans in (spans_of_film(ctx, film, some, tmp) if some else {}).items():
                if len(spans) >= ENOUGH:
                    t = next(t for t in some if t["idx"] == i)
                    refs[i] = (sy.by_subtitles(spans, duration, t["lang_raw"]), spans)
        ctx.progress(0.1)
        for n, path in enumerate(files):
            try:
                spans, rows = sy.spans_of(path), texts_of(path)
            except (OSError, ValueError, IndexError) as e:
                out[path] = {"status": "unreadable", "detail": str(e)[:200]}
                continue
            if not spans:
                out[path] = {"status": "unreadable", "detail": "no captions"}
                continue
            ctx.emit("captions.fit", file=os.path.basename(path), lines=len(spans))
            best = None
            for ref, pattern in refs.values():
                f = sy.fit(spans, ref, duration, check=ctx.check)
                if best is None or (f.status == sy.VERIFIED, f.sure * f.share) > (best[0].status == sy.VERIFIED, best[0].sure * best[0].share):
                    best = (f, pattern)
                if f.status == sy.VERIFIED and f.sure >= 4 * sy.SURE:
                    break                            # the next ones would say the same
            if (best is None or best[0].status != sy.VERIFIED) and by != sy.SUBS and audio is not None:
                if heard is None:
                    with ctx.span(0.1, 0.8):
                        heard = sy.by_voices(voices(ctx, audio, tmp, kept), audio.lang)
                f = sy.fit(spans, heard, duration, check=ctx.check)
                if best is None or f.status == sy.VERIFIED or best[0].status == sy.NOT_FOUND:
                    best = (f, [])
            f, pattern = best or (sy.Fit(lines=len(spans)), [])
            out[path] = {**f.to_dict(), "gone": [int(i) for i in f.lost], **quality(path, rows, f, spans, pattern, duration)}
            ctx.emit("captions.fitted", file=os.path.basename(path), **{k: out[path][k] for k in ("status", "kind", "name", "tempo", "share", "sure")}, parts=len(f.parts))
            ctx.progress(0.8 + 0.2 * (n + 1) / len(files))
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def by_hand(path, pins, before=None):
    """The fit from captions whose place a person knows: pins = [(number of the caption, s of the film where it begins)]. One pin
    moves everything; more of them say also how fast the subtitles run, or that a scene is missing between them. before: the fit so
    far (its speed is kept when the pins do not say anything else)."""
    spans, rows = sy.spans_of(path), texts_of(path)
    pins = sorted({int(n): float(t) for n, t in pins}.items())
    if not pins or pins[0][0] < 0 or pins[-1][0] >= len(spans):
        raise ValueError("pins")
    t, u = np.array([spans[n][0] for n, _t in pins]), np.array([x for _n, x in pins])
    if np.any(np.diff(t) <= 0) or np.any(np.diff(u) <= 0) or u[0] < 0:
        raise ValueError("pins")                     # the order of the captions never changes
    last = len(spans) - 1

    def off(tempo):
        d = u - t / tempo
        return float(np.median(d)), float(np.max(np.abs(d - np.median(d))))
    tempo = float((before or {}).get("tempo") or 1.0)
    if len(pins) > 1 and u[-1] - u[0] >= 60:
        ways = [(off(s)[1], s) for s in dict.fromkeys([tempo, *sy.SPEEDS])]
        near = [s for w, s in ways if w <= 0.4]
        if near:
            tempo = near[0]
        elif len(pins) > 2:
            k = np.polyfit(u, t, 1)
            if 0.85 < k[0] < 1.18 and off(float(k[0]))[1] <= 0.25:
                tempo = float(k[0])
    if off(tempo)[1] <= 0.4:
        parts = [{"first": 0, "last": last, "delay": off(tempo)[0], "fit": 0.0}]
    else:                                            # every pin is valid up to the middle between it and the next one
        parts, d = [], u - t / tempo
        for n, (k, _x) in enumerate(pins):
            if parts and abs(d[n] - parts[-1]["delay"]) <= 0.25:
                parts[-1]["last"] = k
                continue
            first = 0 if not parts else (parts[-1]["last"] + k + 1) // 2
            if parts:
                parts[-1]["last"] = first - 1
            parts.append({"first": first, "last": k, "delay": float(d[n]), "fit": 0.0})
        parts[-1]["last"] = last
    f = sy.Fit(BY_HAND, tempo, parts, [], 1.0, len(spans), "user")
    return {**f.to_dict(), "gone": [], "pins": [[n, round(x, 3)] for n, x in pins], **quality(path, rows, f, spans, [], 0.0)}


def read_fit(d, count=1):
    """subsync.Fit from the plain data; without any (or when nothing was found) the captions stay where they are."""
    if not d or not d.get("parts"):
        return sy.Fit(tempo=1.0, parts=[{"first": 0, "last": max(0, count - 1), "delay": 0.0}], lines=count)
    return sy.Fit(d["status"], d["tempo"], d["parts"], list(d.get("gone") or []), d.get("share") or 0.0, d.get("lines") or 0, d.get("kind") or "", d.get("name") or "",
                  d.get("sure") or 0.0)


def _adverts_of(path, fit):
    return list(fit.get("ads") or []) if fit and "ads" in fit else adverts(texts_of(path))


def needs_copy(path, fit, ads=True):
    """Does the file go into the film changed? (Other text than SRT and ASS does not go there at all, it becomes SRT.)"""
    f = read_fit(fit)
    return kind_of(path) == "text" or len(f.parts) > 1 or abs(f.tempo - 1) > 1e-7 or abs(f.parts[0]["delay"]) > 0.0005 or bool(f.lost) or ads and bool(_adverts_of(path, fit))


class _Chosen:
    """Every caption goes where its part goes; those of missing scenes and adverts stay out. The captions are known by their beginnings."""

    def __init__(self, fit, spans, duration, out):
        self.moves = sy.moves(fit, spans, duration)
        self.out = {round(spans[i][0], 3) for i in out if i < len(spans)}

    def __call__(self, a, b):
        return None if round(a, 3) in self.out else self.moves(a, b)


def write(path, fit, duration, dst, ads=True):
    """Writes the fitted copy of a separate file; the original is never changed. dst without an extension. ads: leave the adverts out.
    Returns (path of the copy, captions in it) or (None, 0). ValueError = the file has other captions than when it was fitted."""
    spans = sy.spans_of(path)
    f = read_fit(fit, len(spans))
    if not spans:
        return None, 0
    if f.lines and f.lines != len(spans) or any(p["last"] >= len(spans) for p in f.parts):
        raise ValueError("other captions")
    skip = set(f.lost) | (set(_adverts_of(path, fit)) if ads else set())
    dst += {"ass": os.path.splitext(path)[1].lower(), "pgs": ".sup", "vobsub": ".idx"}.get(kind_of(path), ".srt")
    n = move(path, dst, _Chosen(f, spans, duration, skip))
    return (dst, n) if n else (None, 0)


def preview(path, fit, duration, ads=True):
    """The captions as they will be in the film: [[number, from, to, text, state]]; state "" | lost (its scene is not in the film) | ad."""
    spans, rows = sy.spans_of(path), texts_of(path)
    f = read_fit(fit, len(spans))
    lost, ad, out = set(f.lost), set(_adverts_of(path, fit)) if ads else set(), []
    moved = sy.moves(f, spans, duration)
    for n, (a, b) in enumerate(spans):
        m = moved(a, b) if n not in lost else None
        text = _bare(rows[n][2]) if len(rows) == len(spans) else ""
        state = "ad" if n in ad else "lost" if m is None else ""
        out.append([n, None, None, text, state] if m is None else [n, round(m(a), 3), round(max(m(a) + 0.04, m(b)), 3), text, state])
    return out


__all__ = ["BY_HAND", "adverts", "by_hand", "fit_files", "from_index", "holes", "keep_voices", "needs_copy", "patterns", "preview", "quality", "read_fit", "spans_of_film",
           "texts_of", "voices", "voices_file", "write"]
