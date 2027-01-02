"""t38 – separate subtitles in a film they were not made for (trackforge_core.subsync, captions).

A the times of the film's own subtitles are read from the index: text, Blu-ray and DVD pictures
B fitted by the subtitles of the film: moved, another speed, a scene missing, a scene on top, both, many small cuts, another film
C the same by the voices in the sound
D what a person would complain about: adverts, too fast, places without a translation        E by hand: one, two and three captions
F the copy that goes into the film: SRT, MicroDVD, ASS, PGS; without adverts and scenes that are not in the film; the original stays
G through the plan into the finished film, with its tags
"""
import hashlib
import os
import sys

import numpy as np

import tfcheck

from trackforge_core import Ctx
from trackforge_core import captions as cap
from trackforge_core import dub, plan, subsync, tags
from trackforge_core.measure import Track
from trackforge_core.probe import probe_tracks

sys.path.insert(0, tfcheck.SYNTH)
import make_captions_media as M  # noqa: E402
import make_subs_media as S  # noqa: E402

T = tfcheck.Checker("t38_captions")
a = tfcheck.args(__doc__)
D = tfcheck.ensure_captions_media(a.work)
W = os.path.join(a.work, "t38")
os.makedirs(W, exist_ok=True)
ctx = Ctx()
FILM, SILENT, DUR = os.path.join(D, "film.mkv"), os.path.join(D, "silent.mkv"), float(M.DUR)
TRACKS = probe_tracks(ctx, FILM)
SOUND = Track(SILENT, 1, 6, "eng")


def ck(label, cond, *detail):
    return T.check(label, cond, detail)


def p(name):
    return os.path.join(W, name)


def put(name, content, enc="utf-8"):
    with open(p(name), "wb") as fh:
        fh.write(content if isinstance(content, bytes) else content.encode(enc))
    return p(name)


def near(x, y, tol):
    return len(x) == len(y) and all(abs(u - v) <= tol for q, r in zip(x, y) for u, v in zip(q, r))


# --- A
subs = {t["lang_raw"] + "." + t["codec"]: t for t in TRACKS["subs"]}
got = cap.from_index(ctx, FILM, TRACKS["subs"], W)
files = {}
for t in TRACKS["subs"]:
    ext = {"subrip": ".srt", "hdmv_pgs_subtitle": ".sup", "ass": ".ass", "dvd_subtitle": ".idx"}[t["codec"]]
    files[t["mkv_id"]] = p(f"own_{t['mkv_id']}{ext}")
ctx.run([ctx.tools.mkvextract, "tracks", FILM, *(f"{i}:{f}" for i, f in files.items())], ok_codes=(0, 1))
for name, t in subs.items():
    want = subsync.spans_of(files[t["mkv_id"]])
    have = got.get(t["mkv_id"], [])
    begins = near([x[:1] for x in have], [x[:1] for x in want], 0.012)
    ck(f"A1 {name}: the beginnings of all captions from the index", begins, f"{len(have)} of {len(want)}", have[:2], want[:2])
    if t["codec"] != "dvd_subtitle":                     # a DVD says the end only inside of the picture
        ck(f"A2 {name}: … and the ends", near([x[1:] for x in have], [x[1:] for x in want], 0.012), have[:2], want[:2])
ck("A3 a track without an index is not made up", cap.from_index(ctx, FILM, [{"mkv_id": 1, "codec": "eac3"}], W) == {})
ck("A4 the patterns: no forced track, English first", [t["lang_raw"] for t in cap.patterns(TRACKS["subs"])][:2] == ["eng", "eng"]
        and all(not t["forced"] for t in cap.patterns(TRACKS["subs"])))

# --- B, C
CZ = M.captions(M.SAID, 21, drop=0.15)


def many(n=9):
    r = np.random.default_rng(3)
    out = []
    while len(out) < n:
        x = float(r.uniform(40, DUR - 60))
        y = x + float(r.uniform(3, 25))
        if all(y < u - 30 or x > v + 30 for u, v in out):
            out.append((x, y))
    return sorted(out)


