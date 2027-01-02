"""Finding tempo and delay of a dub against the good file and deciding whether the result may be used.

The flow of the desktop app since 0.1.0-dev.1 (analyze_and_mux_pair up to the decision):
  start    – (only with SolveOptions.start, since 0.36.0-dev.9) a few short pieces say where the dub is (start.py); when that holds over
             the whole film, nothing else has to be read,
  phase 0  – when the length ratio points to another frame rate (and the videos do not have the same one), standard
             conversions are tested with the dub stretched beforehand and verified over the whole film; a conversion
             found but not confirmed stays the suggestion when the radar does not verify anything either (8.5 point 4),
  phase 1  – the original radar (fixed / linear offset, detection of a different cut), rescue scan,
             tempo candidates (only 1:1 when both files have the same frame rate; when nothing is verified, 1:1 wins –
             8.5 point 7), refinement with two anchors, verification of every candidate,
  checks   – since 0.35.0-dev.3 verification by anchors (verify.RULE_ANCHORS) refines the delay, and the tracks added
             from the dub file are checked against the good file too (8.5 point 3); since 0.35.0-dev.9 also when the good
             file has another mix of the original (added.py), and the picture decides when the reference tracks of the two
             files do not agree (picture.py).
Every step goes out as an event (code + numbers); the desktop app turns them into its log.
Muxing is not here – the result is SyncSolution with status, tempo and delay.
"""
from dataclasses import asdict, dataclass, field, replace

import numpy as np

from . import start, stray
from .added import DRIFTS, GOOD_FILM, JUMPS, judge, replaced, shape
from .context import Cancelled
from .measure import Model, Signal, Track, measure_point, optical_offset, radar_window
from .verify import RULE_ANCHORS, Rule, Verification, added_checks, reference_check, verify

FPS_23976 = 24000.0 / 1001.0

# Standard frame-rate conversions: (code, tempo). tempo = target FPS / FPS of the dub source
STANDARD_TEMPOS = [
    ("1:1", 1.0),
    ("25>23.976", FPS_23976 / 25.0),
    ("24>23.976", FPS_23976 / 24.0),
    ("25>24", 24.0 / 25.0),
    ("23.976>25", 25.0 / FPS_23976),
    ("24>25", 25.0 / 24.0),
    ("23.976>24", 24.0 / FPS_23976),
]

MODES = ("classic", "envelope", "optical")
NEAR_PICTURE = 0.15             # s: so near to the place the picture says most of the sound of the reference pair has to lie, otherwise it says nothing about the dub

STATUS_VERIFIED = "verified"
STATUS_UNVERIFIED = "unverified"
STATUS_OPTICAL = "optical_unverified"
STATUS_REFUSED_CUT = "refused_cut"
STATUS_REFUSED_PARTS = "refused_parts"


@dataclass
class SolveOptions:
    points: int = 10
    mode: str = "classic"
    prescan: bool = True
    rescue_points: int = 15
    rule: Rule = RULE_ANCHORS
    start: bool = False             # a few short pieces first (start.py), the radar only when they are not enough
    radar: bool = True              # False = never the radar after them: the caller looks at both films from the beginning to the end anyway
    edges: bool = False             # the beginning, the end and long stretches without a clear place are looked at as well (stray.py)

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"mode '{self.mode}' is unknown (available: {', '.join(MODES)})")


@dataclass
class RadarScan:
    valid: list
    all: list
    win_sec: float
    points: int
    cut_suspect: dict = None
    kind: str = "fixed"


