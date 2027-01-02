"""From two films to one: measures how the film with the dub fits the good one, and makes the finished film from a plan
(plan.py) and what was measured. What measure() returns is plain data, so it can be kept and the film made later."""
import os
import shutil
from dataclasses import asdict, dataclass

from . import assemble, captions, finish, mux, parts, plan, repair, stray, sync, tags
from .added import judge, replaced
from .measure import Model
from .mux import TRIM_FROM
from .probe import get_duration, get_video_fps, probe_tracks
from .verify import reference_check, sparse, verify

STRETCH_FROM = 0.2            # s of drift over the whole film: less is not worth an encoding
STRETCH_MANUAL = 0.0005       # difference of a tempo set by hand from 1
MANUAL = "manual"
EPISODE = 3600.0              # s: up to here a film can be an episode of a series
STEP = 0.060                  # s: a dub verified at single places that changes its offset by more is put together from parts
AUTO, WHOLE, QUICK = "auto", "whole", "quick"      # how a pair is measured: single places first and the whole film when they are not enough


@dataclass
class Pair:
    """The two films with their tracks (probe.probe_tracks), durations and frame rates."""
    good: str
    dub: str = None
    tracks_good: dict = None
    tracks_dub: dict = None
    duration_good: float = 0.0
    duration_dub: float = 0.0
    fps_good: float = None
    fps_dub: float = None

    @classmethod
    def read(cls, ctx, good, dub=None):
        p = cls(good, dub, probe_tracks(ctx, good), None, get_duration(ctx, good), 0.0, get_video_fps(ctx, good))
        if dub:
            p.tracks_dub, p.duration_dub, p.fps_dub = probe_tracks(ctx, dub), get_duration(ctx, dub), get_video_fps(ctx, dub)
        return p

    def to_dict(self):
        return asdict(self)


def pick_reference(tracks_good, tracks_dub):
    """(track of the good film, track of the dub film) to be compared, None when one of them has no sound. A common language wins."""
    from .probe import auto_pick_reference_pair
    g, b = tracks_good.get("audio", []), tracks_dub.get("audio", [])
    if not g or not b:
        return None
    i, k = auto_pick_reference_pair(g, b)
    return g[i]["idx"], b[k]["idx"]


def _of(tracks, idx):
    return next(t for t in tracks["audio"] if t["idx"] == idx)


def _state(sol, ref, kept, added, pair):
    d = sol.to_dict()
    d.pop("radar", None)
    tempo, delay = sol.tempo if sol.tempo else 1.0, sol.delay or 0.0
    drift = sol.drift or 0.0
    points = [{"pct": round(float(p), 4), "offset": None if o is None else round(float(o), 4)} for p, o in (sol.radar or {}).get("all", [])]
    return {"status": sol.status, "tempo": tempo, "delay": delay, "delay_ms": int(round(delay * 1000)), "drift": drift, "stretch": drift >= STRETCH_FROM,
            "candidate": sol.candidate, "relation": sol.relation, "message": sol.message, "verification": d["verification"], "added": d["added_tracks"],
            "method": sol.verified_by(), "ref": list(ref), "kept": list(kept), "tracks": list(added), "radar": points, "stretchable": pair.duration_dub > 0}


def measure(ctx, pair, ref, add, keep=(), folder=None, mode=None, points=10, way=AUTO):
    """ref: (idx of the good track, idx of the dub track); add: audio tracks of the dub that go into the film (each is verified),
    keep: audio tracks of the good film that stay. folder: where repaired tracks are written (kept until the film is made).
    mode None = by the languages of the reference pair. way: single places (QUICK), the whole film from the beginning to the end
    (WHOLE), or the places first and the whole film when they do not say that the dub fits, or only a few of them say it (AUTO)."""
    if way == WHOLE:
        with ctx.span(0.0, 1.0):
            return _by_whole(ctx, pair, ref, add, keep, manual(1.0, 0, pair.duration_dub), folder)
    with ctx.span(0.0, 0.4 if way == AUTO else 1.0):
        state = _by_places(ctx, pair, ref, add, keep, folder, mode, points, way != AUTO)
    if way == AUTO and (state["status"] != sync.STATUS_VERIFIED or few_places(state, pair) or steps(state)):
        with ctx.span(0.4, 1.0):
            state = _by_whole(ctx, pair, ref, add, keep, state, folder)
    ctx.progress(1.0)
    return state


