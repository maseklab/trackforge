"""t47 – picture subtitles read as text (trackforge_core.ocr, 0.36.0-dev.6, alpha)

A  what is known about languages, which tracks are worth reading, mistakes that are certain from the letters around
B  known words drawn as Blu-ray and DVD subtitles in several fonts and languages are read back: letters, lines, times, leaning letters,
   captions at the top, forced ones; what was read wrong is among the doubtful captions
C  a film: one read takes all tracks, the text stands in front of its pictures with the right language and flags, everything else stays
   packet by packet; the step of the repairs; what was put right by a person gets into the film
D  a damaged file, a track without a caption, a writing it does not know; the command line"""
import json
import os
import shutil
import struct
import subprocess
import sys
import zlib

import numpy as np
from tfcheck import Checker, args, cli, ensure_pictures_media

from trackforge_core import Ctx, finish, look, ocr, texts, upkeep
from trackforge_core.ocr import film, lines, pics, read, words
from trackforge_core.probe import probe_tracks


def distance(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, d[0] = d[0], i
        for k, y in enumerate(b, 1):
            last, d[k] = d[k], min(d[k] + 1, d[k - 1] + 1, last + (x != y))
    return d[-1]


def packets(path):
    """Hashes of the packets of every track that is not text."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0", "-c", "copy", "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
    kinds = [s["codec_name"] for s in json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", path], capture_output=True, text=True).stdout)["streams"]]
    out = {}
    for x in r.stdout.splitlines():
        if x and not x.startswith("#"):
            f = x.split(",")
            if kinds[int(f[0])] != "subrip":
                out.setdefault(int(f[0]), []).append(f[-1].strip())
    return list(out.values())


def t(idx, lang, codec="hdmv_pgs_subtitle", forced=0, sdh=0, comm=0, frames=900):
    return {"idx": idx, "mkv_id": idx, "lang_raw": lang, "codec": codec, "forced": forced, "is_sdh": sdh, "is_comm": comm, "frames": frames, "title_raw": "", "is_default": 0}


def main():
    a = args(__doc__)
    c = Checker("t47_ocr")
    w = os.path.join(a.work, "ocr")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    ctx = Ctx(temp_dir=w)

    # --- A
    gray = (np.arange(35).reshape(5, 7) * 7).astype(np.uint8)
    data = pics.png(gray)
    at, body = 8, b""
    while at < len(data):
        n = struct.unpack_from(">I", data, at)[0]
        body += data[at + 8:at + 8 + n] if data[at + 4:at + 8] == b"IDAT" else b""
        at += n + 12
    c.check("A1 a picture as PNG", (np.frombuffer(zlib.decompress(body), np.uint8).reshape(5, 8)[:, 1:] == gray).all() and data[16:24] == struct.pack(">II", 7, 5))
    c.check("A2 languages", read.knows("cze") and read.knows("und") and read.knows("") and not read.knows("rus") and not read.knows("jpn"))
    fixed = {("PIný ideálů.", "cze"): "Plný ideálů.", ("oženil se s ltalkou", "cze"): "oženil se s Italkou", ("lhát, lze, lva, lněný, lndie", "cze"): "lhát, lze, lva, lněný, Indie", ("Co to děIáš?", "cze"): "Co to děláš?",
             ("v 6:O0 ráno", "cze"): "v 6:00 ráno", ("l thought l'm", "eng"): "I thought I'm", ("Iťs", "eng"): "It's", ("Iť's", "eng"): "It's", ("„Oznámení\"", "cze"): "„Oznámení“", ("McIntyre", "eng"): "McIntyre",
             ("l'homme", "fre"): "l'homme", ("AIfred BIake", "eng"): "Alfred Blake", ("Buď zticha, lžeš.", "cze"): "Buď zticha, lžeš.", ("KlNO", "cze"): "KINO", ("s l'talkou", "cze"): "s Italkou",
             ("Add 2 l of water.", "eng"): "Add 2 l of water.", ("He weighs 180 lbs.", "eng"): "He weighs 180 lbs.", ("Acme ltd. and l", "eng"): "Acme ltd. and I", ("lgbt práva", "cze"): "lgbt práva", ("AIl right", "eng"): "All right",
             ("Jeho kráľ, ľEurope", "cze"): "Jeho kráľ, l'Europe", ("lf lt's", "eng"): "If It's"}
    got = {k: words.polish(*k) for k in fixed}
    c.check("A3 certain mistakes are put right, right words stay", got == fixed, {k: v for k, v in got.items() if v != fixed[k]})
    some = {w: words.hooks(w, [0.95 if k != w.index("tte") else 0.7 for k in range(len(w))], lang) for lang, rows in (
        ("cze", "Charlotte Juliette Brigitte Annette Corvette baguette latte roulette omelette Vratte pustte Zaplatte odlette nechytte Rozsvitte"), ("slo", "Vrátte silhouette")) for w in rows.split()}
    c.check("A3b a lost hook is put back in imperatives only, and what is not certain stays in doubt", [x for x, _s in some.values()] == "Charlotte Juliette Brigitte Annette Corvette baguette latte roulette omelette Vraťte "
            "pusťte Zaplaťte odleťte nechyťte Rozsviťte Vráťte silhouette".split() and all((min(s) >= words.SURE) == ("ť" in x) for x, s in some.values()), {k: v[0] for k, v in some.items()})
    dim = [read.Line("Ahoj", [0.99] * 4, 0.9, 0, False, None), read.Line("", [], 0.95, 0, False, None, 2)]
    half, none = read.Cue(1.0, 2.0, dim), read.Cue(3.0, 4.0, dim[1:])
    whole = read.Text(cues=read.merged([half, none, read.Cue(4.0, 5.0, dim[1:])]))
    c.check("A3c ink without a letter: the caption stays and is shown to a person, also when nothing of it was read", len(whole.cues) == 3 and whole.unsure() == [0, 1, 2] and [x.text() for x in whole.cues] == ["Ahoj", "", ""])
    sure = [1.0] * 3
    f = words.Film([("Měl jsem. Měl tam Karel", [1.0] * 23)])
    c.check("A4 a doubtful word is helped by those the film knows", f.help("MěI", [1, 1, 0.3])[0] == "Měl" and f.help("MěI", sure)[0] == "MěI" and f.help("Karol", [1, 1, 1, 0.3, 1])[0] == "Karol")
    c.check("A5 tags of a caption", read.joined([("a", True), ("b", True)], True) == "{\\an8}<i>a\nb</i>" and read.joined([("a", False), ("b", True)]) == "a\n<i>b</i>" and read.joined([("a", True)], tags=False) == "a")
    rows = [t(3, "cze"), t(4, "cze", "dvd_subtitle", frames=100), t(5, "cze", forced=1), t(6, "eng", sdh=1), t(7, "eng", comm=1), t(8, "ger"), t(9, "ger", "subrip"), t(10, "ger", forced=1), t(11, "rus"), t(12, "pol", sdh=1), t(13, "pol")]
    c.check("A6 tracks worth reading", [x["idx"] for x in ocr.wanted(rows)] == [3, 5, 6, 10, 13] and [x["idx"] for x in ocr.wanted(rows, ["eng", "slo"])] == [6], [x["idx"] for x in ocr.wanted(rows)])
    c.check("A7 captions for the deaf are recognised by their words", film.for_the_deaf(["(door opens)", "Hi.", "JOHN: Hello", "♪ la la ♪"] * 5) and not film.for_the_deaf(["Ahoj.", "Dobrý den: pojďte"] * 50 + ["(šeptá) Ne."]))
    x = np.zeros((60, 200), np.float32)
    for k in range(9):                                        # two lines of letters; a tail of the first and a hook over the second lie in the same rows
        x[10:22, 10 + 20 * k:16 + 20 * k] = x[34:46, 12 + 20 * k:18 + 20 * k] = 1
    x[22:28, 12:16] = x[26:30, 92:98] = 1
    two = lines.split(x, 12.0)
    c.check("A8 a tail stays with its line, a hook goes to the line below", [(r.top + r.base, float(r.img.sum())) for r in two] == [(22, 9 * 72 + 24), (46, 9 * 72 + 24)], [(r.top + r.base, float(r.img.sum())) for r in two])

    # --- B
    d = ensure_pictures_media(a.work)
    if d is None:
        c.skip("B, C, D", "no fonts to draw the captions with (fonts-liberation, fonts-dejavu-core)")
        return c.done()
    known = json.load(open(os.path.join(d, "texts.json"), encoding="utf-8"))
    total = wrong = 0
    missed = []
    for name, lang in (("cs", "cze"), ("cs2", "cze"), ("sk", "slo"), ("en", "eng"), ("de", "ger"), ("dvd", "cze")):
        r = read.read(os.path.join(d, name + (".idx" if name == "dvd" else ".sup")), lang)
        want = known[name]
        if len(r.cues) != len(want):
            c.check(f"B1 {name}: every caption is there", False, (len(r.cues), len(want)))
            continue
        bad = [distance(q.text(False).replace("\n", " "), k[2].replace("\n", " ")) for q, k in zip(r.cues, want)]
        n = sum(len(k[2]) for k in want)
        total, wrong = total + n, wrong + sum(bad)
        missed += [(name, q.text(), k[2]) for q, k, b in zip(r.cues, want, bad) if b and q.sure >= read.DOUBT]
        form = [(i, q.text(), k) for i, (q, k) in enumerate(zip(r.cues, want)) if q.top != k[4] or any(x.italic != k[3] for x in q.lines) or (name in ("cs", "en") and q.forced != k[5]) or len(q.lines) != k[2].count("\n") + 1]
        c.check(f"B1 {name}: letters ({sum(bad)} of {n} wrong), lines, leaning, top, forced", sum(bad) <= 0.006 * n and not form, form[:3] or [(q.text(), k[2]) for q, k, b in zip(r.cues, want, bad) if b][:4])
        late = max(max(abs(q.start - k[0]), abs(q.end - k[1]) if name != "dvd" else 0) for q, k in zip(r.cues, want))      # FFmpeg does not say when a DVD caption ends
        late = max(late, 9.9 if any(p.end > q.start for p, q in zip(r.cues, r.cues[1:])) else 0)
        c.check(f"B2 {name}: times", late <= (0.03 if name == "dvd" else 0.002), late)
    c.check(f"B3 all together {wrong} of {total} letters wrong, wrong captions it was sure of: {len(missed)}", wrong <= 0.002 * total and len(missed) <= 2, missed)

    # --- C
    only = os.path.join(d, "only.mkv")
    tracks = probe_tracks(ctx, only, estimate=False)["subs"]
    seen = []
    got = ocr.read_tracks(Ctx(temp_dir=w, on_event=lambda e: seen.append(e["code"])), only, ocr.wanted(tracks), others=tracks)
    c.check("C1 all tracks by one read, forced captions of the discs on their own", [(r.lang, r.role, r.status) for r in got] == [("cze", "full", "read"), ("eng", "sdh" if got[1].role == "sdh" else "full", "read"), ("ger", "forced", "read"),
                                                                                                                           ("cze", "forced", "read"), ("eng", "forced", "read")]
            and seen.count("ocr.take") == 1 and len(got[3].cues) == sum(k[5] for k in known["cs"]) and [x[2] for x in got[3].cues] == [x[2] for x in got[0].cues if x[4]], [(r.lang, r.role, r.status, len(r.cues)) for r in got])
    files = ocr.save_all(os.path.join(w, "kept"), got)
    again = [ocr.load(p) for p in files]
    c.check("C2 what was read can be kept", [r.to_dict() for r in again] == [r.to_dict() for r in got] and "cues" in got[0].brief() and got[0].brief()["cues"] == 40)
    work = os.path.join(w, "work.mkv")
    shutil.copy(only, work)
    again[0].cues[0][2] = "Opraveno člověkem."
    again[0].cues[1][2] = ""
    ocr.save(files[0], again[0])
    before = packets(only)
    r = finish.run(ctx, work, finish.Finish(text=["*"], texts=files), expected_duration=125)
    after = probe_tracks(ctx, work, estimate=False)["subs"]
    form = [(x["lang_raw"], "text" if x["codec"] == "subrip" else "pictures", x["forced"]) for x in after]
    c.check("C3 the text in front of its pictures, forced first", form == [("cze", "text", 1), ("cze", "text", 0), ("cze", "pictures", 0), ("eng", "text", 1), ("eng", "text", 0), ("eng", "pictures", 0), ("ger", "text", 1), ("ger", "pictures", 1),
                                                             ("rus", "pictures", 0)] and not r.problem, form)
    c.check("C4 everything else is the same", packets(work) == before)
    srt = subprocess.run(["ffmpeg", "-v", "error", "-i", work, "-map", "0:s:1", "-f", "srt", "-"], capture_output=True, text=True, encoding="utf-8").stdout
    c.check("C5 what a person has put right is in the film, a deleted caption is not", "Opraveno člověkem." in srt and srt.count("-->") == 39 and "Kde jsi byl" not in srt.split("\n\n")[1], srt[:200])
    said = [x["text"] for x in texts.finish_texts(r.done, "cs")]
    c.check("C6 in words", any("titulky přečtené do textu: cze, 39×" in x for x in said) and any(x["text"].startswith("subtitles read as text: cze") for x in texts.finish_texts(r.done, "en")), said)
    told = {p: look.text(look.look(ctx, p)["tracks"]) for p in (only, work)}
    c.check("C7 the check of the library knows such a film by its headers", [(x["lang"], x["role"]) for x in told[only]] == [("cze", "full"), ("eng", "full"), ("ger", "forced")] and told[work] == [], told)
    copy = os.path.join(w, "copy.part.mkv")
    u = upkeep.run(ctx, only, copy, finish.Finish(text=["cze"], text_to=os.path.join(w, "new")))
    c.check("C8 the repair of a film reads by itself and compares the result", u.changed and not u.problem and sorted(os.listdir(os.path.join(w, "new"))) == ["2.forced.json", "2.json"]
            and [x["lang_raw"] for x in probe_tracks(ctx, copy, estimate=False)["subs"] if x["codec"] == "subrip"] == ["cze", "cze"], (u.problem, u.detail))
    kept = [ocr.load(os.path.join(w, "new", n)) for n in ("2.json", "2.forced.json")]
    kept[0].cues[3][2] = "<i>Podruhé.</i>"
    r = ocr.add(ctx, copy, kept)
    now = probe_tracks(ctx, copy, estimate=False)["subs"]
    srt = subprocess.run(["ffmpeg", "-v", "error", "-i", copy, "-map", "0:s:1", "-f", "srt", "-"], capture_output=True, text=True, encoding="utf-8").stdout
    c.check("C10 a text put right later takes the place of the first one", r.status == "changed" and len(r.removed) == 2 and [x["codec"] for x in now] == ["subrip", "subrip"] + ["hdmv_pgs_subtitle"] * 4 and "Podruhé" in srt
            and packets(copy) == before and all(x.uid for x in kept), (r.status, r.reason, r.detail, [(x["lang_raw"], x["codec"]) for x in now]))
    both = os.path.join(d, "film.mkv")
    c.check("C9 a language that has text is not read", [x["lang_raw"] for x in ocr.wanted(probe_tracks(ctx, both, estimate=False)["subs"])] == ["cze"])

    # --- D
    bad = os.path.join(w, "bad.sup")
    with open(os.path.join(d, "cs.sup"), "rb") as fh:
        whole = fh.read()
    with open(bad, "wb") as fh:
        fh.write(whole[:90000] + b"nonsense" + whole[90000:])
    r1 = ocr.read_file(ctx, bad, "cze")
    with open(bad, "wb") as fh:
        fh.write(whole[:len(whole) // 2])
    r2 = ocr.read_file(ctx, bad, "cze")
    with open(bad, "wb") as fh:
        fh.write(b"")
    r3 = ocr.read_file(ctx, bad, "cze")
    c.check("D1 a damaged file fails, one cut off gives what it has, an empty one is empty", r1.status == "failed" and r2.status == "read" and 15 <= len(r2.cues) <= 25 and r3.status == "empty", (r1.status, r1.detail, r2.status, len(r2.cues), r3.status))
    r = ocr.read_file(ctx, os.path.join(d, "noise.sup"), "und")
    c.check("D2 a writing it does not know is not passed on", r.status == "strange" and not r.cues, (r.status, r.sure, [x[2] for x in r.cues[:3]]))
    rc, out, _e = cli("ocr", os.path.join(d, "en.sup"), only, "--langs", "eng", "--srt", os.path.join(w, "srt"))
    row = out["files"]
    c.check("D3 the command line", rc == 0 and [len(x["tracks"]) for x in row] == [1, 2] and row[0]["tracks"][0]["cues"] == 28 and sorted(os.listdir(os.path.join(w, "srt"))) == ["en.srt", "only.3.eng.forced.srt", "only.3.eng.srt"]
            and "It's basically a popularity contest." in open(os.path.join(w, "srt", "en.srt"), encoding="utf-8").read(), (rc, row))
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
