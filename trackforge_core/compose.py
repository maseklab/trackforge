"""A dub of another cut of the film put together so that it fits the good one (0.36.0-dev.3).

The map (align.find) says where every part of the film is in the dub. The parts are put one after another where they belong, what
the dub has on top is left out, and where it has nothing, the sound of the original is used (or silence). Every film gets one new
audio track in its own time.

  without encoding   AC-3 and E-AC-3 up to 5.1 that play at the right speed: whole frames (32 ms) are moved and stay bit by bit as
                     they were; the pieces of the original are encoded in the same format. A frame is at most 16 ms from where it
                     belongs.
  encoded            everything else, and every dub with another speed: the dub is decoded once, stretched, cut and joined with
                     short crossfades, and encoded as AC-3.

The sources are only read.
"""
import math
import os
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from fractions import Fraction

import numpy as np

from . import gap
from .context import ToolError
from .measure import exact_args, stream_info
from .mux import STRETCH_BITRATE, STRETCH_CODEC, TIMELINE_FILTER, TIMELINE_INPUT
from .probe import get_duration

DUB, ORIGINAL, SILENCE, REPEAT = "dub", "original", "silence", "repeat"
RATE = 48000
FRAME = gap.FRAME                            # samples of a frame of AC-3
FRAME_S = FRAME / RATE
CODEC_DELAY = 256                            # samples an AC-3 encoder puts in front
SMALL = 0.35                                 # s: a hole up to here gets a bit of the quiet sound around it
LEAST = 0.004                                # s: less is no hole
TAIL = 1.0                                   # s the dub may end before the film without being filled up
LEAD = 4                                     # frames encoded in front of a piece of the original and thrown away
FADE = 480                                   # samples of a crossfade (10 ms)
KEEP_TEMPO = 2e-5                            # a speed this near to 1 needs no encoding
GAIN_PLACES, GAIN_WINDOW, GAIN_MOST = 24, 10.0, 12.0
QUIET = -45.0                                # dB: sound that may be repeated
RESAMPLE, ATEMPO = "resample", "atempo"


class ComposeError(Exception):
    """code: no_map, no_original, format, read_error, frames, encode, check"""

    def __init__(self, code, detail=""):
        self.code, self.detail = code, detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass
class Piece:
    """What is heard in the film from a to b (s)."""
    a: float
    b: float
    kind: str = DUB
    delay: float = None                      # of a part of the dub: t_film = delay + t_dub / tempo

    @property
    def length(self):
        return self.b - self.a


@dataclass
class Composed:
    path: str
    delay_ms: int = 0
    lossless: bool = True
    codec: str = ""
    pieces: list = field(default_factory=list)
    gain: float = 0.0                        # dB added to the original
    filled: float = 0.0                      # s of the original
    left_out: float = 0.0                    # s of the dub that are not in the film
    frames: int = 0                          # of the dub, unchanged
    worst_ms: float = 0.0                    # how far a frame may be from its place

    def to_dict(self):
        return asdict(self)


def pieces(m, duration, fill=ORIGINAL, head=True, tail=True):
    """The whole film from 0 to its end as pieces. m: align.Map; fill: what is put where the dub has nothing."""
    out = []

    def hole(a, b, kind):
        if b - a > LEAST:
            out.append(Piece(a, b, kind))
    first = m.parts[0]
    hole(0.0, first.a, fill if head and first.a > SMALL else SILENCE)
    for k, p in enumerate(m.parts):
        b = min(p.b, duration)
        if b > p.a:
            out.append(Piece(p.a, b, DUB, p.delay))
        if k + 1 < len(m.parts):
            size = m.parts[k + 1].a - p.b
            hole(p.b, m.parts[k + 1].a, REPEAT if size <= SMALL else fill)
    last = out[-1]
    if tail and duration - last.b > TAIL:
        hole(last.b, duration, fill)
    return out


def needed(m, duration):
    """Is there anything to put together? One part that begins with the film (or with the dub) is an ordinary sync."""
    return len(m.parts) > 1


