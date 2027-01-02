"""The tracks of the dub made ready for the film (0.36.0-dev.3): put together along the map when the dub is from another cut or has
another speed, subtitles and chapters moved with them, captions for the places where the original is heard, and the check of the
finished film against the dub it was made from."""
import os

from . import compose, gap, mux, parts, pitch, retime, subs
from .align import Map
from .measure import Model, Track, measure_anchor
from .probe import probe_tracks

ORIGINAL, SILENCE = compose.ORIGINAL, compose.SILENCE
ENDS = 2.0                                   # s the dub may begin later or end earlier without being filled up
SPOKEN = 1.0                                 # s: a shorter filled place needs no captions
CHECKS, CHECK_WINDOW = 12, 10.0              # places of the finished film per track, seconds
CHECK_OFF = 0.045                            # s a place may be off: a frame of AC-3 and the grid of MKV are in it


def maps_of(state):
    """{track of the dub: align.Map} – what was measured over the whole film (parts.measure or a person), {} = nothing of it is used."""
    w = state.get("whole") or {}
    return {x["track"]: Map.from_dict(x["map"]) for x in w.get("tracks") or [] if x["map"]["parts"]} if state.get("parts") else {}


def _seen(state, idx):
    """Places where an ordinary measurement saw the track clearly, as a curve of a map: for the question of the pitch."""
    out = []
    for c in (state.get("verification") or {}).get("checks") or []:
        if c.get("track") == idx or c.get("role") == "reference":
            out += [[p["t_good"] + (p.get("window") or 20.0) / 2, 0.0, p.get("psr") or 0.0] for p in c.get("points") or []
                    if p.get("t_good") is not None and p.get("counted", True) and p.get("offset") is not None]
    return sorted(out)


def _even(m):
    """A curve for a map that was not measured: places spread over it."""
    for p in m.parts:
        if not p.curve:
            n = max(1, int((p.b - p.a) / 120))
            p.curve = [[p.a + (p.b - p.a) * (k + 0.5) / n, 0.0, parts.CLEAR] for k in range(n)]
    return m


def map_for(ctx, state, item, pair):
    """The map one audio track of the dub is put together by."""
    idx = item.track["idx"]
    found = maps_of(state)
    if idx in found:
        return found[idx]
    if found:
        return next(iter(found.values()))
    return parts.constant(state["tempo"], state["delay"] + item.extra_ms / 1000, pair.duration_good, gap.ends(ctx, pair.dub, idx, pair.duration_dub), _seen(state, idx))


def _holes(m, duration):
    """(s at the beginning, s at the end) the dub has nothing in"""
    return m.parts[0].a, duration - min(duration, m.parts[-1].b)


def wanted(m, duration, start, stretch, fill):
    """Has the track to be put together? start: gap.Start of it"""
    if len(m.parts) > 1 or stretch:
        return True
    return fill == ORIGINAL and max(_holes(m, duration)) > ENDS and start is not None and compose.can_keep(start, m.tempo)


def audio(ctx, pair, items, state, tmp, fill=ORIGINAL):
    """Puts the audio tracks of the dub together where it is needed: the items get a file of their own. Returns [{"track", "lang", …}]
    of what was made; an ordinary sync leaves everything to mkvmerge."""
    todo = [i for i in items if i.src == mux.DUB and i.kind == "audio" and not i.path]
    if not todo:
        return []
    try:
        starts = {s.idx: s for s in gap.starts(ctx, pair.dub, {i.track["idx"] for i in todo})}
    except gap.GapError:                             # only needed to see whether the frames may stay as they are
        starts = {}
    ref = (state.get("ref") or [None])[0]
    original = next((t for t in pair.tracks_good.get("audio", []) if t["idx"] == ref), None) or next(iter(pair.tracks_good.get("audio", [])), None)
    original = parts.track(pair.good, original) if original else None
    made = []
    for n, i in enumerate(todo):
        m = i.track.get("map") or map_for(ctx, state, i, pair)
        if not wanted(m, pair.duration_good, starts.get(i.track["idx"]), bool(state.get("stretch")), fill):
            continue
        t = parts.track(pair.dub, i.track)
        with ctx.span(n / len(todo), (n + 1) / len(todo)):
            how = {"method": compose.RESAMPLE, "sure": True}
            ctx.emit("compose.start", idx=t.idx, lang=t.lang, codec=i.track.get("codec", ""))
            if abs(m.tempo - 1) > compose.KEEP_TEMPO and original is not None:
                how = pitch.decide(ctx, original, t, _even(m))
                if not how["sure"] and state.get("ref") and state["ref"][1] != t.idx:      # the original of the dub's own file says more
                    b = next((x for x in pair.tracks_dub["audio"] if x["idx"] == state["ref"][1]), None)
                    other = pitch.decide(ctx, original, parts.track(pair.dub, b), m) if b else how
                    how = other if other["sure"] else how
                ctx.emit("compose.pitch", idx=t.idx, lang=t.lang, **how)
            head, tail = _holes(m, pair.duration_good)
            try:
                r = compose.track(ctx, t, original, m, pair.duration_good, tmp, fill=fill, method=how["method"], head=head > ENDS, tail=tail > ENDS,
                                  name=f"dub{t.idx}")
            except compose.ComposeError as e:
                if len(m.parts) > 1:
                    raise mux.MuxError("compose_failed", f"{e.code} {e.detail}".strip()) from e
                ctx.emit("compose.left", level="warning", idx=t.idx, reason=e.code)      # mkvmerge (and atempo) do it as before
                continue
        i.path, i.delay_ms, i.extra_ms = r.path, r.delay_ms, 0
        i.track = dict(i.track, codec=r.codec)
        made.append({"track": t.idx, "lang": t.lang, "pitch": how["method"] if abs(m.tempo - 1) > compose.KEEP_TEMPO else "", "pitch_sure": bool(how["sure"]),
                     "parts": len(m.parts), **{k: v for k, v in r.to_dict().items() if k != "path"}})
    return made


