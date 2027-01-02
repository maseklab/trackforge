"""Verification measurement over the whole film: which pair of tracks is checked (Check) and when the check passes
(Rule).
  - Rule "anchors" (default since 0.35.0-dev.3, CLAUDE.md 8.5 points 1, 3, 6): many short windows, only places with a
    clear match count (PSR ≥ 8); they must agree with each other (±40 ms around their median), be spread over the film,
    show no jump and no drift (a wrong tempo makes the residuals grow along the film). The median refines the delay.
    Two episodes of a series have the same theme, the same jingles and the same music at the end, often at the same time. So the
    places have to be really different ones (windows that hear the same moment count once), in every third of the film, and more of
    them than such common music can fill (Rule.common); sparse() says when they still are so few that the whole film should be asked
    (0.36.0-dev.4).
    A check of the added track (role "added", or "dub_vs_dub" against a track of the same language in the good file)
    uses the same anchors with a limit for the median.
  - Rule "legacy": 8 windows of 40 s like the desktop app up to 0.35.0-dev.2.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from math import ceil

import numpy as np

from .measure import ANCHOR_MIN_PSR, Point, Signal, Track, measure_anchor, measure_point


@dataclass(frozen=True)
class Rule:
    """When a check passes. tol None = 80 ms classic / 120 ms envelope (as the desktop app).
    min_quality: points below it do not count (anchors: PSR). points 0 = by the length of the film (anchors).
    Anchors only: max_median = largest allowed median residual, max_jump = a jump in the residuals above it fails the
    check (warn_jump and more is reported), max_drift = largest change of the residuals along the film by a straight
    line (within the parts between jumps), min_thirds = in how many thirds of the film the anchors must be, common = how many
    seconds two episodes may have in common (at most a quarter of the film): more places than fit into that must agree,
    long_window = window of the second pass when short windows find too few clear places."""
    name: str = "legacy"
    window: float = 40.0
    points: int = 8
    span: tuple = (0.05, 0.95)
    tol: float = None
    min_points: int = 4
    min_share: float = 0.75
    min_quality: float = None
    max_median: float = None
    max_jump: float = None
    warn_jump: float = 0.045
    max_drift: float = None
    min_thirds: int = 1
    long_window: float = None
    common: float = None

    def tolerance(self, signal):
        if self.tol is not None:
            return self.tol
        return 0.12 if signal.envelope else 0.08

    @property
    def anchors(self):
        return self.name.startswith("anchors")


# The reference pair (the sync is measured on it) and the added track (checked after the sync was found; the sync is
# already known then, so 3 clear places that agree are enough – a mono sitcom in another language has few of them)
RULE_ANCHORS = Rule(name="anchors", window=20.0, points=0, span=(0.03, 0.97), tol=0.04, min_points=5, min_share=0.75,
                    min_quality=ANCHOR_MIN_PSR, max_median=0.5, max_jump=0.12, max_drift=0.04, min_thirds=3,
                    long_window=60.0, common=300.0)
RULE_ADDED = Rule(name="anchors_added", window=20.0, points=0, span=(0.03, 0.97), tol=0.04, min_points=3, min_share=0.75,
                  min_quality=ANCHOR_MIN_PSR, max_median=0.08, max_jump=0.12, max_drift=0.04, min_thirds=2,
                  long_window=60.0)
RULE_LEGACY = Rule()
SPARSE = 0.5                   # share of the places that say the same: with less it is worth asking the whole film


def anchor_points(dur):
    """Number of anchor windows for a film: one per 40 s, at least 24, at most 60."""
    return int(min(60, max(24, round(dur / 40.0))))


@dataclass(frozen=True)
class Check:
    """What is checked: role "reference" = the pair the sync was measured on, "added" = a track added from the dub file
    against the reference track of the good file, "dub_vs_dub" = against a track of the same language in the good file.
    same_lang None = from the languages of the tracks (anchors compare the whole mix only for the same language)."""
    role: str
    good: Track
    bad: Track
    signal: Signal = Signal()
    rule: Rule = Rule()
    methods: tuple = None      # None = resample + atempo when tempo ≠ 1, else resample (as the desktop app)
    same_lang: bool = None

    def is_same_lang(self):
        if self.same_lang is not None:
            return self.same_lang
        a, b = (self.good.lang or "und"), (self.bad.lang or "und")
        return a == b and a != "und"


@dataclass
class CheckResult:
    """ok = points within the tolerance, measured = points that count (anchors: places with a clear match),
    total = places measured at all (anchors), reason = why the check failed (anchors: few_anchors, jump, inconsistent,
    drift, spread, offset), track = the checked track of the dub file (index), limits = the limits of the rule and
    the measured drift. replaced = failed or unclear, but the track was verified another way (added.py)."""
    role: str
    rule: str
    passed: bool
    tol: float
    ok: int
    measured: int
    median: float = None
    points: list = field(default_factory=list)
    jumps: list = field(default_factory=list)
    total: int = 0
    reason: str = None
    track: int = None
    limits: dict = field(default_factory=dict)
    replaced: bool = False

    def to_dict(self):
        d = asdict(self)
        return d


@dataclass
class Verification:
    passed: bool
    checks: list

    @property
    def reference(self):
        return next((c for c in self.checks if c.role == "reference"), self.checks[0] if self.checks else None)

    def to_dict(self):
        return {"passed": self.passed, "checks": [c.to_dict() for c in self.checks]}

    def legacy_dict(self):
        """The dict of the desktop app's verify_sync_solution (reference check)."""
        c = self.reference
        pts = []
        for p in c.points:
            pts.append((p.pct, None if p.offset is None else (p.offset, p.quality, p.method)))
        return {"passed": c.passed, "points": pts, "ok": c.ok, "measured": c.measured, "tol": c.tol, "median_r": c.median}