CASES = {"moved": dict(off=-3.2), "far away": dict(off=95.0), "for 25 fps": dict(off=1.5, tempo=subsync.FPS_23976 / 25), "1000/1001": dict(off=0.4, tempo=1000 / 1001),
         "a scene missing": dict(off=8.0, cuts=((300, 345),)), "a scene on top": dict(extra=((420, 60),)), "both": dict(off=12.0, cuts=((200, 240),), extra=((500, 90),)),
         "nine small cuts": dict(off=2.0, cuts=many())}


def against(f, truth):
    g = np.full(len(truth), np.nan)
    for q in f["parts"]:
        g[q["first"]:q["last"] + 1] = q["delay"]
    g[f["gone"]] = np.nan
    w = np.array([np.nan if x is None else x for x in truth], float)
    e, own = np.abs(g - w), ~np.isnan(w)
    return {"right": float(np.mean(e[own] <= 0.25)), "ms": float(np.nanmedian(e) * 1000) if np.any(~np.isnan(e)) else -1, "kept": int((~own & ~np.isnan(g)).sum())}


for what, film, args in (("B", FILM, (TRACKS["subs"],)), ("C", SILENT, ([],))):
    by = "the subtitles of the film" if what == "B" else "the voices"
    for n, (name, k) in enumerate(CASES.items(), 1):
        rows, truth = M.other(CZ, **k)
        f = cap.fit_files(ctx, film, DUR, *args, [put(f"{what}{n}.srt", S.srt(rows))], SOUND, p("voices.npy"))[p(f"{what}{n}.srt")]
        r, small = against(f, truth), name == "nine small cuts"
        ck(f"{what}{n} {name}, by {by}", f["status"] == ("unverified" if small and what == "C" else "verified") and f["kind"] == ("subs" if what == "B" else "speech")
                and r["right"] >= (0.85 if small else 0.98) and r["ms"] <= (20 if what == "B" else 60) and r["kept"] <= 6
                and abs(f["tempo"] - k.get("tempo", 1.0)) < 1e-9, r, {k: f[k] for k in ("status", "kind", "sure", "share", "tempo")}, len(f["parts"]))
    foreign = put(f"{what}_other.srt", S.srt(M.captions(M.said(99), 3)))
    f = cap.fit_files(ctx, film, DUR, *args, [foreign], SOUND, p("voices.npy"))[foreign]
    ck(f"{what}9 subtitles of another film are refused", f["status"] == "not_found" and not f["parts"], f["status"], f["sure"])
few = {}
for name, rows in (("right", M.other(CZ, off=-3.2)[0]), ("other", M.captions(M.said(99), 3))):
    for n, pick in enumerate(((3, 30, 57, 80), (10, 22, 41, 66, 90), (5, 48, 52, 75, 99))):
        q = put(f"few_{name}{n}.srt", S.srt([rows[i] for i in pick if i < len(rows)]))
        few[name, n] = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [q], SOUND, p("voices.npy"))[q]
ck("B10 four or five captions (forced ones): found and left to a person to look at, never verified; those of another film are refused",
        all(few["right", n]["status"] == "unverified" and len(few["right", n]["parts"]) == 1 and abs(few["right", n]["parts"][0]["delay"] - 3.2) < 0.15 for n in range(3))
        and all(few["other", n]["status"] == "not_found" for n in range(3)), {k: (v["status"], v["sure"], v["parts"]) for k, v in few.items()})
real = cap.from_index
cap.from_index = lambda _c, _f, tracks, _w: {t["mkv_id"]: [(n * 10.0, n * 10.0 + 2) for n in range(10)] for t in tracks[:1]}
try:
    told = cap.spans_of_film(ctx, FILM, TRACKS["subs"], W)
finally:
    cap.from_index = real
ck("B11 only a track of ten captions is in the index: the others are read from the film", len(told) >= 3 and max(len(x) for x in told.values()) > 80, {k: len(v) for k, v in told.items()})
ck("C10 the film is listened to only once", os.path.exists(p("voices.npy")) and 30000 < os.path.getsize(p("voices.npy")) < 200000)

# --- D
rows, _t = M.other(CZ, **CASES["moved"])
bad = [(0.2, 1.9, "Titulky stáhnuty z www.titulky.com")] + [(x, y, "Tahle věta je mnohem delší, než co se dá za tu chvíli přečíst, a to i kdyby se divák snažil")
                                                          if n % 10 == 0 else (x, y, z) for n, (x, y, z) in enumerate(rows)]
