"""The check of the library: what could be better in the films. A sound that begins late (Plex), a separate DTS core for nothing, a
language without AC-3, commentaries and audio description, subtitles, junk in the header, order and names of the tracks. It only
reads headers and a few packets; listening to the tracks (who speaks there) and measuring the dubs (do they fit the original next to
them) are checks of their own. Films that did not change are not opened again."""
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from sqlalchemy import case, func, or_

from trackforge_core import Cancelled, Ctx, ToolError
from trackforge_core import look as core_look
from trackforge_core import own as core_own
from trackforge_core import plan as core_plan
from trackforge_core import texts as core_texts
from trackforge_core.dts import scan_file as dts_scan
from trackforge_core.finish import Finish
from trackforge_core.gap import scan_file as gap_scan

from . import config, live, logs, reading, settings, texts, tools
from .db import ACTIVE, Film, Job, Setting, read, write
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
LOOKS = ("ac3", "roles", "subs", "text", "clean", "style")     # findings of trackforge_core.look
STATE_KEYS = {"watch", "fallback", "ass_to_srt", "drop_empty", "dedup_subs", "langs", "text_langs", "order", "names", "default_flag", "lang", "sync_limit_ms"}    # Settings that decide about them
ROLES, DUBS, TEXTS = "roles", "sync", "text"      # what reading whole films looks for: commentaries and the like, whether the dub fits, what its pictures of subtitles say
OPEN = "open_check"                # row of the settings: a check of dubs that goes on after the server starts again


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
    pictures = core_look.text(look["tracks"], settings.text_langs() or None) if look.get("tracks") else None
    if pictures:
        out["text"] = {"tracks": pictures}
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


def dub_langs():
    """Languages of dubs in finished films: those the user adds to his films, otherwise every one but the original."""
    return [x for x in settings.langs() if x != "orig"] or [core_own.ALL]


def dub_tracks(look):
    """(the original, [dubs]) among the tracks the check of the header saw."""
    rows = [{"idx": a["idx"], "lang_raw": a["lang"], "is_comm": a.get("comment"), "is_ad": a.get("vi"), "is_default": a.get("default"), "channels": a["channels"]}
            for a in ((look or {}).get("tracks") or {}).get("audio", [])]
    return core_own.choose({"audio": rows}, dub_langs())


def off_dubs(dubs):
    """Dubs that are further from their place than Settings allow."""
    limit = settings.get("sync_limit_ms")
    return [t for t in (dubs or {}).get("tracks", []) if t["status"] in core_own.OFF and t["worst_ms"] > limit]


def dub_state(look, dubs):
    """"" (the film has no dub, or nothing to compare it with) | wait (not measured) | fits | off | unknown"""
    ref, rows = dub_tracks(look)
    if ref is None or not rows:
        return ""
    if not dubs:
        return "wait"
    if off_dubs(dubs):
        return "off"
    return "unknown" if any(t["status"] == core_own.UNKNOWN for t in dubs.get("tracks", [])) else "fits"


def judge(f, fresh=True):
    """Sets the states of the findings of a film (also a dictionary) and its state. fresh: the film was read now, so what a repair refused
    to do counts again; otherwise "kept" stays."""
    get = f.get if isinstance(f, dict) else lambda k, d=None: getattr(f, k) or d
    new = {}
    if get("error"):
        new = {**{k: "" for k in settings.KINDS}, "state": "error", "dub": ""}
    else:
        have = found(get("look"), get("heard"))
        off = off_dubs(get("dubs"))
        todo = {"sync": bool(off), "gap": bool([x for x in get("gaps") or [] if not x.get("settled")] or get("lost")), "dts": bool(get("pairs")), **{k: k in have for k in LOOKS}}
        for k in settings.KINDS:
            was = "" if fresh else get(k, "")
            new[k] = (was if was in ("kept", "check") else "todo") if todo[k] else ""
        if new["sync"] == "todo" and not all(t["sure"] for t in off):
            new["sync"] = "check"                         # a person should hear it first
        if new["text"] == "todo" and (get("texts") or {}).get("state") == "read" and reading.doubt(get("texts")):
            new["text"] = "check"                         # a person should look at the captions it is not sure of
        elif new["text"] == "check" and not reading.doubt(get("texts")):
            new["text"] = "todo"
        new["dub"] = dub_state(get("look"), get("dubs"))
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
    watch = settings.get("watch")
    if states.get("dts") == "check" or any(states.get(k) == "check" and k in watch for k in ("sync", "text")):
        return "check"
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


