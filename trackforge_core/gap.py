"""Gap at the start of an audio track: the track begins some seconds after the picture and there are no packets before it.

mkvmerge --sync with a positive delay makes such a gap. Players that play the file directly do not mind, but Plex cannot
transcode it: its DASH output keeps only the last 5 segments, the first ones are gone before the first sound arrives, the
client asks for segment 0 and the transcoder is started again and again. So a gap over LIMIT_MS is filled with silence:

  join     AC-3, E-AC-3 without Atmos: silent frames of the same format in front of the untouched track (lossless)
  encode   FLAC and PCM (lossless again), AAC, MP3 and the rest: encoded with silence in front; also when a join fails
  keep     DTS, DTS-HD, TrueHD, Atmos: the track stays as it is (encoding would lose quality or Atmos) and an AC-3 track
           from zero is added next to it, unless the language has one

The start is the time of the first packet. FFprobe's start_time says 0 for such a track, so it must not be used.

The module works without numpy – the workers of HB Cluster have none. Only find_lost needs it (fix_file: check_lost).
"""
import json
import os
import re
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field, replace

from .context import Cancelled, ToolError, part_path
from .mux import LIMIT_MS, MIN_OUTPUT, TIMELINE_FILTER, TIMELINE_INPUT, ReplaceError, replace_file, temp_folder
from .probe import FAR, get_duration, mkvmerge_info, normalize_lang, safe_float, same_tracks

SCAN_MS = 2000                # the scan of a library reports gaps from here
FRAME = 1536                  # samples in a frame of AC-3 / E-AC-3
TIME_TOL = 2                  # ms; MKV keeps whole milliseconds
LAYOUT = {1: "mono", 2: "stereo", 3: "2.1", 4: "quad(side)", 5: "5.0(side)", 6: "5.1(side)"}
# layouts the encoders of FFmpeg can write; another one than the film has would change the format in the middle of the track
LAYOUTS = ("mono", "stereo", "2.1", "3.0", "3.0(back)", "3.1", "4.0", "quad", "quad(side)", "4.1", "5.0", "5.0(side)", "5.1", "5.1(side)")
JOIN, ENCODE, KEEP = "join", "encode", "keep"
EXTRA_NAME = "Compatibility DD {rate}kbps"            # of the added AC-3; rate = its real bit rate
PCM_KEEP = ("pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le")
LOST_WINDOW, LOST_PLACES = 30.0, (0.3, 0.5, 0.7)


class GapError(Exception):
    """code: join_differs, seam, encode_failed, gap_left, output_exists, no_space, check_packets, source_changed, needs_numpy…"""

    def __init__(self, code, detail=""):
        self.code, self.detail = code, detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass
class Start:
    """An audio track and when it begins. idx: FFprobe, mkv_id: mkvmerge."""
    path: str
    idx: int
    mkv_id: int
    codec: str
    profile: str = ""
    channels: int = 2
    rate: int = 48000
    bit_rate: int = 0
    lang: str = "und"
    title: str = ""
    comment: bool = False
    vi: bool = False
    first_ms: int = None          # time of the first packet; None = the track has no packets
    size: int = 0                 # bytes of the first packet
    layout: str = ""              # placement of the channels, "" = unknown

    @property
    def method(self):
        c, p = self.codec, self.profile.lower()
        if c.startswith("dts") or c in ("truehd", "mlp") or "atmos" in p:
            return KEEP
        if c == "eac3" and self.channels > 6:
            return KEEP
        return JOIN if c in ("ac3", "eac3") and self.size and (self.silence_layout in LAYOUTS) else ENCODE

    @property
    def silence_layout(self):
        """Placement of the channels for the silent frames: as in the film; by the number of channels only when unknown."""
        return self.layout or LAYOUT.get(self.channels, "")


@dataclass
class Fill:
    """What came out for one track. path None = the track stays (KEEP), extra = the added AC-3 track."""
    start: Start
    gap_ms: int
    method: str
    path: str = None
    sync_ms: int = 0
    frames: int = 0               # silent frames in front (JOIN)
    extra: str = None
    extra_name: str = ""


# ---------------------------------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------------------------------
def _ffprobe(ctx, path, *args):
    out = ctx.run([ctx.tools.ffprobe, "-v", "error", *args, "-of", "json", path])
    return json.loads(out[out.find("{"):] or "{}") if "{" in out else {}


