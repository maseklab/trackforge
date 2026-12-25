"""t13 – the tool set (trackforge_core.toolset): download, check, trial start, switch, way back, own tools.

  A  a small made-up set from a local web server: the right set, a wrong SHA-256, an interrupted download, a broken
     program, no internet, a file by hand, a damaged set, an update and the way back, cancelling
  B  the real set of this version from GitHub (skipped without internet): pinned = published, a real download, a real
     trial start in a folder with Czech letters and spaces, the command line on the set, cancelling a packed program
"""
import hashlib
import http.server
import io
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile

from tfcheck import REPO, Checker, args, cli

from trackforge_core import toolset as ts
from trackforge_core.context import Cancelled, Ctx, Tools

PLAT = ts.platform_key()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def make_set(folder, name, seed, break_one=None):
    """A made-up set: five small files. break_one = this program has another content than its SHA-256 says."""
    blobs = {t: random.Random(f"{name} {t}").randbytes(60000) for t in ts.NAMES}
    files = {t: {"name": ts._exe(t, PLAT), "sha256": sha(b), "size": len(b)} for t, b in blobs.items()}
    vers = {"ffmpeg": seed, "mkvtoolnix": seed}
    content = {files[t]["name"]: b for t, b in blobs.items()}
    if break_one:
        n = files[break_one]["name"]
        content[n] = b"x" + content[n][1:]
    content["MANIFEST.json"] = json.dumps({"schema": 1, "set": name, "platform": PLAT, "files": files, "versions": vers}).encode()
    content["LICENSES.md"] = b"test"
    content["../outside.txt"] = b"must never be written"
    arc = f"tf-{name}.zip" if PLAT == "windows" else f"tf-{name}.tar.xz"
    path = os.path.join(folder, arc)
    if PLAT == "windows":
        with zipfile.ZipFile(path, "w") as z:
            for n, b in content.items():
                z.writestr(n, b)
    else:
        with tarfile.open(path, "w:xz") as tf:
            for n, b in content.items():
                ti = tarfile.TarInfo(n)
                ti.size = len(b)
                tf.addfile(ti, io.BytesIO(b))
    raw = open(path, "rb").read()
    return {"schema": 1, "set": name, "url": "http://127.0.0.1:1", "versions": vers,
            "platforms": {PLAT: {"archive": {"name": arc, "sha256": sha(raw), "size": len(raw)}, "files": files}}}


