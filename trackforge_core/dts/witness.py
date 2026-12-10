"""DTS cores – the witness (0.35.0-dev.3, CLAUDE.md 8.6): which of the two tracks is out of sync when the separate core
has the same sound as the core inside DTS-HD, but at another time.

The proof knows exactly how the two tracks differ – the shift per part of the film, from the frames themselves. It does
not know which of them is right. Another track of the same language in the file (AC-3, E-AC-3, TrueHD …) is the
witness: DTS-HD and the core are measured against it at the same places (anchors of the measurement – the waveform
without the centre channel, refined to a fraction of a millisecond).
  - DTS-HD agrees with the witness, the core does not → proposal: remove the core. Nothing moves; a player without
    DTS-HD plays the core from inside DTS-HD, at the right time.
  - the core agrees, DTS-HD does not, and the shift is the same over the whole film → proposal: shift DTS-HD
    (mkvmerge --sync, no re-encoding) and remove the core, which is then an exact copy.
  - otherwise (no witness, the witness agrees with neither or with both, too few clear places, DTS-HD shifted only in
    a part of the film) → nothing changes.
The measurement must repeat at its places the shift known from the proof (a self-check), else it is not trusted.
A witness may have a constant offset of its own (the 256 samples of an AC-3 encoder = 5.3 ms): where the core and
DTS-HD agree (the part of the film before a missing frame), the offset is measured and taken off; where they never
agree, up to WITNESS_BIAS_MAX of it is tolerated.
Every proposal needs a confirmation (window: a button at the file; batch: "waiting for a confirmation"; command line
--accept-witness)."""
import time
from concurrent.futures import ThreadPoolExecutor
from math import ceil

import numpy as np

from ..measure import Model, Track, measure_anchor
from ..probe import normalize_lang
from ..roles import RE_AD, RE_COMMENT, RE_SCORE
from .model import (EDGE_MAX, PTS_TOL, WITNESS_BIAS_MAX, WITNESS_GAP, WITNESS_MIN_POINTS, WITNESS_MIN_SHARE,
                    WITNESS_POINTS, WITNESS_TOL, WITNESS_WINDOW)
from .proof import compare_core

LOSSY_FIRST = ("ac3", "eac3", "truehd", "mlp", "flac", "aac", "opus", "mp3", "vorbis")


def choose_witness(streams, pair, pairs=()):
    """The witness for a pair: an audio track of the same language that is not DTS-HD or a separate core of any pair,
    not a commentary, audio description or isolated score (flag or title). Preferred: 3 and more channels (the
    measurement leaves the centre with the dialogue out), a track that is not DTS (another encoder = an independent
    witness), more channels, the lower index. Returns the ffprobe stream or None."""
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


def measure_places(ctx, path, duration, witness_idx, hd_idx, core_idx, points=WITNESS_POINTS, window=WITNESS_WINDOW,
                   span=(0.03, 0.97)):
    """DTS-HD and the core against the witness at `points` places. hd_ms / core_ms = how much later the track plays
    than the witness (ms; None = no clear place), *_psr = quality, *_method = the measured signal ("…+wave" = refined
    on the waveform)."""
    w, h, c = Track(path, witness_idx), Track(path, hd_idx), Track(path, core_idx)
    jobs = []
    for p in np.linspace(span[0], span[1], points):
        t = duration * float(p)
        if t + window <= duration:
            jobs.append((float(p), t))

    def lag(pt):
        # xcorr: offset = how much later the content of the witness is → the track is later by −offset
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
    return float(np.median(xs)) if xs else None


def decide(places, segments, tol=WITNESS_TOL, min_points=WITNESS_MIN_POINTS, min_share=WITNESS_MIN_SHARE,
           bias_max=WITNESS_BIAS_MAX, gap=WITNESS_GAP, window=WITNESS_WINDOW):
    """Which track is out of sync, from the measured places (hd_ms, core_ms, t) and the segments of the proof.
    Returns {decision: remove_core | shift_hd | None, reason, sync_ms, bias_ms, hd_ms, core_ms, measured, agree}.
    reason when nothing is proposed: witness_few_points (fewer than min_points places clear on both tracks),
    witness_unreliable (the places do not repeat the shift of the proof), witness_unclear (the witness agrees with
    neither or with both), hd_segments (the core agrees, but DTS-HD is shifted only in a part of the film)."""
    tol_ms, gap_ms = tol * 1000.0, gap * 1000.0
    out = {"decision": None, "reason": None, "sync_ms": None, "bias_ms": None, "bias_known": False, "hd_ms": None,
           "core_ms": None, "measured": 0, "agree": 0}
    for pl in places:
        pl["expected_ms"] = expected_at(segments, pl["t"], window)
    both = [pl for pl in places if pl.get("hd_ms") is not None and pl.get("core_ms") is not None
            and pl.get("expected_ms") is not None]
    out["measured"] = len(both)
    if len(both) < min_points:
        out["reason"] = "witness_few_points"
        return out
    agree = [pl for pl in both if abs((pl["core_ms"] - pl["hd_ms"]) - pl["expected_ms"]) <= tol_ms]
    out["agree"] = len(agree)
    if len(agree) < max(min_points, int(ceil(min_share * len(both)))):
        out["reason"] = "witness_unreliable"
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

    def sits(e, med):
        steady = sum(1 for x in e if abs(x - med) <= tol_ms) >= int(ceil(min_share * len(e)))
        return steady and abs(med) <= near

    hd_ok, core_ok = sits(eh, mh), sits(ec, mc)
    differs = [i for i, pl in enumerate(agree) if abs(pl["expected_ms"]) > PTS_TOL * 1000.0]
    if hd_ok and not core_ok:
        far = _median([abs(ec[i]) for i in differs])
        if far is not None and far >= abs(mh) + gap_ms:
            out["decision"] = "remove_core"
        else:
            out["reason"] = "witness_unclear"
    elif core_ok and not hd_ok:
        far = _median([abs(eh[i]) for i in differs])
        if len(segments) != 1:
            out["reason"] = "hd_segments"
        elif far is not None and far >= abs(mc) + gap_ms:
            out["decision"] = "shift_hd"
            out["sync_ms"] = int(round(segments[0]["shift_ms"]))
        else:
            out["reason"] = "witness_unclear"
    else:
        out["reason"] = "witness_unclear"
    return out


