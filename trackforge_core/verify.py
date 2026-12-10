"""Verification measurement over the whole film: which pair of tracks is checked (Check) and when the check passes
(Rule). In 0.35.0-dev.2 there is one check of the reference pair with the rule of the desktop app; later versions
add checks of the added track and a rule of anchors with a robust quality without changing callers.
"""
from dataclasses import asdict, dataclass, field
from math import ceil

import numpy as np

from .measure import Point, Signal, Track, measure_point


@dataclass(frozen=True)
class Rule:
    """When a check passes. tol None = 80 ms classic / 120 ms envelope (as the desktop app).
    min_quality: anchors only (dev.3) – points below it do not count."""
    name: str = "legacy"
    window: float = 40.0
    points: int = 8
    span: tuple = (0.05, 0.95)
    tol: float = None
    min_points: int = 4
    min_share: float = 0.75
    min_quality: float = None

    def tolerance(self, signal):
        if self.tol is not None:
            return self.tol
        return 0.12 if signal.envelope else 0.08


@dataclass(frozen=True)
class Check:
    """What is checked: role "reference" = the pair the sync was measured on. (dev.3: "added", "dub_vs_dub")"""
    role: str
    good: Track
    bad: Track
    signal: Signal = Signal()
    rule: Rule = Rule()
    methods: tuple = None      # None = resample + atempo when tempo ≠ 1, else resample (as the desktop app)


@dataclass
class CheckResult:
    role: str
    rule: str
    passed: bool
    tol: float
    ok: int
    measured: int
    median: float = None
    points: list = field(default_factory=list)
    jumps: list = field(default_factory=list)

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


def run_check(ctx, model, check, dur_good, dur_bad):
    """One check over the whole film (the desktop app's verify_sync_solution)."""
    rule = check.rule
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
                       median=median, points=points)


def verify(ctx, model, checks, dur_good, dur_bad, label=""):
    """Runs all checks. passed = every check passed. Emits event verify.result per check."""
    results = []
    for ch in checks:
        r = run_check(ctx, model, ch, dur_good, dur_bad)
        ctx.emit("verify.result", label=label, check=r.to_dict())
        results.append(r)
    return Verification(passed=all(r.passed for r in results) and bool(results), checks=results)


def reference_check(good, bad, envelope=False, rule=Rule()):
    """The check of the desktop app: the reference pair, classic or envelope."""
    return Check(role="reference", good=good, bad=bad, signal=Signal(feature="onset" if envelope else "raw"), rule=rule)
