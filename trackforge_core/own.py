"""Does the dub of a finished film fit it? (0.36.0-dev.4, alpha)

A dub is compared with the original that lies next to it in the same file: music, effects and laughter are in both. First at single
places, so that little is read from the disk. Only when they do not agree, or say too little, both tracks are read from the beginning to
the end (parts.py), and then it is known what is wrong: the whole dub is early or late, it runs at another speed, or it jumps somewhere.

The original is taken for right – whether it fits the picture nobody can hear. The film is only read; repair() writes a new one.
"""
import os
import shutil
from dataclasses import replace

from . import dub, finish, parts, plan, tags, upkeep
from .added import FITS as SEEN_FITS
from .added import OFFSET as SEEN_OFFSET
from .added import clear_places, shape
from .measure import Model, Signal, Track
from .mux import temp_folder
from .probe import get_duration, mkvmerge_info, probe_tracks
from .verify import RULE_ADDED, Check, verify

FITS, MOVED, SPEED, PARTS, UNKNOWN = "fits", "moved", "speed", "parts", "unknown"
OFF = (MOVED, SPEED, PARTS)
LIMIT = 0.120                                # s: a dub this far from its place is a mistake
# the only evidence, so it has to be heard in the whole film: a few places first, they are enough when all of them say the same
QUICK = replace(RULE_ADDED, name="anchors_own", points=10, min_points=6, min_thirds=3, min_share=0.85, long_window=None)
RULE = replace(RULE_ADDED, name="anchors_own", points=30, min_points=6, min_thirds=3)
SHORT = 10.0                                 # s: a shorter part does not say how far the dub is off
ALL = "*"


def original_of(ctx, path, tracks):
    """Index of the audio track that is labelled as the original (the flag of Matroska), None = no or more than one."""
    flag = {t["id"] for t in mkvmerge_info(ctx, path).get("tracks", []) if t.get("type") == "audio" and t.get("properties", {}).get("flag_original")}
    got = [t["idx"] for t in tracks.get("audio", []) if t["mkv_id"] in flag and not t.get("is_comm") and not t.get("is_ad")]
    return got[0] if len(got) == 1 else None


def choose(tracks, langs=(ALL,), original=None):
    """(the original, [dubs]) of probe.probe_tracks. langs: languages of dubs, "*" = every language but the one of the original.
    original: index of the track labelled so. The original is None when the film has nothing the dubs could be compared with."""
    sound = [t for t in tracks.get("audio", []) if not t.get("is_comm") and not t.get("is_ad")]
    every = ALL in langs or not langs
    ref = next((t for t in sound if t["idx"] == original), None)
    if ref is None:
        others = [t for t in sound if every or t["lang_raw"] not in langs]
        if not others:
            return None, [t for t in sound if t["lang_raw"] in langs]
        first = next((t for t in others if t.get("is_default")), None) if every else None
        ref = first or max(others, key=lambda t: (int(t.get("channels") or 0) >= 6, -others.index(t)))
    return ref, [t for t in sound if t["lang_raw"] != ref["lang_raw"] and (every or t["lang_raw"] in langs)]


def off_places(m):
    """How far from its place the dub is in every part of a map: [(from, to in s of the film, s at the beginning, s at the end)]. + = the
    dub plays too early."""
    out = []
    for p in m["parts"]:
        a, b = ((t - p["delay"]) * m["tempo"] for t in (p["a"], p["b"]))      # where it plays now
        out.append((p["a"], p["b"], p["a"] - a, p["b"] - b))
    return out


def worst(m):
    """The most a part of the dub is off (s)"""
    rows = off_places(m)
    long = [r for r in rows if r[1] - r[0] >= SHORT] or rows
    return max((max(abs(a), abs(b)) for _f, _t, a, b in long), default=0.0)


def _result(t, status, via, m=None, **more):
    return {"track": t["idx"], "lang": t["lang_raw"], "codec": t["codec"], "channels": t["channels"], "title": t["title_raw"], "status": status, "via": via, "sure": True,
            "worst_ms": 0, "message": None, "map": m, "places": [], **more}


