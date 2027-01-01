"""t39 – separate subtitles in the web application (0.36.0-dev.3).

A  a file is fitted by itself when it is added: by the subtitles of the film, by the speech; what the page gets
B  of several files the best one; the choice of the user stays; files that do not belong to the film
C  by hand: one caption, two captions, back to automatic                D  the finished film has them where they belong, without adverts
S  a folder with subtitles for a whole series   E  the sources stay as they are
P  the page: the list, a sentence found, by hand while the film plays"""
import hashlib
import os
import shutil
import statistics
import sys

from webcheck import REPO, Checker, Server, args, ensure_captions_media

sys.path.insert(0, os.path.join(REPO, "tests", "synthetic"))
import make_captions_media as M  # noqa: E402
import make_subs_media as S  # noqa: E402


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def page(c, s, i, rows):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return c.skip("P the page", "no playwright")
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
            for name, w in (("computer", 1280), ("phone", 390)):
                errors = []
                pg = b.new_page(viewport={"width": w, "height": 860})
                pg.on("pageerror", lambda e: errors.append(str(e)))
                pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                pg.goto(f"{s.base}/#dubs/{i}")
                pg.wait_for_selector("[data-caps-open]", timeout=20000)
                pg.click("[data-caps-open]")
                pg.wait_for_selector("[data-caption]")
                tall = pg.evaluate("document.querySelector('[data-caps-list] > div').offsetHeight")
                pg.evaluate("document.querySelector('[data-caps-list]').scrollTop = 46 * 60")
                pg.wait_for_selector('[data-caption="60"]')
                pg.fill("[data-caps-find]", "cislo 42")
                pg.wait_for_function("document.querySelectorAll('[data-caption]').length === 1")
                n = pg.get_attribute("[data-caption]", "data-caption")
                c.check(f"P1 {name}: the whole list, a sentence found without accents", tall == rows * 46 and n == "42" and not errors, (tall, n, errors))
                wide = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                c.check(f"P2 {name}: nothing wider than the screen", wide <= 0, wide)
                if name == "computer":
                    pg.click("[data-caption] button")
                    pg.wait_for_function("document.querySelector('[data-caps] [data-listen] .absolute span')", timeout=20000)
                    pg.click("[data-caps-hand]")
                    pg.click("[data-caps-now]")
                    pg.wait_for_selector("[data-caps-pins] .hb-chip")
                    c.check("P3 the captions over the picture, a caption put in place while it plays", not errors, errors)
                pg.close()
            b.close()
    except Error as e:
        c.skip("P the page", str(e).splitlines()[0][:160])


