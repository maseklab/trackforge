"""From two films to one: measures how the film with the dub fits the good one, and makes the finished film from a plan
(plan.py) and what was measured. What measure() returns is plain data, so it can be kept and the film made later."""
import os
import shutil
from dataclasses import asdict, dataclass

from . import finish, mux, plan, repair, sync, tags
from .added import judge, replaced
from .measure import Model
from .mux import TRIM_FROM
from .probe import get_duration, get_video_fps, probe_tracks
from .verify import reference_check, verify

STRETCH_FROM = 0.2            # s of drift over the whole film: less is not worth an encoding
STRETCH_MANUAL = 0.0005       # difference of a tempo set by hand from 1
MANUAL = "manual"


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


def measure(ctx, pair, ref, add, keep=(), folder=None, mode=None, points=10):
    """ref: (idx of the good track, idx of the dub track); add: audio tracks of the dub that go into the film (each is verified),
    keep: audio tracks of the good film that stay. folder: where repaired tracks are written (kept until the film is made).
    mode None = by the languages of the reference pair."""
    g, b = _of(pair.tracks_good, ref[0]), _of(pair.tracks_dub, ref[1])
    good, bad = sync.track_of(pair.good, g), sync.track_of(pair.dub, b)
    kept = [t for t in pair.tracks_good["audio"] if t["idx"] in keep]
    added = sync.added_pairs(pair.good, pair.dub, kept, [t for t in pair.tracks_dub["audio"] if t["idx"] in add])
    if mode is None:
        mode = "classic" if g["lang_raw"] == b["lang_raw"] else "envelope"
    with ctx.span(0.0, 0.6):
        sol = sync.solve_sync(ctx, good, bad, pair.duration_good, pair.duration_dub, sync.SolveOptions(points=points, mode=mode),
                              fps=(pair.fps_good, pair.fps_dub), added=added)
    if folder and repair.wanted_tracks(sol):
        os.makedirs(folder, exist_ok=True)
        with ctx.span(0.6, 1.0):
            repair.repair_added(ctx, sol, good, bad, added, pair.duration_good, pair.duration_dub, folder)
    ctx.progress(1.0)
    return _state(sol, ref, keep, add, pair)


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
    model = Model(d["tempo"], d["delay"])
    ver = verify(ctx, model, [reference_check(good, bad, g["lang_raw"] != b["lang_raw"])], pair.duration_good, pair.duration_dub)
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


def make(ctx, pair, out, entries, state=None, options=None, chapters_good=True, chapters_dub=False, trim=True):
    """Puts the film together and finishes it (finish.Finish). state None = no second film. out: a name of an unfinished film; the
    caller gives it its final name. Returns {"finish", "left", "trimmed", …}. Raises mux.MuxError."""
    options = options or finish.Finish()
    source_tags = tags.read(ctx, pair.good)              # before anything is written
    tmp = mux.temp_folder(ctx, "tf_plan_")
    try:
        with ctx.span(0.0, 0.05):
            items, left = plan.items(ctx, entries, pair.good, pair.dub, tmp)
        job = mux.Job(good=pair.good, dub=pair.dub if state else None, out=out, items=items, video_ids=pair.tracks_good.get("mkv_v") or [0],
                      chapters_good=bool(chapters_good), chapters_dub=bool(chapters_dub and state))
        over = 0.0
        if state:
            apply(items, state)
            job.tempo, job.delay_ms, job.stretch = state["tempo"], state["delay_ms"], bool(state["stretch"])
            if any(i.src == mux.DUB for i in items):
                over = mux.overhang(pair.duration_good, pair.duration_dub, state["tempo"], state["delay"])
            if trim and over > TRIM_FROM and mux.can_trim([i.track for i in items if i.kind == "audio"]):
                job.trim_to = pair.duration_good
        with ctx.span(0.05, 0.7):
            mux.run(ctx, job)
        status = sync_status(state)
        with ctx.span(0.7, 1.0):
            f = finish.run(ctx, out, options, expected_duration=pair.duration_good, expect_audio=any(i.kind == "audio" for i in items), source_tags=source_tags,
                           origins=plan.origins(entries, status, (state or {}).get("method") or ""))
        ctx.progress(1.0)
        return {"finish": f.to_dict(), "left": left, "trimmed": round(over, 1) if job.trim_to else 0, "over": round(over, 1), "stretched": job.stretch,
                "delay_ms": job.delay_ms, "tempo": job.tempo, "sync": status or "", "tracks": len(items)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