def first_packet(ctx, path, idx):
    """(time of the first packet in ms, its size); (None, 0) = no packets. A raw stream without times begins at 0."""
    p = _ffprobe(ctx, path, "-select_streams", str(idx), "-show_packets", "-read_intervals", "%+#1",
                 "-show_entries", "packet=pts_time,size").get("packets") or []
    if not p:
        return None, 0
    return round(safe_float(p[0].get("pts_time"), 0.0) * 1000), int(safe_float(p[0].get("size"), 0))


def last_packet(ctx, path, idx, duration):
    """Time of the last packet in ms (only the end of the file is read), None = the track ends much earlier."""
    p = _ffprobe(ctx, path, "-select_streams", str(idx), "-show_packets", "-read_intervals", f"{max(0.0, duration - 60):.3f}%",
                 "-show_entries", "packet=pts_time").get("packets") or []
    t = [safe_float(x.get("pts_time"), -1.0) for x in p]
    return round(max(t) * 1000) if t and max(t) >= 0 else None


def ends(ctx, path, idx, duration):
    """When a track ends (s): the picture often goes on after it. By its packets in the last minute of the file; when there are none, by
    what the file says about it."""
    last = last_packet(ctx, path, idx, duration)
    if last is not None:
        return min(duration, last / 1000 + FRAME / 48000)
    s = next((x for x in _ffprobe(ctx, path, "-show_streams").get("streams", []) if x.get("index") == idx), None) or {}
    end = safe_float(s.get("duration"), 0.0)
    for k, v in (s.get("tags") or {}).items():
        m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)", str(v)) if k.lower().split("-")[0] == "duration" else None
        end = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else end
    return end if 0 < end < duration else duration


def starts(ctx, path, only=None):
    """Audio tracks of a file with the time of their first packet. only: FFprobe indexes. Reads just past the gaps."""
    streams = [s for s in _ffprobe(ctx, path, "-show_streams").get("streams", []) if s.get("codec_type") == "audio"]
    known = [t for t in mkvmerge_info(ctx, path).get("tracks", []) if t.get("type") == "audio"]
    mate = same_tracks(streams, known)
    if any(t == {} for t in mate.values()) or len(known) > len(streams) and not any("id" in s for s in streams):
        raise GapError("track_map_failed", f"mkvmerge {len(known)} audio, ffprobe {len(streams)}")
    streams = [s for s in streams if mate[s["index"]]]                         # a recording may have a track mkvmerge cannot read
    first = {s["index"]: first_packet(ctx, path, s["index"]) for s in streams if only is None or s["index"] in only}
    if any(s.get("codec_name") in ("eac3", "dts") and str(s.get("profile") or "unknown").lower() == "unknown" and ((first.get(s["index"]) or (0,))[0] or 0) > 1000
           for s in streams):                 # a late track: Atmos and DTS-HD are only seen further in the file
        far = {s["index"]: s for s in _ffprobe(ctx, path, *FAR, "-show_streams").get("streams", [])}
        streams = [far.get(s["index"], s) for s in streams]
    out = []
    for s in streams:
        if s["index"] not in first:
            continue
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        disp = s.get("disposition") or {}
        rate = safe_float(s.get("bit_rate"), 0.0) or safe_float(tags.get("bps"), 0.0)
        at, size = first[s["index"]]
        out.append(Start(path, s["index"], mate[s["index"]]["id"], s.get("codec_name", ""), s.get("profile", "") or "", int(s.get("channels") or 2),
                         int(safe_float(s.get("sample_rate"), 48000)), int(rate), normalize_lang(tags.get("language", "und")),
                         tags.get("title", ""), bool(disp.get("comment")), bool(disp.get("visual_impaired")), at, size,
                         s.get("channel_layout", "") or ""))
    return out


def _packets(ctx, path, indexes, tmp):
    """{index: [(ms, size, md5)]} on the timeline of the container, one read of the file."""
    out = os.path.join(tmp, f"p_{uuid.uuid4().hex[:6]}.txt")
    ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-copyts", "-i", path, *[x for i in indexes for x in ("-map", f"0:{i}")],
             "-c", "copy", "-f", "framemd5", out])
    res, tb = {i: [] for i in indexes}, {}
    with open(out, encoding="utf-8") as fh:
        for ln in fh:
            if ln.startswith("#tb "):
                n, v = ln[4:].split(":")
                a, b = v.strip().split("/")
                tb[int(n)] = int(a) / int(b)
            elif ln.strip() and not ln.startswith("#"):
                f = [x.strip() for x in ln.split(",")]
                if f[2] == "N/A":
                    raise GapError("read_error", f"packet without a time ({indexes[int(f[0])]})")
                res[indexes[int(f[0])]].append((round(int(f[2]) * tb[int(f[0])] * 1000), int(f[4]), f[5]))
    os.remove(out)
    return res


