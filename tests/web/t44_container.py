"""t44 – the container keeps itself up to date (0.36.0-dev.4). Docker and the registry are small ones of the test (fakedocker.py): a container is
a process of this computer, so the program is really started, stopped and asked. Real Docker: scripts/ci_update_test.py.

A  names of images, versions, what stands in the way, what the new container is made of
B  a newer version: found, downloaded, tried out, exchanged when nothing is made and nobody looks; data, name and settings stay
C  now: a running repair stops, is cleaned up and goes on in the new version
D  a version that fails the trial, one that ends after the start and one that does not answer: the old one goes on and says why
E  without Docker, a fixed version, updates switched off
F  the page in a browser (only with Playwright)"""
import json
import os
import shutil
import sqlite3
import sys
import time

from webcheck import REPO, Checker, Client, args, free_port, long_film

NEW = "9.0.0"


def units(c, work):
    os.environ.update(TRACKFORGE_CONTAINER="1", TRACKFORGE_DATA=os.path.join(work, "units"))
    sys.path.insert(0, REPO)
    from trackforge_web import config, container as k, exchange
    got = [k.split(x) for x in ("ghcr.io/maseklab/trackforge:dev", "ghcr.io/maseklab/trackforge", "127.0.0.1:5000/a/b:latest", "trackforge:mine", "maseklab/trackforge:dev", "sha256:abc")]
    c.check("A1 names of images", got == [("ghcr.io", "maseklab/trackforge", "dev"), ("ghcr.io", "maseklab/trackforge", "latest"), ("127.0.0.1:5000", "a/b", "latest"), ("", "trackforge", "mine"),
                                          ("", "maseklab/trackforge", "dev"), ("", "sha256", "abc")], got)
    v = config.version_key
    c.check("A2 order of versions", v("0.36.0-dev.2") < v("0.36.0-dev.10") < v("0.36.0") < v("0.36.1-dev.1") < v("1.0.0"))
    was, config.VERSION = config.VERSION, "0.36.0-dev.4"
    mine = {"RepoDigests": ["ghcr.io/maseklab/trackforge@sha256:old"]}
    got = [k.newer("0.36.0-dev.5", "sha256:x", mine), k.newer("0.36.0-dev.4", "sha256:new", mine), k.newer("0.36.0-dev.4", "sha256:old", mine), k.newer("0.36.0-dev.4", "sha256:new", {}), k.newer("0.35.1", "sha256:x", mine)]
    config.VERSION = was
    c.check("A3 newer is a higher version, or the same one built again; never an older one", got == [True, True, False, False, False], got)

    data = config.DATA

    def box(**more):
        return {"Id": "a" * 64, "Config": {"Image": more.get("image", "ghcr.io/maseklab/trackforge:dev")}, "HostConfig": {"AutoRemove": more.get("rm", False)},
                "Mounts": more.get("mounts", [{"Type": "bind", "Source": "/srv/tf", "Destination": data}])}
    got = [k.obstacle(box()), k.obstacle(box(image="trackforge:mine")), k.obstacle(box(image="ghcr.io/maseklab/trackforge:0.36.0")), k.obstacle(box(image="ghcr.io/maseklab/trackforge:dev@sha256:abc")),
           k.obstacle(box(rm=True)), k.obstacle(box(mounts=[])), k.obstacle(box(mounts=[{"Type": "volume", "Name": "b" * 64, "Destination": data}])),
           k.obstacle(box(mounts=[{"Type": "volume", "Name": "trackforge_data", "Destination": data}])), k.obstacle(box(mounts=[{"Type": "bind", "Destination": "/"}]))]
    c.check("A4 what stands in the way", got == ["", "own_image", "pinned", "pinned", "auto_remove", "data_inside", "data_inside", "", ""], got)

    old = {"Config": {"Labels": {k.VERSION: "1", "org.opencontainers.image.title": "TrackForge"}, "Env": ["TZ=UTC", "TRACKFORGE_CONTAINER=1"], "Entrypoint": ["tini"], "Cmd": None, "WorkingDir": "/app"}}
    me = {"Id": "a" * 64, "Name": "/trackforge", "Image": "sha256:old", "HostConfig": {"NetworkMode": "media", "Binds": ["/srv/tf:/data"], "RestartPolicy": {"Name": "unless-stopped"}},
          "Config": {"Image": "x", "Hostname": "a" * 12, "Labels": {**old["Config"]["Labels"], k.COMPOSE: "sha256:old", "mine": "1"}, "Env": ["TZ=Europe/Prague", "PUID=1000", "TRACKFORGE_CONTAINER=1"],
                     "Entrypoint": ["tini"], "Cmd": None, "WorkingDir": "/app"},
          "NetworkSettings": {"Networks": {"other": {"Aliases": ["tf", "a" * 12], "IPAddress": "172.20.0.2", "MacAddress": "02:42:ac:14:00:02"},
                                           "media": {"IPAMConfig": {"IPv4Address": "172.19.0.9"}, "MacAddress": "02:11:22:33:44:55", "IPAddress": "172.19.0.9", "Gateway": "172.19.0.1"}}}}
    spec, more = k.spec_of(me, "x:dev", old, "sha256:new")
    c.check("A5 the new container keeps what the user set and takes the rest from the new image", spec["Env"] == ["TZ=Europe/Prague", "PUID=1000"] and spec["Labels"] == {k.COMPOSE: "sha256:new", "mine": "1"}
            and not {"Entrypoint", "WorkingDir", "Hostname"} & set(spec) and spec["Image"] == "x:dev" and spec["HostConfig"] == me["HostConfig"], spec)
    c.check("A6 networks: an address and a card number given by the user stay, those made by Docker do not", spec["NetworkingConfig"]["EndpointsConfig"] == {
        "media": {"IPAMConfig": {"IPv4Address": "172.19.0.9"}, "MacAddress": "02:11:22:33:44:55"}} and more == {"other": {"Aliases": ["tf"]}}, [spec.get("NetworkingConfig"), more])
    c.check("A7 the exchange is made by a file that needs nothing else", "import" in open(exchange.__file__, encoding="utf-8").read() and "trackforge" not in
            [x.split()[1].split(".")[0] for x in open(exchange.__file__, encoding="utf-8").read().splitlines() if x.startswith(("import ", "from "))])
    for x in ("TRACKFORGE_CONTAINER", "TRACKFORGE_DATA"):
        del os.environ[x]