def subtitles(ctx, pair, items, state, tmp):
    """Moves the subtitles of the dub file along the map when it has more parts (one part is a job for mkvmerge). Returns {idx: number of
    captions}; a track without a caption in the film leaves it (the list of items is changed)."""
    found = maps_of(state)
    m = next((x for x in found.values() if len(x.parts) > 1), None)
    mine = [i for i in items if i.src == mux.DUB and i.kind == "subs" and i.delay_ms is None]
    if m is None or not mine:
        return {}
    ctx.emit("retime.start")
    when, out = retime.Along(m), {}
    files = retime.take(ctx, pair.dub, [i.track for i in mine if not i.path], tmp)
    for n, i in enumerate(mine):
        src = i.path or files.get(i.track["idx"])
        count, dst = 0, None
        if src:
            dst = os.path.join(tmp, f"moved_{n}{os.path.splitext(src)[1]}")
            count = retime.move(src, dst, when)
        ctx.emit("retime.done", idx=i.track["idx"], lang=i.track["lang_raw"], captions=count)
        out[str(i.track["idx"])] = count
        if count:
            i.path, i.delay_ms = dst, 0
        else:
            items.remove(i)
    return out


def _full_subtitles(pair, items, lang):
    """Where full subtitles in the language of the dub are: [(item or None, file, track)], the best first."""
    out = []
    for t in pair.tracks_good.get("subs", []):
        if t["lang_raw"] == lang and not t.get("forced") and not t.get("is_comm") and subs.group(t["codec"]) != "other":
            out.append((subs.group(t["codec"]) != "text", bool(t.get("is_sdh")), -int(t.get("frames") or 0), pair.good, t))
    for i in items:
        if i.kind == "subs" and i.path and i.src not in (mux.GOOD, mux.DUB) and i.track["lang_raw"] == lang and not i.flags.forced and not i.flags.comment:
            out.append((subs.group(i.track["codec"]) != "text", bool(i.flags.hi), 0, i.path, dict(i.track, moved=i.delay_ms or 0)))
    return [x[3:] for x in sorted(out, key=lambda x: x[:3])]


def captions(ctx, pair, items, made, tmp):
    """Forced captions for the places where the original is heard instead of the dub. Returns {"status": none | no_subtitles | quiet |
    joined | added, "captions", "lang"}; the items are changed."""
    first = next((x for x in made if x["filled"] >= SPOKEN), None)
    if first is None:
        return {"status": "none"}
    lang = first["lang"]
    places = [(p["a"], p["b"]) for p in first["pieces"] if p["kind"] == ORIGINAL and p["b"] - p["a"] >= SPOKEN]
    sources = _full_subtitles(pair, items, lang)
    if not places or not sources or lang == "und":
        return {"status": "no_subtitles" if places else "none", "lang": lang}
    path, t = sources[0]
    if path == pair.good:
        path = retime.take(ctx, path, [t], tmp).get(t["idx"])
    if not path:
        return {"status": "no_subtitles", "lang": lang}
    moved = t.get("moved") or 0
    out = os.path.join(tmp, f"fills{os.path.splitext(path)[1].lower()}")
    if retime.kind_of(path) == "ass":                # joined with others and shown by every player: plain text
        plain = os.path.join(tmp, "fills_source.srt")
        ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-i", path, "-c:s", "srt", plain])
        path, out = plain, os.path.join(tmp, "fills.srt")
    n = retime.move(path, out, retime.Within(places, (lambda _a, _b: retime.Move(moved / 1000)) if moved else None))
    if not n:
        return {"status": "quiet", "lang": lang}
    old = next((i for i in items if i.kind == "subs" and i.flags.forced and i.track["lang_raw"] == lang), None)
    if old is not None:
        src = old.path
        if not src:
            src = retime.take(ctx, pair.good if old.src == mux.GOOD else pair.dub, [old.track], tmp).get(old.track["idx"])
        if src and retime.kind_of(src) == "ass":
            plain = os.path.join(tmp, "forced_source.srt")
            ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-i", src, "-c:s", "srt", plain])
            src = plain
        if src and retime.can_join(src, out) and not old.delay_ms and (old.src == mux.GOOD or old.path):
            both = os.path.join(tmp, f"fills_joined{os.path.splitext(out)[1]}")
            total = retime.join([src, out], both)
            old.path, old.delay_ms = both, 0
            return {"status": "joined", "captions": n, "total": total, "lang": lang}
    codec = {".srt": "subrip", ".sup": "hdmv_pgs_subtitle", ".idx": "dvd_subtitle"}[os.path.splitext(out)[1]]
    new = mux.Item(mux.GOOD, "subs", dict(t, codec=codec, forced=1, title_raw=""), mux.Flags(forced=True, name="" if old is None else "Forced (added scenes)"), out, 0)
    at = next((k for k, i in enumerate(items) if i.kind == "subs" and i.track["lang_raw"] == lang), len(items))
    items.insert(at, new)
    return {"status": "added", "captions": n, "lang": lang}