@dataclass
class SyncSolution:
    status: str
    tempo: float = None
    delay: float = None
    drift: float = None
    source: str = None              # "start" | "prescan" | "radar"
    candidate: str = None           # code from STANDARD_TEMPOS or "nonstandard"
    method: str = None              # prescan: resample | atempo
    verification: Verification = None
    radar: dict = field(default_factory=dict)
    durations: dict = field(default_factory=dict)
    message: dict = None
    added: list = field(default_factory=list)       # AddedTrack of every track added from the dub file
    relation: str = "sound"                         # what says how the two files fit together: "sound" or "picture"

    def extra_ms(self, idx):
        """Milliseconds an added track needs on top of the common delay."""
        return next((int(round(a.extra * 1000)) for a in self.added if a.track == idx), 0)

    def apply(self, items):
        """Puts what was found about the added tracks into the items of the film (mux.Item with src=DUB)."""
        for i in items:
            if i.src == 1 and i.kind == "audio" and not i.path:
                a = next((a for a in self.added if a.track == i.track["idx"]), None)
                if a is not None and a.repaired:
                    i.path, i.delay_ms = a.path, a.delay_ms
                elif a is not None:
                    i.extra_ms = self.extra_ms(a.track)

    def verified_by(self):
        """How the added tracks were verified, for the tag AUDIO_SYNC_METHOD: "" = measured directly, nothing special."""
        out = {"picture"} if self.relation == "picture" else set()
        for a in self.added:
            out |= ({"dub_file"} if a.via == "dub_file" else set()) | ({"offset"} if a.extra else set()) | ({"repaired"} if a.repaired else set())
        return ",".join(sorted(out)) if self.status == STATUS_VERIFIED else ""

    def to_dict(self):
        d = {k: v for k, v in asdict(replace(self, added=[])).items() if k != "verification"}
        d["verification"] = self.verification.to_dict() if self.verification is not None else None
        del d["added"]
        d["added_tracks"] = [a.to_dict() for a in self.added]
        return d


def _signal(mode):
    return Signal(feature="onset" if mode == "envelope" else "raw")


def anchors_refinement(ver):
    """How much the anchors move the delay: always after a passed check; after a failed one only when its few clear
    places agree with each other (reasons few_anchors and spread – a mono sitcom with music only at the start and the
    end): then they are a better suggestion for a human than the radar. None = no change."""
    ref = ver.reference if ver is not None else None
    if ref is None or ref.median is None or (not str(ref.rule).startswith("anchors") and not ver.passed):
        return None
    if ver.passed:
        return ref.median
    if ref.reason in ("few_anchors", "spread") and ref.measured >= 2 and ref.ok == ref.measured:
        return ref.median
    return None


def track_of(path, t):
    """Track of the core from a track of probe_tracks (dict)."""
    return Track(path, int(t["idx"]), int(t.get("channels") or 0), t.get("lang_raw") or "und")


def added_pairs(path_good, path_bad, kept_good, added):
    """Tracks added from the dub file for solve_sync(added=…): [(Track, Track of the same language kept from the good
    file or None)]. kept_good / added: audio tracks of probe_tracks (dicts). Commentary and audio description are never
    the counterpart (they need not follow the film)."""
    out = []
    for t in added:
        lang = t.get("lang_raw") or "und"
        same = [g for g in kept_good if (g.get("lang_raw") or "und") == lang and lang != "und"
                and not g.get("is_comm") and not g.get("is_ad")]
        same.sort(key=lambda g: (int(g.get("channels") or 0), int(g.get("bit_rate") or 0)), reverse=True)
        out.append((track_of(path_bad, t), track_of(path_good, same[0]) if same else None))
    return out


# ---------------------------------------------------------------------------------------------------
# Phase 0
# ---------------------------------------------------------------------------------------------------
def prescan_tempo(ctx, good, bad, dur_g, dur_b, envelope, candidates=None):
    """Test of standard frame-rate conversions. For every candidate the dub source is stretched first and only then
    compared (the original radar compared unstretched pieces, which blurs a PAL match of 4 %).
    Returns (code, tempo, delay, method) or None."""
    win = 120.0
    probes = [0.30, 0.50, 0.70]
    tol = 0.25 if envelope else 0.15
    signal = Signal(feature="onset" if envelope else "raw")
    best = None
    for method in ("resample", "atempo"):
        for code, tempo in (candidates or STANDARD_TEMPOS):
            if abs(1.0 - tempo) < 1e-9:
                continue
            offs, quals = [], []
            model = Model(tempo=tempo, delay=0.0)
            for p in probes:
                t_g = dur_g * p
                if (t_g * tempo + win * tempo + 5) > dur_b:
                    continue
                pt = measure_point(ctx, good, bad, model, t_g, win, signal, method, pct=p)
                if pt.offset is not None:
                    offs.append(pt.offset)
                    quals.append(pt.quality)
            if len(offs) < 2:
                continue
            med = float(np.median(offs))
            agree = [o for o in offs if abs(o - med) <= tol]
            score = (len(agree), float(np.median(quals)))
            ctx.emit("prescan.candidate", candidate=code, method=method, offsets=offs, agree=len(agree), n=len(offs),
                     quality=score[1])
            if len(agree) >= 2 and (best is None or score > best[0]):
                best = (score, code, tempo, float(np.median(agree)), method)
        if best is not None:
            break
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


