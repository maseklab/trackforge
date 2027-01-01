"""Exchanges the container of TrackForge for one from a newer image, and puts the old one back when the new one does not answer.

Its text is started by container.py in a short-lived container of its own, by the Python of the new image, because a container cannot
stop and replace itself. So it uses nothing but the standard library and gets everything in one variable (TF_TASK):

  old      id of the running container          name      its name, which the new one takes over
  spec     what the new container is made of    networks  {name: settings} of networks besides the first one
  stop, verify   seconds for the end of the old one and for the first answer of the new one
  check    command run inside the new container; code 0 = it answers
  image    id of the old image, removed when nothing uses it any more
  result   folder of the old container where the reason of a failure is written (update_result.json)
  about    what belongs to it: from, to (versions), digest"""
import http.client
import io
import json
import os
import socket
import sys
import tarfile
import time
import urllib.parse

SOCK = os.environ.get("TF_SOCK") or "/var/run/docker.sock"      # TF_SOCK: only the tests


class Docker(http.client.HTTPConnection):
    def __init__(self, timeout=180):
        super().__init__("localhost", timeout=timeout)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCK)


def ask(method, path, body=None, raw=None, timeout=180):
    """(status, answer as bytes); status 0 = Docker did not answer"""
    c = Docker(timeout)
    try:
        data, kind = (raw, "application/x-tar") if raw is not None else (None if body is None else json.dumps(body).encode(), "application/json")
        c.request(method, path, body=data, headers={"Content-Type": kind} if data is not None else {})
        r = c.getresponse()
        return r.status, r.read()
    except (OSError, http.client.HTTPException) as e:
        return 0, str(e).encode()
    finally:
        c.close()


def data_of(answer):
    try:
        d = json.loads(answer[1])
    except ValueError:
        return {}
    return d if answer[0] in (200, 201) and isinstance(d, dict) else {}


def said(answer):
    """The reason in an answer of Docker, short."""
    try:
        text = json.loads(answer[1]).get("message", "")
    except (ValueError, AttributeError):
        text = answer[1].decode("utf-8", "replace")
    return f"HTTP {answer[0]}: {' '.join(text.split())[:250]}"


def quote(s):
    return urllib.parse.quote(s, safe=":")


def log(*words):
    print("[trackforge update]", *words, flush=True)


def tail(cid, lines=25):
    st, raw = ask("GET", f"/containers/{cid}/logs?stdout=1&stderr=1&tail={lines}", timeout=20)
    out, i = b"", 0
    if st != 200:
        return []
    if raw[:1] in (b"\x00", b"\x01", b"\x02") and raw[1:4] == b"\x00\x00\x00":     # without a terminal every piece has a header
        while i + 8 <= len(raw):
            n = int.from_bytes(raw[i + 4:i + 8], "big")
            out += raw[i + 8:i + 8 + n]
            i += 8 + n
    else:
        out = raw
    return [x.rstrip() for x in out.decode("utf-8", "replace").splitlines() if x.strip()][-lines:]


def runs(cid):
    a = ask("GET", f"/containers/{cid}/json")
    if a[0] == 404:
        return False
    return bool((data_of(a).get("State") or {"Running": True}).get("Running"))      # no answer: rather count with it


def answers(cid, cmd):
    """Runs the check inside the container."""
    i = data_of(ask("POST", f"/containers/{cid}/exec", {"Cmd": cmd})).get("Id")
    if not i or ask("POST", f"/exec/{i}/start", {"Detach": True})[0] not in (200, 204):
        return False
    for _ in range(40):
        d = data_of(ask("GET", f"/exec/{i}/json"))
        if d and not d.get("Running"):
            return d.get("ExitCode") == 0
        time.sleep(0.25)
    return False


