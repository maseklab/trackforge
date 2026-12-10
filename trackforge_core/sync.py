"""Finding tempo and delay of a dub against the good file and deciding whether the result may be used.

The flow is the one of the desktop app since 0.1.0-dev.1 (analyze_and_mux_pair up to the decision):
  phase 0  – when the length ratio points to another frame rate, standard conversions are tested with the dub
             stretched beforehand and verified over the whole film,
  phase 1  – the original radar (fixed / linear offset, detection of a different cut), rescue scan,
             tempo candidates, refinement with two anchors, verification of every candidate.
Every step goes out as an event (code + numbers); the desktop app turns them into the same log as before.
Muxing is not here – the result is SyncSolution with status, tempo and delay.
"""
from dataclasses import asdict, dataclass, field

import numpy as np

from .context import Cancelled
from .measure import Model, Signal, measure_point, optical_offset, radar_window
from .verify import Rule, Verification, reference_check, verify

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
    rule: Rule = Rule()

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
    source: str = None              # "prescan" | "radar"
    candidate: str = None           # code from STANDARD_TEMPOS or "nonstandard"
    method: str = None              # prescan: resample | atempo
    verification: Verification = None
    radar: dict = field(default_factory=dict)
    durations: dict = field(default_factory=dict)
    message: dict = None

    def to_dict(self):
        d = {k: v for k, v in asdict(self).items() if k != "verification"}
        d["verification"] = self.verification.to_dict() if self.verification is not None else None
        return d


def _signal(mode):
    return Signal(feature="onset" if mode == "envelope" else "raw")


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
def solve_sync(ctx, good, bad, dur_g, dur_b, options=None):
    """Tempo and delay of the dub (bad) against the good file and whether verification confirmed them.
    good / bad: Track of the reference pair. Returns SyncSolution:
      verified            – verification over the whole film passed
      unverified          – verification did not confirm it (the caller refuses or asks a human)
      optical_unverified  – optical mode, not verified by sound
      refused_cut         – a jump in the offset (different cut), message = cut_suspect
      refused_parts       – too few consistent points (different parts or cuts), message = {valid, points}"""
    opt = options or SolveOptions()
    dur = min(dur_g, dur_b)
    is_optical = opt.mode == "optical"
    use_envelope = opt.mode == "envelope"
    num_points = opt.points

    tempo, delay_sec, verification = None, None, None
    valid_results, all_results, win_sec = [], [], 40.0
    source, chosen, method = None, None, None

    def _verify(t, d, label=""):
        return verify(ctx, Model(t, d), [reference_check(good, bad, use_envelope, opt.rule)], dur_g, dur_b, label=label)

    # Phase 0: standard frame-rate conversions, only when the length ratio points to another FPS
    ratio = dur_b / max(1.0, dur_g)
    prescan_candidates = [(n, tp) for n, tp in STANDARD_TEMPOS if abs(1.0 - tp) > 0.005 and abs(ratio - tp) < 0.02]
    if opt.prescan and not is_optical and prescan_candidates:
        ctx.emit("prescan.start", ratio=ratio, candidates=[n for n, _ in prescan_candidates])
        ps = prescan_tempo(ctx, good, bad, dur_g, dur_b, use_envelope, candidates=prescan_candidates)
        if ps:
            ps_name, ps_tempo, ps_delay, ps_method = ps
            ctx.emit("prescan.found", candidate=ps_name, method=ps_method, delay=ps_delay)
            ver = _verify(ps_tempo, ps_delay)
            if ver.passed:
                ref = ver.reference
                tempo = ps_tempo
                delay_sec = ps_delay + (ref.median or 0.0)
                verification = ver
                source, chosen, method = "prescan", ps_name, ps_method

                # Points for the graph converted to the shape of radar points (window offset in film time)
                def as_radar_point(pp, r):
                    t_c = dur * pp + 20.0
                    return (pp, t_c * (1.0 - tempo) + tempo * (ps_delay + r))
                measured_pts = [pt for pt in ref.points if pt.offset is not None]
                all_results = [as_radar_point(pt.pct, pt.offset) for pt in measured_pts]
                valid_results = [as_radar_point(pt.pct, pt.offset) for pt in measured_pts if abs(pt.offset) <= ref.tol]
                ctx.emit("prescan.confirmed", tempo=tempo, delay=delay_sec)
            else:
                ctx.emit("prescan.rejected")
        else:
            ctx.emit("prescan.none")

    radar = {}
    # Phase 1: the original radar + safeguards
    if tempo is None:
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
            return SyncSolution(status=STATUS_REFUSED_CUT, radar=radar, durations={"good": dur_g, "bad": dur_b, "min": dur},
                                message=dict(scan.cut_suspect))

        min_required = 6 if num_points >= 15 else max(4, int(num_points * 0.5))
        if len(valid_results) < min_required:
            return SyncSolution(status=STATUS_REFUSED_PARTS, radar=radar, durations={"good": dur_g, "bad": dur_b, "min": dur},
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

        # Candidates instead of the single "nearest" tempo; verification decides
        candidates = sorted([(abs(raw_tempo - tp), n, tp) for n, tp in STANDARD_TEMPOS if abs(raw_tempo - tp) < 0.008])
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

        best = None
        for cand_name, cand_tempo in candidates:
            c_tempo, c_delay = solve_delay(cand_tempo)
            ctx.emit("candidate", candidate=cand_name, tempo=c_tempo, delay=c_delay)
            if is_optical:
                best = (None, cand_name, c_tempo, c_delay, None)
                break
            ver = _verify(c_tempo, c_delay, label=cand_name)
            ref = ver.reference
            score = (1 if ver.passed else 0, ref.ok, -abs(ref.median or 0.0))
            if best is None or score > best[0]:
                best = (score, cand_name, c_tempo, c_delay, ver)
            if ver.passed:
                break  # candidates are sorted from the nearest, the first verified one wins

        _, chosen, tempo, delay_sec, verification = best
        source = "radar"
        if verification is not None and verification.passed and verification.reference.median is not None:
            delay_sec += verification.reference.median
        ctx.emit("solve.chosen", candidate=chosen, tempo=tempo, delay=delay_sec)

    if verification is None:
        status = STATUS_OPTICAL
    elif not verification.passed:
        status = STATUS_UNVERIFIED
    else:
        status = STATUS_VERIFIED

    drift = 0.0 if abs(1.0 - tempo) < 0.0005 else abs(dur * (1.0 / tempo) - dur)
    if drift == 0.0:
        tempo = 1.0
    if abs(delay_sec) < 0.015:
        delay_sec = 0.0

    radar = {"all": all_results, "valid": valid_results, "win_sec": win_sec, "points": num_points,
             "kind": radar.get("kind") if radar else "prescan", "cut_suspect": None, "tempo": tempo, "delay": delay_sec}
    return SyncSolution(status=status, tempo=tempo, delay=delay_sec, drift=drift, source=source, candidate=chosen,
                        method=method, verification=verification, radar=radar,
                        durations={"good": dur_g, "bad": dur_b, "min": dur})
