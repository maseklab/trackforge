"""A dub measured as a whole: for films whose dub comes from another cut, has an unusual speed, or simply could not be confirmed by
looking at single places (0.36.0-dev.3).

Every track that goes into the film is compared with the good film directly, from the beginning to the end. When its own sound says
too little, it is led over the original in its own file, which shares the music and the effects with it. The result is plain data:
align.Map of every track and whether it can be used without a person.
"""
import math
import shutil

from .align import FOUND, Join, Map, Part, along, find, seen
from .align.cuts import AROUND_IT, FULL, look
from .align.files import hear
from .captions import keep_voices
from .measure import Model, Track, measure_anchor
from .mux import temp_folder

CLEAR = 8.0                                  # quality of a place that says something
HOLE = 600.0                                 # s of the film without a single clear place
SPREAD, SPREAD_SHARE = 0.030, 0.90           # so many of the clear places of a part are this near to its delay (s)
SPREAD_SEEN = 0.060                          # s: the same when the places are pictures, which are 40 ms from each other
UNSURE_RANGE, UNSURE_LOUD = 1.0, 1.0         # s: the place of a join is known only this badly, and there is this much sound in it
STEP = 0.12                                  # s: a smaller step nobody hears, so its place does not matter
DOUBT = 45.0                                 # Part.gain of a short part under which it should be heard (true ones of 12 s and more have 34 to 90)
BOTH = 4.0                                   # s: where the film has something more and the dub too, a short scene may have been overlooked …
LOOKED = FULL - 2 * AROUND_IT[-1]            # … unless the pictures of all of it were looked through (s of the dub)
COVERED = 0.5                                # share of the film that has to come from the dub
POINTS = 300                                 # places of a track that are kept for the graph
PLACES, PLACE = 24, 20.0                     # how many places of a map are measured again, and how long they are (s)
SHIFT = 1.0                                  # s a part may be moved back over the one before it: it begins later then
OFF = 0.060                                  # s: a part this far from its place is wrong
SURE_BESIDE = 0.020                          # s: two places next to each other that agree so well about another place are right
VERIFIED, UNVERIFIED, NOT_FOUND = "verified", "unverified", "not_found"


def holes(m):
    """Stretches of the dub in the film without a clear place: [(from, to)] in s, the longest first. Scenes the dub has not do not count."""
    out, last = [], None
    for p in m.parts:
        at = [p.a] + [c[0] for c in p.curve if c[2] >= CLEAR] + [p.b]
        for n, (a, b) in enumerate(zip(at, at[1:])):
            size = b - a
            if n == 0 and last is not None:          # goes on from the part before
                a, size = last[0], size + last[1]
            if n == len(at) - 2:
                last = a, size                       # may go on in the next part
            else:
                out.append((size, a, b))
    if last is not None:
        out.append((last[1], last[0], m.parts[-1].b))
    return [(a, b) for size, a, b in sorted(out, reverse=True) if size > 60]


def _silent(m, a, b):
    """s of the dub between two times of the film"""
    return sum(max(0.0, min(b, p.b) - max(a, p.a)) for p in m.parts)


def unsure(m):
    """Places to be heard by a person: [{"from", "to", "at"}] in s of the film. Joins whose place is not known, joins where a piece of the dub
    is left out although a scene is missing there, and short pieces the sound does not say enough about (at = the join before them) – unless the
    picture showed where both ends of them are and that nothing of the film is between them."""
    out = {round(float(j.a), 1): (j.early, j.late) for p, q, j in zip(m.parts, m.parts[1:], m.joins)
           if j.by == "sound" and j.late - j.early > UNSURE_RANGE and j.loud > UNSURE_LOUD and max(abs(q.delay - p.delay), j.missing) >= STEP}
    for j in m.joins:
        more = (j.d - j.c) / m.tempo
        if j.missing >= BOTH and more >= BOTH and not (j.by == "user" or j.by == "picture" and more <= LOOKED):
            out.setdefault(round(float(j.a), 1), (j.a, j.b))
    for k, p in enumerate(m.parts):
        if p.gain is not None and p.gain < DOUBT and any(j.by != "picture" for j in m.joins[max(0, k - 1):k + 1]):
            out.setdefault(round(float(m.joins[max(0, min(k, len(m.joins)) - 1)].a), 1), (p.a, p.b))
    return [{"from": round(float(a), 1), "to": round(float(b), 1), "at": at} for at, (a, b) in sorted(out.items())]