bad = [r for r in bad if not 340 < r[0] < 420] + [(rows[-1][1] + 2, rows[-1][1] + 5, "Přeložil Honza\nwww.priklad.cz")]
f = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [put("bad.srt", S.srt(bad))])[p("bad.srt")]
ck("D1 adverts: a page with subtitles, an address at the end", f["ads"] == [0, len(bad) - 1], f["ads"], len(bad))
ck("D2 … an address in the middle of the film is not one", cap.adverts([(n, n + 1, "Napiš mi na www.priklad.cz" if n == 20 else "x") for n in range(40)]) == [])
ck("D3 sentences nobody can read in time", 0.05 < f["fast"] < 0.2, f["fast"])
ck("D4 the place without a translation", len(f["missing"]) == 1 and 335 < f["missing"][0][0] < 365 and 400 < f["missing"][0][1] < 430, f["missing"])
ck("D5 what cannot be read is said so", cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [put("broken.sup", b"nonsense")])[p("broken.sup")]["status"] == "unreadable")

# --- E
rows, truth = M.other(CZ, **CASES["for 25 fps"])
src = put("hand.srt", S.srt(rows))


def film_time(n, tempo=subsync.FPS_23976 / 25):
    return rows[n][0] / tempo + truth[n]


h = cap.by_hand(src, [(5, film_time(5))], {"tempo": subsync.FPS_23976 / 25})
ck("E1 one caption moves all of them, the speed stays", h["status"] == cap.BY_HAND and len(h["parts"]) == 1 and abs(h["parts"][0]["delay"] - truth[5]) < 0.01, h["parts"])
h = cap.by_hand(src, [(5, film_time(5) + 0.1), (100, film_time(100) - 0.1)])
ck("E2 two captions say the speed too (a person is a little wrong)", abs(h["tempo"] - subsync.FPS_23976 / 25) < 1e-9 and len(h["parts"]) == 1, h["tempo"], h["parts"])
rows2, truth2 = M.other(CZ, **CASES["a scene missing"])
src2 = put("hand2.srt", S.srt(rows2))
h = cap.by_hand(src2, [(5, rows2[5][0] + truth2[5]), (50, rows2[50][0] + truth2[50]), (80, rows2[80][0] + truth2[80])])
ck("E3 three captions around a missing scene: two parts", h["tempo"] == 1.0 and len(h["parts"]) == 2 and abs(h["parts"][1]["delay"] - truth2[80]) < 0.01
        and h["parts"][0]["last"] + 1 == h["parts"][1]["first"], h["parts"])
try:
    cap.by_hand(src, [(5, 100.0), (50, 90.0)])
    ck("E4 captions in the wrong order are refused", False)
except ValueError:
    ck("E4 captions in the wrong order are refused", True)

# --- F
before = hashlib.sha256(open(p("B7.srt"), "rb").read()).hexdigest()
rows, truth = M.other(CZ, **CASES["both"])
f = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [p("B7.srt")])[p("B7.srt")]
dst, n = cap.write(p("B7.srt"), f, DUR, p("new"))
new, film_rows = subsync.spans_of(dst), {x: (b, e) for b, e, x in CZ}
texts = cap.texts_of(dst)
off = [abs(b - film_rows[x][0]) for b, e, x in texts if x in film_rows]
ck("F1 SRT: every caption where its sentence is, the scene on top left out", n == len(new) and np.median(off) < 0.03 and max(off) < 0.3 and sum(x.startswith("Scéna") for _b, _e, x in texts) <= 6
        and len(off) >= 0.98 * sum(x is not None for x in truth), n, round(float(np.median(off)), 3), round(max(off), 3))