def chapters(ctx, pair, state, tmp):
    """Chapters of the dub moved along the map: the file, or None when mkvmerge can take them as they are (or there are none)."""
    m = next((x for x in maps_of(state).values() if len(x.parts) > 1), None)
    if m is None:
        return None
    out = os.path.join(tmp, "chapters.xml")
    return out if retime.chapters(ctx, pair.dub, m, out) else ""


# ---------------------------------------------------------------------------------------------------
# The finished film
# ---------------------------------------------------------------------------------------------------
def check(ctx, path, pair, in_film, state, count=CHECKS):
    """Places of the finished film against the dub it was made from: does every piece of the dub play where the map says? The sound
    is the same, so it is clear everywhere except in silence. in_film: items in the order of the film (mux.run made_of), dub tracks
    with "source" in their track = the number in the dub file. Returns {"ok", "places", "fits", "worst_ms", "tracks"}, with "reason" silent
    when a track was not heard at any of its places."""
    out = {"ok": True, "places": 0, "fits": 0, "worst_ms": 0.0, "tracks": []}
    sound = [i for i in in_film if i.kind == "audio"]
    have = probe_tracks(ctx, path, estimate=False)["audio"]
    todo = [(h, i) for h, i in zip(have, sound) if i.src == mux.DUB and i.track.get("map")]
    if len(have) != len(sound):
        return {**out, "ok": False, "reason": "tracks"}
    ctx.emit("make.check")
    for n, (h, i) in enumerate(todo):
        m, src = i.track["map"], Track(pair.dub, i.track["source"], int(i.track.get("channels") or 0), i.track["lang_raw"])
        mine = {"track": src.idx, "lang": src.lang, "places": 0, "fits": 0, "worst_ms": 0.0, "wrong": []}
        places = parts.places_of(m, count, CHECK_WINDOW)
        for k, (t, part) in enumerate(places):
            ctx.check()
            p = measure_anchor(ctx, Track(path, h["idx"], 0, src.lang), src, Model(m.tempo, m.parts[part].delay), t - CHECK_WINDOW / 2, CHECK_WINDOW)
            ctx.progress((n + (k + 1) / len(places)) / len(todo))
            if not p.counted:
                continue
            mine["places"] += 1
            mine["worst_ms"] = max(mine["worst_ms"], round(abs(p.offset) * 1000, 1))
            if abs(p.offset) <= CHECK_OFF:
                mine["fits"] += 1
            else:
                mine["wrong"].append({"t": round(t, 1), "ms": round(p.offset * 1000, 1)})
        out["tracks"].append(mine)
        out["places"] += mine["places"]
        out["fits"] += mine["fits"]
        out["worst_ms"] = max(out["worst_ms"], mine["worst_ms"])
        if places and not mine["places"]:                 # nothing measured is no proof: the track may be empty
            out["reason"] = "silent"
    out["ok"] = out["fits"] == out["places"] and not out.get("reason")
    return out


def remember(ctx, items, state, pair):
    """Every dub track of the film remembers where it comes from and by which map it was moved (for the check)."""
    for i in items:
        if i.src == mux.DUB and i.kind == "audio" and not i.path:
            m = map_for(ctx, state, i, pair)
            i.track = dict(i.track, source=i.track["idx"], map=m)


__all__ = ["audio", "captions", "chapters", "check", "maps_of", "map_for", "remember", "subtitles", "wanted", "ORIGINAL", "SILENCE"]