# ---------------------------------------------------------------------------------------------------
# Filling one track
# ---------------------------------------------------------------------------------------------------
def _seam(ctx, path, seconds):
    """The start with the change from silence to the film must decode without a word."""
    rc, _o, err = ctx.run_raw([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-t", f"{seconds:.3f}", "-f", "null", "-"])
    text = err.decode("utf-8", "replace").strip()
    if rc != 0 or text:
        raise GapError("seam", text[-300:] or f"ffmpeg {rc}")


def _silence(ctx, s, frames, tmp):
    """MKA with exactly the given number of silent frames in the format of the track."""
    raw, mka = os.path.join(tmp, f"silence.{s.codec}"), os.path.join(tmp, f"silence_{uuid.uuid4().hex[:6]}.mka")
    rate = round(s.size * 8 * s.rate / FRAME / 1000)
    ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", f"anullsrc=r={s.rate}:cl={s.silence_layout}",
             "-t", f"{frames * FRAME / s.rate + 0.5:.3f}", "-c:a", s.codec, "-b:a", f"{rate}k", raw])
    # the encoder adds a frame at the end; one frame too many would delay the film by 32 ms without any error
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", mka, raw])
    sizes = [p[1] for p in _packets(ctx, mka, [0], tmp)[0]]
    with open(raw, "rb") as fh:
        data = fh.read(sum(sizes[:frames]))
    with open(raw, "wb") as fh:
        fh.write(data)
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", mka, raw])
    if len(sizes) < frames or len(_packets(ctx, mka, [0], tmp)[0]) != frames:
        raise GapError("join_differs", "number of silent frames")
    made = _ffprobe(ctx, mka, "-show_entries", "stream=channels,channel_layout,sample_rate")["streams"][0]
    got = (int(made.get("channels") or 0), made.get("channel_layout") or "", int(safe_float(made.get("sample_rate"), 0)))
    if got != (s.channels, s.layout or got[1], s.rate):
        raise GapError("join_differs", f"silence {got}, track {(s.channels, s.layout, s.rate)}")
    return mka


def _join(ctx, s, total, tmp, original, copy=None):
    """Silent frames + the untouched track. original: packets of the track in its film, every one is compared with the
    result. copy: the track taken out of the film already (Start in a small file), None = it is read from the film."""
    src = copy or s
    frames = total * s.rate // (FRAME * 1000)
    rest = round(total - frames * FRAME * 1000 / s.rate)
    own, out = (os.path.join(tmp, f"{x}_{uuid.uuid4().hex[:6]}.mka") for x in ("own", "join"))
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", own, "--no-video", "--no-subtitles", "--no-chapters", "--no-attachments", "--no-global-tags",
             "--audio-tracks", str(src.mkv_id), "--sync", f"{src.mkv_id}:{-src.first_ms}", src.path])
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", out, _silence(ctx, s, frames, tmp), "+", own])
    os.remove(own)
    new = _packets(ctx, out, [0], tmp)[0][frames:]
    if [p[1:] for p in new] != [p[1:] for p in original] or not new:
        raise GapError("join_differs", f"packets {len(original)} × {len(new)}")
    move = total - s.first_ms - rest
    off = max(abs(b[0] - a[0] - move) for a, b in zip(original, new))
    if off > TIME_TOL:
        raise GapError("join_differs", f"time {off} ms")
    _seam(ctx, out, total / 1000 + 5)
    return Fill(s, total, JOIN, out, rest, frames)


def _pcm_md5(ctx, path, idx, chain):
    out = ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", *TIMELINE_INPUT, "-i", path, "-map", f"0:{idx}", "-af", chain, "-c:a", "pcm_s32le",
                   "-f", "md5", "-"])
    return out.strip()


def ac3_rate(channels):
    """Bit rate (kb/s) of an AC-3 track made here."""
    return 640 if channels > 2 else 256