def _kind(m, limit):
    off = worst(m)
    if off <= limit:
        return FITS
    return PARTS if len(m["parts"]) > 1 else SPEED if abs(m["tempo"] - 1) > 2e-5 else MOVED


def _places(ctx, good, bad, dur, rule):
    return verify(ctx, Model(1.0, 0.0), [Check(role="own", good=good, bad=bad, signal=Signal(mix="auto", feature="anchor"), rule=rule, same_lang=False)], dur, dur,
                  label="own").checks[0]


def check(ctx, path, langs=(ALL,), limit=LIMIT, whole=True, original=None):
    """Measures every dub of a film. original: index of the track the dubs are compared with (None = the one that is labelled so, or the
    best one of another language). Returns {"ref": index of the original or None, "lang": its language, "tracks": [{"track", "lang", "codec",
    "channels", "title", "status", "via", "sure", "worst_ms", "message", "map", "places"}]}.
      status  fits | moved (the whole dub by one offset) | speed | parts (it jumps) | unknown (nothing clear was heard)
      sure    False = a person should look at it first
      map     how the dub lies in the film (align.Map), None when it fits
    whole False: only single places; what they do not see stays unknown."""
    tracks, dur = probe_tracks(ctx, path, estimate=False), get_duration(ctx, path)
    ref, dubs = choose(tracks, langs, original_of(ctx, path, tracks) if original is None else original)
    out = {"ref": ref["idx"] if ref else None, "lang": ref["lang_raw"] if ref else "", "tracks": []}
    if not ref or not dubs:
        return out
    good = Track(path, ref["idx"], int(ref["channels"] or 0), ref["lang_raw"])
    for n, t in enumerate(dubs):
        bad = Track(path, t["idx"], int(t["channels"] or 0), t["lang_raw"])
        with ctx.span((n + 0.0) / len(dubs), (n + 0.1) / len(dubs)):
            c = _places(ctx, good, bad, dur, QUICK)
        if shape(c) not in (SEEN_FITS, SEEN_OFFSET):
            with ctx.span((n + 0.1) / len(dubs), (n + 0.3) / len(dubs)):
                c = _places(ctx, good, bad, dur, RULE)
        said, places = shape(c), [[round(p.t_good + p.window / 2, 1), round(p.offset, 4), round(p.psr or 0, 1)] for p in clear_places(c)]
        r = None
        if said in (SEEN_FITS, SEEN_OFFSET):
            m = parts.plain(parts.constant(1.0, c.median, dur, dur))
            r = _result(t, _kind(m, limit), "places", m, worst_ms=round(abs(c.median) * 1000), places=places)
        elif whole:
            with ctx.span((n + 0.3) / len(dubs), (n + 1.0) / len(dubs)):
                got = parts.measure(ctx, good, bad, [bad], picture=False)[0]           # both are in one file, so the picture says nothing
            if got["status"] != parts.NOT_FOUND:
                m = got["map"]
                r = _result(t, _kind(m, limit), "whole", m, sure=got["status"] == parts.VERIFIED, worst_ms=round(worst(m) * 1000), message=got["message"], places=places)
        r = r or _result(t, UNKNOWN, "whole" if whole else "places", places=places)
        if r["status"] == FITS:
            r["map"] = None
        out["tracks"].append(r)
        ctx.emit("own.result", **{k: r[k] for k in ("track", "lang", "status", "via", "sure", "worst_ms")})
        ctx.progress((n + 1) / len(dubs))
    return out


def as_it_is(tracks, moved):
    """Plan entries of the whole film in its own order and with its own names and flags; the dubs in moved (indexes) are taken from the
    "second" film, which is the same file."""
    out = []
    for kind in ("audio", "subs"):
        for t in tracks[kind]:
            src = plan.DUB if kind == "audio" and t["idx"] in moved else plan.GOOD
            out.append({"key": plan.key_of(src, kind, t), "src": src, "kind": kind, "t": t, "include": True, "name": t.get("title_raw") or "", "default": bool(t.get("is_default")),
                        "forced": kind == "subs" and bool(t.get("forced")), "comment": bool(t.get("is_comm")), "vi": kind == "audio" and bool(t.get("is_ad")),
                        "hi": bool(t.get("is_sdh")), "role": None})
    return out