def verify(cid, cmd, seconds):
    """"" = the new container runs and answers, otherwise why not"""
    end = time.time() + seconds
    while True:
        d = data_of(ask("GET", f"/containers/{cid}/json"))
        s = d.get("State") or {}
        if d and (s.get("Restarting") or int(d.get("RestartCount") or 0) > 0 or not s.get("Running")):
            return f"it ended with code {s.get('ExitCode')}"
        if d and answers(cid, cmd):
            return ""
        if time.time() > end:
            return f"no answer within {seconds} s"
        time.sleep(1)


def write_result(cid, folder, result):
    data = json.dumps(result, ensure_ascii=False).encode()
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        i = tarfile.TarInfo("update_result.json")
        i.size, i.mode, i.mtime = len(data), 0o666, int(time.time())
        t.addfile(i, io.BytesIO(data))
    return ask("PUT", f"/containers/{cid}/archive?path={quote(folder)}", raw=b.getvalue())[0]


def remove_image(old, cid):
    """The image of the version before, when it has no name any more. Docker itself refuses while another container uses it."""
    now = data_of(ask("GET", f"/containers/{cid}/json")).get("Image")
    d = data_of(ask("GET", f"/images/{quote(old)}/json")) if old and now and now != old else {}
    if d and not [x for x in d.get("RepoTags") or [] if x and not x.startswith("<none>")]:
        log("image of the version before removed:", ask("DELETE", f"/images/{quote(old)}")[0])


class Failed(Exception):
    """args: why, last lines of the log of the new container"""


def need(answer, what, *ok):
    if answer[0] not in ok:
        raise Failed(what + " " + said(answer), [])
    return answer


def put_in(t, done):
    """Stops the old container and starts the new one under its name. done: how far it got, for the way back."""
    old, name = t["old"], t["name"]
    log("stopping", name)
    ask("POST", f"/containers/{old}/stop?t={t['stop']}", timeout=t["stop"] + 60)
    if runs(old):
        ask("POST", f"/containers/{old}/kill")
        time.sleep(2)
        if runs(old):
            raise Failed("the running version could not be stopped", [])
    need(ask("POST", f"/containers/{old}/rename?name={quote(name)}-before-{int(time.time())}"), "rename", 200, 204)
    done["moved"] = True
    new = done["new"] = data_of(need(ask("POST", f"/containers/create?name={quote(name)}", t["spec"]), "create", 201))["Id"]
    for n, settings in (t.get("networks") or {}).items():
        need(ask("POST", f"/networks/{quote(n)}/connect", {"Container": new, "EndpointConfig": settings or {}}), "network " + n, 200, 204)
    need(ask("POST", f"/containers/{new}/start"), "start", 204, 304)
    log("started, waiting for its answer")
    why = verify(new, t["check"], t["verify"])
    if why:
        raise Failed(why, tail(new))


def go_back(t, done, why, lines):
    """The version before runs again and learns why."""
    log("going back:", why)
    for x in lines[-10:]:
        log("  |", x)
    if done.get("new"):
        ask("POST", f"/containers/{done['new']}/stop?t=10")
        ask("DELETE", f"/containers/{done['new']}?force=true")
    if done.get("moved"):
        ask("POST", f"/containers/{t['old']}/rename?name={quote(t['name'])}")
    write_result(t["old"], t["result"], {**t["about"], "ok": False, "at": time.time(), "detail": "\n".join([why, *lines])[:4000]})
    a = ask("POST", f"/containers/{t['old']}/start")
    log("the version before is back" if a[0] in (204, 304) else "the version before did not start: " + said(a))


def main():
    t, done = json.loads(os.environ["TF_TASK"]), {}
    time.sleep(1.5)                                       # the server still tells its pages what is going on
    try:
        put_in(t, done)
    except Failed as e:
        go_back(t, done, *e.args)
        return 1
    except Exception as e:                                # whatever happened, TrackForge has to run again
        go_back(t, done, f"{type(e).__name__}: {e}"[:300], [])
        return 1
    log("version", t["about"]["to"], "answers")
    ask("DELETE", f"/containers/{t['old']}?force=true")
    remove_image(t.get("image"), done["new"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
