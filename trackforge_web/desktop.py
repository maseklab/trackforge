"""TrackForge as an application for Windows: the same server and pages as in the container, only for this computer, with an icon next to
the clock. Started by windows/run.pyw, which also starts it again and exchanges it for a newer version.

Everything here answers only to this computer: choosing folders, the settings of the application, its update and its end."""
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from trackforge_core.plan import EXT_AUDIO, SUB_CODECS

from . import config, db, jobs, library, live, logs, signin, storage, texts, update
from .update import E

DEFAULTS = {"port": 8484, "lan": False, "auto_update": True, "window": "app"}
EXTERNAL = (*SUB_CODECS, *EXT_AUDIO)
FILE = os.path.join(E.home(), "desktop.json")
router = APIRouter(prefix="/api/desktop")
port = 0                                  # where the server really listens
_code = {"rc": None}                      # how the server should end
_end = threading.Event()
_picking = threading.Lock()


def conf():
    return {**DEFAULTS, **{k: v for k, v in (E.read_json(FILE) or {}).items() if k in DEFAULTS}}


def here(request: Request):
    """Is the page open on this computer, not on a phone or another one in the network? The name in the address has to be that of this computer as well: a page from the
    internet can make its own name lead here, and a proxy on this computer brings in others."""
    name = (request.headers.get("host") or "").strip().lower()
    name = name[1:].split("]")[0] if name.startswith("[") else name.rsplit(":", 1)[0]
    return signin.SEC.client_ip(request) in ("127.0.0.1", "::1") and name in ("127.0.0.1", "::1", "localhost")


def local(request: Request):
    if not here(request):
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


VERBS = (r"Software\Classes\SystemFileAssociations\.mkv\shell\TrackForge", r"Software\Classes\Directory\shell\TrackForge")


def explorer(on=None):
    """Is "Open in TrackForge" in the menu of Explorer, for MKV files and for folders? on: changes it."""
    if os.name != "nt":
        return False
    import winreg
    user, exe = winreg.HKEY_CURRENT_USER, E.path_of("TrackForge.exe")
    command = f'"{exe}" --open "%1"'
    for v in VERBS if on is not None else ():
        if on:
            with winreg.CreateKey(user, v) as k:
                for name, value in (("", texts.tr("desk_explorer_item")), ("Icon", f'"{exe}",0'), ("MultiSelectModel", "Single")):
                    winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
            with winreg.CreateKey(user, v + r"\command") as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command)
        else:
            for name in (v + r"\command", v):
                try:
                    winreg.DeleteKey(user, name)
                except OSError:
                    pass
    try:
        with winreg.OpenKey(user, VERBS[0] + r"\command") as k:
            return on is None or winreg.QueryValueEx(k, "")[0] == command
    except OSError:
        return False


_opened = {}                              # the last film or folder that came from Explorer: {"path", "name", "at"}


def _watch():
    """windows/run.pyw leaves the path of a film chosen in Explorer in a file: it cannot sign in, and everything in this folder is the user's own."""
    f = os.path.join(E.home(), "open.json")
    while not _end.wait(0.4):
        if not os.path.exists(f):
            continue
        w = E.read_json(f) or {}
        try:
            os.remove(f)
        except OSError:
            continue
        path = config.add_quick(w.get("path"))
        if path:
            _opened.update(path=path, name=os.path.basename(path) or path, at=time.time())
            live.bump("settings")
        else:
            logs.say("log_open_gone", str(w.get("path") or "")[:300], level="warn")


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
def leave(rc=E.QUIT):
    if rc == E.UPDATE:
        try:
            db.backup()                                   # another version is going to open it
        except (OSError, sqlite3.Error) as e:
            logs.say("log_backup_failed", str(e)[:200], level="warn")
    _code["rc"] = rc
    _end.set()


# --- for the pages ------------------------------------------------------------------------------------
_lan = {"at": 0.0, "ip": ""}


def address():
    """Where other devices at home find the pages, "" when they may not. Nothing is sent: the system only says which way it would go."""
    if not _started.get("lan"):
        return ""
    if time.time() - _lan["at"] > 60:
        ip = ""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))                       # an address no computer has (RFC 5737)
                ip = s.getsockname()[0]
        except OSError:
            pass
        _lan.update(at=time.time(), ip="" if ip.startswith("127.") or ip == "0.0.0.0" else ip)
    return f"http://{_lan['ip']}:{port}" if _lan["ip"] else ""


def view():
    c = conf()
    return {**c, "address": address(), "real_port": port, "autostart": autostart(), "explorer": explorer(), "folders": [r for r in config.listed() if not r["quick"]], "update": update.view(), "program": E.ROOT, "data": E.home()}


def state(request, hidden=False):
    """The same for the state of the pages, which come for it every other second: somebody is looking."""
    if not hidden:
        update.page_seen()
    return {**view(), "here": here(request), "opened": dict(_opened) or None}


class Folder(BaseModel):
    path: str = ""
    source: bool = False


class Pick(BaseModel):
    what: str = "folder"          # folder | film (an MKV) | video (any film) | track (subtitles or sound)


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


FILES = {"film": config.MEDIA_EXT, "video": config.VIDEO_EXT, "track": EXTERNAL}


@router.post("/pick")
def pick(request: Request, data: Pick = Pick()):
    """The usual window of Windows for choosing a folder or a file. It opens on the screen of this computer, so only from there."""
    local(request)
    if not _picking.acquire(blocking=False):
        raise HTTPException(409, "pick_open")
    try:
        kind = data.what if data.what in FILES else "folder"
        r = subprocess.run([sys.executable, os.path.join(E.APP, "windows", "pick_folder.pyw"), texts.tr("desk_pick_title" if kind == "folder" else "desk_pick_" + kind)] + (
                           [texts.tr("desk_files_" + kind), " ".join("*" + x for x in FILES[kind])] if kind in FILES else []),
                           capture_output=True, env={**os.environ, "PYTHONUTF8": "1"}, **E.HIDDEN)
        if r.returncode:
            raise HTTPException(409, "pick_failed")
        return {"path": r.stdout.decode("utf-8", "replace").strip()}
    finally:
        _picking.release()


@router.post("/quick")
def quick(data: Folder, request: Request):
    """A film or a folder anywhere on this computer for quick work; it is not added to the library."""
    local(request)
    path = config.add_quick(data.path)
    if not path:
        raise HTTPException(400, "film_gone")
    library.tidy_quick()
    return {"path": path, "name": os.path.basename(path) or path}


@router.post("/show")
def show(data: Folder, request: Request):
    """Shows a file in Explorer."""
    local(request)
    path = config.readable(data.path)
    if not path or not os.path.exists(path):
        raise HTTPException(404, "film_gone")
    if os.name == "nt":
        subprocess.Popen(f'explorer /select,"{path}"')    # one string: Explorer reads the quotes itself
    return {"ok": True}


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
    name = next((r["name"] for r in config.listed() if config._same(r["path"], data.path)), "")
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
    if "explorer" in v:
        explorer(bool(v["explorer"]))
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
    update.start(busy=jobs.busy, ready=lambda: leave(E.UPDATE), auto=lambda: conf()["auto_update"])
    threading.Thread(target=shortcut, daemon=True).start()
    threading.Thread(target=_watch, name="open", daemon=True).start()
    if explorer():                                                # the program may have been moved, or speaks another language now
        explorer(True)
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *a: leave())
        signal.signal(signal.SIGINT, lambda *a: leave())
    if os.name == "nt":
        from . import tray
        tray.run(_end, port, jobs.busy, leave, awake)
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