def _beside(m, off):
    """Stretches where several clear places in a row say another delay than the part has: [{"from", "to", "at"}]. They may be few in a long film, but it is wrong there."""
    out = []
    for p in m.parts:
        row = []
        for c in [c for c in p.curve if c[2] >= CLEAR] + [None]:
            if c and abs(c[1]) > off and (not row or abs(c[1] - row[-1][1]) <= off):
                row.append(c)
                continue
            if len(row) >= 3 or len(row) == 2 and abs(row[0][1] - row[1][1]) <= SURE_BESIDE:
                out.append({"from": round(float(row[0][0]), 1), "to": round(float(row[-1][0]), 1), "at": round(float(row[0][0]), 1)})
            row = []
    return out


def judge(m, spread=SPREAD):
    """(status, {"reason", …}) of a map. spread: how far (s) a clear place may be from the delay of its part."""
    if m.status != FOUND or not m.parts:
        return NOT_FOUND, {"reason": "not_found", "share": m.share}
    covered = sum(p.b - p.a for p in m.parts) / max(1.0, m.film)
    if covered < COVERED:
        return UNVERIFIED, {"reason": "little", "share": round(covered, 2)}
    places = [c for p in m.parts for c in p.curve if c[2] >= CLEAR]
    if len(places) < 6:
        return UNVERIFIED, {"reason": "few_places", "clear": len(places)}
    near = sum(abs(c[1]) <= spread for c in places) / len(places)
    if near < SPREAD_SHARE:
        return UNVERIFIED, {"reason": "scatter", "share": round(near, 2)}
    beside = _beside(m, max(2 * spread, OFF))
    if beside:
        return UNVERIFIED, {"reason": "unsure", "places": beside}
    hole = holes(m)[:1]
    if hole and _silent(m, *hole[0]) > min(HOLE, 0.35 * m.film):
        return UNVERIFIED, {"reason": "hole", "from": round(hole[0][0]), "to": round(hole[0][1])}
    ask = unsure(m)
    if ask:
        return UNVERIFIED, {"reason": "unsure", "places": ask}
    return VERIFIED, None


def _over(own, first):
    """A track of the dub file led over the original in the same file: film = first(original), original = own(track). Only when the
    track is where it should be in its own file."""
    if own.status != FOUND or len(own.parts) != 1 or abs(own.tempo - 1) > 1e-5 or first.status != FOUND:
        return None
    d = own.parts[0].delay
    m = Map.from_dict(first.to_dict())
    for p in m.parts:
        p.delay += d / m.tempo
    for j in m.joins:
        j.c, j.d = j.c - d, j.d - d
    return m


