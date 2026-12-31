"""Where the web application lives: folders, port, version. Everything comes from the environment, so the same code runs in
the container and in tests."""
import os
from pathlib import Path

from trackforge_core import __version__

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
VERSION = __version__

DATA = os.path.abspath(os.environ.get("TRACKFORGE_DATA") or "/data")
MEDIA = os.path.abspath(os.environ.get("TRACKFORGE_MEDIA") or "/media")
TEMP = os.path.abspath(os.environ.get("TRACKFORGE_TEMP") or os.path.join(DATA, "temp"))
PORT = int(os.environ.get("TRACKFORGE_PORT") or 8484)

# folders a NAS or a system keeps for itself; never a part of a library
SKIP_DIRS = {"@eadir", "#recycle", "#snapshot", "$recycle.bin", "system volume information", "lost+found", ".trash", ".trashes"}
MEDIA_EXT = (".mkv",)


def skipped_dir(name):
    n = name.lower()
    return n in SKIP_DIRS or n.startswith((".", "@"))


def folders():
    """Connected folders: every folder right under MEDIA, and MEDIA itself when films lie directly in it. Reads the disk."""
    out = []
    try:
        entries = sorted(os.scandir(MEDIA), key=lambda e: e.name.lower())
    except OSError:
        return out
    if any(e.name.lower().endswith(MEDIA_EXT) and e.is_file() for e in entries):
        out.append({"name": os.path.basename(MEDIA) or MEDIA, "path": MEDIA, "self": True})
    for e in entries:
        try:
            if e.is_dir() and not skipped_dir(e.name):
                out.append({"name": e.name, "path": os.path.join(MEDIA, e.name), "self": False})
        except OSError:
            continue
    return out


def root_of(path):
    """The connected folder a film lies in."""
    rel = os.path.relpath(path, MEDIA).split(os.sep)
    return os.path.join(MEDIA, rel[0]) if len(rel) > 1 else MEDIA


def alive(root):
    """Is the folder really connected? A drive that fell off leaves an empty folder behind. Reads the disk."""
    try:
        with os.scandir(root) as it:
            return next(it, None) is not None
    except OSError:
        return False


def inside(path):
    """The real path when it lies in a connected folder, otherwise None. A link that leads out does not count."""
    if not path or "\x00" in path:
        return None
    real, base = os.path.realpath(path), os.path.realpath(MEDIA)
    return real if real != base and os.path.commonpath([real, base]) == base else None