def begin():
    """After the start of the server: films of an older database learn whether they have a dub and only pictures of subtitles, a check of dubs
    that was not finished goes on."""
    def run():
        with read() as s:
            old = s.query(Film.id).filter(or_(Film.dub.is_(None), Film.text.is_(None))).first()
        if old:
            restate()
        reading.tidy()
        CHECK.resume()
    threading.Thread(target=run, name="library", daemon=True).start()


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
        r["heard"], r["dubs"] = ((f.heard or {}), (f.dubs or {})) if same else ({}, {})
        r["texts"] = (f.texts or {}) if same and f.texts else reading.about(r["path"], r["size"], r["mtime_ns"])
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


def look_new(path, dub=""):
    """A film the application has just made belongs to the library at once. dub: what is known about its dub (tags.VERIFIED, …), it is not
    measured again then."""
    try:
        if config.inside(path) and path.lower().endswith(config.MEDIA_EXT) and os.path.exists(path):
            save([look_at(path)])
            if dub:
                note_dubs(path, {"at": time.time(), "tag": dub, "ref": None, "lang": "", "tracks": []})
    except OSError as e:
        logs.say("log_film_unreadable", os.path.basename(path), str(e)[:160], level="warn", src="check")


def finish_for(f, fixes):
    """The steps of trackforge_core.finish for the findings of one film."""
    g, have = settings.get, found(f.look, f.heard) if f is not None else {}
    subs = have.get("subs") or {}
    return Finish(fallback=(g("fallback") or "ac3_640") if "ac3" in fixes else "", forced=subs["forced"][0] if "subs" in fixes and subs.get("forced") else "",
                  text=(settings.text_langs() or ["*"]) if "text" in fixes else None, texts=reading.ready(f) if "text" in fixes and f is not None else None,
                  ass="subs" in fixes and g("ass_to_srt"), empty="subs" in fixes and g("drop_empty"), dedup="subs" in fixes and g("dedup_subs"),
                  clean="clean" in fixes, style="style" in fixes, order=settings.order() if "style" in fixes else None, names=g("names") if "style" in fixes else "keep",
                  clear_default="style" in fixes and g("default_flag") == "none", clear_title="clean" in fixes)


def task_for(film_id, fixes, drop):
    """What the process of a repair needs besides the film: the steps, the tracks that go away, how the film looked when it was read."""
    with read() as s:
        f = s.get(Film, film_id) if film_id else None
    if drop is None and "roles" in fixes and f is not None:
        drop = [t["idx"] for t in (found(f.look, f.heard).get("roles") or {}).get("tracks", [])]
    dubs = {"tracks": [t["track"] for t in off_dubs(f.dubs)], "ref": f.dubs.get("ref")} if "sync" in fixes and f is not None else None
    return {"finish": finish_for(f, fixes).__dict__, "drop": list(drop or []) if "roles" in fixes else [], "seen": [f.size, f.mtime_ns] if f is not None else None,
            "dubs": dubs, "fill": settings.get("fill"), "captions": settings.get("fill_captions")}


# --- listening ----------------------------------------------------------------------------------------
def _in_process(task, stopped):
    """Long work with one film in a process of its own; returns its data."""
    p = Proc(task, os.path.join(config.TEMP, f"{task['kind']}_{threading.get_ident()}"), {})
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


def hear(path, stopped=lambda: False):
    """Listens to the tracks and reads the subtitles of one film; returns the column heard."""
    return _in_process({"kind": "hear", "path": path}, stopped)


