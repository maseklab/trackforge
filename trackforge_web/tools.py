"""FFmpeg and MKVToolNix: the tool set that belongs to this version. The image already carries it; without it the set is
downloaded from GitHub, and until then nothing is checked or repaired."""
import os
import threading

from trackforge_core import texts as core_texts
from trackforge_core import toolset

from . import live, logs, texts

_lock = threading.Lock()
_tools = None
_info = {}
_busy = {"phase": "load", "step": "", "progress": 0.0, "error": ""}
ready = threading.Event()         # tools are known and every program answers


def _root():
    return os.environ.get("TRACKFORGE_TOOLS_DIR") or None


def start(download=True):
    """In its own thread: reading the set takes a moment, downloading it minutes."""
    threading.Thread(target=_load, args=(download and not os.environ.get("TRACKFORGE_NO_DOWNLOAD"),), name="tools", daemon=True).start()


def _load(download):
    global _tools, _info
    try:
        st = toolset.status(_root())
        if not st.usable and download:
            _install()
        t, st = toolset.find_tools(_root(), mode="auto")
        info = toolset.describe(t, st)
        good = all(info["versions"].get(n) for n in toolset.NAMES)
        with _lock:
            _tools, _info = t, info
        if good:
            ready.set()
            logs.say("log_tools", info["set"] or texts.tr("tools_own"))
        else:
            _busy["error"] = _busy["error"] or texts.tr("tools_missing")
            logs.say("log_tools_missing", ", ".join(n for n in toolset.NAMES if not info["versions"].get(n)), level="error")
    except Exception as e:
        _busy["error"] = str(e)[:300]
        logs.say("log_tools_failed", _busy["error"], level="error")
    finally:
        _busy["phase"] = ""
        live.bump("settings")


def _install():
    _busy.update(phase="install", error="", progress=0.0)
    logs.say("log_tools_download")
    try:
        toolset.install(_root(), progress=lambda x: _busy.update(progress=float(x)),
                        on_step=lambda code: _busy.update(step=core_texts.toolset_step(code, texts.current)))
    except toolset.ToolsetError as e:
        _busy["error"] = core_texts.toolset_error(e.code, getattr(e, "detail", ""), texts.current)
        logs.say("log_tools_failed", _busy["error"], level="error")


def retry():
    if ready.is_set() or _busy["phase"]:
        return False
    _busy.update(phase="load", error="")
    start(True)
    return True


def wait_ready(stop=None):
    while not ready.wait(0.3):
        if stop is not None and stop.is_set():
            return False
    return True


def get():
    wait_ready()
    with _lock:
        return _tools


def describe():
    with _lock:
        info = dict(_info)
    return {"ready": ready.is_set(), "set": info.get("set") or "", "wanted": info.get("wanted") or "", "source": info.get("source") or "",
            "verified": bool(info.get("verified")), "versions": info.get("versions") or {}, **_busy}
