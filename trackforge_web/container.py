"""TrackForge in a container keeps itself up to date: it looks for a newer image of its own tag (ghcr.io), lets Docker download it, tries
it out in a container without a network and waits until nothing is being made. The exchange itself is done by exchange.py; when the
new version does not answer, the old one comes back and the new one is left alone for a day. The way is that of HB Cluster
(workers/docker_selfupdate.py).

It needs /var/run/docker.sock in the container. Without it the page only says that there is a newer version."""
import copy
import http.client
import json
import os
import platform
import re
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, exchange, live, logs, settings, texts

SOCK = exchange.SOCK
VERSION = "org.opencontainers.image.version"
COMPOSE = "com.docker.compose.image"              # Compose keeps the id of the image there; Arcane and Portainer look for it
ROLE = "trackforge.role"                          # our helper containers
CHANNELS = ("latest", "dev")
EVERY = 1800                                      # s between looking for a newer image (one question without a download)
AGAIN = 24 * 3600                                 # a version that did not start is not tried again before
VERIFY = int(os.environ.get("TRACKFORGE_UPDATE_VERIFY") or 120)                   # s for the first answer of the new version
ACCEPT = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))
CHECK = ["python", "-c", "import os, urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('TRACKFORGE_PORT', '8484'), timeout=5)"]
OK = "TF-SELFTEST-OK"
BACKUPS = 3
ON = os.environ.get("TRACKFORGE_CONTAINER") == "1" and not config.DESKTOP       # set by our image
PUBLIC = os.environ.get("TRACKFORGE_IMAGE") or "ghcr.io/maseklab/trackforge"    # where to ask when Docker cannot be used
DIR = os.path.join(config.DATA, "update")

# state: "" | checking | downloading | preparing | ready | exchanging – as in the Windows application (update.py)
_v = {"state": "", "version": "", "progress": 0.0, "error": "", "checked": 0.0, "last": None, "image": "", "why": ""}
_ready = {}                                       # the image that was tried out: ref, id, version
_seen = {"page": 0.0}
_known = {}                                       # digest of the tag → version, so the image is asked about only once
_wake = threading.Event()
_work = threading.Event()                         # the user wants it now


class Problem(Exception):
    """args[0]: code of the reason (upd_why_<code> in locales.js) or a sentence of Docker."""


# --- Docker ------------------------------------------------------------------------------------------
def ask(method, path, body=None, timeout=60):
    """(status, data) – JSON when the answer is one, otherwise text"""
    st, raw = exchange.ask(method, path, body, timeout=timeout)
    try:
        return st, json.loads(raw) if raw else None
    except ValueError:
        return st, raw.decode("utf-8", "replace")


def reachable():
    """"" | no_socket (not connected) | no_rights (the user of the server may not use it) | no_answer"""
    if not os.path.exists(SOCK):
        return "no_socket"
    if not os.access(SOCK, os.R_OK | os.W_OK):
        return "no_rights"
    return "" if ask("GET", "/_ping", timeout=5)[0] == 200 else "no_answer"


def _candidates():
    """Names this container may have: its id is in the paths of the files Docker puts into it, otherwise it is its host name."""
    out = []
    for path, pattern in (("/proc/self/mountinfo", r"([0-9a-f]{64})/(?:hostname|hosts|resolv\.conf)"), ("/proc/self/cgroup", r"([0-9a-f]{64})")):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                out += re.findall(pattern, fh.read())
        except OSError:
            continue
    return [x for x in dict.fromkeys(out + [os.environ.get("HOSTNAME", ""), socket.gethostname()]) if x]


