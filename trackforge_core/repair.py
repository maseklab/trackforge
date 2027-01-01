"""Lossless repair of an added dub that drifts or jumps against the good film (0.35.0-dev.9).

The offset of the dub is measured all along the film (one continuous decoding of both tracks, pieces of 16 s every 4 s). Then
whole frames of AC-3 / E-AC-3 (32 ms) are left out or silent ones are put in, in quiet places, so that the dub never is further
than about a frame from where it belongs. Every other frame stays bit by bit as it was. The finished track is measured
again over the whole film, and a track that does not fit is not used.

Where the offset jumps, the change belongs to the very place of the jump. It is looked for by the sound waves (without the
centre channel) and by short envelopes. When the film says nothing there for a while (only speech, which every language has its
own), the place is a guess: the stretch is reported (Repair.unsure) and the track is not taken for verified.

Missing scenes are not filled: a jump over MAX_JUMP is another cut of the film, not a badly timed dub.
"""
import os
import shutil
import uuid
from dataclasses import dataclass, field, replace

import numpy as np

from . import gap
from .added import DRIFTS, JUMPS, OWN_FILE, ROLE_OWN, RULE_OWN, shape
from .context import ToolError
from .dsp import ENV_STEP_FINE, SR_MEASURE, noise_envelope, onset_envelope, xcorr_peak
from .measure import ANCHOR_MIN_PSR, Model, Track, channel_mixes, pair_signals, stream_info
from .mux import TIMELINE_FILTER, temp_folder
from .probe import get_duration
from .verify import Check, added_checks, run_check

FRAME_S = gap.FRAME / 48000                  # 32 ms
RATE = SR_MEASURE // ENV_STEP_FINE           # values of an envelope per second
WINDOW, HOP, LONG = 16.0, 4.0, 45.0          # s; LONG = second try of an unclear place
REACH = 1.5                                  # s around the known delay
MAX_JUMP = 1.0                               # s
MIN_JUMP = 0.045                             # s between two steady parts; less is treated as a drift
MAX_HOLE = 600.0                             # s without a single clear place
MIN_CLEAR = 12                               # clear places needed
FIT, FIT_SHARE = 0.040, 0.90                 # the finished track: this share of the places within 40 ms
MAX_EDITS = 80
READ_RATE = 8000
# the place of a jump
WAVE, WAVE_HOP, WAVE_PSR = 2.0, 0.5, 6.5     # s, s; noise gives 4–5
SHORT, SHORT_HOP = 8.0, 1.0                  # s; envelopes in a shorter piece than for the curve
AROUND = 12.0                                # s looked at before and after the stretch where the jump has to be
RUN = {WAVE: (4.0, 1.5, WAVE_HOP), SHORT: (12.0, 2.0, SHORT_HOP)}     # places count only in a row: (it is at least this long,
#                                              holes at most this long, step), s; one event is seen by all pieces around it, so
#                                              a row has to be longer than a piece
DENSE = 0.75                                 # share of the pieces that agree at both ends of a row
MARGIN = SHORT                               # s added to both sides of a reported stretch: a whole piece may be mistaken
UNSURE, UNSURE_JUMP = 4.0, 0.080             # s of sound that may be on the wrong side; smaller jumps are not worth a warning
QUIET = -50.0                                # dB


class RepairError(Exception):
    """code: format, tempo, few_places, hole, cut, too_many, read_error, frames, check"""

    def __init__(self, code, detail=""):
        self.code, self.detail = code, detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass
class Sound:
    """Envelopes of a whole track on the timeline of the container, and how loud every 32 ms are (dB)."""
    env: dict
    level: np.ndarray
    pcm: str = None                          # the decoded track (READ_RATE, int16), kept only when it is asked for
    channels: int = 0

    def piece(self, t, size):
        """size seconds from the time t, zeros outside of the track."""
        a, n = int(round(t * READ_RATE)), int(round(size * READ_RATE))
        out = np.zeros((n, self.channels))
        width = 2 * self.channels
        lo, hi = max(0, a), min(os.path.getsize(self.pcm) // width, a + n)
        if hi > lo:
            with open(self.pcm, "rb") as fh:
                fh.seek(lo * width)
                out[lo - a:hi - a] = np.frombuffer(fh.read((hi - lo) * width), dtype=np.int16).reshape(-1, self.channels)
        return out


@dataclass
class Repair:
    path: str
    delay_ms: int
    inserted: int = 0
    dropped: int = 0
    edits: list = field(default_factory=list)      # [{"t": s in the good film, "frames": +in / −out, "level": dB}]
    curve: list = field(default_factory=list)      # [(s in the good film, offset in s)]
    share: float = 0.0                             # of the places of the finished track within 40 ms
    checked: int = 0
    unsure: list = field(default_factory=list)     # [{"from", "to": s in the good film, "jump": s}]: the place of a jump is a guess there


# ---------------------------------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------------------------------
def read_sounds(ctx, tracks, tmp, keep=False):
    """Whole tracks [(Track, extra FFmpeg output or None)] decoded once: a file with two of them is read once. Returns [Sound];
    keep: the decoded tracks stay in tmp (Sound.pcm)."""
    files, by_path = [], {}
    for n, (t, more) in enumerate(tracks):
        files.append(os.path.join(tmp, f"pcm_{uuid.uuid4().hex[:6]}.raw"))
        by_path.setdefault(t.path, []).append((n, t, more))
    seen = os.path.join(tmp, "progress.txt")
    for k, (path, items) in enumerate(by_path.items()):
        if os.path.exists(seen):
            os.remove(seen)
        cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", seen, "-copyts", "-i", path]
        for n, t, more in items:
            cmd += ["-map", f"0:{t.idx}", "-af", TIMELINE_FILTER, "-ar", str(READ_RATE), "-c:a", "pcm_s16le", "-f", "s16le", files[n], *(more or ())]
        with ctx.span(k / len(by_path), (k + 1) / len(by_path)):
            ctx.run(cmd, tick=ctx.watch_ffmpeg(seen, get_duration(ctx, path)))
    out = []
    for (t, _more), f in zip(tracks, files):
        channels = stream_info(ctx, t)[0]
        s = _sound(ctx, f, channels)
        if keep:
            s.pcm, s.channels = f, channels
        else:
            os.remove(f)
        out.append(s)
    return out


def _sound(ctx, path, channels, piece=60):
    """The envelopes of a decoded track, minute by minute (a film of 5.1 has hundreds of MB)."""
    size = 2 * channels
    total = os.path.getsize(path) // size
    parts, level = {}, []
    n, lead = piece * READ_RATE, READ_RATE            # every piece begins a second earlier: an onset needs what was before it
    with open(path, "rb") as fh:
        for a in range(0, total, n):
            ctx.check()
            b, before = min(total, a + n), min(a, lead)
            fh.seek((a - before) * size)
            x = np.frombuffer(fh.read((b - a + before + 256) * size), dtype=np.int16).reshape(-1, channels).astype(np.float64)
            cells, skip = (b - a) // ENV_STEP_FINE, before // ENV_STEP_FINE
            mixes = channel_mixes(x)
            for name in ("full", "no_center", "side"):
                e = onset_envelope(mixes[name], step=ENV_STEP_FINE)[skip:skip + cells] if name in mixes else None
                parts.setdefault(name, []).append(np.zeros(cells) if e is None else np.pad(e, (0, cells - len(e))))
            e = noise_envelope(mixes["full"])
            e = np.zeros(cells) if e is None else e[skip:skip + cells]
            parts.setdefault("noise", []).append(np.pad(e, (0, cells - len(e))))
            own = x[before:before + (b - a)]
            m = len(own) // 256
            rms = np.sqrt(np.max(np.mean(own[:m * 256].reshape(m, 256, channels) ** 2, axis=1), axis=1))
            level.append(20 * np.log10(np.maximum(rms, 0.5) / 32768))
    env = {k: np.concatenate(v) if v else np.zeros(0) for k, v in parts.items()}
    return Sound({k: v for k, v in env.items() if np.any(v)}, np.concatenate(level) if level else np.zeros(0))


def _piece(e, a, n):
    """n values from the position a, zeros outside of the track."""
    out = np.zeros(n)
    lo, hi = max(0, a), min(len(e), a + n)
    if hi > lo:
        out[lo - a:hi - a] = e[lo:hi]
    return out


def curve(ctx, ref, dub, delay, same_lang):
    """[(middle of the piece in the time of the reference, offset against the delay)] of the clear places that also agree
    with their neighbours, and how many places were tried."""
    names = pair_signals(ref.env, dub.env, same_lang)
    names = [n for n in names if n in ref.env and n in dub.env]
    end = min(len(ref.level) * FRAME_S, len(dub.level) * FRAME_S + delay)
    base = int(round(delay * RATE))
    left = base / RATE - delay
    got, tried = [], 0
    t = max(0.0, delay)
    while t + WINDOW <= end:
        ctx.check()
        tried += 1
        for w in (WINDOW, LONG):
            a, n = int(round((t + WINDOW / 2 - w / 2) * RATE)), int(w * RATE)
            best = max((xcorr_peak(_piece(ref.env[k], a, n), _piece(dub.env[k], a - base, n), RATE, max_lag=REACH) for k in names),
                       key=lambda v: v[1], default=(None, 0.0, 0.0))
            if best[0] is not None and best[1] >= ANCHOR_MIN_PSR:
                got.append((t + WINDOW / 2, best[0] + left))
                break
        t += HOP
    keep = []
    for i, (t, o) in enumerate(got):
        near = [x[1] for x in got[max(0, i - 3):i] + got[i + 1:i + 4]]
        if sum(abs(x - o) <= 0.030 for x in near) >= 2:
            keep.append((t, o))
    return keep, tried


def parts_of(points):
    """Steady parts of the curve (lists of points); between two of them the offset jumps."""
    parts, cur = [], [points[0]]
    for p in points[1:]:
        if abs(p[1] - np.median([x[1] for x in cur[-5:]])) > MIN_JUMP:
            parts.append(cur)
            cur = []
        cur.append(p)
    parts.append(cur)
    solid = [p for p in parts if len(p) >= 3]
    out = solid[:1]
    for p in solid[1:]:                                # what is left between two parts with the same offset joins them
        if abs(np.median([x[1] for x in p[:5]]) - np.median([x[1] for x in out[-1][-5:]])) <= MIN_JUMP:
            out[-1] = out[-1] + p
        else:
            out.append(p)
    return out


def jump_hits(ref, dub, delay, a, b, lo, hi, same_lang):
    """Places between lo and hi (time of the reference) where the sound clearly says that the offset is a or b:
    [(time, 0 = a / 1 = b, s of sound it was measured on)]. Clearly = the best match of all within a second is at that offset."""
    near = min(0.045, abs(a - b) / 2.5)
    mid, reach = (a + b) / 2, 1.0 + abs(a - b) / 2
    hits = []

    def note(t, offset, quality, need, size):
        if offset is not None and quality >= need:
            for k, o in enumerate((a, b)):
                if abs(offset - o) <= near:
                    hits.append((t, k, size))
    if ref.pcm and dub.pcm:
        t, n = lo, int(WAVE * READ_RATE)
        while t + WAVE <= hi:
            x, y = channel_mixes(ref.piece(t, WAVE)), channel_mixes(dub.piece(t - delay - mid - reach, WAVE + 2 * reach))
            best = (0.0, None)
            for k in pair_signals(x, y, same_lang):
                if k not in x or k not in y:
                    continue                                          # (noise is an envelope, not a wave)
                size = 1 << int(np.ceil(np.log2(len(y[k]) + n)))
                u, v = np.fft.rfft(x[k], size), np.fft.rfft(y[k], size)
                # every frequency weighs the same: speech is a few strong tones, which match each other at many offsets
                r = np.abs(np.fft.irfft(v * np.conj(u) / (np.abs(u) * np.abs(v) + 1e-6), size)[:len(y[k]) - n + 1])
                i = int(np.argmax(r))
                q = float(r[i] / (np.sqrt(np.mean(r * r)) + 1e-12))
                if q > best[0]:
                    best = (q, mid + reach - i / READ_RATE)
            note(t + WAVE / 2, best[1], best[0], WAVE_PSR, WAVE)
            t += WAVE_HOP
    t, n = lo, int(SHORT * RATE)
    base = int(round((delay + mid) * RATE))
    while t + SHORT <= hi:
        i = int(round(t * RATE))
        best = max((xcorr_peak(_piece(ref.env[k], i, n), _piece(dub.env[k], i - base, n), RATE, max_lag=reach)
                    for k in pair_signals(ref.env, dub.env, same_lang) if k in ref.env and k in dub.env), key=lambda v: v[1], default=(None, 0.0, 0.0))
        note(t + SHORT / 2, None if best[0] is None else best[0] + base / RATE - delay, best[1], ANCHOR_MIN_PSR, SHORT)
        t += SHORT_HOP
    return sorted(hits)


def _dense(row, long, step):
    """The row without its thin ends: a chance match just after a jump must not make the row before the jump longer."""
    need = DENSE * (long / step + 1)
    while row and sum(row[-1] - long - 1e-6 <= x for x in row) < need:
        row = row[:-1]
    while row and sum(x <= row[0] + long + 1e-6 for x in row) < need:
        row = row[1:]
    return row if row and row[-1] - row[0] >= long else []


def jump_between(hits, lo, hi):
    """(from, to): the jump is somewhere between these times – after the last place that says the offset before it and before the
    first one that says the offset after it. Only places in a row count: where the film says something, nearly every piece
    does. Here and there a piece of speech matches by chance (all languages have their pauses at the same time), and every
    piece that overlaps it sees the same."""
    solid = []
    for k in (0, 1):
        for n, (long, hole, step) in RUN.items():
            row = []
            for t in [t for t, j, m in hits if (j, m) == (k, n)] + [None]:
                if row and (t is None or t - row[-1] > hole):
                    solid += [(x, k) for x in _dense(row, long, step)]
                    row = []
                row.append(t)
    solid.sort()
    if not solid:
        return lo, hi
    before = np.concatenate([[0], np.cumsum([k == 0 for _t, k in solid])])
    after = np.concatenate([np.cumsum([k == 1 for _t, k in solid][::-1])[::-1], [0]])
    n = int(np.argmax(before + after))
    return (solid[n - 1][0] if n else lo), (solid[n][0] if n < len(solid) else hi)


def jump_place(ref, dub, delay, a, b, lo, hi, same_lang):
    """Where between lo and hi (time of the reference) the offset changes from a to b: the split where the sound before it fits
    with a and the sound after it with b best."""
    i, n = int(lo * RATE), int((hi - lo) * RATE)
    gain = np.zeros(n)
    for k in pair_signals(ref.env, dub.env, same_lang):
        if k not in ref.env or k not in dub.env:
            continue
        r = _piece(ref.env[k], i, n)
        x, y = (_piece(dub.env[k], i - int(round((delay + o) * RATE)), n) for o in (a, b))
        r, x, y = ((v - v.mean()) / (v.std() + 1e-9) for v in (r, x, y))
        gain += np.clip(r * x, -5, 25) - np.clip(r * y, -5, 25)
    total = np.concatenate([[0.0], np.cumsum(gain)])
    return lo + int(np.argmax(total)) / RATE


# ---------------------------------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------------------------------
def wanted(ref, dub, delay, points, same_lang):
    """The whole shift (delay + offset) for any time of the dub: function, plus the jumps [(time in the dub, before, after, from,
    to)]: the jump is somewhere from–to (time of the reference)."""
    if len(points) < MIN_CLEAR:
        raise RepairError("few_places", str(len(points)))
    parts = parts_of(points)
    if not parts:
        raise RepairError("few_places", "0")
    flat = [p for x in parts for p in x]
    end = min(len(ref.level) * FRAME_S, len(dub.level) * FRAME_S + delay)
    edges = [max(0.0, delay)] + [p[0] for p in flat] + [end]
    hole = max(b - a for a, b in zip(edges, edges[1:]))
    if hole > MAX_HOLE:
        raise RepairError("hole", f"{hole / 60:.0f}")
    lines, jumps = [], []
    for k, part in enumerate(parts):
        t, o = np.array([p[0] for p in part]), np.array([p[1] for p in part])
        o = np.array([np.median(o[max(0, i - 4):i + 5]) for i in range(len(o))])
        # the time of the reference → the time of the dub
        lines.append((t - delay - o, delay + o))
        if k:
            before, after = float(np.median([p[1] for p in parts[k - 1][-5:]])), float(np.median([p[1] for p in part[:5]]))
            if abs(after - before) > MAX_JUMP:
                raise RepairError("cut", f"{after - before:+.2f}")
            # an unclear place is measured on LONG: its middle may be behind the jump although most of its sound is before it
            lo, hi = max(0.0, parts[k - 1][-1][0] - LONG / 2), min(end, part[0][0] + LONG / 2)
            a = max(lo - AROUND, parts[k - 1][0][0] - WINDOW / 2, 0.0)
            b = min(hi + AROUND, part[-1][0] + WINDOW / 2, end)
            lo, hi = max(lo, a), min(hi, b)
            since, until = jump_between(jump_hits(ref, dub, delay, before, after, a, b, same_lang), lo, hi)
            at = jump_place(ref, dub, delay, before, after, since, until, same_lang) if until - since > 2 / RATE else (since + until) / 2
            jumps.append((at - delay - before, before, after, since, until))

    def shift(u):
        u = np.asarray(u, dtype=float)
        k = np.searchsorted([j[0] for j in jumps], u, side="right")
        out = np.zeros(len(u))
        for n, (x, y) in enumerate(lines):
            out[k == n] = np.interp(u[k == n], x, y)
        return out
    return shift, jumps


def unsure_places(dub, delay, jumps):
    """Jumps whose place is a guess: more than UNSURE seconds of the dub that are not quiet may be on the wrong side of it."""
    out = []
    for _u, before, after, since, until in jumps:
        shift = delay + (before + after) / 2
        a, b = (max(0, int((x - shift) / FRAME_S)) for x in (since, until))
        loud = float(np.count_nonzero(dub.level[a:b] > QUIET)) * FRAME_S
        if abs(after - before) >= UNSURE_JUMP and loud > UNSURE:
            out.append({"from": round(max(0.0, since - MARGIN), 1), "to": round(until + MARGIN, 1), "jump": round(after - before, 3)})
    return out


def plan(times, level, shift):
    """Which place in the result every frame gets. times: s of the frames in the dub, level: dB of each. Returns (time of place 0 in
    s, less than a frame; place of every frame). Place n is n frames later, in the time of the reference. The places follow the wanted shift; a change costs less where it is
    quiet, being far from the wanted place costs more and more."""
    n = len(times)
    first = times[0]
    slot = np.round((times - first) / FRAME_S).astype(int)            # a gap in the container is a gap in the sound
    target = times + shift(times + FRAME_S / 2)
    cell = 16                                                         # frames, about half a second
    cells = -(-n // cell)
    loud = np.array([level[c * cell:(c + 1) * cell].min() for c in range(cells)])
    floor = float(np.percentile(level, 3))
    change = 3.0 + 0.6 * np.clip(loud - floor, 0, 45)
    best = None
    for sync in np.arange(0.0, FRAME_S, 0.004):
        want = (target - sync) / FRAME_S - slot
        mean = np.array([want[c * cell:(c + 1) * cell].mean() for c in range(cells)])
        lo, hi = int(np.floor(mean.min())) - 1, int(np.ceil(mean.max())) + 1
        ks = np.arange(lo, hi + 1)
        off = np.abs(mean[:, None] - ks[None, :]) * FRAME_S
        cost = cell * FRAME_S * (0.05 * (off / 0.02) ** 2 + 5.0 * np.maximum(0.0, off - 0.030) / 0.01)
        total = cost[0].copy()
        back = np.zeros((cells, len(ks)), dtype=int)
        own = np.arange(len(ks))
        for c in range(1, cells):
            m = int(np.argmin(total))
            stay = total <= total[m] + change[c]
            back[c] = np.where(stay, own, m)
            total = np.where(stay, total, total[m] + change[c]) + cost[c]
        end = int(np.argmin(total))
        if best is None or total[end] < best[0] - 1e-9:
            path = [end]
            for c in range(cells - 1, 0, -1):
                path.append(back[c][path[-1]])
            best = (float(total[end]), float(sync), ks[np.array(path[::-1])])
    _cost, sync, state = best
    k = np.repeat(state, cell)[:n]
    moves = []                                                        # changes right after each other are one change
    for c in np.nonzero(np.diff(state))[0] + 1:
        if moves and c - moves[-1][1] <= 4:
            moves[-1][1] = int(c)
        else:
            moves.append([int(c), int(c)])
    for c, last in moves:                                             # the exact frame: the quietest one around
        d = int(state[last] - state[c - 1])
        run = max(1, -d)
        a, b = max(1, (c - 1) * cell), min(n - run, (c + 1) * cell)
        if b <= a:
            continue
        noise = [level[max(0, i - 1):i + run].max() + 0.02 * abs(i - c * cell) for i in range(a, b)]
        i = a + int(np.argmin(noise))
        k[a:i] = state[c - 1]
        k[i:max(i, min(n, (last + 1) * cell))] = state[last]
    return sync, slot + k


def layout(places):
    """Frames of the result from the places: [index of a frame of the dub, or −1 = silent], place of the first one."""
    keep, last = [], None
    first = None
    for i, p in enumerate(places):
        if p < 0:
            continue                                                  # before the beginning of the film
        if last is None:
            first = last = int(p)
        elif p <= last:
            continue
        else:
            keep += [-1] * int(p - last - 1)
            last = int(p)
        keep.append(i)
    return keep, first or 0


# ---------------------------------------------------------------------------------------------------
# The track
# ---------------------------------------------------------------------------------------------------
def supported(start):
    """AC-3 and E-AC-3 without Atmos, at 48 kHz: only there a silent frame of the same kind can be put in between."""
    return start.method == gap.JOIN and start.rate == 48000


def repair_track(ctx, ref, dub, delay, tmp, same_lang=False, name="dub"):
    """Repairs one track. ref: the track it has to follow (the good film, or the original of the dub's own file), delay: s to add
    to the time of the dub to get the time of the reference. The result belongs to the time of the reference. Returns Repair."""
    s = next((x for x in gap.starts(ctx, dub.path, {dub.idx})), None)
    if s is None or not supported(s):
        raise RepairError("format", s.codec if s else "")
    raw, seen = os.path.join(tmp, f"{name}.{s.codec}"), os.path.join(tmp, f"{name}_packets.txt")
    more = ["-map", f"0:{dub.idx}", "-c", "copy", "-f", s.codec, raw, "-map", f"0:{dub.idx}", "-c", "copy", "-f", "framemd5", seen]
    ctx.emit("repair.read", idx=dub.idx, lang=dub.lang)
    try:
        with ctx.span(0.0, 0.8):
            a, b = read_sounds(ctx, [(ref, None), (dub, more)], tmp, keep=True)
    except ToolError as e:
        raise RepairError("read_error", str(e)[-300:]) from e
    from .dts.proof import _parse_framemd5
    packets = _parse_framemd5(seen)
    if not packets or os.path.getsize(raw) != sum(p[1] for p in packets):
        raise RepairError("read_error", "packets")
    points, tried = curve(ctx, a, b, delay, same_lang)
    ctx.emit("repair.curve", idx=dub.idx, clear=len(points), tried=tried, lo=min((p[1] for p in points), default=0.0),
             hi=max((p[1] for p in points), default=0.0))
    shift, jumps = wanted(a, b, delay, points, same_lang)
    unsure = unsure_places(b, delay, jumps)
    for x in (a, b):
        os.remove(x.pcm)
        x.pcm = None
    times = np.array([p[0] for p in packets], dtype=float)
    at = np.clip(np.round(times / FRAME_S).astype(int), 0, len(b.level) - 1)
    level = b.level[at]
    sync, places = plan(times, level, shift)
    keep, first = layout(places)
    sync_s = sync + first * FRAME_S
    used = np.array([i for i in keep if i >= 0])
    if len(used) < 0.9 * len(packets) or not len(used):
        raise RepairError("frames", f"{len(used)} / {len(packets)}")
    # edits inside of the film (frames before its beginning only move it)
    edits, pos = [], first
    silent = 0
    for i, j in zip(keep, keep[1:] + [None]):
        t = (pos - first) * FRAME_S + sync_s
        pos += 1
        if i < 0:
            silent += 1
        elif silent:
            edits.append({"t": round(t - silent * FRAME_S, 2), "frames": silent, "level": round(float(level[i]), 1)})
            silent = 0
        if i >= 0 and j is not None:
            nxt = j if j >= 0 else next((x for x in keep[pos - first:] if x >= 0), i + 1)
            if nxt - i > 1:
                edits.append({"t": round(t, 2), "frames": -(nxt - i - 1), "level": round(float(level[i + 1:nxt].max()), 1)})
    if len(edits) > MAX_EDITS:
        raise RepairError("too_many", str(len(edits)))
    out = _write(ctx, s, raw, packets, keep, tmp, name)
    res = Repair(out, int(round(sync_s * 1000)), sum(e["frames"] for e in edits if e["frames"] > 0), -sum(e["frames"] for e in edits if e["frames"] < 0),
                 edits, [(round(t, 1), round(o, 4)) for t, o in points], unsure=unsure)
    # the finished track, measured over the whole film again
    ctx.emit("repair.check", idx=dub.idx, inserted=res.inserted, dropped=res.dropped, edits=len(edits))
    done = read_sounds(ctx, [(Track(out, 0, dub.channels, dub.lang), None)], tmp)[0]
    again, tried2 = curve(ctx, a, done, res.delay_ms / 1000, same_lang)
    good = [p for p in again if abs(p[1]) <= FIT]
    res.checked, res.share = len(again), round(len(good) / len(again), 4) if again else 0.0
    if len(again) < max(MIN_CLEAR, 0.7 * len(points)) or res.share < FIT_SHARE:
        raise RepairError("check", f"{len(good)}/{len(again)}/{tried2}")
    ctx.progress(1.0)
    return res


def _write(ctx, s, raw, packets, keep, tmp, name):
    """The frames of the result one after another, in an MKA with the name and the flags of the source."""
    ends = np.concatenate([[0], np.cumsum([p[1] for p in packets])])
    sizes = [p[1] for p in gap._packets(ctx, gap._silence(ctx, s, 16, tmp), [0], tmp)[0]]        # one frame is too little for mkvmerge
    with open(os.path.join(tmp, f"silence.{s.codec}"), "rb") as fh:
        fh.seek(sum(sizes[:8]))
        quiet = fh.read(sizes[8])
    new, out = os.path.join(tmp, f"{name}_new.{s.codec}"), os.path.join(tmp, f"{name}_repaired.mka")
    with open(raw, "rb") as src, open(new, "wb") as dst:
        for i in keep:
            if i < 0:
                dst.write(quiet)
            else:
                src.seek(int(ends[i]))
                dst.write(src.read(int(packets[i][1])))
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", out, "--language", f"0:{s.lang}", "--track-name", f"0:{s.title}",
             "--commentary-flag", f"0:{int(s.comment)}", "--visual-impaired-flag", f"0:{int(s.vi)}", new])
    os.remove(new)
    os.remove(raw)
    got = gap._packets(ctx, out, [0], tmp)[0]
    if len(got) != len(keep) or any(i >= 0 and (g[1], g[2]) != (packets[i][1], packets[i][2]) for g, i in zip(got, keep)):
        raise RepairError("frames", "written frames differ")
    return out


