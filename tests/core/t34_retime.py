"""t34 – subtitles moved along a map of the film (trackforge_core.retime): text, Blu-ray and DVD pictures.

A the timeline: where a caption goes, what is left out, what hangs over a cut
B SRT: times, markup, files without empty lines, Windows-1250, UTF-16        C ASS: times, styles and comments stay
D PGS: times, pictures bit by bit, fades, a caption cut by a cut, mkvmerge reads it        E VobSub: the same through .idx / .sub
F captions for filled places, joined with forced subtitles of the film
"""
import os
import subprocess
import sys

import tfcheck

from trackforge_core import retime, subs
from trackforge_core.align import Map, Part

sys.path.insert(0, tfcheck.SYNTH)
import make_subs_media as media  # noqa: E402

T = tfcheck.Checker("t34_retime")
a = tfcheck.args(__doc__)
W = os.path.join(a.work, "t34")
os.makedirs(W, exist_ok=True)


def p(name):
    return os.path.join(W, name)


def put(name, content, enc="utf-8"):
    with open(p(name), "wb") as fh:
        fh.write(content if isinstance(content, bytes) else content.encode(enc))
    return p(name)


def near(x, y, tol=0.0015):
    return len(x) == len(y) and all(abs(u - v) <= tol for a, b in zip(x, y) for u, v in zip(a, b))


# The film has 3 s of a logo more at the beginning, 30 s of a scene the dub has not (at 100 s) and the dub has 20 s that the film
# has not (at 200 s of the dub).
M = Map(status="found", tempo=1.0, film=400.0, dub=380.0,
        parts=[Part(3.0, 103.0, 3.0), Part(133.0, 233.0, 33.0), Part(233.0, 393.0, 13.0)])
PAL = Map(status="found", tempo=24 / 25, film=400.0, dub=384.0, parts=[Part(0.0, 200.0, 0.0), Part(210.0, 400.0, 10.0)])

# --- A the timeline
al = retime.Along(M)


def where(x, y, t=al):
    m = t(x, y)
    return None if m is None else (round(m(x), 3), round(m(y), 3))


T.check("A1 a caption of the first part is moved by its delay", where(10, 12) == (13.0, 15.0), where(10, 12))
T.check("A2 behind the missing scene by the delay of the second part", where(150, 152) == (183.0, 185.0), where(150, 152))
T.check("A3 a caption of a scene that is not in the film is left out", where(205, 207) is None, where(205, 207))
T.check("A4 a caption over a cut ends at the cut", where(98, 101.0) == (101.0, 103.0), where(98, 101.0))
T.check("A5 … and begins at it when most of it is behind the cut", where(99, 103) == (133.0, 136.0), where(99, 103))
T.check("A6 another speed", where(96, 98.4, retime.Along(PAL)) == (100.0, 102.5), where(96, 98.4, retime.Along(PAL)))
small = Map(status="found", parts=[Part(0, 100, 0.0), Part(100, 200, 0.2)], film=200, dub=200)
T.check("A7 a small step is no cut: the caption goes over it whole", where(99, 102, retime.Along(small)) == (99.2, 102.2), where(99, 102, retime.Along(small)))
T.check("A8 the last caption may hang over the end of the dub", where(379, 383) == (392.0, 396.0), where(379, 383))

# --- B SRT
caps = [(10.0, 12.5, "První <i>řádek</i>\nDruhý řádek"), (98.0, 99.5, "Před střihem"), (150.0, 152.0, "Po střihu"), (205.0, 207.0, "Scéna navíc"),
        (230.0, 233.25, "{\\an8}Nahoře")]
want = [(13.0, 15.5), (101.0, 102.5), (183.0, 185.0), (243.0, 246.25)]
n = retime.move(put("one.srt", media.srt(caps)), p("one_new.srt"), al)
got = subs.text_events(p("one_new.srt"))
T.check("B1 SRT: times by the map, the scene that is not in the film left out", n == 4 and near([e[:2] for e in got], want), got)
text = retime.read_text(p("one_new.srt"))
T.check("B2 … the words and the markup are as they were", "První <i>řádek</i>\nDruhý řádek\n" in text and "{\\an8}Nahoře" in text and text.startswith("1\n00:00:13,000"), text[:200])
tight = "1\n00:00:10,000 --> 00:00:11,000\njedna\n2\n00:00:12,000 --> 00:00:13,000\n15\n\n3\n00:00:14,000 --> 00:00:15,000\n\ntři\n\n\n"
n = retime.move(put("tight.srt", tight), p("tight_new.srt"), al)
got = subs.text_events(p("tight_new.srt"))
T.check("B3 without empty lines, with a number as the words", n == 3 and [e[3] for e in got] == ["jedna", "15", "tři"], got)
retime.move(put("old.srt", media.srt([(10, 11, "Příliš žluťoučký kůň")]).replace("\n", "\r\n"), "cp1250"), p("old_new.srt"), al)
retime.move(put("wide.srt", media.srt([(10, 11, "Příliš žluťoučký kůň")]), "utf-16"), p("wide_new.srt"), al)
T.check("B4 Windows-1250 and UTF-16 become UTF-8", all("Příliš žluťoučký kůň" in open(p(f), encoding="utf-8").read() for f in ("old_new.srt", "wide_new.srt")))
T.check("B4b … and the words are also seen where the kind of a track is found out", all([e[3] for e in subs.text_events(p(f))] == ["Příliš žluťoučký kůň"] for f in ("old.srt", "wide.srt")),
        [subs.text_events(p(f)) for f in ("old.srt", "wide.srt")])
