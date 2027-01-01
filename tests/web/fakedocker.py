"""A small Docker and a small registry for t44: a container is a process of this computer, an image a folder with the program and its labels.
It knows only what trackforge_web/container.py and exchange.py ask for, but does it for real: the program is started, stopped and asked."""
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import signal
import socketserver
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse

VERSION = "org.opencontainers.image.version"
PYTHON = {"python": sys.executable, "python3": sys.executable}


def digest(text):
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class Remote:
    """ghcr.io in small: a public image for two processors. The version is found only the way a real registry tells it."""

    def __init__(self):
        self.tags, self.blobs, self.asked, self.wrong, self.down = {}, {}, [], [], False
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body=b"", **heads):
                self.send_response(code)
                for k, v in {"Content-Length": str(len(body)), **{k.replace("_", "-"): v for k, v in heads.items()}}.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def do_GET(self):
                me.asked.append((self.command, self.path))
                if me.down:
                    return self.send(503)
                if self.path.startswith("/token"):
                    return self.send(200, json.dumps({"token": "abc"}).encode())
                if self.path.startswith("/files/"):
                    if self.headers.get("Authorization"):
                        me.wrong.append("the token was sent to the place of the files")
                    return self.send(200, me.blobs[self.path[7:]])
                if self.headers.get("Authorization") != "Bearer abc":
                    return self.send(401, WWW_Authenticate=f'Bearer realm="http://{me.host}/token",service="test",scope="repository:maseklab/trackforge:pull"')
                m = re.fullmatch(r"/v2/maseklab/trackforge/(manifests|blobs)/(.+)", self.path)
                if not m:
                    return self.send(404)
                if m[1] == "blobs":
                    return self.send(307, Location=f"http://{me.host}/files/{m[2]}")
                d = me.tags.get(m[2], m[2])
                return self.send(200, me.blobs[d], Docker_Content_Digest=d) if d in me.blobs else self.send(404)

            do_HEAD = do_GET
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.http.daemon_threads = True
        self.host = f"127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def _put(self, data):
        text = json.dumps(data)
        self.blobs[digest(text)] = text.encode()
        return digest(text)

    def publish(self, tag, image):
        """The image of a tag is another one from now on; returns its digest."""
        cfg = self._put({"config": {"Labels": image["Config"]["Labels"]}, "id": image["Id"]})
        other = self._put({"config": {"Labels": {VERSION: "0.0.1"}}})
        one = {a: self._put({"schemaVersion": 2, "config": {"digest": c}, "layers": []}) for a, c in (("amd64", cfg), ("arm64", cfg), ("s390x", other))}
        self.tags[tag] = self._put({"schemaVersion": 2, "manifests": [{"digest": d, "platform": {"architecture": a, "os": "linux"}} for a, d in sorted(one.items(), reverse=True)]})
        self.images = {**getattr(self, "images", {}), self.tags[tag]: image}
        return self.tags[tag]