# ---------------------------------------------------------------------------------------------------
# Radar
# ---------------------------------------------------------------------------------------------------
def audio_offset(ctx, good, bad, start_g, start_b, duration, mode="classic", pre_tempo=1.0):
    """One radar window; a failure is reported as event measure.error and gives None (not 0.0)."""
    try:
        return radar_window(ctx, good, bad, start_g, start_b, duration, _signal(mode), pre_tempo)
    except Cancelled:
        raise
    except Exception as e:
        ctx.emit("measure.error", level="warn", message=str(e)[:160])
        return None


def radar_scan(ctx, good, bad, num_points, dur, mode="classic", scan_pass=1):
    """Original radar: offsets of windows over the film, the largest group of a fixed offset, a linear offset
    (drift) and a jump in the offset (different cut). Returns RadarScan."""
    win_sec = min(300.0, max(45.0, round(dur * 0.16)))
    max_end_pct = max(0.55, min(0.85, (dur - win_sec - 25.0) / max(1.0, dur)))
    percentages = np.linspace(0.10, max_end_pct, num_points)

    results = []
    is_optical = mode == "optical"

    for i, p in enumerate(percentages, 1):
        ctx.check()
        time_sec = dur * p
        if is_optical:
            off = optical_offset(ctx, good.path, bad.path, time_sec, min(180.0, win_sec))
        else:
            off = audio_offset(ctx, good, bad, time_sec, time_sec, win_sec, mode=mode, pre_tempo=1.0)
        if off is not None:
            results.append((float(p), off))
        ctx.emit("radar.point", i=i, n=num_points, pct=float(p), offset=off, scan_pass=scan_pass)

    times = [p * dur for p, o in results]
    offsets = [o for p, o in results]

    best_fixed = []
    for ref_o in offsets:
        matches = [(p, o) for p, o in results if abs(o - ref_o) < 0.25]
        if len(matches) > len(best_fixed):
            best_fixed = matches

    # Different cut: a jump in the offset instead of a smooth line (two separated groups)
    cut_suspect = None
    rest = [(p, o) for p, o in results if (p, o) not in best_fixed]
    second_fixed = []
    for _, ref_o in rest:
        matches = [(p, o) for p, o in rest if abs(o - ref_o) < 0.25]
        if len(matches) > len(second_fixed):
            second_fixed = matches
    if len(best_fixed) >= 2 and len(second_fixed) >= 2:
        m1 = float(np.median([o for _, o in best_fixed]))
        m2 = float(np.median([o for _, o in second_fixed]))
        p1 = [p for p, _ in best_fixed]
        p2 = [p for p, _ in second_fixed]
        separated = max(p1) < min(p2) or max(p2) < min(p1)
        covered = (len(best_fixed) + len(second_fixed)) >= 0.7 * max(1, len(results))
        pts = sorted(best_fixed + second_fixed)
        xs = np.array([p * dur for p, _ in pts])
        ys = np.array([o for _, o in pts])
        line_rms = float(np.sqrt(np.mean((ys - np.polyval(np.polyfit(xs, ys, 1), xs)) ** 2))) if len(pts) >= 3 else 0.0
        if abs(m1 - m2) > 0.25 and separated and covered and line_rms > 0.15:
            first, second = (best_fixed, second_fixed) if min(p1) < min(p2) else (second_fixed, best_fixed)
            split_pct = (max(p for p, _ in first) + min(p for p, _ in second)) / 2.0
            cut_suspect = {
                "offset_before": float(np.median([o for _, o in first])),
                "offset_after": float(np.median([o for _, o in second])),
                "around_pct": split_pct,
            }
            ctx.emit("radar.cut_suspect", level="warn", **cut_suspect)

    best_drift = []
    if len(results) >= 3:
        for i in range(len(results)):
            for j in range(i + 1, len(results)):
                t1, o1 = times[i], offsets[i]
                t2, o2 = times[j], offsets[j]
                if abs(t2 - t1) < 1:
                    continue
                slope = (o2 - o1) / (t2 - t1)
                if abs(slope) > 0.065:
                    continue
                intercept = o1 - slope * t1
                tol = 0.8 if abs(slope) < 0.003 else 3.5
                matches = [(p, o) for p, o in results if abs(o - (slope * (p * dur) + intercept)) < tol]
                if len(matches) > len(best_drift):
                    best_drift = matches

    drift_amount = abs(max(offsets) - min(offsets)) if offsets else 0.0

    if cut_suspect is None and len(best_drift) >= 4 and len(best_drift) > len(best_fixed) and drift_amount > 0.25:
        ctx.emit("radar.stable", kind="drift", count=len(best_drift), n=num_points)
        return RadarScan(valid=best_drift, all=results, win_sec=win_sec, points=num_points, cut_suspect=cut_suspect, kind="drift")
    ctx.emit("radar.stable", kind="fixed", count=len(best_fixed), n=num_points)
    return RadarScan(valid=best_fixed, all=results, win_sec=win_sec, points=num_points, cut_suspect=cut_suspect, kind="fixed")


