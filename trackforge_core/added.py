"""Is a track added from the dub file in sync with the good film? (0.35.0-dev.9)

A direct measurement against the good film decides whenever it says anything clear. Only when it does not (another mix of the
original), the track is compared with the reference track of its own file, which shares the music and the effects with it: the
two files are already known to fit together, so dub → original of its file → good film.

  fits          verified; via = "direct" or "dub_file" (over the reference track of its own file)
  offset        verified after the constant offset of this one track was added to its delay (extra)
  drifts, jumps the offset changes along the film smoothly / in steps
  contradiction the places measured directly against the good film say something else than its own file
  unmeasurable  too few clear places, nothing is known
"""
from dataclasses import asdict, dataclass, field, replace

import numpy as np

from .measure import Model, Signal
from .verify import RULE_ADDED, Check, added_checks, verify

FITS, OFFSET, DRIFTS, JUMPS, CONTRADICTION, UNMEASURABLE = "fits", "offset", "drifts", "jumps", "contradiction", "unmeasurable"
VIA_DIRECT, VIA_DUB_FILE = "direct", "dub_file"
GOOD_FILM, OWN_FILE = "good", "own"
ROLE_OWN = "added_vs_bad_ref"
# the only evidence then, and both tracks share the music and the effects: more places are wanted, in the whole film
RULE_OWN = replace(RULE_ADDED, name="anchors_own", min_points=6, min_thirds=3)
STEP = 0.10                   # s between neighbouring places: a jump, less is a drift
SAME = 0.5                    # share of neighbouring places that agree: then the places say something, else it is scatter
AGREE = 0.08                  # s, estimates of one offset by different measurements


@dataclass
class AddedTrack:
    """What is known about one added track. extra: seconds to add to the delay of this track only."""
    track: int
    lang: str = "und"
    ok: bool = False
    verdict: str = UNMEASURABLE
    via: str = None
    extra: float = 0.0
    where: str = None         # against what a drift, a jump… was seen: the good film or the track's own file
    # a lossless repair (repair.py): the new track, its delay in the film, silent frames put in and frames left out
    repaired: bool = False
    path: str = None
    delay_ms: int = None
    inserted: int = 0
    dropped: int = 0
    edits: list = field(default_factory=list)
    share: float = None
    unsure: list = field(default_factory=list)    # stretches [{"from", "to", "jump"}] to be heard: a jump is somewhere there (then ok = False)
    repair_error: str = None
    repair_detail: str = ""
    base: Check = field(default=None, repr=False, compare=False)       # the check that saw the drift or the jumps

    def to_dict(self):
        d = asdict(replace(self, base=None))
        del d["base"]
        return d


def clear_places(check):
    return sorted((p for p in check.points if p.offset is not None and p.counted), key=lambda p: p.t_good)


def agreement(places, tol):
    """Share of neighbouring clear places that agree with each other. Scattered (wrong) places do not, a drifting or a
    jumping track does nearly everywhere."""
    if len(places) < 4:
        return 0.0
    d = np.abs(np.diff([p.offset for p in places]))
    return float(np.mean(d <= tol))


def constant(check):
    """Is the offset the same in all thirds of the film? None = some part of the film says nothing."""
    p = clear_places(check)
    parts = [[x.offset for x in p if min(2, int(x.pct * 3)) == k] for k in range(3)]
    if len(p) < 5 or not all(parts):
        return None
    med = [float(np.median(x)) for x in parts]
    return max(med) - min(med) <= check.tol


def shape(check):
    """fits, offset, drifts, jumps, or None = the check says nothing clear."""
    if check.passed:
        return FITS
    if check.reason == "offset":
        return {True: OFFSET, False: DRIFTS, None: None}[constant(check)]
    if check.reason in ("jump", "drift"):
        return JUMPS if check.reason == "jump" else DRIFTS
    p = clear_places(check)
    if check.reason != "inconsistent" or agreement(p, check.tol) < SAME:
        return None
    o = [x.offset for x in p]
    for k in range(1, len(o) - 2):
        if abs(o[k + 1] - o[k]) > STEP and abs(o[k] - o[k - 1]) <= check.tol and abs(o[k + 2] - o[k + 1]) <= check.tol:
            return JUMPS
    return DRIFTS


