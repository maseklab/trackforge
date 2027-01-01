"""Generates picture subtitles with known words for the test of reading them (t47): the captions are drawn by FFmpeg (libass) and packed
as Blu-ray (PGS) and DVD (VobSub) subtitles.

  cs.sup, sk.sup, en.sup, de.sup   1920 × 1080, letters with an outline, some captions leaning, at the top, forced
  cs2.sup                          another font, lines so near each other that hooks of one reach into the other
  dvd.idx / dvd.sub                720 × 576, four colours
  noise.sup                        strokes that are no letters: a writing nobody can read
  film.mkv                         two minutes of a small picture with Czech and English PGS, Czech DVD and English SRT subtitles
  only.mkv                         the same with pictures only
  texts.json                       what is written in them: {name: [[start, end, text, leaning, top, forced]]}

Usage:  python make_pictures_media.py <output_folder>      Requires ffmpeg (libx264, libass), mkvmerge, mkvextract and a few fonts."""
import json
import os
import struct
import subprocess
import sys

import numpy as np

MEDIA_VERSION = "2"
CS = ["Příliš žluťoučký kůň\núpěl ďábelské ódy.", "-Kde jsi byl?\n-Nikde. Počkej na mě!", "Říkal, že přijde v 18:30.", "To stojí 2 500 korun, ne?", "No tak... pojď už, prosím.",
      "Vraťte se domů,\ndokud to ještě jde.", "Ty jsi blázen!", "Viděl jsem „Čaroděje“ dvakrát.", "Já vím, ale nevěděl jsem,\njak to všechno patří.", "Šťastný nový rok, Evo.",
      "JAN: Haló? Slyšíte mě?", "Nech toho, Marku.", "Ahoj.", "Musíme ho najít dřív než oni.", "Ne, ne, ne...", "Ať žije král!", "Kolik je hodin?\nUž je skoro půlnoc.", "Nádherné místo, viďte?",
      "Ženy a děti první!", "Úžasné. Je to přesně ono."]
SK = ["Kŕdeľ šťastných ďatľov učí\npri ústí Váhu mĺkveho koňa.", "-Čo sa stalo?\n-Neviem, ale poď sem.", "Ľúbim ťa, Anička.", "Môžeš mi pomôcť?", "Dnes večer o ôsmej.", "Nechoď tam, je to pasca!"]
EN = ["It's basically a popularity contest.", "-I'll see you later.\n-Yeah, I'm sure you will.", "What if he takes it and dies,\nand our prints are on the tin?", "(phone ringing)", "JOHN: I don't know what you want.",
      "You're not going anywhere.", "I thought I knew everything\nabout you, Bill.", "That's all right.", "Well, she's just like her father.", "Meet me at 221 Baker Street.", "No!", "We've got 10 minutes left.",
      "Who told you that? Illinois?", "Let's go home."]
DE = ["Zwölf Boxkämpfer jagen Viktor\nquer über den großen Sylter Deich.", "-Wie heißt du?\n-Jürgen. Und du?", "Das weiß ich nicht.", "Schöne Grüße aus Köln!", "Können wir jetzt gehen?"]
FONTS = {"cs": ("Liberation Sans", 62, 0), "sk": ("DejaVu Sans", 54, 0), "en": ("Liberation Sans", 64, 1), "de": ("Liberation Serif", 66, 0), "cs2": ("DejaVu Sans", 56, 1), "dvd": ("Liberation Sans", 27, 0)}