# ---------------------------------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------------------------------
def solve_sync(ctx, good, bad, dur_g, dur_b, options=None, fps=None, added=None):
    """Tempo and delay of the dub (bad) against the good file and whether verification confirmed them.
    good / bad: Track of the reference pair. fps: (frame rate of the good file, of the dub file) when known – the same
    rate means no conversion (only 1:1). added: tracks the caller adds from the dub file, each as (Track, Track of the
    same language kept from the good file or None); they are checked after the reference pair passed. Returns
    SyncSolution:
      verified            – verification over the whole film passed (and every added track agrees)
      unverified          – verification did not confirm it (the caller refuses or asks a human);
                            message = {reason, …}: the reason of the reference check, or "added" with the failed checks
      optical_unverified  – optical mode, not verified by sound
      refused_cut         – a jump in the offset (different cut), message = cut_suspect
      refused_parts       – too few consistent points (different parts or cuts), message = {valid, points}"""
    opt = options or SolveOptions()
    dur = min(dur_g, dur_b)
    is_optical = opt.mode == "optical"
    use_envelope = opt.mode == "envelope"
    same_fps = bool(fps and fps[0] and fps[1] and abs(float(fps[0]) - float(fps[1])) < 0.01)

    def _verify(t, d, label=""):
        return verify(ctx, Model(t, d), [reference_check(good, bad, use_envelope, opt.rule)], dur_g, dur_b, label=label)

    def _durations():
        return {"good": dur_g, "bad": dur_b, "min": dur}

    def _graph(ver, t, d0, win_sec):
        """Measured places of a verification in the shape of radar points (offset of a window in film time) for the
        graph: (all, valid). Anchors are valid around their median, points of the rule "legacy" around zero."""
        ref = ver.reference
        centre = (ref.median or 0.0) if ref.rule.startswith("anchors") else 0.0
        pts = [pt for pt in ref.points if pt.offset is not None and pt.counted]

        def conv(pt):
            t_c = dur * pt.pct + win_sec / 2.0
            return (pt.pct, t_c * (1.0 - t) + t * (d0 + pt.offset))
        return [conv(pt) for pt in pts], [conv(pt) for pt in pts if abs(pt.offset - centre) <= ref.tol]

    if opt.start and not is_optical:
        sol = _start(ctx, good, bad, dur_g, dur_b, opt, fps, _verify, _graph)
        if sol is not None:
            return _finish(ctx, sol, good, bad, dur_g, dur_b, added, opt)

    # Phase 0: standard frame-rate conversions, only when the length ratio points to another FPS
    ratio = dur_b / max(1.0, dur_g)
    prescan_candidates = [(n, tp) for n, tp in STANDARD_TEMPOS if abs(1.0 - tp) > 0.005 and abs(ratio - tp) < 0.02]
    if same_fps and prescan_candidates:
        ctx.emit("prescan.same_fps", ratio=ratio, fps=float(fps[0]))
        prescan_candidates = []
    prescan_fallback = None
    if opt.prescan and not is_optical and prescan_candidates:
        ctx.emit("prescan.start", ratio=ratio, candidates=[n for n, _ in prescan_candidates])
        ps = prescan_tempo(ctx, good, bad, dur_g, dur_b, use_envelope, candidates=prescan_candidates)
        if not ps:
            ctx.emit("prescan.none")
        else:
            ps_name, ps_tempo, ps_delay, ps_method = ps
            ctx.emit("prescan.found", candidate=ps_name, method=ps_method, delay=ps_delay)
            ver = _verify(ps_tempo, ps_delay)
            g_all, g_valid = _graph(ver, ps_tempo, ps_delay, 40.0)
            ref = ver.reference
            radar = {"all": g_all, "valid": g_valid, "win_sec": 40.0, "points": len(ref.points), "kind": "prescan",
                     "cut_suspect": None, "tempo": ps_tempo, "delay": ps_delay}
            drift = abs(dur * (1.0 / ps_tempo) - dur)
            if ver.passed:
                delay_sec = ps_delay + (ref.median or 0.0)
                ctx.emit("prescan.confirmed", tempo=ps_tempo, delay=delay_sec)
                sol = SyncSolution(status=STATUS_VERIFIED, tempo=ps_tempo, delay=delay_sec, drift=drift, source="prescan",
                                   candidate=ps_name, method=ps_method, verification=ver, radar=radar,
                                   durations=_durations())
                return _finish(ctx, sol, good, bad, dur_g, dur_b, added, opt)
            # Found, but not confirmed over the whole film. The radar follows; when it does not verify anything
            # either, this conversion is the better suggestion for a human (8.5 point 4: the radar without stretching
            # compares pieces that drift apart by 4 % and returns nonsense)
            ctx.emit("prescan.rejected")
            refined = anchors_refinement(ver)
            prescan_fallback = SyncSolution(status=STATUS_UNVERIFIED, tempo=ps_tempo, delay=ps_delay + (refined or 0.0),
                                            drift=drift, source="prescan", candidate=ps_name, method=ps_method,
                                            verification=ver, radar=radar, durations=_durations(),
                                            message={"reason": ref.reason, "candidate": ps_name,
                                                     "refined": refined is not None})

    sol = _radar_solution(ctx, good, bad, dur_g, dur_b, opt, same_fps, _verify)
    if prescan_fallback is not None and sol.status != STATUS_VERIFIED:
        ref_r = sol.verification.reference if sol.verification is not None else None
        ref_p = prescan_fallback.verification.reference
        if ref_r is None or ref_p.ok >= ref_r.ok:
            ctx.emit("prescan.fallback", candidate=prescan_fallback.candidate, radar_status=sol.status)
            sol = prescan_fallback
    return _finish(ctx, sol, good, bad, dur_g, dur_b, added, opt)


