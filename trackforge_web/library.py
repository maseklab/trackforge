"""The check of the library: what could be better in the films. A sound that begins late (Plex), a separate DTS core for nothing, a
language without AC-3, commentaries and audio description, subtitles, junk in the header, order and names of the tracks. It only
reads headers and a few packets; listening to the tracks is a check of its own. Films that did not change are not opened again."""
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from sqlalchemy import case, func, or_

from trackforge_core import Cancelled, Ctx, ToolError
from trackforge_core import look as core_look
from trackforge_core import plan as core_plan
from trackforge_core import texts as core_texts
from trackforge_core.dts import scan_file as dts_scan
from trackforge_core.finish import Finish
from trackforge_core.gap import scan_file as gap_scan

from . import config, live, logs, settings, texts, tools
from .db import ACTIVE, Film, Job, read, write
from .proc import Proc

CHECK_REV = 2                 # raise when the check looks for something new: every film is opened once more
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
LOOKS = ("ac3", "roles", "subs", "clean", "style")     # findings of trackforge_core.look
STATE_KEYS = {"watch", "fallback", "ass_to_srt", "drop_empty", "dedup_subs", "langs", "order", "names", "default_flag", "lang"}    # Settings that decide about them


def conventions():
    return core_plan.Conventions(order=settings.order(), names=settings.get("names"), default=settings.get("default_flag"))


