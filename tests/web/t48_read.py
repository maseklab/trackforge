"""t48 – picture subtitles read as text on the web (0.36.0-dev.6, alpha).

A  the library knows films with subtitles only as pictures from their headers; the languages are chosen in Settings
B  only reading: nothing is written into the film, the numbers in its detail; captions it is not sure of make the film one to look at
C  captions are put right and confirmed on the page; the text goes into a new film, which the library knows at once
D  put right later: the new text takes the place of the old one
E  the repair reads by itself, more films at once, together with other repairs; a writing it cannot read; a restart
F  the page in a browser (when there is one): picture, field, buttons
G  an older database; a dub gets the text too"""
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

from webcheck import Checker, Server, args, ensure_pictures_media, media_env


def tracks(path):
    r = subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True, check=True, encoding="utf-8")
    return [(t["properties"].get("language"), "text" if "TEXT" in t["properties"]["codec_id"] else "pictures", bool(t["properties"].get("forced_track"))) for t in json.loads(r.stdout)["tracks"] if t["type"] == "subtitles"]


def srt(path, n=0):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:s:{n}", "-f", "srt", "-"], capture_output=True, text=True, encoding="utf-8").stdout


def main():
    a = args(__doc__, lambda p: p.add_argument("--shots", help="folder for pictures of the window"))
    c = Checker("t48_read")
    m = ensure_pictures_media(a.work)
    if m is None:
        c.skip("all", "no fonts to draw the captions with (fonts-liberation, fonts-dejavu-core)")
        return c.done()
    s = Server(a.work, "t48")
    d = os.path.join(s.media, "Filmy")
    os.makedirs(d)
    F = {n: shutil.copy(os.path.join(m, f), os.path.join(d, n + ".mkv")) for n, f in (("Jeden", "only.mkv"), ("Dva", "only.mkv"), ("Tri", "only.mkv"), ("Ma text", "film.mkv"))}
    F["Azbuka"] = os.path.join(d, "Azbuka.mkv")
    r = subprocess.run(["mkvmerge", "-q", "-o", F["Azbuka"], "-S", F["Jeden"], "--language", "0:cze", os.path.join(m, "noise.sup")], capture_output=True, text=True, env=media_env())
    assert r.returncode in (0, 1), r.stdout
    film = lambda n: s.film(n + ".mkv")                                                 # noqa: E731
    one = lambda n: s.api(f"/api/library/{film(n)['id']}")[1]                           # noqa: E731

    def queue(names, **k):
        r = s.api("/api/library/queue", {"films": [film(n)["id"] for n in names], **k})[1]
        s.idle()
        return [s.job(i) for i in r["jobs"]], r

    def page(n, track, **q):
        return s.api(f"/api/library/{film(n)['id']}/texts?" + "&".join(f"{k}={v}" for k, v in {"track": track, **q}.items()))

    def read_(names):
        s.api("/api/library/check", {"films": [film(n)["id"] for n in names], "texts": True})
        s.until(lambda q: not q["check"]["running"])

    def doubts(n, numbers):
        """Makes the program unsure of some captions, as it is with worse pictures."""
        root = os.path.join(s.data, "texts")
        for name in os.listdir(root):
            about = os.path.join(root, name, "film.json")
            if not os.path.exists(about):                 # the folder of a job, made above
                continue
            x = json.load(open(about, encoding="utf-8"))
            if x["seen"][1] != os.stat(F[n]).st_mtime_ns:
                continue
            track = next(t for t in x["tracks"] if t["role"] == "full")
            f = os.path.join(root, name, track["file"])
            t = json.load(open(f, encoding="utf-8"))
            t["doubt"] = numbers
            t["pics"] = {str(k): "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGP4DwABAQEAsuZDzQAAAABJRU5ErkJggg==" for k in numbers}
            json.dump(t, open(f, "w", encoding="utf-8"), ensure_ascii=False)
            track["doubt"] = len(numbers)
            json.dump(x, open(about, "w", encoding="utf-8"), ensure_ascii=False)
            con = sqlite3.connect(os.path.join(s.data, "trackforge.db"), timeout=30)
            con.execute("update films set texts = ? where name = ?", (json.dumps(x), n + ".mkv"))
            con.commit()
            con.close()
            return True
        return False
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs"}})

        # --- A
        s.scan()
        x = {n: (film(n)["text"], [(t["lang"], t["role"]) for t in film(n)["found"]["text"]]) for n in F}
        c.check("A1 a Czech user looks for Czech and Slovak", x == {n: ("todo", [("cze", "full")]) for n in F}, x)
        s.api("/api/settings", {"values": {"text_langs": ["cze", "eng", "ger"]}})
        x = {n: [(t["lang"], t["role"]) for t in film(n)["found"]["text"]] for n in F}
        c.check("A2 other languages are found without reading the films again", x["Jeden"] == [("cze", "full"), ("eng", "full"), ("ger", "forced")] and x["Ma text"] == [("cze", "full")], x)
        c.check("A3 it does not make a film one to be repaired until it is watched", film("Jeden")["state"] == "ok" and s.state()["library"]["kinds"]["text"] == 5)
        s.api("/api/settings", {"values": {"text_langs": ["cze"], "watch": ["text"]}})
        c.check("A4 … then it does", film("Jeden")["state"] == "fix" and one("Jeden")["texts"] is None)

        # --- B
        before = {n: (os.path.getsize(p), os.stat(p).st_mtime_ns) for n, p in F.items()}
        read_(["Jeden", "Azbuka"])
        x = one("Jeden")
        c.check("B1 read, the film is as it was", x["texts"]["state"] == "read" and [(t["lang"], t["role"], t["cues"]) for t in x["texts"]["tracks"]] == [("cze", "forced", 4), ("cze", "full", 40)]
                and before["Jeden"] == (os.path.getsize(F["Jeden"]), os.stat(F["Jeden"]).st_mtime_ns), x["texts"])
        y = one("Azbuka")
        c.check("B2 a writing it cannot read is said and not offered again", y["text"] == "kept" and y["state"] == "kept" and "neumí" in " ".join(y["reason"]), (y["text"], y["reason"], y["texts"]))
        full = next(t["file"] for t in x["texts"]["tracks"] if t["role"] == "full")
        code, p, _ = page("Jeden", full, which="all")
        c.check("B3 the captions", code == 200 and p["total"] == 40 and len(p["rows"]) == 40 and p["rows"][0]["text"] == "Příliš žluťoučký kůň\núpěl ďábelské ódy." and abs(p["rows"][0]["a"] - 2) < 0.01, (code, p["total"], p["rows"][:1]))
        c.check("B4 search and a track that does not exist", page("Jeden", full, which="all", q="kde%20jsi")[1]["total"] == 2 and page("Jeden", "../film.json")[0] == 404 and page("Jeden", "x")[0] == 404)
        ok = doubts("Jeden", [3, 7])
        s.api("/api/settings", {"values": {"lang": "en"}})
        s.api("/api/settings", {"values": {"lang": "cs"}})            # the states are made anew
        x = one("Jeden")
        c.check("B5 uncertain captions: a person should look first", ok and x["text"] == "check" and x["state"] == "check" and x["texts"]["doubt"] == 2, (ok, x["text"], x["state"], x["texts"]))
        _j, r = queue(["Jeden"])
        c.check("B6 … so it does not go into the queue with the others", r["added"] == 0 and r["skipped"] == {"read": 1}, r)
        p = page("Jeden", full)[1]
        c.check("B7 they are shown with their pictures", [q["n"] for q in p["rows"]] == [3, 7] and all(q["doubt"] and q["pic"] for q in p["rows"]), p)

        # --- C
        i = film("Jeden")["id"]
        code, x, _ = s.api(f"/api/library/{i}/texts", {"track": full, "texts": {"3": "Opraveno rukou.\n\n  Druhý řádek. "}})
        c.check("C1 a caption is put right", code == 200 and x["texts"]["doubt"] == 1 and x["text"] == "check", (code, x.get("texts")))
        code, x, _ = s.api(f"/api/library/{i}/texts", {"track": full, "done": [7]})
        c.check("C2 another is right as it is: nothing is left to look at", x["texts"]["doubt"] == 0 and x["text"] == "todo" and x["state"] == "fix" and [q["doubt"] for q in page("Jeden", full)[1]["rows"]] == [False, False])
        s.api(f"/api/library/{i}/texts", {"track": full, "texts": {"0": ""}})
        code, r, _ = s.api(f"/api/library/{i}/texts", {"add": True, "in_place": False})
        s.idle()
        j = s.job(r.get("job", 0))
        out = os.path.join(d, "Jeden.opraveno.mkv")
        c.check("C3 the text goes into a new film", code == 200 and j["outcome"] == "fixed" and j["fixes"] == ["text"] and os.path.exists(out) and tracks(out)[:3] == [("cze", "text", True), ("cze", "text", False), ("cze", "pictures", False)], (code, j, os.path.exists(out) and tracks(out)))
        t = srt(out, 1)
        c.check("C4 with what was put right", "Opraveno rukou.\nDruhý řádek." in t and "žluťoučký kůň\núpěl" not in t.split("\n\n")[0] and t.count("-->") == 39, t[:200])
        new = one("Jeden.opraveno")
        c.check("C5 the library knows the new film and its text", new["text"] == "" and new["texts"]["state"] == "added" and film("Jeden")["state"] == "done" and not j["words"], (new["text"], new["texts"], film("Jeden")["state"], j["words"]))
        c.check("C6 in words", any("39" in x["text"] and "text" in x["text"] for x in j["result"]["more"]), j["result"]["more"])

        # --- D
        i = new["id"]
        code, r, _ = s.api(f"/api/library/{i}/texts", {"track": full, "texts": {"5": "Ještě jednou."}})
        c.check("D1 a later correction", code == 200 and r["texts"]["edited"] is True and r["texts"]["state"] == "added")
        r = s.api(f"/api/library/{i}/texts", {"add": True, "in_place": True})[1]
        s.idle()
        j, t = s.job(r.get("job", 0)), srt(out, 1)
        c.check("D2 the new text takes the place of the old one", j["outcome"] == "fixed" and "Ještě jednou." in t and "Opraveno rukou." in t and len(tracks(out)) == 6, (j, tracks(out)))
        x = one("Jeden.opraveno")
        c.check("D3 and can be changed again", x["texts"]["state"] == "added" and not x["texts"]["edited"] and page("Jeden.opraveno", full, which="all")[1]["total"] == 40, x["texts"])

        # --- E
        (j1, j2), _ = queue(["Dva", "Ma text"], in_place=True, fixes=["text"])
        c.check("E1 the repair reads by itself", j1["outcome"] == j2["outcome"] == "fixed" and tracks(F["Dva"])[:2] == [("cze", "text", True), ("cze", "text", False)] and ("cze", "text", False) in tracks(F["Ma text"]), (j1["outcome"], j1["reason"], tracks(F["Dva"]), tracks(F["Ma text"])))
        x = one("Dva")
        c.check("E2 what was read stays at hand", x["texts"]["state"] == "added" and x["text"] == "" and page("Dva", full, which="all")[1]["total"] == 40, x["texts"])
        s.api("/api/settings", {"values": {"watch": ["text", "clean"]}})
        s.stop()
        s.start()
        s.ready()
        x = one("Dva")
        c.check("E3 … also after a restart", x["texts"]["state"] == "added" and page("Dva", full, which="all")[0] == 200 and len(os.listdir(os.path.join(s.data, "texts"))) == 5, os.listdir(os.path.join(s.data, "texts")))

        home = os.path.join(s.data, "texts")
        s.api("/api/settings", {"values": {"intake": False}})
        i = s.api("/api/library/queue", {"films": [film("Tri")["id"]], "fixes": ["text", "clean", "style"]})[1]["jobs"]
        s.stop()
        for n in [*i, 99999]:
            os.makedirs(os.path.join(home, f"job_{n}", "0"), exist_ok=True)
        s.start()
        s.ready()
        s.until(lambda q: not os.path.isdir(os.path.join(home, "job_99999")), 15)
        c.check("E4 after the start the folder of a job that is not done yet stays, the one of a job that is gone does not", i and sorted(n for n in os.listdir(home) if n.startswith("job_")) == [f"job_{i[0]}"],
                (i, os.listdir(home)))
        s.api("/api/jobs/action", {"ids": i, "action": "cancel"})
        s.api("/api/jobs/action", {"ids": i, "action": "delete"})
        s.api("/api/settings", {"values": {"intake": True}})
        s.scan()

        # --- F
        if importlib.util.find_spec("playwright"):
            from playwright.sync_api import sync_playwright
            read_(["Tri"])
            doubts("Tri", [1, 2])
            s.api("/api/settings", {"values": {"lang": "en"}})
            s.api("/api/settings", {"values": {"lang": "cs", "onboarding_done": True}})
            with sync_playwright() as pw:
                b = pw.chromium.launch()
                for name, size in (("desk", (1280, 900)), ("phone", (390, 844))):
                    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
                    errors = []
                    pg.on("pageerror", lambda e: errors.append(str(e)))                  # noqa: B023
                    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)      # noqa: B023
                    pg.goto(s.base + "/#library")
                    pg.click('[data-pill="all"]')
                    pg.click(f'[data-film="{film("Tri")["id"]}"] button.font-bold, [data-film="{film("Tri")["id"]}"] button.flex-1')
                    pg.wait_for_selector('[data-find="text"]')
                    if a.shots:
                        pg.screenshot(path=os.path.join(a.shots, f"t48_{name}_film.png"))
                    pg.click("[data-film-words]")
                    pg.wait_for_selector("[data-read-window] li")
                    if a.shots:
                        pg.screenshot(path=os.path.join(a.shots, f"t48_{name}_read.png"))
                    n = pg.locator("[data-read-window] li").count()
                    wide = pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    if name == "desk":
                        pg.fill('[data-cue="1"] textarea', "-Napsáno v prohlížeči.")
                        pg.press('[data-cue="1"] textarea', "Tab")
                        pg.wait_for_selector('[data-cue="1"] .text-ok-text')
                        pg.click('[data-cue="2"] [data-read-good]')
                        pg.wait_for_selector('[data-cue="2"] .text-ok-text')
                        x = one("Tri")
                        c.check("F1 a caption is put right in the browser, another confirmed", n == 2 and wide and x["texts"]["doubt"] == 0 and page("Tri", full)[1]["rows"][0]["text"] == "-Napsáno v prohlížeči." and not errors, (n, wide, x["texts"], errors))
                        pg.click("[data-read-all]")
                        pg.wait_for_function("document.querySelectorAll('[data-read-window] li').length >= 40")
                    else:
                        pg.click("[data-read-add]")
                        pg.wait_for_selector("[data-read-window]", state="detached")
                        s.idle()
                        c.check("F2 on a phone: shown, and added to the film", n == 40 and wide and os.path.exists(os.path.join(d, "Tri.opraveno.mkv")) and "prohlížeči" in srt(os.path.join(d, "Tri.opraveno.mkv"), 1) and not errors, (n, wide, errors, os.listdir(d)))
                    pg.close()
                b.close()
        else:
            c.skip("F", "playwright is not installed")

        # --- G
        s.stop()
        con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))
        for k in ("text", "texts"):
            con.execute(f"alter table films drop column {k}")
        con.commit()
        con.close()
        s.start()
        s.ready()
        s.until(lambda q: q["library"]["kinds"]["text"] > 0, 30)
        c.check("G1 a database of an older version learns it from what it knows", s.state()["library"]["kinds"]["text"] >= 1 and film("Azbuka")["text"] == "todo", s.state()["library"]["kinds"])
        s.api("/api/settings", {"values": {"sub_text": True, "take_forced": False}})
        i = s.pair(F["Azbuka"], shutil.copy(os.path.join(m, "only.mkv"), os.path.join(s.sources, "only.mkv")))[1]["id"]
        s.until(lambda q: not q["dubs"]["measuring"], 120)
        x = s.dub(i)
        c.check("G2 a film with subtitles from another copy", [e["kind"] for e in x["plan"] if e["src"] == 1 and e["kind"] == "subs"] != [], [(e["src"], e["kind"], e["include"]) for e in x["plan"]])
        s.api(f"/api/dubs/{i}", {"plan": [{"key": e["key"], "include": e["include"] or e["src"] == 1 and e["kind"] == "subs" and e["lang"] == "cze"} for e in x["plan"]]})
        s.api("/api/dubs/action", {"ids": [i], "action": "queue", "confirm": True})
        s.idle()
        row = next(f for f in s.api("/api/dubs")[1]["films"] if f["id"] == i)
        made = [n for n in os.listdir(d) if n.startswith("Azbuka.") and n != "Azbuka.mkv"]
        c.check("G3 gets its text as well", made and [t for t in tracks(os.path.join(d, made[0])) if t[1] == "text"] == [("cze", "text", True), ("cze", "text", False)], (made, row["state"], row["job"], made and tracks(os.path.join(d, made[0]))))
        end = time.time() + 30                                            # the library learns about the new film a moment later
        while made and time.time() < end and not [f for f in s.films(q=made[0]) if f["size"]]:
            time.sleep(0.2)
        x = one(made[0][:-4]) if made else {}
        c.check("G4 and what was read belongs to the new film", (x.get("texts") or {}).get("state") == "added" and x["text"] == "", x)
        c.check("G5 nothing is left behind", not s.leftovers() and not [n for n in os.listdir(os.path.join(s.data, "texts")) if n.startswith("job_")], (s.leftovers(), os.listdir(os.path.join(s.data, "texts"))))
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