def _start(ctx, good, bad, dur_g, dur_b, opt, fps, _verify, _graph):
    """The short way: a few pieces of the film are found in the dub, and what they say is verified over the whole film. None = they say nothing, or it
    does not hold, and the radar is to be asked."""
    dur = min(dur_g, dur_b)
    durations = {"good": dur_g, "bad": dur_b, "min": dur}
    ctx.emit("start.look")
    found = start.find(ctx, good, bad, dur_g, dur_b, fps, STANDARD_TEMPOS, good.lang == bad.lang != "und")
    if found is None:
        ctx.emit("start.none")
        return None if opt.radar else SyncSolution(status=STATUS_REFUSED_PARTS, source="start", durations=durations, message={"valid": 0, "points": len(start.PLACES)})
    tempo, delay, places = found
    code = next(c for c, t in STANDARD_TEMPOS if t == tempo)
    ctx.emit("start.found", candidate=code, tempo=tempo, delay=delay, places=places)
    ver = _verify(tempo, delay, label=code)
    ref = ver.reference
    if not ver.passed and opt.radar:
        ctx.emit("start.rejected", reason=ref.reason)
        return None
    refined = anchors_refinement(ver)
    g_all, g_valid = _graph(ver, tempo, delay, 40.0)
    delay += refined or 0.0
    drift = 0.0 if abs(1.0 - tempo) < 0.0005 else abs(dur * (1.0 / tempo) - dur)
    ctx.emit("solve.chosen", candidate=code, tempo=tempo, delay=delay)
    return SyncSolution(status=STATUS_VERIFIED if ver.passed else STATUS_UNVERIFIED, tempo=tempo, delay=delay, drift=drift, source="start", candidate=code, verification=ver,
                        radar={"all": g_all, "valid": g_valid, "win_sec": 40.0, "points": len(ref.points), "kind": "start", "cut_suspect": None, "tempo": tempo, "delay": delay},
                        durations=durations, message=None if ver.passed else {"reason": ref.reason, "refined": refined is not None})