def _encode(ctx, s, total, tmp, codec=None, bitrate=None, channels=None):
    """The track encoded with silence in front. FLAC and PCM are compared sample by sample."""
    move = total - s.first_ms
    # a track that begins late by itself can be moved forward and still begin after the limit: then its silence is shortened
    chain = TIMELINE_FILTER + (f",adelay={move}:all=1" if move > 0 else f",atrim=start={-move / 1000:.3f},asetpts=PTS-STARTPTS" if move < 0 else "")
    lossless = False
    if codec is None:
        if s.codec == "flac":
            codec, lossless = "flac", True
        elif s.codec.startswith("pcm"):
            codec, lossless = s.codec if s.codec in PCM_KEEP else "pcm_s24le", True
        elif s.codec in ("ac3", "eac3", "aac"):
            codec, bitrate = s.codec, f"{round((s.bit_rate or 0) / 1000) or (448 if s.channels > 2 else 192)}k"
        else:
            codec = "ac3"
    if codec == "ac3" and bitrate is None:
        bitrate = f"{ac3_rate(channels or s.channels)}k"
    out = os.path.join(tmp, f"enc_{uuid.uuid4().hex[:6]}." + ("ac3" if codec == "ac3" else "eac3" if codec == "eac3" else "mka"))
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", *TIMELINE_INPUT, "-i", s.path, "-map", f"0:{s.idx}", "-map_metadata", "-1",
           "-map_chapters", "-1", "-af", chain,
           "-c:a", codec]
    ch = min(6, channels or s.channels) if codec in EXT_LIMIT else None
    ctx.run(cmd + (["-ac", str(ch)] if ch else []) + (["-b:a", bitrate] if bitrate else []) + [out])
    if not os.path.exists(out) or os.path.getsize(out) < 1024:
        raise GapError("encode_failed", codec)
    _seam(ctx, out, total / 1000 + 5)
    if lossless and _pcm_md5(ctx, s.path, s.idx, chain) != _pcm_md5(ctx, out, 0, "anull"):
        raise GapError("encode_failed", f"{codec}: samples differ")
    if not lossless:
        end_src = last_packet(ctx, s.path, s.idx, get_duration(ctx, s.path))
        end_new = _packets(ctx, out, [0], tmp)[0][-1][0]
        if end_src is not None and abs(end_new - end_src - move) > 250:
            raise GapError("encode_failed", f"end {end_new} ms, expected {end_src + move} ms")
    return Fill(s, total, ENCODE, out, 0)


EXT_LIMIT = ("ac3", "eac3")   # encoders with at most 6 channels


def needs(start, shift_ms):
    """Length of the gap in the result when it has to be filled, else 0. shift_ms: delay the track gets on top."""
    if start.first_ms is None:
        return 0
    total = start.first_ms + int(shift_ms)
    return total if total > LIMIT_MS else 0


def _read_once(ctx, path, tracks, tmp, specs=()):
    """One read of the film: packets of the tracks to be joined, their copy in a small file and hashes of other tracks (specs as
    for hash_streams). Returns ({idx: packets}, {idx: Start in the copy}, {key: hashes})."""
    from .dts.proof import hash_streams
    idx = [s.idx for s in tracks]
    own = os.path.join(tmp, f"tracks_{uuid.uuid4().hex[:6]}.mka")
    keys = {i: f"j{i}" for i in idx}
    want = [(keys[i], i, "audio", None) for i in idx] + list(specs)
    take = [x for i in idx for x in ("-map", f"0:{i}")] + ["-map_metadata", "-1", "-map_chapters", "-1", "-c", "copy", "-f", "matroska", own]
    dur = get_duration(ctx, path)
    copy = {}
    try:
        got, _err = hash_streams(ctx, path, want, tmp, duration=dur, timeline=True, more=take if idx else ())
        for n, i in enumerate(idx):
            first, _size = first_packet(ctx, own, n)
            if first is not None:
                copy[i] = replace(next(s for s in tracks if s.idx == i), path=own, idx=n, mkv_id=n, first_ms=first)
    except ToolError as e:
        if not idx:
            raise
        ctx.emit("gap.copy_failed", level="warning", detail=str(e)[-300:])       # then every track is read from the film
        got, _err = hash_streams(ctx, path, want, tmp, duration=dur, timeline=True)
    packets = {i: [(round(t * 1000), size, md5) for t, size, md5 in got.pop(keys[i])] for i in idx}
    return packets, copy, got