def assess(ctx, path, streams, duration, pair, cmpr, hd_core=None, core=None, pairs=(), points=WITNESS_POINTS,
           window=WITNESS_WINDOW):
    """The witness for one pair that did not pass the proof (verdict core_shifted or core_segments). hd_core / core =
    frame hashes of the proof (for shift_hd: after the shift the core must be an exact copy again).
    Returns a dict for MergeResult.witness: hd, core, lang, witness (index or None), witness_codec, witness_channels,
    decision, reason, sync_ms, drop_ms (DTS-HD before the start that a negative shift cuts off), bias_ms, hd_ms,
    core_ms, measured, agree, places, seconds."""
    t0 = time.time()
    res = {"hd": pair.hd.idx, "core": pair.core.idx, "lang": pair.hd.lang, "witness": None, "witness_codec": None,
           "witness_channels": None, "decision": None, "reason": None, "sync_ms": None, "drop_ms": 0, "places": []}
    segs = cmpr.get("segments") or []
    if cmpr.get("verdict") not in ("core_shifted", "core_segments") or not segs:
        res["reason"] = "not_shifted"
        return res
    w = choose_witness(streams, pair, pairs)
    if w is None:
        res["reason"] = "no_witness"
        return res
    res.update(witness=w["index"], witness_codec=w.get("codec_name"), witness_channels=int(w.get("channels") or 0))
    ctx.emit("dts.witness.start", path=path, hd=pair.hd.idx, core=pair.core.idx, witness=w["index"])
    places = measure_places(ctx, path, duration, w["index"], pair.hd.idx, pair.core.idx, points=points, window=window)
    d = decide(places, segs, window=window)
    res.update({k: d[k] for k in ("decision", "reason", "sync_ms", "bias_ms", "bias_known", "hd_ms", "core_ms",
                                  "measured", "agree")})
    res["places"] = places
    if d["decision"] == "shift_hd":
        if hd_core is None or core is None:
            res.update(decision=None, reason="shift_unproven")
        else:
            moved = [(t + d["sync_ms"] / 1000.0, sz, h) for t, sz, h in hd_core]
            if not compare_core(moved, core, edge_max=EDGE_MAX)["ok"]:
                res.update(decision=None, reason="shift_unproven")
            elif d["sync_ms"] < 0 and hd_core:
                res["drop_ms"] = int(round(max(0.0, -d["sync_ms"] - hd_core[0][0] * 1000.0)))
    res["seconds"] = round(time.time() - t0, 1)
    ctx.emit("dts.witness.done", path=path, hd=pair.hd.idx, core=pair.core.idx, decision=res["decision"],
             reason=res["reason"], sync_ms=res["sync_ms"])
    return res


def proposal_of(w):
    """The proposal of a witness result (for MergeResult.proposals and the confirmation), or None."""
    if not w or not w.get("decision"):
        return None
    p = {"hd": w["hd"], "core": w["core"], "lang": w.get("lang"), "action": w["decision"], "witness": w["witness"]}
    if w["decision"] == "shift_hd":
        p["sync_ms"] = w["sync_ms"]
        p["drop_ms"] = w.get("drop_ms", 0)
    return p


def accepted(prop, accept):
    """Is the proposal confirmed? accept: True = every proposal (command line --accept-witness), a list = only these
    proposals (the window: what the user confirmed must be what the new measurement proposes again)."""
    if accept is True:
        return True
    if not accept:
        return False
    return any(a.get("hd") == prop["hd"] and a.get("core") == prop["core"] and a.get("action") == prop["action"]
               and a.get("sync_ms") == prop.get("sync_ms") for a in accept)