def repair(ctx, path, out, only, ref=None, langs=(ALL,), fill="original", captions=True):
    """Writes the film with the dubs `only` (indexes of its tracks) in place into out; everything else stays packet by packet as it was.
    They are measured here once more, the way a dub from another film is: a dub in AC-3 or E-AC-3 that floats or jumps is mended without an
    encoding. ref: index of the original. Returns {"status": fixed | nothing | refused, "reason", "detail", "tracks": [index], "made": what
    dub.make says}. refused = it could not be confirmed, or the result is not what it should be; out must not be used then."""
    pair = dub.Pair.read(ctx, path, path)
    ref = ref if ref is not None else (choose(pair.tracks_good, langs, original_of(ctx, path, pair.tracks_good))[0] or {}).get("idx")
    have = {t["idx"] for t in pair.tracks_good["audio"]}
    pick = [i for i in only if i in have and i != ref]
    res = {"status": "nothing", "reason": "", "detail": "", "tracks": pick, "made": None, "state": None, "fixed": []}
    if not pick or ref is None:
        return res
    tmp = temp_folder(ctx, "tf_own_")
    try:
        with ctx.span(0.0, 0.3):
            state = dub.measure(ctx, pair, (ref, ref), pick, folder=os.path.join(tmp, "repaired"), points=5)
        res["state"] = {k: state.get(k) for k in ("status", "tempo", "delay_ms", "parts", "method", "message")}
        if state["status"] != "verified":
            return {**res, "status": "refused", "reason": "own_unsure"}
        with ctx.span(0.3, 0.75):
            made = dub.make(ctx, pair, out, as_it_is(pair.tracks_good, set(pick)), state, finish.Finish(), fill=fill, captions=captions, trim=False, untouched=True)
        res["made"], res["fixed"] = made, _fixed(state, made, pick, pair)
        if made["finish"]["problem"]:
            return {**res, "status": "refused", "reason": "check:" + made["finish"]["problem"], "detail": made["finish"]["detail"]}
        ctx.emit("upkeep.check", path=path)
        with ctx.span(0.75, 1.0):
            pictures = sum(1 for t in mkvmerge_info(ctx, path).get("tracks", []) if t.get("type") == "video") - len(pair.tracks_good.get("mkv_v") or [0])
            joined = made["captions"]["status"] == "joined"      # the forced captions of the film have more lines now
            wrong = upkeep.compare(ctx, path, out, gone=pick, lost_subs=1 if joined else 0, pictures=max(0, pictures))
        if wrong:
            return {**res, "status": "refused", "reason": "check:packets", "detail": wrong}
        return {**res, "status": "fixed"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fixed(state, made, pick, pair):
    """How every dub was put in place: {"track", "lang", "how": delay | frames (silence put in, frames left out) | parts, …}"""
    out, composed, seen = [], {x["track"]: x for x in made["made"]}, {a["track"]: a for a in state.get("added") or []}
    for t in pair.tracks_good["audio"]:
        i = t["idx"]
        if i not in pick:
            continue
        a, row = seen.get(i) or {}, {"track": i, "lang": t["lang_raw"]}
        if i in composed:
            row.update(how="parts", made=composed[i])
        elif a.get("repaired"):
            row.update(how="frames", edits=len(a.get("edits") or []) or 1)
        else:
            row.update(how="delay", ms=int(round((a.get("extra") or 0.0) * 1000)) + state["delay_ms"])
        out.append(row)
    return out


def said_before(ctx, path):
    """What the tags of a film say about its dub: "verified" | "manual" | "" (docs/tags.md)."""
    v = dict(tags.flat(tags.read(ctx, path))).get("AUDIO_SYNC_CHECK", "").lower()
    return v if v in (tags.VERIFIED, tags.MANUAL) else ""


__all__ = ["ALL", "FITS", "LIMIT", "MOVED", "OFF", "PARTS", "SPEED", "UNKNOWN", "as_it_is", "check", "choose", "off_places", "original_of", "repair", "said_before", "worst"]