def apart(points):
    """How many of the places are really different ones: in a short film the windows overlap, and one jingle would be counted several times."""
    n, last = 0, None
    for pt in sorted(points, key=lambda p: p.t_good):
        if last is None or min(pt.t_good + pt.window, last.t_good + last.window) - pt.t_good < 0.5 * min(pt.window, last.window):
            n, last = n + 1, pt
    return n


def needed(rule, points):
    """How many different places have to fit: min_points, and more than the common music of two episodes could fill."""
    pts = sorted(points, key=lambda p: p.t_good)
    if rule.common is None or len(pts) < 2 or pts[-1].pct <= 0 or pts[-1].t_good <= pts[0].t_good:
        return rule.min_points
    film, step = pts[-1].t_good / pts[-1].pct, (pts[-1].t_good - pts[0].t_good) / (len(pts) - 1)
    return max(rule.min_points, int(ceil(min(rule.common, film / 4) / step)) + 1)


def sparse(check):
    """Did the check (CheckResult or its dict) pass with so few places that most of the film said nothing?"""
    c = check if isinstance(check, dict) else check.to_dict()
    return bool(c.get("passed")) and not c.get("replaced") and c.get("ok", 0) < SPARSE * max(1, c.get("total", 0))


def find_jumps(anchors, rule):
    """Where the offset changes in steps, by the residuals of anchors ordered by time: one step (two parts), or two steps around a stretch of the film that
    lies elsewhere than what is before and after it. Every part has at least 2 anchors and the medians of the parts explain the places best (the smallest
    sum of distances from them) – better than a straight line, otherwise it is a drift. consistent = each part agrees within the tolerance (then it is a
    real jump, not scattered places). Returns the steps of warn_jump and more, or an empty list."""
    pts = sorted(anchors, key=lambda pt: pt.t_good)
    if len(pts) < 4:
        return []
    offs, tol = np.array([pt.offset for pt in pts]), rule.tol if rule.tol is not None else 0.04

    def far(v):
        return np.abs(v - np.median(v))
    best = min(((float(far(offs[:k]).sum() + far(offs[k:]).sum()), (k,)) for k in range(2, len(pts) - 1)), key=lambda x: x[0])
    if len(pts) >= 7:                                # a stretch in the middle, and at least as much around it
        for i in range(1, len(pts) - 2):
            for k in range(i + 2, min(len(pts), i + len(pts) // 2 + 1)):
                inside, around = offs[i:k], np.concatenate([offs[:i], offs[k:]])
                cost = float(far(inside).sum() + far(around).sum())
                if cost < 0.6 * best[0] - 1e-9 and (k - i > 2 or far(inside).max() <= tol / 4) and abs(np.median(inside) - np.median(around)) >= (2 * tol if k - i < 4 else rule.warn_jump):
                    best = cost, (i, k)
    cuts = best[1]
    if len(cuts) == 1:
        t = np.array([pt.t_good for pt in pts])
        if float(far(offs - np.polyval(np.polyfit(t, offs, 1), t)).sum()) < best[0]:
            return []                                # it drifts
    around = np.concatenate([offs[:cuts[0]], offs[cuts[-1]:]]) if len(cuts) == 2 else None
    parts = [offs[:cuts[0]], offs[cuts[0]:]] if around is None else [around, offs[cuts[0]:cuts[1]], around]
    share = float(np.mean(np.concatenate([far(v) for v in parts[:2]]) <= tol))
    out = []
    for k, before, after in zip(cuts, parts, parts[1:]):
        before, after = float(np.median(before)), float(np.median(after))
        if abs(after - before) < rule.warn_jump:
            continue
        # place of the jump: between the centres of the two windows around it
        t_mid = (pts[k - 1].t_good + pts[k].t_good + (pts[k - 1].window + pts[k].window) / 2.0) / 2.0
        scale = pts[k].t_good / pts[k].pct if pts[k].pct > 0 else 0.0
        out.append({"pct": round(t_mid / scale, 4) if scale else round(pts[k].pct, 4), "t": round(t_mid, 1),
                    "before": round(before, 4), "after": round(after, 4), "size": round(after - before, 4),
                    "n_before": k, "n_after": len(pts) - k, "consistent": share >= rule.min_share})
    return out


def find_drift(anchors, jumps, tol):
    """Change of the residuals along the film by a straight line, within the parts between jumps (a wrong tempo gives
    a slope, a jump does not). Only anchors that agree with the median of their part count. A step too small to be reported
    is no slope either, it changes the offset by its own size.
    Returns the largest change in seconds over the time of its part (0.0 = flat)."""
    pts = sorted(anchors, key=lambda pt: pt.t_good)
    cuts = [0] + [j["n_before"] for j in jumps if j.get("consistent")] + [len(pts)]
    parts = [pts[i:k] for i, k in zip(cuts, cuts[1:])]
    worst = 0.0
    for part in parts:
        if len(part) < 4:
            continue
        offs = np.array([pt.offset for pt in part])
        med = float(np.median(offs))
        sel = [pt for pt in part if abs(pt.offset - med) <= 2.0 * tol]
        if len(sel) < 4:
            continue
        t = np.array([pt.t_good + pt.window / 2.0 for pt in sel])
        y = np.array([pt.offset for pt in sel])
        if float(np.ptp(t)) <= 0:
            continue
        line = np.polyfit(t, y, 1)
        change, left = abs(float(line[0])) * float(np.ptp(t)), float(np.sum((y - np.polyval(line, t)) ** 2))
        for k in range(3, len(y) - 2):
            a, b = y[:k], y[k:]
            cost = float(np.sum((a - a.mean()) ** 2) + np.sum((b - b.mean()) ** 2))
            if cost < 0.5 * left:
                change, left = abs(float(b.mean() - a.mean())), 2 * cost
        worst = max(worst, change)
    return worst


def _measure_places(ctx, model, check, dur_good, dur_bad, positions, win):
    """Anchors of one window length at the given places (fractions of the film); {index: Point}. Places where the
    window does not fit into both files are left out. Places are independent: FFmpeg decodes several at once."""
    rule = check.rule
    same_lang = check.is_same_lang()
    jobs = []
    for i, p in enumerate(positions):
        t_g = dur_good * p
        t_b = model.t_bad(t_g)
        if t_g + win > dur_good or t_b < 0 or (t_b + win * model.tempo) > dur_bad:
            continue
        jobs.append((i, p, t_g))

    def one(job):
        return measure_anchor(ctx, check.good, check.bad, model, job[2], win, pct=job[1], same_lang=same_lang,
                              min_psr=rule.min_quality or ANCHOR_MIN_PSR)
    workers = max(1, min(len(jobs), ctx.workers or 4))
    if workers == 1:
        pts = [one(j) for j in jobs]
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            pts = list(ex.map(one, jobs))
    return {j[0]: pt for j, pt in zip(jobs, pts)}


def _better(a, b):
    """The place measured by both window lengths: the clear one (counted), of two clear ones the higher PSR."""
    if b is None:
        return a
    if a is None:
        return b
    ca, cb = a.counted and a.offset is not None, b.counted and b.offset is not None
    if ca and cb:
        return a if (a.psr or 0) >= (b.psr or 0) else b
    return b if cb and not ca else a


def run_anchor_check(ctx, model, check, dur_good, dur_bad):
    """Check by anchors (rule "anchors"): places with PSR ≥ min_quality, agreement around their median, spread over the
    film (thirds), the median within max_median, no jump above max_jump and no drift above max_drift.
    When short windows find too few clear places (a mono sitcom: laughter and music only here and there), the same
    places are measured with long windows (rule.long_window) and the clearer result of each place counts."""
    rule = check.rule
    tol = rule.tolerance(check.signal)
    n = rule.points or anchor_points(dur_good)
    positions = [float(p) for p in np.linspace(rule.span[0], rule.span[1], n)]
    by_place = _measure_places(ctx, model, check, dur_good, dur_bad, positions, rule.window)
    res = _evaluate_anchors(check, [by_place[i] for i in sorted(by_place)], tol, rule.window)
    if res.reason in ("few_anchors", "spread") and rule.long_window:
        longer = _measure_places(ctx, model, check, dur_good, dur_bad, positions, rule.long_window)
        merged = [_better(by_place.get(i), longer.get(i)) for i in sorted(set(by_place) | set(longer))]
        res = _evaluate_anchors(check, merged, tol, rule.window)
        res.limits["long_window"] = rule.long_window
        res.limits["long_used"] = sum(1 for pt in merged if pt.window == rule.long_window and pt.counted)
    return res


def _evaluate_anchors(check, points, tol, win):
    rule = check.rule
    anchors = [pt for pt in points if pt.offset is not None and pt.counted]
    med_all = float(np.median([pt.offset for pt in anchors])) if anchors else None
    ok_pts = [pt for pt in anchors if abs(pt.offset - med_all) <= tol] if anchors else []
    median = float(np.median([pt.offset for pt in ok_pts])) if ok_pts else None
    thirds = len({min(2, int(pt.pct * 3)) for pt in ok_pts})
    different, need = apart(ok_pts), needed(rule, points)
    jumps = find_jumps(anchors, rule)
    drift = find_drift(anchors, jumps, tol) if len(anchors) >= 4 else 0.0
    big_jump = rule.max_jump is not None and any(abs(j["size"]) > rule.max_jump and j["consistent"] for j in jumps)
    reason = None
    if len(anchors) < rule.min_points:
        reason = "few_anchors"
    elif big_jump:
        reason = "jump"                     # two parts, each consistent: more telling than "inconsistent"
    elif len(ok_pts) < max(rule.min_points, int(ceil(rule.min_share * len(anchors)))):
        reason = "inconsistent"
    elif different < need:
        reason = "few_anchors"
    elif rule.max_drift is not None and drift > rule.max_drift:
        reason = "drift"
    elif thirds < rule.min_thirds:
        reason = "spread"
    elif rule.max_median is not None and abs(median) > rule.max_median:
        reason = "offset"
    limits = {"min_points": need, "min_share": rule.min_share, "min_psr": rule.min_quality,
              "max_median": rule.max_median, "max_jump": rule.max_jump, "warn_jump": rule.warn_jump,
              "max_drift": rule.max_drift, "drift": round(drift, 5), "min_thirds": rule.min_thirds, "window": win, "apart": different}
    return CheckResult(role=check.role, rule=rule.name, passed=reason is None, tol=tol, ok=len(ok_pts),
                       measured=len(anchors), median=median, points=points, jumps=jumps, total=len(points), reason=reason,
                       track=check.bad.idx, limits=limits)


def run_check(ctx, model, check, dur_good, dur_bad):
    """One check over the whole film (rule "legacy" = the desktop app's verify_sync_solution, "anchors…" = anchors)."""
    rule = check.rule
    if rule.anchors:
        return run_anchor_check(ctx, model, check, dur_good, dur_bad)
    win = rule.window
    tol = rule.tolerance(check.signal)
    tempo = model.tempo
    methods = list(check.methods) if check.methods else (["resample", "atempo"] if abs(1.0 - tempo) > 1e-6 else ["resample"])
    points = []
    for p in np.linspace(rule.span[0], rule.span[1], rule.points):
        t_g = dur_good * float(p)
        t_b = model.t_bad(t_g)
        if t_g + win > dur_good or t_b < 1.0 or (t_b + win * tempo) > dur_bad:
            continue
        best = None
        for m in methods:
            pt = measure_point(ctx, check.good, check.bad, model, t_g, win, check.signal, m, pct=float(p))
            if pt.offset is not None and (best is None or abs(pt.offset) < abs(best.offset)):
                best = pt
            if best is not None and abs(best.offset) <= tol:
                break
        if best is None:
            best = Point(pct=float(p), t_good=t_g, window=win, offset=None, quality=0.0, method=None)
        if rule.min_quality is not None and best.offset is not None and best.quality < rule.min_quality:
            best.counted = False
            best.note = "low_quality"
        points.append(best)
    measured = [pt for pt in points if pt.offset is not None and pt.counted]
    ok_pts = [pt for pt in measured if abs(pt.offset) <= tol]
    passed = len(measured) >= rule.min_points and len(ok_pts) >= max(rule.min_points, int(ceil(rule.min_share * len(measured))))
    median = float(np.median([pt.offset for pt in ok_pts])) if ok_pts else None
    return CheckResult(role=check.role, rule=rule.name, passed=passed, tol=tol, ok=len(ok_pts), measured=len(measured),
                       median=median, points=points, total=len(points), reason=None if passed else "inconsistent",
                       track=check.bad.idx)


def verify(ctx, model, checks, dur_good, dur_bad, label=""):
    """Runs all checks. passed = every check passed. Emits event verify.result per check."""
    results = []
    for ch in checks:
        r = run_check(ctx, model, ch, dur_good, dur_bad)
        ctx.emit("verify.result", label=label, check=r.to_dict())
        results.append(r)
    return Verification(passed=all(r.passed for r in results) and bool(results), checks=results)


def reference_check(good, bad, envelope=False, rule=RULE_ANCHORS, same_lang=None):
    """Check of the reference pair. Rule "legacy" measures like the desktop app (classic or envelope), anchors
    always the same way (the mode only says whether the pair has the same language: envelope = different languages)."""
    if rule.anchors:
        return Check(role="reference", good=good, bad=bad, signal=Signal(mix="auto", feature="anchor"), rule=rule,
                     same_lang=(not envelope) if same_lang is None else same_lang)
    return Check(role="reference", good=good, bad=bad, signal=Signal(feature="onset" if envelope else "raw"), rule=rule)


def added_checks(good, added, same_lang_good=None, rule=RULE_ADDED):
    """Checks of a track added from the dub file (8.5 point 3): always against the reference track of the good file
    (role "added"); when the good file keeps a track of the same language, also against it (role "dub_vs_dub" –
    the whole mix, precision of milliseconds, finds cuts in the dub; two tracks of one language in the output must
    agree anyway)."""
    sig = Signal(mix="auto", feature="anchor")
    same = (good.lang or "und") == (added.lang or "und") and (good.lang or "und") != "und"
    out = [Check(role="added", good=good, bad=added, signal=sig, rule=rule, same_lang=same)]
    if same_lang_good is not None and (same_lang_good.path, same_lang_good.idx) != (good.path, good.idx):
        out.append(Check(role="dub_vs_dub", good=same_lang_good, bad=added, signal=sig, rule=rule, same_lang=True))
    return out