def own():
    """docker inspect of this container. Proved by a file: with a host network the host name is that of the computer, and another container
    may be called the same."""
    mark = os.path.join(DIR, f"self-{os.getpid()}-{time.time_ns()}")
    os.makedirs(DIR, exist_ok=True)
    with open(mark, "w", encoding="utf-8"):
        pass
    try:
        st, rows = ask("GET", "/containers/json")
        others = [r["Id"] for r in rows if not (r.get("Labels") or {}).get(ROLE)] if st == 200 and isinstance(rows, list) else []
        for c in dict.fromkeys(_candidates() + others):
            c = urllib.parse.quote(c)
            if ask("HEAD", f"/containers/{c}/archive?path={urllib.parse.quote(mark)}", timeout=20)[0] == 200:
                st, d = ask("GET", f"/containers/{c}/json")
                if st == 200 and isinstance(d, dict) and d.get("Id"):
                    return d
    finally:
        os.remove(mark)
    raise Problem("no_self")


def image(ref):
    st, d = ask("GET", f"/images/{urllib.parse.quote(ref, safe=':/@')}/json")
    return d if st == 200 and isinstance(d, dict) else {}


def label(img):
    return str(((img.get("Config") or {}).get("Labels") or {}).get(VERSION) or "")


def split(ref):
    """ghcr.io/maseklab/trackforge:dev → (ghcr.io, maseklab/trackforge, dev); host "" = made on this computer or from Docker Hub"""
    ref = (ref or "").split("@")[0]
    first, _, rest = ref.partition("/")
    host, path = (first, rest) if rest and ("." in first or ":" in first or first == "localhost") else ("", ref)
    path, colon, tag = path.rpartition(":") if ":" in path.rsplit("/", 1)[-1] else (path, "", "latest")
    return host, path, tag


def obstacle(me):
    """Why this container cannot be exchanged, "" = nothing."""
    ref = (me.get("Config") or {}).get("Image") or ""
    host, _path, tag = split(ref)
    if not host:
        return "own_image"
    if tag not in CHANNELS or "@" in ref:
        return "pinned"                                   # the user chose one version
    if (me.get("HostConfig") or {}).get("AutoRemove"):
        return "auto_remove"                              # docker run --rm: there would be nothing to go back to
    data = os.path.normpath(config.DATA)
    kept = [m for m in me.get("Mounts") or [] if data == m.get("Destination") or data.startswith(str(m.get("Destination")).rstrip("/") + "/")]
    if not any(not (m.get("Type") == "volume" and re.fullmatch(r"[0-9a-f]{64}", m.get("Name") or "")) for m in kept):
        return "data_inside"                              # the database would end with the container
    return ""