class Docker:
    def __init__(self, work, remote):
        self.sock, self.work, self.remote = os.path.join(work, "docker.sock"), work, remote
        self.images, self.boxes, self.execs, self.log = {}, {}, {}, []
        if os.path.exists(self.sock):
            os.remove(self.sock)
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, code, body=b"", kind="application/json"):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD" and body:
                    self.wfile.write(body)

            def do_ANY(self):
                u = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                path = urllib.parse.unquote(u.path)
                if path.startswith("/images/create"):
                    return me.pull(self, q)
                me.log.append((self.command, path))
                try:
                    code, body = me.answer(self.command, path, q, raw)
                except KeyError as e:
                    code, body = 404, {"message": f"no such thing: {e}"}
                self.send(code, body, "application/json" if not isinstance(body, bytes) else "application/octet-stream")

            do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_ANY

        class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True
        self.http = S(self.sock, H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    # --- images
    def image(self, tree, version, env=(), labels=None):
        i = digest(tree + version)
        return {"Id": i, "RepoTags": [], "RepoDigests": [], "tree": tree, "Config": {
            "Labels": {VERSION: version, "org.opencontainers.image.title": "TrackForge", **(labels or {})}, "Env": ["PYTHONUTF8=1", "TRACKFORGE_CONTAINER=1", *env], "Cmd": None,
            "Entrypoint": ["python", "-m", "trackforge_web"], "WorkingDir": "/app", "StopSignal": "SIGTERM", "Healthcheck": {"Test": ["CMD", "true"]}}}

    def add(self, image, tag, d=""):
        for x in self.images.values():
            x["RepoTags"] = [t for t in x["RepoTags"] if t != tag]
        image = self.images.setdefault(image["Id"], image)
        image["RepoTags"].append(tag)
        if d:
            image["RepoDigests"] = [tag.rpartition(":")[0] + "@" + d]
        return image

    def find_image(self, ref):
        for x in self.images.values():
            if ref in (x["Id"], *x["RepoTags"]):
                return x
        raise KeyError(ref)

    def pull(self, h, q):
        self.log.append(("PULL", q["fromImage"] + ":" + q["tag"]))
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.send_header("Connection", "close")
        h.end_headers()
        h.close_connection = True

        def say(**k):
            h.wfile.write(json.dumps(k).encode() + b"\r\n")
            h.wfile.flush()
        say(status="Pulling from maseklab/trackforge", id=q["tag"])
        for n in range(1, 6):
            for layer in ("aaa", "bbb"):
                say(status="Downloading", id=layer, progressDetail={"current": n * 20, "total": 100})
            time.sleep(0.12)
        for layer in ("aaa", "bbb"):
            say(status="Pull complete", id=layer, progressDetail={})
        d = self.remote.tags.get(q["tag"])
        if d is None:
            return say(error="manifest unknown")
        self.add(self.remote.images[d], q["fromImage"] + ":" + q["tag"], d)
        return say(status="Status: Downloaded newer image")

    # --- containers
    def find(self, name):
        for i, b in self.boxes.items():
            if name == i or i.startswith(name) and len(name) >= 12 or b["Name"] == "/" + name:
                return b
        raise KeyError(name)

    def create(self, name, spec, **more):
        img = self.find_image(spec["Image"])
        if any(b["Name"] == "/" + name for b in self.boxes.values()):
            return 409, {"message": f'Conflict. The container name "/{name}" is already in use'}
        i = hashlib.sha256(f"{name}{time.time_ns()}".encode()).hexdigest()
        ic, hc = img["Config"], spec.get("HostConfig") or {}
        cfg = {**{k: v for k, v in ic.items() if k not in ("Env", "Labels")}, **{k: v for k, v in spec.items() if k not in ("HostConfig", "NetworkingConfig", "Env", "Labels")},
               "Env": [*(spec.get("Env") or []), *[x for x in ic["Env"] if x.split("=")[0] not in [y.split("=")[0] for y in spec.get("Env") or []]]],
               "Labels": {**ic["Labels"], **(spec.get("Labels") or {})}, "Hostname": spec.get("Hostname") or i[:12]}
        mounts = [{"Type": "bind", "Source": x.split(":")[0], "Destination": x.split(":")[1], "RW": not x.endswith(":ro")} for x in hc.get("Binds") or []]
        self.boxes[i] = {"Id": i, "Name": "/" + name, "Image": img["Id"], "Config": cfg, "HostConfig": hc, "Mounts": mounts, "RestartCount": 0, "State": {"Running": False, "ExitCode": 0},
                         "NetworkSettings": {"Networks": dict((spec.get("NetworkingConfig") or {}).get("EndpointsConfig") or {hc.get("NetworkMode", "host"): {}})}, "proc": None, "out": b"", **more}
        return 201, {"Id": i, "Warnings": []}

    def start(self, b):
        if b["proc"] and b["proc"].poll() is None:
            return 304, b""
        if not b["Config"]["Entrypoint"]:
            b["State"] = {"Running": True, "ExitCode": 0}
            return 204, b""
        cmd = [*b["Config"]["Entrypoint"], *(b["Config"].get("Cmd") or [])]
        env = {**os.environ, **dict(x.split("=", 1) for x in b["Config"]["Env"]), "HOSTNAME": b["Config"]["Hostname"], "PYTHONDONTWRITEBYTECODE": "1"}
        if any(m["Destination"].endswith("docker.sock") for m in b["Mounts"]):
            env["TF_SOCK"] = self.sock
        b["file"] = os.path.join(self.work, b["Name"][1:] + "-" + b["Id"][:6] + ".log")
        b["proc"] = subprocess.Popen([PYTHON.get(cmd[0], cmd[0]), *cmd[1:]], cwd=self.images[b["Image"]]["tree"], env=env, stdout=open(b["file"], "ab"), stderr=subprocess.STDOUT)
        b["State"] = {"Running": True, "ExitCode": 0}
        if b["HostConfig"].get("AutoRemove"):
            threading.Thread(target=lambda: (b["proc"].wait(), self.boxes.pop(b["Id"], None)), daemon=True).start()
        return 204, b""

    def look(self, b):
        p = b["proc"]
        if p and p.poll() is not None:
            b["State"] = {"Running": False, "ExitCode": p.returncode}
        return {k: v for k, v in b.items() if k not in ("proc", "out", "file")}

    def answer(self, method, path, q, raw):
        body = json.loads(raw) if raw and raw[:1] == b"{" else {}
        if path == "/_ping":
            return 200, b"OK"
        if path == "/containers/json":
            return 200, [{"Id": b["Id"], "Image": b["Config"]["Image"], "Labels": b["Config"]["Labels"], "Names": [b["Name"]]} for b in list(self.boxes.values()) if self.look(b)["State"]["Running"]]
        if path == "/containers/create":
            return self.create(q["name"], body)
        m = re.fullmatch(r"/containers/([^/]+)(?:/(\w+))?", path)
        if m:
            b, what = self.find(m[1]), m[2]
            if method == "DELETE":
                self.end(b, 0)
                self.boxes.pop(b["Id"], None)
                return 204, b""
            if what == "json":
                return 200, self.look(b)
            if what == "archive":
                inside = any(q["path"].startswith(x["Destination"]) for x in b["Mounts"])
                if method == "HEAD":
                    return (200 if inside and os.path.exists(q["path"]) else 404), b""
                if not inside:
                    return 404, {"message": "no such path"}
                with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                    t.extractall(q["path"], filter="data")
                return 200, b""
            if what == "start":
                return self.start(b)
            if what == "stop":
                return self.end(b, int(q.get("t", 10)))
            if what == "kill":
                return self.end(b, 0)
            if what == "wait":
                return 200, {"StatusCode": b["proc"].wait()}
            if what == "rename":
                b["Name"] = "/" + q["name"]
                return 204, b""
            if what == "logs":
                data = open(b["file"], "rb").read() if b.get("file") else b""
                return 200, b"".join(b"\x01\x00\x00\x00" + len(x).to_bytes(4, "big") + x for x in data.splitlines(True)[-int(q["tail"]):])
            if what == "exec":
                i = digest(str(time.time_ns()))[7:]
                self.execs[i] = {"cmd": body["Cmd"], "box": b}
                return 201, {"Id": i}
        m = re.fullmatch(r"/exec/([^/]+)/(start|json)", path)
        if m:
            e = self.execs[m[1]]
            if m[2] == "json":
                return 200, {"Running": False, "ExitCode": e["rc"]}
            env = {**os.environ, **dict(x.split("=", 1) for x in e["box"]["Config"]["Env"])}
            e["rc"] = subprocess.run([PYTHON.get(e["cmd"][0], e["cmd"][0]), *e["cmd"][1:]], env=env, capture_output=True).returncode
            return 200, b""
        m = re.fullmatch(r"/images/(.+?)(?:/(json))?", path)
        if m:
            x = self.find_image(m[1])
            if method == "DELETE":
                if any(b["Image"] == x["Id"] for b in self.boxes.values()):
                    return 409, {"message": "image is being used"}
                del self.images[x["Id"]]
                return 200, []
            return 200, {k: v for k, v in x.items() if k != "tree"}
        m = re.fullmatch(r"/networks/(.+)/connect", path)
        if m:
            self.find(body["Container"])["NetworkSettings"]["Networks"][m[1]] = body["EndpointConfig"]
            return 200, b""
        raise KeyError(path)

    def end(self, b, wait):
        p = b["proc"]
        if p and p.poll() is None:
            p.send_signal(signal.SIGTERM if wait else signal.SIGKILL)
            try:
                p.wait(wait or 10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        b["State"] = {"Running": False, "ExitCode": p.returncode if p else 0}
        return 204, b""

    def close(self):
        for b in list(self.boxes.values()):
            self.end(b, 0)
        self.http.shutdown()


def tree(repo, out, version, change=None):
    """The program as another version. change(folder) makes a broken one."""
    shutil.rmtree(out, ignore_errors=True)
    for d in ("trackforge_core", "trackforge_web", "web"):
        shutil.copytree(os.path.join(repo, d), os.path.join(out, d), ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("VERSION", "CHANGELOG.md", "LICENSE", "THIRD-PARTY-NOTICES.md"):
        shutil.copy(os.path.join(repo, f), out)
    with open(os.path.join(out, "VERSION"), "w", encoding="utf-8") as fh:
        fh.write(version + "\n")
    p = os.path.join(out, "trackforge_core", "__init__.py")
    with open(p, encoding="utf-8") as fh:
        text = re.sub(r'__version__ = "[^"]+"', f'__version__ = "{version}"', fh.read())
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    if change:
        change(out)
    return out