# ---------------------------------------------------------------------------------------------------
# After sync.solve_sync
# ---------------------------------------------------------------------------------------------------
def wanted_tracks(sol):
    """Added tracks of a solution that a repair can help: they drift or jump."""
    return [t for t in sol.added if not t.ok and t.verdict in (DRIFTS, JUMPS) and t.base is not None]


def repair_added(ctx, sol, good, bad, added, dur_g, dur_b, folder):
    """Repairs the added tracks of a solution that drift or jump. The new tracks are written into folder; sol gets their paths
    and delays, and becomes verified when nothing else is wrong. A repaired track with a jump whose place is only a guess has
    unsure stretches, is not ok and the solution stays unverified. Returns True when something was repaired."""
    todo, changed = wanted_tracks(sol), False
    for n, t in enumerate(todo):
        track, same_good = next(a for a in added if a[0].idx == t.track)
        ctx.emit("repair.start", idx=t.track, lang=t.lang, where=t.where, verdict=t.verdict)
        bases = [(t.base, t.where)]
        if t.where != OWN_FILE and (track.path, track.idx) != (bad.path, bad.idx):      # the good film may say that it drifts, but not where exactly
            same = (bad.lang or "und") == (track.lang or "und") != "und"
            bases.append((Check(role=ROLE_OWN, good=bad, bad=track, signal=t.base.signal, rule=RULE_OWN, same_lang=same), OWN_FILE))
        for k, (base, where) in enumerate(bases):
            tmp = temp_folder(ctx, "tf_repair_")
            try:
                if abs(1.0 - sol.tempo) > 1e-6:
                    raise RepairError("tempo")
                with ctx.span((n + k / len(bases)) / len(todo), (n + (k + 1) / len(bases)) / len(todo)):
                    _repair_one(ctx, sol, t, good, track, same_good, base, where, dur_g, dur_b, folder, tmp)
                changed = True
                break
            except (RepairError, gap.GapError) as e:
                if k == 0:
                    t.repair_error, t.repair_detail = e.code, e.detail
                if e.code not in ("few_places", "hole"):
                    break
            except ToolError as e:
                t.repair_error, t.repair_detail = "tool", str(e)[-300:]
                break
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        ctx.emit("repair.result", **t.to_dict())
    if changed and all(t.ok for t in sol.added):
        sol.status, sol.message, sol.verification.passed = "verified", None, True
    return changed