# --- the registry -------------------------------------------------------------------------------------
class Registry:
    """Questions about an image to ghcr.io (or another registry); a public image needs no account."""

    def __init__(self, ref):
        self.host, self.path, self.tag = split(ref)
        self.base = ("http://" if re.match(r"(127\.|localhost)", self.host) else "https://") + self.host
        self.token = ""

    def ask(self, what, method="GET", again=True):
        rq = urllib.request.Request(f"{self.base}/v2/{self.path}/{what}", method=method, headers={"Accept": ACCEPT, "User-Agent": "TrackForge/" + config.VERSION})
        if self.token:
            rq.add_unredirected_header("Authorization", "Bearer " + self.token)      # the files lie elsewhere, the token is not for there
        try:
            with urllib.request.urlopen(rq, timeout=15) as r:
                return r.headers, r.read() if method == "GET" else b""
        except urllib.error.HTTPError as e:
            if e.code != 401 or not again:
                raise
            f = dict(re.findall(r'(\w+)="([^"]*)"', e.headers.get("WWW-Authenticate") or ""))
        q = urllib.parse.urlencode({"service": f.get("service", ""), "scope": f.get("scope") or f"repository:{self.path}:pull"})
        with urllib.request.urlopen(urllib.request.Request(f"{f['realm']}?{q}", headers={"User-Agent": "TrackForge/" + config.VERSION}), timeout=15) as r:
            d = json.loads(r.read())
        self.token = d.get("token") or d.get("access_token") or ""
        return self.ask(what, method, False)

    def digest(self):
        return self.ask("manifests/" + self.tag, "HEAD")[0].get("Docker-Content-Digest", "")

    def version(self):
        """Version of the image of this tag for this processor."""
        m = json.loads(self.ask("manifests/" + self.tag)[1])
        if "manifests" in m:
            mine = {"aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "amd64")
            pick = next((x for x in m["manifests"] if (x.get("platform") or {}).get("architecture") == mine), None)
            if pick is None:
                raise Problem("no_platform")
            m = json.loads(self.ask("manifests/" + pick["digest"])[1])
        return str(((json.loads(self.ask("blobs/" + m["config"]["digest"])[1]).get("config") or {}).get("Labels") or {}).get(VERSION) or "")


def newer(version, digest, mine):
    """Is the image of the tag another one than that this container runs from? mine: its inspect. The same version built once more counts too."""
    a, b = config.version_key(version), config.version_key(config.VERSION)
    here = [x.split("@")[-1] for x in mine.get("RepoDigests") or []]
    return a > b or a == b and bool(digest and here) and digest not in here


# --- getting the new image ready -----------------------------------------------------------------------
def pull(ref):
    """docker pull with progress. Raises Problem."""
    host, path, tag = split(ref)
    c = exchange.Docker(timeout=900)
    parts, last, wrong = {}, 0.0, ""
    try:
        c.request("POST", f"/images/create?fromImage={urllib.parse.quote(host + '/' + path, safe='')}&tag={urllib.parse.quote(tag, safe='')}")
        r = c.getresponse()
        for line in iter(r.readline, b""):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            wrong = wrong or str(e.get("error") or "")
            what, size = str(e.get("status") or "").lower(), e.get("progressDetail") or {}
            if not e.get("id") or what.startswith("pulling from"):
                continue
            p = parts.setdefault(e["id"], [0, 0, False])
            if what.startswith("downloading") and size.get("total"):
                p[:2] = size.get("current") or 0, size["total"]
            elif what.startswith(("download complete", "extracting", "verifying")):
                p[0] = p[1]
            elif what.startswith(("pull complete", "already exists")):
                p[0], p[2] = p[1], True
            if time.time() - last > 0.4:
                last, total = time.time(), sum(x[1] for x in parts.values())
                _v["progress"] = round(0.9 * sum(x[0] for x in parts.values()) / total + 0.1 * sum(x[2] for x in parts.values()) / len(parts), 3) if total else 0.0
        if r.status != 200 and not wrong:
            wrong = f"HTTP {r.status}"
    except (OSError, http.client.HTTPException) as e:
        wrong = str(e) or type(e).__name__
    finally:
        c.close()
    if wrong:
        raise Problem(" ".join(wrong.split())[:300])


def tidy(new, *used):
    """Notes a downloaded image and removes those downloaded before that nobody came to use (a version that did not start)."""
    left = []
    for i in (_read("pulled.json") or {}).get("ids", []):
        if i != new and i not in used and ask("DELETE", f"/images/{urllib.parse.quote(i, safe=':')}")[0] == 409:
            left.append(i)                                # another container uses it
    _write("pulled.json", {"ids": [*left, new]})


def try_out(ref, env):
    """The new version loads everything in a container without a network and without the folders. Returns its version; raises Problem."""
    spec = {"Image": ref, "Entrypoint": ["python", "-m", "trackforge_web", "--selftest"], "Cmd": [], "Env": [*env, "TRACKFORGE_DATA=/tmp/selftest"], "Labels": {ROLE: "selftest"},
            "HostConfig": {"NetworkMode": "none"}}
    st, d = ask("POST", f"/containers/create?name=trackforge-try-{int(time.time())}", spec)
    if st != 201:
        raise Problem(str((d or {}).get("message") if isinstance(d, dict) else d)[:300])
    cid = d["Id"]
    try:
        ask("POST", f"/containers/{cid}/start")
        st, d = ask("POST", f"/containers/{cid}/wait?condition=not-running", timeout=180)
        lines = exchange.tail(cid, 20)
        said = next((x for x in lines if x.startswith(OK)), "")
        if st != 200 or (d or {}).get("StatusCode") != 0 or not said:
            raise Problem("the new version does not start: " + " | ".join(lines[-4:])[:400])
        return said.split()[1]
    finally:
        ask("DELETE", f"/containers/{cid}?force=true&v=true")


def spec_of(me, ref, old, new_id):
    """What the new container is made of: everything the user set, without what the old image itself set."""
    cfg, was = copy.deepcopy(me["Config"]), old.get("Config") or {}
    cfg["Labels"] = {k: v for k, v in (cfg.get("Labels") or {}).items() if (was.get("Labels") or {}).get(k) != v}
    cfg["Env"] = [x for x in cfg.get("Env") or [] if x not in (was.get("Env") or [])]
    for k in ("Cmd", "Entrypoint", "WorkingDir", "User", "Healthcheck", "StopSignal", "ExposedPorts", "Volumes", "OnBuild", "Shell"):
        if k in cfg and cfg[k] == was.get(k):
            del cfg[k]
    if cfg.get("Hostname") == me["Id"][:12]:
        del cfg["Hostname"]
    if COMPOSE in cfg["Labels"]:
        cfg["Labels"][COMPOSE] = new_id
    cfg.update(Image=ref, HostConfig=copy.deepcopy(me["HostConfig"]))
    nets, mode, more = (me.get("NetworkSettings") or {}).get("Networks") or {}, me["HostConfig"].get("NetworkMode") or "", {}
    if nets and mode not in ("host", "none") and not mode.startswith("container:"):
        def endpoint(n):
            keep = {k: n[k] for k in ("IPAMConfig", "Links", "MacAddress", "DriverOpts") if n.get(k)}
            if keep.get("MacAddress") == "02:42:" + ":".join("%02x" % int(x) for x in (n.get("IPAddress") or "0.0.0.0").split(".")):
                del keep["MacAddress"]                    # made by Docker from the address, which may belong to another container next time
            alias = [x for x in n.get("Aliases") or [] if x not in (me["Id"], me["Id"][:12])]
            return {**keep, **({"Aliases": alias} if alias else {})}
        first = mode if mode in nets else next(iter(nets))
        cfg["NetworkingConfig"] = {"EndpointsConfig": {first: endpoint(nets[first] or {})}}
        more = {n: endpoint(s or {}) for n, s in nets.items() if n != first}
    return cfg, more


def look(now=False):
    """One round: is there something newer? Downloads it and tries it out when updates are automatic, or the user wants it now."""
    _v.update(state="checking", error="", why="")
    live.bump("settings")
    try:
        why, me = reachable(), None
        if not why:
            try:
                me = own()
            except Problem as e:
                why = e.args[0]
        ref = me["Config"]["Image"] if me else f"{PUBLIC}:{'dev' if '-' in config.VERSION else 'latest'}"
        mine = image(me["Image"]) if me else {}
        why = why or obstacle(me)
        _v.update(image=ref, why=why)
        if why in ("own_image", "pinned"):
            return
        r = Registry(ref)
        digest = r.digest()
        if digest not in _known:
            _known[digest] = r.version()
        version = _known[digest]
        found = newer(version, digest, mine)
        _v.update(checked=time.time(), version=version if found else "")
        last = _v["last"]
        failed = last and not last["ok"] and (last.get("digest") or digest) == digest and last["to"] == version and time.time() - last["at"] < AGAIN
        if not found or why or not (now or settings.get("auto_update") and not failed):
            return
        logs.say("log_update_found", version)
        _v.update(state="downloading", progress=0.0)
        live.bump("settings")
        pull(ref)
        got = image(ref)
        tidy(got["Id"], me["Image"])
        if got["Id"] == me["Image"]:
            _v["version"] = ""                            # the same image under another digest
            return
        _v.update(state="preparing", progress=1.0)
        live.bump("settings")
        seen = try_out(ref, [x for x in me["Config"].get("Env") or [] if x not in ((mine.get("Config") or {}).get("Env") or [])])
        _ready.update(ref=ref, id=got["Id"], version=seen, digest=digest, at=time.time())
        _v.update(version=seen)
        logs.say("log_update_ready", seen)
    except Problem as e:
        _fail(e.args[0])
    except urllib.error.HTTPError as e:
        _fail(f"HTTP {e.code}")
    except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
        _fail(str(e)[:300] or type(e).__name__)
    finally:
        _v["state"] = "ready" if _ready and not _v["error"] else ""
        live.bump("settings")


def _said(why):
    """A code of ours in the language of the application, or the sentence of Docker as it is."""
    known = "upd_why_" + why
    return texts.tr(known) if why and texts.tr(known) != known else why


def _fail(why):
    _v["error"] = why
    logs.say("log_update_failed", _said(why), level="warn")


# --- the exchange --------------------------------------------------------------------------------------
def backup():
    """A copy of the database before another version opens it; the last three stay."""
    src = os.path.join(config.DATA, "trackforge.db")
    d = os.path.join(config.DATA, "backup")
    if not os.path.exists(src):
        return ""
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, f"trackforge-{config.VERSION}-{time.strftime('%Y%m%d-%H%M%S')}.db")
    a, b = sqlite3.connect(src, timeout=30), sqlite3.connect(out + ".tmp")
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()
    os.replace(out + ".tmp", out)
    mine = sorted((e for e in os.scandir(d) if re.fullmatch(r"trackforge-.+-\d{8}-\d{6}\.db", e.name)), key=lambda e: e.stat().st_mtime)
    for e in mine[:-BACKUPS]:
        os.remove(e.path)
    return out