ck("F2 … the downloaded file is as it was", hashlib.sha256(open(p("B7.srt"), "rb").read()).hexdigest() == before)
micro = "".join("{%d}{%d}%s\r\n" % (round(b * 25), round(e * 25), x) for b, e, x in M.other(CZ, tempo=subsync.FPS_23976 / 25, off=1.5)[0])
src = put("micro.sub", "{1}{1}25.000\r\n" + micro, "cp1250")
f = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [src])[src]
dst, n = cap.write(src, f, DUR, p("micro_new"))
off = [abs(b - film_rows[x][0]) for b, e, x in cap.texts_of(dst) if x in film_rows]
ck("F3 MicroDVD for 25 fps becomes SRT at its place", f["status"] == "verified" and dst.endswith(".srt") and len(off) > 100 and np.median(off) < 0.04, f["status"], f["tempo"], n)
f = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [put("bad.srt", S.srt(bad))])[p("bad.srt")]
with_ads, without = cap.write(p("bad.srt"), f, DUR, p("ads"), ads=False), cap.write(p("bad.srt"), f, DUR, p("no_ads"), ads=True)
ck("F4 the adverts stay out only when asked", with_ads[1] - without[1] == 2 and "titulky.com" not in open(without[0], encoding="utf-8").read(), with_ads[1], without[1])
sup = put("moved.sup", S.pgs([(b, e, False) for b, e, _x in M.other(CZ, **CASES["a scene missing"])[0]]))
f = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [sup])[sup]
dst, n = cap.write(sup, f, DUR, p("moved_new"))
have, want = subsync.spans_of(dst), [(b, e) for b, e, _x in CZ if not 300 <= b < 345]
ck("F5 Blu-ray pictures: moved without reading them", f["status"] == "verified" and dst.endswith(".sup") and len(have) >= 0.98 * len(want)
        and np.median([min(abs(b - x[0]) for x in want) for b, _e in have]) < 0.03, len(have), len(want))
ass = put("styled.ass", S.ass(M.other(CZ, off=5.0)[0]))
f = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [ass])[ass]
dst, n = cap.write(ass, f, DUR, p("styled_new"))
ck("F6 ASS stays ASS", dst.endswith(".ass") and n > 100 and "[V4+ Styles]" in open(dst, encoding="utf-8").read() and abs(f["parts"][0]["delay"] + 5) < 0.03, f["parts"])
ck("F7 a fitting file goes into the film as it is, other text never", not cap.needs_copy(p("hand.srt"), None) and cap.needs_copy(p("micro.sub"), None) and cap.needs_copy(p("B7.srt"), f))
seen = cap.preview(p("bad.srt"), cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [p("bad.srt")])[p("bad.srt")], DUR)
ck("F8 the list for a person: new times, words, adverts marked", len(seen) == len(bad) and seen[0][4] == "ad" and seen[5][4] == "" and seen[5][3] == bad[5][2] and abs(seen[5][1] - bad[5][0] - 3.2) < 0.03,
        seen[:2])

# --- G
entries = plan.build(TRACKS, None, plan.Conventions(), plan.Wanted())
e = plan.external(ctx, p("B7.srt"), 1)
e["t"]["lang_raw"] = "cze"
e["external"]["fit"] = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [p("B7.srt")])[p("B7.srt")]
v = plan.external(ctx, src, 2)
v["external"]["fit"] = cap.fit_files(ctx, FILM, DUR, TRACKS["subs"], [src])[src]
pair = dub.Pair.read(ctx, FILM)
out = p("film_new.mkv")
r = dub.make(ctx, pair, out, entries + [e, v], options=dub.finish.Finish(ads=True))
have = probe_tracks(ctx, out)["subs"]
ctx.run([ctx.tools.mkvextract, "tracks", out, *(f"{t['mkv_id']}:{p('out_' + str(n) + '.srt')}" for n, t in enumerate(have[-2:]))], ok_codes=(0, 1))
off = [abs(b - film_rows[x][0]) for b, _e, x in cap.texts_of(p("out_0.srt")) if x in film_rows]
ck("G1 in the finished film the captions are where they belong", not r["left"] and len(have) == len(TRACKS["subs"]) + 2 and len(off) > 90 and np.median(off) < 0.03, r["left"], len(have), len(off))
off = [abs(b - film_rows[x][0]) for b, _e, x in cap.texts_of(p("out_1.srt")) if x in film_rows]
ck("G2 … also those from MicroDVD", have[-1]["codec"] == "subrip" and len(off) > 100 and np.median(off) < 0.04, have[-1]["codec"], len(off))
t = {k: x for k, x in tags.flat(tags.read(ctx, out)) if k.startswith("SUB_SYNC")}
ck("G3 the tag says that the subtitles were verified", t.get("SUB_SYNC_CHECK") == "verified", t)
ck("G4 the process leaves nothing behind", not [x for x in os.listdir(D) if "tmp" in x], os.listdir(D))
sys.exit(T.done())