def fill(ctx, wanted, tmp, also=None):
    """wanted: [(key, Start, delay in ms, make an AC-3 track when the original must stay?)]. Fills those that need it,
    into tmp. Returns {key: Fill}. Every film with a track to be joined is read once: the packets to compare and the tracks
    themselves. also: {"path", "specs"} = tracks of that film to be hashed in the same read (result in also["hashes"])."""
    todo = [(k, s, needs(s, d), extra) for k, s, d, extra in wanted if needs(s, d)]
    by_file, original, copies = {}, {}, {}
    for _k, s, _t, _e in todo:
        if s.method == JOIN:
            by_file.setdefault(s.path, {})[s.idx] = s
    if also and todo:
        by_file.setdefault(also["path"], {})
    lo = 0.7 if by_file else 0.0
    for n, (path, tracks) in enumerate(by_file.items()):
        ctx.emit("gap.read", path=path)
        mine = bool(also) and also["path"] == path
        with ctx.span(lo * n / len(by_file), lo * (n + 1) / len(by_file)):
            packets, copy, hashes = _read_once(ctx, path, [tracks[i] for i in sorted(tracks)], tmp, also["specs"] if mine else ())
        if mine:
            also["hashes"] = hashes
        original.update({(path, i): p for i, p in packets.items()})
        copies.update({(path, i): c for i, c in copy.items()})
    out = {}
    ctx.progress(lo)
    for n, (key, s, total, extra) in enumerate(todo, 1):
        ctx.check()
        ctx.emit("gap.fill", i=n, n=len(todo), idx=s.idx, lang=s.lang, codec=s.codec, gap_ms=total, method=s.method, extra=bool(extra))
        if s.method == JOIN:
            try:
                out[key] = _join(ctx, s, total, tmp, original[(s.path, s.idx)], copies.get((s.path, s.idx)))
            except (GapError, ToolError) as e:
                ctx.emit("gap.join_failed", level="warning", idx=s.idx, detail=str(e)[-300:])
                out[key] = _encode(ctx, s, total, tmp)
        elif s.method == ENCODE:
            out[key] = _encode(ctx, s, total, tmp)
        else:
            f = Fill(s, total, KEEP)
            if extra:
                f.extra = _encode(ctx, s, total, tmp, codec="ac3").path
                f.extra_name = EXTRA_NAME.format(rate=ac3_rate(s.channels))
            out[key] = f
        ctx.progress(lo + (1 - lo) * n / len(todo))
    return out


def late(ctx, path, limit_ms=LIMIT_MS):
    """Audio tracks that still begin after the limit: [Start]."""
    return [s for s in starts(ctx, path) if s.first_ms is not None and s.first_ms > limit_ms]


# ---------------------------------------------------------------------------------------------------
# Finished files: scan (reads only) and repair
# ---------------------------------------------------------------------------------------------------
@dataclass
class Lost:
    """An AC-3 / E-AC-3 track made from a track with a gap by TrackForge up to 0.35.0-dev.5: it lost the gap and plays
    shift_ms too early. places: [match when moved, match as it is] at several places."""
    start: Start
    source: Start
    shift_ms: int
    places: list = field(default_factory=list)


@dataclass
class FileGaps:
    path: str
    size: int = 0
    gaps: list = field(default_factory=list)
    lost: list = field(default_factory=list)
    settled: list = field(default_factory=list)   # idx of gaps with nothing left to do: DTS, TrueHD or Atmos with an AC-3 of its language
    error: str = ""

    def to_dict(self):
        def t(s):
            return {"idx": s.idx, "lang": s.lang, "codec": s.codec, "profile": s.profile, "channels": s.channels, "title": s.title,
                    "first_ms": s.first_ms, "method": s.method}
        return {"path": self.path, "size": self.size, "error": self.error, "settled": self.settled, "gaps": [t(s) for s in self.gaps],
                "lost": [{**t(x.start), "source": x.source.idx, "shift_ms": x.shift_ms, "places": x.places} for x in self.lost]}


def _numpy():
    """numpy, loaded only where the sound is compared."""
    try:
        import numpy
    except ImportError as e:
        raise GapError("needs_numpy", str(e)) from e
    return numpy


def _piece(ctx, s, at):
    np = _numpy()
    raw = ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-ss", f"{at:.3f}", "-i", s.path, "-map", f"0:{s.idx}", "-t", f"{LOST_WINDOW:.1f}",
                   "-af", "aresample=async=1:first_pts=0,aresample=8000", "-ac", "1", "-f", "f32le", "-"], text=False)
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def _match(a, b, reach=0.1):
    """Highest correlation of two pieces when moved by at most reach seconds (1 = the same sound)."""
    np = _numpy()
    n = min(len(a), len(b))
    if n < 8000 * 5:
        return 0.0
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    norm = float(np.sqrt((a * a).sum() * (b * b).sum()))
    if norm <= 1e-9:
        return 0.0
    size = 1 << int(np.ceil(np.log2(2 * n)))
    x = np.fft.irfft(np.conj(np.fft.rfft(a, size)) * np.fft.rfft(b, size), size)
    k = int(reach * 8000)
    return float(max(x[:k + 1].max(), x[-k:].max())) / norm


