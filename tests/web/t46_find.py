"""t46 – finding what belongs together (0.36.0-dev.5): episodes whose names say nothing, dubs lying in the connected folders, and how good
they sound. The sounds are made up, so it is known which file belongs to which film (make_series_media.py).

A  a series without matching names: every episode finds its file by sound, also two episodes in one file and a tape at another speed
B  a wrong file of an episode: found out by measuring, the right one by sound; stopping
C  films of the library without a dub: by name, by sound where the names differ, and never another film of the same length
D  the sound of a dub: measured, shown, the better of two files
E  the window in a browser (only with Playwright)"""
import os
import shutil
import sys
import time

from webcheck import REPO, Checker, Server, args, ensure_series_media, media_env


def link(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy(src, dst)


def series_of(s, name):
    d = s.api("/api/dubs")[1]
    g = next((g for g in d["groups"] if g["name"] == name), None)
    return g, {f["name"]: f for f in d["films"] if g and f["group"] == g["id"]}


def wait_series(s, name, wait=300):
    end = time.time() + wait
    while time.time() < end:
        g, films = series_of(s, name)
        if g and not g["want"] and all(f["state"] not in ("reading", "measuring") for f in films.values()):
            return g, films
        time.sleep(0.4)
    return None, {}


def main():
    a = args(__doc__, lambda p: p.add_argument("--shots", help="folder for pictures of the window"))
    c = Checker("t46_find")
    media = ensure_series_media(a.work)
    os.environ["TRACKFORGE_FIND_SMALL"] = "1"                              # files of the test are smaller than real films
    s = Server(a.work, "t46")
    lib, src = os.path.join(s.media, "Library"), os.path.join(s.sources, "Downloads")
    for n in range(1, 6):
        link(os.path.join(media, f"e{n}.mkv"), os.path.join(lib, "Show", "Season 01", f"Show.S01E0{n}.mkv"))
    for n in "abcd":
        link(os.path.join(media, f"{n}.mkv"), os.path.join(src, "Show CZ", f"{n}{n}{n}.mkv"))
    link(os.path.join(media, "e3.mkv"), os.path.join(lib, "Ulice snů (1961)", "Street.of.Dreams.1961.1080p.BluRay.x264-GRP.mkv"))
    link(os.path.join(media, "e5.mkv"), os.path.join(lib, "Tichý dům (1974)", "Tichý dům (1974).mkv"))
    link(os.path.join(media, "e4.mkv"), os.path.join(lib, "Jiný film (1974)", "Jiný film (1974).mkv"))
    link(os.path.join(media, "a.mkv"), os.path.join(src, "ulice_snu_1961_cz_dabing_tvrip.mkv"))
    link(os.path.join(media, "p.mkv"), os.path.join(src, "Quiet.House.1974.DVDRip.mkv"))
    link(os.path.join(media, "e1.mkv"), os.path.join(src, "Something.Else.1974.EN.mkv"))
    with open(os.path.join(src, "Broken.1974.CZ.mkv"), "wb") as fh:
        fh.write(b"\0" * 5000)
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"langs": ["cze"], "onboarding_done": True}})

        # --- A
        code, r, _h = s.api("/api/dubs/series", {"good": os.path.join(lib, "Show", "Season 01"), "dub": os.path.join(src, "Show CZ")})
        g, _films = series_of(s, "Season 01")
        c.check("A1 the names say nothing: the ears begin by themselves", code == 200 and r["paired"] == 0 and g and g["want"] == "pair", [code, r, g])
        n = s.state()["dubs"]
        g0, now = series_of(s, "Season 01")
        c.check("A1b … and until they are done there is nothing to check", not g0["want"] or all(f["state"] == "pairing" for f in now.values()) and n["check"] == 0 and n["measuring"] == len(now), (n, {k: f["state"] for k, f in now.items()}))
        seen = s.until(lambda _s: (series_of(s, "Season 01")[0] or {}).get("work"), 60)
        g, films = wait_series(s, "Season 01")
        got = {n[-6:-4]: f["dub_name"] for n, f in films.items()}
        c.check("A2 every episode found its file", seen is not None and got == {"01": "bbb.mkv", "02": "bbb.mkv", "03": "aaa.mkv", "04": "", "05": "ccc.mkv"}, got)
        c.check("A3 the file nobody wanted stays, the episode without a dub too", g and [x["name"] for x in g["spare"]] == ["ddd.mkv"] and g["lone"] == 1 and films["Show.S01E04.mkv"]["state"] == "lone", g)
        n = s.state()["dubs"]
        c.check("A3b the number at the page is the same as in its filters", n["check"] == sum(f["state"] in ("lone", "new", "check", "error") for f in films.values()) and n["check"] >= 1, n)
        state = {n[-6:-4]: f["state"] for n, f in films.items()}
        c.check("A4 and is measured at once: ready", all(state.get(x) == "ready" for x in ("01", "02", "03", "05")), {n: (f["state"], f["text"], f["error"]) for n, f in films.items()})
        second = s.dub(films["Show.S01E02.mkv"]["id"])
        delay = (second["sync"] or {}).get("delay_ms")
        c.check("A5 the second episode of a file begins in the middle of it", delay is not None and abs(delay + 240000) < 30, second["sync"] and second["sync"]["text"])

        # --- B
        third = films["Show.S01E03.mkv"]["id"]
        s.api(f"/api/dubs/{third}", {"dub": os.path.join(src, "Show CZ", "ddd.mkv")})
        g, films = wait_series(s, "Season 01")
        c.check("B1 another episode is found out by measuring", films["Show.S01E03.mkv"]["state"] == "check" and g["lone"] == 2, [films["Show.S01E03.mkv"]["text"], g])
        s.api(f"/api/dubs/series/{g['id']}", {"action": "pair"})
        s.until(lambda _s: (series_of(s, "Season 01")[0] or {}).get("work"), 60)
        s.api(f"/api/dubs/series/{g['id']}", {"action": "stop"})
        time.sleep(1.0)
        g, _x = series_of(s, "Season 01")
        c.check("B2 it can be stopped", g["want"] == "" and not g["work"], g)
        s.api(f"/api/dubs/series/{g['id']}", {"action": "pair"})
        g, films = wait_series(s, "Season 01")
        c.check("B3 and then finds the right one again", films["Show.S01E03.mkv"]["dub_name"] == "aaa.mkv" and films["Show.S01E03.mkv"]["state"] == "ready" and [x["name"] for x in g["spare"]] == ["ddd.mkv"], [films["Show.S01E03.mkv"], g])
        s.api("/api/dubs/action", {"ids": [f["id"] for f in films.values()], "action": "delete"})
        for n in "abcd":
            os.remove(os.path.join(src, "Show CZ", f"{n}{n}{n}.mkv"))

        # --- C
        c.check("C1 before the check of the library there is nothing to look for", s.api("/api/find")[1]["without"] == 0)
        s.scan()
        page = s.api("/api/find")[1]
        c.check("C2 films without a dub, folders to look in", page["without"] == 8 and [f["name"] for f in page["folders"]] == ["Downloads", "Library"] and page["langs"] == ["cze"], [page["without"], page["folders"]])
        c.check("C3 the search begins", s.api("/api/find", {"action": "start"})[0] == 200 and s.api("/api/find", {"action": "start"})[0] == 409)
        end = time.time() + 200
        while time.time() < end and s.api("/api/find")[1]["search"]["running"]:
            time.sleep(0.4)
        page = s.api("/api/find")[1]
        found = {f["name"]: [(x["name"], x["level"]) for x in f["files"]] for f in page["films"]}
        c.check("C4 by the name, and by the sound where the names differ", found.get("Street.of.Dreams.1961.1080p.BluRay.x264-GRP.mkv") == [("ulice_snu_1961_cz_dabing_tvrip.mkv", "likely")]
                and found.get("Tichý dům (1974).mkv") == [("Quiet.House.1974.DVDRip.mkv", "heard")], found)
        c.check("C5 another film of the same year and length is not offered, a file without a dub neither, and one that cannot be read does not stop it",
                "Jiný film (1974).mkv" not in found and page["search"]["found"] == 2 and page["search"]["files"] == 3 and not page["search"]["error"], [found, page["search"]])
        ids = [x["id"] for f in page["films"] for x in f["files"]]
        if os.path.isdir(os.path.join(REPO, "web", "vendor")):
            browser(c, a, s)
        r = s.api("/api/find", {"action": "add", "ids": ids})[1]
        rows = s.measured()
        both = {f["name"]: f for f in rows.values()}
        c.check("C6 the chosen pairs are measured like any others", r["added"] == 2 and len(both) == 2 and all(f["state"] == "ready" and not f["group"] for f in both.values()), {n: (f["state"], f["text"]) for n, f in both.items()})
        s.api("/api/find", {"action": "start", "ears": False})
        while s.api("/api/find")[1]["search"]["running"]:
            time.sleep(0.2)
        page = s.api("/api/find")[1]
        c.check("C7 the next search opens only the file that could not be read and leaves out what is there already", page["search"]["total"] == 1 and all(x["level"] == "maybe" for f in page["films"] for x in f["files"]), [page["search"], page["films"]])

        # --- D
        street = both["Street.of.Dreams.1961.1080p.BluRay.x264-GRP.mkv"]
        d = s.dub(street["id"])
        q = next(e["quality"] for e in d["plan"] if e["src"] == 1 and e["kind"] == "audio")
        c.check("D1 how good the sound of the dub is", q and q["grade"] == "poor" and "kHz" in q["text"] and street["poor"] == q["text"], [q, street["poor"]])
        worse = os.path.join(src, "worse.mkv")
        make_worse(os.path.join(src, "ulice_snu_1961_cz_dabing_tvrip.mkv"), worse)
        again = s.pair(os.path.join(lib, "Ulice snů (1961)", "Street.of.Dreams.1961.1080p.BluRay.x264-GRP.mkv"), worse)[1]["id"]
        rows = s.measured()
        c.check("D2 of two files for a film the better one is marked", rows[street["id"]]["best"] is True and rows[again]["best"] is False, [(f["name"], f["dub_name"], f["best"], f["poor"]) for f in rows.values()])
        s.api(f"/api/dubs/{street['id']}", {"manual": {"tempo": 1, "delay_ms": -7000}})
        d = s.dub(street["id"])
        c.check("D3 a setting by hand does not forget it", next(e["quality"] for e in d["plan"] if e["src"] == 1 and e["kind"] == "audio") == q)
        c.check("no unfinished files", not s.leftovers(), s.leftovers())
    finally:
        s.stop()
    return c.done()


