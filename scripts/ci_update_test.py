#!/usr/bin/env python3
"""Tries with a real Docker that a container of this image exchanges itself for a newer one (workflow Build): an update that fails would
leave people with a version that can no longer be repaired by another update.

  python scripts/ci_update_test.py --image trackforge:ci [--work folder]

1  host network, as in docker-compose.yml: a newer version is found in a registry, downloaded, tried out and exchanged by itself
2  a version that ends after the start: the one before is back
3  networks of its own, a published port and an alias stay after the exchange

It makes its own registry on this computer (push and pull of Docker), so nothing is published and nothing is downloaded."""
import argparse
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

from ci_image_test import Web, bad, check, run

NAME, NET, UID, GID = "tf-update-test", "tf-update-net", 1234, 1235
LABEL = "org.opencontainers.image.version"


class Registry:
    """What docker push and docker pull need. Layers are files."""

    def __init__(self, folder):
        os.makedirs(folder)
        kinds, me = {}, self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def answer(self, code, size=0, **heads):
                self.send_response(code)
                for k, v in {"Content-Length": size, **{k.replace("_", "-"): v for k, v in heads.items()}}.items():
                    self.send_header(k, str(v))
                self.end_headers()

            def body(self, fh):
                """The body of a request into a file, also in pieces without a known length."""
                if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
                    while True:
                        n = int(self.rfile.readline().split(b";")[0], 16)
                        left = n
                        while left:
                            x = self.rfile.read(min(left, 1 << 20))
                            left -= len(x)
                            fh.write(x)
                        self.rfile.readline()
                        if not n:
                            return
                left = int(self.headers.get("Content-Length") or 0)
                while left:
                    x = self.rfile.read(min(left, 1 << 20))
                    left -= len(x)
                    fh.write(x)

            def file(self, name):
                return os.path.join(folder, re.sub(r"\W", "_", name))

            def do_GET(self):
                m = re.fullmatch(r"/v2/(.+)/(manifests|blobs)/([^/]+)", self.path)
                p = m and self.file(m[3] if m[3].startswith("sha256:") else f"tag {m[1]} {m[3]}")
                if self.path == "/v2/":
                    return self.answer(200)
                if not m or not os.path.exists(p):
                    return self.answer(404)
                digest = m[3] if m[3].startswith("sha256:") else open(p, encoding="utf-8").read()
                p = self.file(digest)
                self.answer(200, os.path.getsize(p), Content_Type=kinds.get(digest, "application/octet-stream"), Docker_Content_Digest=digest)
                if self.command == "GET":
                    with open(p, "rb") as fh:
                        shutil.copyfileobj(fh, self.wfile)
                return None

            do_HEAD = do_GET

            def do_POST(self):
                self.body(open(os.devnull, "wb"))
                self.answer(202, Location=self.path.split("?")[0].rstrip("/") + "/" + uuid.uuid4().hex, Range="0-0")

            def do_PATCH(self):
                p = self.file(self.path.split("?")[0].rsplit("/", 1)[1])
                with open(p, "ab") as fh:
                    self.body(fh)
                self.answer(202, Location=self.path, Range=f"0-{os.path.getsize(p) - 1}")

            def do_PUT(self):
                m = re.fullmatch(r"/v2/(.+)/manifests/([^/]+)", self.path)
                p = self.file(uuid.uuid4().hex if m else self.path.split("?")[0].rsplit("/", 1)[1])
                with open(p, "ab") as fh:
                    self.body(fh)
                with open(p, "rb") as fh:
                    digest = "sha256:" + hashlib.file_digest(fh, "sha256").hexdigest()
                os.replace(p, self.file(digest))
                if m:
                    kinds[digest] = self.headers.get("Content-Type")
                    if not m[2].startswith("sha256:"):
                        with open(self.file(f"tag {m[1]} {m[2]}"), "w", encoding="utf-8") as fh:
                            fh.write(digest)
                self.answer(201, Docker_Content_Digest=digest, Location=self.path)
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.http.daemon_threads = True
        me.host = f"127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