# ---------------------------------------------------------------------------------------------------
# Frames of AC-3 and E-AC-3
# ---------------------------------------------------------------------------------------------------
AC3_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640)


def header(data):
    """What the beginning of a frame says: {"codec", "size", "rate", "dialnorm", "blocks"}; None = this is no frame."""
    if len(data) < 8 or data[0] != 0x0B or data[1] != 0x77:
        return None
    bits = int.from_bytes(data[:12].ljust(12, b"\0"), "big")

    def take(at, n):
        return bits >> (96 - at - n) & ((1 << n) - 1)
    bsid = take(40, 5)
    if bsid <= 10:
        code, rate = take(34, 6), (48000, 44100, 32000, 0)[take(32, 2)]
        if code > 37 or not rate:
            return None
        kbit = AC3_RATES[code >> 1]
        size = kbit * 4 if rate == 48000 else 2 * (kbit * 96000 // rate + (code & 1)) if rate == 44100 else kbit * 6
        mode, at = take(48, 3), 51
        at += 2 * (bool(mode & 1 and mode != 1) + bool(mode & 4) + (mode == 2))
        return {"codec": "ac3", "size": size, "rate": rate, "dialnorm": take(at + 1, 5), "blocks": 6}
    if 11 <= bsid <= 16:
        part = take(32, 2)
        rate, blocks = ((48000, 44100, 32000)[part], (1, 2, 3, 6)[take(34, 2)]) if part < 3 else ((24000, 22050, 16000, 0)[take(34, 2)], 6)
        return {"codec": "eac3", "size": 2 * (take(21, 11) + 1), "rate": rate, "dialnorm": take(45, 5), "blocks": blocks, "dependent": take(16, 2) == 1}
    return None


def split(data):
    """Frames of a raw stream: [bytes]"""
    out, at = [], 0
    while at < len(data):
        h = header(data[at:at + 12])
        if h is None or at + h["size"] > len(data):
            break
        out.append(data[at:at + h["size"]])
        at += h["size"]
    return out


# ---------------------------------------------------------------------------------------------------
# The original for the holes
# ---------------------------------------------------------------------------------------------------
def _original_filter(layout, gain):
    return (f"aformat=sample_rates={RATE}:channel_layouts={layout}," + (f"volume={gain:.2f}dB," if abs(gain) >= 0.05 else "")
            + ("alimiter=limit=0.97:level=false:attack=3:release=50:latency=1," if gain > 0 else "") + "anull")


def _pcm(ctx, track, t, seconds, chain, channels):
    """float32 samples × channels of a track from the time t of the container, exactly; silence outside of it."""
    want = int(round(seconds * RATE))
    out = np.zeros((want, channels), np.float32)
    begin = max(0.0, t)
    skip = int(round((begin - t) * RATE))
    args = exact_args(ctx, track, begin, seconds - (begin - t)) if skip < want else None
    if args is None:
        return out
    pre, post, pad = args
    rc, data, err = ctx.run_raw([ctx.tools.ffmpeg, "-v", "error", "-nostdin", *pre, "-i", track.path, "-map", f"0:{track.idx}", "-af", chain, *post,
                                 "-c:a", "pcm_f32le", "-f", "f32le", "-"])
    if rc != 0:
        raise ComposeError("read_error", err.decode("utf-8", "ignore")[-300:])
    x = np.frombuffer(data[:len(data) // (4 * channels) * 4 * channels], np.float32).reshape(-1, channels)
    at = skip + int(round(pad * RATE))
    n = min(len(x), want - at)
    if n > 0:
        out[at:at + n] = x[:n]
    return out


def loudness_gain(ctx, dub, original, m, layout, channels):
    """dB to be added to the original so that it is as loud as the dub: both at the same places of the film."""
    places = []
    total = sum(p.b - p.a for p in m.parts)
    for p in m.parts:
        n = max(1, int(round(GAIN_PLACES * (p.b - p.a) / total)))
        for k in range(n):
            t = p.a + (k + 0.5) * (p.b - p.a) / n - GAIN_WINDOW / 2
            if t >= p.a and t + GAIN_WINDOW <= p.b:
                places.append((t, (t - p.delay) * m.tempo))
    chain = f"aformat=sample_rates={RATE}:channel_layouts={layout},highpass=f=120"
    found = []
    for t, u in places:
        x = _pcm(ctx, original, t, GAIN_WINDOW, chain, channels)
        y = _pcm(ctx, dub, u, GAIN_WINDOW * m.tempo, chain, channels)
        level = []
        for v in (x, y):
            n = len(v) // 4800
            e = np.sort((v[:n * 4800].reshape(n, 4800, channels) ** 2).mean(1).sum(1))[n // 2:]         # the louder half of it
            level.append(10 * math.log10(float(e.mean()) + 1e-10))
        if min(level) > -55:
            found.append(level[1] - level[0])
    if len(found) < 3:
        return 0.0
    return float(np.clip(np.median(found), -GAIN_MOST, GAIN_MOST))


# ---------------------------------------------------------------------------------------------------
# Whole frames
# ---------------------------------------------------------------------------------------------------
def can_keep(start, tempo):
    """May the frames of this track stay as they are? start: gap.Start"""
    return gap.JOIN == start.method and start.rate == RATE and start.channels <= 6 and abs(tempo - 1) <= KEEP_TEMPO


def _slots(times, parts):
    """Which place of the result (32 ms each) every frame of the dub gets: (time of place 0, {place: frame}, worst error in s).
    times: s of the frames, parts: pieces of the dub"""
    best = None
    chosen = [(p, np.flatnonzero((times + FRAME_S / 2 >= p.a - p.delay) & (times + FRAME_S / 2 < p.b - p.delay))) for p in parts]
    for sync in np.arange(0.0, FRAME_S, 0.001):
        err = [((times[i[0]] + p.delay - sync) / FRAME_S, len(i)) for p, i in chosen if len(i)]
        cost = sum(n * (x - round(x)) ** 2 for x, n in err)
        if best is None or cost < best[0] - 1e-12:
            best = (cost, float(sync))
    sync = best[1]
    place, worst = {}, 0.0
    for p, i in chosen:
        for k in i:
            x = (times[k] + p.delay - sync) / FRAME_S
            n = int(round(x))
            if n >= 0 and n not in place:
                place[n] = int(k)
                worst = max(worst, abs(x - n) * FRAME_S)
    return sync, place, worst


def _whole_frames(ctx, s, dub, original, plan, m, tmp, gain, name):
    raw, seen, pcm = (os.path.join(tmp, f"{name}{x}") for x in (f".{s.codec}", "_packets.txt", "_low.raw"))
    try:
        ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-copyts", "-i", dub.path,
                 "-map", f"0:{dub.idx}", "-c", "copy", "-f", s.codec, raw, "-map", f"0:{dub.idx}", "-c", "copy", "-f", "framemd5", seen,
                 "-map", f"0:{dub.idx}", "-af", TIMELINE_FILTER, "-ac", "1", "-ar", "8000", "-c:a", "pcm_s16le", "-f", "s16le", pcm],
                tick=ctx.watch_output(raw, max(1, s.size) * get_duration(ctx, dub.path) / FRAME_S))
    except ToolError as e:
        raise ComposeError("read_error", str(e)[-300:]) from e
    from .dts.proof import _parse_framemd5
    packets = _parse_framemd5(seen)
    if not packets or os.path.getsize(raw) != sum(p[1] for p in packets):
        raise ComposeError("read_error", "packets")
    times = np.array([p[0] for p in packets], float)
    ends = np.concatenate([[0], np.cumsum([p[1] for p in packets])])
    with open(raw, "rb") as fh:
        head = header(fh.read(12))
    if head is None or head["blocks"] != 6 or head.get("dependent"):
        raise ComposeError("format", s.codec)
    low = np.fromfile(pcm, np.int16).astype(np.float32)
    os.remove(pcm)
    low = low[:len(low) // 256 * 256].reshape(-1, 256)
    level = 20 * np.log10(np.sqrt((low ** 2).mean(1)) / 32768 + 1e-6)                                  # of every 32 ms
    sync, place, worst = _slots(times, [p for p in plan if p.kind == DUB])
    count = max(max(place), int((plan[-1].b - sync) / FRAME_S) - 1) + 1
    what = [None] * count
    for n, k in place.items():
        if n < count:
            what[n] = k
    # the holes: what belongs there
    pad = gap._silence(ctx, s, 16, tmp)                                                              # frames of silence in the format of the track
    with open(os.path.join(tmp, f"silence.{s.codec}"), "rb") as fh:
        quiet = split(fh.read())[8]
    os.remove(pad)
    n, runs = 0, []
    while n < count:
        if what[n] is None:
            k = n
            while k < count and what[k] is None:
                k += 1
            runs.append((n, k))
            n = k
        n += 1
    extra = {}
    for a, b in runs:
        mid = sync + (a + b) / 2 * FRAME_S
        kind = next((p.kind for p in plan if p.a <= mid < p.b and p.kind != DUB), REPEAT if b - a <= SMALL / FRAME_S + 1 else SILENCE)
        if kind == REPEAT:
            copy = _quiet_frames(what, level, times, a, b)
            kind = ORIGINAL if copy is None else kind
            if copy is not None:
                what[a:b] = copy
                continue
        if kind == ORIGINAL and original is not None:
            made = _encoded(ctx, s, original, sync + a * FRAME_S, b - a, gain, head, tmp)
            for k, f in enumerate(made):
                extra[a + k] = f
    out = os.path.join(tmp, f"{name}_new.{s.codec}")
    kept = 0
    with open(raw, "rb") as src, open(out, "wb") as dst:
        for n, k in enumerate(what):
            if k is None:
                dst.write(extra.get(n, quiet))
            else:
                src.seek(int(ends[k]))
                dst.write(src.read(packets[k][1]))
                kept += 1
    os.remove(raw)
    mka = os.path.join(tmp, f"{name}_composed.mka")
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", mka, "--language", f"0:{s.lang}", "--track-name", f"0:{s.title}",
             "--commentary-flag", f"0:{int(s.comment)}", "--visual-impaired-flag", f"0:{int(s.vi)}", out])
    os.remove(out)
    got = gap._packets(ctx, mka, [0], tmp)[0]
    wrong = len(got) != count or any(k is not None and (g[1], g[2]) != (packets[k][1], packets[k][2]) for g, k in zip(got, what))
    if wrong:
        raise ComposeError("frames", f"{len(got)} / {count}")
    used = {k for k in what if k is not None}
    return Composed(mka, int(round(sync * 1000)), True, s.codec, gain=round(gain, 1), frames=kept, filled=round(len(extra) * FRAME_S, 2),
                    left_out=round((len(packets) - len(used)) * FRAME_S, 2), worst_ms=round(float(worst) * 1000, 1))


def _quiet_frames(what, level, times, a, b):
    """Frames of the dub that may be repeated in the places a…b: neighbours of each other, quiet, near. None = there are none."""
    n = b - a
    near = [k for k in what[max(0, a - 60):a] if k is not None] + [k for k in what[b:b + 60] if k is not None]
    best = None
    for i in range(len(near) - n + 1):
        run = near[i:i + n]
        if run[-1] - run[0] != n - 1:
            continue
        at = [min(len(level) - 1, max(0, int(round(times[k] / FRAME_S)))) for k in run]
        loud = float(max(level[x] for x in at))
        if loud <= QUIET and (best is None or loud < best[0]):
            best = (loud, run)
    return best[1] if best else None


def _encoded(ctx, s, original, t, count, gain, head, tmp):
    """`count` frames of the original from the time t of the film in the format of the dub."""
    lead = min(LEAD, max(0, int(t / FRAME_S)))
    raw = os.path.join(tmp, f"original_{uuid.uuid4().hex[:6]}.{s.codec}")
    begin = t - lead * FRAME_S + CODEC_DELAY / RATE
    seconds = (lead + count + 1) * FRAME_S
    args = exact_args(ctx, original, max(0.0, begin), seconds)
    if args is None:
        return []
    pre, post, pad = args
    chain = _original_filter(s.silence_layout, gain) + (f",adelay={pad * 1000:.3f}:all=1" if pad > 0 else "")
    rate = round(s.size * 8 * s.rate / FRAME / 1000)
    ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", *pre, "-i", original.path, "-map", f"0:{original.idx}", "-af", chain, *post,
             "-c:a", s.codec, "-b:a", f"{rate}k", "-dialnorm", str(-(head["dialnorm"] or 31)), "-f", s.codec, raw])
    with open(raw, "rb") as fh:
        made = split(fh.read())
    os.remove(raw)
    if made and header(made[0])["rate"] != RATE:
        raise ComposeError("encode", "format")
    return made[lead:lead + count]


