"""t33 – the application for Windows: package, first start, folders, the end, and the exchange for a newer version (0.36.0-dev.2).

It runs on Linux too (the same supervisor and server, only without the icon next to the clock and without TrackForge.exe), so everything
except what belongs to Windows itself is tested on every push. --exe: TrackForge-Windows.zip that is to be tried instead of a new one
(the workflow does so on Windows, with TrackForge.exe).

A  package: what is in it, the manifest
B  first start: an environment of its own, the server answers, a second start only ends
C  folders: library and folder with dubs, names, twice, foreign paths; a repair in an added folder; only from this computer
G  quick work: a film or a folder anywhere on the computer, without adding it to the library; what was moved leaves the list
D  settings: another port, a restart, a port taken by another program; a crash of the server; the end
E  update: a newer version is found, checked, tried out and exchanged; a wrong checksum, a version that does not pass the trial and
   one that does not start: the old one goes on; an exchange that was interrupted or failed
F  its pages in a browser (only with Playwright)"""
import functools
import hashlib
import http.server
import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import zipfile
from urllib.parse import quote

from webcheck import REPO, Checker, Client, args, ensure_gap_media, long_film

WIN = os.name == "nt"


def build(tree, out, exe=False):
    subprocess.run([sys.executable, os.path.join(tree, "scripts", "windows_package.py"), "--out", out] + ([] if exe else ["--no-exe"]), check=True, capture_output=True, text=True)
    with open(os.path.join(out, "TrackForge-Windows.json"), encoding="utf-8") as fh:
        return json.load(fh)