vtt = ("WEBVTT - titulky\n\nSTYLE\n::cue { color: red }\n\nNOTE Přeložil\nněkdo jiný\n\nprvní\n00:10.000 --> 00:12.000 line:0\n<c.yellow>Jedna</c>\ndva\n\nNOTE nikdy na obrazovce\n\n"
       "druhý\n01:00:20.500 --> 01:00:22.000\n- <v Eva>Tři</v>\n")
got = retime.text_blocks(put("web.vtt", vtt))
T.check("B6 WebVTT: notes, styles and names of captions are not in the words", got == [(10.0, 12.0, "", ["Jedna", "dva"]), (3620.5, 3622.0, "", ["- Tři"])], got)
T.check("B5 nothing left = nothing is written", retime.move(put("none.srt", media.srt([(205, 206, "x")])), p("none_new.srt"), al) == 0 and not os.path.exists(p("none_new.srt")))

# --- C ASS
src = media.ass([(a_, b, x.replace("\n", "\\N")) for a_, b, x in caps]) + "Comment: 0,0:00:10.00,0:00:11.00,Default,,0,0,0,,poznámka, s čárkou\n"
n = retime.move(put("one.ass", src), p("one_new.ass"), al)
got = subs.text_events(p("one_new.ass"))
text = open(p("one_new.ass"), encoding="utf-8").read()
T.check("C1 ASS: times by the map", n == 4 and near([e[:2] for e in got], want, 0.006), got)
T.check("C2 … styles, comments and commas in the words stay", "Style: Default,Arial,20" in text and "0:00:13.00,0:00:14.00,Default,,0,0,0,,poznámka, s čárkou" in text and "První <i>řádek</i>\\NDruhý řádek" in text)

# --- D PGS
pic = [(10.0, 12.5, False), (98.0, 99.5, True), (150.0, 152.0, False), (205.0, 207.0, False), (230.0, 233.25, False)]
n = retime.move(put("one.sup", media.pgs(pic)), p("one_new.sup"), al)
got = subs.pgs_events(subs.pgs_read(p("one_new.sup")))
T.check("D1 PGS: times by the map, forced captions stay forced", n == 4 and near([e[:2] for e in got], want) and [e[2] for e in got] == [False, True, False, False], got)


def objects(path):
    return [bytes(x[3]) for s in subs.pgs_read(path) for x in s["segs"] if x[0] == 0x15]


old, new = objects(p("one.sup")), objects(p("one_new.sup"))
T.check("D2 … the pictures are bit by bit the same", new == old[:3] + old[4:], (len(old), len(new)))


def fade(t0, t1, steps):
    """one caption that fades in and out: the same object, other palettes"""
    base = media.pgs([(t0, t1, False)])
    sets, at = [], 0
    while at < len(base):                            # the first display set
        size = int.from_bytes(base[at + 11:at + 13], "big")
        sets.append(base[at:at + 13 + size])
        at += 13 + size
    first, last = b"".join(sets[:5]), b"".join(sets[5:])
    pcs = sets[0]
    mid = b""
    for k in range(steps):
        t = t0 + 0.1 * (k + 1)
        body = pcs[13:13 + 7] + b"\x00\x80\x00\x01" + pcs[13 + 11:]
        mid += media.seg(0x16, t, body) + media.seg(0x14, t, bytes([0, k + 1, 1, 235 - 20 * k, 128, 128, 255 - 50 * k])) + media.seg(0x80, t, b"")
    return first + mid + last


n = retime.move(put("fade.sup", fade(10.0, 13.0, 3) + media.pgs([(150.0, 152.0, False)])), p("fade_new.sup"), al)
shows = retime.pgs_shows(p("fade_new.sup"))
T.check("D3 a fade is one caption with its palettes", n == 2 and near([(s[0], s[1]) for s in shows], [(13.0, 13.1), (13.1, 13.2), (13.2, 13.3), (13.3, 16.0), (183.0, 185.0)])
        and len({dict(s[3])[0x14] for s in shows[:4]}) == 4, [(s[0], s[1], s[2]) for s in shows])