# ---------------------------------------------------------------------------------------------------
# Another speed or another format: through samples
# ---------------------------------------------------------------------------------------------------
def tempo_filter(tempo, method=RESAMPLE):
    """FFmpeg filters that make a dub `tempo` times … slower (the length is divided by tempo). Resampling also changes the pitch, the
    way a speeded-up film had it changed; atempo keeps it."""
    if abs(tempo - 1) <= 1e-9:
        return ""
    if method == ATEMPO:
        return f"atempo={tempo:.9f}"
    # exact: N samples at 48000 → N · R / 48000 samples, played at S per second
    f = Fraction(1 / tempo).limit_denominator(96000)
    k = max(1, int(round(RATE / f.denominator)))
    return f"aresample={f.numerator * k}:filter_size=64:phase_shift=10:cutoff=0.97:exact_rational=1,asetrate={f.denominator * k},aresample={RATE}:filter_size=64:cutoff=0.97"


def own_shifts(ctx, dub, layout, tempo, plan, tmp):
    """atempo cuts the sound into short pieces and joins them where they fit, so its result is some 10–20 ms early or late, and
    not by the same amount everywhere. Measured on the dub itself against the same dub stretched by resampling: {number of the
    piece of the plan: s it comes too late}."""
    from .align.ear import listen
    from .align.fine import Fine, curve
    base = f"{TIMELINE_FILTER},aformat=sample_rates={RATE}:channel_layouts={layout},"
    low = [os.path.join(tmp, f"shift_{uuid.uuid4().hex[:6]}.raw") for _ in range(2)]
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", *TIMELINE_INPUT, "-i", dub.path]
    for out, method in zip(low, (RESAMPLE, ATEMPO)):
        cmd += ["-map", f"0:{dub.idx}", "-af", base + tempo_filter(tempo, method) + ",aformat=sample_rates=8000:channel_layouts=mono", "-c:a", "pcm_s16le",
                "-f", "s16le", out]
    ctx.run(cmd)
    ears = []
    for f in low:
        x = np.fromfile(f, np.int16)
        os.remove(f)

        def read(i, j, x=x):
            y = np.zeros((j - i, 1), np.float32)
            u, v = max(0, i), min(len(x), j)
            if v > u:
                y[u - i:v - i, 0] = x[u:v]
            return y
        ears.append(Fine(listen(read, len(x), ctx.check).onsets["full"]))
    out = {}
    for n, p in enumerate(plan):
        if p.kind == DUB:
            c = [v[1] for v in curve({"full": ears[0]}, {"full": ears[1]}, [("full", "full")], [1.0], 1.0, max(0.0, p.a - p.delay), p.b - p.delay, 0.0, ctx.check)
                 if v[2] >= 8]
            out[n] = -float(np.median(c)) if c else 0.0
    return out


