"""DTS cores – the control track (CLAUDE.md 8.6): information for the confirmation when the separate core has the same
sound as the core inside DTS-HD, but at another time.

The proof knows exactly how the two tracks differ – the shift per part of the film, from the frames themselves. The only
proposal is to remove the separate core: DTS-HD keeps playing as before and a player without DTS-HD gets the core from
inside DTS-HD, at the same time as DTS-HD. It always needs a confirmation (window: a button at the file; command line:
--accept-shifted), also without a control track.

The control track is another track of the same language in the file (AC-3, E-AC-3, TrueHD …). DTS-HD and the core are
measured against it at the same places (anchors of the measurement – the waveform without the centre channel, refined
to a fraction of a millisecond). It decides nothing: nobody knows where it came from – an AC-3 made from the core or
from DTS-HD only repeats the timing of its source. That is why DTS-HD is never shifted after it. Findings:
  - agrees_hd    it plays with DTS-HD, not with the core;
  - agrees_core  it plays with the core, not with DTS-HD → a warning: either it was made from the same older sound as the
                 core, or DTS-HD is out of sync with the picture – check the film;
  - otherwise    no_track, few_points, unreliable (the places do not repeat the shift known from the proof), unclear.
A control track may have a constant offset of its own (the 256 samples of an AC-3 encoder = 5.3 ms): where the core and
DTS-HD agree (the part of the film before a missing frame), the offset is measured and taken off; where they never
agree, up to CONTROL_BIAS_MAX of it is tolerated.

numpy and the measurement are loaded only when they are used: gap.py takes the comparison of packets from this package and
has to work without numpy."""
import time
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median

from ..probe import normalize_lang
from .model import (CONTROL_BIAS_MAX, CONTROL_GAP, CONTROL_MIN_POINTS, CONTROL_MIN_SHARE, CONTROL_POINTS, CONTROL_TOL,
                    CONTROL_WINDOW, PTS_TOL)

SHIFTED = ("core_shifted", "core_segments")     # verdicts of the proof that lead to the proposal


def choose_control(streams, pair, pairs=()):
    """The control track for a pair: an audio track of the same language that is not DTS-HD or a separate core of any pair,
    not a commentary, audio description or isolated score (flag or title). Preferred: 3 and more channels (the
    measurement leaves the centre with the dialogue out), a track that is not DTS (another encoder), more channels, the
    lower index. Returns the ffprobe stream or None."""
    from ..roles import RE_AD, RE_COMMENT, RE_SCORE
    lang = pair.hd.lang
    if not lang or lang == "und":
        return None
    used = {pair.hd.idx, pair.core.idx}
    for p in pairs:
        used |= {p.hd.idx, p.core.idx}
    cands = []
    for s in streams:
        if s.get("codec_type") != "audio" or s.get("index") in used:
            continue
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        if normalize_lang(tags.get("language", "und")) != lang:
            continue
        disp = s.get("disposition") or {}
        if disp.get("comment") or disp.get("visual_impaired"):
            continue
        title = tags.get("title", "") or ""
        if RE_COMMENT.search(title) or RE_AD.search(title) or RE_SCORE.search(title):
            continue
        ch = int(s.get("channels") or 0)
        cands.append(((0 if ch >= 3 else 1), (1 if s.get("codec_name") == "dts" else 0), -ch, s["index"], s))
    return sorted(cands, key=lambda c: c[:4])[0][-1] if cands else None


def expected_at(segments, t, window):
    """Shift of the core against DTS-HD (ms) for a place [t, t + window], or None when the window touches the border of
    two segments (a part of the window has another shift) or there are no segments. The first and the last segment
    reach to the start and the end of the film (silence at the edges has no unique frames)."""
    if not segments:
        return None
    segs = sorted(segments, key=lambda g: g["start"])
    for k, g in enumerate(segs):
        lo = -1e9 if k == 0 else segs[k - 1]["end"]
        hi = 1e9 if k == len(segs) - 1 else segs[k + 1]["start"]
        a = -1e9 if k == 0 else g["start"]
        b = 1e9 if k == len(segs) - 1 else g["end"]
        if t >= a and t + window <= b:
            return g["shift_ms"]
        if lo < t < a or b < t + window < hi:
            return None
    return None


def measure_places(ctx, path, duration, control_idx, hd_idx, core_idx, points=CONTROL_POINTS, window=CONTROL_WINDOW,
                   span=(0.03, 0.97)):
    """DTS-HD and the core against the control track at `points` places. hd_ms / core_ms = how much later the track plays
    than the control track (ms; None = no clear place), *_psr = quality, *_method = the measured signal ("…+wave" = refined
    on the waveform)."""
    import numpy as np

    from ..measure import Model, Track, measure_anchor
    w, h, c = Track(path, control_idx), Track(path, hd_idx), Track(path, core_idx)
    jobs = []
    for p in np.linspace(span[0], span[1], points):
        t = duration * float(p)
        if t + window <= duration:
            jobs.append((float(p), t))

    def lag(pt):
        # xcorr: offset = how much later the content of the control track is → the track is later by −offset
        return None if pt.offset is None or not pt.counted else round(-pt.offset * 1000.0, 2)

    def one(job):
        p, t = job
        a = measure_anchor(ctx, w, h, Model(), t, window, pct=p, same_lang=True)
        b = measure_anchor(ctx, w, c, Model(), t, window, pct=p, same_lang=True)
        return {"pct": round(p, 4), "t": round(t, 3), "hd_ms": lag(a), "core_ms": lag(b),
                "hd_psr": a.psr, "core_psr": b.psr, "hd_method": a.method, "core_method": b.method}

    workers = max(1, min(len(jobs), ctx.workers or 4))
    if workers == 1:
        return [one(j) for j in jobs]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(one, jobs))