def against(check, estimate):
    """Do the few clear places of an unclear check agree on another offset than the estimate?"""
    o = np.array([p.offset for p in clear_places(check)])
    if len(o) < 2:
        return False
    near = [int(np.sum(np.abs(o - x) <= check.tol)) for x in o]
    n = int(np.argmax(near))
    centre = float(np.median(o[np.abs(o - o[n]) <= check.tol]))
    return (near[n] >= max(2, 0.25 * len(o)) and abs(centre - estimate) > AGREE
            and near[n] > int(np.sum(np.abs(o - estimate) <= check.tol)))


def judge(ctx, good, bad, track, same_lang_good, model, dur_good, dur_bad, own=True, refine=False):
    """Checks one added track. bad: the reference track of the dub file; own: may the track be compared with it (only when the
    reference pair does not itself drift or jump); refine: the delay comes from the picture, so also a small offset of the sound is added.
    Returns (AddedTrack, checks that were made)."""
    res = AddedTrack(track.idx, track.lang)
    checks = verify(ctx, model, added_checks(good, track, same_lang_good), dur_good, dur_bad, label="added").checks
    shapes = [shape(c) for c in checks]
    for s in (JUMPS, DRIFTS):
        if s in shapes:
            k = max((i for i, x in enumerate(shapes) if x == s), key=lambda i: checks[i].measured)
            res.verdict, res.where, res.base = s, GOOD_FILM, added_checks(good, track, same_lang_good)[k]
            return res, checks
    est = [c.median for c, s in zip(checks, shapes) if s in (FITS, OFFSET)]      # the direct ones first
    direct = bool(est)
    unclear = [c for c, s in zip(checks, shapes) if s is None]
    chain = None
    if unclear and own and (track.path, track.idx) != (bad.path, bad.idx):
        same = (bad.lang or "und") == (track.lang or "und") and (bad.lang or "und") != "und"
        chain = Check(role=ROLE_OWN, good=bad, bad=track, signal=Signal(mix="auto", feature="anchor"), rule=RULE_OWN, same_lang=same)
        c = verify(ctx, Model(1.0, 0.0), [chain], dur_bad, dur_bad, label="added").checks[0]
        checks.append(c)
        s = shape(c)
        if s in (JUMPS, DRIFTS):
            res.verdict, res.where, res.base = s, OWN_FILE, chain
            return res, checks
        if s in (FITS, OFFSET):
            est.append(c.median / model.tempo)          # in the time of the good film
        else:
            chain = None
    if not est or (unclear and chain is None):
        return res, checks
    if max(est) - min(est) > AGREE or any(against(c, est[0]) for c in unclear):
        res.verdict, res.where = CONTRADICTION, GOOD_FILM
        return res, checks
    res.via = VIA_DUB_FILE if unclear else VIA_DIRECT
    if all(s is None or s == FITS for s in shapes) and abs(est[0]) <= (0.015 if refine else RULE_ADDED.max_median):
        res.ok, res.verdict = True, FITS
        return res, checks
    # the same offset in the whole film: it belongs to the delay of this track, and the result is measured again
    extra = round(est[0], 4)
    again = []
    if direct:
        again += verify(ctx, Model(model.tempo, model.delay + extra), [
            k for k, s in zip(added_checks(good, track, same_lang_good), shapes) if s is not None], dur_good, dur_bad, label="corrected").checks
    if chain is not None:
        again += verify(ctx, Model(1.0, extra * model.tempo), [chain], dur_bad, dur_bad, label="corrected").checks
    res.ok = all(c.passed for c in again)
    res.verdict, res.extra = OFFSET, extra if res.ok else 0.0
    return res, checks + again


def replaced(checks, result):
    """Marks the failed checks of a verified track: something stronger decided instead of them."""
    for c in checks:
        if result.ok and not c.passed:
            c.replaced = True
