"""t28 – the pages in a browser (0.36.0-dev.1). Needs Playwright with Chromium, otherwise it is skipped.

A  first start: the guide with a password, the sign-in page, F5 and Back
B  Knihovna: check, filters, search, film window, replacing asks twice
C  Fronta: stop in two clicks, back to the queue, pause, order by dragging, selection
D  Dokončené, Živé logy, Nastavení: every page, both languages
E  phone: every page fits, the bar at the bottom works
All the time: no error in the console, nothing from the internet, no missing text, the address stays clean."""
import json
import os
import re
import shutil

from webcheck import REPO, Checker, Server, args, ensure_dts_media, ensure_gap_media, long_film

PW = "correct horse battery"


def main():
    a = args(__doc__, lambda p: p.add_argument("--shots", help="folder for pictures of all pages"))
    c = Checker("t28_browser")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        c.skip("all", "Playwright is not installed")
        return c.done()
    gap, long = ensure_gap_media(a.work), long_film(a.work)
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
        if keys or re.search(r"\{\d\}|undefined|NaN|\[object", t) or wide > 0:
            bad.append(f"{name}: keys {keys}, wider by {wide}" + (", " + re.search(r".{0,40}(\{\d\}|undefined|NaN|\[object).{0,20}", t).group(0) if re.search(r"\{\d\}|undefined|NaN|\[object", t) else ""))
        if pg.evaluate("location.pathname + location.search + location.hash") != "/" and "login" not in name:
            bad.append(f"{name}: address {pg.url}")
        seen.append(name)
        if a.shots:
            os.makedirs(a.shots, exist_ok=True)
            pg.screenshot(path=os.path.join(a.shots, re.sub(r"\W+", "_", name) + ".png"))

    def ok(label, fn):
        try:
            return c.check(label, *(lambda r: r if isinstance(r, tuple) else (r,))(fn()))
        except Exception as e:
            return c.check(label, False, str(e)[:400])
    try:
        s.start()
        s.ready()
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
                q("[data-wizard-check]").wait_for()
                look(pg, "wizard 2")
                return held and s.api("/api/auth/status")[1]["enabled"]
            ok("A1 the guide: the sign-in is on and wants a password, which turns it on", guide)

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
            pg.wait_for_function("!TF.S.check.running", timeout=90000)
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
                q("[data-wait]", has_text="Long").locator(f'[aria-label="{T("mv_top")}"]').click()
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
                return once and j["status"] == "CANCELLED", (once, j["status"])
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
                for x in ("general", "look", "library", "folders", "tools", "security", "about"):
                    q(f'[data-set="{x}"]').first.click()
                    pg.wait_for_timeout(250)
                    look(pg, f"settings {x} {name}")
                return True
            ok("D3 settings, all pages", lambda: settings("cs"))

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
                for x in ("library", "queue", "done", "logs"):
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
                    x.wait_for_selector("[data-lib-cards], .hb-card")
                    n = 0
                    for t in ("library", "queue", "done", "logs", "settings"):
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
                    small = x.evaluate("[...document.querySelectorAll('[data-film-window] button')].filter(b => b.offsetHeight && b.offsetHeight < 30).map(b => b.ariaLabel || b.innerText)")
                    return n == 5 and not small, (n, small)
                ok(f"E1 phone {w} px: all pages by the bar at the bottom, the film window", phone)
                m.close()
            b.close()
        c.check(f"F1 {len(seen)} views without a missing text, an error, a request to the internet or a page wider than the screen", not bad, "\n     ".join(dict.fromkeys(bad)))
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