class Server:
    """Local web server. cut = how many first answers end in the middle; status = answer with this error code."""

    def __init__(self, folder):
        srv = self
        self.cut, self.status, self.asked, self.slow = 0, None, [], False

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                srv.asked.append(self.headers.get("Range"))
                if srv.status:
                    self.send_error(srv.status)
                    return
                data = open(os.path.join(folder, os.path.basename(self.path)), "rb").read()
                start = 0
                rng = self.headers.get("Range")
                if rng:
                    start = int(rng.split("=")[1].split("-")[0])
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                part = data[start:]
                if srv.cut > 0:
                    srv.cut -= 1
                    self.wfile.write(part[:len(part) // 2])
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                for i in range(0, len(part), 256 if srv.slow else 1 << 16):
                    try:
                        self.wfile.write(part[i:i + (256 if srv.slow else 1 << 16)])
                    except OSError:
                        return
                    if srv.slow:
                        time.sleep(0.05)
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


def code_of(fn):
    try:
        fn()
        return "installed"
    except ts.ToolsetError as e:
        return e.code
    except Cancelled:
        return "cancelled"


def tree(root):
    """Everything in the folder with its content – to prove that a refused set changed nothing."""
    out = {}
    for dp, _dn, fn in os.walk(root):
        for f in fn:
            if f != ".checked.json":
                p = os.path.join(dp, f)
                out[os.path.relpath(p, root)] = sha(open(p, "rb").read())
    return out


def part_a(c, w):
    os.environ.setdefault("no_proxy", "127.0.0.1")
    srv_dir, root = os.path.join(w, "server"), os.path.join(w, "sada")
    os.makedirs(srv_dir)
    p1, p2, p3 = (make_set(srv_dir, f"tools-2026.01.0{i}", f"{i}.0") for i in (1, 2, 3))
    srv = Server(srv_dir)
    trials = []

    def good_trial(tools, versions, cancel=None, work=None):
        trials.append(tools.ffmpeg)
        if not (os.path.isfile(tools.mkvextract) and os.path.isdir(work)):
            raise ts.ToolsetError("trial", "no files")

    def go(pin, trial_run=good_trial, **kw):
        kw.setdefault("base_url", srv.url)
        return ts.install(root, pin=pin, trial_run=trial_run, sleep=lambda s: None, **kw)

    st = ts.status(root, p1)
    c.check("A1 empty folder: state missing, nothing usable, nothing written", st.state == "missing" and not st.usable
            and not os.path.exists(root), st.state)
    steps, prog = [], []
    st = go(p1, on_step=steps.append, progress=prog.append)
    c.check("A2 the right set: downloaded, checked, started for a trial, switched", st.state == "ready" and st.set == p1["set"]
            and steps == ["download", "check", "unpack", "trial"] and prog[-1] == 1.0 and len(trials) == 1
            and ".new-" in trials[0], f"{st.state} {steps}")
    c.check("A3 only the expected files were unpacked (a path out of the folder is ignored), no leftovers",
            sorted(os.listdir(root)) == ["history.json", p1["set"]] and not os.path.exists(os.path.join(w, "outside.txt"))
            and len([x for x in os.listdir(st.dir) if not x.startswith(".")]) == 7, str(os.listdir(root)))
    n = len(srv.asked)
    go(p1)
    c.check("A4 the set is already there: nothing is downloaded again", len(srv.asked) == n)
    before = tree(root)

    bad = json.loads(json.dumps(p2))
    bad["platforms"][PLAT]["archive"]["sha256"] = "0" * 64
    r = code_of(lambda: go(bad))
    st = ts.status(root, p2)
    c.check("A5 wrong SHA-256: refused, the last working set stays (state older)", r == "checksum" and tree(root) == before
            and st.state == "older" and st.set == p1["set"] and st.wanted == p2["set"], f"{r} {st.state}")
    os.makedirs(os.path.join(w, "server2"))
    broken = make_set(os.path.join(w, "server2"), p2["set"], "2.0", break_one="mkvmerge")
    srv2 = Server(os.path.join(w, "server2"))
    r = code_of(lambda: go(broken, base_url=srv2.url))
    c.check("A6 a program in the archive is not the one of the set: refused", r == "checksum" and tree(root) == before, r)
    r = code_of(lambda: go(p2, trial_run=ts.trial))
    c.check("A7 a broken program (does not start): refused after the trial start, the last working set stays",
            r == "trial" and tree(root) == before, r)
    srv.status = 404
    r1 = code_of(lambda: go(p2))
    srv.status = 503
    n = len(srv.asked)
    r2 = code_of(lambda: go(p2))
    c.check("A8 the set is not on the server (404 – no repeating) or the server is down (503 – 4 attempts)",
            (r1, r2) == ("network", "network") and len(srv.asked) - n == ts.RETRIES and tree(root) == before, f"{r1} {r2}")
    srv.status = None
    r = code_of(lambda: go(p2, base_url="http://127.0.0.1:1"))
    c.check("A9 no internet: error network, the last working set stays usable", r == "network" and tree(root) == before
            and ts.status(root, p2).usable, r)
    srv.slow = True
    t0 = time.time()
    r = code_of(lambda: go(p2, cancel=lambda: time.time() - t0 > 0.3))
    srv.slow = False
    c.check("A10 cancelled during the download: nothing left behind", r == "cancelled" and tree(root) == before
            and sorted(os.listdir(root)) == ["history.json", p1["set"]], r)

    srv.cut, srv.asked = 2, []
    st = go(p2)
    c.check("A11 a download interrupted twice goes on where it stopped", st.state == "ready" and len(srv.asked) == 3
            and srv.asked[0] is None and all(srv.asked[1:]), str(srv.asked))
    c.check("A12 the previous set stays on the disk; the older version of the program finds its own set at once",
            ts.status(root, p1).state == "ready" and ts.status(root, p2).state == "ready")
    st = go(p3)
    c.check("A13 a third set: the two newest stay, the oldest is removed", sorted(x for x in os.listdir(root) if x.startswith("tools-"))
            == [p2["set"], p3["set"]], str(os.listdir(root)))
    exe = st.tools.ffmpeg
    data = open(exe, "rb").read()
    with open(exe, "wb") as fh:
        fh.write(b"y" + data[1:])                                   # the same size, another content
    st = ts.status(root, p3)
    c.check("A14 a changed program in the set is noticed: the previous set is used", st.state == "older" and st.set == p2["set"], st.state)
    st = go(p3)
    c.check("A15 the damaged set is replaced", st.state == "ready" and open(exe, "rb").read() == data)

    root2 = os.path.join(w, "ruční import")
    arc = os.path.join(srv_dir, p1["platforms"][PLAT]["archive"]["name"])
    renamed = os.path.join(w, "přejmenovaný archiv.bin")
    shutil.copy(arc, renamed)
    other = os.path.join(srv_dir, p2["platforms"][PLAT]["archive"]["name"])
    n = len(srv.asked)
    r1 = code_of(lambda: ts.install(root2, archive=other, pin=p1, trial_run=good_trial))
    r2 = code_of(lambda: ts.install(root2, archive=os.path.join(w, "není.zip"), pin=p1, trial_run=good_trial))
    st = ts.install(root2, archive=renamed, pin=p1, trial_run=good_trial)
    c.check("A16 set from a file: another set or a missing file is refused, the right one works under any name, no internet",
            (r1, r2) == ("file", "file") and st.state == "ready" and len(srv.asked) == n and os.path.exists(renamed), f"{r1} {r2} {st.state}")

    os.environ[ts.ENV_ROOT] = root2
    real_pin, ts.load_pin = ts.load_pin, lambda *x: p1
    try:
        t, s = ts.find_tools(ffmpeg="/own/ffmpeg")
        c.check("A17 find_tools: the set, but a given path wins (then it is not called verified)", t.ffmpeg == "/own/ffmpeg"
                and t.mkvmerge == st.tools.mkvmerge and not ts.describe(t, s)["verified"])
        d = ts.describe(st.tools, s)
        c.check("A18 describe: name and versions of the set, verified", d == {"source": "set", "set": p1["set"], "wanted": p1["set"],
                "verified": True, "versions": {t: "1.0" for t in ts.NAMES}}, str(d))
        t, s = ts.find_tools(mode="path")
        c.check("A19 mode path: the set is not used", s is None and t == Tools.find())
        os.environ[ts.ENV_ROOT] = os.path.join(w, "nic")
        c.check("A20 mode set without a set: error, nothing found on PATH instead", code_of(lambda: ts.find_tools(mode="set")) == "missing")
    finally:
        ts.load_pin = real_pin
        os.environ.pop(ts.ENV_ROOT, None)
    none = {**p1, "platforms": {}}
    c.check("A21 a system without a set: state unsupported, error platform", ts.status(root2, none).state == "unsupported"
            and code_of(lambda: ts.install(root2, pin=none)) == "platform")


def part_b(c, a, w):
    pin = ts.load_pin()
    try:
        with urllib.request.urlopen(pin["url"] + "/tools.json", timeout=30):
            pass
    except Exception as e:
        c.skip("B1-B7 the real set", f"GitHub is not reachable ({e})")
        return
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "pin_tools.py"), "--check"], capture_output=True)
    c.check(f"B1 the set written in the core ({pin['set']}) is the published one", r.returncode == 0,
            (r.stdout + r.stderr).decode("utf-8", "replace")[-300:])
    root = os.path.join(w, "Žluťoučký kůň", "sada nástrojů")
    t0 = time.time()
    rc, d, err = cli("--tools-dir", root, "tools", "install")
    st = (d or {}).get("toolset") or {}
    c.check("B2 real download, SHA-256, trial start of all five programs", rc == 0 and st.get("state") == "ready", f"{d} {err[-300:]}")
    c.info(f"{pin['set']}: FFmpeg {pin['versions']['ffmpeg']}, MKVToolNix {pin['versions']['mkvtoolnix']}, {time.time() - t0:.0f} s")
    if st.get("state") != "ready":
        return
    tools = Tools(**st["tools"])
    f = os.path.join(w, "zkouška – řeč.mkv")
    ctx = Ctx(tools=tools)
    ctx.run([tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=r=48000:d=20", "-c:a", "ac3", "-metadata:s:a:0", "language=cze", f])
    rc, d, err = cli("--tools-dir", root, "--tools", "set", "probe", f)
    u = (d or {}).get("tools") or {}
    c.check("B3 the command line works on the set and says so in the JSON", rc == 0 and d["files"][0]["audio"][0]["codec"].lower().startswith(("ac3", "ac-3"))
            and u.get("source") == "set" and u.get("verified") is True and u["versions"]["mkvmerge"] == pin["versions"]["mkvtoolnix"], f"{d} {err[-300:]}")
    rc, d, err = cli("--tools-dir", root, "--tools", "path", "probe", f)
    u = (d or {}).get("tools") or {}
    c.check("B4 --tools path: tools from PATH, not verified, their versions in the JSON", rc == 0 and u.get("source") == "own"
            and u.get("verified") is False and all(u["versions"].values()), f"{u} {err[-300:]}")
    c.info(f"PATH: FFmpeg {u.get('versions', {}).get('ffmpeg')}, MKVToolNix {u.get('versions', {}).get('mkvmerge')}")
    rc, d, err = cli("--tools-dir", os.path.join(w, "nic"), "--tools", "set", "probe", f)
    c.check("B5 --tools set without a set: error toolset_missing, exit code 1", rc == 1 and d["error"]["code"] == "toolset_missing", str(d)[:300])
    t = [time.time()]
    for _ in range(3):
        ctx.run([tools.mkvmerge, "--version"])
        t.append(time.time())
    c.info("start of mkvmerge: " + ", ".join(f"{y - x:.2f} s" for x, y in zip(t, t[1:])))
    if os.name == "posix":
        big = os.path.join(w, "velký.wav")
        ctx.run([tools.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=r=48000:d=3000", "-ac", "2", big])
        stop = []
        timer = threading.Timer(2.5, lambda: stop.append(1))
        timer.start()
        r = code_of(lambda: Ctx(tools=tools, cancel=lambda: bool(stop)).run([tools.mkvmerge, "-o", big + ".mkv"] + [big] * 6))
        timer.cancel()
        time.sleep(0.3)
        left = [x for x in subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout.splitlines()
                if big in x and "mkvmerge" in x]
        if r == "installed":
            c.skip("B6 cancelling a packed program", "the job was finished before the cancel")
        else:
            c.check("B6 cancelling mkvmerge of the set also stops the program inside the packed file", r == "cancelled" and not left, f"{r} {left}")
        for x in (big, big + ".mkv"):
            if os.path.exists(x):
                os.remove(x)
    else:
        c.skip("B6 cancelling a packed program", "only on Linux")


def main():
    a = args(__doc__)
    c = Checker("t13_toolset")
    w = os.path.join(a.work, "t13")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    os.environ.pop(ts.ENV_ROOT, None)
    if PLAT is None:
        c.skip("all", "no set for this system")
        return c.done()
    part_a(c, w)
    part_b(c, a, w)
    shutil.rmtree(w, ignore_errors=True)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