def measure_dub(path, stopped=lambda: False, again=False):
    """Compares the dubs of one film with the original next to them; returns the column dubs. again: also when its tags say that it was
    verified. What is nearer than the smallest limit of Settings counts as in place, the rest is decided by judge()."""
    return _in_process({"kind": "own", "path": path, "langs": dub_langs(), "limit": settings.LIMITS["sync_limit_ms"][0] / 1000, "whole": settings.get("compare") != "quick",
                        "again": again}, stopped)


def read_texts(path, stopped=lambda: False):
    """Reads the picture subtitles of one film into its folder; returns the column texts."""
    d = reading.folder(path)
    _in_process({"kind": "texts", "path": path, "langs": settings.text_langs(), "folder": d}, stopped)
    return reading.note(path, "read", d)


def note_texts(path, column):
    """What was read is in the folder of the film; the library learns about it. A writing nobody can read is not offered again."""
    with write() as s:
        f = s.query(Film).filter(Film.path == path).first()
        if f is None:
            return ""
        f.texts, f.text = column, ""
        f.reason = " ".join(x for x in (f.reason or "").split() if not x.startswith("text:"))
        judge(f, fresh=False)
        if f.text and column.get("state") == "read" and not any(t["status"] == "read" for t in column["tracks"]):
            f.text, f.reason = "kept", (f.reason + " text:" + ("strange" if any(t["status"] == "strange" for t in column["tracks"]) else "unread")).strip()
            f.state = state_of(states(f), f.fixed_at)
        return f.text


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


def dubs_after(before, done):
    """What is known about the dubs after the film was repaired (done: own.repair, {} = not asked for): those put in place were measured by
    the repair, those that fitted still do; a dub that is off and was left has to be measured anew, its number may be another one now."""
    if done.get("status") == "fixed":
        return {"at": time.time(), "tag": "verified", "ref": None, "lang": "", "tracks": []}
    if done.get("reason") == "own_unsure":                # a person has to look; the repair is not offered by these numbers
        return {**before, "ref": None, "tracks": [{**t, "sure": False} for t in before.get("tracks", [])]}
    return {**before, "ref": None} if before and not off_dubs(before) else {}


def note_dubs(path, dubs):
    with write() as s:
        f = s.query(Film).filter(Film.path == path).first()
        if f is not None:
            f.dubs, f.sync = dubs, ""
            f.reason = " ".join(x for x in (f.reason or "").split() if not x.startswith("sync:"))
            judge(f, fresh=False)
            return f.sync
    return ""


