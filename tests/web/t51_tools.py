"""t51 – the page Tools: one thing done with chosen films (0.36.0-dev.7).

A  a place: the whole library, a folder, one film; only that place is read; nothing outside of the libraries
B  subtitles: the choices decide what is listed and done; a film without a finding can be sent too and is not offered again
C  cleaning: only what was chosen, in the film itself when the header is enough; default flags
D  commentaries: listening to one place, removing, or only correcting the labels; what was heard stays when the tracks stay
E  a fallback track: chosen tracks, format, bit rate, stereo, a name; several results of one film
F  forced captions taken out of picture subtitles, only the chosen language
G  the check of files: quick, the whole file, damaged films; it goes on after the server starts again
H  the other tools do what the library does; a shifted core waits for a yes; every job says what it does
I  choices and a check of files live longer than the server
J  the page in a browser, on a computer and on a phone (only with Playwright)"""
import hashlib
import json
import os
import re
import shutil
import subprocess
from urllib.parse import quote

from webcheck import REPO, Checker, Server, args, ensure_clean_media, ensure_dts_media, ensure_gap_media, ensure_roles_media, ensure_subs_media


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def info(path):
    return json.loads(subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True, check=False).stdout)


def tracks(path, kind="audio"):
    """[(codec, language, name, …)]"""
    out = []
    for t in info(path)["tracks"]:
        p = t["properties"]
        if t["type"] == kind:
            out.append({"codec": t["codec"], "lang": p.get("language"), "name": p.get("track_name", ""), "channels": p.get("audio_channels"), "forced": p.get("forced_track"), "default": p.get("default_track"),
                        "comment": bool(p.get("flag_commentary")), "vi": bool(p.get("flag_visual_impaired"))})
    return out


def rate(path, n):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"a:{n}", "-show_entries", "stream=bit_rate", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return int(r.stdout.strip() or 0)