def look_at(path, stopped=lambda: False):
    """Reads one film; returns the columns of Film (without the states, see judge). Raises Cancelled when stopped."""
    end = time.time() + FILE_LIMIT
    st = os.stat(path)
    row = {"path": path, "name": os.path.basename(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "links": st.st_nlink,
           "rev": CHECK_REV, "checked_at": time.time(), "gaps": [], "lost": [], "pairs": [], "proposals": [], "worst_ms": 0, "saving": 0,
           "reason": "", "error": "", "duration": 0.0, "fixed_at": 0.0, "fixed_out": "", "look": {}}
    ctx = Ctx(tools=tools.get(), cancel=lambda: stopped() or time.time() > end)
    try:
        d = dts_scan(ctx, path)
        g = gap_scan(ctx, path, settings.get("gap_min_ms")) if not d.error else None
        look = core_look.look(ctx, path) if not d.error and not g.error else {}
    except Cancelled:
        if stopped():
            raise
        row.update(error="timeout")
        return row
    error = d.error or g.error
    if error:
        row.update(error=error)
        return row
    row["duration"] = d.duration
    gd = g.to_dict()
    row["gaps"] = [{**x, "settled": x["idx"] in gd["settled"]} for x in gd["gaps"]]
    row["lost"] = gd["lost"]
    row["pairs"] = d.to_dict()["pairs"]
    row["saving"] = d.saving
    row["worst_ms"] = max([x["first_ms"] for x in row["gaps"] if not x["settled"]] + [x["shift_ms"] for x in row["lost"]], default=0)
    row["look"] = look
    return row


def found(look, heard):
    """The other findings by the present Settings: {kind: data}. Listening adds tracks nobody labelled and captions with the forced
    flag inside of picture subtitles."""
    look, out = look or {}, {}
    for k in LOOKS:
        if look.get(k):
            out[k] = look[k]
    if "ac3" in out and not settings.get("fallback"):
        del out["ac3"]
    style = core_look.style(look["tracks"], conventions()) if look.get("tracks") else None
    if style:
        out["style"] = style
    s = {k: v for k, v in out.pop("subs", {}).items() if v and settings.get({"ass": "ass_to_srt", "empty": "drop_empty", "twice": "dedup_subs"}[k])}
    heard = heard or {}
    if heard.get("forced"):
        s["forced"] = [x["lang"] for x in heard["forced"]]
    if s:
        out["subs"] = s
    extra = list((out.get("roles") or {}).get("tracks", []))
    known = {t["idx"] for t in extra}
    wrong = set(heard.get("main") or [])                  # labelled as a commentary, but it is the sound of the film
    extra = [t for t in extra if t["idx"] not in wrong] + [t for t in heard.get("audio") or [] if t["idx"] not in known]
    out.pop("roles", None)
    if extra and len(extra) < len((look.get("tracks") or {}).get("audio", [])):
        out["roles"] = {"tracks": sorted(extra, key=lambda t: t["idx"])}
    return out


def judge(f, fresh=True):
    """Sets the states of the findings of a film (also a dictionary) and its state. fresh: the film was read now, so what a repair refused
    to do counts again; otherwise "kept" stays."""
    get = f.get if isinstance(f, dict) else lambda k, d=None: getattr(f, k) or d
    new = {}
    if get("error"):
        new = {**{k: "" for k in settings.KINDS}, "state": "error"}
    else:
        have = found(get("look"), get("heard"))
        todo = {"gap": bool([x for x in get("gaps") or [] if not x.get("settled")] or get("lost")), "dts": bool(get("pairs")), **{k: k in have for k in LOOKS}}
        for k in settings.KINDS:
            was = "" if fresh else get(k, "")
            new[k] = (was if was in ("kept", "check") else "todo") if todo[k] else ""
        if get("fixed_out"):                              # the repaired film lies next to this one
            new.update({k: "" for k in settings.KINDS})
        new["state"] = state_of(new, get("fixed_at") or 0)
    for k, v in new.items():
        if isinstance(f, dict):
            f[k] = v
        else:
            setattr(f, k, v)


def state_of(states, fixed_at=0):
    """states: {kind: "" | todo | check | kept}. Only what the user watches makes a film one to be repaired."""
    if states.get("dts") == "check":
        return "check"
    watch = settings.get("watch")
    if any(states.get(k) == "todo" for k in watch):
        return "fix"
    if fixed_at:
        return "done"
    return "kept" if any(states.get(k) == "kept" for k in watch) else "ok"


def states(f):
    return {k: getattr(f, k) or "" for k in settings.KINDS}


def restate():
    """After a change of Settings: what makes a film one to be repaired is another thing now. The films are not read."""
    with write() as s:
        for f in s.query(Film).yield_per(500):
            judge(f, fresh=False)
    live.bump("library")


def forget(name):
    """A folder left the list of the Windows application: so do its films. The files stay as they are."""
    with write() as s:
        s.query(Film).filter(Film.folder == name).delete()
    live.bump("library")


def save(rows, again=False):
    """Writes what the check read. A film whose repaired copy lies next to it stays repaired, also when it was read once more; what was
    heard in a film and decided about it stays as long as the film is the same (again: the user wants to begin anew)."""
    with read() as s:
        old = {f.path: f for f in s.query(Film).filter(Film.path.in_([r["path"] for r in rows])).all()}
    for r in rows:
        f = old.get(r["path"])
        same = f is not None and not r["error"] and (f.size, f.mtime_ns) == (r["size"], r["mtime_ns"])
        r["heard"] = (f.heard or {}) if same else {}
        if same and f.fixed_out and os.path.exists(f.fixed_out):
            r.update(fixed_at=f.fixed_at, fixed_out=f.fixed_out)
        keep = same and not again and f.rev != CHECK_REV      # read only because the check of a newer version looks for more
        if keep:
            r.update({k: getattr(f, k) or "" for k in settings.KINDS}, reason=f.reason, proposals=f.proposals or [], fixed_at=f.fixed_at)
        judge(r, fresh=not keep)
    with write() as s:
        have = {f.path: f for f in s.query(Film).filter(Film.path.in_([r["path"] for r in rows])).all()}
        for r in rows:
            f = have.get(r["path"])
            if f is None:
                f = Film(folder=config.folder_name(r["path"]))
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
            save([look_at(path, stopped)], again=True)
        except Cancelled:
            return


def look_new(path):
    """A film the application has just made belongs to the library at once."""
    try:
        if config.inside(path) and path.lower().endswith(config.MEDIA_EXT) and os.path.exists(path):
            save([look_at(path)])
    except OSError as e:
        logs.say("log_film_unreadable", os.path.basename(path), str(e)[:160], level="warn", src="check")


def finish_for(f, fixes):
    """The steps of trackforge_core.finish for the findings of one film."""
    g, have = settings.get, found(f.look, f.heard) if f is not None else {}
    subs = have.get("subs") or {}
    return Finish(fallback=(g("fallback") or "ac3_640") if "ac3" in fixes else "", forced=subs["forced"][0] if "subs" in fixes and subs.get("forced") else "",
                  ass="subs" in fixes and g("ass_to_srt"), empty="subs" in fixes and g("drop_empty"), dedup="subs" in fixes and g("dedup_subs"),
                  clean="clean" in fixes, style="style" in fixes, order=settings.order() if "style" in fixes else None, names=g("names") if "style" in fixes else "keep",
                  clear_default="style" in fixes and g("default_flag") == "none", clear_title="clean" in fixes)


def task_for(film_id, fixes, drop):
    """What the process of a repair needs besides the film: the steps, the tracks that go away, how the film looked when it was read."""
    with read() as s:
        f = s.get(Film, film_id) if film_id else None
    if drop is None and "roles" in fixes and f is not None:
        drop = [t["idx"] for t in (found(f.look, f.heard).get("roles") or {}).get("tracks", [])]
    return {"finish": finish_for(f, fixes).__dict__, "drop": list(drop or []) if "roles" in fixes else [], "seen": [f.size, f.mtime_ns] if f is not None else None}


# --- listening ----------------------------------------------------------------------------------------
def hear(path, stopped=lambda: False):
    """Listens to the tracks and reads the subtitles of one film (in a process of its own); returns the column heard."""
    p = Proc({"kind": "hear", "path": path}, os.path.join(config.TEMP, f"hear_{threading.get_ident()}"), {})
    t = threading.Thread(target=p.follow, daemon=True)
    t.start()
    while t.is_alive():
        t.join(0.3)
        if stopped() and not p.why:
            p.cancel("stop")
    r = p.result
    if stopped() or r is not None and r.get("outcome") == "cancelled":
        raise Cancelled()
    if r is None or r.get("outcome") != "ok":
        raise ToolError(1, (r or {}).get("detail") or p.error() or "crashed")
    return r["data"]


def note_heard(path, heard):
    with write() as s:
        f = s.query(Film).filter(Film.path == path).first()
        if f is not None:
            f.heard = heard
            if f.roles == "kept" or f.subs == "kept":
                f.roles = f.subs = ""
            judge(f, fresh=False)
            return f.state
    return ""


# --- the whole library ------------------------------------------------------------------------------
class Check:
    """At most one check runs at a time, beside the repairs."""

    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.stop_flag = threading.Event()
        self.view = {"running": False, "phase": "", "deep": False, "done": 0, "total": 0, "found": 0, "errors": 0, "unchanged": 0, "removed": 0,
                     "started": 0.0, "finished": 0.0, "stopped": False, "now": "", "warnings": []}

    def start(self, names=None, again=False, film_ids=None, deep=False):
        """deep: listens to the tracks of the given films (film_ids), it does not read them anew."""
        with self.lock:
            if self.view["running"]:
                return False
            self.stop_flag.clear()
            self.view = {**Check().view, "running": True, "phase": "list", "started": time.time(), "deep": deep}
            self.thread = threading.Thread(target=self._run, args=(names, again, film_ids, deep), name="check", daemon=True)
            self.thread.start()
            return True

    def stop(self, wait_s=0.0):
        self.stop_flag.set()
        t = self.thread
        if t and wait_s:
            t.join(wait_s)

    def _run(self, names, again, film_ids, deep):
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
                self._hear(todo) if deep else self._read(todo, again or bool(film_ids))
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

    def _hear(self, todo):
        """One film after another: listening reads much more than the check and uses all processors."""
        v, stopped = self.view, self.stop_flag.is_set
        logs.say("log_hear_start", len(todo), src="check")
        for p in todo:
            if stopped():
                return
            v["now"] = p
            try:
                v["found"] += note_heard(p, hear(p, stopped)) == "fix"
            except Cancelled:
                return
            except (ToolError, OSError) as e:
                v["errors"] += 1
                logs.say("log_film_unreadable", os.path.basename(p), str(e)[:160], level="warn", src="check")
            v["done"] += 1
            live.bump("library")

    def _read(self, todo, again=False):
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
                    save(rows, again)
                    v["found"] += sum(r["state"] == "fix" for r in rows)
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
        n = s.query(*[func.sum(case((getattr(Film, k).in_(("todo", "check")), 1), else_=0)) for k in settings.KINDS]).one()
    return {"states": by, "saving": int(saving), "kinds": {k: int(x or 0) for k, x in zip(settings.KINDS, n)}}


SORTS = {"name": Film.name, "size": Film.size, "gap": Film.worst_ms, "dts": Film.saving, "folder": Film.path, "state": Film.state}


def _query(s, busy, state, q, folder, find=""):
    x = s.query(Film)
    if state == "queue":
        x = x.filter(Film.id.in_(list(busy)))
    elif state and state != "all":
        x = x.filter(Film.state == state, Film.id.notin_(list(busy)))
    if folder:
        x = x.filter(Film.folder == folder)
    if find in settings.KINDS:
        x = x.filter(getattr(Film, find).in_(("todo", "check")) if state in ("", "all", "fix") else getattr(Film, find) != "")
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


def track_name(t):
    """A track of look for the pages."""
    return {"idx": t["idx"], "lang": t["lang"], "label": codec_label(t["codec"], "", int(t.get("channels") or 0)), "title": t.get("title") or "", "role": t.get("role", "")}


def findings(f):
    """What was found, ready to show; the kinds that were not found are empty."""
    gaps = [{"lang": x["lang"], "label": codec_label(x["codec"], x["profile"], x["channels"]), "ms": x["first_ms"], "method": x["method"],
             "settled": x.get("settled", False)} for x in f.gaps or []]
    lost = [{"lang": x["lang"], "label": codec_label(x["codec"], x["profile"], x["channels"]), "ms": x["shift_ms"]} for x in f.lost or []]
    pairs = [{"lang": p["hd"]["lang"], "hd": codec_label("dts", p["hd"]["profile"], p["hd"]["channels"]),
              "core": codec_label("dts", p["core"]["profile"], p["core"]["channels"]), "saving": p["saving"]} for p in f.pairs or []]
    more = found(f.look, f.heard)
    return {"gaps": gaps, "lost": lost, "pairs": pairs, "saving": f.saving or 0, "ac3": [track_name(t) for t in (more.get("ac3") or {}).get("tracks", [])],
            "roles": [track_name(t) for t in (more.get("roles") or {}).get("tracks", [])], "subs": more.get("subs") or {}, "clean": more.get("clean") or {},
            "style": more.get("style") or {}}


SUB_NAMES = {"subrip": "SRT", "ass": "ASS", "ssa": "SSA", "hdmv_pgs_subtitle": "PGS", "dvd_subtitle": "VobSub", "webvtt": "WebVTT", "mov_text": "text"}


def tracks_view(look):
    """The tracks of a film for its detail."""
    t = (look or {}).get("tracks") or {}
    return {"audio": [{**track_name(a), "comment": bool(a.get("comment")), "vi": bool(a.get("vi")), "default": bool(a.get("default"))} for a in t.get("audio", [])],
            "subs": [{"idx": x["idx"], "lang": x["lang"], "label": SUB_NAMES.get(x["codec"], x["codec"]), "title": x["title"], "forced": bool(x["forced"]), "hi": bool(x["sdh"]),
                      "comment": bool(x["comment"]), "default": bool(x["default"]), "frames": x["frames"]} for x in t.get("subs", [])]}


def film_view(f, job=None):
    lang = texts.current
    return {
        "id": f.id, "name": f.name, "folder": f.folder, "dir": config.shown_dir(f.path), "size": f.size, "duration": f.duration,
        "links": f.links, "state": f.state, **states(f), "found": findings(f), "heard": bool(f.heard), "worst_ms": f.worst_ms, "saving": f.saving,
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
        out.append(texts.tr("why_left") if code == "left" else core_texts.dts_reason_text(code, texts.current) if kind == "dts" else
                   core_texts.gap_reason_text(code, texts.current) if kind == "gap" else texts.tr("why_same", texts.tr("kind_" + kind)))
    return out


def detail(film_id):
    with read() as s:
        f = s.get(Film, film_id)
        if f is None:
            return None
        busy = _active(s)
        jobs = [{"id": j.id, "status": j.status, "outcome": j.outcome, "finished": j.finished} for j in
                s.query(Job).filter(Job.film_id == f.id).order_by(Job.id.desc()).limit(10).all()]
        return {**film_view(f, busy.get(f.id)), "path": f.path, "jobs": jobs, "tracks": tracks_view(f.look), "error_detail": error_text(f.error) if f.error else ""}