def _median(xs):
    return float(median(xs)) if xs else None


def find(places, segments, tol=CONTROL_TOL, min_points=CONTROL_MIN_POINTS, min_share=CONTROL_MIN_SHARE,
         bias_max=CONTROL_BIAS_MAX, gap=CONTROL_GAP, window=CONTROL_WINDOW):
    """With which track the control track plays, from the measured places (hd_ms, core_ms, t) and the segments of the
    proof. Returns {finding, bias_ms, bias_known, hd_ms, core_ms, measured, agree}; findings see the module."""
    tol_ms, gap_ms = tol * 1000.0, gap * 1000.0
    out = {"finding": None, "bias_ms": None, "bias_known": False, "hd_ms": None, "core_ms": None, "measured": 0, "agree": 0}
    for pl in places:
        pl["expected_ms"] = expected_at(segments, pl["t"], window)
    both = [pl for pl in places if pl.get("hd_ms") is not None and pl.get("core_ms") is not None
            and pl.get("expected_ms") is not None]
    out["measured"] = len(both)
    if len(both) < min_points:
        out["finding"] = "few_points"
        return out
    agree = [pl for pl in both if abs((pl["core_ms"] - pl["hd_ms"]) - pl["expected_ms"]) <= tol_ms]
    out["agree"] = len(agree)
    if len(agree) < max(min_points, int(ceil(min_share * len(both)))):
        out["finding"] = "unreliable"
        return out
    common = [pl for pl in agree if abs(pl["expected_ms"]) <= PTS_TOL * 1000.0]
    if len(common) >= 2:
        bias, near = _median([(pl["hd_ms"] + pl["core_ms"]) / 2.0 for pl in common]), tol_ms
        out["bias_known"] = True
    else:
        bias, near = 0.0, bias_max * 1000.0
    eh = [pl["hd_ms"] - bias for pl in agree]
    ec = [pl["core_ms"] - bias for pl in agree]
    mh, mc = _median(eh), _median(ec)
    out.update(bias_ms=round(bias, 2), hd_ms=round(mh, 2), core_ms=round(mc, 2))
    differs = [i for i, pl in enumerate(agree) if abs(pl["expected_ms"]) > PTS_TOL * 1000.0]

    def sits(e, med):
        steady = sum(1 for x in e if abs(x - med) <= tol_ms) >= int(ceil(min_share * len(e)))
        return steady and abs(med) <= near

    def far(e, med_other):
        m = _median([abs(e[i]) for i in differs])
        return m is not None and m >= abs(med_other) + gap_ms

    hd_ok, core_ok = sits(eh, mh), sits(ec, mc)
    if hd_ok and not core_ok and far(ec, mh):
        out["finding"] = "agrees_hd"
    elif core_ok and not hd_ok and far(eh, mc):
        out["finding"] = "agrees_core"
    else:
        out["finding"] = "unclear"
    return out


def assess(ctx, path, streams, duration, pair, cmpr, pairs=(), points=CONTROL_POINTS, window=CONTROL_WINDOW):
    """The control track for one pair whose core is shifted (verdict core_shifted or core_segments). Returns a dict for
    MergeResult.control: hd, core, lang, track (index or None), codec, channels, finding, bias_ms, bias_known, hd_ms,
    core_ms, measured, agree, places, seconds."""
    t0 = time.time()
    res = {"hd": pair.hd.idx, "core": pair.core.idx, "lang": pair.hd.lang, "track": None, "codec": None, "channels": None,
           "finding": "no_track", "places": [], "seconds": 0.0}
    w = choose_control(streams, pair, pairs)
    if w is None:
        return res
    res.update(track=w["index"], codec=w.get("codec_name"), channels=int(w.get("channels") or 0))
    ctx.emit("dts.control.start", path=path, hd=pair.hd.idx, core=pair.core.idx, track=w["index"])
    places = measure_places(ctx, path, duration, w["index"], pair.hd.idx, pair.core.idx, points=points, window=window)
    res.update(find(places, cmpr.get("segments") or [], window=window))
    res["places"] = places
    res["seconds"] = round(time.time() - t0, 1)
    ctx.emit("dts.control.done", path=path, hd=pair.hd.idx, core=pair.core.idx, finding=res["finding"])
    return res


def plays_first(streams, idx):
    """Is the track what a player starts with: the first audio track with the default flag, else the first one?"""
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    default = [s for s in audio if (s.get("disposition") or {}).get("default")]
    first = (default or audio)[:1]
    return bool(first) and first[0].get("index") == idx


def proposal_of(streams, pair, cmpr, control):
    """The proposal for a pair with a shifted core – always the removal of the separate core – or None for another
    verdict. plays_core: the core is what players start with now, so the removal changes the timing heard."""
    if cmpr.get("verdict") not in SHIFTED:
        return None
    return {"action": "remove_core", "hd": pair.hd.idx, "core": pair.core.idx, "lang": pair.hd.lang,
            "shift_ms": cmpr.get("shift_ms"), "segments": cmpr.get("segments") or [], "not_found": cmpr.get("not_found") or 0,
            "plays_core": plays_first(streams, pair.core.idx),
            "track": (control or {}).get("track"), "finding": (control or {}).get("finding")}


def accepted(prop, accept):
    """Is the proposal confirmed? accept: True = every proposal (command line --accept-shifted), a list = only these
    proposals (the window): the same tracks, the same shift and the same finding as the user saw."""
    if accept is True:
        return True

    def key(p):
        return (p.get("action"), p.get("hd"), p.get("core"), p.get("shift_ms"), p.get("not_found"), p.get("finding"),
                p.get("plays_core"), [(g["start"], g["shift_ms"]) for g in p.get("segments") or []])

    return any(key(a) == key(prop) for a in accept or [])
