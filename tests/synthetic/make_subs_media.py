"""Generates small films with subtitles of every kind for the test of the subtitles in the core (t21): 10 minutes of a tiny picture.

  roles.mkv    Czech: full text, SDH text, forced text, commentary by other times, PGS with some forced captions, PGS all forced,
               PGS with more captions; English: full text labelled as forced (wrong), an empty track, DVD subtitles
  dups.mkv     the same words as SRT, as ASS and as SRT with markup; another language; the same PGS twice; an empty SRT and an
               empty PGS; a cover image attached
  ass.mkv      ASS with drawings, positions and styles, ASS that is an SRT of the film already, ASS with drawings only, a font
  pgs.mkv      Czech PGS without forced captions, Czech PGS with some, English PGS, SRT, names of tracks with labels
  pgs_has.mkv  Czech PGS with a forced track already;  pgs_none.mkv  Czech PGS without any forced caption

Usage:  python make_subs_media.py <output_folder>      Requires ffmpeg (libx264) and mkvmerge.
"""
import os
import random
import struct
import subprocess
import sys

MEDIA_VERSION = "1"
DUR = 600
HEAD = """[Script Info]
ScriptType: v4.00+
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,1,2,10,10,10,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def seg(typ, t, payload):
    return b"PG" + struct.pack(">IIBH", int(t * 90000), 0, typ, len(payload)) + payload


def pgs(captions, w=1920, h=1080, y=900):
    """PGS from [(start, end, forced)]: every caption is an epoch with one small object."""
    out = b""
    for n, (a, b, forced) in enumerate(captions):
        def pcs(state, objs, t):
            return seg(0x16, t, struct.pack(">HHBHBBBB", w, h, 0x10, n * 2 & 0xFFFF, state, 0, 0, len(objs)) + b"".join(objs))
        wds = struct.pack(">BBHHHH", 1, 0, 100, y, 16, 4)
        line = bytes([1]) * (8 + n % 8) + bytes([2]) * (8 - n % 8) + b"\x00\x00"
        ods = struct.pack(">HBB", 0, 0, 0xC0)
        body = struct.pack(">HH", 16, 4) + line * 4
        ods += struct.pack(">I", len(body))[1:] + body
        out += pcs(0x80, [struct.pack(">HBBHH", 0, 0, 0x40 if forced else 0, 100, y)], a) + seg(0x17, a, wds)
        out += seg(0x14, a, bytes([0, 0]) + bytes([1, 235, 128, 128, 255, 2, 16, 128, 128, 255])) + seg(0x15, a, ods) + seg(0x80, a, b"")
        out += pcs(0x00, [], b) + seg(0x17, b, wds) + seg(0x80, b, b"")
    return out


def stamp(t, dot=","):
    h, m, s = int(t // 3600), int(t // 60) % 60, t % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",") if dot == "," else f"{h}:{m:02d}:{s:05.2f}"


def srt(captions):
    return "".join(f"{n}\n{stamp(a)} --> {stamp(b)}\n{x}\n\n" for n, (a, b, x) in enumerate(captions, 1))


def ass(captions):
    return HEAD + "".join(f"Dialogue: 0,{stamp(a, '.')},{stamp(b, '.')},Default,,0,0,0,,{x}\n" for a, b, x in captions)


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda n: os.path.join(out, n)   # noqa: E731
    rng = random.Random(4)

    def put(name, content):
        with open(p(name), "wb") as fh:
            fh.write(content if isinstance(content, bytes) else content.encode("utf-8"))

    def mk(name, *a):
        r = subprocess.run(["mkvmerge", "-q", "-o", p(name), p("v.mkv"), *a], capture_output=True, text=True)
        if r.returncode not in (0, 1):
            raise RuntimeError(r.stdout + r.stderr)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x36:rate=5", "-f", "lavfi", "-i", "sine=440:r=48000", "-t", str(DUR),
                    "-map", "0", "-map", "1", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "ac3", "-b:a", "96k",
                    "-metadata:s:a:0", "language=eng", p("v.mkv")], check=True)
    times = [(4.0 + 6 * i + rng.uniform(0, 2), 2.5) for i in range(96)]
    words = ["dům", "kočka", "Příliš žluťoučký kůň", "pojď sem", "nevím", "dobrý den"]
    full = [(a, a + d, f"{rng.choice(words)} {n}") for n, (a, d) in enumerate(times)]
    put("full.srt", srt(full))
    put("english.srt", srt([(a, b, "word " + x) for a, b, x in full]))
    put("sdh.srt", srt([(a, b, f"[dveře vrzají]\n{x}" if n % 5 == 0 else f"JOHN: {x}" if n % 5 == 1 else x) for n, (a, b, x) in enumerate(full)]))
    put("forced.srt", srt([(a, b, "nápis " + x) for a, b, x in full[::30]]))
    put("comment.srt", srt([(a + 3.2, a + 5.0, "a tady jsme " + x) for a, b, x in full]))
    put("empty.srt", srt([(1, 2, "<i></i>")]))
    put("full.ass", ass([(a, b, r"{\an8\i1}" + x + r"{\i0}") for a, b, x in full]))
    put("full_tags.srt", srt([(a, b, f"<i>{x.upper()}</i>") for a, b, x in full]))
    put("signs.ass", ass([(a, b, r"{\pos(10,20)}" + x + r"\Ndruhý řádek") for a, b, x in full[::4]] + [(5, 6, r"{\p1}m 0 0 l 100 0 100 100 0 100{\p0}")]))
    put("drawn.ass", ass([(a, b, r"{\p1}m 0 0 l 100 0 100 100 0 100{\p0}") for a, b, x in full[::10]]))
    put("some.sup", pgs([(a, b, n % 16 == 0) for n, (a, b, _x) in enumerate(full)]))
    put("plain.sup", pgs([(a, b, False) for a, b, _x in full]))
    put("all.sup", pgs([(a, b, True) for a, b, _x in full[::12]]))
    put("more.sup", pgs(sorted([(a, b, False) for a, b, _x in full] + [(a + 2.6, a + 3.4, False) for a, b, _x in full[::5]])))
    put("dvd.sup", pgs([(a, b, n % 16 == 0) for n, (a, b, _x) in enumerate(full)], 720, 576, 400))
    put("few.sup", pgs([(5, 6, False)]))
    put("font.ttf", bytes(2000))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", p("cover.jpg")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", p("dvd.sup"), "-c:s", "dvd_subtitle", p("dvd.mkv")], check=False)
    # through .idx / .sub: FFmpeg gives the captions a duration of 49 days
    subprocess.run(["mkvextract", p("dvd.mkv"), "tracks", "0:" + p("dvd.idx")], check=False, stdout=subprocess.DEVNULL)
    dvd = ["--language", "0:eng", p("dvd.idx")] if os.path.exists(p("dvd.idx")) else []
    L = lambda lang, f, *o: ["--language", f"0:{lang}", *o, p(f)]   # noqa: E731
    mk("roles.mkv", *L("cze", "full.srt"), *L("cze", "sdh.srt"), *L("cze", "forced.srt"), *L("cze", "comment.srt"), *L("cze", "some.sup"),
       *L("cze", "all.sup"), *L("cze", "more.sup"), *L("eng", "english.srt", "--forced-display-flag", "0:yes"),
       *L("eng", "full.ass", "--track-name", "0:SDH"), *L("eng", "comment.srt", "--track-name", "0:Commentary"), *dvd)
    mk("dups.mkv", *L("cze", "full.ass"), *L("cze", "full.srt"), *L("cze", "full_tags.srt", "--track-name", "0:Druhé"), *L("slo", "full.srt"),
       *L("cze", "full.srt", "--forced-display-flag", "0:yes"), *L("cze", "plain.sup"), *L("cze", "plain.sup"), *L("eng", "plain.sup"), *L("cze", "empty.srt"),
       "--attachment-mime-type", "image/jpeg", "--attach-file", p("cover.jpg"))
    # a PGS track without a packet: everything of it is cut away
    subprocess.run(["mkvmerge", "-q", "-o", p("cut.mkv"), "--split", "parts:00:05:00-00:06:00", p("v.mkv"), *L("cze", "few.sup"), *L("cze", "full.srt"),
                    *L("eng", "empty.srt")], check=False)
    os.replace(p("cut.mkv"), p("empty.mkv"))
    mk("ass.mkv", *L("cze", "signs.ass", "--track-name", "0:Nápisy", "--hearing-impaired-flag", "0:yes"), *L("cze", "full.srt"), *L("cze", "full.ass"),
       *L("eng", "drawn.ass"), *L("eng", "full.ass", "--forced-display-flag", "0:yes"), "--attachment-mime-type", "application/x-truetype-font", "--attach-file", p("font.ttf"))
    mk("pgs.mkv", *L("eng", "plain.sup", "--track-name", "0:English"), *L("cze", "full.srt", "--track-name", "0:Czech (forced)"), *L("cze", "plain.sup", "--track-name", "0:CZ BD"),
       *L("cze", "some.sup"), *L("eng", "english.srt", "--track-name", "0:English SDH"), *L("ger", "more.sup"))
    mk("pgs_has.mkv", *L("cze", "some.sup"), *L("cze", "all.sup", "--forced-display-flag", "0:yes"))
    mk("pgs_none.mkv", *L("cze", "plain.sup"))
    for f in os.listdir(out):
        if f.endswith((".srt", ".ass", ".ttf", ".jpg", ".idx", ".sub")) or f in ("dvd.mkv", "v.mkv", "few.sup", "more.sup", "dvd.sup"):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "subs_media")
