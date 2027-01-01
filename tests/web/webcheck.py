"""Shared helpers of the web tests: a server of its own with an empty data folder, a small client, small films."""
import http.cookiejar
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
from tfcheck import (REPO, Checker, args, ensure_captions_media, ensure_clean_media, ensure_dts_media, ensure_dub_media, ensure_gap_media, ensure_measure_media, ensure_parts_media, ensure_pictures_media,  # noqa: E402
                     ensure_roles_media, ensure_series_media, ensure_subs_media, ensure_sync_media, media_env, media_tool)

__all__ = ["REPO", "Checker", "args", "ensure_captions_media", "ensure_clean_media", "ensure_dts_media", "ensure_dub_media", "ensure_gap_media", "ensure_measure_media", "ensure_parts_media", "ensure_pictures_media", "ensure_roles_media", "ensure_series_media", "ensure_subs_media", "ensure_sync_media", "media_env", "Client", "Server", "free_port", "long_film"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    """A browser without a window: keeps cookies, sends what a browser sends."""

    def __init__(self, base, headers=None):
        self.base, self.headers = base, headers or {}
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar), NoRedirect())

    def __call__(self, path, body=None, method=None, headers=None, raw=False):
        """(status, json or text, headers)"""
        data = None if body is None else json.dumps(body).encode()
        rq = urllib.request.Request(self.base + path, data=data, method=method or ("POST" if body is not None else "GET"))
        for k, v in {**({"Content-Type": "application/json"} if data else {}), **self.headers, **(headers or {})}.items():
            rq.add_header(k, v)
        try:
            with self.op.open(rq, timeout=60) as r:
                code, text, hd = r.status, r.read(), r.headers
                if raw == "bytes":
                    return code, text, hd
                text = text.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            code, text, hd = e.code, e.read().decode("utf-8", "replace"), e.headers
        if raw or "json" not in (hd.get("Content-Type") or ""):
            return code, text, hd
        return code, json.loads(text or "null"), hd


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Server:
    def __init__(self, work, name, port=None):
        self.dir = os.path.join(work, name)
        self.data, self.media, self.sources = (os.path.join(self.dir, x) for x in ("data", "media", "sources"))
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.data)
        os.makedirs(self.media)
        os.makedirs(self.sources)
        self.port = port or free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.api = Client(self.base)
        self.proc = None
        self.out = os.path.join(self.dir, "server.txt")

    def start(self, wait=60):
        env = dict(os.environ, TRACKFORGE_DATA=self.data, TRACKFORGE_MEDIA=self.media, TRACKFORGE_SOURCES=self.sources, TRACKFORGE_PORT=str(self.port), PYTHONDONTWRITEBYTECODE="1")
        self.proc = subprocess.Popen([sys.executable, "-m", "trackforge_web"], cwd=REPO, env=env, stdout=open(self.out, "ab"), stderr=subprocess.STDOUT)
        end = time.time() + wait
        while time.time() < end:
            if self.proc.poll() is not None:
                raise SystemExit("the server ended: " + open(self.out, encoding="utf-8", errors="replace").read()[-1500:])
            try:
                if self.api("/api/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        return self

    def ready(self, wait=90):
        """Waits for the tools and the connected folders."""
        return self.until(lambda s: s["tools"]["ready"] and s["storage"]["known"], wait)

    def state(self):
        return self.api("/api/state")[1]

    def until(self, cond, wait=120, every=0.15):
        end = time.time() + wait
        while time.time() < end:
            s = self.state()
            if cond(s):
                return s
            time.sleep(every)
        return None

    def scan(self, **body):
        code = self.api("/api/library/check", body)[0]
        if code != 200:
            return None
        return self.until(lambda s: not s["check"]["running"])

    def films(self, **q):
        q = {"limit": 500, **q}
        return self.api("/api/library?" + "&".join(f"{k}={v}" for k, v in q.items()))[1]["rows"]

    def film(self, part):
        return next(f for f in self.films() if part in f["name"])

    def dub(self, i):
        return self.api(f"/api/dubs/{i}")[1]

    def pair(self, good, dub=""):
        return self.api("/api/dubs", {"good": good, "dub": dub})

    def measured(self, ids=None, wait=300):
        """Waits until nothing is read or measured; returns {id: row of the list}."""
        end = time.time() + wait
        while time.time() < end:
            rows = {f["id"]: f for f in self.api("/api/dubs")[1]["films"]}
            if all(f["state"] not in ("reading", "measuring") for i, f in rows.items() if ids is None or i in ids):
                return rows
            time.sleep(0.3)
        return {}

    def jobs(self):
        return self.api("/api/queue")[1]["jobs"]

    def job(self, i):
        return self.api(f"/api/jobs/{i}")[1]

    def idle(self, wait=300):
        return self.until(lambda s: not s["jobs"]["RUNNING"] and not s["jobs"]["WAITING"], wait)

    def stop(self, sig=signal.SIGTERM, wait=30):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(sig)
            self.proc.wait(wait)
        return self.proc.returncode if self.proc else None

    def leftovers(self):
        out = [os.path.join(r, f) for r, _d, fs in os.walk(self.media) for f in fs if f.endswith(".part")]
        temp = os.path.join(self.data, "temp")
        return out + ([os.path.join(temp, x) for x in os.listdir(temp)] if os.path.isdir(temp) else [])


def long_film(work, minutes=30):
    """A film whose repair takes several seconds: picture and two AC-3, the Czech one begins 8 s late."""
    p = os.path.join(work, f"long_{minutes}.mkv")
    if not os.path.exists(p):
        env, sec = media_env(), str(minutes * 60)
        a, b, v = (os.path.join(work, x) for x in ("l_cz.ac3", "l_en.ac3", "l_v.mkv"))
        ff = [media_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i"]
        subprocess.run(ff + ["testsrc=size=320x180:rate=24", "-t", sec, "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", v], check=True, env=env)
        for f, hz in ((a, 300), (b, 500)):
            subprocess.run(ff + [f"sine=frequency={hz}:sample_rate=48000", "-t", sec, "-ac", "6", "-c:a", "ac3", "-b:a", "640k", f], check=True, env=env)
        subprocess.run(["mkvmerge", "-q", "-o", p, v, "--language", "0:eng", b, "--language", "0:cze", "--sync", "0:8000", a], check=True, env=env)
        for f in (a, b, v):
            os.remove(f)
    return p
