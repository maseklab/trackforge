"""Is the file of a finished film whole? Three depths: its header (quick: the integrity check of the desktop app, a file that was not copied to its
end, a track some sound is missing in), every packet read and the sound decoded (read: where a piece is missing, a file that ends early, broken
sound), and the picture decoded as well (decode: on a small NAS it takes hours). Nothing is written and nothing is repaired: a damaged film has to
be got again."""
import os
import re
import threading
from dataclasses import asdict, dataclass, field

from . import clean
from .dts.model import BENIGN_STDERR
from .probe import ffprobe_json, mkvmerge_info, probe_tracks

QUICK, READ, DECODE = "quick", "read", "decode"
HOWS = (QUICK, READ, DECODE)
OK, WARN, BAD = "ok", "warn", "bad"

GAP = 0.3                     # s; nothing in the picture nor in any sound for longer = a piece of the film is missing
TRACK_GAP = 1.0               # s; the same in one audio track only
ALONE_GAP = 2.0               # s; a film without sound: the picture itself
LONGEST = 0.25                # s; packets of sound are shorter, a longer one only says that nothing follows for a while
EARLY = 10.0                  # s; the last packet this much before the end the header promises
NEAR = 5.0                    # s; messages nearer to each other speak of one place
JOIN = 1.0                    # s; two missing pieces with less than this between them are one
START = 1.0                   # s; a few messages at the very beginning are usual (the sound or the picture was cut there)
MAX_PLACES = 12
TAIL = 64 * 1024              # bytes at the end that are looked at: a copy made by Windows has its full size at once and zeros where nothing was written yet
THIN = 0.5                    # s of sound missing somewhere in a track before it is said
NO_PACKETS = ("truehd", "mlp")    # over a thousand packets a second: only decoded, their times are not watched
PICTURES = {"h264", "hevc", "av1", "libdav1d", "vc1", "mpeg2video", "mpeg1video", "mpeg4", "vp9", "vp8", "msmpeg4v3", "wmv3", "prores"}
SAME_AS = {"dca": "dts", "mp3float": "mp3", "libdav1d": "av1"}         # decoder → codec
# problems of a container that stop the reading altogether
DISK = ("input/output error", "error during demuxing", "i/o error", "read error at pos")


@dataclass
class Health:
    """problem: "" | missing, incomplete, duration, no_video, no_audio (the header) | unreadable, holes, ends_early (read). short, size: bytes that are missing at the end and
    bytes the whole file should have. thin: [{"idx", "lang", "codec", "s"}] audio tracks with s seconds less of sound than their length, by the header (where, only reading
    says). holes: [{"a", "b"}] seconds of the film that are missing; track_holes: the same in one audio track; errors: [{"what": sound | picture | file, "codec", "idx",
    "t", "to", "n"}], n messages between the times t and to. more_errors: places that did not fit into the list."""
    how: str = QUICK
    problem: str = ""
    detail: str = ""
    duration: float = None
    ends: float = None            # where the last packet ends
    audio: int = 0
    subs: int = 0
    pictures: int = 0
    short: int = 0
    size: int = 0
    late: list = field(default_factory=list)
    thin: list = field(default_factory=list)
    holes: list = field(default_factory=list)
    track_holes: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    more_errors: int = 0

    @property
    def state(self):
        return BAD if self.problem else WARN if self.pictures or self.thin or self.track_holes or self.errors else OK

    def to_dict(self):
        return {**asdict(self), "state": self.state}


def _number(b, i):
    """(number, bytes it takes) of an EBML size; None = "unknown", a live recording."""
    n = 1
    while n <= 8 and not b[i] & (0x80 >> (n - 1)):
        n += 1
    v = int.from_bytes(b[i:i + n], "big") & ((1 << (7 * n)) - 1)
    return (None if v == (1 << (7 * n)) - 1 else v), n


def missing_end(path):
    """(bytes missing at the end, bytes the file should have): an MKV says at its beginning how long it is. (0, 0) = whole, or it does not say. What Windows copies has
    its full size from the beginning, then zeros are at the end."""
    have = os.path.getsize(path)
    with open(path, "rb") as fh:
        b = fh.read(4096)
        if b[:4] != b"\x1a\x45\xdf\xa3":
            return 0, 0
        size, n = _number(b, 4)
        i = 4 + n + (size or 0)
        if b[i:i + 4] != b"\x18\x53\x80\x67" or i + 12 > len(b):
            return 0, 0
        size, n = _number(b, i + 4)
        if size is None:
            return 0, 0
        whole = i + 4 + n + size
        if have < whole:
            return whole - have, whole

        def empty(at):
            fh.seek(at)
            x = fh.read(TAIL)
            return not x.strip(b"\0")
        if have < 2 * TAIL or not empty(have - TAIL):
            return 0, whole
        good, bad = 0, have - TAIL                         # the zeros begin between them
        while bad - good > TAIL:
            mid = (good + bad) // 2
            good, bad = (good, mid) if empty(mid) else (mid, bad)
        return have - bad, whole