@contextmanager
def _pipe(ctx, cmd):
    """A tool whose input and output are pipes of this program; it ends with the block, also after an error or a cancellation."""
    import subprocess

    from .context import _own_group, _stop
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=ctx.creationflags, **_own_group())
    with ctx._lock:
        ctx._procs.add(proc)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            _stop(proc)
        for f in (proc.stdin, proc.stdout, proc.stderr):
            try:
                f.close()
            except (OSError, ValueError):
                pass
        proc.wait()
        with ctx._lock:
            ctx._procs.discard(proc)


class _Source:
    """The dub in the time of the film without its delay, read forward only: take(a, n) = n samples from sample a. ComposeError "order" when they were read long ago –
    a map never goes back like that (parts.edited), and silence instead of the dub must not pass."""

    def __init__(self, out, channels):
        self.out, self.channels = out, channels
        self.size = 4 * channels
        self.at = 0                                  # the next sample of the pipe
        self.kept = np.zeros((0, channels), np.float32)
        self.keep = RATE                             # the last second can be read again

    def _read(self, n):
        want = n * self.size
        parts = []
        while want > 0:
            b = self.out.read(min(want, 1 << 22))
            if not b:
                break
            parts.append(b)
            want -= len(b)
        data = b"".join(parts)
        x = np.frombuffer(data[:len(data) // self.size * self.size], np.float32).reshape(-1, self.channels)
        self.at += len(x)
        self.kept = np.concatenate([self.kept, x])[-self.keep:] if len(x) < self.keep else x[-self.keep:].copy()
        return x

    def take(self, a, n):
        out = np.zeros((n, self.channels), np.float32)
        i = 0
        if a < 0:
            i = min(n, -a)
        start = self.at - len(self.kept)             # what is still here
        if a + i < self.at:
            if a + i < start and n > i:
                raise ComposeError("order", f"{(a + i) / RATE:.2f} s")
            u = max(a + i, start)
            v = min(a + n, self.at)
            if v > u:
                out[u - a:v - a] = self.kept[u - start:v - start]
            i = max(i, v - a)
        while self.at < a + i and i < n:             # what is left out
            if not len(self._read(min(a + i - self.at, 10 * RATE))):
                return out
        while i < n:
            x = self._read(min(n - i, 10 * RATE))
            if not len(x):
                break
            out[i:i + len(x)] = x
            i += len(x)
        return out


def _through_samples(ctx, s, dub, original, plan, m, tmp, gain, method, name):
    channels = min(6, s.channels)
    layout = s.silence_layout if s.channels <= 6 and s.silence_layout else gap.LAYOUT[channels]
    chain = tempo_filter(m.tempo, method)
    late = own_shifts(ctx, dub, layout, m.tempo, plan, tmp) if chain and method == ATEMPO else {}
    out = os.path.join(tmp, f"{name}_composed.{STRETCH_CODEC}")
    length = get_duration(ctx, dub.path) / m.tempo
    decode = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", *TIMELINE_INPUT, "-i", dub.path, "-map", f"0:{dub.idx}", "-af",
              ",".join(x for x in (TIMELINE_FILTER, f"aformat=sample_rates={RATE}:channel_layouts={layout}", chain) if x), "-c:a", "pcm_f32le", "-f", "f32le", "-"]
    encode = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(RATE), "-ch_layout", layout, "-i", "-",
              "-c:a", STRETCH_CODEC, "-b:a", STRETCH_BITRATE, out]
    end = int(round(plan[-1].b * RATE))
    with _pipe(ctx, decode) as src, _pipe(ctx, encode) as dst:
        source = _Source(src.stdout, channels)
        drop = CODEC_DELAY                           # the encoder puts as much in front again
        tail = None                                  # what fades out into the next piece

        def write(x):
            nonlocal drop
            if drop:
                k = min(drop, len(x))
                drop -= k
                x = x[k:]
            if len(x):
                try:
                    dst.stdin.write(x.astype(np.float32).tobytes())
                except (BrokenPipeError, OSError) as e:
                    raise ComposeError("encode", dst.stderr.read().decode("utf-8", "ignore")[-300:]) from e
        half = FADE // 2
        up = np.sqrt(np.linspace(0, 1, FADE, dtype=np.float32))[:, None]
        for n, p in enumerate(plan):
            ctx.check()
            a, b = int(round(p.a * RATE)), int(round(p.b * RATE))
            if n:
                a -= half
            b = b + half if n + 1 < len(plan) else max(b, end)
            at = a
            while at < b:
                size = min(b - at, 20 * RATE)
                if p.kind == DUB:
                    x = source.take(int(round((at / RATE - p.delay + late.get(n, 0.0)) * RATE)), size)
                elif p.kind == ORIGINAL and original is not None:
                    x = _pcm(ctx, original, at / RATE, size / RATE, _original_filter(layout, gain), channels)[:size]
                elif p.kind == REPEAT and n and plan[n - 1].kind == DUB:
                    q = plan[n - 1]                  # the sound just before the hole once more, backwards: no jump at its beginning
                    u = int(round((q.b - q.delay + late.get(n - 1, 0.0)) * RATE)) + half
                    x = source.take(u - size, size)[::-1].copy()
                else:
                    x = np.zeros((size, channels), np.float32)
                if at == a and tail is not None:
                    x[:FADE] = x[:FADE] * up[:len(x[:FADE])] + tail[:len(x[:FADE])] * up[::-1][:len(x[:FADE])]
                    tail = None
                if at + size >= b and n + 1 < len(plan):
                    tail = x[-FADE:].copy()
                    x = x[:-FADE]
                write(x)
                at += size
            ctx.progress(min(0.99, p.b / max(1.0, plan[-1].b)))
        write(np.zeros((FRAME, channels), np.float32))
        dst.stdin.close()
        err = dst.stderr.read()
        if dst.wait() != 0:
            raise ComposeError("encode", err.decode("utf-8", "ignore")[-300:])
    if not os.path.exists(out) or os.path.getsize(out) < 1024:
        raise ComposeError("encode", "empty")
    used = sum(p.length for p in plan if p.kind == DUB)
    return Composed(out, 0, False, STRETCH_CODEC, gain=round(gain, 1), filled=round(sum(p.length for p in plan if p.kind == ORIGINAL), 2),
                    left_out=round(max(0.0, length - used), 2))


