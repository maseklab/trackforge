"""TrackForge as an application for Windows: the same server and pages as in the container, only for this computer, with an icon next to
the clock. Started by windows/run.pyw, which also starts it again and exchanges it for a newer version.

Everything here answers only to this computer: choosing folders, the settings of the application, its update and its end."""
import os
import socket
import subprocess
import sys
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import config, jobs, library, live, logs, storage, texts, update
from .update import E

DEFAULTS = {"port": 8484, "lan": False, "auto_update": True, "window": "app"}
FILE = os.path.join(E.home(), "desktop.json")
router = APIRouter(prefix="/api/desktop")
port = 0                                  # where the server really listens
_code = {"rc": None}                      # how the server should end
_end = threading.Event()
_picking = threading.Lock()


def conf():
    return {**DEFAULTS, **{k: v for k, v in (E.read_json(FILE) or {}).items() if k in DEFAULTS}}


def local(request: Request):
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "only_here")


# --- starting with Windows ----------------------------------------------------------------------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _command():
    return f'"{E.path_of("TrackForge.exe")}" --background'


def autostart(on=None):
    """Is TrackForge started with Windows (after signing in)? on: changes it."""
    if os.name != "nt":
        return False
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on is True:
            winreg.SetValueEx(k, "TrackForge", 0, winreg.REG_SZ, _command())
        elif on is False:
            try:
                winreg.DeleteValue(k, "TrackForge")
            except OSError:
                pass
        try:
            return winreg.QueryValueEx(k, "TrackForge")[0] == _command()
        except OSError:
            return False


def shortcut():
    """TrackForge in the Start menu. Made once; when the user deletes it, it does not come back."""
    mark = os.path.join(E.home(), "shortcut")
    if os.name != "nt" or os.path.exists(mark) or os.environ.get("TRACKFORGE_NO_WINDOW"):
        return
    link = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "TrackForge.lnk")
    env = {**os.environ, "TF_LINK": link, "TF_EXE": E.path_of("TrackForge.exe"), "TF_DIR": E.ROOT}
    ps = "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:TF_LINK);$s.TargetPath=$env:TF_EXE;$s.WorkingDirectory=$env:TF_DIR;$s.Save()"
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], env=env, timeout=60, **E.HIDDEN)
        with open(mark, "w", encoding="utf-8") as fh:
            fh.write(link)
    except (OSError, subprocess.SubprocessError):
        pass


# --- the end ------------------------------------------------------------------------------------------
def busy():
    """Work that an exchange or the end would interrupt: running jobs, measured films, a check of the library."""
    n = jobs.numbers()["RUNNING"] + len(live.work)
    return n + (1 if library.CHECK.view.get("running") else 0)


def leave(rc=E.QUIT):
    _code["rc"] = rc
    _end.set()


# --- for the pages ------------------------------------------------------------------------------------
def view():
    c = conf()
    return {**c, "real_port": port, "autostart": autostart(), "folders": config.listed(), "update": update.view(), "program": E.ROOT, "data": E.home()}


def state(hidden=False):
    """The same for the state of the pages, which come for it every other second: somebody is looking."""
    if not hidden:
        update.page_seen()
    return view()


class Folder(BaseModel):
    path: str = ""
    source: bool = False


class Change(BaseModel):
    values: dict = {}


class Action(BaseModel):
    action: str = ""


def _changed():
    storage.poke()
    live.bump("settings", "library")


@router.get("")
def get():
    return view()


@router.post("/pick")
def pick(request: Request):
    """The usual window of Windows for choosing a folder. It opens on the screen of this computer, so only from there."""
    local(request)
    if not _picking.acquire(blocking=False):
        raise HTTPException(409, "pick_open")
    try:
        r = subprocess.run([sys.executable, os.path.join(E.APP, "windows", "pick_folder.pyw"), texts.tr("desk_pick_title")],
                           capture_output=True, env={**os.environ, "PYTHONUTF8": "1"}, **E.HIDDEN)
        if r.returncode:
            raise HTTPException(409, "pick_failed")
        return {"path": r.stdout.decode("utf-8", "replace").strip()}
    finally:
        _picking.release()