n = retime.move(put("cut.sup", media.pgs([(98.0, 101.5, False), (101.5, 104.0, False)])), p("cut_new.sup"), al)
got = subs.pgs_events(subs.pgs_read(p("cut_new.sup")))
T.check("D4 captions at a cut end and begin with it", n == 2 and near([e[:2] for e in got], [(101.0, 103.0), (134.5, 137.0)]), got)
times = [s["pts"] for s in subs.pgs_read(p("one_new.sup"))]
T.check("D5 the times only grow", times == sorted(times) and len(set(times)) == len(times))
r = subprocess.run(["mkvmerge", "-o", p("pgs.mkv"), p("one_new.sup"), p("fade_new.sup"), p("one_new.srt"), p("one_new.ass")], capture_output=True, text=True)
T.check("D6 mkvmerge takes all of them without a word", r.returncode == 0, r.stdout[-400:])
back = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "0", "-show_entries", "packet=pts_time", "-of", "csv=p=0", p("pgs.mkv")], capture_output=True, text=True).stdout.split()
T.check("D7 … and they are in the film where they should be", [round(float(x.strip(",")), 2) for x in back][::2] == [w[0] for w in want], back)

# --- E VobSub
put("dvd.sup", media.pgs(pic, 720, 576, 400))
subprocess.run(["ffmpeg", "-v", "error", "-y", "-copyts", "-i", p("dvd.sup"), "-c:s", "dvd_subtitle", p("dvd.mkv")], check=False)
subprocess.run(["mkvextract", p("dvd.mkv"), "tracks", "0:" + p("dvd.idx")], check=False, stdout=subprocess.DEVNULL)
if not os.path.exists(p("dvd.idx")):
    T.skip("E VobSub", "FFmpeg made no DVD subtitles")
else:
    old = subs.vobsub_events(p("dvd.idx"))
    n = retime.move(p("dvd.idx"), p("dvd_new.idx"), al)
    got = subs.vobsub_events(p("dvd_new.idx"))
    T.check("E1 VobSub: times by the map", n == len(got) == len(old) - 1 and all(abs(g[0] - w[0]) < 0.02 for g, w in zip(got, want)), [round(g[0], 2) for g in got])
    r = subprocess.run(["mkvmerge", "-o", p("dvd2.mkv"), p("dvd_new.idx")], capture_output=True, text=True)
    T.check("E2 mkvmerge reads the pair .idx / .sub", r.returncode == 0, r.stdout[-300:])

# --- F filled places
fills = [(103.0, 133.0), (393.0, 400.0)]
full = [(13.0, 15.0, "v dabingu"), (104.0, 106.0, "chybí 1"), (102.0, 103.6, "na hraně"), (131.5, 135.0, "přes konec"), (140.0, 142.0, "zase v dabingu"), (395.0, 399.0, "konec")]
n = retime.move(put("full.srt", media.srt(full)), p("fill.srt"), retime.Within(fills))
got = subs.text_events(p("fill.srt"))
T.check("F1 only the captions of the places the dub has not", n == 3 and [e[3] for e in got] == ["chybí 1", "přes konec", "konec"], got)
T.check("F2 … cut where the dub goes on", near([got[1][:2]], [(131.5, 133.5)]), got[1])
forced = put("forced.srt", media.srt([(20.0, 22.0, "NÁPIS"), (104.0, 106.0, "chybí 1")]))
n = retime.join([forced, p("fill.srt")], p("both.srt"))
got = subs.text_events(p("both.srt"))
T.check("F3 joined with the forced subtitles of the film, nothing twice", n == 4 and [e[3] for e in got] == ["NÁPIS", "chybí 1", "přes konec", "konec"], got)
n1 = retime.move(put("full.sup", media.pgs([(x, y, False) for x, y, _ in sorted(full)])), p("fill.sup"), retime.Within(fills))
n = retime.join([put("forced.sup", media.pgs([(20.0, 22.0, True), (104.5, 105.0, True)])), p("fill.sup")], p("both.sup"))
got = subs.pgs_events(subs.pgs_read(p("both.sup")))
T.check("F4 the same with pictures; what would be over each other is there once", n1 == 3 and near([e[:2] for e in got], [(20.0, 22.0), (104.5, 105.0), (131.5, 133.5), (395.0, 399.0)]), (n1, n, got))
T.check("F5 text and pictures cannot be joined", not retime.can_join("a.srt", "b.sup") and retime.can_join("a.sup", "b.sup") and not retime.can_join("a.idx", "b.idx"))
dub = retime.Within(fills, al)
T.check("F6 captions of the dub file go through the map first", dub(10, 12) is None and dub(379.5, 384) is not None)
sys.exit(T.done())