def variant(image, ref, version, work, broken=False):
    """The image as another version, pushed under the tag."""
    c, d = run("docker", "create", image), os.path.join(work, "variant")
    os.makedirs(d, exist_ok=True)
    try:
        for name, old, new in [("trackforge_core/__init__.py", r'__version__ = "[^"]+"', f'__version__ = "{version}"'), ("VERSION", r".+", version)] + (
                [("trackforge_web/app.py", r"(?m)^def start\(\):$", "def start():\n    raise RuntimeError('cannot start here')")] if broken else []):
            p = os.path.join(d, os.path.basename(name))
            run("docker", "cp", f"{c}:/app/{name}", p)
            with open(p, encoding="utf-8") as fh:
                text, n = re.subn(old, new, fh.read(), count=1)
            assert n == 1, name
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.chmod(p, 0o644)
            run("docker", "cp", p, f"{c}:/app/{name}")
        i = run("docker", "commit", "--change", f"LABEL {LABEL}={version}", c, ref)
        run("docker", "push", "-q", ref)
    finally:
        run("docker", "rm", "-f", c)
    return i


def facts(name):
    return json.loads(run("docker", "inspect", name))[0]


def ours():
    """Containers this test made: TrackForge, the ones before it and the helpers."""
    return set(run("docker", "ps", "-aq", "--filter", "label=trackforge.role").split()) | set(run("docker", "ps", "-aq", "--filter", f"name={NAME}").split())


def alone(wait=60):
    """Is only one of them left? The helper watches the new version for a while before it clears up."""
    end = time.time() + wait
    while time.time() < end and len(ours()) > 1:
        time.sleep(1)
    return len(ours()) == 1


