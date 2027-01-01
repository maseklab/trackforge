#!/usr/bin/env python3
"""Tries a built image before it is published (workflow Build): the container starts, finds a film with a late track, repairs it
with its own tools, adds a dub from a folder that is only for reading, keeps the owner of the files and ends in time.

  python scripts/ci_image_test.py --image trackforge:ci [--machine aarch64] [--work folder] [--network host]

Needs Docker, and FFmpeg with MKVToolNix on the machine for making the film and looking at the result."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

NAME, UID, GID = "tf-image-test", 1234, 1235
WEB = ("/", "/static/vendor/vue.js", "/static/vendor/sortable.js", "/static/vendor/tailwind.css", "/static/vendor/fonts.css", "/static/themes/dark.css", "/static/locales.js",
       "/static/vendor/fonts/inter-latin-wght-normal.woff2", "/static/vendor/fonts/inter-latin-ext-wght-normal.woff2",
       "/static/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2", "/static/vendor/fonts/jetbrains-mono-latin-ext-wght-normal.woff2")
bad = []


def check(label, cond, detail=""):
    print(("OK   " if cond else "FAIL ") + label + (f" – {detail}" if not cond and detail != "" else ""), flush=True)
    if not cond:
        bad.append(label)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error title=image::{label} {str(detail)[:600]}".replace("\n", "%0A"), flush=True)
    return cond


def run(*cmd, ok=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if ok and r.returncode:
        raise SystemExit(f"{' '.join(cmd)[:200]}\n{r.stdout[-1500:]}{r.stderr[-1500:]}")
    return r.stdout.strip()


class Web:
    state = "/api/state"

    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __call__(self, path, body=None):
        rq = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"} if body is not None else {})
        with self.op.open(rq, timeout=30) as r:
            data = r.read()
            return json.loads(data) if "json" in (r.headers.get("Content-Type") or "") else data

    def until(self, cond, wait):
        end = time.time() + wait
        while time.time() < end:
            try:
                s = self(self.state)
                if cond(s):
                    return s
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(0.3)
        return None


def film(work, name, seconds):
    p, v, a, b = (os.path.join(work, x) for x in (name, "v.mkv", "a.ac3", "b.ac3"))
    ff = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i"]
    run(*ff, "testsrc=size=320x180:rate=24", "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", v)
    for f, hz in ((a, 300), (b, 500)):
        run(*ff, f"sine=frequency={hz}:sample_rate=48000", "-t", str(seconds), "-ac", "6", "-c:a", "ac3", "-b:a", "448k", f)
    run("mkvmerge", "-q", "-o", p, v, "--language", "0:eng", b, "--language", "0:cze", "--sync", "0:8000", a)
    for x in (v, a, b):
        os.remove(x)
    return p


def starts(path):
    """Time of the first packet of every audio track."""
    out = []
    for i in (1, 2):
        j = json.loads(run("ffprobe", "-v", "error", "-select_streams", str(i), "-read_intervals", "%+20", "-show_entries", "packet=pts_time", "-of", "json", path))
        out.append(float(j["packets"][0]["pts_time"]) if j["packets"] else None)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--machine", help="what uname -m must say in the container")
    ap.add_argument("--work", default="/tmp/tf-image-test")
    ap.add_argument("--port", type=int, default=8484)
    ap.add_argument("--network", help="host, where Docker has no bridge")
    a = ap.parse_args()
    data, media, sources = (os.path.join(a.work, x) for x in ("data", "media", "sources"))
    inside = lambda *cmd: run("docker", "run", "--rm", "--entrypoint", cmd[0], "-v", f"{a.work}:/work", *(["--network", a.network] if a.network else []), a.image, *cmd[1:])   # noqa: E731
    if os.path.isdir(a.work):                              # files of the last run belong to another user
        inside("rm", "-rf", "/work/data", "/work/media", "/work/sources")
    os.makedirs(os.path.join(media, "Movies"))
    os.makedirs(data)
    os.makedirs(os.path.join(sources, "Downloads"))
    one = film(a.work, "one.mkv", 60)
    long = film(a.work, "long.mkv", 1200)
    for src, name in ((one, "First (2001) ěšč.mkv"), (one, "Second (2002).mkv"), (long, "Long (2003).mkv")):
        shutil.copy(src, os.path.join(media, "Movies", name))
    shutil.copy(one, os.path.join(sources, "Downloads", "first.cz.mkv"))
    inside("chown", "-R", f"{UID}:{GID}", "/work/media")
    web = Web(a.port)
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)

    def start(*env):
        net = ["--network", a.network] if a.network else ["-p", f"{a.port}:{a.port}"]
        run("docker", "run", "-d", "--name", NAME, *net, "-e", f"TRACKFORGE_PORT={a.port}", *[x for e in env for x in ("-e", e)], "-v", f"{data}:/data", "-v", f"{media}:/media", "-v", f"{sources}:/sources:ro", a.image)
        t = time.time()
        s = web.until(lambda s: s["tools"]["ready"] and s["storage"]["known"], 60)
        return check(f"the server and its tools are ready ({time.time() - t:.1f} s)", s, run("docker", "logs", NAME, ok=False)[-1500:]) and s
    try:
        s = start(f"PUID={UID}", f"PGID={GID}")
        if not s:
            return 1
        check("the tools are the set of this version, from the image", s["tools"]["verified"] and s["tools"]["set"] == s["tools"]["wanted"], s["tools"])
        if a.machine:
            m = run("docker", "exec", NAME, "uname", "-m")
            check(f"the image is for {a.machine}", m == a.machine, m)
        who = run("docker", "exec", NAME, "sh", "-c", "for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline 2>/dev/null | grep -q '^python -m trackforge_web' && stat -c %u:%g $p; done | sort -u")
        check("the server does not run as root", who == f"{UID}:{GID}", who)
        missing = [p for p in WEB if len(web(p)) < 500]
        check("the pages and their libraries are complete", not missing, missing)
        check("the check of the container's health passes", subprocess.run(["docker", "exec", NAME, *json.loads(run("docker", "inspect", "-f", "{{json .Config.Healthcheck.Test}}", a.image))[1:]]).returncode == 0)
        web("/api/library/check", {})
        web.until(lambda s: not s["check"]["running"], 60)
        films = {f["name"]: f for f in web("/api/library?limit=50")["rows"]}
        check("three films with a late track are found", len(films) == 3 and all(f["state"] == "fix" for f in films.values()), films)
        first, second, big = (next(f for n, f in films.items() if n.startswith(x)) for x in ("First", "Second", "Long"))
        web("/api/library/queue", {"films": [first["id"]], "in_place": False})
        web("/api/library/queue", {"films": [second["id"]], "in_place": True})
        web.until(lambda s: s["jobs"]["COMPLETED"] == 2, 120)
        done = web("/api/done")["rows"]
        check("both are repaired: into a new file and in place", len(done) == 2 and all(j["outcome"] == "fixed" for j in done), (done, web("/api/queue")))
        new, over = os.path.join(media, "Movies", "First (2001) ěšč.fixed.mkv"), os.path.join(media, "Movies", "Second (2002).mkv")
        check("the Czech track now begins at zero", os.path.exists(new) and all(x is not None and x < 0.1 for x in starts(new) + starts(over)), [starts(p) for p in (new, over) if os.path.exists(p)])
        check("the results belong to the same user", all((os.stat(p).st_uid, os.stat(p).st_gid) == (UID, GID) for p in (new, over)))
        # a dub from the folder with sources; the films are only tones, so its delay is set by hand
        i = web("/api/dubs", {"good": first["path"] if "path" in first else "/media/Movies/First (2001) ěšč.mkv", "dub": "/sources/Downloads/first.cz.mkv"})["id"]
        view = lambda: web(f"/api/dubs/{i}")                                                  # noqa: E731
        end = time.time() + 120
        while time.time() < end and view()["state"] in ("reading", "measuring"):
            time.sleep(0.4)
        web("/api/settings", {"values": {"langs": ["cze"]}})
        web(f"/api/dubs/{i}", {"manual": {"tempo": 1, "delay_ms": 250}})
        check("a picture and a sound of both films", len(web(f"/api/dubs/{i}/frame?side=dub&t=20&width=320")) > 500 and len(web(f"/api/dubs/{i}/sound?t=20&seconds=5&mode=both")) > 100000)
        web("/api/dubs/action", {"ids": [i], "action": "queue", "confirm": True})
        web.until(lambda s: s["jobs"]["COMPLETED"] == 3, 60)
        out = os.path.join(media, "Movies", "First (2001) ěšč.dub.mkv")
        kinds = [x["codec_type"] for x in json.loads(run("ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", out))["streams"]] if os.path.exists(out) else []
        check("a dub is added, the folder with sources stays as it was", kinds.count("audio") >= 2 and os.stat(out).st_uid == UID and os.listdir(os.path.join(sources, "Downloads")) == ["first.cz.mkv"], (kinds, view()["state"], view()["why"]))
        web("/api/settings", {"values": {"lang": "cs"}})
        web("/api/library/queue", {"films": [big["id"]], "in_place": True})
        check("a longer repair runs", web.until(lambda s: s["jobs"]["RUNNING"] == 1, 20))
        time.sleep(1.5)
        t = time.time()
        run("docker", "stop", NAME)
        took, code = time.time() - t, int(run("docker", "inspect", "-f", "{{.State.ExitCode}}", NAME))
        check("the container ends before Docker would kill it", took < 9.5 and code != 137, f"{took:.1f} s, code {code}")
        parts = [f for f in os.listdir(os.path.join(media, "Movies")) if f.endswith(".part")]
        check("nothing unfinished stays", not parts, parts)
        log = subprocess.run(["docker", "logs", NAME], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
        check("no error in the log of the container", "Traceback" not in log, log[-1500:])
        run("docker", "rm", "-f", NAME)

        # another user than last time (here root, as without PUID): settings stay, the film keeps its owner
        s = start()
        if s:
            check("settings and jobs survived", s["settings"]["lang"] == "cs", s["settings"])
            s = web.until(lambda s: s["jobs"]["COMPLETED"] == 4, 180)
            p = os.path.join(media, "Movies", "Long (2003).mkv")
            check("the interrupted repair went on by itself and is finished", s and starts(p)[1] < 0.1, web("/api/queue"))
            check("… as root the film still belongs to its user", (os.stat(p).st_uid, os.stat(p).st_gid) == (UID, GID), os.stat(p))
    finally:
        print("--- log of the container\n" + subprocess.run(["docker", "logs", "--tail", "30", NAME], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout, flush=True)
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    print(f"== image: {'FAIL ' + str(len(bad)) if bad else 'OK'}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