def _radar_solution(ctx, good, bad, dur_g, dur_b, opt, same_fps, _verify):
    """Phase 1: the original radar with its safeguards, tempo candidates and verification of every candidate."""
    dur = min(dur_g, dur_b)
    is_optical = opt.mode == "optical"
    num_points = opt.points
    durations = {"good": dur_g, "bad": dur_b, "min": dur}

    scan = radar_scan(ctx, good, bad, num_points, dur, opt.mode, scan_pass=1)
    valid_results, all_results, win_sec = scan.valid, scan.all, scan.win_sec

    min_required = max(4, int(num_points * 0.5))
    if (len(valid_results) < min_required or scan.cut_suspect) and num_points < opt.rescue_points:
        ctx.emit("radar.rescue", points=opt.rescue_points)
        scan = radar_scan(ctx, good, bad, opt.rescue_points, dur, opt.mode, scan_pass=2)
        valid_results, all_results, win_sec = scan.valid, scan.all, scan.win_sec
        num_points = opt.rescue_points

    radar = {"all": all_results, "valid": valid_results, "win_sec": win_sec, "points": num_points,
             "kind": scan.kind, "cut_suspect": scan.cut_suspect, "tempo": 1.0, "delay": 0.0}

    if scan.cut_suspect:
        return SyncSolution(status=STATUS_REFUSED_CUT, radar=radar, durations=durations, message=dict(scan.cut_suspect))

    min_required = 6 if num_points >= 15 else max(4, int(num_points * 0.5))
    if len(valid_results) < min_required:
        return SyncSolution(status=STATUS_REFUSED_PARTS, radar=radar, durations=durations,
                            message={"valid": len(valid_results), "points": num_points})

    valid_results.sort(key=lambda x: x[0])

    slopes = []
    for i in range(len(valid_results)):
        for j in range(i + 1, len(valid_results)):
            p1, o1 = valid_results[i]
            p2, o2 = valid_results[j]
            dt = (p2 - p1) * dur
            if dt > 40:
                slopes.append((o2 - o1) / dt)

    median_slope = float(np.median(slopes)) if slopes else 0.0
    raw_tempo = 1.0 - median_slope

    # Candidates instead of the single "nearest" tempo; verification decides. The same frame rate of both files
    # means no conversion: only 1:1 (seen: 24↔23.976 tried for two 25 fps files – 8.5 point 7)
    candidates = sorted([(abs(raw_tempo - tp), n, tp) for n, tp in STANDARD_TEMPOS if abs(raw_tempo - tp) < 0.008])
    if same_fps:
        candidates = [(0.0, "1:1", 1.0)]
        ctx.emit("tempo.same_fps", raw_tempo=raw_tempo)
    if candidates:
        candidates = [(n, tp) for _, n, tp in candidates[:3]]
        ctx.emit("tempo.candidates", raw_tempo=raw_tempo, candidates=[n for n, _ in candidates])
    else:
        candidates = [("nonstandard", raw_tempo)]
        ctx.emit("tempo.nonstandard", level="warn", raw_tempo=raw_tempo)

    def solve_delay(cand_tempo):
        if abs(1.0 - cand_tempo) < 0.0005:
            return 1.0, float(np.median([o for p, o in valid_results]))
        coarse = []
        for p, o in valid_results:
            t_center = (dur * p) + (win_sec / 2.0)
            coarse.append(t_center - ((t_center - o) / cand_tempo))
        d = float(np.median(coarse))
        if not is_optical:
            refined = []
            anchors = [valid_results[len(valid_results) // 3], valid_results[(2 * len(valid_results)) // 3]]
            for p_anc, _ in anchors:
                t_g_anc = dur * p_anc
                t_b_pred = (t_g_anc - d) * cand_tempo
                if t_b_pred > 5 and (t_b_pred + 60) < dur_b:
                    res_o = audio_offset(ctx, good, bad, t_g_anc, t_b_pred, 60, mode=opt.mode, pre_tempo=cand_tempo)
                    if res_o is not None and abs(res_o) < 15.0:
                        refined.append(d + res_o)
            if refined:
                d = float(np.median(refined))
        return cand_tempo, d

    best, tried = None, {}
    for cand_name, cand_tempo in candidates:
        c_tempo, c_delay = solve_delay(cand_tempo)
        ctx.emit("candidate", candidate=cand_name, tempo=c_tempo, delay=c_delay)
        if is_optical:
            best = (None, cand_name, c_tempo, c_delay, None)
            break
        ver = _verify(c_tempo, c_delay, label=cand_name)
        ref = ver.reference
        score = (1 if ver.passed else 0, ref.ok, -abs(ref.median or 0.0))
        tried[cand_name] = (score, cand_name, c_tempo, c_delay, ver)
        if best is None or score > best[0]:
            best = (score, cand_name, c_tempo, c_delay, ver)
        if ver.passed:
            break  # candidates are sorted from the nearest, the first verified one wins
    if best[4] is not None and not best[4].passed and "1:1" in tried and best[1] != "1:1":
        best = tried["1:1"]     # nothing verified: never another tempo than 1:1 (8.5 point 7)
        ctx.emit("tempo.fallback_1to1")

    _, chosen, tempo, delay_sec, verification = best
    refined = anchors_refinement(verification)
    if refined is not None:
        delay_sec += refined
    ctx.emit("solve.chosen", candidate=chosen, tempo=tempo, delay=delay_sec)

    message = None
    if verification is None:
        status = STATUS_OPTICAL
    elif not verification.passed:
        status = STATUS_UNVERIFIED
        message = {"reason": verification.reference.reason, "refined": refined is not None}
    else:
        status = STATUS_VERIFIED
    drift = 0.0 if abs(1.0 - tempo) < 0.0005 else abs(dur * (1.0 / tempo) - dur)
    radar.update(tempo=tempo, delay=delay_sec)
    return SyncSolution(status=status, tempo=tempo, delay=delay_sec, drift=drift, source="radar", candidate=chosen,
                        verification=verification, radar=radar, durations=durations, message=message)


def _finish(ctx, sol, good, bad, dur_g, dur_b, added, opt):
    """Rounding as the desktop app (tempo without drift = 1.0, delay under 15 ms = 0) and checks of the added tracks:
    the sync was measured on the reference pair, an added track has to agree too (seen in a series: English with
    English exact, the Czech track in the same file shifted and cut – 8.5 point 3)."""
    if sol.tempo is None:
        return sol
    if sol.drift == 0.0:
        sol.tempo = 1.0
    if abs(sol.delay) < 0.015:
        sol.delay = 0.0
    if opt.edges and sol.status == STATUS_VERIFIED and sol.verification.reference.rule.startswith("anchors"):
        ref = sol.verification.reference
        if stray.mark(ctx, Model(sol.tempo, sol.delay), reference_check(good, bad, opt.mode == "envelope", opt.rule), ref, dur_g, dur_b):
            sol.status, sol.message, sol.verification.passed = STATUS_UNVERIFIED, {"reason": ref.reason}, False
            return sol
    if added and sol.status == STATUS_VERIFIED:
        _check_added(ctx, sol, good, bad, dur_g, dur_b, [a for a in added if (a[0].path, a[0].idx) != (bad.path, bad.idx)], edges=opt.edges)
    elif added and sol.status == STATUS_UNVERIFIED:
        _ask_picture(ctx, sol, good, bad, dur_g, dur_b, added)
    if sol.radar:
        sol.radar.update(tempo=sol.tempo, delay=sol.delay)
    return sol


def _check_added(ctx, sol, good, bad, dur_g, dur_b, added, own=True, edges=False):
    """Checks the added tracks with the found sync; a track that does not fit makes the whole result unverified."""
    failed = []
    for trk, same_good in added:
        res, checks = judge(ctx, good, bad, trk, same_good, Model(sol.tempo, sol.delay), dur_g, dur_b, own=own, refine=sol.relation == "picture")
        replaced(checks, res)
        if edges and res.ok:
            direct = added_checks(good, trk, same_good)[0]
            seen = next((c for c in reversed(checks) if c.role == "added" and c.passed), None)
            if seen and stray.mark(ctx, Model(sol.tempo, sol.delay + res.extra), direct, seen, dur_g, dur_b):
                res.ok, res.verdict, res.where, res.base = False, JUMPS, GOOD_FILM, direct
        ctx.emit("added.result", **res.to_dict())
        sol.added.append(res)
        sol.verification.checks += checks
        if not res.ok:
            failed.append({"track": trk.idx, "lang": trk.lang, "verdict": res.verdict, "where": res.where, "checks": [
                {"role": r.role, "reason": r.reason, "median": r.median, "jumps": r.jumps, "anchors": r.measured, "total": r.total}
                for r in checks if not r.passed]})
    sol.verification.passed = not failed
    sol.status = STATUS_UNVERIFIED if failed else STATUS_VERIFIED
    sol.message = {"reason": "added", "checks": failed} if failed else None


def _beside(ref, median):
    """Does the sound of the reference pair at least lie near the place the picture says? Recordings have their sound beside their own picture, and then the dub, which
    agrees with the other sound of its file, would be beside the film as well."""
    o = np.array([p.offset for p in ref.points if p.offset is not None and p.counted])
    return len(o) >= 3 and float(np.mean(np.abs(o - median) <= NEAR_PICTURE)) >= 0.6


def _ask_picture(ctx, sol, good, bad, dur_g, dur_b, added):
    """The reference tracks of the two files do not agree (other mixes, seen: 40–140 ms apart): the picture says how the files
    fit together, and the added tracks are then measured with its offset. The picture alone never verifies a dub."""
    from .picture import check_picture
    ref = sol.verification.reference
    pic = check_picture(ctx, good.path, bad.path, Model(sol.tempo, sol.delay), dur_g, dur_b)
    ctx.emit("verify.result", label="", check=pic.to_dict())
    sol.verification.checks.append(pic)
    if not pic.passed:
        return
    ref.replaced = True
    sol.delay += pic.median
    if abs(sol.delay) < 0.015:
        sol.delay = 0.0
    sol.relation = "picture"
    _check_added(ctx, sol, good, bad, dur_g, dur_b, added, own=shape(ref) not in (DRIFTS, JUMPS) and _beside(ref, pic.median))