def head(font, size, bold, screen, outline):
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {screen[0]}
PlayResY: {screen[1]}
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,{-bold},0,0,0,100,100,0,0,1,{outline},0,2,20,20,{screen[1] // 20},1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def drawn(rows, font, size, bold, screen, tmp):
    """(letters, how solid) of every caption, both 0 … 1: drawn over black and over white."""
    clock = lambda n: f"0:{n // 60:02d}:{n % 60:02d}.00"   # noqa: E731
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(head(font, size, bold, screen, max(1.5, size / 16)))
        for n, (_a, _b, text, italic, top, _f) in enumerate(rows):
            tags = (r"\an8" if top else r"\an2") + (r"\i1" if italic else "")
            fh.write(f"Dialogue: 0,{clock(n)},{clock(n + 1)},Default,,0,0,0,,{{{tags}}}" + text.replace("\n", r"\N") + "\n")
    out = []
    for ground in ("black", "white"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={ground}:s={screen[0]}x{screen[1]}:r=1:d={len(rows)}", "-vf", "ass=" + os.path.basename(tmp), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           stdout=subprocess.PIPE, check=True, cwd=os.path.dirname(tmp))
        out.append(np.frombuffer(r.stdout, np.uint8).reshape(-1, screen[1], screen[0]).astype(np.float32))
    b, w = out
    lo, hi = float(b.min()), float(w.max())
    b, w = (b - lo) / (hi - lo), (w - lo) / (hi - lo)
    solid = np.clip(1 - (w - b), 0, 1)
    return np.clip(b / np.maximum(solid, 0.02), 0, 1), solid


def rle(pic):
    out = bytearray()
    for row in pic:
        edge = [0, *(np.nonzero(np.diff(row))[0] + 1).tolist(), len(row)]
        for a, b in zip(edge, edge[1:]):
            c, n = int(row[a]), b - a
            while n:
                k = min(n, 16383)
                if c and k < 3:
                    out += bytes([c]) * k
                elif c:
                    out += bytes([0, 0x80 | k, c]) if k < 64 else bytes([0, 0xC0 | k >> 8, k & 255, c])
                else:
                    out += bytes([0, k]) if k < 64 else bytes([0, 0x40 | k >> 8, k & 255])
                n -= k
        out += b"\x00\x00"
    return bytes(out)


def seg(typ, t, payload):
    return b"PG" + struct.pack(">IIBH", int(round(t * 90000)), 0, typ, len(payload)) + payload


def pgs(rows, letters, solid, screen, colours):
    """colours: 4 (a DVD has no more) or many."""
    out, (w, h) = b"", screen
    for n, (a, b, _t, _i, _top, forced) in enumerate(rows):
        y, x = letters[n], solid[n]
        if colours == 4:                                      # nothing, letters, outline, between
            pic = np.where(x < 0.5, 0, np.where(y > 0.66, 1, np.where(y > 0.3, 3, 2))).astype(np.uint8)
            palette = [(0, 16, 0), (1, 235, 255), (2, 16, 255), (3, 126, 255)]
        else:
            pic = (np.round(x * 15) * 16 + np.round(y * 15)).astype(np.uint8)
            pic[x < 0.05] = 0
            palette = [(i, 16 + 219 * (i % 16) // 15, 17 * (i // 16)) for i in range(256)]
        used = np.nonzero(pic.any(axis=1))[0], np.nonzero(pic.any(axis=0))[0]
        top, left = int(used[0][0]), int(used[1][0])
        part = pic[top:used[0][-1] + 1, left:used[1][-1] + 1]
        if colours == 4:                                      # even places, DVD has two fields
            top, left = top & ~1, left & ~1
            part = pic[top:(used[0][-1] | 1) + 1, left:(used[1][-1] | 1) + 1]

        def pcs(state, objs, t):
            return seg(0x16, t, struct.pack(">HHBHBBBB", w, h, 0x10, n * 2 & 0xFFFF, state, 0, 0, len(objs)) + b"".join(objs))
        wds = struct.pack(">BBHHHH", 1, 0, left, top, part.shape[1], part.shape[0])
        data = struct.pack(">HH", part.shape[1], part.shape[0]) + rle(part)
        ods = struct.pack(">I", len(data))[1:] + data
        pieces = [ods[i:i + 60000] for i in range(0, len(ods), 60000)]
        out += pcs(0x80, [struct.pack(">HBBHH", 0, 0, 0x40 if forced else 0, left, top)], a) + seg(0x17, a, wds)
        out += seg(0x14, a, bytes([0, 0]) + b"".join(bytes([i, v, 128, 128, s]) for i, v, s in palette))
        for k, p in enumerate(pieces):
            out += seg(0x15, a, struct.pack(">HBB", 0, 0, (0x80 if k == 0 else 0) | (0x40 if k == len(pieces) - 1 else 0)) + p)
        out += seg(0x80, a, b"") + pcs(0x00, [], b) + seg(0x17, b, wds) + seg(0x80, b, b"")
    return out


def noise(n=30):
    """Pictures with strokes that are no letters."""
    rng, page = np.random.default_rng(1), np.zeros((n, 1080, 1920), np.float32)
    for x in page:
        for k in range(14):
            left = 300 + k * 60
            for _ in range(5):
                h, v = int(rng.integers(0, 40)), int(rng.integers(0, 40))
                if rng.random() < 0.5:
                    x[900 + v:905 + v, left:left + 45] = 1
                else:
                    x[900:945, left + h:left + h + 5] = 1
    return pgs([[2 + 3 * k, 4 + 3 * k, "", 0, 0, 0] for k in range(n)], page, page, (1920, 1080), 256)


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda n: os.path.join(out, n)   # noqa: E731
    texts = {"cs": CS * 2, "cs2": CS, "sk": SK * 2, "en": EN * 2, "de": DE * 2, "dvd": CS * 2}
    told = {}
    for name, lines in texts.items():
        rows = [[round(2 + 2.9 * n, 3), round(2 + 2.9 * n + 2.1, 3), t, n % 7 == 3, n % 9 == 5, n % 10 == 6 and name in ("cs", "en")] for n, t in enumerate(lines)]
        font, size, bold = FONTS[name]
        screen = (720, 576) if name == "dvd" else (1920, 1080)
        letters, solid = drawn(rows, font, size, bold, screen, p(name + ".ass"))
        with open(p(name + ".sup"), "wb") as fh:
            fh.write(pgs(rows, letters, solid, screen, 4 if name == "dvd" else 256))
        told[name] = rows
    with open(p("noise.sup"), "wb") as fh:
        fh.write(noise())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-copyts", "-i", p("dvd.sup"), "-c:s", "dvd_subtitle", p("dvd.mkv")], check=True)
    subprocess.run(["mkvextract", p("dvd.mkv"), "tracks", "0:" + p("dvd.idx")], check=True, stdout=subprocess.DEVNULL)
    clock = lambda t: f"{int(t) // 3600:02d}:{int(t) // 60 % 60:02d}:{t % 60:06.3f}".replace(".", ",")   # noqa: E731
    with open(p("en.srt"), "w", encoding="utf-8") as fh:
        fh.write("".join(f"{n}\n{clock(a)} --> {clock(b)}\n{t}\n\n" for n, (a, b, t, *_x) in enumerate(told["en"], 1)))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x36:rate=5", "-f", "lavfi", "-i", "sine=440:r=48000", "-t", "125", "-map", "0", "-map", "1", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "ac3", "-b:a", "96k", "-metadata:s:a:0", "language=eng", p("v.mkv")], check=True)
    L = lambda lang, f, *o: ["--language", f"0:{lang}", *o, p(f)]   # noqa: E731
    for name, rest in (("film.mkv", [*L("cze", "cs.sup"), *L("eng", "en.sup"), *L("cze", "dvd.idx", "--track-name", "0:DVD"), *L("eng", "en.srt")]),
                       ("only.mkv", [*L("cze", "cs.sup"), *L("eng", "en.sup"), *L("ger", "de.sup", "--forced-display-flag", "0:yes"), *L("rus", "sk.sup")])):
        r = subprocess.run(["mkvmerge", "-q", "-o", p(name), p("v.mkv"), *rest], capture_output=True, text=True)
        if r.returncode not in (0, 1):
            raise RuntimeError(r.stdout + r.stderr)
    with open(p("texts.json"), "w", encoding="utf-8") as fh:
        json.dump(told, fh, ensure_ascii=False, indent=0)
    for f in os.listdir(out):
        if f.endswith((".ass", ".srt")) or f in ("dvd.mkv", "v.mkv", "dvd.sup"):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "pictures_media")