class Box:
    """TrackForge in a container of the small Docker, as docker-compose.yml makes it."""

    def __init__(self, docker, remote, work, name, tree, version, tag="dev", sock=True, **env):
        self.docker, self.name = docker, name
        self.dir = os.path.join(work, name)
        shutil.rmtree(self.dir, ignore_errors=True)
        self.data, self.media = os.path.join(self.dir, "data"), os.path.join(self.dir, "media")
        os.makedirs(self.data)
        os.makedirs(os.path.join(self.media, "Filmy"))
        self.port = free_port()
        self.ref = f"{remote.host}/maseklab/trackforge:{tag}"
        self.old = docker.image(tree, version)
        docker.add(self.old, self.ref, remote.publish(tag, self.old))
        e = {"TRACKFORGE_DATA": self.data, "TRACKFORGE_MEDIA": self.media, "TRACKFORGE_SOURCES": os.path.join(self.dir, "none"), "TRACKFORGE_PORT": self.port, "TRACKFORGE_UPDATE_FIRST": 0.3,
             "TRACKFORGE_UPDATE_IDLE": 2, "TRACKFORGE_UPDATE_VERIFY": 8, "TRACKFORGE_IMAGE": f"{remote.host}/maseklab/trackforge", "TF_SOCK": docker.sock if sock else "/nowhere", **env}
        spec = {"Image": self.ref, "Env": [f"{k}={v}" for k, v in e.items()], "Hostname": "computer", "Labels": {"com.docker.compose.image": self.old["Id"], "com.docker.compose.service": "trackforge"},
                "HostConfig": {"NetworkMode": "host", "RestartPolicy": {"Name": "unless-stopped"}, "Binds": [f"{self.data}:{self.data}", f"{self.media}:{self.media}"] + ([f"{docker.sock}:/var/run/docker.sock"] if sock else [])}}
        self.id = docker.create(name, spec)[1]["Id"]
        docker.start(docker.boxes[self.id])
        self.api = Client(f"http://127.0.0.1:{self.port}")

    def box(self):
        return next((b for b in list(self.docker.boxes.values()) if b["Name"] == "/" + self.name), None)

    def state(self, hidden=1):
        try:
            code, d, _h = self.api(f"/api/state?hidden={hidden}")
            return d if code == 200 else None
        except (OSError, ValueError):
            return None

    def until(self, cond, wait=60, hidden=1):
        """Waits for a state; also notes what the update went through meanwhile."""
        end, self.seen = time.time() + wait, []
        while time.time() < end:
            s = self.state(hidden)
            if s:
                u = s["container"]
                if not self.seen or self.seen[-1] != u["state"]:
                    self.seen.append(u["state"])
                if cond(s, u):
                    return s
            time.sleep(0.05)
        return None

    def log(self):
        rows = self.api("/api/logs?after=0")[1]
        return " | ".join(r["msg"] for r in (rows["rows"] if isinstance(rows, dict) else rows))

    def end(self):
        self.until(lambda s, u: not any("trackforge-update" in x["Name"] for x in self.docker.boxes.values()), wait=30)     # the helper may still wait for an answer
        b = self.box()
        if b:
            self.docker.end(b, 20)
            self.docker.boxes.pop(b["Id"], None)