def clear():
    left = ours()
    if left:
        subprocess.run(["docker", "rm", "-f", *left], capture_output=True)
    subprocess.run(["docker", "network", "rm", NET, NET + "2"], capture_output=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--work", default="/tmp/tf-update-test")
    ap.add_argument("--port", type=int, default=18484)
    a = ap.parse_args()
    if os.path.isdir(a.work):                              # files of the last run belong to another user
        run("docker", "run", "--rm", "--network", "none", "--entrypoint", "rm", "-v", f"{a.work}:/work", a.image, "-rf", "/work/data", "/work/data2")
        shutil.rmtree(a.work)
    data, media = os.path.join(a.work, "data"), os.path.join(a.work, "media")
    os.makedirs(data)
    os.makedirs(media)
    reg = Registry(os.path.join(a.work, "registry"))
    ref = f"{reg.host}/maseklab/trackforge:dev"
    clear()
    was = run("docker", "image", "inspect", "-f", '{{index .Config.Labels "' + LABEL + '"}}', a.image)
    Web.state = "/api/state?hidden=1"                      # nobody looks at the pages, otherwise it would wait
    web = Web(a.port)
    sock = ["-v", "/var/run/docker.sock:/var/run/docker.sock"]
    now = lambda s: s["container"] or {}                                                     # noqa: E731
    try:
        run("docker", "tag", a.image, ref)
        run("docker", "push", "-q", ref)
        run("docker", "run", "-d", "--name", NAME, "--network", "host", "--restart", "unless-stopped", "--label", "com.docker.compose.image=x", "--label", "mine=1", "-e", f"PUID={UID}", "-e", f"PGID={GID}",
            "-e", f"TRACKFORGE_PORT={a.port}", "-e", "TRACKFORGE_UPDATE_FIRST=1", "-e", "TRACKFORGE_UPDATE_IDLE=2", "-v", f"{data}:/data", "-v", f"{media}:/media/Films", *sock, ref)
        s = web.until(lambda s: now(s)["checked"] and not now(s)["state"], 90)
        check("the newest version: nothing to do", s and not now(s)["version"] and not now(s)["why"] and not now(s)["error"], s and now(s))
        first = facts(NAME)
        new = variant(a.image, ref, "9.0.0", a.work)
        web("/api/update", {"action": "check"})
        t = time.time()
        s = web.until(lambda s: s["version"] == "9.0.0", 180)
        check(f"it exchanged itself for the newer version ({time.time() - t:.0f} s)", s, [web.until(lambda s: True, 5), run("docker", "logs", NAME, ok=False)[-1500:]])
        s = web.until(lambda s: (now(s)["last"] or {}).get("ok"), 30)
        check("and says so", s and now(s)["last"]["from"] == was and now(s)["last"]["to"] == "9.0.0", s and now(s))
        left = not alone()
        d = facts(NAME)
        c, h = d["Config"], d["HostConfig"]
        check("the same container otherwise", d["Id"] != first["Id"] and h["NetworkMode"] == "host" and h["RestartPolicy"]["Name"] == "unless-stopped" and sorted(h["Binds"]) == sorted(first["HostConfig"]["Binds"])
              and c["Labels"]["mine"] == "1" and c["Labels"][LABEL] == "9.0.0" and c["Labels"]["com.docker.compose.image"] == d["Image"] and f"PUID={UID}" in c["Env"] and c["Entrypoint"] == first["Config"]["Entrypoint"],
              [d["Image"], new, c["Labels"], c["Env"]])
        check("nothing is left of the exchange", not left, run("docker", "ps", "-a"))
        check("the files still belong to the user of the films", all(os.path.exists(p) and os.stat(p).st_uid == UID for p in (os.path.join(data, x) for x in ("trackforge.db", "update", "backup"))), run("ls", "-la", data))

        variant(a.image, ref, "9.0.1", a.work, broken=True)
        web("/api/update", {"action": "check"})
        s = web.until(lambda s: (now(s)["last"] or {}).get("ok") is False, 180)
        check("a version that does not start: the one before is back and says why", s and s["version"] == "9.0.0" and facts(NAME)["Id"] == d["Id"] and "cannot start here" in now(s)["last"]["detail"],
              [s and now(s), run("docker", "ps", "-a")])
        check("and nothing is left of the attempt", alone(), run("docker", "ps", "-a"))
        run("docker", "rm", "-f", NAME)

        # 127.0.0.1 is the container itself here, so it cannot ask our registry: the exchange is ordered from inside
        name, port = NAME + "2", a.port + 1
        run("docker", "network", "create", NET)
        run("docker", "network", "create", NET + "2")
        run("docker", "tag", a.image, ref)
        run("docker", "run", "-d", "--name", name, "--network", NET, "--network-alias", "films", "-p", f"{port}:8484", "-e", f"PUID={UID}", "-v", f"{os.path.join(a.work, 'data2')}:/data", *sock, ref)
        run("docker", "network", "connect", "--alias", "second", NET + "2", name)
        web = Web(port)
        web.until(lambda s: s["tools"]["ready"], 90)
        before = facts(name)
        i = variant(a.image, ref, "9.0.0", a.work)
        code = f"from trackforge_web import container as k; k._ready.update(ref={ref!r}, id=k.image({ref!r})['Id'], version='9.0.0', digest='', at=0); k.swap()"
        run("docker", "exec", name, "python", "-c", code)
        s = web.until(lambda s: s["version"] == "9.0.0", 120)
        check("a container in its own networks is exchanged too", s, [i, run("docker", "ps", "-a")])
        after = facts(name)
        nets = {n: [x for x in v["Aliases"] or [] if x in ("films", "second")] for n, v in after["NetworkSettings"]["Networks"].items()}
        check("its networks, aliases and port stay", nets == {NET: ["films"], NET + "2": ["second"]} and after["HostConfig"]["PortBindings"] == before["HostConfig"]["PortBindings"], [nets, after["HostConfig"]["PortBindings"]])
        check("and nothing is left here either", alone(), run("docker", "ps", "-a"))
    finally:
        for n in (NAME, NAME + "2"):
            r = subprocess.run(["docker", "logs", "--tail", "40", n], capture_output=True, text=True)
            if bad and not r.returncode:
                print(f"--- {n}\n{r.stdout}{r.stderr}")
        clear()
    print("failed: " + ", ".join(bad) if bad else "the image can update itself")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
