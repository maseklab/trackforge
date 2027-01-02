"""Picture subtitles read as text: where what was read is kept, what the page shows and what a person has put right.

Every film has a folder of its own in the data of the application (named by its path), with one file for every track
(trackforge_core.ocr.Reading) and film.json with the numbers the library works with (the column Film.texts):
  at, state: read (only read) | added (the text is in the film), ok: somebody looked at the doubtful captions, edited: changed since it was
  added, seen: [size, mtime_ns] of the film, tracks: [{file, idx, mkv_id, lang, role, codec, status, captions, cues, doubt, sure, uid}]"""
import hashlib
import json
import os
import shutil
import threading
import time

from trackforge_core import ocr

from . import config
from .db import ACTIVE, Film, Job, read

ROWS = 60                                    # captions sent to the page at once
LONGEST = 2000                               # letters of one caption
_lock = threading.RLock()                    # the page changes one file at a time


def home():
    return os.path.join(config.DATA, "texts")


def folder(path):
    return os.path.join(home(), hashlib.sha1(path.encode("utf-8", "surrogatepass")).hexdigest()[:20])


def job_folder(job_id):
    return os.path.join(home(), f"job_{job_id}")


def _seen(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _write(d, column):
    with open(os.path.join(d, "film.json.tmp"), "w", encoding="utf-8") as fh:
        json.dump(column, fh, ensure_ascii=False)
    os.replace(os.path.join(d, "film.json.tmp"), os.path.join(d, "film.json"))
    return column


def _rows(d):
    """Numbers of the tracks in a folder."""
    out = []
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if name.endswith(".json") and name != "film.json":
            out.append({"file": name, **ocr.load(os.path.join(d, name)).brief()})
    return out


def note(path, state, d=None):
    """Makes film.json of what is in the folder of a film; returns the column, {} = nothing was read."""
    d = d or folder(path)
    rows = _rows(d)
    if not rows:
        shutil.rmtree(d, ignore_errors=True)
        return {}
    return _write(d, {"at": time.time(), "state": state, "ok": False, "edited": False, "seen": _seen(path), "tracks": rows})


def keep(path, job_id):
    """After a job: the texts it put into the film now at this path belong to that film. Without texts nothing happens."""
    src = job_folder(job_id)
    if not os.path.isdir(src):
        return
    try:
        with _lock:
            dst = folder(path)
            shutil.rmtree(dst, ignore_errors=True)
            os.replace(src, dst)
            note(path, "added")
    except OSError:
        shutil.rmtree(src, ignore_errors=True)


def about(path, size, mtime_ns):
    """The column of a film as the disk has it; {} when nothing was read or the film is another one now."""
    try:
        with open(os.path.join(folder(path), "film.json"), encoding="utf-8") as fh:
            c = json.load(fh)
        return c if c.get("seen") == [size, mtime_ns] else {}
    except (OSError, ValueError):
        return {}


def touch(path):
    """A repair has changed something else in the film: its text is still in it."""
    try:
        with _lock, open(os.path.join(folder(path), "film.json"), encoding="utf-8") as fh:
            c = json.load(fh)
            if c.get("state") == "added":
                _write(folder(path), {**c, "seen": _seen(path)})
    except (OSError, ValueError):
        pass


def tidy():
    """Folders of films that are not in the library any more and of jobs that ended otherwise."""
    if not os.path.isdir(home()):
        return
    there = os.listdir(home())                             # before the jobs are asked: one that starts now is among them
    with read() as s:
        known = {os.path.basename(folder(p)) for (p,) in s.query(Film.path).filter(Film.texts.isnot(None)).all()}
        known |= {os.path.basename(job_folder(i)) for (i,) in s.query(Job.id).filter(Job.status.in_(ACTIVE)).all()}
    for name in there:
        d = os.path.join(home(), name)
        if name not in known and os.path.isdir(d) and (name.startswith("job_") or time.time() - os.path.getmtime(d) > 30 * 86400):
            shutil.rmtree(d, ignore_errors=True)


def doubt(column):
    """Doubtful captions nobody has looked at yet."""
    return 0 if (column or {}).get("ok") else sum(t["doubt"] for t in (column or {}).get("tracks", []) if t["status"] == "read")


def ready(f):
    """Files for the repair of a film, None = it has to be read first."""
    c = f.texts or {}
    if c.get("seen") != [f.size, f.mtime_ns]:
        return None
    files = [os.path.join(folder(f.path), t["file"]) for t in c.get("tracks", []) if t["status"] == "read"]
    return files if files and all(os.path.exists(p) for p in files) else None


def _find(f, track):
    """(file, Reading) of a track; raises KeyError."""
    for t in (f.texts or {}).get("tracks", []):
        if t["file"] == track:
            p = os.path.join(folder(f.path), track)
            return p, ocr.load(p)
    raise KeyError(track)


def rows(f, track, which="doubt", q="", offset=0):
    """Captions of one track for the page."""
    _p, r = _find(f, track)
    unsure = set(r.doubt)
    q = (q or "").strip().lower()
    some = [n for n, c in enumerate(r.cues) if (which != "doubt" or n in unsure or str(n) in r.pics) and (not q or q in c[2].lower())]
    return {"total": len(some), "rows": [{"n": n, "a": r.cues[n][0], "b": r.cues[n][1], "text": r.cues[n][2], "sure": r.cues[n][3], "doubt": n in unsure, "pic": r.pics.get(str(n), "")}
                                         for n in some[max(0, offset):max(0, offset) + ROWS]]}


def change(f, track, texts=None, done=None, ok=None):
    """texts: {number of a caption: new text, "" = it goes away}; done: captions that are right as they are; ok: all doubtful ones were seen.
    Returns the new column."""
    with _lock:
        c = {**(f.texts or {})}
        if track:
            p, r = _find(f, track)
            for n, t in (texts or {}).items():
                n = int(n)
                if 0 <= n < len(r.cues) and isinstance(t, str):
                    t = "\n".join(x.strip() for x in t.replace("\r", "").split("\n") if x.strip())[:LONGEST]
                    c["edited"] = c.get("edited") or t != r.cues[n][2]
                    r.cues[n][2] = t
                    r.doubt = [x for x in r.doubt if x != n]
            seen = {int(n) for n in done or []}
            r.doubt = [x for x in r.doubt if x not in seen]
            ocr.save(p, r)
            c["tracks"] = [{"file": t["file"], **r.brief()} if t["file"] == track else t for t in c["tracks"]]
        if ok is not None:
            c["ok"] = bool(ok)
        return _write(folder(f.path), c)