def few_places(state, pair):
    """Does an episode fit by so few places that it could be another one with the same theme? (Long films are not read for that.)"""
    checks = (state.get("verification") or {}).get("checks") or []
    return pair.duration_good < EPISODE and any(sparse(c) for c in checks if c["role"] == "reference")


def steps(state):
    """Does the offset change somewhere by more than one should have to get used to, although the film was verified? The whole film says where, and the dub is put
    together from its parts."""
    checks = (state.get("verification") or {}).get("checks") or []
    return any(j.get("consistent") and abs(j["size"]) >= STEP for c in checks if c["passed"] and not c.get("replaced") for j in c.get("jumps") or [])


def _by_places(ctx, pair, ref, add, keep, folder, mode, points, radar=True):
    g, b = _of(pair.tracks_good, ref[0]), _of(pair.tracks_dub, ref[1])
    good, bad = sync.track_of(pair.good, g), sync.track_of(pair.dub, b)
    kept = [t for t in pair.tracks_good["audio"] if t["idx"] in keep]
    added = sync.added_pairs(pair.good, pair.dub, kept, [t for t in pair.tracks_dub["audio"] if t["idx"] in add])
    if mode is None:
        mode = "classic" if g["lang_raw"] == b["lang_raw"] else "envelope"
    with ctx.span(0.0, 0.6):
        sol = sync.solve_sync(ctx, good, bad, pair.duration_good, pair.duration_dub, sync.SolveOptions(points=points, mode=mode, start=True, radar=radar, edges=True),
                              fps=(pair.fps_good, pair.fps_dub), added=added)
    if folder and repair.wanted_tracks(sol):
        os.makedirs(folder, exist_ok=True)
        with ctx.span(0.6, 1.0):
            repair.repair_added(ctx, sol, good, bad, added, pair.duration_good, pair.duration_dub, folder)
    ctx.progress(1.0)
    return _state(sol, ref, keep, add, pair)


def _by_whole(ctx, pair, ref, add, keep, before, folder=None):
    """Both films from the beginning to the end. before: what the single places said; it stays when the whole film says nothing better."""
    film = parts.track(pair.good, _of(pair.tracks_good, ref[0]))
    dub = parts.track(pair.dub, _of(pair.tracks_dub, ref[1]))
    tracks = [parts.track(pair.dub, t) for t in pair.tracks_dub["audio"] if t["idx"] in add] or [dub]
    found = parts.measure(ctx, film, dub, tracks, (pair.fps_good, pair.fps_dub), voices=captions.voices_file(folder, ref[0]) if folder else None)
    return with_maps({**before, "ref": list(ref), "kept": list(keep), "tracks": list(add)}, found, pair)


