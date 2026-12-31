"""Connected folders, seen by their own thread. A page never waits for a network drive: it gets the last known state, and when
the drive does not answer, it says so."""
import os
import shutil
import threading
import time

from . import config, live, logs

EVERY = 15.0
STALL = 10.0

_view = []
_last = {"asked": 0.0, "answered": 0.0}
_stop = threading.Event()
_poke = threading.Event()


def _read():
    out = []
    for f in config.folders() + config.folders(config.SOURCES):
        try:
            du = shutil.disk_usage(f["path"])
            total, free = du.total, du.free
        except OSError:
            total = free = 0
        out.append({"name": f["name"], "path": f["path"], "source": config.is_source(f["path"]), "writable": os.access(f["path"], os.W_OK), "total": total, "free": free})
    return out


def _loop():
    global _view
    while not _stop.is_set():
        _last["asked"] = time.time()
        try:
            new = _read()
        except OSError as e:
            new = _view
            logs.add(str(e)[:200], "warn")
        if [(x["name"], x["writable"]) for x in new] != [(x["name"], x["writable"]) for x in _view]:
            live.bump("settings")
        _view = new
        _last["answered"] = time.time()
        _poke.wait(EVERY)
        _poke.clear()


def start():
    _stop.clear()
    threading.Thread(target=_loop, name="storage", daemon=True).start()


def stop():
    _stop.set()
    _poke.set()


def poke():
    """The list of folders changed: look now."""
    _poke.set()


def view():
    waiting = time.time() - _last["asked"] if _last["asked"] > _last["answered"] else 0.0
    return {"folders": [f for f in _view if not f["source"]], "sources": [f for f in _view if f["source"]], "stalled": round(waiting) if waiting > STALL else 0, "known": _last["answered"] > 0}
