"""Where the web application lives: folders, port, version. Everything comes from the environment, so the same code runs in
the container, in the Windows application and in tests.

The container has its films under one folder (MEDIA) and every folder in it is a library. In the Windows application films lie anywhere,
so the user chooses the folders and their list is kept in folders.json."""
import json
import os
import re
import threading
from pathlib import Path

from trackforge_core import __version__

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
VERSION = __version__

DATA = os.path.abspath(os.environ.get("TRACKFORGE_DATA") or "/data")
MEDIA = os.path.abspath(os.environ.get("TRACKFORGE_MEDIA") or "/media")
# films a dub is taken from, for example downloads: read only, never a library
SOURCES = os.path.abspath(os.environ.get("TRACKFORGE_SOURCES") or "/sources")
TEMP = os.path.abspath(os.environ.get("TRACKFORGE_TEMP") or os.path.join(DATA, "temp"))
PORT = int(os.environ.get("TRACKFORGE_PORT") or 8484)
DESKTOP = os.environ.get("TRACKFORGE_DESKTOP") == "1"     # the Windows application (desktop.py)

# folders a NAS or a system keeps for itself; never a part of a library
SKIP_DIRS = {"@eadir", "#recycle", "#snapshot", "$recycle.bin", "system volume information", "lost+found", ".trash", ".trashes"}
MEDIA_EXT = (".mkv",)
VIDEO_EXT = (".mkv", ".mka", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".mov", ".webm", ".mpg", ".mpeg", ".wmv", ".ogm")


def version_key(v):
    """For comparing versions: 0.36.0-dev.2 < 0.36.0-dev.10 < 0.36.0"""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-([a-z]+)\.(\d+))?", v or "")
    return (int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1, m[4] or "", int(m[5] or 0)) if m else (0,)


def skipped_dir(name):
    n = name.lower()
    return n in SKIP_DIRS or n.startswith((".", "@"))


_lock = threading.Lock()
# the chosen folders: [{"name", "path", "source", "quick", "flat"}]. quick = not a library: a film (flat: only files right in the folder) or a folder
# somewhere on this computer that was chosen for quick work
_listed = None
QUICK_KEEP = 40


def listed():
    """The folders chosen by the user (only the Windows application)."""
    global _listed
    with _lock:
        if _listed is None:
            try:
                with open(os.path.join(DATA, "folders.json"), encoding="utf-8") as fh:
                    rows = json.load(fh)
                _listed = [{"name": str(r["name"]), "path": str(r["path"]), "source": bool(r.get("source")), "quick": bool(r.get("quick")), "flat": bool(r.get("flat"))} for r in rows]
            except (OSError, ValueError, KeyError, TypeError):
                _listed = []
        return list(_listed)


def _store(rows):
    global _listed
    path = os.path.join(DATA, "folders.json")
    with _lock:
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=2)
        os.replace(path + ".new", path)
        _listed = rows


def add_folder(path, source=False):
    """Adds a folder; returns its row, or the reason why not (text code). A folder inside another chosen one is already there."""
    path = str(path or "").strip().strip('"')
    if not path or not os.path.isabs(path) or not os.path.isdir(path):
        return "folder_unreadable"
    real = os.path.realpath(path)                         # a network drive by its real address: a letter of a drive can change
    rows = [r for r in listed() if not (r["quick"] and (_same(r["path"], real) or _under(r["path"], real)))]      # what was only for quick work belongs to it now
    if any(_same(real, r["path"]) or _under(real, r["path"]) for r in rows if r["source"] == source and not r["quick"]):
        return "folder_twice"
    row = {"name": _free_name(real, rows), "path": real, "source": bool(source), "quick": False, "flat": False}
    _store(rows + [row])
    return row


def _free_name(real, rows):
    name = base = os.path.basename(real.rstrip("\\/")) or real.rstrip("\\/")
    n = 2
    while any(r["name"].lower() == name.lower() for r in rows):
        name, n = f"{base} ({n})", n + 1
    return name


def add_quick(path):
    """A film or a folder anywhere on this computer, chosen for quick work: it may be read and the result written next to it, but it does not become a library. Of a
    film only the files in its own folder may be touched. Returns the real path, "" = there is nothing."""
    path = str(path or "").strip().strip('"')
    if not path or not os.path.isabs(path) or not os.path.exists(path):
        return ""
    real, rows = os.path.realpath(path), listed()
    flat = not os.path.isdir(real)
    d = os.path.dirname(real) if flat else real
    if any(not r["source"] and not r["flat"] and (_same(d, r["path"]) or _under(d, r["path"])) or flat and r["flat"] and _same(d, r["path"]) for r in rows):
        return real
    rows = [r for r in rows if not (r["quick"] and _same(r["path"], d))]
    rows.append({"name": _free_name(d, rows), "path": d, "source": False, "quick": True, "flat": flat})
    old = [r for r in rows if r["quick"]][:-QUICK_KEEP]
    _store([r for r in rows if r not in old])
    return real


def is_quick(path):
    """Does a film lie only in a folder chosen for quick work?"""
    r = _row_of(path) if DESKTOP else None
    return r is not None and r["quick"]