def find_lost(ctx, path, tracks):
    """Fallback tracks that lost the gap of their source. Only measured when a track has a gap and another AC-3 /
    E-AC-3 of its language begins at zero. Needs numpy."""
    out = []
    dur = None
    for s in tracks:
        if not s.first_ms or s.first_ms <= 100 or s.codec in ("ac3", "eac3"):
            continue
        for b in tracks:
            if b.codec not in ("ac3", "eac3") or b.lang != s.lang or b.first_ms is None or b.first_ms > 50 or b.comment != s.comment:
                continue
            dur = dur or get_duration(ctx, path)
            shift, places = s.first_ms, []
            for x in LOST_PLACES:
                at = max(shift / 1000 + 1, x * dur)
                a = _piece(ctx, s, at)
                places.append([round(_match(a, _piece(ctx, b, at - shift / 1000)), 3), round(_match(a, _piece(ctx, b, at)), 3)])
            good = sum(1 for moved, same in places if moved >= 0.7 and moved > same + 0.2)
            if good >= 2:
                out.append(Lost(b, s, shift, places))
    return out


def scan_file(ctx, path, min_ms=SCAN_MS):
    r = FileGaps(path)
    try:
        r.size = os.path.getsize(path)
        tracks = starts(ctx, path)
        r.gaps = [s for s in tracks if s.first_ms is not None and s.first_ms > min_ms]
        r.settled = [s.idx for s in r.gaps if s.method == KEEP and any(
            b.codec in EXT_LIMIT and "atmos" not in b.profile.lower() and (b.lang, b.comment, b.vi) == (s.lang, s.comment, s.vi) for b in tracks)]
        r.lost = find_lost(ctx, path, tracks)
    except (GapError, ToolError, OSError, ValueError, RuntimeError) as e:
        r.error = str(e)[-300:]
    return r


def scan(ctx, targets, recursive=True, min_ms=SCAN_MS):
    """Reads the starts of the audio tracks of files and folders; writes nothing."""
    from .dts import list_media
    t0 = time.time()
    files = list_media(targets, recursive=recursive)
    out = []
    for n, f in enumerate(files, 1):
        ctx.check()
        r = scan_file(ctx, f, min_ms)
        out.append(r)
        ctx.emit("gap.scan.file", i=n, n=len(files), path=f, gaps=len(r.gaps), lost=len(r.lost), error=r.error)
        ctx.progress(n / len(files))
    return {"files": out, "seconds": round(time.time() - t0, 1),
            "totals": {"files": len(out), "with_gap": sum(1 for r in out if r.gaps), "with_lost": sum(1 for r in out if r.lost),
                       "errors": sum(1 for r in out if r.error)}}


@dataclass
class FixResult:
    """status: fixed, nothing, refused, error, cancelled. fixed: tracks put right [{idx, method, gap_ms, lost}],
    kept: originals that must stay with their gap (DTS-HD, TrueHD, Atmos)."""
    path: str
    status: str = "error"
    reason: str = ""
    detail: str = ""
    out_path: str = None
    in_place: bool = False
    fixed: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    added: int = 0
    seconds: float = 0.0

    def to_dict(self):
        return asdict(self)


def _header_options(p):
    """Flags and name of a track (mkvmerge -J) as options for its new file."""
    out = ["--language", f"0:{p.get('language_ietf') or p.get('language', 'und')}", "--track-name", f"0:{p.get('track_name', '')}",
           "--default-track-flag", f"0:{int(bool(p.get('default_track')))}", "--forced-display-flag", f"0:{int(bool(p.get('forced_track')))}",
           "--track-enabled-flag", f"0:{int(p.get('enabled_track', True))}"]
    for opt, key in (("--commentary-flag", "flag_commentary"), ("--visual-impaired-flag", "flag_visual_impaired"),
                     ("--hearing-impaired-flag", "flag_hearing_impaired"), ("--original-flag", "flag_original")):
        if p.get(key) is not None:
            out += [opt, f"0:{int(p[key])}"]
    return out