def with_maps(state, found, pair, status=None):
    """A state that puts the film together by maps. found: as parts.measure returns it. status: given by the caller (a person), otherwise
    by what the maps say. Without a single map the state stays as it was, with the information what was tried."""
    whole = {"tracks": found}
    usable = [x for x in found if x["status"] != parts.NOT_FOUND and x["map"]["parts"]]
    if len(usable) < len(found) or not found:
        if not usable:                                   # nothing of the dub is in the film: what single places guessed is worth nothing
            state = {**state, "status": sync.STATUS_REFUSED_PARTS, "message": {"reason": "whole", "valid": 0, "points": 0}}
        elif state["status"] == sync.STATUS_VERIFIED:    # single places were not enough, and the whole film does not say it about every track
            state = {**state, "status": sync.STATUS_UNVERIFIED, "message": _of_maps([x for x in found if x["status"] != parts.VERIFIED])}
        return {**state, "whole": whole, "parts": False}
    first = usable[0]["map"]
    tempo, delay = first["tempo"], first["parts"][0]["delay"]
    drift = abs(1.0 - tempo) * pair.duration_dub
    words = {"parts"} if any(len(x["map"]["parts"]) > 1 for x in usable) else set()
    words |= {x["via"] for x in usable} & {"dub_file", "picture"}
    sure = all(x["status"] == parts.VERIFIED for x in usable)
    bad = [x for x in usable if x["status"] != parts.VERIFIED]
    return {"status": status or (sync.STATUS_VERIFIED if sure else sync.STATUS_UNVERIFIED), "tempo": tempo, "delay": delay, "delay_ms": int(round(delay * 1000)),
            "drift": drift, "stretch": drift >= STRETCH_FROM, "candidate": tempo_code(tempo), "relation": "sound",
            "message": None if sure or status else _of_maps(bad),
            "verification": None, "added": [], "method": ",".join(sorted(words)), "ref": state.get("ref"), "kept": state.get("kept") or [],
            "tracks": state.get("tracks") or [], "radar": [], "stretchable": pair.duration_dub > 0, "whole": whole, "parts": True}


def _of_maps(bad):
    return {"reason": "whole", "tracks": [{"track": x["track"], "lang": x["lang"], **(x["message"] or {})} for x in bad]}


def tempo_code(tempo):
    """The name of a usual speed (sync.STANDARD_TEMPOS), otherwise "nonstandard"."""
    return next((code for code, t in sync.STANDARD_TEMPOS if abs(tempo / t - 1) < 2e-6), "nonstandard")


def edit(pair, state, rows, track=None, tempo=None):
    """The map of one track (None = of all) changed by a person: rows = [{"a", "b", "delay"}]. Returns the new state. ValueError = such a
    film cannot be made (parts.edited)."""
    w = state.get("whole") or {"tracks": []}
    old = w["tracks"] if state.get("parts") else [
        {"track": t["idx"], "lang": t["lang_raw"], "status": parts.VERIFIED, "message": None, "via": "user",
         "map": parts.plain(parts.constant(state["tempo"], state["delay"], pair.duration_good, pair.duration_dub))}
        for t in pair.tracks_dub["audio"] if t["idx"] in (state.get("tracks") or [])]
    new = []
    for x in old:
        if track is None or x["track"] == track:
            m = parts.edited(parts.Map.from_dict(x["map"]), rows, tempo)
            x = {**x, "map": parts.plain(m), "status": parts.VERIFIED, "message": None, "via": "user"}
        new.append(x)
    return {**with_maps(state, new, pair, MANUAL), "edited": True, "checked": None}


def verify_maps(ctx, pair, state):
    """Measures the maps of a state at single places (after a change by hand): the numbers stay, "checked" says whether they fit and
    "places" where."""
    film = parts.track(pair.good, _of(pair.tracks_good, state["ref"][0]))
    own = _of(pair.tracks_dub, state["ref"][1])
    out, ok = [], True
    maps = assemble.maps_of(state)
    ctx.emit("maps.check")
    for n, (idx, m) in enumerate(maps.items()):
        t = _of(pair.tracks_dub, idx)
        with ctx.span(n / len(maps), (n + 1) / len(maps)):
            found, fits = parts.check(ctx, film, parts.track(pair.dub, t), m, t["lang_raw"] == film.lang != "und")
            dim = [p["part"] for p in fits if p["ok"] is None and m.parts[p["part"]].b - m.parts[p["part"]].a > parts.PLACE + 1]
            if dim and idx != own["idx"]:                # its own sound says nothing there: the original of the same file
                more, second = parts.check(ctx, film, parts.track(pair.dub, own), m, own["lang_raw"] == film.lang != "und")
                fits = [s if p["part"] in dim and s["ok"] is not None else p for p, s in zip(fits, second)]
                found += [x for x in more if x["part"] in dim]
        known = [p for p in fits if p["ok"] is not None]
        long = [p for p in fits if m.parts[p["part"]].b - m.parts[p["part"]].a > parts.PLACE + 1]
        good = bool(known) and all(p["ok"] for p in known) and len(known) >= 0.8 * len(long)
        ok = ok and good
        out.append({"track": idx, "ok": good, "places": found, "parts": fits})
    return {**state, "checked": ok, "checks": out}