def drop_folder(path):
    rows = listed()
    left = [r for r in rows if not _same(r["path"], path)]
    if len(left) == len(rows):
        return False
    _store(left)
    return True


def folders(base=None):
    """Connected folders: every folder right under MEDIA (or SOURCES), and MEDIA itself when films lie directly in it. Reads the disk."""
    if DESKTOP:
        return [{"name": r["name"], "path": r["path"], "self": False} for r in listed() if r["source"] == (base == SOURCES) and not r["quick"]]
    out, base = [], base or MEDIA
    try:
        entries = sorted(os.scandir(base), key=lambda e: e.name.lower())
    except OSError:
        return out
    if any(e.name.lower().endswith(MEDIA_EXT) and e.is_file() for e in entries):
        out.append({"name": os.path.basename(base) or base, "path": base, "self": True})
    for e in entries:
        try:
            if e.is_dir() and not skipped_dir(e.name):
                out.append({"name": e.name, "path": os.path.join(base, e.name), "self": False})
        except OSError:
            continue
    return out


def _same(a, b):
    return os.path.normcase(a.rstrip("\\/") or a) == os.path.normcase(b.rstrip("\\/") or b)


def _under(path, base):
    """Does path lie in base (not base itself)?"""
    try:
        return not _same(path, base) and _same(os.path.commonpath([path, base]), base)
    except ValueError:                                    # another drive
        return False


def _covers(r, path):
    """Does a path belong to a chosen folder? Of a folder opened for one film (flat) only the files right in it do."""
    return _same(path, r["path"]) or (_same(os.path.dirname(path), r["path"]) and not os.path.isdir(path) if r["flat"] else _under(path, r["path"]))


def _row_of(path):
    """The chosen folder a path lies in, the nearest one."""
    rows = [r for r in listed() if _covers(r, path)]
    return max(rows, key=lambda r: (len(r["path"]), not r["quick"])) if rows else None


def no_deeper(path):
    """A folder opened only for the films right in it: one of them was chosen for quick work."""
    r = _row_of(path) if DESKTOP else None
    return r is not None and r["flat"]


def is_root(path):
    """A connected folder itself: there is no way up from it."""
    if DESKTOP:
        r = _row_of(path)
        return r is not None and _same(path, r["path"])
    return path in (MEDIA, SOURCES) or os.path.dirname(path) in (MEDIA, SOURCES)


def is_source(path):
    """Only for reading: files with a dub."""
    if DESKTOP:
        r = _row_of(path)
        return r is not None and r["source"]
    return _same(path, SOURCES) or _under(path, SOURCES)


def root_of(path):
    """The connected folder a film lies in."""
    if DESKTOP:
        r = _row_of(path)
        return r["path"] if r else os.path.dirname(path)
    base = SOURCES if _under(path, SOURCES) else MEDIA
    rel = os.path.relpath(path, base).split(os.sep)
    return os.path.join(base, rel[0]) if len(rel) > 1 else base


def folder_name(path):
    """Name of that folder for the pages."""
    if DESKTOP:
        r = _row_of(path)
        return r["name"] if r else os.path.basename(os.path.dirname(path))
    return os.path.basename(root_of(path))


def shown(path):
    """The path as the user knows it: from the connected folder on."""
    if DESKTOP:
        r = _row_of(path)
        if not r:
            return path
        return r["name"] if _same(path, r["path"]) else r["name"] + "/" + os.path.relpath(path, r["path"]).replace(os.sep, "/")
    base = SOURCES if _under(path, SOURCES) else MEDIA
    return os.path.relpath(path, base).replace(os.sep, "/") if _under(path, base) else path


def real(path):
    """The other way round: a path as the pages show it. None = there is nothing like that."""
    parts = [x for x in str(path or "").replace("\\", "/").split("/") if x]
    if not parts:
        return None
    some = [os.path.join(r["path"], *parts[1:]) for r in listed() if r["name"].lower() == parts[0].lower()] if DESKTOP else [os.path.join(b, *parts) for b in (MEDIA, SOURCES)]
    return next((p for p in map(readable, some) if p and os.path.exists(p)), None)


def shown_dir(path):
    """The same for the folder of a film; "" when it lies directly in the only folder there is."""
    d = os.path.dirname(path)
    return "" if not DESKTOP and d == MEDIA else shown(d)


def alive(root):
    """Is the folder really connected? A drive that fell off leaves an empty folder behind. Reads the disk."""
    try:
        with os.scandir(root) as it:
            return next(it, None) is not None
    except OSError:
        return False


def inside(path):
    """The real path when it lies in a connected library, otherwise None. A link that leads out does not count. Only here
    anything may be written."""
    return _inside(path, False)


def readable(path):
    """The same for reading: libraries and folders with sources."""
    return _inside(path, False) or _inside(path, True)


def _inside(path, source):
    if not path or "\x00" in path:
        return None
    real = os.path.realpath(path)
    if DESKTOP:
        return real if any(_covers(r, real) for r in listed() if r["source"] == source) else None
    base = os.path.realpath(SOURCES if source else MEDIA)
    # the folder itself only when films lie right in it: otherwise it belongs to the container, and what is written there is lost with it
    return real if _under(real, base) or _same(real, base) and any(f["self"] for f in folders(SOURCES if source else MEDIA)) else None