@router.post("/folders")
def add_folder(data: Folder, request: Request):
    local(request)
    r = config.add_folder(data.path, data.source)
    if isinstance(r, str):
        raise HTTPException(400, r)
    logs.say("log_folder_added", r["name"], r["path"])
    _changed()
    return r


@router.post("/folders/drop")
def drop_folder(data: Folder, request: Request):
    local(request)
    name = next((r["name"] for r in config.listed() if r["path"] == data.path), "")
    if not config.drop_folder(data.path):
        raise HTTPException(404, "folder_unreadable")
    library.forget(name)
    logs.say("log_folder_dropped", name)
    _changed()
    return {"ok": True}


@router.post("")
def change(data: Change, request: Request):
    local(request)
    c, v = conf(), data.values
    if "autostart" in v:
        autostart(bool(v["autostart"]))
    for k in ("lan", "auto_update"):
        if k in v:
            c[k] = bool(v[k])
    if v.get("window") in ("app", "browser"):
        c["window"] = v["window"]
    if "port" in v:
        if not str(v["port"]).isdigit() or not 1024 <= int(v["port"]) <= 65535:
            raise HTTPException(400, "port_wrong")
        c["port"] = int(v["port"])
    E.write_json(FILE, {**(E.read_json(FILE) or {}), **c})
    live.bump("settings")
    return {**view(), "restart": c["port"] != port or c["lan"] != _started.get("lan")}


@router.post("/do")
def do(data: Action, request: Request):
    """check | install (now, running work goes on after the start) | restart | quit"""
    local(request)
    if data.action == "check":
        update.poke()
    elif data.action == "install":
        if not E.staged():
            raise HTTPException(409, "update_not_ready")
        leave(E.UPDATE)
    elif data.action == "restart":
        leave(E.RESTART)
    elif data.action == "quit":
        leave(E.QUIT)
    else:
        raise HTTPException(400, "unknown")
    return {"ok": True}


# --- running ------------------------------------------------------------------------------------------
_started = {}


def free_port(want, host):
    """The wanted port, or the next free one: another program may have it already."""
    for p in [want] + list(range(want + 1, want + 30)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if os.name == "posix":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, p))
                return p
            except OSError:
                continue
    return want


def awake(on):
    """While something is being made, the computer does not fall asleep (the screen may)."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if on else 0))


def main():
    global port
    import signal

    import uvicorn

    c = conf()
    host = "0.0.0.0" if c["lan"] else "127.0.0.1"
    port = config.PORT = free_port(c["port"], host)
    _started.update(lan=c["lan"])
    os.makedirs(config.DATA, exist_ok=True)
    from .app import app
    srv = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning", timeout_graceful_shutdown=2, server_header=False))
    th = threading.Thread(target=srv.run, name="server", daemon=True)
    th.start()
    for _ in range(600):
        if srv.started or not th.is_alive():
            break
        time.sleep(0.1)
    if not srv.started:
        return 1
    E.write_json(os.path.join(E.home(), "running.json"), {"port": port, "pid": os.getpid()})
    if port != c["port"]:
        logs.say("log_port_taken", c["port"], port, level="warn")
    update.start(busy=busy, ready=lambda: leave(E.UPDATE), auto=lambda: conf()["auto_update"])
    threading.Thread(target=shortcut, daemon=True).start()
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *a: leave())
        signal.signal(signal.SIGINT, lambda *a: leave())
    if os.name == "nt":
        from . import tray
        tray.run(_end, port, busy, leave, awake)
    else:
        while not _end.wait(0.5):
            if not th.is_alive():
                return 1
    srv.should_exit = True
    th.join(25)
    try:
        os.remove(os.path.join(E.home(), "running.json"))
    except OSError:
        pass
    return _code["rc"] or 0


if __name__ == "__main__":
    from trackforge_web import desktop                           # the module the server uses, not a second copy of it
    rc = desktop.main()
    sys.stdout.flush()
    os._exit(rc)                                                 # threads waiting for a network drive must not hold the end
