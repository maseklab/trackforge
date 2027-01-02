"""Subtitles moved along a map (0.36.0-dev.3): every caption goes where its scene is in the film, and what belongs to a scene that is
not in the film is left out. Text (SRT, ASS), Blu-ray pictures (PGS) and DVD pictures (VobSub) stay what they are – no OCR, no new
pictures, only the times change.

The same is used the other way round: where a scene is missing in the dub and the original is heard, the captions of the full
subtitles become forced ones (fills).
"""
import os
import re
import uuid
from bisect import bisect_right
from dataclasses import dataclass

from .subs import _pcs_build, _segment, _vobsub_index, pgs_read

LEAST_SHARE, LEAST_TIME = 0.30, 0.5          # so much of a caption (or so many seconds) has to belong to a part
LONGEST = 30.0                               # s a caption can be on the screen
STEP = 0.5                                   # s: a smaller change of the delay is no cut, captions may go over it
SRT_TIME = re.compile(r"^\s*(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)(.*)$")
ASS_TIME = re.compile(r"^\s*(\d+):(\d+):(\d+)[.:](\d+)\s*$")
VTT_TIME = re.compile(r"^\s*(?:(\d+):)?(\d+):(\d+)\.(\d+)\s*-->\s*(?:(\d+):)?(\d+):(\d+)\.(\d+)")
MICRODVD = re.compile(r"^\{(\d+)\}\{(\d*)\}(.*)$")
MPL2 = re.compile(r"^\[(\d+)\]\[(\d*)\](.*)$")
TMPLAYER = re.compile(r"^(\d{1,2}):(\d\d):(\d\d)[:=](.*)$")
FRAMES = 24000 / 1001                        # MicroDVD counts frames: of a film, unless the file says otherwise (the speed is found later)


@dataclass
class Move:
    """new time = shift + time · scale, kept between lo and hi"""
    shift: float = 0.0
    scale: float = 1.0
    lo: float = 0.0
    hi: float = float("inf")

    def __call__(self, t):
        return min(self.hi, max(self.lo, self.shift + t * self.scale))


class Along:
    """Where the captions of the dub file go: along(start, end) → Move, None = the scene is not in the film. m: align.Map"""

    def __init__(self, m):
        self.m = m
        self.spans = []                          # [(from, to in the dub, Move)]
        ps = m.parts
        for k, p in enumerate(ps):
            cut = k and abs(p.delay - ps[k - 1].delay) >= STEP, k + 1 < len(ps) and abs(ps[k + 1].delay - p.delay) >= STEP
            lo = p.a if cut[0] else max(0.0, p.a - 30)
            hi = p.b if cut[1] else p.b + 30
            self.spans.append(((p.a - p.delay) * m.tempo, (p.b - p.delay) * m.tempo, Move(p.delay, 1 / m.tempo, lo, hi)))

    def __call__(self, start, end):
        best, most = None, 0.0
        for a, b, move in self.spans:
            n = min(end, b) - max(start, a)
            if n > most:
                best, most = move, n
        if best is None or most < min(LEAST_TIME, LEAST_SHARE * max(0.01, end - start)):
            # before the first and behind the last part the film goes on as it began: a caption that hangs over the edge
            return None
        return best


class Within:
    """Only the captions that are heard in the given places of the film: [(from, to)] in s. moved: where a caption goes first (Along)."""

    def __init__(self, places, moved=None):
        self.places, self.moved = sorted(places), moved
        self.starts = [p[0] for p in self.places]

    def __call__(self, start, end):
        m = self.moved(start, end) if self.moved else Move()
        if m is None:
            return None
        a, b = m(start), m(end)
        k = bisect_right(self.starts, b)
        for x, y in self.places[max(0, k - 2):k]:
            n = min(b, y) - max(a, x)
            if n >= min(0.7, 0.5 * max(0.01, b - a)):
                return Move(m.shift, m.scale, max(m.lo, x - 0.5), min(m.hi, y + 0.5))
        return None


