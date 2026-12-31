"""The check of the library: which films begin their sound late (Plex) and which carry a separate DTS core for nothing.
It only reads. Films that did not change since the last check are not opened again."""
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from sqlalchemy import func, or_

from trackforge_core import Cancelled, Ctx
from trackforge_core import texts as core_texts
from trackforge_core.dts import scan_file as dts_scan
from trackforge_core.gap import scan_file as gap_scan

from . import config, live, logs, settings, texts, tools
from .db import ACTIVE, Film, Job, read, write

CHECK_REV = 1                 # raise when the check looks for something new: every film is opened once more
FILE_LIMIT = 300              # s; one film; only a disk that does not answer needs longer
SAVE_EVERY = 1.0              # s; results are written in groups

CODECS = {"ac3": "AC-3", "eac3": "E-AC-3", "truehd": "TrueHD", "mlp": "MLP", "flac": "FLAC", "aac": "AAC", "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis"}
CHANNELS = {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}


def codec_label(codec, profile="", channels=0):
    if codec == "dts":
        name = profile or "DTS"
    elif codec.startswith("pcm"):
        name = "PCM"
    else:
        name = CODECS.get(codec, codec.upper())
        if "atmos" in (profile or "").lower():
            name += " Atmos"
    return f"{name} {CHANNELS.get(channels, channels)}" if channels else name