def manual(tempo, delay_ms, duration_dub=0.0):
    """The user says how the films fit."""
    tempo = float(tempo or 1.0)
    stretch = abs(1.0 - tempo) >= STRETCH_MANUAL
    return {"status": MANUAL, "tempo": tempo if stretch else 1.0, "delay": delay_ms / 1000, "delay_ms": int(delay_ms), "stretch": stretch,
            "drift": abs(1.0 - tempo) * duration_dub, "verification": None, "added": [], "method": "", "relation": "sound", "message": None, "radar": []}


def verify_manual(ctx, pair, ref, add, keep, tempo, delay_ms):
    """Measures whether a tempo and a delay set by hand fit; the numbers stay as the user set them."""
    g, b = _of(pair.tracks_good, ref[0]), _of(pair.tracks_dub, ref[1])
    good, bad = sync.track_of(pair.good, g), sync.track_of(pair.dub, b)
    kept = [t for t in pair.tracks_good["audio"] if t["idx"] in keep]
    d = manual(tempo, delay_ms, pair.duration_dub)
    model, pairs = Model(d["tempo"], d["delay"]), reference_check(good, bad, g["lang_raw"] != b["lang_raw"])
    ver = verify(ctx, model, [pairs], pair.duration_good, pair.duration_dub)
    if ver.passed:
        ver.passed = not stray.mark(ctx, Model(d["tempo"], d["delay"] + (ver.reference.median or 0.0)), pairs, ver.reference, pair.duration_good, pair.duration_dub)
    ctx.progress(0.4)
    tracks = []
    todo = sync.added_pairs(pair.good, pair.dub, kept, [t for t in pair.tracks_dub["audio"] if t["idx"] in add])
    for n, (trk, same) in enumerate(todo, 1):
        if (trk.path, trk.idx) != (bad.path, bad.idx):
            res, checks = judge(ctx, good, bad, trk, same, model, pair.duration_good, pair.duration_dub, own=ver.passed)
            replaced(checks, res)
            res.extra = 0.0                              # only a measurement: nothing is added to what the user set
            tracks.append(res.to_dict())
            ver.checks += checks
            ver.passed = ver.passed and res.ok
        ctx.progress(0.4 + 0.6 * n / len(todo))
    d.update(verification=ver.to_dict(), added=tracks, ref=list(ref), kept=list(keep), tracks=list(add), checked=bool(ver.passed))
    return d


def apply(items, state):
    """Puts what was measured about the added tracks into the items of the film: a repaired track instead of the original one, or
    the constant offset of its own."""
    for i in items:
        if i.src == mux.DUB and i.kind == "audio" and not i.path:
            a = next((a for a in state.get("added") or [] if a["track"] == i.track["idx"]), None)
            if a and a.get("repaired"):
                if not os.path.exists(a["path"]):
                    raise mux.MuxError("repaired_gone", a["path"])
                i.path, i.delay_ms = a["path"], a["delay_ms"]
            elif a:
                i.extra_ms = int(round((a.get("extra") or 0.0) * 1000))


def sync_status(state, confirmed=True):
    """For the tags of the result: measured, decided by a person, or nothing known."""
    if not state:
        return None
    if state["status"] == sync.STATUS_VERIFIED or state["status"] == MANUAL and state.get("checked"):
        return tags.VERIFIED
    return tags.MANUAL if confirmed else None