def damaged(film, out, how):
    """A copy of a film with something wrong in the middle."""
    with open(film, "rb") as fh:
        b = bytearray(fh.read())
    n = len(b)
    if how == "zeros":
        b[n // 2:n // 2 + n // 12] = bytes(n // 12)
    elif how == "short":
        b = b[:int(n * .6)]
    with open(out, "wb") as fh:
        fh.write(b)


def pages(c, s, film, shots):
    """film: one with a second copy of its subtitles, which nobody has touched yet."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return c.skip("J", "Playwright is not installed")
    with open(os.path.join(REPO, "web", "locales.js"), encoding="utf-8") as fh:
        raw = fh.read()
    known, bad, name = set(json.loads(raw[raw.index("{"):raw.rindex("}") + 1])["en"]), [], os.path.basename(film)
    s.api("/api/settings", {"values": {"lang": "cs", "onboarding_done": True, "intake": True}})
    for t, o in (("subs", {"ass": True, "twice": True, "empty": True, "over": False}), ("roles", {"do": "drop", "over": False})):
        s.api(f"/api/bench/{t}/opts", o)

    def look(pg, what):
        pg.wait_for_timeout(450)
        t = pg.evaluate("document.body.innerText + ' ' + [...document.querySelectorAll('[aria-label],[placeholder],[data-tip-text]')].map(e => [e.ariaLabel, e.placeholder, e.dataset.tipText].join(' ')).join(' ')")
        bad.extend(f"{what}: {k}" for k in set(re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", t)) if k in known)
        wide = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
        if re.search(r"\{\d\}|undefined|NaN|\[object", t) or wide > 0:
            bad.append(f"{what}: wider by {wide}")
        if shots:
            os.makedirs(shots, exist_ok=True)
            pg.screenshot(path=os.path.join(shots, f"t51_{what}.png"), full_page=True)

    def one(pg, state="todo"):
        """Only the chosen film is listed."""
        pg.wait_for_function("s => document.querySelectorAll('[data-row]').length === 1 && document.querySelector('[data-row]').dataset.state === s", arg=state)

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(what, **o):
            pg = b.new_page(**o)
            pg.on("console", lambda m: bad.append(f"{what} console: {m.text[:200]}") if m.type in ("error", "warning") else None)
            pg.on("pageerror", lambda e: bad.append(f"{what} error: {str(e)[:300]}"))
            return pg
        pg = page("pc", viewport={"width": 1366, "height": 900})
        pg.goto(s.base + "/#tools")
        pg.wait_for_selector("[data-tools]")
        look(pg, "pc_cards")
        ids = pg.evaluate("[...document.querySelectorAll('[data-tool-card]')].map(e => e.dataset.toolCard)")
        n = s.api("/api/bench")[1]["n"]
        pg.wait_for_function("document.querySelectorAll('[data-tool-card] .hb-badge').length > 0")
        badge = pg.locator("[data-tool-card=clean] .hb-badge").inner_text() if n["clean"] else "0"
        c.check(f"J1 a card for every tool ({len(ids)}), with the number of films", len(ids) == 16 and set(n) <= set(ids) and badge == str(n["clean"]), (ids, badge, n))

        # one film through the window for choosing; the choices decide what is listed
        pg.locator("[data-tool-card=subs]").click()
        pg.wait_for_selector("[data-tool=subs]")
        pg.locator("[data-place-pick]").click()
        pg.wait_for_selector("[data-pick-win]")
        pg.locator("[data-pick-win] button", has_text="Filmy").first.click()
        pg.locator("[data-pick-win] [data-file]", has_text=name).click()
        look(pg, "pc_pick")
        pg.locator("[data-pick-yes]").click()
        one(pg)
        look(pg, "pc_subs")
        pg.locator("[data-opts] [role=switch], [data-opts] button").nth(0).wait_for()
        for k in ("ass", "twice", "empty"):
            pg.evaluate("k => [...document.querySelectorAll('[data-opts] [data-opt=' + k + '] button, [data-opts] button[data-opt=' + k + ']')][0].click()", k)
            pg.wait_for_timeout(150)
        pg.wait_for_function("!document.querySelector('[data-row]')")
        off = s.api("/api/bench/subs")[1]["opts"]
        look(pg, "pc_none")
        for k in ("ass", "twice", "empty"):
            pg.evaluate("k => [...document.querySelectorAll('[data-opts] [data-opt=' + k + '] button, [data-opts] button[data-opt=' + k + ']')][0].click()", k)
            pg.wait_for_timeout(150)
        one(pg)
        c.check("J2 a film chosen in the window; switching a choice off takes it off the list", [off[k] for k in ("ass", "twice", "empty")] == [False] * 3, off)

        # as a new file: one click; over the original: it asks first
        before = s.api("/api/done?limit=1")[1]["all"]
        pg.locator("[data-over='1']").click()
        pg.locator("[data-tool-send]").click()
        pg.wait_for_timeout(400)
        asked, none = pg.locator("[data-tool-send]").inner_text(), len(s.api("/api/queue")[1]["jobs"])
        look(pg, "pc_asks")
        pg.locator("[data-over='0']").click()
        pg.wait_for_timeout(300)
        pg.locator("[data-row-send]").click()
        s.until(lambda q: q["jobs"]["COMPLETED"] > before, 120)
        s.idle()
        j = s.api("/api/done?limit=1")[1]["rows"][0]
        c.check("J3 overwriting asks first, a new file does not", "přepsat" in asked.lower() and none == 0 and j["name"] == name and j["tool"] == "subs" and j["in_place"] is False and j["outcome"] == "fixed", (asked, none, j))
        pg.goto(s.base + "/#done")
        pg.wait_for_selector(f"[data-job='{j['id']}'] [data-job-tool]")
        chip = pg.locator(f"[data-job='{j['id']}'] [data-job-tool]").inner_text()
        pg.locator(f"[data-job='{j['id']}'] button", has_text=name).first.click()
        pg.wait_for_selector("[data-job-window] [data-job-result]")
        look(pg, "pc_job")
        said = pg.locator("[data-job-window]").inner_text()
        pg.locator("[data-job-tool-open]").click()
        pg.wait_for_selector("[data-tool=subs]")
        pg.wait_for_selector("[data-place-own]")
        c.check("J4 the job says which tool it was and with what choices, and leads back to it", chip == "Titulky: převod a úklid" and "ASS" in said and name in pg.locator("[data-place-own]").inner_text(), (chip, said[:300]))

        # tracks are chosen by hand
        pg.goto(s.base + "/#tools/ac3")
        pg.wait_for_selector("[data-tool=ac3]")
        pg.locator("[data-place-own] button").click()
        pg.wait_for_selector("[data-place-own]", state="detached")
        pg.wait_for_selector("[data-pill=all]")
        pg.locator("[data-pill=all]").click()
        pg.wait_for_selector("[data-row] [data-track]")
        find = "[...document.querySelectorAll('[data-row]')].find(r => r.querySelector('[data-track]') && !r.querySelector('[data-track]:checked'))"
        pg.wait_for_function(f"!!{find}")
        row = pg.evaluate(f"{find}.dataset.row")
        row = pg.locator(f"[data-row='{row}']")
        idle = row.locator("[data-row-send]").count()
        row.locator("[data-track]").first.check()
        pg.wait_for_timeout(200)
        look(pg, "pc_ac3")
        c.check("J5 a track chosen by hand makes a film ready", idle == 0 and row.locator("[data-row-send]").count() == 1, idle)

        # the film is chosen first, then the tool: every card says whether there is something to do with it
        for other in sorted(x for x in os.listdir(os.path.dirname(film)) if x.endswith(".mkv")):
            want = s.api("/api/bench?place=" + quote(os.path.join(os.path.dirname(film), other)))[1]
            if any(want["n"].values()):
                break
        pg.goto(s.base + "/#tools")
        pg.wait_for_selector("[data-tools]")
        pg.locator("[data-place-pick]").click()
        pg.wait_for_selector("[data-pick-win] [data-file]")
        pg.locator("[data-pick-win] [data-file]").filter(has_text=re.compile("^" + re.escape(other))).first.click()
        pg.locator("[data-pick-yes]").click()
        pg.wait_for_selector("[data-tools] [data-place-own]")
        pg.wait_for_selector("[data-tool-todo]")
        look(pg, "pc_cards_film")
        todo = pg.evaluate("[...document.querySelectorAll('[data-tool-todo]')].map(e => e.closest('[data-tool-card]').dataset.toolCard)")
        first = pg.evaluate("[...document.querySelectorAll('[data-found-tool]')].map(e => e.dataset.foundTool)")
        c.check("J5b one film: what can be done with it is said above the cards", bool(first) and first == [x for x in todo if x not in ("files", "sync")], (first, todo))
        pg.locator("[data-tool-card=tracks]").click()
        pg.wait_for_selector("[data-dub-add]")
        pg.wait_for_timeout(500)
        look(pg, "pc_tracks")
        text = pg.locator("[data-dub-add]").inner_text()
        c.check("J5b a film chosen on the page with the cards: what every tool would do with it; the page of dubs knows it too", set(todo) == {k for k, v in want["n"].items() if v} and want["all"] == 1 and other in text, (todo, want, text[:400]))

        # from the window of a film
        pg.goto(s.base + "/#library")
        pg.locator("[data-pill=all]").click()
        pg.locator("button", has_text=name).first.click()
        pg.wait_for_selector("[data-film-tools]")
        pg.locator("[data-film-tools]").click()
        pg.wait_for_selector("[data-tools]")
        pg.locator("[data-tool-card=files]").click()
        pg.wait_for_function("document.querySelectorAll('[data-row]').length === 1")
        pg.evaluate("document.querySelector('[data-opts] [data-opt=quick]').click()")
        pg.wait_for_timeout(300)
        pg.locator("[data-deep-start], [data-deep-again]").first.click()
        pg.wait_for_function("document.querySelector('[data-row]').dataset.state !== 'wait'")
        look(pg, "pc_files")
        c.check("J6 the tools for one film, from its window; its check", name in pg.locator("[data-place-own]").inner_text() and pg.locator("[data-row] li").count() >= 1)
        pg.reload()
        pg.wait_for_selector("[data-tool=files]")
        pg.wait_for_selector("[data-place-own]")
        pg.locator("[data-tool-back]").click()
        pg.wait_for_selector("[data-tools]")
        c.check("J7 the place stays after the page is opened again, and the arrow leads back to the cards", pg.locator("[data-tool-card]").count() == 16)
        pg.close()

        pg = page("phone", viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pg.goto(s.base + "/#tools")
        pg.wait_for_selector("[data-tools]")
        look(pg, "phone_cards")
        for t in n:
            pg.goto(s.base + "/#tools/" + t)
            pg.wait_for_selector(f"[data-tool={t}]")
            look(pg, "phone_" + t)
        pg.locator("[data-mmore]").click()
        pg.wait_for_selector("[data-more]")
        rest = pg.evaluate("[...document.querySelectorAll('[data-more] [data-mtab]')].map(e => e.dataset.mtab)")
        look(pg, "phone_more")
        pg.locator("[data-more] [data-mtab=done]").click()
        pg.wait_for_selector("[data-more]", state="detached")
        bottom = pg.evaluate("[...document.querySelectorAll('.hb-mnav .grid [data-mtab]')].map(e => e.dataset.mtab)")
        c.check("J8 a phone: four pages at the bottom, the others under „more“", bottom == ["dubs", "tools", "library", "queue"] and rest == ["done", "logs", "settings"], (bottom, rest))
        pg.close()
        b.close()
    c.check("J9 no error, no missing text, nothing wider than the screen", not bad, bad[:20])


def main():
    a = args(__doc__, lambda p: p.add_argument("--shots", help="folder for pictures of the pages"))
    c = Checker("t51_tools")
    clean_d, subs_d, roles_d, gap_d = ensure_clean_media(a.work), ensure_subs_media(a.work), ensure_roles_media(a.work), ensure_gap_media(a.work)
    s = Server(a.work, "t51")
    d, e = os.path.join(s.media, "Filmy"), os.path.join(s.media, "Seriály")
    os.makedirs(os.path.join(d, "Jeden"))
    os.makedirs(e)
    put = lambda where, n, p: shutil.copy(p, os.path.join(where, n + ".mkv"))           # noqa: E731
    F = {"Dups": put(d, "Dups", os.path.join(subs_d, "dups.mkv")), "Ass": put(d, "Ass", os.path.join(subs_d, "ass.mkv")), "Pgs": put(d, "Pgs", os.path.join(subs_d, "pgs.mkv")),
         "Junk": put(os.path.join(d, "Jeden"), "Junk", os.path.join(clean_d, "junk.mkv")), "Cover": put(d, "Cover", os.path.join(clean_d, "picture.mkv")),
         "Roles": put(e, "Roles", os.path.join(roles_d, "roles.mkv")), "Roles2": put(e, "Roles2", os.path.join(roles_d, "roles.mkv"))}

    def tool(name, **q):
        return s.api(f"/api/bench/{name}?" + "&".join(f"{k}={quote(str(v))}" for k, v in q.items()))[1]

    def rows(name, **q):
        return {r["name"][:-4]: r for r in tool(name, limit=500, **q)["rows"]}

    def opts(which, **o):
        return s.api(f"/api/bench/{which}/opts", o)[1]["opts"]

    def check(name, **b):
        code = s.api(f"/api/bench/{name}/check", b)[0]
        return s.until(lambda q: not q["check"]["running"], 300) if code == 200 else code

    def send(name, wait=True, **b):
        r = s.api(f"/api/bench/{name}/queue", b)[1]
        if wait:
            s.idle()
        return [s.job(i) for i in r.get("jobs", [])], r
    ident = lambda name, n: rows(name, state="all")[n]["id"]                            # noqa: E731
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs"}})

        # --- A
        c.check("A1 nothing is known yet", tool("subs")["n"]["all"] == 0 and s.api("/api/bench")[1]["n"]["subs"] == 0)
        st = check("clean", place=os.path.join(d, "Jeden"))
        c.check("A2 only the chosen folder was read", [f["name"] for f in s.films(state="all")] == ["Junk.mkv"] and st["check"]["total"] == 1, [f["name"] for f in s.films(state="all")])
        check("clean", place=F["Dups"])
        c.check("A3 … and only the chosen film", {f["name"] for f in s.films(state="all")} == {"Junk.mkv", "Dups.mkv"} and set(rows("subs", place=F["Dups"], state="all")) == {"Dups"} and set(rows("subs", place=os.path.join(d, "Jeden"), state="all")) == {"Junk"})
        check("clean")
        c.check("A4 the whole library", tool("subs", state="all")["total"] == len(F) and set(rows("subs", place=e, state="all")) == {"Roles", "Roles2"})
        outside = [s.api(f"/api/bench/subs?place={quote(p)}")[0] for p in ("/etc", s.data, os.path.join(s.media, "..", "data"), s.sources)]
        c.check("A5 no place outside of the libraries", outside == [409] * 4 and s.api("/api/bench/nothing")[0] == 404 and s.api("/api/bench/clean/check", {"place": "/etc"})[0] == 409, outside)
        b = s.api(f"/api/browse?kind=place&path={quote(d)}")[1]
        c.check("A6 choosing: folders and films, no folder with sources", {x["name"] for x in b["files"]} == {"Dups.mkv", "Ass.mkv", "Pgs.mkv", "Cover.mkv"} and [x["name"] for x in b["dirs"]] == ["Jeden"] and all(
            not x["source"] for x in s.api("/api/browse?kind=place")[1]["dirs"]), b)
        os.remove(put(e, "Gone", os.path.join(clean_d, "clean.mkv")))
        put(e, "Gone", os.path.join(clean_d, "clean.mkv"))
        check("clean", place=e)
        os.remove(os.path.join(e, "Gone.mkv"))
        check("clean", place=e)
        c.check("A7 a film that is gone leaves the list, the others stay", "Gone" not in rows("clean", state="all") and tool("clean", state="all")["total"] == len(F))
        n = s.api("/api/bench")[1]["n"]
        c.check("A8 how many films every tool would change", n["subs"] >= 2 and n["clean"] >= 1 and n["roles"] >= 1 and n["files"] == 0 and n["dts"] == 0, n)

        # --- B
        c.check("B1 all subtitles at first", {"Dups", "Ass"} <= set(rows("subs")) and rows("subs")["Dups"]["found"]["subs"].keys() == {"ass", "twice"}, rows("subs").get("Dups"))
        o = opts("subs", ass=False, empty=False, nonsense=1, twice=True)
        got = rows("subs")
        c.check("B2 another choice, another list", o == {"ass": False, "fonts": True, "twice": True, "empty": False, "over": None} and "Ass" not in got and got["Dups"]["found"]["subs"].keys() == {"twice"}, (o, list(got)))
        before = sha(F["Dups"])
        (j,), _ = send("subs", films=[ident("subs", "Dups")], in_place=False)
        out = os.path.join(d, "Dups.opraveno.mkv")
        had, have = tracks(F["Dups"], "subtitles"), tracks(out, "subtitles") if os.path.exists(out) else []
        c.check("B3 what is there twice went away, the empty track nobody asked for stayed", j["outcome"] == "fixed" and j["tool"] == "subs" and j["said"] == "uložené dvakrát" and len(had) == 9 and len(have) == 6 and sha(F["Dups"]) == before,
                (j["outcome"], j["said"], len(had), [t["codec"] for t in have]))
        r = rows("subs", state="all")
        c.check("B4 the original says where its copy is, the copy is in the list at once", r["Dups"]["state"] == "done" and "Dups.opraveno.mkv" in r["Dups"]["why"] and "Dups.opraveno" in r and "Dups" not in rows("subs"), r["Dups"])
        opts("subs", ass=True, empty=True)
        c.check("B5 by its header the copy has nothing", "Dups.opraveno" not in rows("subs"))
        (j,), _ = send("subs", films=[ident("subs", "Dups.opraveno")], in_place=True)
        c.check("B6 … but the tool looks inside: a track with nothing but marks goes away", j["outcome"] == "fixed" and len(tracks(out, "subtitles")) == 5 and "prázdné" in j["result"]["more"][0]["text"], (j["outcome"], j["result"]["more"]))
        (j,), _ = send("subs", films=[ident("subs", "Roles")], in_place=True)
        h = rows("subs", state="all")["Roles"]
        c.check("B7 a film where the header says nothing can be sent as well", j["outcome"] == "nothing" and h["state"] == "ok", (j["outcome"], h["state"]))
        check("subs", place=F["Ass"])
        fonts = len(info(F["Ass"]).get("attachments", []))
        opts("subs", fonts=False)
        (j,), _ = send("subs", films=[ident("subs", "Ass")], in_place=True)
        left = rows("subs", state="all")["Ass"]
        c.check("B8 the font stays when it is wished, and what cannot be helped is not offered again", j["outcome"] == "fixed" and fonts == 1 and len(info(F["Ass"]).get("attachments", [])) == 1 and "Ass" not in rows("subs"), (j["outcome"], left["state"], left["found"]["subs"]))
        opts("subs", fonts=True)

        # --- C
        ino, was = os.stat(F["Junk"]).st_ino, info(F["Junk"])
        opts("clean", title=True, tags=False, attachments=False, defaults=False)
        row = rows("clean")["Junk"]
        c.check("C1 only the title is listed", row["found"]["clean"].keys() == {"title"} and "Cover" in rows("clean"), row["found"]["clean"])
        (j,), _ = send("clean", films=[row["id"]], in_place=True)
        now = info(F["Junk"])
        c.check("C2 only the title went, in the film itself", j["outcome"] == "fixed" and os.stat(F["Junk"]).st_ino == ino and not now["container"]["properties"].get("title") and len(now["attachments"]) == len(was["attachments"]) and
                now["global_tags"] == was["global_tags"], (j["outcome"], now["container"]["properties"].get("title"), len(now["attachments"])))
        c.check("C3 and the film is off the list", "Junk" not in rows("clean"))
        opts("clean", title=False, attachments=True, defaults=True)
        row = rows("clean")["Junk"]
        c.check("C4 other choices bring it back", row["found"]["clean"].get("attachments") == 2 and row["found"]["clean"]["defaults"] > 0 and "tags" not in row["found"]["clean"], row["found"]["clean"])
        (j,), _ = send("clean", films=[row["id"]], in_place=True)
        now = info(F["Junk"])
        c.check("C5 attachments and default flags, the tags stay", j["outcome"] == "fixed" and os.stat(F["Junk"]).st_ino == ino and not now.get("attachments") and now["global_tags"] and not any(t["default"] for t in tracks(F["Junk"])), (j, now.get("attachments")))
        texts = " ".join(x["text"] for x in j["result"]["more"])
        c.check("C6 the job says what it did", "přílohy" in texts and "výchozí stopy" in texts and j["said"] == "přílohy, výchozí stopy", (texts, j["said"]))
        h = sha(F["Cover"])
        (j,), _ = send("clean", films=[ident("clean", "Cover")], in_place=False)
        c.check("C7 a cover stored as video goes with the attachments", j["outcome"] == "fixed" and sha(F["Cover"]) == h and len(tracks(os.path.join(d, "Cover.opraveno.mkv"), "video")) == 1 and len(tracks(F["Cover"], "video")) == 2)
        opts("clean", title=True, tags=True, defaults=False)
        jobs, r = send("clean", place=os.path.join(d, "Jeden"), in_place=True)
        c.check("C8 everything that was found in a folder at once", [x["name"] for x in jobs] == ["Junk.mkv"] and jobs[0]["outcome"] == "fixed" and "Junk" not in rows("clean"), (jobs, r))

        # --- D
        c.check("D1 two tracks of one language: nobody has listened yet", tool("roles", place=e)["n"]["wait"] == 2, tool("roles", place=e)["n"])
        check("roles", place=F["Roles"], deep=True)
        r = rows("roles", place=e, state="all")
        role = {t["idx"]: (t["role"], t["on"]) for t in r["Roles"]["tracks"]}
        c.check("D2 listening to one film", r["Roles"]["heard"] and not r["Roles2"]["heard"] and sorted(x for x, on in role.values() if on) == ["ad", "ad", "commentary"], role)
        c.check("D3 only the sound was listened to, the subtitles were left alone", tool("roles", place=e)["n"]["wait"] == 1)
        opts("roles", do="mark")
        r = rows("roles", place=e)["Roles"]
        marks = {t["idx"]: t["role"] for t in r["tracks"] if t["on"]}
        c.check("D4 the labels that are wrong", r["state"] == "todo" and {"wrong"} <= set(marks.values()), marks)
        n, h = tracks(F["Roles"]), s.film("Roles.mkv")
        (j,), _ = send("roles", films=[r["id"]], in_place=True)
        now = tracks(F["Roles"])
        idx = [t["idx"] for t in r["tracks"]]
        ok = all(now[idx.index(i)]["comment"] == (k == "commentary") and now[idx.index(i)]["vi"] == (k == "ad") for i, k in marks.items())
        c.check("D5 the labels are right and no track went away", j["outcome"] == "fixed" and len(now) == len(n) and ok and "opravené označení" in " ".join(x["text"] for x in j["result"]["more"]), (j["outcome"], marks, now))
        r = rows("roles", place=e, state="all")["Roles"]
        c.check("D6 nobody has to listen again, nothing is wrong any more", r["heard"] and r["state"] != "todo", r)
        opts("roles", do="drop")
        r = rows("roles", place=e)["Roles"]
        drop = [t["idx"] for t in r["tracks"] if t["role"] == "commentary"]
        s.api("/api/bench/roles/queue", {"films": [r["id"]], "tracks": {str(r["id"]): idx}})
        c.check("D7 never all tracks", s.api("/api/bench/roles/queue", {"films": [r["id"]], "tracks": {str(r["id"]): idx}})[1]["skipped"] == {"all_audio": 1})
        (j,), _ = send("roles", films=[r["id"]], tracks={str(r["id"]): drop}, in_place=True)
        r = rows("roles", place=e, state="all")["Roles"]
        c.check("D8 only the chosen track went away, the rest is still known by its new number", j["outcome"] == "fixed" and len(tracks(F["Roles"])) == len(n) - len(drop) and [t["role"] for t in r["tracks"] if t["on"]] == ["ad", "ad"] and r["heard"] and r["state"] == "todo",
                (j["outcome"], r["tracks"]))

        # --- E
        opts("ac3", codec="eac3", rate="768k", rate2="192k", stereo=False, name="")
        c.check("E1 a bit rate that does not belong to the format is not taken", opts("ac3", codec="ac3", rate="1024k")["rate"] == "640k" and opts("ac3", codec="eac3", rate="1024k")["rate"] == "1024k")
        wide = put(e, "Wide", os.path.join(gap_d, "library.mkv"))
        check("ac3", place=wide)
        r = rows("ac3", place=e, state="all")["Wide"]
        c.check("E2 a language without AC-3 is chosen beforehand, any other track can be", r["state"] == "todo" and [(t["lang"], t["on"]) for t in r["tracks"]] == [("eng", False), ("cze", False), ("slo", False), ("ger", True)], r["tracks"])
        one = r["tracks"][2]
        opts("ac3", codec="eac3", rate="384k", rate2="192k", stereo=True, name="Pro televizi")
        h = sha(wide)
        (j,), _ = send("ac3", films=[r["id"]], tracks={str(r["id"]): [one["idx"]]}, in_place=False)
        out = os.path.join(e, "Wide.opraveno.mkv")
        was, now = tracks(wide), tracks(out)
        c.check("E2b a track chosen by hand, right behind its source", j["outcome"] == "fixed" and len(now) == len(was) + 1 and now[3]["codec"].startswith("E-AC-3") and now[3]["lang"] == one["lang"] and now[3]["name"] == "Pro televizi" and now[3]["channels"] == 2 and
                was[2]["channels"] == 6 and abs(rate(out, 3) - 192000) < 2000 and sha(wide) == h, (j["outcome"], now[2:5], rate(out, 3)))
        c.check("E3 … and the job says so", j["said"] == f"E-AC-3 192 kb/s, stereo, ze stop {one['idx']}" and [t["idx"] for t in j["found"]["ac3"]] == [one["idx"]], j["said"])
        opts("ac3", codec="ac3", rate="448k", stereo=False, name="")
        (j,), _ = send("ac3", films=[r["id"]], tracks={str(r["id"]): [one["idx"]]}, in_place=False)
        out2 = os.path.join(e, "Wide.opraveno-2.mkv")
        c.check("E4 the second result of the same film has a name of its own", j["outcome"] == "fixed" and os.path.exists(out2) and tracks(out2)[3]["name"] == "AC-3 5.1 448 kb/s", (j["out_path"], os.path.exists(out2) and tracks(out2)[3]))
        skipped = s.api("/api/bench/ac3/queue", {"films": [ident("ac3", "Roles")]})[1]
        c.check("E5 without a track there is nothing to do", skipped["added"] == 0 and skipped["skipped"] == {"nothing": 1}, skipped)

        # --- F
        ids = [str(t["id"]) for t in info(F["Pgs"])["tracks"] if "PGS" in t["codec"]]
        subprocess.run(["mkvmerge", "-q", "-o", F["Pgs"], "--subtitle-tracks", ",".join(ids), os.path.join(subs_d, "pgs.mkv")], check=False)     # the SRT of this film says it is forced
        check("forced", place=F["Pgs"])
        c.check("F1 picture subtitles nobody has read", tool("forced", place=F["Pgs"])["n"] == {"all": 1, "todo": 0, "wait": 1, "rest": 0}, tool("forced", place=F["Pgs"])["n"])
        check("forced", place=F["Pgs"], deep=True)
        r = rows("forced")
        c.check("F2 after the reading it is known", "Pgs" in r and r["Pgs"]["found"]["subs"]["forced"] == ["cze"] and not r["Pgs"]["heard"], r.get("Pgs"))
        opts("forced", langs=["ger"])
        c.check("F3 another language", "Pgs" not in rows("forced"))
        opts("forced", langs=[])
        n = tracks(F["Pgs"], "subtitles")
        (j,), _ = send("forced", films=[ident("forced", "Pgs")], in_place=True)
        now = tracks(F["Pgs"], "subtitles")
        c.check("F4 they have a track of their own", j["outcome"] == "fixed" and len(now) == len(n) + 1 and [t["lang"] for t in now if t["forced"] and "PGS" in t["codec"]] == ["cze"] and "cze" in " ".join(x["text"] for x in j["result"]["more"]), (j["outcome"], j["result"]["more"], now))
        c.check("F5 and the film is off the list", "Pgs" not in rows("forced") and rows("forced", state="all")["Pgs"]["state"] in ("done", "ok", "wait"))

        # --- G
        h = os.path.join(s.media, "Kontrola")
        os.makedirs(h)
        put(h, "Good", os.path.join(gap_d, "library.mkv"))
        for x in ("zeros", "short"):
            damaged(os.path.join(gap_d, "library.mkv"), os.path.join(h, x + ".mkv"), x)
        put(h, "NoPicture", os.path.join(clean_d, "no_video.mkv"))
        check("files", place=h)
        c.check("G1 nobody has checked them", tool("files", place=h, state="wait")["total"] == 4, tool("files", place=h, state="all")["n"])
        check("files", place=h, deep=True)
        r = rows("files", place=h, state="all")
        c.check("G2 a quick check sees the header and a file that was not copied to its end", r["Good"]["state"] in ("ok", "check") and r["NoPicture"]["state"] == "error" and "není obraz" in r["NoPicture"]["health"]["texts"][0]["text"] and r["zeros"]["state"] != "error" and
                r["short"]["state"] == "error" and "není celý" in r["short"]["health"]["texts"][0]["text"], {k: (x["state"], x["health"]) for k, x in r.items()})
        opts("files", how="read")
        c.check("G3 the deeper check has not been done yet", tool("files", place=h, state="all")["n"]["wait"] == 4, tool("files", place=h, state="all")["n"])
        before = {x: sha(os.path.join(h, x + ".mkv")) for x in r}
        check("files", place=h, deep=True)
        r = rows("files", place=h, state="all")
        said = {k: [x["text"] for x in v["health"]["texts"]] for k, v in r.items()}
        c.check("G4 missing places and a file that ends early", r["zeros"]["state"] == "error" and said["zeros"][0].startswith("chybí kus filmu") and r["short"]["state"] == "error" and said["short"][0].startswith("film končí v") and r["Good"]["state"] in ("ok", "check"), said)
        c.check("G5 nothing was written", before == {x: sha(os.path.join(h, x + ".mkv")) for x in r})
        c.check("G6 they are counted, and the log says which", tool("files", place=h, state="bad")["total"] == 3 and any("zeros" in x["msg"] and "Poškozený" in x["msg"] for x in s.api("/api/logs/history?days=1")[1]["rows"]))
        c.check("G7 a check is no job", s.api("/api/bench/files/queue", {"place": h})[0] == 400)
        damaged(os.path.join(gap_d, "library.mkv"), os.path.join(h, "zeros.mkv"), "none")
        check("files", place=h)
        c.check("G8 another file at the same place has to be checked anew", rows("files", place=h, state="all")["zeros"]["state"] == "wait")

        # --- H
        check("gap", place=h)
        r = rows("gap", place=h)
        c.check("H1 a sound that begins late", {"Good", "zeros"} <= set(r) and r["Good"]["found"]["gaps"], list(r))
        (j,), _ = send("gap", films=[r["Good"]["id"]], in_place=True)
        c.check("H2 … is repaired as from the library", j["outcome"] == "fixed" and j["fixes"] == ["gap"] and j["tool"] == "gap" and "Good" not in rows("gap", place=h), (j["outcome"], j["reason"]))
        r = rows("style", state="todo")
        c.check("H3 order and names by Settings", bool(r), list(rows("style", state="all")))
        if r:
            (j,), _ = send("style", films=[next(iter(r.values()))["id"]], in_place=True)
            c.check("H4 … applied", j["outcome"] == "fixed" and next(iter(r)) not in rows("style"), (j["outcome"], j["reason"]))
        if a.dts_sample:
            dts = ensure_dts_media(a.work, a.dts_sample)
            for x in ("pair_h264", "shifted"):
                p = os.path.join(dts, x + ".mkv")
                if os.path.exists(p):
                    put(h, x, p)
            check("dts", place=h)
            r = rows("dts", place=h)
            (j,), _ = send("dts", films=[r["pair_h264"]["id"]], in_place=False)
            c.check("H5 a spare core", j["outcome"] == "fixed" and j["size_after"] < j["size_before"], (j["outcome"], j["reason"]))
            if "shifted" in r:
                (j,), _ = send("dts", films=[r["shifted"]["id"]], in_place=False)
                k = s.api("/api/bench/dts/queue", {"films": [r["shifted"]["id"]]})[1]
                c.check("H6 a shifted core waits for a yes", j["outcome"] == "waiting" and k["skipped"] == {"confirm": 1} and rows("dts", place=h)["shifted"]["proposals"], (j["outcome"], k))
                (j,), _ = send("dts", films=[r["shifted"]["id"]], in_place=False, confirm=True)
                c.check("H7 … and goes with it", j["outcome"] == "fixed", (j["outcome"], j["reason"]))
        else:
            c.skip("H5 a spare core", "--dts-sample")
        s.api("/api/settings", {"values": {"intake": False}})
        opts("clean", title=True, tags=True, attachments=True, defaults=True)
        (j,), _ = send("clean", wait=False, films=[ident("clean", "Roles2")], in_place=False)
        again = s.api("/api/bench/clean/queue", {"films": [j["film_id"]]})[1]
        s.api(f"/api/jobs/{j['id']}", {"in_place": True, "fixes": []})
        k = s.job(j["id"])
        c.check("H8 a waiting job: no second one for the film, the place of the result can be changed", again["skipped"] == {"queued": 1} and k["in_place"] is True and k["fixes"] == ["clean"] and k["said"] == "název, tagy, přílohy, výchozí stopy", (again, k["said"]))
        s.api("/api/jobs/action", {"ids": [j["id"]], "action": "delete"})
        s.api("/api/settings", {"values": {"intake": True}})
        c.check("H9 nothing is left behind", not s.leftovers(), s.leftovers())

        # --- the choices and a check that was not finished live longer than the server
        s.api("/api/bench/files/check", {"place": h, "deep": True, "again": True})
        s.until(lambda q: q["check"]["running"] and q["check"]["phase"] == "read", 30, 0.02)
        s.stop()
        s.start()
        s.ready()
        c.check("I1 choices are kept", tool("files")["opts"] == {"how": "read"} and tool("ac3")["opts"]["rate"] == "448k")
        st = s.until(lambda q: q["check"]["finished"] and not q["check"]["running"], 120)
        shutil.copy(os.path.join(subs_d, "dups.mkv"), os.path.join(d, "Prohlížeč.mkv"))
        s.scan()
        c.check("I2 the check of the files went on by itself", st and st["check"]["deep"] == "files" and st["check"]["under"] == h and tool("files", place=h, state="wait")["total"] == 0, st and st["check"])
        pages(c, s, os.path.join(d, "Prohlížeč.mkv"), a.shots)
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