def output_path(path, suffix=".bez_mezery"):
    stem, ext = os.path.splitext(path)
    return stem + suffix + (ext or ".mkv")


def fix_file(ctx, path, in_place=False, suffix=".bez_mezery", check_lost=True, extra_name=None, out=None):
    """Repairs one finished file: fills the gaps and moves the fallback tracks that lost theirs. The result is a new file, or
    replaces the original after every packet of the rest was compared. check_lost=False: does not look for tracks that lost their
    gap; then numpy is not needed (with True and no numpy the file is left alone, reason needs_numpy). extra_name: the name of an
    added AC-3 track (None = Compatibility DD and its bit rate). out: where the result goes (None = next to the film by suffix,
    or in place). Returns FixResult (raises only Cancelled)."""
    from .dts.merge import _same_packets, _same_video
    from .dts.model import CHECK_TOL_OTHER, CHECK_TOL_VIDEO, VIDEO_NORMALIZE
    from .dts.proof import hash_streams
    t0 = time.time()
    r = FixResult(path, in_place=in_place)
    tmp = part = None
    ctx.emit("gap.start", path=path)
    try:
        if check_lost:
            _numpy()                  # said at once, not only at the first film that needs it
        st = os.stat(path)
        out = path if in_place else out or output_path(path, suffix)
        if not in_place and os.path.exists(out):
            raise GapError("output_exists", out)
        tracks = starts(ctx, path)
        moved = {x.start.idx: x.shift_ms for x in find_lost(ctx, path, tracks)} if check_lost else {}
        folder = os.path.dirname(os.path.abspath(out))
        if shutil.disk_usage(folder).free < st.st_size * 1.02 + 256 * 1024 * 1024:
            raise GapError("no_space", folder)

        def has_ac3(s):
            return any(b.codec in EXT_LIMIT and "atmos" not in b.profile.lower() and b.lang == s.lang and b.comment == s.comment
                       and b.vi == s.vi and b.idx != s.idx for b in tracks)
        made = set()

        def ac3_wanted(s):
            """An added AC-3 is for the language, not for the track: two late originals of one language get it only once."""
            key = (s.lang, s.comment, s.vi)
            if s.method != KEEP or not needs(s, moved.get(s.idx, 0)) or has_ac3(s) or key in made:
                return False
            made.add(key)
            return True
        tmp = temp_folder(ctx, "tf_gap_")

        def spec(key, s):
            video = s["codec_type"] == "video"
            return key, s["index"], s["codec_type"], VIDEO_NORMALIZE.get(s.get("codec_name")) if video else None

        def real(p):
            return [s for s in _ffprobe(ctx, p, "-show_streams")["streams"] if s.get("codec_type") in ("video", "audio", "subtitle")
                    and not (s.get("disposition") or {}).get("attached_pic")]
        old_s = real(path)
        replaced = {s.idx for s in tracks if needs(s, moved.get(s.idx, 0)) and s.method != KEEP}
        also = {"path": path, "specs": [spec(f"o{s['index']}", s) for s in old_s if s["index"] not in replaced]}
        with ctx.span(0.01, 0.45):
            done = fill(ctx, [(s.idx, s, moved.get(s.idx, 0), ac3_wanted(s)) for s in tracks], tmp, also)
        # a lost shift under the limit needs no silence, only the delay
        small = {s.idx: moved[s.idx] for s in tracks if s.idx in moved and s.idx not in done}
        r.kept = [{"idx": i, "gap_ms": f.gap_ms, "ac3_added": bool(f.extra)} for i, f in done.items() if f.method == KEEP]
        r.fixed = [{"idx": i, "method": f.method, "gap_ms": f.gap_ms, "lost": i in moved} for i, f in done.items() if f.method != KEEP]
        r.fixed += [{"idx": i, "method": "delay", "gap_ms": ms, "lost": True} for i, ms in small.items()]
        r.added = sum(1 for f in done.values() if f.extra)
        if not r.fixed and not r.added:
            r.status = "nothing"
            return r

        info = mkvmerge_info(ctx, path)
        props = {t["id"]: t.get("properties", {}) for t in info["tracks"]}
        by_id = {s.mkv_id: done[s.idx] for s in tracks if s.idx in done}
        keep = [str(s.mkv_id) for s in tracks if s.idx not in done or done[s.idx].method == KEEP]
        part = part_path(folder, "gap")
        ctx.emit("file.part", path=part)
        cmd = [ctx.tools.mkvmerge, "-o", part] + (["--audio-tracks", ",".join(keep)] if keep else ["--no-audio"])
        for s in tracks:
            if s.idx in small:
                cmd += ["--sync", f"{s.mkv_id}:{small[s.idx]}"]
        cmd.append(path)
        order, n = [], 1
        new_of = {}                   # FFprobe index in the result → what it is
        for t in info["tracks"]:
            f = by_id.get(t["id"])
            if f is None or f.method == KEEP:
                order.append(f"0:{t['id']}")
                new_of[len(order) - 1] = ("same", t["id"])
            if f is not None:
                opts = _header_options(props[t["id"]])
                if f.path:
                    cmd += (["--sync", f"0:{f.sync_ms}"] if f.sync_ms else []) + opts + [f.path]
                    new_of[len(order)] = ("filled", t["id"])
                elif f.extra:
                    opts[opts.index("--track-name") + 1] = f"0:{f.extra_name if extra_name is None else extra_name}"
                    opts[opts.index("--default-track-flag") + 1] = "0:0"
                    cmd += opts + [f.extra]
                    new_of[len(order)] = ("extra", t["id"])
                else:
                    continue
                order.append(f"{n}:0")
                n += 1
        ctx.emit("gap.merge", path=path)
        with ctx.span(0.45, 0.7):
            ctx.run(cmd + ["--track-order", ",".join(order)], tick=ctx.watch_output(part, st.st_size))
        if not os.path.exists(part) or os.path.getsize(part) < MIN_OUTPUT:
            raise GapError("no_output")

        # the rest of the file must be the same, packet by packet
        ctx.emit("gap.check", path=path)
        new_s = real(part)
        if len(new_s) != len(old_s) + r.added or len(old_s) != len(info["tracks"]):
            raise GapError("check_streams", f"{len(old_s)} + {r.added} != {len(new_s)}")
        idx_of = dict(zip((t["id"] for t in info["tracks"]), old_s))
        shifts = {s.mkv_id: small[s.idx] / 1000 for s in tracks if s.idx in small}
        same = [(idx_of[i], new_s[k], i) for k, (what, i) in new_of.items() if what == "same"]
        # the original was already read when the tracks were filled; only a lost delay under the limit needs no filling
        a = also.get("hashes") or hash_streams(ctx, path, also["specs"], tmp, timeline=True)[0]
        with ctx.span(0.7, 1.0):
            b, err = hash_streams(ctx, part, [spec(f"t{i}", n) for _o, n, i in same], tmp, duration=get_duration(ctx, path), timeline=True)
        if err:
            raise GapError("read_error_output", err[-300:])
        for o, n, i in same:
            old_p = [(p[0] + shifts.get(i, 0.0), *p[1:]) for p in a[f"o{o['index']}"]]
            ok, why = (_same_video(ctx, old_p, b[f"t{i}"], CHECK_TOL_VIDEO, path, o["index"], part, n["index"]) if o["codec_type"] == "video" else
                       _same_packets(old_p, b[f"t{i}"], CHECK_TOL_OTHER))
            if not ok:
                raise GapError("check_packets", f"track {i}: {why}")
        kept_new = {new_s[k]["index"] for k, (what, i) in new_of.items() if what == "same" and i in by_id}
        left = [s for s in late(ctx, part) if s.idx not in kept_new]
        if left:
            raise GapError("gap_left", ", ".join(f"[{s.idx}] {s.first_ms} ms" for s in left))
        st2 = os.stat(path)
        if (st2.st_size, st2.st_mtime) != (st.st_size, st.st_mtime):
            raise GapError("source_changed")
        ctx.check()
        replace_file(part, out)
        r.out_path, r.status = out, "fixed"
        ctx.progress(1.0)
        return r
    except Cancelled:
        r.status = r.reason = "cancelled"
        raise
    except GapError as e:
        r.status = "error" if e.code in ("no_space", "no_output", "track_map_failed", "needs_numpy") else "refused"
        r.reason, r.detail = e.code, e.detail
        return r
    except ToolError as e:
        r.reason, r.detail = "tool_failed", str(e)[-500:]
        return r
    except ReplaceError as e:
        r.reason, r.detail = e.code, e.detail[-500:]
        return r
    except (OSError, ValueError, RuntimeError) as e:
        r.reason, r.detail = "os_error", str(e)[-500:]
        return r
    finally:
        r.seconds = round(time.time() - t0, 1)
        if part and os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        ctx.emit("gap.done", path=path, status=r.status, reason=r.reason, out=r.out_path)
