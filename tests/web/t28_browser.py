"""t28 – the pages in a browser (0.36.0). Needs Playwright with Chromium, otherwise it is skipped.

A  first start: the guide with a password, languages, the first check; the sign-in page
B  Knihovna: check, filters, search, film window, replacing asks twice
C  Fronta: stop in two clicks, back to the queue, pause, order by dragging, selection
D  Dokončené, Živé logy, Nastavení: every page, both languages
E  Dabing: choosing two files, tracks, the graph, listening, setting by hand, the queue; a series; findings of every kind in Knihovna
F  phone: every page fits, the bar at the bottom works
All the time: no error in the console, nothing from the internet, no missing text, the address stays clean."""
import json
import os
import re
import shutil

from webcheck import REPO, Checker, Server, args, ensure_clean_media, ensure_dts_media, ensure_dub_media, ensure_gap_media, long_film

PW = "correct horse battery"


def main():
    a = args(__doc__, lambda p: (p.add_argument("--shots", help="folder for pictures of all pages"), p.add_argument("--parts", default="", help="only these letters, e.g. AE (A always)")))
    c = Checker("t28_browser")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        c.skip("all", "Playwright is not installed")
        return c.done()
    gap, long, dub, junk = ensure_gap_media(a.work), long_film(a.work), ensure_dub_media(a.work), ensure_clean_media(a.work)
    with open(os.path.join(REPO, "web", "locales.js"), encoding="utf-8") as fh:
        raw = fh.read()
    texts = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    s = Server(a.work, "t28")
    films = os.path.join(s.media, "Filmy")
    for d in (films, os.path.join(s.media, "Seriály")):
        os.makedirs(d)
    shutil.copy(long, os.path.join(films, "Long film (1999).mkv"))
    for n in ("Alpha (2001)", "Beta (2002)", "Gamma (2003)"):
        shutil.copy(os.path.join(gap, "library.mkv"), os.path.join(films, n + ".mkv"))
    for n in ("S01E01", "S01E02"):
        shutil.copy(os.path.join(gap, "good.mkv"), os.path.join(s.media, "Seriály", n + ".mkv"))
    with open(os.path.join(films, "Broken.mkv"), "wb") as fh:
        fh.write(os.urandom(100000))
    if a.dts_sample and os.path.exists(a.dts_sample):
        shutil.copy(os.path.join(ensure_dts_media(a.work, a.dts_sample), "shifted_hd.mkv"), os.path.join(films, "Shifted (2010).mkv"))
    bad, seen = [], []

    def watch(pg, name):
        pg.on("console", lambda m: bad.append(f"{name} console: {m.text[:200]}") if m.type in ("error", "warning") and "401" not in m.text and "429" not in m.text else None)
        pg.on("pageerror", lambda e: bad.append(f"{name} error: {str(e)[:300]}"))
        pg.on("request", lambda r: bad.append(f"{name} internet: {r.url[:120]}") if not r.url.startswith((s.base, "data:", "blob:")) else None)
        pg.on("response", lambda r: bad.append(f"{name} {r.status}: {r.url[len(s.base):]}") if r.status >= 400 and r.status not in (401, 429) else None)

    def look(pg, name):
        """Texts of the page as it is now: no missing key, no unfilled place; the page is not wider than the screen."""
        pg.wait_for_timeout(350)
        t = pg.evaluate("document.body.innerText + ' ' + [...document.querySelectorAll('[aria-label],[title],[placeholder],[data-tip]')].map(e => [e.ariaLabel, e.title, e.placeholder, e.dataset.tip].join(' ')).join(' ')")
        keys = [w for w in set(re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", t)) if w in texts["en"]]
        wide = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
        # something cut off at the edge although the page itself does not scroll sideways
        cut = pg.evaluate("""() => [...document.querySelectorAll('button, input, select, a')].filter(e => { const r = e.getBoundingClientRect();
            if (!r.width || !r.height || r.right <= innerWidth + 1) return false;
            for (let p = e.parentElement; p; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowX) && p.clientWidth < p.scrollWidth) return false;
            return true; }).map(e => e.innerText || e.ariaLabel || e.className).slice(0, 5)""")
        if cut:
            bad.append(f"{name}: cut off {cut}")
        if keys or re.search(r"\{\d\}|undefined|NaN|\[object", t) or wide > 0:
            bad.append(f"{name}: keys {keys}, wider by {wide}" + (", " + re.search(r".{0,40}(\{\d\}|undefined|NaN|\[object).{0,20}", t).group(0) if re.search(r"\{\d\}|undefined|NaN|\[object", t) else ""))
        if pg.evaluate("location.pathname + location.search + location.hash") != "/" and "login" not in name:
            bad.append(f"{name}: address {pg.url}")
        seen.append(name)
        if a.shots:
            os.makedirs(a.shots, exist_ok=True)
            pg.screenshot(path=os.path.join(a.shots, re.sub(r"\W+", "_", name) + ".png"))

    def ok(label, fn):
        if a.parts and label[0] not in a.parts + "A":
            return True
        try:
            return c.check(label, *(lambda r: r if isinstance(r, tuple) else (r,))(fn()))
        except Exception as e:
            return c.check(label, False, str(e)[:400])
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"watch": ["gap", "dts"]}})             # the other findings come in E
        with sync_playwright() as p:
            b = p.chromium.launch()
            pc = b.new_context(viewport={"width": 1440, "height": 900}, locale="cs-CZ")
            pg = pc.new_page()
            pg.set_default_timeout(15000)
            watch(pg, "pc")
            q = pg.locator
            T = lambda k, *x: pg.evaluate("([k, x]) => TF.t(k, ...x)", [k, list(x)])                      # noqa: E731
            lab = lambda k, root="": q(f'{root} [aria-label="{T(k)}"]').first                              # noqa: E731
            tab = lambda n: (q(f'[data-tab="{n}"]').first.click(), pg.wait_for_timeout(300))               # noqa: E731
            pill = lambda n: q(f'[data-pill="{n}"]').first.click()                                         # noqa: E731

            # --- A
            pg.goto(s.base)

            def guide():
                q("[data-wizard]").wait_for()
                look(pg, "wizard 1")
                for w, h in ((1366, 640), (390, 760)):           # a small notebook, a phone
                    pg.set_viewport_size({"width": w, "height": h})
                    pg.wait_for_timeout(250)
                    r = pg.evaluate("""() => { const a = document.querySelector('[data-wizard-pw]').getBoundingClientRect(), f = document.querySelector('[data-wizard] .hb-modal-foot').getBoundingClientRect();
                        return [Math.round(a.top), Math.round(a.bottom), Math.round(f.top)]; }""")
                    seen_pw.append(r)
                    if w == 390:
                        look(pg, "wizard phone")
                pg.set_viewport_size({"width": 1440, "height": 900})
                pg.keyboard.press("Escape")                      # it comes only once: Escape does not close it
                pg.wait_for_timeout(200)
                q("[data-wizard-next]").click()
                pg.wait_for_timeout(300)
                held = q("[data-wizard-pw]").count() == 1        # without a password it does not go on
                q("text=Čeština").click()
                pg.wait_for_timeout(300)
                q("[data-wizard-pw]").fill(PW)
                q("[data-wizard-pw2]").fill(PW + "x")
                q("[data-wizard-next]").click()
                pg.wait_for_timeout(500)
                held = held and not s.api("/api/auth/status")[1]["enabled"]
                q("[data-wizard-pw2]").fill(PW)
                look(pg, "wizard 1 cs")
                q("[data-wizard-next]").click()
                q("[data-wizard-langs]").wait_for()
                look(pg, "wizard 2")
                q("[data-wizard-next]").click()
                q("[data-wizard-check]").wait_for()
                look(pg, "wizard 3")
                return held and s.api("/api/auth/status")[1]["enabled"]
            seen_pw = []
            ok("A1 the guide: the sign-in is on and wants a password, which turns it on", guide)
            ok("A1b the field for the password is seen at once on a small notebook", lambda: (seen_pw[0][0] > 0 and seen_pw[0][1] <= seen_pw[0][2], seen_pw))

            def stranger():
                ctx = b.new_context(viewport={"width": 1440, "height": 900})
                x = ctx.new_page()
                watch(x, "login")
                x.goto(s.base + "/#settings/security")
                x.wait_for_selector("#pw")
                look(x, "login")
                x.fill("#pw", "wrong")
                x.click("#btn")
                x.wait_for_function("document.getElementById('err').textContent.length > 3")
                wrong = x.inner_text("#err")
                x.fill("#pw", PW)
                x.click("#btn")
                x.wait_for_selector("[data-tab]")
                x.wait_for_timeout(400)
                r = "login" not in x.url and wrong
                ctx.close()
                return bool(r), wrong
            ok("A2 another browser gets the sign-in page, a wrong and the right password", stranger)
            s.api.jar.clear()
            s.api("/api/auth/login", {"password": PW, "remember": True})
            q("[data-wizard-check]").click()
            pg.wait_for_timeout(500)
            pg.wait_for_function("!TF.S.check.running && (TF.S.library.states || {}).all", timeout=90000)
            pg.wait_for_timeout(900)

            # --- B
            look(pg, "library")
            ok("B1 after the check the films to be repaired are shown", lambda: (q("[data-lib-table] tbody tr").count() == (5 if a.dts_sample else 4), q("[data-lib-table] tbody tr").count()))

            def filters():
                n = {}
                for x in ("all", "check", "ok", "error", "fix"):
                    pill(x)
                    pg.wait_for_timeout(450)
                    n[x] = q("[data-lib-table] tbody tr").count()
                    look(pg, "library " + x)
                return n["all"] == len(s.films()) and n["ok"] == 2 and n["error"] == 1 and n["check"] == 0, n
            ok("B2 filters", filters)

            def search():
                q("[data-lib-search]").click()
                q("[data-lib-q]").fill("beta")
                pg.wait_for_timeout(800)
                one = q("[data-lib-table] tbody tr").count()
                q("[data-lib-q]").fill("")
                pg.wait_for_timeout(800)
                return one == 1 and q("[data-lib-table] tbody tr").count() >= 4
            ok("B3 search", search)

            def film():
                q("[data-lib-table] tbody tr", has_text="Alpha").locator("button", has_text="Alpha").click()
                q("[data-film-window]").wait_for()
                look(pg, "film")
                pg.keyboard.press("Escape")
                pg.wait_for_timeout(300)
                closed = q("[data-film-window]").count() == 0
                q("[data-lib-table] tbody tr", has_text="Alpha").locator("button", has_text="Alpha").click()
                q("[data-film-window]").wait_for()
                pg.go_back()
                pg.wait_for_timeout(400)
                return closed and q("[data-film-window]").count() == 0 and pg.evaluate("TF.S.tab") == "library"
            ok("B4 the film window closes by Esc and by Back", film)

            def broken():
                pill("error")
                pg.wait_for_timeout(450)
                q("[data-lib-table] tbody tr", has_text="Broken").locator("button", has_text="Broken").click()
                q("[data-film-error]").wait_for()
                look(pg, "film broken")
                r = q("[data-film-again]").count() == 1 and q("[data-film-error] details").count() == 1 and not q("[data-film-error] details").evaluate("e => e.open")
                pg.keyboard.press("Escape")
                pill("fix")
                pg.wait_for_timeout(450)
                return r
            ok("B4b a damaged file: what to do, the words of the program only when asked for", broken)

            def overwrite():
                q("[data-lib-table] tbody tr", has_text="Alpha").locator("input").check()
                pg.wait_for_timeout(200)
                look(pg, "library selected")
                q("[data-overwrite]").click()
                q("[data-send]").click()
                pg.wait_for_timeout(400)
                asked = s.state()["jobs"]["WAITING"] + s.state()["jobs"]["RUNNING"] + s.state()["jobs"]["COMPLETED"] == 0
                look(pg, "library overwrite asks")
                q("[data-send]").click()
                pg.wait_for_timeout(700)
                jobs = s.jobs() + s.api("/api/done")[1]["rows"]
                return asked and len(jobs) == 1 and jobs[0]["in_place"] is True, (asked, jobs)
            ok("B5 replacing a film asks for a second click", overwrite)
            s.idle()
            s.api("/api/settings", {"values": {"intake": False}})

            # --- C
            def send():
                for n in ("Long", "Beta", "Gamma"):
                    q("[data-lib-table] tbody tr", has_text=n).locator("button.hb-sq-pri, button.hb-btn-sq").first.click()
                    pg.wait_for_timeout(350)
                tab("queue")
                pg.wait_for_timeout(500)
                look(pg, "queue waiting")
                return [j["name"][:4] for j in s.jobs()] == ["Long", "Beta", "Gamm"], [j["name"] for j in s.jobs()]
            ok("C1 films into the queue one by one", send)

            def drag():
                g = q("[data-wait] .hb-grip")
                x, y = g.nth(2).bounding_box(), g.nth(0).bounding_box()
                pg.mouse.move(x["x"] + 8, x["y"] + 8)
                pg.mouse.down()
                for k in range(1, 13):
                    pg.mouse.move(x["x"] + 8, x["y"] + (y["y"] - x["y"] - 30) * k / 12)
                    pg.wait_for_timeout(25)
                pg.mouse.up()
                pg.wait_for_timeout(900)
                srv, web = [j["name"][:4] for j in s.jobs()], pg.evaluate("[...document.querySelectorAll('[data-wait]')].map(e => +e.dataset.job)")
                return srv == ["Gamm", "Long", "Beta"] and web == [j["id"] for j in s.jobs()], (srv, web)
            ok("C2 dragging changes the order, the page and the server agree", drag)

            def stop():
                q("[data-wait]", has_text="Long").locator("[data-place-btn]").click()
                q("[data-place]").wait_for()
                look(pg, "queue place")
                pg.keyboard.press("Escape")
                pg.wait_for_timeout(150)
                gone = q("[data-place]").count() == 0
                was = pg.viewport_size
                pg.set_viewport_size({"width": 390, "height": 844})
                pg.wait_for_timeout(300)
                q("[data-wait]", has_text="Long").locator("[data-place-btn]").click()
                q('[data-place-to="down"]').wait_for()      # nothing is dragged on a phone: one step up or down is in the menu
                pg.wait_for_timeout(300)
                look(pg, "queue place phone")
                pg.keyboard.press("Escape")
                pg.set_viewport_size(was)
                pg.wait_for_timeout(300)
                q("[data-wait]", has_text="Long").locator("[data-place-btn]").click()
                q('[data-place-to="top"]').click()
                q("[data-intake]").first.click()
                q("[data-run]", has_text="Long").wait_for(timeout=20000)
                pg.wait_for_timeout(1500)
                look(pg, "queue running")
                lab("act_freeze", "[data-run]").click()
                q(f"[data-run] >> text={T('act_go_on')}").wait_for()
                look(pg, "queue paused")
                q(f"[data-run] >> text={T('act_go_on')}").click()
                pg.wait_for_timeout(600)
                lab("act_stop", "[data-run]").click()
                pg.wait_for_timeout(300)
                once = s.state()["jobs"]["RUNNING"] == 1
                lab("act_stop", "[data-run]").click()
                pg.wait_for_timeout(1500)
                j = next(j for j in s.jobs() if j["name"].startswith("Long"))
                return once and gone and j["status"] == "CANCELLED", (once, gone, j["status"])
            ok("C3 pause, go on, stop in two clicks", stop)

            def again():
                pg.wait_for_function("TF.S.jobs.WAITING === 0 && TF.S.jobs.RUNNING === 0", timeout=60000)
                pg.wait_for_timeout(600)
                look(pg, "queue stopped")
                lab("act_requeue", "[data-job]").click()
                pg.wait_for_function("TF.S.jobs.RUNNING === 1", timeout=15000)
                q("[data-run] button.truncate").first.click()
                q("[data-job-window]").wait_for()
                look(pg, "job running")
                pg.keyboard.press("Escape")
                pg.wait_for_function("TF.S.jobs.RUNNING === 0", timeout=120000)
                pg.wait_for_timeout(700)
                look(pg, "queue empty")
                return s.state()["jobs"]["COMPLETED"] == 4, s.state()["jobs"]
            ok("C4 back to the queue, it is finished", again)

            def decide():
                tab("library")
                pill("fix")
                pg.wait_for_timeout(500)
                row = q("[data-lib-table] tbody tr", has_text="Shifted")
                row.locator("button.hb-sq-pri, button.hb-btn-sq").first.click()
                pg.wait_for_function("TF.S.jobs.COMPLETED === 5", timeout=60000)
                pill("check")
                pg.wait_for_timeout(900)
                look(pg, "library decide")
                waits = row.count() == 1
                row.locator("button", has_text="Shifted").click()
                q("[data-film-leave]").wait_for()
                look(pg, "film decide")
                q("[data-film-send]").click()               # asks, as every step that cannot be taken back
                pg.wait_for_timeout(400)
                waits = waits and s.state()["jobs"]["COMPLETED"] == 5 and s.idle(1)
                q("[data-film-send]").click()
                pg.wait_for_function("TF.S.jobs.COMPLETED === 6", timeout=60000)
                pg.wait_for_timeout(500)
                pg.keyboard.press("Escape")
                r = s.api("/api/done")[1]["rows"]
                return bool(waits) and [j["outcome"] for j in r[:2]] == ["fixed", "waiting"], [j["outcome"] for j in r]
            if a.dts_sample and os.path.exists(a.dts_sample):
                ok("C5 a shifted core waits for a decision, the film window removes it", decide)

            # --- D
            def done():
                tab("done")
                pg.wait_for_timeout(500)
                look(pg, "done")
                q("[data-job] button.truncate").first.click()
                q("[data-job-window]").wait_for()
                look(pg, "job done")
                res = q("[data-job-result]").count() > 0
                pg.keyboard.press("Escape")
                pg.wait_for_timeout(300)
                n = s.state()["jobs"]["COMPLETED"]
                lab("act_hist_delete", "[data-job]").click()
                pg.wait_for_timeout(300)
                same = s.state()["jobs"]["COMPLETED"] == n
                lab("act_hist_delete", "[data-job]").click()
                pg.wait_for_timeout(700)
                return res and same and s.state()["jobs"]["COMPLETED"] == n - 1
            ok("D1 finished jobs: details, deleting in two clicks", done)

            def logs():
                tab("logs")
                pg.wait_for_timeout(700)
                look(pg, "logs")
                txt = q("[data-log]").inner_text()
                return "Long film (1999).mkv" in txt and "Beta" in txt, txt[-300:]
            ok("D2 the log knows about the jobs", logs)

            def settings(name):
                tab("settings")
                for x in ("general", "look", "dubs", "library", "folders", "tools", "security", "about"):
                    q(f'[data-set="{x}"]').first.click()
                    pg.wait_for_timeout(250)
                    look(pg, f"settings {x} {name}")
                return True
            ok("D3 settings, all pages", lambda: settings("cs"))

            def themes():
                tab("settings")
                q('[data-set="look"]').first.click()
                bg = {}
                now = "getComputedStyle(document.body).backgroundColor"
                for x in ("light", "oled", "graphite", "contrast", "dark"):
                    q(f'[data-theme-pick="{x}"]').click()
                    pg.wait_for_timeout(500)
                    bg[x] = pg.evaluate(now)
                    for where in (("done", "dubs", "library", "settings") if a.shots else ("settings",)):
                        tab(where)
                        look(pg, f"{where} theme {x}")
                    q('[data-set="look"]').first.click()
                q('[data-theme-pick="light"]').click()
                pg.wait_for_timeout(400)
                q("[data-theme-own] button").first.click()
                q('[data-theme-pick="oled"]').click()
                pg.reload()
                q("[data-themes]").wait_for()
                pg.wait_for_timeout(500)
                own = pg.evaluate("document.documentElement.dataset.theme"), s.state()["settings"]["theme"]
                ctx = b.new_context()
                x = ctx.new_page()
                x.goto(s.base + "/login")
                login = x.evaluate("document.documentElement.dataset.theme"), x.evaluate(now)
                ctx.close()
                q("[data-theme-own] button").first.click()
                pg.wait_for_timeout(300)
                back = pg.evaluate("document.documentElement.dataset.theme")
                q('[data-theme-pick="dark"]').click()
                pg.wait_for_timeout(400)
                return len(set(bg.values())) >= 4 and own == ("oled", "light") and login[0] == "light" and min(map(int, re.findall(r"\d+", login[1]))) > 200 and back == "light", (bg, own, login, back)
            ok("D3a themes: every page, only for this browser, the sign-in page", themes)

            def extended():
                q('[data-set="general"]').first.click()
                for k in ("set_adv", "set_help"):
                    if T(k) != k:
                        q(f"text={T(k)}").first.click()
                        pg.wait_for_timeout(250)
                return settings("cs all") and pg.evaluate("TF.S.settings.advanced") is True and pg.evaluate("TF.S.settings.help_open") is True, pg.evaluate("[TF.S.settings.advanced, TF.S.settings.help_open]")
            ok("D4 extended options and detailed help", extended)

            def english():
                q('[data-set="general"]').first.click()
                q("text=English").first.click()
                pg.wait_for_timeout(600)
                settings("en")
                for x in ("dubs", "library", "queue", "done", "logs"):
                    tab(x)
                    pg.wait_for_timeout(400)
                    look(pg, x + " en")
                left = re.findall(r"[ěščřžýáíéúůďťň]", re.sub(r"Čeština|Seriály", "", q("body").inner_text())) if pg.evaluate("TF.S.tab") != "logs" else []
                return pg.evaluate("document.documentElement.lang") == "en" and not left, left
            ok("D5 English", english)

            def reload():
                tab("done")
                pg.reload()
                q("[data-tab]").first.wait_for()
                pg.wait_for_timeout(600)
                stay = pg.evaluate("TF.S.tab")
                pg.goto(s.base + "/#queue")
                pg.wait_for_timeout(600)
                return stay == "done" and pg.evaluate("TF.S.tab") == "queue" and pg.evaluate("location.hash") == "", stay
            ok("D6 F5 stays on the page, a link with # opens its page and the address is clean again", reload)

            def outage():
                s.stop()
                pg.wait_for_timeout(5000)
                look(pg, "server away")
                gone = pg.evaluate("TF.S.offline")
                s.start()
                pg.wait_for_function("!TF.S.offline", timeout=20000)
                return gone is True, gone
            before = len(bad)
            ok("D7 the page says that the server does not answer and goes on when it is back", outage)
            bad[before:] = [x for x in bad[before:] if "ERR_CONNECTION_REFUSED" not in x]

            # --- E
            s.api("/api/settings", {"values": {"lang": "cs", "advanced": False, "help_open": False, "intake": True}})
            good, sources = os.path.join(films, "Dobrý film (2001)"), os.path.join(s.sources, "Stažené")
            show, theirs = os.path.join(s.media, "Seriály", "Show"), os.path.join(sources, "Show.CZ")
            for folder, name, src in ((good, "Dobrý film (2001).mkv", os.path.join(dub, "g_same.mkv")), (sources, "Dobry.film.CZ.mkv", os.path.join(dub, "d_offset.mkv")),
                                      (show, "Show S01E01.mkv", os.path.join(dub, "g_same.mkv")), (show, "Show S01E02.mkv", os.path.join(dub, "g_same.mkv")),
                                      (theirs, "show.s01e01.cz.mkv", os.path.join(dub, "d_ok.mkv")), (theirs, "show.s01e02.cz.mkv", os.path.join(dub, "d_cut.mkv")), (theirs, "show.s01e09.cz.mkv", os.path.join(dub, "d_ok.mkv")),
                                      (films, "Junk (2005).mkv", os.path.join(junk, "junk.mkv")), (films, "Tracks (2006).mkv", os.path.join(junk, "junk_ass.mkv"))):
                os.makedirs(folder, exist_ok=True)
                shutil.copy(src, os.path.join(folder, name))
            pg.reload()
            q("[data-tab]").first.wait_for()

            def choose(side, *way):
                for w in way:
                    q(f"[data-pick={side}] button.hb-menu-item", has_text=w).first.click()
                    pg.wait_for_timeout(350)

            def add():
                tab("dubs")
                q("[data-dubs-empty]").wait_for()
                look(pg, "dubs empty")
                q("[data-add-film]").first.click()
                choose("good", "Filmy", "Dobrý film", "Dobrý film")
                off = q("[data-dub-add-yes]").is_disabled()
                choose("dub", "Stažené", "Dobry.film.CZ")
                look(pg, "dub add")
                q("[data-dub-add-yes]").click()
                q("[data-dub]").wait_for()
                look(pg, "dubs measuring")
                pg.wait_for_function("[...document.querySelectorAll('[data-dub]')].every(e => e.dataset.state === 'ready')", timeout=120000)
                look(pg, "dubs ready")
                f = s.api("/api/dubs")[1]["films"]
                return not off and len(f) == 1 and f[0]["state"] == "ready" and any(x["src"] for x in f[0]["audio"]), f
            ok("E1 two files chosen in the window, measured by itself, ready", add)

            def tracks():
                q("[data-row-open]").first.click()
                q("[data-dub-page]").wait_for()
                pg.wait_for_timeout(600)
                look(pg, "dub page")
                rows = q("[data-plan=audio] [data-key]").count()
                name = q("[data-plan=audio] [data-key]").nth(0).locator("input.hb-field").first
                name.fill("Můj název")
                q("[data-plan=audio] [data-key]").nth(1).locator("input[type=checkbox]").click()
                pg.wait_for_timeout(1500)
                d = s.dub(1)
                a = [e for e in d["plan"] if e["kind"] == "audio"]
                g = q("[data-plan=audio] .hb-grip")
                x, y = g.nth(rows - 1).bounding_box(), g.nth(0).bounding_box()
                pg.mouse.move(x["x"] + 5, x["y"] + 8)
                pg.mouse.down()
                for k in range(1, 13):
                    pg.mouse.move(x["x"] + 5, x["y"] + (y["y"] - x["y"] - 25) * k / 12)
                    pg.wait_for_timeout(25)
                pg.mouse.up()
                pg.wait_for_timeout(1200)
                b = [e["key"] for e in s.dub(1)["plan"] if e["kind"] == "audio"]
                web = pg.evaluate("[...document.querySelectorAll('[data-plan=audio] [data-key]')].map(e => e.dataset.key)")
                q("[data-plan=audio] [data-key]").nth(1 if rows > 1 else 0).wait_for()
                flip = a[1]["include"]
                q(f'[data-key="{a[1]["key"]}"] input[type=checkbox]').click()
                pg.wait_for_timeout(1300)
                back = next(e for e in s.dub(1)["plan"] if e["key"] == a[1]["key"])["include"]
                return a[0]["name"] == "Můj název" and b == web and b[0] == a[-1]["key"] and back is not flip, (a[0]["name"], b, web, flip, back)
            ok("E2 tracks: a name, a tick, the order by dragging", tracks)

            def graph():
                q("[data-fit] svg circle").first.wait_for(timeout=60000)          # another choice of tracks measures again
                one = q("[data-fit]").first
                n = one.locator("svg[role=img] circle, svg[role=img] path").count()
                one.locator("button.hb-link").click()
                pg.wait_for_timeout(200)
                look(pg, "dub table")
                return n >= 8 and one.locator("tbody tr").count() == n, n
            ok("E3 the graph of the places and their table", graph)

            def hear():
                q("[data-play]").click()
                q("[data-listen] img").wait_for(timeout=30000)
                pg.wait_for_timeout(1200)
                a = q("[data-listen] img").get_attribute("src")
                pg.wait_for_timeout(900)
                moves = q("[data-listen] img").get_attribute("src") != a
                look(pg, "dub listening")
                q("[data-play]").click()
                return moves
            ok("E4 a sample with moving pictures", hear)

            def by_hand():
                was = s.dub(1)["sync"]["delay_ms"]
                q("[data-manual-open]").click()
                pg.wait_for_function("document.querySelectorAll('[data-manual] img').length === 2", timeout=30000)
                look(pg, "dub by hand")
                q("[data-man-delay]").fill(str(was + 5))
                q("[data-man-save]").click()
                pg.wait_for_timeout(900)
                d = s.dub(1)
                kept = d["sync"]["delay_ms"] == was + 5 and d["why_code"] == "manual"
                q("[data-man-verify]").click()
                q("[data-fit]").first.wait_for(timeout=60000)
                pg.wait_for_timeout(1800)
                look(pg, "dub by hand verified")
                d = s.dub(1)
                return kept and d["state"] == "ready" and d["sync"]["delay_ms"] == was + 5, (kept, d["state"], d["sync"])
            ok("E5 a delay by hand, saved and measured", by_hand)

            def made():
                q("[data-dub-queue]").click()
                q("[data-dubs]").wait_for()
                s.idle()
                pg.wait_for_timeout(1500)
                look(pg, "dubs done")
                tab("done")
                pg.wait_for_timeout(600)
                look(pg, "done dub")
                q("[data-job] button.truncate").first.click()
                q("[data-job-window]").wait_for()
                look(pg, "job dub")
                pg.keyboard.press("Escape")
                f = s.api("/api/dubs")[1]["films"][0]
                return f["state"] == "done" and os.path.exists(os.path.join(good, f["out"])) or os.path.exists(f.get("out_path", "")), f
            ok("E6 into the queue, finished, in the list and among the finished", made)

            def series():
                tab("dubs")
                q("[data-add-series]").first.click()
                pg.wait_for_timeout(500)
                choose("good", "Seriály", "Show")
                choose("dub", "Stažené", "Show.CZ")
                look(pg, "dub add series")
                q("[data-dub-add-yes]").click()
                q('[data-group] .hb-dev').first.wait_for()
                s.measured()
                pg.wait_for_timeout(1800)
                look(pg, "dubs series")
                f = [x for x in s.api("/api/dubs")[1]["films"] if x["group"]]
                q(f'[data-dub="{f[0]["id"]}"] [data-row-open]').click()
                q("[data-to-series]").wait_for()
                look(pg, "dub episode")
                q("[data-to-series]").click()
                pg.wait_for_timeout(500)
                pg.go_back()
                q("[data-dubs]").wait_for()
                return len(f) == 2 and f[0]["state"] == "ready" and pg.evaluate("TF.S.tab") == "dubs", [(x["name"], x["state"], x["why"]) for x in f]
            ok("E7 a series: episodes paired, one spare file, Back returns to the list", series)

            def doubtful():
                f = next(x for x in s.api("/api/dubs")[1]["films"] if x["group"] and x["state"] == "check")
                pg.evaluate(f"TF.go('dubs', '{f['id']}')")
                q("[data-dub-look]").wait_for()
                pg.wait_for_timeout(300)
                look(pg, "dub doubtful")
                top, n = q("[data-dub-look]").bounding_box()["y"], q("[data-look-hear]").count()
                same = q("[data-dub-look]").inner_text().startswith(s.dub(f["id"])["sync"]["text"][:60])
                q("[data-look-hand]").click()
                q("[data-manual]").wait_for()
                pg.wait_for_timeout(1200)
                at = q("[data-sync]").bounding_box()["y"]
                tab("dubs")
                return top < 500 and n == 1 and same and -5 < at < 400, (top, n, same, at)
            ok("E7a a dub that is not certain: the reason and the ways on are at the top of its page", doubtful)

            def windows():
                out = []
                for btn, win in (("[data-add-film]", "[data-dub-add]"), ("[data-find-open]", "[data-find]")):
                    for way in ("Escape", "Back"):
                        q(btn).first.click()
                        q(win).wait_for()
                        pg.wait_for_timeout(200)
                        pg.keyboard.press("Escape") if way == "Escape" else pg.go_back()
                        pg.wait_for_timeout(350)
                        out.append((q(win).count(), pg.evaluate("[TF.S.tab, TF.S.sub, (history.state || {}).layer || 0]")))
                q("[data-add-film]").first.click()
                q("[data-dub-add]").wait_for()
                pg.evaluate("location.hash = '#queue'")          # a link to another page while a window is open
                pg.wait_for_timeout(400)
                out.append((q("[data-dub-add]").count(), ["dubs", "", 0] if pg.evaluate("TF.S.tab + location.hash") == "queue" else pg.evaluate("TF.S.tab")))
                # a window closed by its button leaves no step behind: Back goes to the page before
                tab("library")
                tab("dubs")
                q("[data-add-film]").first.click()
                q("[data-dub-add]").wait_for()
                lab("close", "[data-dub-add]").click()
                pg.wait_for_timeout(400)
                pg.go_back()
                pg.wait_for_timeout(400)
                last = pg.evaluate("TF.S.tab")
                tab("dubs")
                return all(n == 0 and where == ["dubs", "", 0] for n, where in out) and last == "library", (out, last)
            ok("E7b windows of a page close with Escape and with Back", windows)

            def kinds():
                s.api("/api/settings", {"values": {"watch": ["gap", "dts", "ac3", "roles", "subs", "clean", "style"]}})
                s.scan()
                tab("library")
                pill("all")
                pg.wait_for_timeout(700)
                look(pg, "library kinds")
                n = q("[data-kinds] [data-kind]").count()
                q('[data-kinds] [data-kind="roles"]').click()
                pg.wait_for_timeout(600)
                few = q("[data-lib-table] tbody tr").count()
                q('[data-kinds] [data-kind="roles"]').click()
                pg.wait_for_timeout(600)
                q("[data-lib-table] tbody tr", has_text="Tracks").locator("input").check()
                q("[data-lib-table] tbody tr", has_text="Junk").locator("input").check()
                pg.wait_for_timeout(300)
                look(pg, "library dock kinds")
                fixes = q("[data-dock-fixes] button").count()
                q("[data-send]").click()
                pg.wait_for_timeout(500)
                s.idle()
                pg.wait_for_timeout(900)
                done = [j for j in s.api("/api/done")[1]["rows"] if j["name"] in ("Tracks (2006).mkv", "Junk (2005).mkv")]
                return n >= 5 and few >= 1 and fixes >= 3 and len(done) == 2 and all(j["outcome"] == "fixed" for j in done), (n, few, fixes, [(j["name"], j["outcome"], j["fixes"]) for j in done])
            ok("E8 findings of every kind, two films repaired at once", kinds)

            def by_track():
                look(pg, "library after kinds")
                q("[data-lib-table] tbody tr", has_text="Tracks").first.locator("button", has_text="Tracks").click()
                q("[data-film-window]").wait_for()
                look(pg, "film tracks")
                q("[data-film-edit]").click()
                q("[data-dub-page]").wait_for()
                pg.wait_for_function("document.querySelectorAll('[data-plan] [data-key]').length >= 1", timeout=30000)
                look(pg, "dub without a dub")
                return q("[data-sync]").count() == 0 and q("[data-tracks]").count() == 1
            ok("E9 the tracks of a film from Knihovna on the same page as a dub", by_track)
            s.api("/api/settings", {"values": {"watch": ["gap", "dts"]}})

            # --- F
            pc.storage_state(path=os.path.join(s.dir, "state.json"))
            s.api("/api/settings", {"values": {"lang": "cs", "advanced": False, "help_open": False}})
            s.scan(again=True)
            for w in (360, 412):
                m = b.new_context(viewport={"width": w, "height": 800}, is_mobile=True, has_touch=True, device_scale_factor=2, storage_state=os.path.join(s.dir, "state.json"))
                x = m.new_page()
                x.set_default_timeout(15000)
                watch(x, f"phone {w}")

                def phone():
                    x.goto(s.base)
                    x.wait_for_selector("[data-dub]")
                    n = 0
                    for t in ("dubs", "tools", "library", "queue", "done", "logs", "settings"):
                        if t in ("done", "logs", "settings"):                 # four pages are in the bar, the others under „more“
                            x.locator("[data-mmore]").tap()
                        x.locator(f'[data-mtab="{t}"]').first.tap()
                        x.wait_for_timeout(600)
                        look(x, f"phone {w} {t}")
                        n += x.evaluate("TF.S.tab") == t
                    x.locator('[data-mtab="library"]').first.tap()
                    x.locator('[data-pill="all"]').first.tap()
                    x.wait_for_timeout(700)
                    x.locator("[data-lib-cards] button.break-words, [data-lib-cards] button.text-left").first.tap()
                    x.wait_for_selector("[data-film-window]")
                    look(x, f"phone {w} film")
                    small = x.evaluate("[...document.querySelectorAll('[data-film-window] button')].filter(b => b.offsetHeight && b.offsetHeight < 30 && !b.matches('.hb-link, .hb-sw')).map(b => b.ariaLabel || b.innerText)")
                    return n == 7 and not small, (n, small)
                ok(f"F1 phone {w} px: all pages by the bar at the bottom, the film window", phone)

                def phone_dub():
                    x.go_back()
                    x.locator('[data-mtab="dubs"]').first.tap()
                    x.locator("[data-row-open]").first.tap()
                    x.wait_for_selector("[data-dub-page]")
                    x.wait_for_timeout(900)
                    look(x, f"phone {w} dub")
                    if x.locator("[data-manual-open]").count():
                        x.locator("[data-manual-open]").tap()
                        x.wait_for_timeout(1500)
                        look(x, f"phone {w} by hand")
                    x.locator('[data-mtab="dubs"]').first.tap()
                    x.wait_for_selector("[data-dub]")
                    x.locator("[data-add-film]").first.tap()
                    x.wait_for_selector("[data-pick=good]")
                    x.wait_for_timeout(600)
                    look(x, f"phone {w} add")
                    fits = x.evaluate("(() => { const r = document.querySelector('[data-dub-add]').getBoundingClientRect(); return r.right <= innerWidth + 1; })()")
                    return fits
                ok(f"F2 phone {w} px: a film with a dub, choosing files", phone_dub)

                def menu():
                    x.go_back()
                    x.wait_for_selector("[data-dub-add]", state="detached")
                    x.locator("[data-mmore]").tap()
                    x.wait_for_selector("[data-more]")
                    x.evaluate("TF.go('library')")                # another way to a page than the menu itself
                    x.wait_for_timeout(300)
                    return x.locator("[data-more]").count() == 0
                ok(f"F3 phone {w} px: the menu with the other pages does not stay open", menu)
                m.close()
            b.close()
        c.check(f"G1 {len(seen)} views without a missing text, an error, a request to the internet or a page wider than the screen", not bad, "\n     ".join(dict.fromkeys(bad)))
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