def make(ctx, pair, out, entries, state=None, options=None, chapters_good=True, chapters_dub=False, trim=True, fill=assemble.ORIGINAL, captions=True,
         check=True, untouched=False):
    """Puts the film together and finishes it (finish.Finish). state None = no second film. out: a name of an unfinished film; the
    caller gives it its final name. fill: what is heard where the dub has nothing, captions: forced captions for such places when the
    original is heard there. check: the finished film is compared with the dub it was made from. untouched: a track of the good film that
    begins late is not given a silence. Returns {"finish", "left", "trimmed", …}. Raises mux.MuxError."""
    options = options or finish.Finish()
    source_tags = tags.read(ctx, pair.good)              # before anything is written
    tmp = mux.temp_folder(ctx, "tf_plan_")
    try:
        with ctx.span(0.0, 0.05):
            items, left = plan.items(ctx, entries, pair.good, pair.dub, tmp, pair.duration_good, options.ads)
        job = mux.Job(good=pair.good, dub=pair.dub if state else None, out=out, items=items, video_ids=pair.tracks_good.get("mkv_v") or [0],
                      chapters_good=bool(chapters_good), chapters_dub=bool(chapters_dub and state), keep_gaps=untouched)
        over, made, moved, caps = 0.0, [], {}, {"status": "none"}
        if state:
            apply(items, state)
            job.tempo, job.delay_ms, job.stretch = state["tempo"], state["delay_ms"], bool(state["stretch"])
            assemble.remember(ctx, items, state, pair)
            with ctx.span(0.05, 0.4):
                made = assemble.audio(ctx, pair, items, state, tmp, fill)
            moved = assemble.subtitles(ctx, pair, items, state, tmp)
            if made and captions and fill == assemble.ORIGINAL:
                caps = assemble.captions(ctx, pair, items, made, tmp)
            if job.chapters_dub and state.get("parts"):
                job.chapters_file = assemble.chapters(ctx, pair, state, tmp)
                job.chapters_dub = job.chapters_file is None
            direct = [i for i in items if i.src == mux.DUB and not i.path]
            if any(i.kind == "audio" for i in direct) or direct and not made:
                over = mux.overhang(pair.duration_good, pair.duration_dub, state["tempo"], state["delay"])
            if trim and over > TRIM_FROM and mux.can_trim([i.track for i in items if i.kind == "audio"]):
                job.trim_to = pair.duration_good
        in_film, planned, done = [], len(items), 0.4 if made else 0.05
        with ctx.span(done, 0.5):
            more = finish.ahead(ctx, job, options, tmp)
        with ctx.span(0.5 if more else done, 0.9):
            mux.run(ctx, job, in_film)
        status, checked = sync_status(state), None
        if state and check and any(i.track.get("map") for i in in_film if i.kind == "audio"):
            with ctx.span(0.9, 0.93):
                checked = assemble.check(ctx, out, pair, in_film, state)
            ctx.emit("make.checked", level="info" if checked["ok"] else "error", **checked)
            if checked.get("reason") == "silent" and checked["fits"] == checked["places"]:
                raise mux.MuxError("dub_silent", ", ".join(f"[{t['track']}] {t['lang']}" for t in checked["tracks"] if not t["places"]))
            if not checked["ok"]:
                raise mux.MuxError("sync_check", "; ".join(f"[{t['track']}] " + ", ".join(f"{w['t'] / 60:.1f} min {w['ms']:+.0f} ms" for w in t["wrong"][:4])
                                                          for t in checked["tracks"] if t["wrong"]) or checked.get("reason", ""))
        with ctx.span(0.93 if checked else 0.9, 1.0):
            f = finish.run(ctx, out, options, expected_duration=pair.duration_good, expect_audio=any(i.kind == "audio" for i in items), source_tags=source_tags,
                           origins=plan.origins([e for e in entries if e["key"] not in left], status, (state or {}).get("method") or ""), added=more)
        ctx.progress(1.0)
        return {"finish": f.to_dict(), "left": left, "trimmed": round(over, 1) if job.trim_to else 0, "over": round(over, 1), "stretched": job.stretch,
                "delay_ms": job.delay_ms, "tempo": job.tempo, "sync": status or "", "tracks": planned, "made": made, "subtitles": moved, "captions": caps,
                "checked": checked}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