def main():
    a = args(__doc__, lambda p: p.add_argument("--shots", help="folder for pictures of the page"))
    c = Checker("t44_container")
    if not hasattr(__import__("socket"), "AF_UNIX"):
        c.skip("everything", "no sockets of Docker on this system")
        sys.exit(c.done())
    from fakedocker import Docker, Remote, tree
    from trackforge_core import __version__ as now
    work = os.path.join(a.work, "t44")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    units(c, work)
    remote = Remote()
    docker = Docker(work, remote)
    t_old, t_new = tree(REPO, os.path.join(work, "v_old"), now), tree(REPO, os.path.join(work, "v_new"), NEW)
    # another container of the same name as the computer: with a host network this one must not be taken for ours
    other = docker.image(work, "1")
    other["Config"]["Entrypoint"] = None
    docker.add(other, "plex:latest")
    decoy = docker.create("computer", {"Image": "plex:latest"})[1]["Id"]
    docker.start(docker.boxes[decoy])
    boxes = []
    try:
        # --- B
        b = Box(docker, remote, work, "tf", t_old, now)
        boxes.append(b)
        s = b.until(lambda s, u: u["checked"] and not u["state"])
        u = s["container"] if s else {}
        c.check("B1 the newest version: looked at once, nothing downloaded", s and u["version"] == "" and not u["why"] and not u["error"] and not [x for x in docker.log if x[0] == "PULL"], [u, docker.log[-5:]])
        b.api("/api/settings", {"values": {"lang": "cs"}})
        sqlite_row = sqlite3.connect(os.path.join(b.data, "trackforge.db")).execute("select count(*) from settings").fetchone()
        new = docker.image(t_new, NEW)
        remote.publish("dev", new)
        before = len(docker.log)
        b.api("/api/update", {"action": "check"})
        s = b.until(lambda s, u: u["state"] == "ready", hidden=0)
        steps = [x for x in b.seen if x]
        c.check("B2 a newer version is downloaded and tried out", s and s["container"]["version"] == NEW and steps == ["checking", "downloading", "preparing", "ready"], [steps, s and s["container"]])
        c.check("B3 the trial is a container of its own without a network, which is gone afterwards", not [x for x in docker.boxes.values() if "try" in x["Name"]] and any("try" in x[1] or x[1] == "/containers/create" for x in docker.log[before:]))
        c.check("B4 nobody is exchanged while somebody looks at the pages", b.until(lambda s, u: u["state"] != "ready", wait=4, hidden=0) is None and b.box()["Id"] == b.id)
        s = b.until(lambda s, u: s["version"] == NEW, wait=60)
        c.check("B5 then it exchanges itself", s is not None, b.seen)
        box = b.box()
        c.check("B6 the same name, the settings of docker-compose.yml, the new image", box and box["Id"] != b.id and box["Image"] == new["Id"] and box["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
                and box["Config"]["Labels"]["com.docker.compose.image"] == new["Id"] and box["Config"]["Labels"]["com.docker.compose.service"] == "trackforge"
                and box["Config"]["Labels"]["org.opencontainers.image.version"] == NEW and f"TRACKFORGE_PORT={b.port}" in box["Config"]["Env"], box and box["Config"]["Labels"])
        s = b.until(lambda s, u: (u["last"] or {}).get("ok"))
        c.check("B7 the new version says what happened", s and s["container"]["last"]["from"] == now and s["container"]["last"]["to"] == NEW and f"aktualizovaný z {now} na {NEW}" in b.log(), b.log()[-600:])
        end = time.time() + 15
        while time.time() < end and (b.id in docker.boxes or b.old["Id"] in docker.images or any("trackforge-update" in x["Name"] for x in docker.boxes.values())):
            time.sleep(0.2)
        c.check("B8 the old container, its image and the helper are gone; another container was never touched", b.id not in docker.boxes and b.old["Id"] not in docker.images and docker.boxes[decoy]["State"]["Running"]
                and not [x for x in docker.boxes.values() if "trackforge-" in x["Name"]], [x["Name"] for x in docker.boxes.values()])
        backup = os.listdir(os.path.join(b.data, "backup"))
        c.check("B9 settings stay and the database was copied before", s["settings"]["lang"] == "cs" and len(backup) == 1 and backup[0].startswith(f"trackforge-{now}-")
                and sqlite3.connect(os.path.join(b.data, "backup", backup[0])).execute("select count(*) from settings").fetchone()[0] >= sqlite_row[0], backup)
        c.check("B10 nothing unfinished in the folder of updates, no secret sent elsewhere", sorted(os.listdir(os.path.join(b.data, "update"))) == ["pulled.json", "update_result.json"] and not remote.wrong, [os.listdir(os.path.join(b.data, "update")), remote.wrong])
        b.end()

        # --- C
        film = long_film(a.work, 90)
        remote.publish("dev", docker.add(docker.image(t_old, now), f"{remote.host}/maseklab/trackforge:dev"))
        b = Box(docker, remote, work, "tf_busy", t_old, now)
        boxes.append(b)
        big = os.path.join(b.media, "Filmy", "Long.mkv")
        shutil.copy(film, big)
        b.until(lambda s, u: s["tools"]["ready"] and s["storage"]["known"] and u["checked"])
        b.api("/api/library/check", {})
        b.until(lambda s, u: not s["check"]["running"] and s["library"]["states"]["fix"] == 1)
        i = b.api("/api/library?limit=5")[1]["rows"][0]["id"]
        job = b.api("/api/library/queue", {"films": [i]})[1]["jobs"][0]
        b.until(lambda s, u: s["jobs"]["RUNNING"] == 1)
        remote.publish("dev", new)
        b.api("/api/update", {"action": "check"})
        b.until(lambda s, u: u["state"] == "ready")
        watched = []

        def over(s, u):
            watched.append((s["jobs"]["RUNNING"], u["state"], s["version"]))
            return u["state"] == "exchanging" or s["version"] == NEW or not s["jobs"]["RUNNING"]
        b.until(over, wait=5)
        c.check("C1 a running repair is not interrupted by itself", watched[0][0] == 1 and not any(st == "exchanging" or v == NEW for _n, st, v in watched), watched[-3:])
        b.api("/api/update", {"action": "install"})
        s = b.until(lambda s, u: s["version"] == NEW)
        c.check("C2 'Update now' does not wait", s is not None, b.seen)
        s = b.until(lambda s, u: s["jobs"]["COMPLETED"] == 1, wait=120)
        j = b.api(f"/api/jobs/{job}")[1]
        fixed = [x for x in os.listdir(os.path.dirname(big)) if x != "Long.mkv"]
        c.check("C3 and the repair goes on in the new version", s and j["status"] == "COMPLETED" and fixed == ["Long.fixed.mkv"], [s and s["jobs"], j.get("status"), fixed])
        b.end()

        # --- D
        def broken(name, change):
            return docker.image(tree(REPO, os.path.join(work, name), NEW, change), NEW, labels={"broken": name})

        def patch(path, text, where=""):
            def go(d):
                p = os.path.join(d, path)
                with open(p, encoding="utf-8") as fh:
                    s = fh.read()
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(s.replace(where, where + text, 1) if where else s + text)
            return go
        remote.publish("dev", docker.add(docker.image(t_old, now), f"{remote.host}/maseklab/trackforge:dev"))
        b = Box(docker, remote, work, "tf_bad", t_old, now)
        boxes.append(b)
        b.until(lambda s, u: u["checked"])
        remote.publish("dev", broken("v_trial", patch("trackforge_web/live.py", "\nraise RuntimeError('broken on purpose')\n")))
        b.api("/api/update", {"action": "check"})
        s = b.until(lambda s, u: u["error"])
        c.check("D1 a version that fails the trial is never used", s and "broken on purpose" in s["container"]["error"] and s["version"] == now and b.box()["Id"] == b.id, s and s["container"])
        remote.publish("dev", broken("v_ends", patch("trackforge_web/app.py", "    raise RuntimeError('cannot start here')\n", "def start():\n")))
        b.api("/api/update", {"action": "check"})
        s = b.until(lambda s, u: (u["last"] or {}).get("ok") is False, wait=90)
        last = s["container"]["last"] if s else {}
        c.check("D2 a version that ends after the start: the old one is back", s and s["version"] == now and b.box()["Id"] == b.id and last["to"] == NEW and "cannot start here" in last["detail"], [last, b.seen])
        c.check("D3 and the log says why", f"Version {NEW} did not start, {now} was put back" in b.log() and "cannot start here" in b.log(), b.log()[-900:])
        c.check("D4 it is not tried again by itself", b.until(lambda s, u: u["checked"] and u["state"] in ("downloading", "preparing", "ready", "exchanging"), wait=6) is None and b.state()["container"]["version"] == NEW, b.seen)
        code = b.api("/api/update", {"action": "install"})[0]
        s = b.until(lambda s, u: u["state"] in ("downloading", "preparing"), wait=10)
        c.check("D5 only when the user wants it", code == 200 and s is not None)
        b.until(lambda s, u: (u["last"] or {}).get("at", 0) > last.get("at", 0), wait=90)
        remote.publish("dev", broken("v_mute", patch("trackforge_web/app.py", "    import time as x\n    x.sleep(600)\n", "def health():\n")))
        b.api("/api/update", {"action": "check"})
        s = b.until(lambda s, u: "no answer" in ((u["last"] or {}).get("detail") or ""), wait=120)
        c.check("D6 a version that does not answer: the same; another build of that version is tried", s and s["version"] == now and b.box()["Id"] == b.id, [b.seen, b.state() and b.state()["container"]])
        names, left = sorted(x["Name"] for x in docker.boxes.values()), [x["Config"]["Labels"]["broken"] for x in docker.images.values() if "broken" in x["Config"]["Labels"]]
        c.check("D7 nothing is left of the attempts, of the images only the last one", names == ["/computer", "/tf_bad"] and left == ["v_mute"], [names, left])
        b.end()

        # --- E
        remote.publish("latest", new)
        b = Box(docker, remote, work, "tf_alone", t_old, now, sock=False)
        boxes.append(b)
        remote.publish("dev", new)
        b.api("/api/update", {"action": "check"}) if b.until(lambda s, u: u["checked"]) else None
        s = b.until(lambda s, u: u["version"] == NEW and not u["state"])
        c.check("E1 without Docker it only says that there is a newer version", s and s["container"]["why"] == "no_socket" and b.api("/api/update", {"action": "install"})[0] == 409, s and s["container"])
        b.end()
        b = Box(docker, remote, work, "tf_fixed", t_old, now, tag=now)
        boxes.append(b)
        s = b.until(lambda s, u: u["why"])
        c.check("E2 a container with one certain version is left alone", s and s["container"]["why"] == "pinned" and not s["container"]["version"], s and s["container"])
        b.end()
        remote.publish("dev", docker.add(docker.image(t_old, now), f"{remote.host}/maseklab/trackforge:dev"))
        b = Box(docker, remote, work, "tf_manual", t_old, now)
        boxes.append(b)
        b.until(lambda s, u: u["checked"])
        b.api("/api/settings", {"values": {"auto_update": False}})
        remote.publish("dev", new)
        before = len([x for x in docker.log if x[0] == "PULL"])
        b.api("/api/update", {"action": "check"})
        s = b.until(lambda s, u: u["version"] == NEW and not u["state"])
        c.check("E3 switched off: found, not downloaded", s is not None and len([x for x in docker.log if x[0] == "PULL"]) == before and b.until(lambda s, u: u["state"], wait=3) is None)
        remote.down = True
        b.api("/api/update", {"action": "check"})
        s = b.until(lambda s, u: u["error"])
        c.check("E4 the registry does not answer: said, and TrackForge goes on", s and "503" in s["container"]["error"], s and s["container"])
        remote.down = False
        c.check("E5 a foreign order is refused", b.api("/api/update", {"action": "burn"})[0] == 409)
        browser(c, a, b)
        b.api("/api/update", {"action": "check"})
        b.api("/api/update", {"action": "install"})                                     # while the check is running
        c.check("E6 'Update now' downloads and exchanges it at once, also when a check is just running", b.until(lambda s, u: s["version"] == NEW, wait=60) is not None, b.seen)
        b.end()
    finally:
        for b in boxes:
            try:
                with open(os.path.join(work, b.name + "-state.json"), "w", encoding="utf-8") as fh:
                    json.dump(b.state(), fh, indent=1)
            except (OSError, TypeError):
                pass
        docker.close()
    sys.exit(c.done())


def browser(c, a, b):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        c.skip("F", "Playwright is not installed")
        return
    if not os.path.isdir(os.path.join(REPO, "web", "vendor")):
        c.skip("F", "the libraries of the pages are not built (npm ci && npm run build)")
        return
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        b.api("/api/settings", {"values": {"onboarding_done": True, "lang": "en"}})
        b.api("/api/update", {"action": "check"})
        b.until(lambda s, u: u["version"] == NEW and not u["state"] and not u["error"])
        pg.goto(f"http://127.0.0.1:{b.port}/")
        pg.wait_for_selector("[data-status]")
        chip = pg.inner_text("[data-status]")
        pg.click("[data-status]")
        pg.wait_for_selector("[data-update]")
        text = pg.inner_text("[data-update]")
        c.check("F1 the header leads to the card with the update", NEW in chip and NEW in text and pg.is_visible("[data-update-now]") and "upd_" not in text, [chip, text])
        if a.shots:
            pg.screenshot(path=os.path.join(a.shots, "update_container.png"))
        c.check("F2 no error in the page", not errors, errors)
        br.close()


if __name__ == "__main__":
    main()