def measure(ctx, film, dub, added, fps=(None, None), same_lang=False, picture=True, voices=None):
    """film: reference Track of the good film, dub: reference Track of the dub file (its original), added: [Track] that go into the
    film. voices: a file where the voices of the film are kept (captions.keep_voices) for separate subtitles. Returns [{"track": idx,
    "status", "message", "via", "map": {…}}], the picture of the joins included. Tracks whose sound has too little in common with the film are led by
    the pictures of both files."""
    picture = picture and film.path != dub.path          # the picture of one file says nothing about the sound in it
    tmp = temp_folder(ctx, "tf_whole_")
    try:
        todo = {(t.path, t.idx): t for t in [film, dub, *added]}
        ctx.emit("whole.listen")
        with ctx.span(0.0, 0.4):
            ears = dict(zip(todo, hear(ctx, list(todo.values()), tmp)))
        if voices:
            keep_voices(voices, ears[film.path, film.idx].speech)
        ctx.emit("whole.heard", tracks=len(ears), film=round(ears[film.path, film.idx].seconds, 1), dub=round(ears[dub.path, dub.idx].seconds, 1))
        out, first, doubts = [], None, []
        for n, t in enumerate(added):
            lo, hi = 0.4 + 0.2 * n / len(added), 0.4 + 0.2 * (n + 0.8) / len(added)
            same = (t.lang or "und") == (film.lang or "und") != "und"

            def step(x):
                ctx.progress(lo + (hi - lo) * x)
            own = (t.path, t.idx) == (dub.path, dub.idx)
            ctx.emit("whole.find", idx=t.idx, lang=t.lang)
            m = find(ears[film.path, film.idx], ears[t.path, t.idx], fps, same, ctx.check, step)
            status, message = judge(m)
            via = "direct"
            ctx.emit("whole.map", track=t.idx, lang=t.lang, via=via, status=status, message=message, parts=len(m.parts), tempo=m.tempo, clear=m.clear)
            if status != VERIFIED and (message or {}).get("reason") != "unsure" and not own:
                if first is None:
                    first = find(ears[film.path, film.idx], ears[dub.path, dub.idx], fps, (dub.lang or "und") == (film.lang or "und") != "und", ctx.check)
                    ctx.emit("whole.map", track=dub.idx, lang=dub.lang, via="dub_file", status=judge(first)[0], parts=len(first.parts), tempo=first.tempo,
                             clear=first.clear)
                other = _over(find(ears[dub.path, dub.idx], ears[t.path, t.idx], None, False, ctx.check), first)
                if other is not None and judge(other)[0] in (VERIFIED, UNVERIFIED) and (judge(other)[0] == VERIFIED or status == NOT_FOUND):
                    m, via = other, "dub_file"
                    status, message = judge(m)
            doubts.append(0)
            if picture and m.status == FOUND:
                ctx.emit("whole.look", idx=t.idx, lang=t.lang)
                with ctx.span(hi, 0.4 + 0.2 * (n + 1) / len(added)):
                    moved, doubts[n] = look(ctx, film.path, t.path, m, ears[t.path, t.idx].level)
                ctx.emit("whole.picture", track=t.idx, joins=len(m.joins), confirmed=moved, doubt=doubts[n])
                status, message = judge(m)
            out.append({"track": t.idx, "lang": t.lang, "status": status, "message": message, "via": via, "map": plain(m)})
        weak = [n for n, x in enumerate(out) if x["status"] == NOT_FOUND or x["status"] == UNVERIFIED and (x["message"]["reason"] != "unsure" or doubts[n])]
        if picture and weak:
            ctx.emit("whole.see")
            with ctx.span(0.6, 0.95):
                m, boxes = seen.find(ctx, film.path, dub.path, tmp, fps, ears[film.path, film.idx].seconds, ears[dub.path, dub.idx].seconds)
            ctx.emit("whole.seen", status=m.status, tempo=m.tempo, parts=len(m.parts), share=m.share)
            if m.status == FOUND and boxes:
                look(ctx, film.path, dub.path, m, None, boxes)
            for n in weak if m.status == FOUND else []:
                t = added[n]
                new, by, dim = along.lead(ears[film.path, film.idx], ears[t.path, t.idx], m, (t.lang or "und") == (film.lang or "und") != "und", ctx.check)
                status, message = judge(new, SPREAD_SEEN)
                if by != along.SOUND:
                    if message is None or message["reason"] != "little":
                        status, message = UNVERIFIED, {"reason": "picture", "voices": by == along.VOICE}
                elif status == VERIFIED:
                    a, b = max(dim, key=lambda x: x[1] - x[0], default=(0.0, 0.0))             # the longest stretch the sound says nothing about
                    if _silent(new, a, b) > min(HOLE, 0.35 * new.film):
                        status, message = UNVERIFIED, {"reason": "hole", "from": round(max(0.0, a)), "to": round(min(new.film, b))}
                ctx.emit("whole.map", track=t.idx, lang=t.lang, via="picture", led=by, status=status, message=message, parts=len(new.parts), tempo=new.tempo, clear=new.clear)
                if status == VERIFIED or out[n]["status"] == NOT_FOUND or by == along.SOUND:
                    out[n].update(status=status, message=message, via="picture", map=plain(new))
        ctx.progress(1.0)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def plain(m, points=POINTS):
    """A map as data for JSON, rounded; of the curve only the clearest place of every stretch."""
    d = m.to_dict()

    def r(v, n):
        return None if v is None else round(float(v), n)
    step = max(1, math.ceil(sum(len(p["curve"]) for p in d["parts"]) / points))
    for p in d["parts"]:
        p.update(a=r(p["a"], 4), b=r(p["b"], 4), delay=r(p["delay"], 5), quality=r(p["quality"], 1))
        c = p["curve"]
        p["curve"] = [[r(x, 1), r(y, 4), r(q, 1)] for x, y, q in (max(c[i:i + step], key=lambda v: v[2]) for i in range(0, len(c), step))]
    for j in d["joins"]:
        j.update({k: r(j[k], 4) for k in ("a", "b", "c", "d", "early", "late", "loud")})
    d["tempo"], d["film"], d["dub"] = float(d["tempo"]), r(d["film"], 3), r(d["dub"], 3)
    d["tried"] = [[float(a), r(b, 3), r(c, 1)] for a, b, c in d["tried"]]
    return d