# --- one film ---------------------------------------------------------------------------------------
def look_at(path, stopped=lambda: False):
    """Reads one film; returns the columns of Film. Raises Cancelled when stopped."""
    end = time.time() + FILE_LIMIT
    st = os.stat(path)
    row = {"path": path, "name": os.path.basename(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "links": st.st_nlink,
           "rev": CHECK_REV, "checked_at": time.time(), "gaps": [], "lost": [], "pairs": [], "proposals": [], "worst_ms": 0, "saving": 0,
           "reason": "", "error": "", "gap": "", "dts": "", "state": "ok", "duration": 0.0, "fixed_at": 0.0, "fixed_out": ""}
    ctx = Ctx(tools=tools.get(), cancel=lambda: stopped() or time.time() > end)
    try:
        d = dts_scan(ctx, path)
        g = gap_scan(ctx, path, settings.get("gap_min_ms")) if not d.error else None
    except Cancelled:
        if stopped():
            raise
        row.update(error="timeout", state="error")
        return row
    error = d.error or g.error
    if error:
        row.update(error=error, state="error")
        return row
    row["duration"] = d.duration
    gd = g.to_dict()
    row["gaps"] = [{**x, "settled": x["idx"] in gd["settled"]} for x in gd["gaps"]]
    row["lost"] = gd["lost"]
    row["pairs"] = d.to_dict()["pairs"]
    row["saving"] = d.saving
    todo = [x["first_ms"] for x in row["gaps"] if not x["settled"]] + [x["shift_ms"] for x in row["lost"]]
    row["worst_ms"] = max(todo, default=0)
    row["gap"] = "todo" if todo else ""
    row["dts"] = "todo" if row["pairs"] else ""
    row["state"] = state_of(row["gap"], row["dts"])
    return row


def state_of(gap, dts, fixed_at=0):
    if dts == "check":
        return "check"
    if "todo" in (gap, dts):
        return "fix"
    if fixed_at:
        return "done"
    return "kept" if "kept" in (gap, dts) else "ok"


def folder_of(path):
    rel = os.path.relpath(path, config.MEDIA).split(os.sep)
    return rel[0] if len(rel) > 1 else os.path.basename(config.MEDIA)


def save(rows):
    """Writes what the check read. A film whose repaired copy lies next to it stays repaired, also when it was read once more."""
    with read() as s:
        fixed = {f.path: f for f in s.query(Film).filter(Film.path.in_([r["path"] for r in rows]), Film.fixed_out != "").all()}
    for r in rows:
        f = fixed.get(r["path"])
        if f is not None and not r["error"] and (f.size, f.mtime_ns) == (r["size"], r["mtime_ns"]) and os.path.exists(f.fixed_out):
            r.update(gap="", dts="", fixed_at=f.fixed_at, fixed_out=f.fixed_out)
            r["state"] = state_of("", "", f.fixed_at)
    with write() as s:
        have = {f.path: f for f in s.query(Film).filter(Film.path.in_([r["path"] for r in rows])).all()}
        for r in rows:
            f = have.get(r["path"])
            if f is None:
                f = Film(folder=folder_of(r["path"]))
                s.add(f)
            for k, v in r.items():
                setattr(f, k, v)
    live.bump("library")


def recheck(film_ids, stopped=lambda: False):
    """Opens the given films again, also unchanged ones (after a repair, or when the user asks)."""
    with read() as s:
        todo = [(f.id, f.path) for f in s.query(Film).filter(Film.id.in_(film_ids)).all()]
    for fid, path in todo:
        if stopped():
            return
        if not os.path.exists(path):
            with write() as s:
                s.query(Film).filter(Film.id == fid).delete()
            live.bump("library")
            continue
        try:
            save([look_at(path, stopped)])
        except Cancelled:
            return


# --- the whole library ------------------------------------------------------------------------------
class Check:
    """At most one check runs at a time, beside the repairs."""

    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.stop_flag = threading.Event()
        self.view = {"running": False, "phase": "", "done": 0, "total": 0, "found": 0, "errors": 0, "unchanged": 0, "removed": 0,
                     "started": 0.0, "finished": 0.0, "stopped": False, "now": "", "warnings": []}

    def start(self, names=None, again=False, film_ids=None):
        with self.lock:
            if self.view["running"]:
                return False
            self.stop_flag.clear()
            self.view = {**Check().view, "running": True, "phase": "list", "started": time.time()}
            self.thread = threading.Thread(target=self._run, args=(names, again, film_ids), name="check", daemon=True)
            self.thread.start()
            return True

    def stop(self, wait_s=0.0):
        self.stop_flag.set()
        t = self.thread
        if t and wait_s:
            t.join(wait_s)

    def _run(self, names, again, film_ids):
        v = self.view
        try:
            tools.wait_ready(self.stop_flag)
            if film_ids:
                with read() as s:
                    todo = [f.path for f in s.query(Film).filter(Film.id.in_(film_ids)).all()]
                todo = [p for p in todo if os.path.exists(p)]
            else:
                todo = self._list(names, again)
            v.update(phase="read", total=len(todo))
            if todo and not self.stop_flag.is_set():
                self._read(todo)
        except Exception as e:                            # the thread must never end without saying why
            logs.say("log_check_failed", str(e)[:300], level="error", src="check")
        finally:
            v.update(running=False, finished=time.time(), stopped=self.stop_flag.is_set(), now="")
            live.bump("library")
            logs.say("log_check_stopped" if v["stopped"] else "log_check_done", v["done"], v["found"], v["unchanged"], v["errors"],
                     round(v["finished"] - v["started"]), src="check", level="warn" if v["stopped"] else "info")

    def _list(self, names, again):
        """Films to open: new and changed ones. Films that are gone leave the list – unless the whole folder looks empty, then
        it is most likely not connected."""
        v, todo = self.view, []
        roots = [r for r in config.folders() if not names or r["name"] in names]
        logs.say("log_check_start", ", ".join(r["name"] for r in roots) or "–", src="check")
        for r in roots:
            seen = {}
            broken = self._walk(r["path"], seen, only_files=r["self"])
            if self.stop_flag.is_set():
                return []
            with read() as s:
                known = {f.path: f for f in s.query(Film).filter(Film.folder == r["name"]).all()}
            if known and not seen:
                v["warnings"].append({"code": "folder_empty", "folder": r["name"]})
                logs.say("log_folder_empty", r["name"], level="warn", src="check")
                continue
            gone = [f.id for p, f in known.items() if p not in seen and not any(p.startswith(b + os.sep) for b in broken)]
            if gone:
                with write() as s:
                    for i in range(0, len(gone), 500):
                        s.query(Film).filter(Film.id.in_(gone[i:i + 500])).delete()
                v["removed"] += len(gone)
                live.bump("library")
            for p, (size, mtime_ns) in seen.items():
                f = known.get(p)
                if f and not again and f.rev == CHECK_REV and (f.size, f.mtime_ns) == (size, mtime_ns) and not f.error and (not f.fixed_out or f.fixed_out in seen):
                    v["unchanged"] += 1
                else:
                    todo.append(p)
        return todo

    def _walk(self, root, seen, only_files=False):
        """Fills seen {path: (size, mtime_ns)}; returns folders that could not be read. Links are not followed: a film is found
        where it really lies, and nothing outside of the connected folders is ever touched."""
        broken, stack = [], [root]
        while stack and not self.stop_flag.is_set():
            d = stack.pop()
            self.view["now"] = d
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if not only_files and not config.skipped_dir(e.name):
                                    stack.append(e.path)
                            elif e.name.lower().endswith(config.MEDIA_EXT) and not e.name.startswith((".", "_dts_tmp_")) and e.is_file(follow_symlinks=False):
                                st = e.stat()
                                seen[e.path] = (st.st_size, st.st_mtime_ns)
                                self.view["total"] += 1
                        except OSError:
                            broken.append(d)
            except OSError as e:
                broken.append(d)
                logs.say("log_folder_unreadable", d, str(e)[:160], level="warn", src="check")
        return broken

    def _read(self, todo):
        v, stopped = self.view, self.stop_flag.is_set
        rows, saved = [], time.time()
        it = iter(todo)
        with ThreadPoolExecutor(max_workers=settings.get("check_threads"), thread_name_prefix="check") as pool:
            running = {}

            def more():
                p = next(it, None)
                if p is not None and not stopped():
                    running[pool.submit(look_at, p, stopped)] = p
            for _ in range(settings.get("check_threads")):
                more()
            while running:
                done, _ = wait(running, timeout=0.5, return_when=FIRST_COMPLETED)
                for f in done:
                    p = running.pop(f)
                    v["now"] = p
                    try:
                        row = f.result()
                        rows.append(row)
                        v["done"] += 1
                        v["found"] += row["state"] == "fix"
                        if row["error"]:
                            v["errors"] += 1
                            logs.say("log_film_unreadable", row["name"], error_text(row["error"]), level="warn", src="check")
                    except Cancelled:
                        pass
                    except OSError as e:                  # gone or renamed meanwhile
                        v["done"] += 1
                        logs.say("log_film_unreadable", os.path.basename(p), str(e)[:160], level="warn", src="check")
                    more()
                if rows and (time.time() - saved > SAVE_EVERY or not running):
                    save(rows)
                    rows, saved = [], time.time()


CHECK = Check()


# --- what the pages show ----------------------------------------------------------------------------
def error_text(error):
    if error == "timeout":
        return texts.tr("err_timeout")
    return core_texts.scan_error_text(error, texts.current)[:300]


def _active(s):
    return {j.film_id: {"id": j.id, "status": j.status} for j in s.query(Job.id, Job.film_id, Job.status).filter(Job.status.in_(ACTIVE)).all()}


def counts():
    with read() as s:
        busy = _active(s)
        by = {"all": 0, "fix": 0, "check": 0, "queue": 0, "done": 0, "kept": 0, "ok": 0, "error": 0}
        for st, n in s.query(Film.state, func.count(Film.id)).group_by(Film.state).all():
            by[st] = by.get(st, 0) + n
            by["all"] += n
        if busy:
            for st, n in s.query(Film.state, func.count(Film.id)).filter(Film.id.in_(list(busy))).group_by(Film.state).all():
                by[st] -= n
                by["queue"] += n
        saving = s.query(func.sum(Film.saving)).filter(Film.dts.in_(("todo", "check"))).scalar() or 0
    return {"states": by, "saving": int(saving)}


SORTS = {"name": Film.name, "size": Film.size, "gap": Film.worst_ms, "dts": Film.saving, "folder": Film.path, "state": Film.state}


def _query(s, busy, state, q, folder, find=""):
    x = s.query(Film)
    if state == "queue":
        x = x.filter(Film.id.in_(list(busy)))
    elif state and state != "all":
        x = x.filter(Film.state == state, Film.id.notin_(list(busy)))
    if folder:
        x = x.filter(Film.folder == folder)
    if find == "gap":
        x = x.filter(Film.gap != "")
    elif find == "dts":
        x = x.filter(Film.dts != "")
    for word in (q or "").split():
        w = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        x = x.filter(or_(Film.path.ilike(f"%{w}%", escape="\\")))
    return x


def page(state="all", q="", folder="", find="", sort="name", desc=False, offset=0, limit=100):
    with read() as s:
        busy = _active(s)
        x = _query(s, busy, state, q, folder, find)
        total = x.count()
        col = SORTS.get(sort, Film.name)
        if col in (Film.name, Film.path):
            col = func.lower(col)
        x = x.order_by(col.desc() if desc else col, func.lower(Film.name), Film.id)
        rows = [film_view(f, busy.get(f.id)) for f in x.offset(max(0, offset)).limit(max(1, min(500, limit))).all()]
    return {"total": total, "rows": rows}


def ids(state="all", q="", folder="", find=""):
    """All films of a filter, for choosing everything at once."""
    with read() as s:
        busy = _active(s)
        return [i for (i,) in _query(s, busy, state, q, folder, find).with_entities(Film.id).all() if i not in busy]


def findings(f):
    """What was found, ready to show: tracks that begin late, tracks that lost their delay, pairs of DTS."""
    gaps = [{"lang": x["lang"], "label": codec_label(x["codec"], x["profile"], x["channels"]), "ms": x["first_ms"], "method": x["method"],
             "settled": x.get("settled", False)} for x in f.gaps or []]
    lost = [{"lang": x["lang"], "label": codec_label(x["codec"], x["profile"], x["channels"]), "ms": x["shift_ms"]} for x in f.lost or []]
    pairs = [{"lang": p["hd"]["lang"], "hd": codec_label("dts", p["hd"]["profile"], p["hd"]["channels"]),
              "core": codec_label("dts", p["core"]["profile"], p["core"]["channels"]), "saving": p["saving"]} for p in f.pairs or []]
    return {"gaps": gaps, "lost": lost, "pairs": pairs, "saving": f.saving or 0}


def film_view(f, job=None):
    lang = texts.current
    rel = os.path.relpath(os.path.dirname(f.path), config.MEDIA)
    return {
        "id": f.id, "name": f.name, "folder": f.folder, "dir": "" if rel == "." else rel, "size": f.size, "duration": f.duration,
        "links": f.links, "state": f.state, "gap": f.gap, "dts": f.dts, "found": findings(f), "worst_ms": f.worst_ms, "saving": f.saving,
        "job": job, "checked_at": f.checked_at, "fixed_at": f.fixed_at,
        "reason": reason_text(f.reason), "error": (texts.tr("err_timeout" if f.error == "timeout" else "err_unreadable")) if f.error else "",
        "proposals": [{"text": core_texts.dts_core_shift_text(p, lang), "notes": [{"warn": w, "text": t} for w, t in core_texts.dts_proposal_notes(p, lang)]}
                      for p in f.proposals or []],
    }


def reason_text(codes):
    """A kept finding: "dts:core_differs gap:check_packets" → sentences."""
    out = []
    for c in (codes or "").split():
        kind, code = c.split(":", 1)
        out.append(texts.tr("why_left") if code == "left" else core_texts.dts_reason_text(code, texts.current) if kind == "dts" else core_texts.gap_reason_text(code, texts.current))
    return out


def detail(film_id):
    with read() as s:
        f = s.get(Film, film_id)
        if f is None:
            return None
        busy = _active(s)
        jobs = [{"id": j.id, "status": j.status, "outcome": j.outcome, "finished": j.finished} for j in
                s.query(Job).filter(Job.film_id == f.id).order_by(Job.id.desc()).limit(10).all()]
        return {**film_view(f, busy.get(f.id)), "path": f.path, "jobs": jobs, "error_detail": error_text(f.error) if f.error else ""}
