"""Choosing films and folders on the disk: only connected folders, libraries and sources. Reads the disk when asked."""
import os

from trackforge_core.plan import is_external

from . import config

LIMIT = 5000


def _row(e):
    try:
        st = e.stat()
        return {"name": e.name, "path": e.path, "size": st.st_size, "mtime": st.st_mtime}
    except OSError:
        return None


def roots(write=False):
    """The first level: connected folders. write: only those where a film can be saved."""
    out = [{"name": f["name"], "path": f["path"], "source": False} for f in config.folders()]
    if not write:
        out += [{"name": f["name"], "path": f["path"], "source": True} for f in config.folders(config.SOURCES)]
    return out


def crumbs(p):
    """The way from the connected folder down to p: [{"name", "path"}]."""
    out = []
    while p:
        out.insert(0, {"name": config.shown(p).replace("\\", "/").rstrip("/").split("/")[-1] or p, "path": p})
        up = os.path.dirname(p)
        if config.is_root(p) or up == p or not config.readable(up):
            break
        p = up
    return out


def look(path="", kind="video"):
    """kind: video | track | dir (a folder with a series) | out (where films can be saved) | place (a film or a folder of a library, for the page Tools). An unknown or
    foreign path shows the connected folders."""
    write = kind in ("out", "place")
    p = config.inside(path) if write else config.readable(path)
    if p and os.path.isfile(p):
        p = os.path.dirname(p)
    while p and not os.path.isdir(p):                     # the folder chosen last is gone: the nearest one above it
        up = os.path.dirname(p)
        p = (config.inside(up) if write else config.readable(up)) if up != p else None
    if not p:
        return {"path": "", "shown": "", "crumbs": [], "parent": None, "dirs": roots(write), "files": [], "more": False}
    ok = {"video": lambda n: n.lower().endswith(config.VIDEO_EXT) and not n.lower().endswith(".mka"), "track": is_external, "out": lambda n: False,
          "place": lambda n: n.lower().endswith(config.MEDIA_EXT)}.get(kind)
    ok = ok or (lambda n: n.lower().endswith(config.VIDEO_EXT))
    dirs, files, flat = [], [], config.no_deeper(p)
    with os.scandir(p) as it:
        for e in it:
            if len(dirs) + len(files) >= LIMIT:
                break
            try:
                if e.is_symlink() and not (config.inside(e.path) if write else config.readable(e.path)):
                    continue                              # a link that leads out: nothing behind it may be used
                if e.is_dir():
                    if not config.skipped_dir(e.name) and not flat:
                        dirs.append({"name": e.name, "path": e.path})
                elif ok(e.name) and not e.name.startswith((".", "_dts_tmp_")) and e.is_file():
                    r = _row(e)
                    if r:
                        files.append(r)
            except OSError:
                continue
    if len(dirs) <= 1500:                                 # newest first needs the time of every folder
        for d in dirs:
            try:
                d["mtime"] = os.stat(d["path"]).st_mtime
            except OSError:
                d["mtime"] = 0
    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())
    up = os.path.dirname(p)
    return {"path": p, "shown": config.shown(p), "crumbs": crumbs(p), "parent": "" if config.is_root(p) or not config.readable(up) else up, "dirs": dirs, "files": files,
            "more": len(dirs) + len(files) >= LIMIT}