# ---------------------------------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------------------------------
def read_text(path):
    """Text of a subtitle file whatever its letters are: UTF-8, UTF-16, otherwise Windows-1250 (older Czech subtitles)."""
    with open(path, "rb") as fh:
        data = fh.read()
    for mark, name in ((b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"), (b"\xef\xbb\xbf", "utf-8-sig")):
        if data.startswith(mark):
            return data.decode(name, "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1250", "replace")


def seconds(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac) / 10 ** len(frac)


def srt_time(t):
    n = max(0, int(round(t * 1000)))
    return f"{n // 3600000:02d}:{n // 60000 % 60:02d}:{n // 1000 % 60:02d},{n % 1000:03d}"


def ass_time(t):
    n = max(0, int(round(t * 100)))
    return f"{n // 360000}:{n // 6000 % 60:02d}:{n // 100 % 60:02d}.{n % 100:02d}"


def srt_blocks(text):
    """[(start, end, what follows the times, [lines])] – also from files without empty lines between the captions."""
    out, cur, lines = [], None, []

    def close(next_begins):
        if cur is None:
            return
        own = list(lines)
        if next_begins:                          # the number of the next caption
            while own and not own[-1].strip():
                own.pop()
            if own and own[-1].strip().isdigit():
                own.pop()
        while own and not own[-1].strip():
            own.pop()
        out.append((*cur, own))
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = SRT_TIME.match(line)
        if m:
            close(True)
            g = m.groups()
            cur, lines = (seconds(*g[0:4]), seconds(*g[4:8]), g[8].rstrip()), []
        elif cur is not None:
            lines.append(line)
    close(False)
    return out


def text_blocks(path):
    """Captions of any text file, as srt_blocks: SRT, WebVTT, MicroDVD ({frame}{frame}text), MPL2 ([0.1 s][0.1 s]text), TMPlayer
    (0:00:00:text). The last three write | between the lines and some of them do not say when a caption ends."""
    text = read_text(path)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if text.lstrip("\ufeff \n\r\t").startswith("WEBVTT"):
        out, now = [], None                       # a block is a caption only from its times on: notes, styles and names of captions are not
        for x in lines:
            m = VTT_TIME.match(x)
            if m:
                g = [v or "0" for v in m.groups()]
                now = []
                out.append((seconds(*g[:4]), seconds(*g[4:]), "", now))
            elif not x.strip():
                now = None
            elif now is not None:
                now.append(re.sub(r"</?(?:c|v|lang|ruby|rt)\b[^>]*>|<\d[\d:.]*>", "", x))
        return out
    for form, scale in ((MICRODVD, 1 / FRAMES), (MPL2, 0.1), (TMPLAYER, 1.0)):
        got = [m.groups() for m in (form.match(x.strip()) for x in lines) if m]
        if len(got) < max(3, 0.5 * sum(bool(x.strip()) for x in lines)):
            continue
        rows = []
        for g in got:
            a, b = (seconds(*g[:3], "0"), None) if form is TMPLAYER else (int(g[0]) * scale, int(g[1]) * scale if g[1] else None)
            rows.append([a, b, [_plain_line(x) for x in g[-1].split("|")]])
        if form is MICRODVD and rows and rows[0][0] <= 1 * scale and re.fullmatch(r"\d\d[.,]?\d*", "".join(rows[0][2]).strip()):
            fps = float("".join(rows.pop(0)[2]).strip().replace(",", "."))      # the first line says how many frames a second has
            if 10 < fps < 130:
                rows = [[a * FRAMES / fps, None if b is None else b * FRAMES / fps, x] for a, b, x in rows]
        rows.sort(key=lambda r: r[0])
        for n, r in enumerate(rows):
            if r[1] is None or r[1] <= r[0]:
                r[1] = min(r[0] + 5.0, rows[n + 1][0] - 0.05 if n + 1 < len(rows) else r[0] + 3.0)
        return [(a, max(a + 0.2, b), "", x) for a, b, x in rows]
    return srt_blocks(text)


def _plain_line(x):
    """Marks of MicroDVD and MPL2 in a line: {y:i}, {C:$0000ff}, / at the beginning = italics."""
    low = x.lower()
    x = re.sub(r"\{[a-zA-Z]:[^}]*\}", "", x).strip()
    italic = "{y:i}" in low or x.startswith("/")
    x = x.lstrip("/").strip()
    return f"<i>{x}</i>" if italic and x else x


def write_srt(path, blocks):
    """blocks: [(start, end, rest, [lines])]; sorted, numbered anew."""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for n, (a, b, rest, lines) in enumerate(sorted(blocks, key=lambda x: (x[0], x[1])), 1):
            fh.write(f"{n}\n{srt_time(a)} --> {srt_time(b)}{rest}\n" + "\n".join(x for x in lines if x.strip()) + "\n\n")


def _srt(src, dst, when):
    out = []
    for a, b, rest, lines in text_blocks(src):
        m = when(a, b)
        if m and any(x.strip() for x in lines):
            out.append((m(a), max(m(a) + 0.04, m(b)), rest, lines))
    if out:
        write_srt(dst, out)
    return len(out)


def _ass(src, dst, when):
    out, form, events, kept = [], None, False, 0
    for line in read_text(src).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        low = line.strip().lower()
        if low.startswith("["):
            events = low == "[events]"
        elif events and low.startswith("format:"):
            form = [x.strip().lower() for x in line.split(":", 1)[1].split(",")]
        elif events and form and (low.startswith("dialogue:") or low.startswith("comment:")) and "start" in form and "end" in form:
            head, rest = line.split(":", 1)
            v = rest.split(",", len(form) - 1)
            i, j = form.index("start"), form.index("end")
            a, b = (ASS_TIME.match(v[x]) if len(v) == len(form) else None for x in (i, j))
            if not a or not b:
                continue
            a, b = seconds(*a.groups()), seconds(*b.groups())
            m = when(a, b)
            if m is None:
                continue
            v[i], v[j] = ass_time(m(a)), ass_time(max(m(a) + 0.04, m(b)))
            line = head + ":" + ",".join(v)
            kept += low.startswith("dialogue:")
        out.append(line)
    if kept:
        with open(dst, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(out))
    return kept


# ---------------------------------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------------------------------
def pgs_shows(path):
    """What is on the screen of a PGS file: [(start s, end s, new, [segments without times])]. Every entry stands on its own (window,
    palette and pictures in it); new = a new caption, otherwise the same one with another palette (a fade)."""
    sets = pgs_read(path)
    wds, pds, ods, out, shown = None, {}, {}, [], None
    for n, s in enumerate(sets):
        pcs = s["pcs"]
        if pcs["state"] & 0x80:                      # the start of an epoch: earlier definitions are gone
            pds, ods = {}, {}
        frag = {}
        for typ, _p, _d, data in s["segs"]:
            if typ == 0x17:
                wds = bytes(data)
            elif typ == 0x14 and data:
                pds[data[0]] = bytes(data)
            elif typ == 0x15 and len(data) >= 4:
                oid, seq = data[0] << 8 | data[1], data[3]
                if seq & 0x80 or oid not in frag:
                    frag[oid] = [bytes(data)]
                else:
                    frag[oid].append(bytes(data))
        ods.update(frag)
        start = s["pts"] / 90000
        end = sets[n + 1]["pts"] / 90000 if n + 1 < len(sets) else start + 4.0
        objs = pcs["objs"]
        if not objs and pcs["pal_upd"] and out and shown:      # only the palette of what is shown changes
            objs = shown
        if not objs or not wds or not all(o["id"] in ods for o in objs):
            shown = None
            continue
        key = tuple(sorted(o["id"] for o in objs))
        new = shown is None or tuple(sorted(o["id"] for o in shown)) != key or bool(frag)
        segs = [(0x16, _pcs_build(pcs, objs, 0x80)), (0x17, wds)]
        if pcs["pal_id"] in pds:
            segs.append((0x14, pds[pcs["pal_id"]]))
        segs += [(0x15, p) for oid in dict.fromkeys(o["id"] for o in objs) for p in ods[oid]] + [(0x80, b"")]
        out.append((start, max(start, end), new, segs))
        shown = objs
    return out


def write_pgs(path, shows):
    """shows as from pgs_shows, in the order of time; the screen is cleared after every caption."""
    out = bytearray()
    shows = [s for s in sorted(shows, key=lambda s: s[0]) if s[1] - s[0] > 0.001]
    last = -1
    for n, (a, b, _new, segs) in enumerate(shows):
        pts = max(last + 1, int(round(a * 90000)))
        for typ, data in segs:
            out += _segment(typ, pts, 0, data)
        last = pts
        nxt = shows[n + 1][0] if n + 1 < len(shows) else None
        if nxt is None or nxt - b > 0.001:
            pts = max(last + 1, int(round(b * 90000)))
            head = segs[0][1]
            out += _segment(0x16, pts, 0, head[:7] + b"\x00\x00" + head[9:10] + b"\x00")
            out += _segment(0x17, pts, 0, segs[1][1])
            out += _segment(0x80, pts, 0, b"")
            last = pts
    with open(path, "wb") as fh:
        fh.write(out)


def _pgs_moved(src, when):
    shows, out, n, count = pgs_shows(src), [], 0, 0
    while n < len(shows):
        k = n + 1                                    # one caption with its fades
        while k < len(shows) and not shows[k][2] and shows[k][0] - shows[k - 1][1] < 0.001:
            k += 1
        m = when(shows[n][0], shows[k - 1][1])
        if m is not None:
            out += [(m(a), m(b), new, segs) for a, b, new, segs in shows[n:k]]
            count += 1
        n = k
    return out, count


def _pgs(src, dst, when):
    out, count = _pgs_moved(src, when)
    if count:
        write_pgs(dst, out)
    return count


def _vobsub(src, dst, when):
    from .subs import _spu_info, _vobsub_spu
    head, entries = _vobsub_index(src)
    with open(os.path.splitext(src)[0] + ".sub", "rb") as fh:
        data = fh.read()
    out, lines = bytearray(), []
    for n, (t, at, line) in enumerate(entries):
        chunk = data[at:entries[n + 1][1] if n + 1 < len(entries) else len(data)]
        dur = _spu_info(_vobsub_spu(chunk))[1]
        nxt = entries[n + 1][0] if n + 1 < len(entries) and entries[n + 1][0] > t else t + LONGEST
        m = when(t, min(nxt, t + (dur if dur and dur < LONGEST else 4.0)))         # some programs write a duration of days
        if m is None:
            continue
        v = max(0, int(round(m(t) * 1000)))
        stamp = f"timestamp: {v // 3600000:02d}:{v // 60000 % 60:02d}:{v // 1000 % 60:02d}:{v % 1000:03d}, filepos: {len(out):09x}"
        lines.append((v, stamp + "\n"))
        out += chunk
    if not lines:
        return 0
    with open(os.path.splitext(dst)[0] + ".sub", "wb") as fh:
        fh.write(out)
    with open(dst, "w", encoding="latin-1", newline="") as fh:
        fh.write("".join(head).rstrip("\r\n") + "\n" + "".join(x for _v, x in lines))
    return len(lines)


# ---------------------------------------------------------------------------------------------------
def kind_of(path):
    """srt | ass | pgs | vobsub | text (other text, it becomes SRT), "" = no subtitles"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".sub" and os.path.exists(os.path.splitext(path)[0] + ".idx"):
        return ""                                    # the pictures of a VobSub; the file to open is the .idx
    return {".srt": "srt", ".ass": "ass", ".ssa": "ass", ".sup": "pgs", ".idx": "vobsub", ".vtt": "text", ".sub": "text"}.get(ext, "")


def move(src, dst, when):
    """Writes the captions of src with new times into dst (the same format, other text as SRT). when(start, end) → Move or None. Returns
    how many captions are in it; 0 = nothing was written."""
    fn = {"srt": _srt, "text": _srt, "ass": _ass, "pgs": _pgs, "vobsub": _vobsub}.get(kind_of(src))
    if fn is None:
        raise ValueError(f"unknown subtitles: {os.path.basename(src)}")
    return fn(src, dst, when)


def join(sources, dst):
    """Puts the captions of several files of one format (SRT or PGS) into one. Returns how many there are."""
    kinds = {kind_of(p) for p in sources}
    if kinds == {"srt"}:
        blocks, seen = [], set()
        for p in sources:
            for b in srt_blocks(read_text(p)):
                key = (round(b[0], 1), "".join(b[3]).strip())
                if key not in seen:                  # a caption that is in both
                    seen.add(key)
                    blocks.append(b)
        write_srt(dst, blocks)
        return len(blocks)
    if kinds == {"pgs"}:
        shows = []
        for p in sources:
            own = pgs_shows(p)
            shows += [s for s in own if not any(s[0] < x[1] and x[0] < s[1] for x in shows)]
        shows.sort(key=lambda s: s[0])
        write_pgs(dst, shows)
        return sum(1 for s in shows if s[2])
    raise ValueError("cannot be joined")


def can_join(a, b):
    return kind_of(a) == kind_of(b) and kind_of(a) in ("srt", "pgs")


# ---------------------------------------------------------------------------------------------------
# From a film
# ---------------------------------------------------------------------------------------------------
def take(ctx, path, tracks, tmp):
    """Subtitle tracks of a film as files: {idx: file}. Also from MP4, TS and M2TS: those go through a small MKV first."""
    from . import subs
    if not tracks:
        return {}
    src, ids = path, {t["idx"]: t["mkv_id"] for t in tracks}
    if not path.lower().endswith((".mkv", ".mks", ".mka")):
        src = os.path.join(tmp, f"subs_{uuid.uuid4().hex[:6]}.mks")
        ctx.run([ctx.tools.mkvmerge, "-q", "-o", src, "--no-audio", "--no-video", "--no-chapters", "--no-attachments", "--no-global-tags",
                 "--subtitle-tracks", ",".join(str(t["mkv_id"]) for t in tracks), path])
        ids = {t["idx"]: n for n, t in enumerate(sorted(tracks, key=lambda t: t["mkv_id"]))}
    folder = os.path.join(tmp, f"subs_{uuid.uuid4().hex[:6]}")
    os.makedirs(folder)
    return subs.extract(ctx, src, [dict(t, mkv_id=ids[t["idx"]]) for t in tracks], folder)


def chapters(ctx, path, m, out):
    """Chapters of the dub file moved along the map into the file out (XML for mkvmerge). Returns how many there are, 0 = nothing."""
    from xml.etree import ElementTree
    when = Along(m)
    text = (ctx.run([ctx.tools.mkvextract, path, "chapters", "-"]) or "").lstrip("\ufeff \r\n")
    try:
        root = ElementTree.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", text)) if "<ChapterAtom>" in text else None
    except ElementTree.ParseError:
        root = None
    if root is None:
        return 0
    n = 0
    for edition in root.iter("EditionEntry"):
        last = -1.0
        for atom in list(edition.findall("ChapterAtom")):
            begin = atom.find("ChapterTimeStart")
            g = re.match(r"\s*(\d+):(\d+):(\d+)(?:\.(\d+))?", begin.text or "") if begin is not None else None
            t = seconds(g[1], g[2], g[3], g[4] or "0") if g else None
            move = when(t, t + 5.0) if g else None
            at = move(t) if move else None
            if at is None or at <= last:
                edition.remove(atom)
                continue
            last = at
            v = int(round(at * 1000))
            begin.text = f"{v // 3600000:02d}:{v // 60000 % 60:02d}:{v // 1000 % 60:02d}.{v % 1000:03d}000000"
            for x in atom.findall("ChapterTimeEnd") + atom.findall("ChapterAtom"):
                atom.remove(x)
            n += 1
    if n:
        ElementTree.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)
    return n
