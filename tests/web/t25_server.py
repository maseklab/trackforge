"""t25 – the server of the web application (0.36.0-dev.1): sign-in, foreign pages, connected folders, settings.

A  without a password: everything works, pages of other websites are refused
B  with a password: nothing without signing in, wrong passwords wait, devices, a forgotten password
C  the same steps in HB Cluster give the same answers (--hbc: folder with HB Cluster, otherwise skipped)
D  folders: only films in connected folders, no links out, folders of a NAS are skipped, a folder that vanished
E  settings and a disk that does not answer
F  a library with thousands of films; films right in the folder of the library"""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import quote

from webcheck import REPO, Checker, Client, Server, args, ensure_gap_media, free_port

HBC_SECURITY = "e1f51722a0ac6f3a290de03c0a1e36fb4a1ec16f36b46f836a742741ffff2372"     # security.py of HB Cluster 2.20.0-dev.16
PW = "correct horse battery"


def sign_in_steps(base):
    """What a user can do with the sign-in, as (step, status, what the answer says). The same for TrackForge and HB Cluster."""
    a, b, foreign = Client(base), Client(base), Client(base, {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"})
    out = []

    def step(name, r, *keys):
        d = r[1] if isinstance(r[1], dict) else {}
        out.append((name, r[0], {k: d.get(k) for k in ("detail", "retry_after", "enabled", "authorized", "session", *keys) if k in d}))
    step("status, no password", a("/api/auth/status"))
    step("page, no password", a("/"))
    step("sign in when it is off", a("/api/auth/login", {"password": "x"}))
    step("foreign website, no password", foreign("/api/v2/security/enable", {"password": PW}))
    step("short password", a("/api/v2/security/enable", {"password": "short"}))
    step("turn on", a("/api/v2/security/enable", {"password": PW, "remember": True}))
    out.append(("cookie for a year", 0, {"year": any(c.expires and c.expires - time.time() > 300 * 86400 for c in a.jar), "one": len(list(a.jar))}))
    step("turn on again", a("/api/v2/security/enable", {"password": PW}))
    step("status, who turned it on", a("/api/auth/status"))
    step("status, stranger", b("/api/auth/status"))
    r = b("/")
    out.append(("page, stranger", r[0], {"to": r[2].get("Location")}))
    step("API, stranger", b("/api/v2/security/devices"))
    step("numbers for dashboards", b("/api/stats"))
    step("change the network, stranger", b("/api/v2/security/network", {"home_bypass": True}))
    for n in range(4):
        step(f"wrong password {n + 1}", b("/api/auth/login", {"password": "wrong"}))
    step("wrong password 5", b("/api/auth/login", {"password": "wrong"}))
    step("right password while waiting", b("/api/auth/login", {"password": PW}))
    step("devices", a("/api/v2/security/devices"))
    step("numbers for dashboards off", a("/api/v2/security/network", {"public_stats": False}))
    step("numbers, stranger, off", b("/api/stats"))
    step("sign out", a("/api/auth/logout", {}))
    step("API after sign out", a("/api/v2/security/devices"))
    return out


def main():
    a = args(__doc__, lambda p: p.add_argument("--hbc", default=os.environ.get("TF_HBC"), help="folder with HB Cluster, to compare the sign-in"))
    c = Checker("t25_server")
    gap = ensure_gap_media(a.work)
    with open(os.path.join(REPO, "trackforge_web", "security.py"), "rb") as fh:
        have = hashlib.sha256(fh.read().replace(b"\r\n", b"\n")).hexdigest()
    c.check("A1 security.py is the unchanged file of HB Cluster", have == HBC_SECURITY, have)

    s = Server(a.work, "t25")
    try:
        # --- A
        os.makedirs(os.path.join(s.media, "Filmy"))
        s.start()
        st = s.ready()
        c.check("A2 first start: no password, wizard not done, one folder", st and not st["security"]["enabled"] and not st["settings"]["onboarding_done"]
                and [f["name"] for f in st["storage"]["folders"]] == ["Filmy"], st and st["storage"])
        foreign = Client(s.base, {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"})
        got = {p: foreign(p, b, m)[0] for p, b, m in (("/api/settings", {"values": {"in_place": True}}, None), ("/api/library/queue", {"films": [1]}, None),
                                                     ("/api/jobs/action", {"ids": [1], "action": "delete"}, None), ("/api/logs", None, "DELETE"), ("/api/state", None, None))}
        c.check("A3 a page of another website can do nothing, even without a password", set(got.values()) == {403} and s.state()["settings"]["in_place"] is False, got)
        old = Client(s.base, {"Origin": "https://evil.example", "Host": f"127.0.0.1:{s.port}"})
        c.check("A4 the same from a browser without Sec-Fetch-Site", old("/api/settings", {"values": {"in_place": True}})[0] == 403)
        got = [s.api(p, raw=True)[0] for p in ("/static/../trackforge_web/app.py", "/static/%2e%2e/VERSION", "/static/..%2f..%2fetc/passwd", "/static/")]
        c.check("A5 no file outside of the pages is served", all(x == 404 for x in got), got)
        r = s.api("/")
        c.check("A6 page: not stored by the browser, no address from the internet", r[0] == 200 and "no-store" in r[2]["Cache-Control"] and "https://" not in r[1])
        s.stop()

        # --- B
        steps = {n: (code, d) for n, code, d in _with(a, "t25b", sign_in_steps)}
        for label, want in (("page, no password", 200), ("foreign website, no password", 403), ("short password", 400), ("turn on", 200), ("turn on again", 409), ("API, stranger", 401),
                            ("change the network, stranger", 401), ("numbers for dashboards", 200), ("wrong password 4", 401), ("wrong password 5", 429), ("right password while waiting", 429),
                            ("numbers, stranger, off", 401), ("API after sign out", 401)):
            c.check(f"B1 {label}: {want}", steps[label][0] == want, steps[label])
        c.check("B2 page of a stranger leads to the sign-in", steps["page, stranger"] == (302, {"to": "/login?next=%2F"}), steps["page, stranger"])
        c.check("B3 a minute of waiting after the fifth wrong password", 55 <= steps["wrong password 5"][1]["retry_after"] <= 60, steps["wrong password 5"])
        c.check("B4 the device stays signed in for a year", steps["cookie for a year"][1] == {"year": True, "one": 1}, steps["cookie for a year"])

        s = Server(a.work, "t25c").start()
        s.api("/api/v2/security/enable", {"password": PW, "remember": False})
        c.check("B5 without remembering the cookie ends with the browser", all(k.expires is None for k in s.api.jar) and s.api("/api/state")[0] == 200)
        with open(os.path.join(s.data, "security.json"), encoding="utf-8") as fh:
            text = fh.read()
        c.check("B6 the password is not on the disk, only its print", PW not in text and "scrypt" in text or '"hash"' in text and PW not in text)
        paths = [x for x in ("/api/state", "/api/library", "/api/queue", "/api/done", "/api/logs", "/api/logs/download", "/static/app.js", "/static/locales.js")]
        got = {p: Client(s.base)(p, raw=True)[0] for p in paths}
        c.check("B7 nothing is readable without signing in", all(v in (401, 302) for v in got.values()), got)
        c.check("B8 the sign-in page itself loads with its style", all(Client(s.base)(p, raw=True)[0] == 200 for p in ("/login", "/static/themes/dark.css", "/static/vendor/fonts.css", "/favicon.svg")))
        c.check("B9 turning it off needs the password", s.api("/api/v2/security/disable", {"password": "wrong"})[0] == 403 and s.api("/api/v2/security/disable", {"password": PW})[0] == 200
                and Client(s.base)("/api/state")[0] == 200)
        s.api("/api/v2/security/enable", {"password": PW})
        s.stop()
        s.start()
        c.check("B10 sign-in and the device survive a restart", s.api("/api/state")[0] == 200 and Client(s.base)("/api/state")[0] == 401)
        open(os.path.join(s.data, "reset_admin_password"), "w").close()
        end = time.time() + 14
        while time.time() < end and Client(s.base)("/api/state")[0] != 200:
            time.sleep(0.5)
        c.check("B11 forgotten password: the file in /data turns the sign-in off within 10 s", Client(s.base)("/api/state")[0] == 200
                and not os.path.exists(os.path.join(s.data, "reset_admin_password")))
        s.stop()

        # --- C
        if a.hbc and os.path.exists(os.path.join(a.hbc, "main.py")):
            mine, theirs = _with(a, "t25d", sign_in_steps), _hbc(a, sign_in_steps)
            for x, y in zip(mine, theirs):
                y[2].pop("workers", None)
                # the seconds left can differ by the length of the test
                same = x[:2] == y[:2] and {k: v for k, v in x[2].items() if k != "retry_after"} == {k: v for k, v in y[2].items() if k != "retry_after"}
                c.check(f"C1 as in HB Cluster: {x[0]}", same, f"TrackForge {x[1:]} HB Cluster {y[1:]}")
            c.check("C2 the same number of steps", len(mine) == len(theirs))
        else:
            c.skip("C", "HB Cluster is not here (--hbc)")

        # --- D
        s = Server(a.work, "t25e")
        for d in ("Filmy/Film (2001)", "Filmy/@eaDir", "Filmy/#recycle", "Filmy/.hidden", "Seriály"):
            os.makedirs(os.path.join(s.media, d))
        outside = os.path.join(s.dir, "outside")
        os.makedirs(outside)
        good = os.path.join(gap, "good.mkv")
        names = ("Filmy/Film (2001)/Film (2001) ěšč.mkv", "Filmy/@eaDir/a.mkv", "Filmy/#recycle/b.mkv", "Filmy/.hidden/c.mkv", "Seriály/S01E01.mkv", "Filmy/_dts_tmp_x.mkv", "Filmy/_tf_tmp_aaaaaaaa.part")
        for n in names:
            shutil.copy(good, os.path.join(s.media, n))
        shutil.copy(good, os.path.join(outside, "secret.mkv"))
        os.symlink(outside, os.path.join(s.media, "Filmy", "link"))
        os.symlink(os.path.join(outside, "secret.mkv"), os.path.join(s.media, "Filmy", "link.mkv"))
        s.start()
        s.ready()
        s.scan()
        got = sorted(f["name"] for f in s.films())
        c.check("D1 only films of the library: no folders of a NAS, no hidden or unfinished files, no links out", got == ["Film (2001) ěšč.mkv", "S01E01.mkv"], got)
        c.check("D2 search by a word of the folder, without %", len(s.films(q="Film%20ěšč".replace("ě", "%C4%9B").replace("š", "%C5%A1").replace("č", "%C4%8D"))) == 1 and not s.films(q="%25"))
        got = s.api("/api/browse?path=" + quote(os.path.join(s.media, "Filmy")))[1]
        c.check("D2b choosing on the disk shows no link that leads out either", [d["name"] for d in got["dirs"]] == ["Film (2001)"] and got["files"] == [], got)
        r = s.scan()
        c.check("D3 the second scan opens nothing", r["check"]["done"] == 0 and r["check"]["unchanged"] == 2, r["check"])
        os.rename(os.path.join(s.media, "Seriály"), os.path.join(s.dir, "away"))
        os.makedirs(os.path.join(s.media, "Seriály"))
        r = s.scan()
        c.check("D4 a folder that is suddenly empty keeps its films in the list and says so", len(s.films()) == 2 and [w["folder"] for w in r["check"]["warnings"]] == ["Seriály"], r["check"])
        os.remove(os.path.join(s.media, "Filmy", "Film (2001)", "Film (2001) ěšč.mkv"))
        shutil.copy(good, os.path.join(s.media, "Filmy", "New.mkv"))
        r = s.scan(folders=["Filmy"])
        c.check("D5 a deleted film leaves the list, a new one comes", sorted(f["name"] for f in s.films()) == ["New.mkv", "S01E01.mkv"] and r["check"]["removed"] == 1)

        # --- E
        r = s.api("/api/settings", {"values": {"slots": 99, "gap_min_ms": 1, "lang": "xx", "theme": "../x", "in_place": "yes", "unknown": 1, "check_threads": 3}})[1]
        c.check("E1 settings: only known keys with allowed values", r["changed"] == {"slots": 4, "gap_min_ms": 500, "check_threads": 3}, r["changed"])
        s.stop()
        s.start()
        c.check("E2 settings survive a restart", s.state()["settings"]["slots"] == 4)
        c.check("E3 an unknown action, film and job", [s.api("/api/jobs/action", {"ids": [1], "action": "format"})[0], s.api("/api/library/999")[0], s.api("/api/jobs/999")[0]] == [400, 404, 404])
        nan = [s.api(path, body)[0] for x in (float("nan"), float("inf")) for path, body in (("/api/settings", {"values": {"gap_min_ms": x}}), ("/api/dubs/1", {"manual": {"tempo": x}}))]
        c.check("E3b what is no number of JSON is refused before anything is counted with it", nan == [400] * 4 and s.state()["settings"]["gap_min_ms"] == 500, nan)
        s.stop()
        _many(c, s, os.path.join(gap, "library.mkv"))
        _flat(c, a, os.path.join(gap, "library.mkv"))
        _stalled(c, a)
    finally:
        s.stop()
    return c.done()


def _with(a, name, fn):
    s = Server(a.work, name).start()
    try:
        return fn(s.base)
    finally:
        s.stop()


def _hbc(a, fn):
    port, data = free_port(), os.path.join(a.work, "t25_hbc")
    shutil.rmtree(data, ignore_errors=True)
    os.makedirs(data)
    app = os.path.join(data, "app")
    shutil.copytree(a.hbc, app, ignore=shutil.ignore_patterns(".git", "node_modules", "docs", "data"))
    code = f"import sys; sys.path.insert(0, {app!r}); import main, uvicorn; uvicorn.run(main.fastapi_app, host='127.0.0.1', port={port}, log_level='error')"
    p = subprocess.Popen([sys.executable, "-c", code], cwd=app, env=dict(os.environ, HB_DATA_DIR=os.path.join(data, "data")), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(300):
            try:
                if Client(base)("/api/auth/status")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        return fn(base)
    finally:
        p.terminate()
        p.wait(20)


STALL = r"""
import os, sys, time
sys.path.insert(0, os.getcwd())
from trackforge_web import config, storage
real = config.folders
storage.EVERY, storage.STALL = 0.5, 1.0
def slow(*a):
    if os.path.exists(os.path.join(config.DATA, "stall")):
        time.sleep(600)
    return real()
config.folders = slow
from trackforge_web.__main__ import main
sys.exit(main())
"""


def _many(c, s, late, n=3000):
    """A change of Settings judges all films again: the pages do not wait for it, and it happens."""
    shutil.copy(late, os.path.join(s.media, "Filmy", "Late.mkv"))
    s.start()
    s.ready()
    s.api("/api/settings", {"values": {"watch": ["gap"]}})
    s.scan()
    s.stop()
    con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))
    cols = [r[1] for r in con.execute("pragma table_info(films)")]
    at, row = {k: i for i, k in enumerate(cols)}, list(con.execute("select * from films where name = 'Late.mkv'").fetchone())
    for i in range(n):
        row[at["id"]], row[at["name"]], row[at["path"]] = None, f"Film {i}.mkv", os.path.join(s.media, "Filmy", f"Film {i}.mkv")
        con.execute(f"insert into films values ({','.join('?' * len(cols))})", row)
    con.commit()
    con.close()
    s.start()
    t = time.time()
    s.api("/api/settings", {"values": {"watch": []}})
    first = time.time() - t
    worst = 0.0
    while time.time() - t < 60 and s.state()["library"]["states"]["fix"]:
        q = time.time()
        s.api("/api/settings", {"values": {"slots": 2 + int(q * 10) % 2}})       # somebody else writes meanwhile
        worst = max(worst, time.time() - q)
        time.sleep(0.05)
    st = s.state()["library"]["states"]
    c.check(f"F1 {n} films judged again after a change of Settings ({time.time() - t:.1f} s): the answer comes at once, others write in between", first < 1.0 and worst < 1.5 and st["fix"] == 0 and st["ok"] >= n,
            f"{first:.2f} s, {worst:.2f} s, {st}")
    s.stop()


def _flat(c, a, film):
    """Films right in the folder that is connected, without another folder in between."""
    s = Server(a.work, "t25g")
    shutil.copy(film, os.path.join(s.media, "Film.mkv"))
    os.makedirs(os.path.join(s.media, "Seriály"))
    s.start()
    s.ready()
    s.scan()
    place = "/api/bench?place=" + quote(s.media)
    got = s.api(place)[0], s.api(place)[1].get("all"), s.api("/api/browse?kind=out&path=" + quote(s.media))[1]
    c.check("F2 films right in the connected folder: the tools work on it and a result can be saved there", got[0] == 200 and got[1] == 1 and os.path.realpath(got[2]["path"]) == os.path.realpath(s.media), got)
    os.remove(os.path.join(s.media, "Film.mkv"))
    c.check("F3 … without films it is only the place where folders are connected", s.api(place)[0] == 409 and s.api("/api/browse?kind=out&path=" + quote(s.media))[1]["path"] == "")
    s.stop()


def _stalled(c, a):
    """The disk with the films stops answering: the pages must go on."""
    s = Server(a.work, "t25f")
    env = dict(os.environ, TRACKFORGE_DATA=s.data, TRACKFORGE_MEDIA=s.media, TRACKFORGE_PORT=str(s.port))
    s.proc = subprocess.Popen([sys.executable, "-c", STALL], cwd=REPO, env=env)
    for _ in range(200):
        try:
            if s.api("/api/health")[0] == 200:
                break
        except OSError:
            time.sleep(0.1)
    open(os.path.join(s.data, "stall"), "w").close()
    time.sleep(2.6)
    worst, lock = [0.0], threading.Lock()

    def ask():
        for _ in range(10):
            t = time.time()
            s.api("/api/state")
            with lock:
                worst[0] = max(worst[0], time.time() - t)
    th = [threading.Thread(target=ask) for _ in range(8)]
    [t.start() for t in th]
    [t.join() for t in th]
    c.check("E4 a disk that does not answer: the pages answer at once and say so", worst[0] < 1.0 and s.state()["storage"]["stalled"] >= 1, f"{worst[0]:.2f} s, {s.state()['storage']}")
    t = time.time()
    s.stop()
    c.check("E5 … and the server ends in time", time.time() - t < 9, f"{time.time() - t:.1f} s")


if __name__ == "__main__":
    raise SystemExit(main())