# --- the whole library ------------------------------------------------------------------------------
class Check:
    """At most one check runs at a time, beside the repairs."""

    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.stop_flag = threading.Event()
        self.leaving = False                              # the server ends: a check of dubs goes on after the next start
        self.view = {"running": False, "phase": "", "deep": "", "done": 0, "total": 0, "found": 0, "errors": 0, "unchanged": 0, "removed": 0,
                     "started": 0.0, "finished": 0.0, "stopped": False, "now": "", "warnings": []}

    def start(self, names=None, again=False, film_ids=None, deep="", since=0.0):
        """deep: ROLES listens to the tracks of the given films (film_ids), TEXTS reads their picture subtitles, DUBS measures their dubs – without film_ids those of all films
        that were not measured yet (again: of all, but not those measured after since). The films are not read anew then."""
        with self.lock:
            if self.view["running"]:
                return False
            self.stop_flag.clear()
            self.leaving = False
            self.view = {**Check().view, "running": True, "phase": "list", "started": time.time(), "deep": deep}
            if deep == DUBS and not film_ids:
                _remember({"names": names, "again": again, "since": since or time.time()})
            self.thread = threading.Thread(target=self._run, args=(names, again, film_ids, deep, since or time.time()), name="check", daemon=True)
            self.thread.start()
            return True

    def resume(self):
        """After the start of the server: a check of dubs that was not finished."""
        with read() as s:
            r = s.get(Setting, OPEN)
        if r is not None and r.value:
            self.start(r.value.get("names"), bool(r.value.get("again")), None, DUBS, r.value.get("since") or 0.0)

    def stop(self, wait_s=0.0, leaving=False):
        self.leaving = leaving
        self.stop_flag.set()
        t = self.thread
        if t and wait_s:
            t.join(wait_s)

    def _run(self, names, again, film_ids, deep, since):
        v = self.view
        try:
            tools.wait_ready(self.stop_flag)
            if film_ids:
                with read() as s:
                    todo = [f.path for f in s.query(Film).filter(Film.id.in_(film_ids)).all()]
                todo = [p for p in todo if os.path.exists(p)]
            elif deep == DUBS:
                todo = _dubs_to_do(names, again, since)
            else:
                todo = self._list(names, again)
            v.update(phase="read", total=len(todo))
            if todo and not self.stop_flag.is_set():
                self._deep(todo, deep, bool(film_ids) or again) if deep else self._read(todo, again or bool(film_ids))
        except Exception as e:                            # the thread must never end without saying why
            logs.say("log_check_failed", str(e)[:300], level="error", src="check")
        finally:
            v.update(running=False, finished=time.time(), stopped=self.stop_flag.is_set(), now="")
            if deep == DUBS and not film_ids and not self.leaving:
                _remember(None)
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

    def _deep(self, todo, what, again):
        """Listening reads much more than the check and uses all processors: one film after another. Measuring dubs mostly waits for the
        disk, so as many films at once as Settings allow for films with a dub."""
        v, stopped, it, lock = self.view, self.stop_flag.is_set, iter(todo), threading.Lock()
        logs.say({ROLES: "log_hear_start", DUBS: "log_dubs_start", TEXTS: "log_texts_start"}[what], len(todo), src="check")

        def one(p):
            if what == ROLES:
                return note_heard(p, hear(p, stopped)) == "fix"
            if what == TEXTS:
                return note_texts(p, read_texts(p, stopped)) in ("todo", "check")
            return note_dubs(p, measure_dub(p, stopped, again)) in ("todo", "check")

        def work():
            while not stopped():
                with lock:
                    p = next(it, None)
                if p is None:
                    return
                v["now"], bad, new = p, None, False
                try:
                    if os.path.exists(p):
                        new = one(p)
                except Cancelled:
                    return
                except (ToolError, OSError, ValueError, RuntimeError) as e:
                    bad = str(e)[:160]
                if bad:
                    logs.say("log_film_unreadable", os.path.basename(p), bad, level="warn", src="check")
                with lock:
                    v["errors"] += bool(bad)
                    v["found"] += new
                    v["done"] += 1
                live.bump("library")
        threads = [threading.Thread(target=work, name=f"deep-{n}", daemon=True) for n in range(settings.get("measure_slots") if what == DUBS else 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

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


def _remember(what):
    with write() as s:
        if what is None:
            s.query(Setting).filter(Setting.key == OPEN).delete()
        else:
            s.merge(Setting(key=OPEN, value=what))


def _dubs_to_do(names, again, since):
    """Films whose dub was not measured yet, by name; again: all films with a dub, but those measured after since."""
    with read() as s:
        x = s.query(Film.path, Film.dub, Film.dubs).filter(Film.dub != "")
        if names:
            x = x.filter(Film.folder.in_(names))
        rows = x.order_by(func.lower(Film.name), Film.id).all()
    return [p for p, st, d in rows if st == "wait" or again and (d or {}).get("at", 0) < since]


def texts_page(film_id, track, which, q, offset):
    """Captions of a track that was read; None = there is no such."""
    with read() as s:
        f = s.get(Film, film_id)
    try:
        return reading.rows(f, track, which, q, offset) if f is not None else None
    except (KeyError, OSError, ValueError):
        return None


def texts_change(film_id, track, new, done):
    """A person has put captions right, or said that they are. False = there is no such track."""
    with write() as s:
        f = s.get(Film, film_id)
        try:
            if f is None or not track:
                return False
            f.texts = reading.change(f, track, new, done)
        except (KeyError, OSError, ValueError):
            return False
        judge(f, fresh=False)
    live.bump("library")
    return True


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
        dubs = {st or "": x for st, x in s.query(Film.dub, func.count(Film.id)).group_by(Film.dub).all()}
    return {"states": by, "saving": int(saving), "kinds": {k: int(x or 0) for k, x in zip(settings.KINDS, n)},
            "dubs": {k: dubs.get(k, 0) for k in ("wait", "fits", "off", "unknown")}}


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
    return {"sync": [dub_view(t) for t in off_dubs(f.dubs)] if f.sync else [], "gaps": gaps, "lost": lost, "pairs": pairs, "saving": f.saving or 0, "ac3": [track_name(t) for t in (more.get("ac3") or {}).get("tracks", [])],
            "roles": [track_name(t) for t in (more.get("roles") or {}).get("tracks", [])], "subs": more.get("subs") or {}, "text": [text_view(t) for t in (more.get("text") or {}).get("tracks", [])], "clean": more.get("clean") or {},
            "style": more.get("style") or {}}


def text_view(t):
    """A picture track without a text, or a track that was read, for the pages."""
    return {"lang": t["lang"], "label": SUB_NAMES.get(t["codec"], t["codec"]), "role": t["role"], "n": t.get("captions") or (t.get("frames") or 0) // (2 if t["codec"] == "hdmv_pgs_subtitle" else 1)}


def texts_view(f):
    """What was read in the picture subtitles of a film. None = nothing was."""
    c = f.texts or {}
    if not c.get("tracks"):
        return None
    return {"state": c["state"], "at": c["at"], "doubt": reading.doubt(c), "edited": bool(c.get("edited")), "tracks": [
        {**text_view(t), "file": t["file"], "status": t["status"], "cues": t["cues"], "doubt": t["doubt"], "sure": t["sure"]} for t in c["tracks"]]}


def dub_view(t):
    """One dub of a film that was measured, in words."""
    return {"idx": t["track"], "lang": t["lang"], "label": codec_label(t["codec"], "", int(t.get("channels") or 0)), "title": t.get("title") or "", "status": t["status"],
            "ms": t["worst_ms"], "sure": bool(t["sure"]), "text": core_texts.own_text(t, texts.current)}


def dubs_view(f):
    """The dubs of a film for its detail: how they were measured and how they fit. None = it has none."""
    ref, rows = dub_tracks(f.look)
    if ref is None or not rows:
        return None
    d = f.dubs or {}
    about = next((a for a in ((f.look or {}).get("tracks") or {}).get("audio", []) if a["idx"] == d.get("ref")), None)
    return {"state": f.dub or "wait", "at": d.get("at", 0), "tag": d.get("tag") or "", "ref": track_name(about) if about else None, "tracks": [
        {**dub_view(t), "parts": [{"a": p["a"], "b": p["b"], "delay": p["delay"]} for p in (t.get("map") or {}).get("parts", [])], "places": len(t.get("places") or [])}
        for t in d.get("tracks", [])]}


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
        "links": f.links, "state": f.state, **states(f), "found": findings(f), "heard": bool(f.heard), "dub": f.dub or "", "worst_ms": f.worst_ms, "saving": f.saving,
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
        out.append(texts.tr("why_left") if code == "left" else texts.tr("why_text_" + code) if kind == "text" and code != "same" else core_texts.own_reason_text(code, texts.current) if kind == "sync" else
                   core_texts.dts_reason_text(code, texts.current) if kind == "dts" else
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
        return {**film_view(f, busy.get(f.id)), "path": f.path, "jobs": jobs, "tracks": tracks_view(f.look), "dubs": dubs_view(f), "texts": texts_view(f), "error_detail": error_text(f.error) if f.error else ""}