def _thin(ctx, path, tracks):
    """Tracks with less sound than their length, by what mkvmerge (or MakeMKV) counted when it wrote this very file."""
    info = mkvmerge_info(ctx, path)
    written = re.sub(r"[TZ]", " ", ((info.get("container") or {}).get("properties") or {}).get("date_utc") or "").strip()
    frame = {t.get("id"): (t.get("properties") or {}).get("default_duration") for t in info.get("tracks") or []}
    # the counts from FFprobe: mkvmerge names them only in its newer versions. "DURATION-eng" is the same as "DURATION"
    counted = {s.get("index"): {k.lower().split("-")[0]: v for k, v in (s.get("tags") or {}).items()} for s in ffprobe_json(ctx, path).get("streams") or []}
    out = []
    for a in tracks:
        t, d = counted.get(a["idx"]) or {}, frame.get(a["mkv_id"])
        if not written or t.get("_statistics_writing_date_utc") != written or not d:
            continue
        try:
            h, m, s = t["duration"].split(":")
            left = int(h) * 3600 + int(m) * 60 + float(s) - int(t["number_of_frames"]) * d / 1e9
        except (KeyError, ValueError):
            continue
        if left >= THIN:
            out.append({"idx": a["idx"], "lang": a["lang_raw"], "codec": a["codec"], "s": round(left, 2)})
    return out


class _Times:
    """What the list of packets says about time: per stream the end of what was seen and the places without anything."""

    def __init__(self, watch):
        self.watch, self.tb = watch, {}                   # watch {number in the output: (kind, index in the film)}
        self.end, self.gaps, self.now, self.n, self.usual = {}, {k: [] for k in watch}, 0.0, {}, {}
        self.lock = threading.Lock()

    def line(self, ln):
        if ln.startswith("#"):
            if ln.startswith("#tb"):
                i, f = ln[3:].split(":")
                a, b = f.split("/")
                self.tb[int(i)] = int(a) / int(b)
            return
        p = ln.split(",", 4)
        i = int(p[0])
        kind, _ = self.watch[i]
        tb = self.tb.get(i, 0.001)
        t, d = int(p[1]) * tb, int(p[3]) * tb              # the order of decoding: pictures are not stored in the order of time
        if kind == "audio":                                # some FLAC has packets over a second: then all of them are like that
            d = min(d, max(LONGEST, 1.5 * self.usual.setdefault(i, d if d < 2 else 0.0)))
        e = self.end.get(i)
        self.n[i] = self.n.get(i, 0) + 1
        if e is not None and t - e > GAP:
            self.gaps[i].append((e, t))
        self.end[i] = max(e or 0.0, t + d)
        self.now = max(self.now, t)

    def holes(self):
        """(places where the whole film has nothing, places where only one audio track has nothing)"""
        pic = [i for i, (k, _) in self.watch.items() if k == "video" and self.n.get(i)]
        snd = [i for i, (k, _) in self.watch.items() if k == "audio" and self.n.get(i)]
        whole, alone = [], []
        for a, b in self.gaps[pic[0]] if pic else []:
            rest = [next(((x, y) for x, y in self.gaps[i] if min(y, b) - max(x, a) > 0.5 * (b - a)), None) for i in snd if self.end[i] >= b]
            if rest and all(rest) or not rest and b - a >= ALONE_GAP:
                h = {"a": round(max([a] + [x for x, _ in rest]), 2), "b": round(min([b] + [y for _, y in rest]), 2)}
                if whole and h["a"] - whole[-1]["b"] <= JOIN:
                    whole[-1]["b"] = h["b"]
                else:
                    whole.append(h)
        for i in snd:
            for x, y in self.gaps[i]:
                if y - x >= TRACK_GAP and not any(min(y, h["b"]) - max(x, h["a"]) > 0 for h in whole):
                    alone.append({"idx": self.watch[i][1], "a": round(x, 2), "b": round(y, 2)})
        return whole, alone


SOURCE = re.compile(r"\[(aist|vist)#\d+:(\d+)/(\w+)")
DECODER = re.compile(r"^\[(\w+) @ ")


def _about(ln):
    """(what, codec, number of the stream or None) a message speaks of; None = of nothing that matters."""
    low = ln.lower()
    if not ln.strip() or any(b.lower() in low for b in BENIGN_STDERR):
        return None
    m = SOURCE.search(ln)
    if m:
        return ("sound" if m[1] == "aist" else "picture"), m[3], int(m[2])
    m = DECODER.match(ln)
    if ln.startswith("[in#") or "matroska" in ln[:40]:
        return "file", "", None
    if m:
        codec = SAME_AS.get(m[1], m[1])
        return ("picture" if m[1] in PICTURES or codec in PICTURES else "sound"), codec, None
    return ("file", "", None) if any(x in low for x in DISK) else None