def _write(name, data):
    os.makedirs(DIR, exist_ok=True)
    p = os.path.join(DIR, name)
    with open(p + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(p + ".tmp", p)


def _read(name):
    try:
        with open(os.path.join(DIR, name), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def swap():
    """Starts the helper that exchanges this container. The server gets its usual signal to end a moment later: running jobs stop, clean up and
    go on after the start. Raises Problem."""
    if not _ready:
        raise Problem("update_not_ready")
    me = own()
    why = obstacle(me)
    if why:
        raise Problem(why)
    got = image(_ready["ref"])
    if got.get("Id") != _ready["id"]:
        _ready.clear()
        raise Problem("update_not_ready")                 # somebody downloaded another one meanwhile
    spec, networks = spec_of(me, _ready["ref"], image(me["Image"]), _ready["id"])
    sock = next((m["Source"] for m in me.get("Mounts") or [] if str(m.get("Destination")).endswith("/run/docker.sock")), "/var/run/docker.sock")
    backup()
    for n in ("attempt.json", "update_result.json"):
        if os.path.exists(os.path.join(DIR, n)):
            os.remove(os.path.join(DIR, n))
    task = {"old": me["Id"], "name": me["Name"].lstrip("/"), "spec": spec, "networks": networks, "stop": 30, "verify": VERIFY, "check": CHECK, "image": me["Image"], "result": DIR,
            "about": {"from": config.VERSION, "to": _ready["version"], "digest": _ready["digest"]}}
    with open(exchange.__file__, encoding="utf-8") as fh:
        code = fh.read()
    st, d = ask("POST", f"/containers/create?name=trackforge-update-{int(time.time())}", {
        "Image": _ready["id"], "Entrypoint": ["python", "-c", code], "Cmd": [], "Env": ["TF_TASK=" + json.dumps(task)], "Labels": {ROLE: "update"},
        "HostConfig": {"NetworkMode": "none", "AutoRemove": True, "Binds": [f"{sock}:/var/run/docker.sock"],
                       **{k: me["HostConfig"][k] for k in ("SecurityOpt", "UsernsMode") if me["HostConfig"].get(k)}}})
    if st != 201:
        raise Problem(str((d or {}).get("message") if isinstance(d, dict) else d)[:300])
    _write("attempt.json", {"from": config.VERSION, "to": _ready["version"], "image": _ready["id"], "at": time.time()})
    st, e = ask("POST", f"/containers/{d['Id']}/start")
    if st not in (204, 304):
        os.remove(os.path.join(DIR, "attempt.json"))
        ask("DELETE", f"/containers/{d['Id']}?force=true")
        raise Problem(str((e or {}).get("message") if isinstance(e, dict) else e)[:300])
    logs.say("log_update_swap", config.VERSION, _ready["version"])
    _v.update(state="exchanging", since=time.time())
    live.bump("settings")


def last_result():
    """What became of the last exchange: told once in the log, and kept so that the page can say it."""
    r, a = _read("update_result.json"), _read("attempt.json")
    if r is None and a is not None:
        try:
            now = own()["Image"] if not reachable() else ""
        except Problem:
            now = ""
        if now == a["image"] or not now and a["to"] == config.VERSION:
            r = {"ok": True, "from": a["from"], "to": a["to"], "at": time.time()}
        elif time.time() - a["at"] < 600:
            return None                                   # the helper still works, or it ended without a word
        else:
            r = {"ok": False, "from": a["from"], "to": a["to"], "at": a["at"], "detail": ""}
    if r and not r.get("told"):
        logs.say("log_update_done" if r["ok"] else "log_update_back", r["from"], r["to"], level="info" if r["ok"] else "error")
        lines = (r.get("detail") or "").splitlines()
        for x in lines[:1] + lines[1:][-8:]:                                             # why, and the last words of the new version
            logs.add(x, "warn")
        _write("update_result.json", {**r, "told": True})
        if a is not None:
            os.remove(os.path.join(DIR, "attempt.json"))
    return r


# --- for the pages -------------------------------------------------------------------------------------
def view(hidden=False):
    """Also tells us that somebody is looking at the pages."""
    if not hidden:
        _seen["page"] = time.time()
    return {**_v, "error": _said(_v["error"]), "now": config.VERSION}


def act(action):
    """check | install (now: running jobs stop, clean up and go on after the start). Raises Problem."""
    if action not in ("check", "install"):
        raise Problem("unknown")
    if action == "install":
        if not _v["version"] or _v["why"]:
            raise Problem("update_not_ready")
        _work.set()                                       # when it is not downloaded yet, it is exchanged right after that
    _wake.set()


def start(busy):
    """busy() → is something being made."""
    began, idle = time.time(), float(os.environ.get("TRACKFORGE_UPDATE_IDLE") or 120)
    due = [began + float(os.environ.get("TRACKFORGE_UPDATE_FIRST") or 60)]

    def step():
        if _wake.wait(2):
            _wake.clear()
            due[0] = 0
        if _v["last"] is None and time.time() - began < 900:
            _v["last"] = last_result()
        if _v["state"] == "exchanging":
            if time.time() - _v["since"] > 300:           # the helper should have ended this process long ago
                _ready.clear()
                _v["state"] = ""
                _v["last"] = last_result()
                _fail("no_exchange")
            return
        if time.time() >= due[0] and not _v["state"]:
            due[0], wanted = time.time() + EVERY, _work.is_set()       # somebody may ask for it while a mere check is running: that comes next
            look(wanted)
            if wanted and not _v["state"]:
                _work.clear()                             # there is nothing newer, or it did not work out
        away = time.time() - _seen["page"] > idle or time.time() - _ready.get("at", 0) > 24 * 3600      # a page somebody leaves open for good must not stop it
        if _v["state"] == "ready" and (_work.is_set() or settings.get("auto_update") and not busy() and away):
            _work.clear()
            swap()

    def loop():
        while True:
            try:
                step()
            except Exception as e:                        # the loop must not end
                _work.clear()
                _ready.clear()
                _v["state"] = ""
                _fail(e.args[0] if isinstance(e, Problem) else f"{type(e).__name__}: {e}"[:300])
                live.bump("settings")
                time.sleep(5)
    threading.Thread(target=loop, name="update", daemon=True).start()