# ---------------------------------------------------------------------------------------------------
def track(ctx, dub, original, m, duration, tmp, fill=ORIGINAL, method=RESAMPLE, head=True, tail=True, name="dub", encode=False):
    """One track of the dub in the time of the film. dub: measure.Track, original: the track of the good film for what is missing
    (None = silence), m: align.Map, duration: s of the film, method: how another speed is made. Returns Composed (a file in tmp)."""
    if not m.parts:
        raise ComposeError("no_map")
    try:
        s = next((x for x in gap.starts(ctx, dub.path, {dub.idx})), None)
    except gap.GapError as e:
        raise ComposeError("read_error", str(e)[-200:]) from e
    if s is None or not s.size:
        raise ComposeError("read_error", "no packets")
    if fill == ORIGINAL and original is None:
        fill = SILENCE
    plan = pieces(m, duration, fill, head, tail)
    layout = s.silence_layout if s.channels <= 6 and s.silence_layout else gap.LAYOUT[min(6, s.channels)]
    gain = 0.0
    with ctx.span(0.0, 0.1):
        if original is not None and any(p.kind in (ORIGINAL, REPEAT) for p in plan):
            gain = loudness_gain(ctx, dub, original, m, layout, min(6, s.channels))
    with ctx.span(0.1, 1.0):
        res = None
        if can_keep(s, m.tempo) and not encode:
            try:
                res = _whole_frames(ctx, s, dub, original, plan, m, tmp, gain, name)
            except ComposeError as e:
                if e.code != "format":
                    raise
        if res is None:
            res = _through_samples(ctx, s, dub, original, plan, m, tmp, gain, method, name)
    res.pieces = [asdict(p) for p in plan]
    ctx.emit("compose.done", idx=dub.idx, lang=dub.lang, **{k: v for k, v in res.to_dict().items() if k != "pieces"})
    return res


def channels_of(ctx, t):
    return stream_info(ctx, t)[0]