def constant(tempo, delay, duration, duration_dub, curve=()):
    """An ordinary sync as a map with one part. duration_dub: s of the track itself."""
    a, b = max(0.0, delay), min(duration, delay + duration_dub / tempo)
    return Map(status=FOUND, tempo=tempo, parts=[Part(a, max(a, b), delay, curve=[list(c) for c in curve])], film=duration, dub=duration_dub)


def edited(m, rows, tempo=None):
    """A map changed by a person: rows = [{"a", "b", "delay"}] in s. What was measured stays with the parts it belongs to. ValueError
    with a code when such a film cannot be made: order, overlap (the dub would have to go back), outside, empty."""
    if not rows:
        raise ValueError("empty")
    new = Map(status=FOUND, tempo=float(tempo or m.tempo), film=m.film, dub=m.dub, share=m.share, clear=m.clear, speech=m.speech)
    for x in rows:
        a, b, delay = (float(x[k]) for k in ("a", "b", "delay"))
        if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(delay)) or a < -0.001 or b > m.film + 0.5:
            raise ValueError("outside")
        if b - a < 0.02:
            raise ValueError("empty")
        if (a - delay) * new.tempo < -0.05 or (b - delay) * new.tempo > m.dub + 0.5:
            raise ValueError("outside")
        if new.parts:
            p = new.parts[-1]
            if a < p.b - 0.001:
                raise ValueError("order")
            back = (p.b - p.delay) - (a - delay)     # the dub does not go back: a later part begins as much later
            if back > SHIFT or b - a - back < 0.02:
                raise ValueError("overlap")
            a += max(0.0, back)
        curve = [[t, y + p.delay - delay, q] for p in m.parts for t, y, q in p.curve if a <= t < b and abs(p.delay - delay) < 1.0] if abs(new.tempo - m.tempo) < 1e-9 else []
        new.parts.append(Part(a, b, delay, curve=curve, points=len(curve), clear=sum(c[2] >= CLEAR for c in curve)))
    for p, q in zip(new.parts, new.parts[1:]):
        new.joins.append(Join(p.b, q.a, (p.b - p.delay) * new.tempo, (q.a - q.delay) * new.tempo, p.b, p.b, 0.0, "user"))
    return new


def places_of(m, count=PLACES, window=PLACE, least=1):
    """Places of the film to be measured: [(middle s, number of the part)] – in every part that is long enough, the clearest first."""
    total = sum(p.b - p.a for p in m.parts) or 1.0
    out = []
    for n, p in enumerate(m.parts):
        room = p.b - p.a - window
        if room < 0.5:
            continue
        k = max(least, int(round(count * (p.b - p.a) / total)))
        for i in range(k):
            a, b = p.a + window / 2 + room * i / k, p.a + window / 2 + room * (i + 1) / k
            near = [c for c in p.curve if a <= c[0] <= b and c[2] >= CLEAR]
            out.append((max(near, key=lambda c: c[2])[0] if near else (a + b) / 2, n))
    return out


def check(ctx, film, dub, m, same_lang=False, window=PLACE, count=PLACES, off=OFF, least=1):
    """Measures a map again at single places: [{"part", "t", "offset", "psr", "counted"}] and for every part whether it is where it should
    be: [{"part", "ok" (None = nothing could be measured there), "places", "fits", "offset"}]."""
    found, parts = [], []
    todo = places_of(m, count, window, least)
    for k, (t, n) in enumerate(todo, 1):
        ctx.check()
        p = measure_anchor(ctx, film, dub, Model(m.tempo, m.parts[n].delay), t - window / 2, window, same_lang=same_lang)
        found.append({"part": n, "t": round(t, 1), "offset": None if p.offset is None else round(p.offset, 4), "psr": round(p.psr or 0.0, 1), "counted": bool(p.counted)})
        ctx.progress(k / len(todo))
    for n in range(len(m.parts)):
        own = [x for x in found if x["part"] == n and x["counted"]]
        fits = [x for x in own if abs(x["offset"]) <= off]
        parts.append({"part": n, "places": len(own), "fits": len(fits), "ok": None if not own else len(fits) >= 0.75 * len(own),
                      "offset": round(float(sorted(x["offset"] for x in own)[len(own) // 2]), 4) if own else None})
    return found, parts


def track(path, t):
    return Track(path, t["idx"], int(t.get("channels") or 0), t.get("lang_raw") or "und")


__all__ = ["check", "constant", "edited", "holes", "judge", "measure", "places_of", "plain", "track", "unsure", "NOT_FOUND", "UNVERIFIED", "VERIFIED"]