def make_worse(src, dst):
    import subprocess

    from webcheck import media_tool
    subprocess.run([media_tool("ffmpeg"), "-v", "error", "-y", "-i", src, "-map", "0", "-c:v", "copy", "-ac", "1", "-c:a", "ac3", "-b:a", "96k", dst], check=True, env=media_env())


def browser(c, a, s):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        c.skip("E", "Playwright is not installed")
        return
    with sync_playwright() as p:
        br = p.chromium.launch()
        for name, size, lang in (("desk", (1280, 900), "cs"), ("phone", (390, 800), "en")):
            s.api("/api/settings", {"values": {"lang": lang}})
            pg = br.new_page(viewport={"width": size[0], "height": size[1]})
            errors = []
            pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            pg.on("console", lambda m, errors=errors: errors.append(m.text) if m.type == "error" else None)
            pg.goto(f"{s.base}/")
            pg.click("[data-find-open]")
            pg.wait_for_selector("[data-find-film]")
            text = pg.inner_text("[data-find]")
            ticked = pg.eval_on_selector_all("[data-find-film] input", "x => x.map(i => i.checked)")
            c.check(f"E {name}: what was found is listed and chosen in advance, no text is missing", ticked == [True, True] and pg.is_enabled("[data-find-add]") and "find_" not in text and "{" not in text, [ticked, text[:600]])
            wide = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
            c.check(f"E {name}: nothing sticks out, no error", wide <= 1 and not errors, [wide, errors])
            if a.shots:
                os.makedirs(a.shots, exist_ok=True)
                pg.screenshot(path=os.path.join(a.shots, f"find_{name}.png"))
            pg.close()
        br.close()


if __name__ == "__main__":
    sys.exit(main())