def repack(src, out, version, change=None):
    """The package with another version, and with files changed by change(name, bytes)."""
    os.makedirs(out, exist_ok=True)
    zp = os.path.join(out, "TrackForge-Windows.zip")
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as b:
        old = a.read("TrackForge/app/VERSION").decode().strip()
        for i in a.infolist():
            data = a.read(i)
            if i.filename.endswith(("app/VERSION", "app/trackforge_core/__init__.py")):
                data = data.replace(old.encode(), version.encode())
            data = change(i.filename.split("TrackForge/app/")[-1], data) if change else data
            b.writestr(i, data)
    with open(zp, "rb") as fh:
        body = fh.read()
    m = {"version": version, "file": "TrackForge-Windows.zip", "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    with open(os.path.join(out, "TrackForge-Windows.json"), "w", encoding="utf-8") as fh:
        json.dump(m, fh)
    return m


class App:
    def __init__(self, work, package, feed):
        self.dir = os.path.join(work, "t33")
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        with zipfile.ZipFile(package) as z:
            z.extractall(self.dir)
        self.root, self.home = os.path.join(self.dir, "TrackForge"), os.path.join(self.dir, "home")
        self.env = {**os.environ, "TRACKFORGE_HOME": self.home, "TRACKFORGE_NO_WINDOW": "1", "TRACKFORGE_QUIET": "1", "TRACKFORGE_UPDATE_URL": feed, "TRACKFORGE_LANG": "en",
                    "TRACKFORGE_UPDATE_FIRST": "99999", "TRACKFORGE_UPDATE_IDLE": "3", "TRACKFORGE_TOOLS_DIR": os.environ.get("TRACKFORGE_TOOLS_DIR", "")}
        self.env.pop("PYTHONPATH", None)
        self.p = None

    def start(self, *more, wait=400):
        exe = os.path.join(self.root, "TrackForge.exe")
        cmd = [exe] if WIN and os.path.exists(exe) else [self.other_name(), os.path.join(self.root, "app", "windows", "run.pyw")]
        try:
            os.remove(os.path.join(self.home, "running.json"))
        except OSError:
            pass
        self.p = subprocess.Popen(cmd + list(more), env=self.env, cwd=self.dir)
        return self.wait(wait)

    def other_name(self):
        """The Python of this computer under another name (python -> python3.12): inside an environment it is called by its real one."""
        if WIN:
            return sys.executable
        real, link = os.path.realpath(sys._base_executable), os.path.join(self.dir, "python")
        if not os.path.lexists(link):
            os.symlink(real, link)
        return link

    def running(self):
        try:
            with open(os.path.join(self.home, "running.json"), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def wait(self, wait=120, other_than=None):
        """Until a server answers (not the one with this pid)."""
        end = time.time() + wait
        while time.time() < end:
            r = self.running()
            if r and r["pid"] != other_than:
                self.api = Client(f"http://127.0.0.1:{r['port']}")
                try:
                    if self.api("/api/health")[0] == 200:
                        return r
                except OSError:
                    pass
            time.sleep(0.3)
        return None

    def open_file(self, path):
        """What Explorer does: TrackForge.exe --open "path"."""
        exe = os.path.join(self.root, "TrackForge.exe")
        cmd = [exe] if WIN and os.path.exists(exe) else [sys.executable, os.path.join(self.root, "app", "windows", "run.pyw")]
        return subprocess.run(cmd + ["--open", path], env=self.env, timeout=60).returncode

    def opened(self, path, wait=15):
        end = time.time() + wait
        while time.time() < end:
            o = (self.api("/api/state")[1].get("desktop") or {}).get("opened")
            if o and o["path"] == path:
                return o
            time.sleep(0.2)
        return None

    def desk(self, path="", body=None):
        return self.api("/api/desktop" + path, body)

    def until(self, cond, wait=240):
        end = time.time() + wait
        while time.time() < end:
            try:
                u = self.desk()[1]["update"]
                if cond(u):
                    return u
            except (OSError, KeyError, TypeError):
                pass
            time.sleep(0.4)
        return None

    def log(self):
        try:
            with open(os.path.join(self.home, "data", "logs", "start.txt"), encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return ""

    def gone(self, wait=40):
        """The server has ended and nobody starts it again."""
        end, n = time.time() + wait, 0
        while time.time() < end:
            try:
                self.api("/api/health")
                n = 0
            except OSError:
                n += 1
                if n > 8:
                    return True
            time.sleep(0.4)
        return False


def soon(c, what, wait=15):
    """Windows may keep a file open for a moment after the work with it has ended (an antivirus program does), and it throws away an answer that came before the
    whole question was read. Then once more, and the test says for how long."""
    t0, kind = time.time(), ""
    while True:
        try:
            r = what()
        except OSError as e:
            kind = type(e).__name__
            if time.time() - t0 > wait:
                raise
            time.sleep(0.2)
        else:
            if kind:
                c.info(f"{kind}: it went only after {time.time() - t0:.1f} s")
            return r


def quick(c, s, gap):
    """A film is finished somewhere, something in it is still to be changed, and then it is moved: nothing of it belongs to the library."""
    away = os.path.join(s.dir, "Práce", "hotové")
    os.makedirs(os.path.join(away, "další"))
    film, other = os.path.join(away, "Rychlý.mkv"), os.path.join(away, "další", "Jiný.mkv")
    for p in (film, other):
        shutil.copy(os.path.join(gap, "library.mkv"), p)
    film, other, away = (os.path.realpath(p) for p in (film, other, away))
    all_ = lambda: s.api("/api/state")[1]["library"]["states"]["all"]                                     # noqa: E731
    page = lambda place="", state="all": s.api(f"/api/bench/gap?state={state}&place={quote(place)}")           # noqa: E731

    def idle(what="check", wait=120):
        end = time.time() + wait
        time.sleep(0.4)
        while time.time() < end:
            st = s.api("/api/state")[1]
            if what == "check" and not st["check"]["running"] or what == "jobs" and not st["jobs"]["RUNNING"] and not st["jobs"]["WAITING"]:
                return True
            time.sleep(0.2)
        return False
    n, closed = all_(), s.api("/api/bench/gap/check", {"place": film})[0]
    q = s.desk("/quick", {"path": film})
    b = s.api("/api/browse?kind=video&path=" + quote(away))[1]
    c.check("G1 a film somewhere on the computer: only after it was chosen, and only the films right in its folder", closed == 409 and q[0] == 200 and q[1]["path"] == film and len(s.desk()[1]["folders"]) == 1
            and [x["name"] for x in b["files"]] == ["Rychlý.mkv"] and b["dirs"] == [] and b["parent"] == "" and s.api("/api/bench/gap/check", {"place": other})[0] == 409
            and s.api("/api/browse?kind=video&path=" + quote(os.path.dirname(other)))[1]["path"] == "", (closed, q, b))
    c.check("G2 a path that is not there, a relative one", [s.desk("/quick", {"path": p})[0] for p in (film + "x", "Rychlý.mkv", "")] == [400] * 3)
    ok = s.api("/api/bench/gap/check", {"place": film})[0] == 200 and idle()
    one, lib = page(film)[1], page()[1]
    c.check("G3 it is read, but it does not belong to the library", ok and one["n"] == {"all": 1, "todo": 1, "wait": 0, "rest": 0} and all_() == n == lib["n"]["all"] and "Rychlý.mkv" not in [r["name"] for r in lib["rows"]]
            and "Rychlý.mkv" not in [r["name"] for r in s.api("/api/library?q=Rych")[1]["rows"]], (one["n"], all_(), n))
    s.api("/api/bench/gap/queue", {"place": film, "in_place": False})
    idle("jobs")
    c.check("G4 the result is a new file next to it, and that one is not in the library either", sorted(os.listdir(away)) == ["Rychlý.fixed.mkv", "Rychlý.mkv", "další"] and all_() == n, (os.listdir(away), all_(), n))
    soon(c, lambda: os.remove(os.path.join(away, "Rychlý.fixed.mkv")))
    before = os.stat(film).st_mtime_ns
    s.api("/api/bench/gap/check", {"place": film})
    idle()
    x = s.api("/api/bench/gap/queue", {"place": film, "in_place": True})
    idle("jobs")
    c.check("G5 or the file itself, when it is asked for", x[1].get("added") == 1 and sorted(os.listdir(away)) == ["Rychlý.mkv", "další"] and os.stat(film).st_mtime_ns != before, (x, os.listdir(away)))
    moved = os.path.join(os.path.realpath(s.dir), "Práce", "Rychlý.mkv")            # as the application writes it: on Windows never with both slashes
    soon(c, lambda: os.replace(film, moved))
    time.sleep(5.2)                                                  # the list is tidied at most once in five seconds
    s.api("/api/bench")
    time.sleep(1)
    gone = s.api("/api/bench/gap/check", {"place": film})
    c.check("G6 a film that was moved leaves the list by itself", page(film)[1]["n"]["all"] == 0 and gone[0] == 409 and gone[1].get("detail") == "film_gone", (page(film)[1]["n"], gone))
    s.desk("/quick", {"path": away})
    s.api("/api/bench/gap/check", {"place": away})
    idle()
    c.check("G7 a whole folder", [r["name"] for r in page(away)[1]["rows"]] == ["Jiný.mkv"] and all_() == n and len(s.desk()[1]["folders"]) == 1, page(away)[1]["n"])
    d = s.api("/api/dubs", {"good": moved, "dub": other})
    s.desk("/quick", {"path": moved})
    e = s.api("/api/dubs", {"good": moved, "dub": other, "hand": True})
    v = s.api(f"/api/dubs/{e[1].get('id')}")[1]
    c.check("G8 a dub from such files; with „by hand“ nothing is measured by itself", d[0] >= 400 and e[0] == 200 and v["opts"]["hand"] is True and not v["sync"], (d, e, v.get("opts")))
    s.api("/api/dubs/action", {"ids": [e[1].get("id")], "action": "delete"})
    f = s.desk("/folders", {"path": away})
    s.api("/api/library/check", {})
    idle()
    c.check("G9 added to the library later: now it is a part of it", f[0] == 200 and len(s.desk()[1]["folders"]) == 2 and all_() == n + 1 and page()[1]["n"]["all"] == n + 1, (f, all_(), n))
    s.desk("/folders/drop", {"path": f[1]["path"]})
    stub = os.path.join(s.dir, "stub", "tkinter")
    os.makedirs(stub)
    with open(os.path.join(stub, "__init__.py"), "w", encoding="utf-8") as fh:
        fh.write("class Tk:\n    def __getattr__(self, k):\n        return lambda *a, **b: None\n")
    with open(os.path.join(stub, "filedialog.py"), "w", encoding="utf-8") as fh:
        fh.write("def askopenfilename(**o):\n    return 'D:/Filmy/' + o['title'] + ' ' + '|'.join(o['filetypes'][0])\ndef askdirectory(**o):\n    return 'D:/' + o['title']\n")
    script = os.path.join(s.root, "app", "windows", "pick_folder.pyw")
    got = [subprocess.run([sys.executable, script, *a], capture_output=True, env={**os.environ, "PYTHONPATH": os.path.dirname(stub), "PYTHONUTF8": "1"}).stdout.decode("utf-8").replace("\\", "/")
           for a in (["Vyberte film", "Filmy (MKV)", "*.mkv *.mk3d"], ["Složka"])]
    c.check("G10 the window of Windows for a file and for a folder", got == ["D:/Filmy/Vyberte film Filmy (MKV)|*.mkv *.mk3d", "D:/Složka"], got)
    s.open_file(moved)
    w = s.opened(moved)
    bad, end, log = s.open_file(moved + "x"), time.time() + 15, []
    while time.time() < end and not any("Rychlý.mkvx" in x for x in log):
        time.sleep(0.2)
        log = [x["msg"] for x in s.api("/api/logs/history?days=1")[1]["rows"]]
    c.check("G11 a film from the menu of Explorer: the running application gets it, a file that is not there is only in the log", w and w["name"] == "Rychlý.mkv" and bad == 0 and s.opened(moved) and
            not os.path.exists(os.path.join(s.home, "open.json")) and any("Rychlý.mkvx" in x for x in log), (w, bad, log[-3:]))
    if WIN:
        import winreg

        def keys():
            out = []
            for k in (r"Software\Classes\SystemFileAssociations\.mkv\shell\TrackForge\command", r"Software\Classes\Directory\shell\TrackForge\command"):
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, k) as h:
                        out.append(winreg.QueryValueEx(h, "")[0])
                except OSError:
                    out.append("")
            return out
        on = s.desk("", {"values": {"explorer": True}})[1]["explorer"], keys()
        off = s.desk("", {"values": {"explorer": False}})[1]["explorer"], keys()
        c.check("G12 the item in the menu of Explorer, and away again", on[0] is True and all(x.endswith('TrackForge.exe" --open "%1"') for x in on[1]) and off == (False, ["", ""]), (on, off))
    return moved


def pages(c, s, port, shots, film):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return c.skip("F", "Playwright is not installed")
    import re
    with open(os.path.join(REPO, "web", "locales.js"), encoding="utf-8") as fh:
        raw = fh.read()
    keys, bad = set(json.loads(raw[raw.index("{"):raw.rindex("}") + 1])["en"]), []
    s.api("/api/settings", {"values": {"lang": "cs", "onboarding_done": True}})
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, w in (("pc", 1366), ("phone", 390)):
            pg = b.new_page(viewport={"width": w, "height": 860})
            pg.add_init_script("sessionStorage.setItem('tf-opened', Date.now() / 1000)")          # what was opened from Explorer before is not for this page
            pg.on("console", lambda m: bad.append(m.text[:200]) if m.type in ("error", "warning") else None)
            pg.on("pageerror", lambda e: bad.append(str(e)[:300]))

            def look(what):
                pg.wait_for_timeout(500)
                t = pg.evaluate("document.body.innerText")
                bad.extend(f"{what}: {k}" for k in set(re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", t)) if k in keys)
                if re.search(r"\{\d\}|undefined|NaN|\[object", t) or pg.evaluate("document.documentElement.scrollWidth - innerWidth") > 0:
                    bad.append(what)
                if shots:
                    os.makedirs(shots, exist_ok=True)
                    pg.screenshot(path=os.path.join(shots, f"desk_{name}_{what}.png"), full_page=True)
            pg.goto(f"http://127.0.0.1:{port}/#settings/folders")
            pg.wait_for_selector("[data-folders]")
            look("folders")
            pg.goto(f"http://127.0.0.1:{port}/#settings/app")
            pg.wait_for_selector("[data-desk]")
            look("app")
            pg.goto(f"http://127.0.0.1:{port}/#dubs")
            pg.locator("[data-add-film]").first.click()
            pg.wait_for_selector("[data-pick-more]")
            look("pick")
            # the page Tools: a file chosen in the window of Windows, which cannot open here
            pg.route("**/api/desktop/pick", lambda r: r.fulfill(json={"path": film}))
            pg.goto(f"http://127.0.0.1:{port}/#tools/clean")
            pg.wait_for_selector("[data-place-file]")
            look("tool")
            pg.locator("[data-place-file]").click()
            pg.wait_for_selector("[data-place-own]")
            pg.wait_for_function("document.querySelectorAll('[data-row][data-state=todo]').length === 1 && document.querySelectorAll('[data-row]').length === 1")
            look("tool_film")
            one = pg.locator("[data-place-own]").inner_text()
            if os.path.basename(film) not in one or pg.locator("[data-row]").count() != 1:
                bad.append(f"chosen: {one}")
            pg.locator("[data-place-own] button").click()
            pg.wait_for_selector("[data-place-own]", state="detached")
            # … and one that comes from Explorer while another page is open
            pg.goto(f"http://127.0.0.1:{port}/#settings/app")
            pg.wait_for_selector("[data-desk]")
            s.open_file(film)
            pg.wait_for_selector("[data-tools] [data-place-own]", timeout=20000)
            pg.wait_for_selector("[data-tool-card=clean] [data-tool-todo]")
            look("explorer")
            if os.path.basename(film) not in pg.locator("[data-place-own]").inner_text():
                bad.append("a film from Explorer")
            pg.close()
        b.close()
    c.check("F1 folders, the application, choosing files, a tool with one of them, a film from Explorer", not bad, bad)


def main():
    a = args(__doc__, lambda p: (p.add_argument("--package", help="TrackForge-Windows.zip to be tried"), p.add_argument("--shots", help="folder for pictures of the pages")))
    c = Checker("t33_desktop")
    gap = ensure_gap_media(a.work)
    dist = os.path.join(a.work, "t33_dist")
    shutil.rmtree(dist, ignore_errors=True)

    # --- A
    if a.package:
        zp = a.package
        with open(zp[:-4] + ".json", encoding="utf-8") as fh:
            m = json.load(fh)
    else:
        m = build(REPO, os.path.join(dist, "now"))
        zp = os.path.join(dist, "now", "TrackForge-Windows.zip")
    with zipfile.ZipFile(zp) as z:
        names = {n[len("TrackForge/"):] for n in z.namelist()}
        body = {n: z.read("TrackForge/" + n) for n in ("app/VERSION", "README.txt", "app/windows/Install_Python.bat")}
    with open(zp, "rb") as fh:
        c.check("A1 the manifest fits the package", m["sha256"] == hashlib.sha256(fh.read()).hexdigest() and m["version"] == body["app/VERSION"].decode().strip() and m["size"] == os.path.getsize(zp), m)
    tracked = subprocess.run(["git", "ls-files", "trackforge_core", "trackforge_web", "windows"], cwd=REPO, capture_output=True, text=True).stdout.split()
    miss = [n for n in tracked if "app/" + n not in names and not n.endswith(".c")]
    c.check("A2 the whole program and nothing else", not miss and {"README.txt", "Uninstall_TrackForge.bat", "LICENSE", "app/web/vendor/vue.js", "app/web/index.html", "app/requirements-web.txt"} <= names
            and not [n for n in names if "test" in n.lower() or "__pycache__" in n or "legacy" in n], (miss, len(names)))
    c.check("A3 scripts of Windows have CRLF", b"\r\n" in body["README.txt"] and body["app/windows/Install_Python.bat"].count(b"\n") == body["app/windows/Install_Python.bat"].count(b"\r\n"))

    feed = os.path.join(dist, "feed")
    os.makedirs(feed)
    quiet = type("H", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *x: None})
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=feed))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    s = App(a.work, zp, f"http://127.0.0.1:{web.server_port}/TrackForge-Windows.json")
    try:
        # --- B
        t0 = time.time()
        r = s.start()
        c.check(f"B1 the first start prepares its libraries and answers ({time.time() - t0:.0f} s)", bool(r), s.log()[-1500:])
        if not r:
            return c.done()
        envs = [n for n in os.listdir(s.home) if n.startswith("env-")]
        st = s.api("/api/state")[1]
        c.check("B2 an environment of its own, the pages, the state of the application", len(envs) == 1 and s.api("/", raw=True)[0] == 200 and st["desktop"]["real_port"] == r["port"] and st["version"] == m["version"],
                (envs, st.get("desktop")))
        first = r["pid"]
        q = subprocess.run([sys.executable, os.path.join(s.root, "app", "windows", "run.pyw")], env=s.env, timeout=60)
        c.check("B3 a second start only shows the running one and ends", q.returncode == 0 and s.running()["pid"] == first)
        c.check("B4 it answers only to this computer", s.desk()[1]["lan"] is False and (WIN or f"127.0.0.1:{r['port']}" in subprocess.run(["sh", "-c", "ss -ltn 2>/dev/null || cat /dev/null"], capture_output=True, text=True).stdout or not shutil.which("ss")))

        foreign = [soon(c, lambda: s.api("/api/desktop/folders", {"path": s.dir}, headers={"Host": f"evil.example:{r['port']}", **more})) for more in ({"Sec-Fetch-Site": "same-origin"}, {})]
        seen = [s.api("/api/state", headers={"Host": h})[1]["desktop"]["here"] for h in (f"localhost:{r['port']}", f"127.0.0.1:{r['port']}", "evil.example")]
        c.check("B5 a page from the internet whose name leads to this computer connects no folder of the disk", [(x[0], x[1].get("detail")) for x in foreign] == [(403, "unknown_name"), (403, "only_here")] and s.desk()[1]["folders"] == []
                and seen == [True, True, False], (foreign, seen))

        # --- C
        lib, src = os.path.join(s.dir, "disk", "Filmy"), os.path.join(s.dir, "stahování", "Filmy")
        for d in (os.path.join(lib, "A"), src):
            os.makedirs(d)
        shutil.copy(os.path.join(gap, "library.mkv"), os.path.join(lib, "A", "Pozdní.mkv"))
        shutil.copy(os.path.join(gap, "good.mkv"), os.path.join(src, "dub.mkv"))
        c.check("C1 no folder in the beginning", s.api("/api/browse")[1]["dirs"] == [] and s.desk()[1]["folders"] == [])
        x, y = s.desk("/folders", {"path": lib}), s.desk("/folders", {"path": src, "source": True})
        c.check("C2 a library and a folder with dubs", x[0] == 200 and x[1]["name"] == "Filmy" and y[1]["name"] == "Filmy (2)", (x, y))
        c.check("C3 twice, inside another one, not there, relative", [s.desk("/folders", {"path": p})[0] for p in (lib, os.path.join(lib, "A"), os.path.join(lib, "no"), "Filmy")] == [400] * 4)
        b = s.api("/api/browse?kind=video&path=" + __import__("urllib.parse").parse.quote(os.path.join(lib, "A")))[1]
        up = s.api("/api/browse?kind=video&path=" + __import__("urllib.parse").parse.quote(lib))[1]
        out = s.api("/api/browse?kind=out")[1]
        c.check("C4 choosing: a way up only to the folder, results only into libraries", b["shown"] == "Filmy/A" and b["parent"] == os.path.realpath(lib) and up["parent"] == "" and [d["name"] for d in out["dirs"]] == ["Filmy"]
                and len(b["files"]) == 1, (b, up, out))
        c.check("C5 nothing outside", s.api("/api/browse?path=" + __import__("urllib.parse").parse.quote(s.home))[1]["path"] == "")
        end = time.time() + 240
        while time.time() < end and not s.api("/api/state")[1]["tools"]["ready"]:
            time.sleep(0.5)
        s.api("/api/settings", {"values": {"watch": ["gap", "dts"]}})
        s.api("/api/library/check", {})
        time.sleep(1)
        while time.time() < end and s.api("/api/state")[1]["check"]["running"]:
            time.sleep(0.3)
        f = s.api("/api/library")[1]["rows"]
        c.check("C6 only the library is checked", [(q["name"], q["folder"], q["dir"], q["state"]) for q in f] == [("Pozdní.mkv", "Filmy", "Filmy/A", "fix")], [(q["name"], q["folder"], q["dir"], q["state"]) for q in f])
        s.api("/api/library/queue", {"films": [q["id"] for q in f], "in_place": False})
        while time.time() < end and s.api("/api/state")[1]["jobs"]["COMPLETED"] < 1 and not s.api("/api/state")[1]["jobs"]["ERROR"]:
            time.sleep(0.4)
        made = [n for n in os.listdir(os.path.join(lib, "A"))]
        c.check("C7 a repair in an added folder", sorted(made) == ["Pozdní.fixed.mkv", "Pozdní.mkv"], (made, s.api("/api/queue")[1]))
        shutil.copy(long_film(a.work, 12), os.path.join(lib, "Dlouhý.mkv"))
        s.api("/api/library/check", {})
        time.sleep(1)
        while time.time() < end and s.api("/api/state")[1]["check"]["running"]:
            time.sleep(0.3)
        s.api("/api/library/queue", {"films": [q["id"] for q in s.api("/api/library")[1]["rows"] if q["name"] == "Dlouhý.mkv"], "in_place": False})
        run = []
        while time.time() < end and not run:
            run = [j for j in s.api("/api/queue")[1]["jobs"] if j["status"] == "RUNNING" and j.get("progress", 0) > 1]
            time.sleep(0.05)
        now = lambda: [j["progress"] for j in s.api("/api/queue")[1]["jobs"] if j["status"] == "RUNNING"]                  # noqa: E731
        ok = bool(run) and s.api("/api/jobs/action", {"ids": [run[0]["id"]], "action": "freeze"})[1].get("changed") == 1
        time.sleep(0.6)
        one = now()
        time.sleep(2)
        two = now()
        if run:
            s.api("/api/jobs/action", {"ids": [run[0]["id"]], "action": "unfreeze"})
        while time.time() < end and s.api("/api/state")[1]["jobs"]["RUNNING"]:
            time.sleep(0.2)
        c.check("C7b a paused job stands still with its tools and then goes on", ok and one == two and len(one) == 1 and os.path.exists(os.path.join(lib, "Dlouhý.fixed.mkv")), (run, one, two))
        d = s.api("/api/dubs", {"good": os.path.join(lib, "A", "Pozdní.mkv"), "dub": os.path.join(src, "dub.mkv")})
        c.check("C8 a dub from the other folder", d[0] == 200 and bool(d[1].get("id")), d)
        s.desk("/folders/drop", {"path": y[1]["path"]})
        z = s.api("/api/dubs", {"good": os.path.join(lib, "A", "Pozdní.mkv"), "dub": os.path.join(src, "dub.mkv")})
        c.check("C9 a folder that was removed is closed again, its files stay", z[0] >= 400 and os.path.exists(os.path.join(src, "dub.mkv")) and len(s.desk()[1]["folders"]) == 1, z)

        # --- G
        film = quick(c, s, gap)

        # --- D
        with socket.socket() as k:
            k.bind(("127.0.0.1", 0))
            free = k.getsockname()[1]
        v = s.desk("", {"values": {"port": free}})[1]
        pid = s.running()["pid"]
        s.desk("/do", {"action": "restart"})
        r = s.wait(other_than=pid)
        c.check("D1 another port after a restart, the folders stay", v["restart"] is True and r and r["port"] == free and len(s.desk()[1]["folders"]) == 1, (v, r))
        c.check("D2 a wrong port is refused", s.desk("", {"values": {"port": 80}})[0] == 400)
        pid = r["pid"]
        os.kill(pid, signal.SIGTERM if WIN else signal.SIGKILL)
        r = s.wait(other_than=pid)
        c.check("D3 after a crash it is started again", bool(r), s.log()[-800:])
        s.desk("/do", {"action": "quit"})
        c.check("D4 the end is an end", s.gone() and (WIN or s.p.wait(20) == 0), s.log()[-500:])
        other = socket.socket()
        if not WIN:
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(("127.0.0.1", free))
        other.listen()
        r = s.start("--background")
        other.close()
        c.check("D5 a port taken by another program: the next one", r and r["port"] == free + 1 and "no window" not in s.log()[-300:], r)

        # --- F
        pages(c, s, r["port"], a.shots, film)

        # --- E
        c.check("E1 nothing newer: nothing happens", s.desk("/do", {"action": "check"})[0] == 200 and bool(s.until(lambda u: u["checked"] or u["error"])))
        nm = repack(zp, feed, "0.99.0-dev.1")
        with open(os.path.join(feed, "TrackForge-Windows.json"), "w", encoding="utf-8") as fh:
            json.dump({**nm, "sha256": "0" * 64}, fh)
        s.desk("/do", {"action": "check"})
        u = s.until(lambda u: u["error"] and not u["state"])
        c.check("E2 a package that does not fit its checksum is thrown away", u and "sha256" in u["error"] and not os.path.exists(os.path.join(s.root, "app.new")), u)
        repack(zp, feed, "0.99.0-dev.1", lambda n, b: b + b"\nraise RuntimeError('broken')\n" if n == "trackforge_web/app.py" else b)
        s.desk("/do", {"action": "check"})
        time.sleep(1)
        u = s.until(lambda u: u["error"] and not u["state"] and "sha256" not in u["error"])
        c.check("E3 a version that does not pass its trial is thrown away", u and "selftest" in u["error"] and not os.path.exists(os.path.join(s.root, "app.new")), u)
        repack(zp, feed, "0.99.0-dev.2")
        s.desk("", {"values": {"auto_update": False}})
        s.desk("/do", {"action": "check"})
        u = s.until(lambda u: u["state"] == "ready")
        c.check("E4 a good one is ready and waits", u and u["version"] == "0.99.0-dev.2" and s.api("/api/health")[1]["version"] == m["version"], u)
        pid = s.running()["pid"]
        s.desk("/do", {"action": "install"})
        r = s.wait(other_than=pid)
        u = s.until(lambda u: bool(u["last"]))
        c.check("E5 exchanged: the new version, the same folders and films", r and s.api("/api/health")[1]["version"] == "0.99.0-dev.2" and u and u["last"]["ok"] and len(s.desk()[1]["folders"]) == 1
                and s.api("/api/state")[1]["library"]["states"]["all"] >= 1, (r, u, s.log()[-800:]))
        kept = os.listdir(os.path.join(s.home, "data", "backup"))
        c.check("E5b the database was copied before the other version opened it", len(kept) == 1 and kept[0].startswith(f"trackforge-{m['version']}-"), kept)
        # passes the trial, but the server itself ends at once
        repack(zp, feed, "0.99.0-dev.3", lambda n, b: b.replace(b"def main():\n", b"def main():\n    raise SystemExit(7)\n", 1) if n == "trackforge_web/desktop.py" else b)
        s.desk("", {"values": {"auto_update": True}})
        pid = s.running()["pid"]
        s.desk("/do", {"action": "check"})
        r = s.wait(300, other_than=pid)                 # by itself: nobody looks at the pages and nothing is running
        u = s.until(lambda u: u["last"] and u["last"]["to"] == "0.99.0-dev.3")
        c.check("E6 a version that does not start: the previous one is back, by itself", r and s.api("/api/health")[1]["version"] == "0.99.0-dev.2" and u and not u["last"]["ok"] and "0.99.0-dev.2" in s.api("/api/logs")[1]["rows"][-1]["msg"] + str(s.api("/api/logs")[1]),
                (u, s.log()[-900:]))
        s.desk("", {"values": {"auto_update": False}})
        s.desk("/do", {"action": "check"})
        u = s.until(lambda u: u["state"] == "ready")
        c.check("E7 pressed by the user it is tried again, alone it would wait a day", bool(u), (s.until(lambda u: True, 5), s.log()[-600:]))
        s.desk("/do", {"action": "quit"})
        s.gone()
        left = sorted(n for n in os.listdir(s.root) if n.startswith("app"))
        c.check("E8 one environment, no rubbish", len([n for n in os.listdir(s.home) if n.startswith("env-")]) == 1 and "app.bad" not in left and "app" in left, left)

        # the exchange was interrupted: 0.99.0-dev.3, which does not start, is already in its place
        app, old, new = (os.path.join(s.root, n) for n in ("app", "app.old", "app.new"))
        shutil.rmtree(old, ignore_errors=True)
        soon(c, lambda: os.rename(app, old))
        soon(c, lambda: os.rename(new, app))
        with open(os.path.join(s.home, "trial.json"), "w", encoding="utf-8") as fh:
            json.dump({"from": "0.99.0-dev.2", "to": "0.99.0-dev.3"}, fh)
        r = s.start("--background")
        c.check("E9 switched off while a new version was starting for the first time: the previous one still comes back", r and s.api("/api/health")[1]["version"] == "0.99.0-dev.2"
                and not os.path.exists(os.path.join(s.home, "trial.json")) and not os.path.exists(old), (r, os.listdir(s.root), s.log()[-700:]))
        s.desk("/do", {"action": "quit"})
        s.gone()
        # app.old is a file nobody removes: the program cannot be moved there
        shutil.copytree(app, new)
        with open(os.path.join(new, "VERSION"), "w", encoding="utf-8") as fh:
            fh.write("0.99.0-dev.4")
        with open(os.path.join(new, "ready.json"), "w", encoding="utf-8") as fh:
            json.dump({"version": "0.99.0-dev.4"}, fh)
        with open(old, "w", encoding="utf-8") as fh:
            fh.write("x")
        r = s.start("--background")
        u = s.until(lambda u: u["last"] and u["last"]["to"] == "0.99.0-dev.4")
        c.check("E10 an exchange that fails: the old version runs on and the new one is not tried over and over", r and s.api("/api/health")[1]["version"] == "0.99.0-dev.2" and u and not u["last"]["ok"]
                and not os.path.exists(new), (r, u, os.listdir(s.root)))
        s.desk("/do", {"action": "quit"})
        s.gone()
        soon(c, lambda: os.remove(old))
        spec = importlib.util.spec_from_file_location("tfenv_app", os.path.join(app, "windows", "tfenv.py"))
        env = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(env)
        n = "README.txt"
        with open(os.path.join(app, "windows", "root", n), "rb") as fh:
            right = fh.read()
        with open(os.path.join(s.root, n), "wb") as fh:
            fh.write(b"old")
        os.makedirs(os.path.join(s.root, n + ".new", "x"))
        env.root_files()
        held = open(os.path.join(s.root, n), "rb").read() == b"old"
        shutil.rmtree(os.path.join(s.root, n + ".new"))
        env.root_files()
        c.check("E11 a file next to the program that cannot be written does not disappear", held and open(os.path.join(s.root, n), "rb").read() == right, held)
    finally:
        try:
            s.desk("/do", {"action": "quit"})
        except (OSError, AttributeError):
            pass
        web.shutdown()
        time.sleep(1)
        if s.p and s.p.poll() is None:
            s.p.terminate()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