def _places(seen, tracks):
    """Messages [(t, what, codec, idx)] put together: one entry for messages about the same thing near each other."""
    out, single = [], {}
    for a in tracks:
        single.setdefault(a["codec"], []).append(a["idx"])
    for t, what, codec, idx in sorted(seen, key=lambda x: x[0]):
        if what == "sound" and idx is None and len(single.get(codec, [])) == 1:
            idx = single[codec][0]                        # the only track of this kind
        for p in reversed(out):
            if p["what"] == what and p["codec"] == codec and t - p["last"] <= NEAR and (p["idx"] is None or idx is None or p["idx"] == idx):
                p["n"], p["last"], p["idx"] = p["n"] + 1, t, p["idx"] if p["idx"] is not None else idx
                break
        else:
            out.append({"what": what, "codec": codec, "idx": idx, "t": round(t, 1), "n": 1, "last": t})
    return [{"what": p["what"], "codec": p["codec"], "idx": p["idx"], "t": p["t"], "to": round(p["last"], 1), "n": p["n"]} for p in out if p["t"] >= START or p["n"] > 3]


def _read(ctx, path, r, tracks, picture):
    """Every packet read once; the sound (and the picture) decoded on the way."""
    watch, maps = {}, []
    from .dts.proof import _ffprobe_full
    streams = [s for s in _ffprobe_full(ctx, path).get("streams", []) if not (s.get("disposition") or {}).get("attached_pic")]
    for s in streams:
        kind = s.get("codec_type")
        # without subtitles: the list would wait for the next of them, and the messages would seem to come seconds too early
        if kind in ("video", "audio") and s.get("codec_name") not in NO_PACKETS:
            watch[len(watch)] = (kind, s["index"])
            maps += ["-map", f"0:{s['index']}"]
    cmd = [ctx.tools.ffmpeg, "-v", "repeat+error", "-nostdin", "-err_detect", "crccheck", "-copyts", "-i", path] + maps + ["-c", "copy", "-max_interleave_delta", "500000", "-f", "framecrc", "pipe:1"]
    for s in streams:
        if s.get("codec_type") == "audio" or picture and s.get("codec_type") == "video":
            cmd += ["-map", f"0:{s['index']}", "-f", "null", "-"]
    times, seen, said, dur = _Times(watch), [], [], r.duration or 0.0

    def packet(ln):
        times.line(ln)
        if dur:
            ctx.progress(min(0.99, times.now / dur))

    def message(ln):
        about = _about(ln)
        if about:
            seen.append((times.now, *about))
            if about[0] == "file":
                said.append(ln.split("] ", 1)[-1].strip())
    rc = ctx.run_pipes(cmd, packet, message)
    whole, r.track_holes = times.holes()
    r.holes, r.ends = whole, round(max(times.end.values(), default=0.0), 2)
    by = {a["idx"]: a for a in tracks}
    for h in r.track_holes:
        h.update(lang=by.get(h["idx"], {}).get("lang_raw", ""), codec=by.get(h["idx"], {}).get("codec", ""))
    places = _places([x for x in seen if not any(h["a"] - NEAR <= x[0] <= h["b"] + NEAR for h in whole)], tracks)
    for p in places:
        p["lang"] = by.get(p["idx"], {}).get("lang_raw", "")
    if any(x in s.lower() for s in said for x in DISK) or rc != 0 and not times.end:
        r.problem, r.detail = "unreadable", next((s for s in said if any(x in s.lower() for x in DISK)), said[-1] if said else f"ffmpeg {rc}")[:200]
    elif whole:
        r.problem, r.detail = "holes", (said[0] if said else "")[:200]
    elif dur and r.ends < dur - EARLY:
        r.problem, r.detail = "ends_early", (said[-1] if said else "")[:200]
        places = [p for p in places if p["what"] != "file" or p["t"] < r.ends - NEAR]          # the cut itself
    r.errors, r.more_errors = places[:MAX_PLACES], max(0, len(places) - MAX_PLACES)


def examine(ctx, path, how=QUICK):
    """Returns Health. Raises only what the tools cannot do at all (ToolError, OSError) and Cancelled."""
    c = clean.check(ctx, path)
    r = Health(how, c.problem, c.detail, c.duration, None, c.audio, c.subs, c.pictures, late=[{"idx": t.idx, "lang": t.lang, "ms": t.first_ms} for t in c.late])
    if c.problem == "missing" or not os.path.exists(path):
        return r
    r.short, r.size = missing_end(path)
    if r.short and c.problem in ("", "duration"):
        r.problem = "incomplete"
    if how == QUICK or c.problem == "duration":
        if not c.problem:
            r.thin = _thin(ctx, path, probe_tracks(ctx, path, estimate=False)["audio"])
        return r
    first = r.problem, r.detail
    r.problem = r.detail = ""
    _read(ctx, path, r, probe_tracks(ctx, path, estimate=False)["audio"], how == DECODE)
    if not r.problem:
        r.problem, r.detail = first
    return r