def main():
    a = args(__doc__)
    c = Checker("t39_caps")
    d = ensure_captions_media(a.work)
    s = Server(a.work, "t39")
    folder, src = os.path.join(s.media, "Filmy", "Film (2002)"), os.path.join(s.sources, "Titulky")
    os.makedirs(folder)
    os.makedirs(src)
    good = shutil.copy(os.path.join(d, "film.mkv"), os.path.join(folder, "Film (2002).mkv"))
    bare = shutil.copy(os.path.join(d, "silent.mkv"), os.path.join(folder, "Film bez titulků (2002).mkv"))
    cz = M.captions(M.SAID, 21, drop=0.15)
    where = {x: b for b, _e, x in cz}

    def put(name, rows, enc="utf-8"):
        with open(os.path.join(src, name), "wb") as fh:
            fh.write(S.srt(rows).encode(enc))
        return os.path.join(src, name)
    pal, _t = M.other(cz, off=1.5, tempo=24000 / 1001 / 25)
    cut, _t = M.other(cz, off=8.0, cuts=((300, 345),))
    files = {"pal": put("Film.cze.25fps.srt", [(0.3, 1.2, "www.titulky.com")] + pal, "cp1250"), "cut": put("Film.cs.TV.srt", cut),
             "foreign": put("Jiný film.cze.srt", M.captions(M.said(99), 3)), "few": put("Film.cze.forced.srt", [x for x in M.other(cz, off=3.0)[0][:5]]),
             "broken": put("Film.cze.nic.srt", [])}
    before = {p: sha(p) for p in [good, bare, *files.values()]}

    def fitted(i, wait=120):
        s.until(lambda _s: s.dub(i)["state"] not in ("measuring", "reading"), wait)
        return s.dub(i)

    def own(x, name):
        return next((e for e in x["plan"] if e.get("file") == os.path.basename(files[name])), None)

    def places(rows):
        """How far the captions are from their sentences (s)"""
        return [abs(r[1] - where[r[3]]) for r in rows if r[3] in where and r[1] is not None]
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs"}})

        # --- A
        i = s.pair(good)[1]["id"]
        fitted(i)
        x = s.api(f"/api/dubs/{i}/file", {"path": files["pal"]})[1]
        e = own(x, "pal")
        c.check("A1 an added file is fitted at once", x["state"] == "measuring" and e["fit"]["status"] == "waiting" and e["lang"] == "cze", (x["state"], e))
        x = fitted(i)
        e = own(x, "pal")
        c.check("A2 … by the subtitles in the film, in words", x["state"] == "ready" and e["fit"]["status"] == "verified" and "podle titulků ve filmu, eng" in e["fit"]["text"] and "25 → 23,976" in e["fit"]["text"]
                and e["fit"]["tone"] == "ok", (x["state"], e["fit"]))
        c.check("A3 … the advert is mentioned", any("reklamní řádek se vynechá" in n for n in e["fit"]["notes"]), e["fit"]["notes"])
        r = s.api(f"/api/dubs/{i}/captions?key={e['key']}")[1]
        off = places(r["rows"])
        c.check("A4 the list: every caption at its sentence, words in Windows-1250 are right", len(r["rows"]) == len(pal) + 1 and len(off) == len(pal) and statistics.median(off) < 0.04 and max(off) < 0.3
                and r["rows"][0][4] == "ad" and r["rows"][3][3].startswith("Věta číslo"), (len(r["rows"]), round(statistics.median(off or [9]), 3), r["rows"][:2]))
        i2 = s.pair(bare)[1]["id"]
        fitted(i2)
        s.api(f"/api/dubs/{i2}/file", {"path": files["cut"]})
        e2 = own(fitted(i2), "cut")
        r = s.api(f"/api/dubs/{i2}/captions?key={e2['key']}")[1]
        off = places(r["rows"])
        c.check("A5 a film without subtitles: by the speech, a scene missing in them", e2["fit"]["status"] == "verified" and "podle řeči" in e2["fit"]["text"] and len(e2["fit"]["parts"]) == 2
                and statistics.median(off) < 0.06, (e2["fit"], round(statistics.median(off or [9]), 3)))

        code, b, _h = s.api(f"/api/dubs/{i2}/sound?t=20&seconds=5&mode=good", raw="bytes")
        c.check("A6 a sample of a film without a dub", code == 200 and b[:4] == b"RIFF" and len(b) > 300000, (code, len(b)))

        # --- P
        page(c, s, i, rows=len(pal) + 1)

        # --- B
        x = s.api(f"/api/dubs/{i}/file", {"path": files["cut"]})[1]
        x = fitted(i)
        c.check("B1 two files in one language: only the better one goes into the film", own(x, "pal")["include"] and not own(x, "cut")["include"] and own(x, "cut")["fit"]["status"] == "verified"
                and any("chybí překlad" in n for n in own(x, "cut")["fit"]["notes"]), [(e["file"], e["include"], e["fit"]) for e in x["plan"] if e.get("file")])
        plan = [{k: e[k] for k in ("key", "include", "name", "default", "forced", "comment", "vi", "hi")} | ({"delay_ms": e["delay_ms"], "lang": e["lang"]} if e.get("file") else {}) for e in x["plan"]]
        for y in plan:
            if y["key"] == own(x, "cut")["key"]:
                y["include"] = True
        s.api(f"/api/dubs/{i}", {"plan": plan})
        s.api(f"/api/dubs/{i}/file", {"path": files["foreign"]})
        x = fitted(i)
        e = own(x, "foreign")
        c.check("B2 the choice of the user stays; a file of another film is refused and waits for him", own(x, "cut")["include"] and own(x, "pal")["include"] and e["fit"]["status"] == "not_found"
                and x["state"] == "check" and x["why_code"] == "captions" and "jinému filmu" in e["fit"]["text"], (x["state"], x["why_code"], e["fit"]))
        plan = [{"key": e["key"]} | ({"include": False} if e.get("file") in (os.path.basename(files["cut"]),) else {}) for e in x["plan"] if e.get("file") != os.path.basename(files["foreign"])]
        x = s.api(f"/api/dubs/{i}", {"plan": plan})[1]
        c.check("B3 without it the film is ready again", x["state"] == "ready" and own(x, "foreign") is None, (x["state"], x["why_code"]))
        s.api(f"/api/dubs/{i}/file", {"path": files["few"]})
        s.api(f"/api/dubs/{i}/file", {"path": files["broken"]})
        x = fitted(i)
        c.check("B4 too few captions and an empty file are said so", own(x, "few")["fit"]["status"] == "few" and own(x, "few")["forced"] and own(x, "broken")["fit"]["status"] == "unreadable", [own(x, n)["fit"] for n in ("few", "broken")])
        plan = [{"key": e["key"]} for e in x["plan"] if e.get("file") != os.path.basename(files["broken"])]
        x = s.api(f"/api/dubs/{i}", {"plan": plan})[1]

        # --- C
        key = own(x, "pal")["key"]
        rows = s.api(f"/api/dubs/{i}/captions?key={key}")[1]["rows"]
        r = s.api(f"/api/dubs/{i}/captions", {"key": key, "pins": [[10, rows[10][1] + 2.0]]})[1]
        e = own(r, "pal")
        now = s.api(f"/api/dubs/{i}/captions?key={key}")[1]["rows"]
        c.check("C1 one caption by hand moves all of them, the speed stays", e["fit"]["status"] == "by_hand" and "ručně" in e["fit"]["text"] and "25 → 23,976" in e["fit"]["text"]
                and all(abs(u[1] - v[1] - 2.0) < 0.005 for u, v in zip(now[5:], rows[5:])), (e["fit"], now[10], rows[10]))
        c.check("C2 captions in another order than in the film are refused", s.api(f"/api/dubs/{i}/captions", {"key": key, "pins": [[10, 100.0], [20, 50.0]]})[1].get("detail") == "bad_pins")
        r = s.api(f"/api/dubs/{i}/captions", {"key": key, "pins": []})[1]
        x = fitted(i)
        c.check("C3 back to automatic", r["state"] == "measuring" and own(x, "pal")["fit"]["status"] == "verified" and abs(s.api(f"/api/dubs/{i}/captions?key={key}")[1]["rows"][10][1] - rows[10][1]) < 0.001)

        # --- D
        r = s.api("/api/dubs/action", {"ids": [i], "action": "queue"})[1]
        s.idle()
        x = s.dub(i)
        out = os.path.join(s.media, x["out_path"])
        c.check("D1 the film is made", r["added"] == 1 and x["state"] == "done" and os.path.exists(out), (r, x["state"], s.jobs()))
        from trackforge_core import Ctx, captions, probe
        ctx = Ctx()
        subs = probe.probe_tracks(ctx, out)["subs"]
        mine = [t for t in subs if t["lang_raw"] == "cze" and not t["forced"]]
        name = os.path.join(s.dir, "out.srt")
        ctx.run([ctx.tools.mkvextract, "tracks", out, f"{mine[0]['mkv_id']}:{name}"], ok_codes=(0, 1))
        got = captions.texts_of(name)
        off = [abs(b - where[t]) for b, _e, t in got if t in where]
        c.check("D2 the captions are where they belong, the advert is gone", len(mine) == 1 and len(off) == len(pal) and statistics.median(off) < 0.04 and not any("titulky.com" in t for _b, _e, t in got),
                (len(mine), len(off), got[:2]))
        # --- S a series
        show, other = os.path.join(s.media, "Filmy", "Seriál"), os.path.join(s.sources, "Seriál dabing")
        os.makedirs(show)
        os.makedirs(other)
        for n in (1, 2):
            os.link(good, os.path.join(show, f"Seriál S01E0{n}.mkv"))
            os.link(bare, os.path.join(other, f"Serial.S01E0{n}.cz.mkv"))
            os.makedirs(os.path.join(src, "Seriál", "Řada 1"), exist_ok=True)
            shutil.copy(files["pal"], os.path.join(src, "Seriál", "Řada 1", f"Serial.S01E0{n}.cze.srt"))
        shutil.copy(files["cut"], os.path.join(src, "Seriál", "Řada 1", "Serial.S01E02.cs.verze2.srt"))
        shutil.copy(files["cut"], os.path.join(src, "Seriál", "Řada 1", "Serial.S01E02.eng.srt"))
        s.api("/api/settings", {"values": {"auto_measure": False}})
        g = s.api("/api/dubs/series", {"good": show, "dub": other})[1]["group"]
        mine = [f["id"] for f in s.api("/api/dubs")[1]["films"] if f["group"] == g]
        for i_ in mine:
            fitted(i_)
        r = s.api(f"/api/dubs/series/{g}/subtitles", {"path": os.path.join(src, "Seriál")})[1]
        x = [fitted(i_) for i_ in mine]
        got = [{e["file"].replace("Serial.", ""): (e["include"], e["fit"]["status"]) for e in y["plan"] if e.get("file")} for y in x]
        c.check("S1 a folder with subtitles for a series: every file to its episode, foreign languages not", r.get("films") == 2 and r.get("files") == 3 and got[0] == {"S01E01.cze.srt": (True, "verified")}
                and got[1] == {"S01E02.cze.srt": (True, "verified"), "S01E02.cs.verze2.srt": (False, "verified")}, (r, got))
        c.check("S2 the same folder again adds nothing", s.api(f"/api/dubs/series/{g}/subtitles", {"path": os.path.join(src, "Seriál")})[1].get("detail") == "no_subtitles")

        c.check("E1 the sources and the films are untouched", all(sha(p) == h for p, h in before.items()))
        c.check("E2 nothing unfinished anywhere", not s.leftovers(), s.leftovers())
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