def _repair_one(ctx, sol, t, good, track, same_good, base, where, dur_g, dur_b, folder, tmp):
    """One track repaired against base.good; what was found goes into t (added.AddedTrack)."""
    ref, own = base.good, where == OWN_FILE
    r = repair_track(ctx, ref, track, 0.0 if own else sol.delay, tmp, base.is_same_lang(), f"track_{t.track}")
    path = os.path.join(folder, os.path.basename(r.path))
    shutil.move(r.path, path)
    move = sol.delay if own else 0.0
    delay = int(round(r.delay_ms + move * 1000))
    for x in r.edits:
        x["t"] = round(x["t"] + move, 2)                              # in the time of the good film
    for x in r.unsure:
        x["from"], x["to"] = round(x["from"] + move, 1), round(x["to"] + move, 1)
    fixed = Track(path, 0, track.channels, track.lang)
    checks = [run_check(ctx, Model(1.0, r.delay_ms / 1000), replace(base, bad=fixed), dur_b if own else dur_g, get_duration(ctx, path))]
    for c in added_checks(good, fixed, same_good):
        if (c.good.path, c.good.idx) != (ref.path, ref.idx):
            checks.append(run_check(ctx, Model(1.0, delay / 1000), c, dur_g, get_duration(ctx, path)))
    for c in checks:
        c.track = t.track
        ctx.emit("verify.result", label="repaired", check=c.to_dict())
    if not checks[0].passed or any(shape(c) not in (None, "fits") for c in checks[1:]):
        raise RepairError("check", ", ".join(c.reason or "" for c in checks if not c.passed))
    for c in sol.verification.checks:
        if c.track == t.track and not c.passed and c.role not in ("reference", "picture"):
            c.replaced = True
    for c in checks[1:]:
        c.replaced = not c.passed
    sol.verification.checks += checks
    t.ok, t.repaired, t.path, t.delay_ms, t.inserted, t.dropped, t.edits, t.share = not r.unsure, True, path, delay, r.inserted, r.dropped, r.edits, r.share
    t.unsure, t.repair_error, t.repair_detail = r.unsure, None, ""
    t.where, t.via = where, "dub_file" if own else "direct"
