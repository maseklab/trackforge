"""The Windows application keeps itself up to date: it looks at the releases on GitHub, downloads the newer program, checks its SHA-256,
prepares its libraries, tries it out and waits until nothing is being made. The exchange itself is done by the supervisor
(windows/run.pyw); when the new version does not start, the old one comes back and the new one is left alone for a day."""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from . import config, live, logs


def _tfenv():
    spec = importlib.util.spec_from_file_location("tfenv", os.path.join(config.ROOT, "windows", "tfenv.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


E = _tfenv()
REPO = "https://github.com/maseklab/trackforge/releases"
MANIFEST = "TrackForge-Windows.json"
EVERY = 6 * 3600
AGAIN = 24 * 3600                         # a version that did not start is not tried again before
_v = {"state": "", "version": "", "progress": 0.0, "error": "", "checked": 0.0, "last": None}       # state: "" | checking | downloading | preparing | ready
_wake = threading.Event()
_seen = {"page": 0.0}


def sources():
    """Where a newer version may be: releases, and for a development version also the development build."""
    own = os.environ.get("TRACKFORGE_UPDATE_URL")
    if own:
        return own.split("|")
    return [f"{REPO}/latest/download/{MANIFEST}"] + ([f"{REPO}/download/windows-dev/{MANIFEST}"] if "-" in config.VERSION else [])


def key(v):
    """For comparing versions: 0.36.0-dev.2 < 0.36.0-dev.10 < 0.36.0"""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-([a-z]+)\.(\d+))?", v or "")
    return (int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1, m[4] or "", int(m[5] or 0)) if m else (0,)


def view():
    return {**_v, "now": config.VERSION}


def page_seen():
    _seen["page"] = time.time()


def _open(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "TrackForge/" + config.VERSION}), timeout=timeout)


def find():
    """The newest version that is newer than this one: {"version", "sha256", "size", "url"}, or None."""
    best, errors, answered = None, [], False
    for url in sources():
        try:
            with _open(url) as r:
                m = json.loads(r.read(100000))
            answered = True
        except urllib.error.HTTPError as e:
            answered = answered or e.code == 404                   # nothing released there yet
            continue
        except (OSError, ValueError) as e:
            errors.append(str(e))
            continue
        if key(m.get("version")) > key(best["version"] if best else config.VERSION):
            best = {**m, "url": url.rsplit("/", 1)[0] + "/" + os.path.basename(m["file"])}
    if not answered:
        raise OSError(errors[0] if errors else "no answer")
    return best


def download(m, path):
    h, n = hashlib.sha256(), 0
    with _open(m["url"], 60) as r, open(path, "wb") as fh:
        for block in iter(lambda: r.read(1 << 18), b""):
            fh.write(block)
            h.update(block)
            n += len(block)
            _v["progress"] = min(1.0, n / max(1, m["size"]))
    if h.hexdigest() != m["sha256"]:
        raise ValueError("sha256")


def unpack(path, into):
    """The folder app of the package; nothing may lead out of it."""
    shutil.rmtree(into, ignore_errors=True)
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            parts = i.filename.replace("\\", "/").split("/")
            if "app" not in parts[:2] or i.is_dir():
                continue
            rel = parts[parts.index("app") + 1:]
            if not rel or any(p in ("", ".", "..") or ":" in p for p in rel):
                raise ValueError("path")
            out = os.path.join(into, *rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(i) as a, open(out, "wb") as b:
                shutil.copyfileobj(a, b)


def prepare(m):
    """app.new next to the program: downloaded, with its libraries, tried out."""
    new = E.path_of("app.new")
    os.makedirs(config.TEMP, exist_ok=True)
    zp = os.path.join(E.home(), "update.zip")
    try:
        _v.update(state="downloading", progress=0.0)
        live.bump("settings")
        download(m, zp)
        _v.update(state="preparing", progress=0.0)
        live.bump("settings")
        unpack(zp, new)
        if E.version(new) != m["version"]:
            raise ValueError("version")
        env = E.make_env(new)
        with tempfile.TemporaryDirectory(prefix="tf_try_") as t:
            r = subprocess.run([E.python_of(env), "-B", "-m", "trackforge_web", "--selftest"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                               env={**os.environ, "PYTHONPATH": new, "PYTHONUTF8": "1", "TRACKFORGE_DATA": t}, cwd=t, **E.HIDDEN)
        if r.returncode or "TF-SELFTEST-OK " + m["version"] not in r.stdout:
            raise ValueError("selftest " + (r.stderr or r.stdout)[-300:])
        E.write_json(os.path.join(new, "ready.json"), {"version": m["version"], "at": time.time()})
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise
    finally:
        if os.path.exists(zp):
            os.remove(zp)


def last_result():
    """What became of the last exchange; told once in the log."""
    r = E.read_json(os.path.join(E.home(), "update_result.json"))
    if r and not r.get("told"):
        logs.say("log_update_done" if r["ok"] else "log_update_back", r["from"], r["to"], level="info" if r["ok"] else "error")
        if r.get("detail"):
            logs.add(r["detail"], "warn")
        r["told"] = True
        E.write_json(os.path.join(E.home(), "update_result.json"), r)
    return r


def look(auto=True):
    """One round: is there something newer? Prepares it when updates are automatic or the user asked."""
    _v.update(state="checking", error="")
    live.bump("settings")
    try:
        m = find()
        _v.update(checked=time.time(), version=m["version"] if m else "")
        r = _v["last"]
        failed = m and r and not r["ok"] and r["to"] == m["version"] and time.time() - r["at"] < AGAIN
        if m and (not failed or not auto):
            logs.say("log_update_found", m["version"])
            prepare(m)
            logs.say("log_update_ready", m["version"])
    except Exception as e:
        _v["error"] = str(getattr(e, "args", [e])[0] or e)[:300]
        logs.say("log_update_failed", _v["error"], level="warn")
    _v["state"] = "ready" if E.staged() else ""
    live.bump("settings")


def poke():
    _wake.set()


def start(busy, ready, auto):
    """busy() → is something being made; ready() ends the server for the exchange; auto() → are updates automatic."""
    _v["last"] = last_result()
    began = time.time()

    def loop():
        first = float(os.environ.get("TRACKFORGE_UPDATE_FIRST") or 90)
        due, asked = time.time() + first, False
        idle = float(os.environ.get("TRACKFORGE_UPDATE_IDLE") or 120)
        while True:
            if _wake.wait(5 if first > 5 else 0.5):
                _wake.clear()
                due, asked = 0, True
            if time.time() - began < 180 and not (_v["last"] or {}).get("told"):
                _v["last"] = last_result()                         # the supervisor writes it only when this server has answered
            if time.time() >= due and (auto() or asked) and _v["state"] != "ready":
                look(auto=not asked)
                due, asked = time.time() + EVERY, False
            # by itself only when nobody is looking and nothing is being made; the page has a button for now
            if _v["state"] == "ready" and auto() and not busy() and time.time() - _seen["page"] > idle:
                ready()
                return
    threading.Thread(target=loop, name="update", daemon=True).start()
