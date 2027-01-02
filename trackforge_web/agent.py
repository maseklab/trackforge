"""What a program or an AI agent can do here: one list of actions, offered by HTTP (/api/ext/v1/<action>) and by MCP (/mcp), only with a key (keys.py).

The actions are few and stay the same when the pages change. They call the same functions as the pages, so the same rules hold: films a dub comes
from are never changed, a new film is always a new file unless somebody with the right to it says otherwise, and nothing is made from a dub that
could not be verified. An agent cannot confirm such a thing, whatever its key: the answer then says needs_person, why, and gives a link to the page
where a person listens and decides."""
import json
import os
import threading
import time

from sqlalchemy import func

from trackforge_core import plan as core_plan
from trackforge_core import texts as core_texts

from . import browse, config, dubs, finder, jobs, keys, library, logs, settings, storage, texts, tools
from .db import Dub, Film, Hint, Job, read, who

WAIT_S = 50                        # an answer may wait at most this long for the end of some work
WAITERS = 6                        # answers that may wait at once; the next ones come immediately
STOP = threading.Event()
_waiters = threading.Semaphore(WAITERS)

INSTRUCTIONS = """TrackForge puts a dub or subtitles from one copy of a film into another copy with the better picture, measures that they fit, and repairs finished MKV files.
How to work with it:
1. Look first: status says what runs, what is ready and what waits for a person. films and browse give the paths that the other tools take.
2. A new dub: add_dub (the film with the good picture, the file with the dub) measures the pair by itself; dub with wait_s tells when it is done. State ready = create_film makes the film as a job of the queue; job with wait_s tells how it ended.
3. Dubs for films that have none: search_dubs looks through the folders with downloads, found_dubs lists what was found, add_found adds the chosen ones.
4. Finished films: check_films reads them, films lists the findings, repair fixes them.
needs_person means that a person has to listen or decide. No tool can do that and repeating the call does not help: pass on the reason and the link, and go on with something else. Never describe such a film as finished.
Films are big: measuring takes minutes, making a film too. Wait with wait_s instead of asking again and again. Texts in the answers are in the language of the application."""


class Problem(Exception):
    """args: code, text, HTTP status"""


def problem(code, *args, status=409):
    return Problem(code, texts.tr("ag_" + code, *args), status)


# --- the list of actions --------------------------------------------------------------------------------
class Arg:
    """One argument: its type for JSON Schema and how a value is taken, from JSON or from the address (?a=b)."""

    def __init__(self, kind, about, need=False, default=None, one_of=None, low=None, high=None):
        self.kind, self.about, self.need, self.default, self.one_of, self.low, self.high = kind, about, need, default, one_of, low, high

    def schema(self):
        one = {"type": {"numbers": "integer", "words": "string"}.get(self.kind, self.kind), **({"enum": list(self.one_of)} if self.one_of else {})}
        out = {"type": "array", "items": one} if self.kind in ("numbers", "words") else one
        return {**out, "description": self.about, **{k: v for k, v in (("minimum", self.low), ("maximum", self.high), ("default", self.default)) if v is not None}}

    def take(self, name, v):
        """Raises Problem when the value makes no sense: the agent reads why and can put it right."""
        def bad(what):
            return Problem("bad_argument", f"{name}: {what}", 400)
        if self.kind in ("numbers", "words"):
            v = v.split(",") if isinstance(v, str) else v if isinstance(v, list) else [v]
            one = Arg("integer" if self.kind == "numbers" else "string", "", one_of=self.one_of)
            v = [one.take(name, x) for x in v if x != ""]
            if len(v) > 500:
                raise bad("at most 500 at once")
            return v
        if self.kind == "boolean":
            v = {"true": True, "1": True, "false": False, "0": False}.get(v.lower(), v) if isinstance(v, str) else v
            if not isinstance(v, bool):
                raise bad("true or false is expected")
            return v
        if self.kind == "integer":
            try:
                n = None if isinstance(v, bool) or isinstance(v, float) and v != int(v) else int(v)
            except (TypeError, ValueError, OverflowError):
                n = None
            if n is None or abs(n) > 2 ** 53:
                raise bad("a whole number is expected")
            return max(self.low if self.low is not None else n, min(self.high if self.high is not None else n, n))
        if not isinstance(v, str):
            raise bad("a text is expected")
        if self.one_of and v not in self.one_of:
            raise bad("one of " + ", ".join(self.one_of))
        return v


class Action:
    def __init__(self, fn, level, title, about, args, twice):
        self.name, self.fn, self.level, self.title, self.about, self.args, self.twice = fn.__name__.rstrip("_"), fn, level, title, about, args, twice

    def schema(self):
        need = [k for k, a in self.args.items() if a.need]
        return {"type": "object", "properties": {k: a.schema() for k, a in self.args.items()}, **({"required": need} if need else {}), "additionalProperties": False}

    def take(self, args):
        for k in args:
            if k not in self.args:
                raise Problem("bad_argument", f"{k}: unknown, known are " + (", ".join(self.args) or "none"), 400)
        out = {}
        for k, a in self.args.items():
            v = args.get(k)
            if v is None and a.need:
                raise Problem("bad_argument", f"{k}: is missing", 400)
            out[k] = a.default if v is None else a.take(k, v)
        return out


ACTIONS = {}


def action(level, title, about, /, _twice=False, **args):
    """_twice: doing it again changes nothing more."""
    def keep(fn):
        a = Action(fn, level, title, about, args, _twice)
        ACTIONS[a.name] = a
        return fn
    return keep


class Visit:
    """One call: whose key it is and the address the program came to, for links."""

    def __init__(self, key, base):
        self.key, self.base = key, base.rstrip("/")

    def may(self, level):
        return keys.allows(self.key["level"], level)

    def link(self, page, number=0):
        return f"{self.base}/#{page}" + (f"/{number}" if number else "")

    def replace(self, wanted, set_to=False):
        """May the result take the place of the original? wanted: what the program said (None = nothing)."""
        if wanted and not self.may("replace"):
            raise problem("no_replace", status=403)
        return bool(set_to) and self.may("replace") if wanted is None else wanted


def offered(key):
    """The actions this key may use, in their order."""
    return [a for a in ACTIONS.values() if keys.allows(key["level"], a.level)]


def run(name, args, visit):
    """Does one action. LookupError: there is no such one. Returns a dict for JSON; what went wrong is a Problem."""
    a = ACTIONS[name]
    if not visit.may(a.level):
        raise problem("level", status=403)
    given = a.take(args)
    mark = who.set(visit.key["name"])
    try:
        r = a.fn(visit, **given)
    except dubs.NotAllowed as e:
        raise Problem(e.args[0], texts.tr("err_" + e.args[0]), 404 if e.args[0] == "not_found" else 409) from e
    except Problem:
        raise
    except Exception as e:                                # the program gets an answer whatever happens, and the log says what it was
        logs.say("log_agent_failed", visit.key["name"], name, f"{type(e).__name__}: {e}"[:300], level="error", src="security")
        raise Problem("failed", texts.tr("err_unknown") + f" ({type(e).__name__})", 500) from e
    finally:
        who.reset(mark)
    if a.level != "look":
        said = ", ".join(f"{k}={_short(v)}" for k, v in given.items() if v not in (None, [], ""))
        logs.say("log_agent", visit.key["name"], name + (f" ({said})" if said else ""), src="security")
    return r


def _short(v):
    s = ",".join(map(str, v)) if isinstance(v, list) else os.path.basename(v.rstrip("/\\")) if isinstance(v, str) and ("/" in v or "\\" in v) else str(v)
    return s if len(s) <= 60 else s[:57] + "…"


# --- small things ------------------------------------------------------------------------------------------
def _gb(n):
    return round((n or 0) / (1 << 30), 2)


def _min(s):
    return round((s or 0) / 60, 1)


def _at(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else None


def _filled(d):
    """Without what says nothing: an agent pays for every word."""
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def _track(t):
    marks = [w for w, on in (("default", t.get("default")), ("forced", t.get("forced")), ("commentary", t.get("comment")), ("audio description", t.get("vi")), ("SDH", t.get("hi"))) if on]
    return _filled({"track": t.get("idx"), "lang": t["lang"], "format": t["label"], "title": t.get("title"), "marks": marks})


def _wait(seconds, done):
    """Until done() says so, at most the given time. Returns what it said last."""
    r = done()
    if r or not seconds or not _waiters.acquire(blocking=False):
        return r
    try:
        end = time.monotonic() + min(WAIT_S, seconds)
        while not r and time.monotonic() < end and not STOP.wait(0.5):
            r = done()
        return r
    finally:
        _waiters.release()


def _words(q, text):
    return all(w in text.lower() for w in (q or "").lower().split())


def _some(ids):
    if not ids:
        raise Problem("bad_argument", "ids: at least one is expected", 400)
    return list(dict.fromkeys(ids))


WAIT = Arg("integer", f"Wait at most this many seconds for the end of the work (0 = answer at once, at most {WAIT_S})", default=0, low=0, high=WAIT_S)
LIMIT = Arg("integer", "How many rows at most", default=50, low=1, high=200)
OFFSET = Arg("integer", "How many rows to skip", default=0, low=0)
REPLACE = Arg("boolean", "true = the result takes the place of the original file after a full check (only a key with the right to replace films), false = a new file next to it. Left out: as it is set in "
              "TrackForge, a key without that right always makes a new file")


# --- look --------------------------------------------------------------------------------------------------
@action("look", "State of TrackForge", "What runs, what is ready, what waits for a person (with links), folders with free space and the settings that matter. The best first call.", _twice=True)
def status(v):
    lib, n, d, place, t = library.counts(), jobs.numbers(), dubs.counts(), storage.view(), tools.describe()
    c, f = library.CHECK.view, finder.SEARCH.state()
    return {**_filled({
        "version": config.VERSION, "ready": t["ready"], "problem": t["error"] if not t["ready"] else None,
        "jobs": {"running": n["RUNNING"], "waiting": n["WAITING"], "paused": n["PAUSED"], "failed": n["ERROR"], "stopped": n["CANCELLED"], "finished": n["COMPLETED"]},
        "queue_closed": True if settings.get("intake") is False else None,
        "dubs": {"measured_now": d["measuring"], "ready": d["ready"], "need_person": d["check"]},
        "library": {"films": lib["states"]["all"], "to_repair": lib["states"]["fix"], "need_person": lib["states"]["check"], "unreadable": lib["states"]["error"], "without_dub": len(finder.without()) if finder.wanted() else None},
        "check": _filled({"what": c["deep"] or "library", "done": c["done"], "of": c["total"], "now": c["now"]}) if c["running"] else None,
        "search": _filled({"phase": f["phase"], "done": f["done"], "of": f["total"]}) if f["running"] else None,
        "folders": [{"name": x["name"], "path": x["path"], "free_gb": _gb(x["free"]), "writable": x["writable"] and not x["source"]} for x in place["folders"] + place["sources"]],
        "disk_does_not_answer_s": place["stalled"] or None,
        "settings": {"dub_languages": settings.langs(), "replace_original": settings.get("in_place"), "measure_by_itself": settings.get("auto_measure"), "results_go_to": settings.get("dub_out") or "next to the film"}}),
        "running": [_job(v, j) for j in jobs.queue_view() if j["status"] == "RUNNING"], "needs_person": _people(v)}


PERSON = ("check", "error", "lone")                       # states of a pair where only a person can go on


def _why(f):
    """Why a pair waits for a person: what was measured, and what he can do."""
    return " ".join(x if x[-1] in ".!?…" else x + "." for x in (f["text"], f["why"], f["error"], texts.tr("dub_lone") if f["state"] == "lone" else "") if x)


def _people(v, most=20):
    """What only a person can decide: dubs, findings of the library, failed jobs."""
    out = [{"dub": f["id"], "name": f["name"], "why": _why(f), "link": v.link("dubs", f["id"])} for f in dubs.page()["films"] if f["state"] in PERSON][:most]
    for f in library.page("check", limit=most)["rows"]:
        out.append({"film": f["id"], "name": f["name"], "why": "; ".join(f"{k}: " + ", ".join(x["what"]) for k, x in _found(f).items() if x["state"] == "check"), "link": v.link("library", f["id"])})
    for j in jobs.queue_view():
        if j["status"] == "ERROR" and len(out) < 3 * most:
            out.append({"job": j["id"], "name": j["name"], "why": j["reason"], "link": v.link("queue", j["id"])})
    return out


def _found(f):
    """What the check found in a film (library.film_view), by kinds: {kind: {"state": todo | check | kept, "what": […]}}."""
    x = f["found"]
    said = {"sync": [f"{t['lang']} {t['label']}: {t['text']}" for t in x["sync"]],
            "gap": [f"{g['lang']} {g['label']}: the sound begins at {g['ms']} ms" for g in x["gaps"]] + [f"{g['lang']} {g['label']}: {g['ms']} ms before the picture" for g in x["lost"]],
            "dts": [f"{p['lang']} {p['core']}: stored twice, {round(p['saving'] / 1048576)} MB can be freed" for p in x["pairs"]],
            "ac3": [f"{t['lang']} {t['label']}: no AC-3 in this language" for t in x["ac3"]], "roles": [f"{t['lang']} {t['label']}: {t['role']}" for t in x["roles"]],
            "subs": [f"{k}: {', '.join(map(str, w))}" for k, w in x["subs"].items() if w], "text": [f"{t['lang']} {t['label']}: only as pictures" for t in x["text"]],
            "clean": [f"{k}: {w}" for k, w in x["clean"].items() if w], "style": [k for k, w in x["style"].items() if w]}
    return {k: {"state": f[k], "what": said[k][:8]} for k in settings.KINDS if f.get(k)}


STATES = {"all": "all", "to_repair": "fix", "needs_person": "check", "in_queue": "queue", "repaired": "done", "left_as_is": "kept", "fine": "ok", "unreadable": "error"}


@action("look", "Films of the library", "Films of the connected folders with their tracks and with what the last check found in them. Search by words of the path (title, year, folder). without_dub lists films that have no "
        "sound in the languages the user adds to films.", _twice=True,
        q=Arg("string", "Words that have to be in the path"), state=Arg("string", "Which films", default="all", one_of=(*STATES, "without_dub")),
        finding=Arg("string", "Only films with this finding: sync = the dub does not fit, gap = the sound begins late, dts = a DTS core stored twice, ac3 = a language without AC-3, roles = commentary or audio "
                    "description, subs = subtitles, text = subtitles only as pictures, clean = junk in the file, style = order and names of tracks", one_of=settings.KINDS),
        folder=Arg("string", "Name of a connected folder"), limit=LIMIT, offset=OFFSET)
def films(v, q, state, finding, folder, limit, offset):
    with read() as s:
        busy = library._active(s)
        if state == "without_dub":
            if not finder.wanted():
                raise Problem("no_langs", texts.tr("err_no_langs"), 409)
            paths = sorted((p for p, _sec, _langs in finder.without() if _words(q, p) and (not folder or config.folder_name(p) == folder)), key=lambda p: os.path.basename(p).lower())
            total, some = len(paths), paths[offset:offset + limit]
            by = {f.path: f for f in s.query(Film).filter(Film.path.in_(some)).all()}
            rows = [by[p] for p in some if p in by]
        else:
            x = library._query(s, busy, STATES[state], q or "", folder or "", finding or "")
            total = x.count()
            rows = x.order_by(func.lower(Film.name), Film.id).offset(offset).limit(limit).all()
        return {"total": total, "films": [_film(f, busy.get(f.id)) for f in rows]}


def _film(f, job=None):
    x, t = library.film_view(f, job), library.tracks_view(f.look)
    name = {b: a for a, b in STATES.items()}
    return _filled({"id": f.id, "name": f.name, "path": f.path, "folder": f.folder, "gb": _gb(f.size), "minutes": _min(f.duration), "state": "in_queue" if job else name.get(f.state, f.state),
                    "audio": [f"{a['lang']} {a['label']}" + (" (commentary)" if a["comment"] else " (audio description)" if a["vi"] else "") for a in t["audio"]],
                    "subtitles": sorted({f"{a['lang']} {a['label']}" + (" forced" if a["forced"] else "") for a in t["subs"]}), "found": _found(x), "job": job["id"] if job else None,
                    "error": x["error"]})


@action("look", "One film in detail", "All tracks of one film of the library, what was found in it, how its dub fits, whether the file is whole, and its last jobs.", _twice=True, id=Arg("integer", "Number of the film (films)", need=True))
def film(v, id):
    d = library.detail(id)
    if d is None:
        raise problem("not_found", status=404)
    with read() as s:
        f = s.get(Film, id)
    whole = {"ok": "whole", "warn": "has small flaws", "bad": "damaged"}.get(f.whole or "")
    return _filled({**_film(f, d["job"]), "audio": [_track(t) for t in d["tracks"]["audio"]], "subtitles": [_track(t) for t in d["tracks"]["subs"]],
                    "dub_check": _filled({"state": {"wait": "not measured yet", "fits": "fits", "off": "does not fit", "unknown": "not clear"}.get(d["dubs"]["state"], d["dubs"]["state"]),
                                          "tracks": [f"{t['lang']} {t['label']}: {t['text']}" for t in d["dubs"]["tracks"]]}) if d["dubs"] else None,
                    "file_check": _filled({"result": whole, "at": _at((f.health or {}).get("at")), "how": (f.health or {}).get("how"), "what": [x["text"] for x in core_texts.health_texts(f.health or {}, texts.current)]}) if whole else None,
                    "left_because": d["reason"], "error": d["error_detail"], "another_name_on_the_disk": True if (f.links or 1) > 1 else None, "checked": _at(d["checked_at"]), "repaired": _at(d["fixed_at"]),
                    "jobs": [{"id": j["id"], "status": j["status"], "outcome": j["outcome"]} for j in d["jobs"][:5]], "link": v.link("library", id)})


@action("look", "Folders and files", "Lists a connected folder: its folders and its films, with the paths add_dub takes. Without a path the connected folders; those with sources (downloads) are read only.", _twice=True,
        path=Arg("string", "Path of a folder"), q=Arg("string", "Only names with these words"), newest=Arg("boolean", "The newest first, otherwise by name", default=False), limit=LIMIT)
def browse_(v, path, q, newest, limit):
    p = path and (config.readable(path) or config.real(path))
    if path and (not p or not os.path.isdir(p)):
        raise Problem("not_a_folder", texts.tr("err_not_a_folder"), 404)
    try:
        r = browse.look(p or "", "video")
    except OSError as e:
        raise Problem("folder_unreadable", texts.tr("err_folder_unreadable"), 409) from e

    def rows(some, view):
        some = [x for x in some if _words(q, x["name"])]
        if newest:
            some.sort(key=lambda x: -(x.get("mtime") or 0))
        return [_filled(view(x)) for x in some[:limit]], len(some)
    dirs, nd = rows(r["dirs"], lambda x: {"name": x["name"], "path": x["path"], "only_sources": True if x.get("source") else None, "changed": _at(x.get("mtime"))})
    files, nf = rows(r["files"], lambda x: {"name": x["name"], "path": x["path"], "gb": _gb(x["size"]), "changed": _at(x["mtime"])})
    return {"path": r["path"], "folders": dirs, "files": files, "total": {"folders": nd, "files": nf}}


DUB_NEXT = {"reading": "wait", "measuring": "wait", "pairing": "wait", "ready": "create_film", "new": "measure_dub", "queued": "wait for the job", "running": "wait for the job", "done": "nothing"}


def _dub(v, f):
    """One pair of dubs.view for a list."""
    person = f["state"] in PERSON
    return _filled({"id": f["id"], "name": f["name"], "film": f["good"], "dub": f["dub"], "state": f["state"], "why": f["why"], "text": f["text"], "error": f["error"], "needs_person": True if person else None,
                    "next": None if person else DUB_NEXT.get(f["state"]), "series": f["group"] or None, "job": f["job"]["id"] if f["job"] else None, "result": f["out"],
                    "progress": _progress(f["work"]) if f.get("work") else None, "sound": f["poor"], "best_of_several": f.get("best") or None, "set_by": f["by"],
                    "link": v.link("dubs", f["id"]) if person else None})


def _progress(w):
    """proc.progress_view"""
    return _filled({"step": w.get("step"), "percent": round(w["progress"]), "minutes_left": _min(w.get("eta")) or None, "held": w.get("paused") or None})


@action("look", "Films that get a dub", "All pairs of a film and a dub: what is measured, ready, waiting for a person, in the queue or finished. next says what can be done with a pair.", _twice=True,
        state=Arg("string", "Only pairs in this state", one_of=("reading", "measuring", "pairing", "new", "ready", "check", "lone", "error", "queued", "running", "done")), q=Arg("string", "Only names with these words"),
        series=Arg("integer", "Only episodes of this series"), limit=LIMIT, offset=OFFSET)
def dubs_(v, state, q, series, limit, offset):
    p = dubs.page()
    rows = [f for f in p["films"] if (not state or f["state"] == state) and _words(q, f["name"]) and (series is None or f["group"] == series)]
    return {"total": len(rows), "dubs": [_dub(v, f) for f in rows[offset:offset + limit]], "series": [
                    _filled({"id": g["id"], "name": g["name"], "looking_for_pairs_by_sound": g["want"] == "pair" or None, "episodes_without_dub": g["lone"] or None}) for g in p["groups"]]}


def _row(dub_id):
    """One row as dubs.page shows it, without reading all the others. None = it is gone."""
    with read() as s:
        d = s.get(Dub, dub_id)
        if d is None:
            return None
        j = s.get(Job, d.job_id) if d.job_id else None
    return dubs.view(d, j)


@action("look", "One pair in detail", "How a film and its dub fit: the result of the measurement in words, the tracks the finished film will have, where it will be saved. With wait_s the answer comes when the measurement ends.", _twice=True,
        id=Arg("integer", "Number of the pair (dubs, add_dub)", need=True), wait_s=WAIT)
def dub(v, id, wait_s):
    if _row(id) is None:
        raise problem("not_found", status=404)
    _wait(wait_s, lambda: (_row(id) or {"state": "gone"})["state"] not in ("reading", "measuring"))
    d = dubs.detail(id)
    if d is None:
        raise problem("not_found", status=404)
    with read() as s:
        r = s.get(Dub, id)
    y, where = d["sync"] or {}, [r.good, r.dub] if r is not None else ["", ""]
    side = [_filled({"path": p, "minutes": _min(f["duration"]), "fps": f["fps"], "gb": _gb(f["size"]), "audio": [_track(a) for a in f["audio"]]}) if f else None for f, p in zip(d["films"], where)]
    return _filled({**_dub(v, d), "film": side[0], "dub": side[1],
                    "measured": _filled({"delay_ms": y.get("delay_ms"), "speed": y["tempo"] if y.get("stretch") else None, "parts": d["parts"] or None,
                                         "checks": [_filled({"what": c["text"], "fits": c["ok"], "places": f"{c['fits']}/{c['measured']}", "off_by_ms": c["median"], "why": None if c["ok"] else c["why"]}) for c in y.get("checks", [])],
                                         "maps": [m["text"] + (f". {m['why']}" if m["why"] else "") for m in y.get("maps", []) if m["used"]]}) if y else None,
                    "finished_film": _filled({"audio": [_entry(e) for e in d["plan"] if e["include"] and e["kind"] == "audio"], "subtitles": [_entry(e) for e in d["plan"] if e["include"] and e["kind"] == "subs"],
                                              "then": d["finish"], "saved_as": d["out_path"], "replaces_the_original": d["opts"]["in_place"], "already_exists": d["out_exists"] or None}),
                    "link": v.link("dubs", id)})


def _entry(e):
    t = _track({**e, "label": e["label"], "title": e["name"], "vi": e["vi"]})
    return {**t, "from": e.get("file") or ("the film" if e["src"] == core_plan.GOOD else "the dub")}


@action("look", "Jobs", "The queue, or the jobs that have ended, the newest first.", _twice=True,
        state=Arg("string", "queue = running and waiting, failed = those that ended with an error, finished = films that are done", default="queue", one_of=("queue", "failed", "finished")), q=Arg("string", "Only names with these words"),
        limit=LIMIT, offset=OFFSET)
def jobs_(v, state, q, limit, offset):
    if state == "finished":
        r = jobs.done_view(q or "", offset=offset, limit=limit)
        return {"total": r["total"], "jobs": [_job(v, j) for j in r["rows"]]}
    rows = [j for j in jobs.queue_view() if (j["status"] in ("ERROR", "CANCELLED")) == (state == "failed") and _words(q, j["name"])]
    return {"total": len(rows), "jobs": [_job(v, j) for j in rows[offset:offset + limit]]}


OUTCOME = {"fixed": "done", "waiting": "needs_person", "nothing": "nothing to do", "kept": "left as it was"}


def _job(v, j):
    return _filled({"id": j["id"], "name": j["name"], "status": j["status"].lower(), "does": "puts a dub into the film" if j["kind"] == "dub" else ", ".join(j["fixes"] or []), "dub": j["dub_id"] or None, "film": j["film_id"] or None,
                    "place_in_queue": j.get("no"), "progress": _progress(j) if "progress" in j else None, "outcome": OUTCOME.get(j["outcome"], j["outcome"]), "why": j["reason"],
                    "replaces_the_original": j["in_place"], "result": j["out_name"], "gb_before": _gb(j["size_before"]), "gb_after": _gb(j["size_after"]) or None, "minutes": _min(j["seconds"]) or None,
                    "finished": _at(j["finished"]), "needs_person": True if j["outcome"] == "waiting" or j["status"] == "ERROR" else None, "set_by": j.get("by")})


@action("look", "One job", "How one job goes or ended: what was done with every track, where the result is, why it failed. With wait_s the answer comes when the job ends.", _twice=True,
        id=Arg("integer", "Number of the job", need=True), wait_s=WAIT)
def job(v, id, wait_s):
    d = jobs.one(id)
    if d is None:
        raise problem("not_found", status=404)
    _wait(wait_s, lambda: (jobs.one(id) or {"status": ""})["status"] not in ("WAITING", "RUNNING"))
    d = jobs.one(id)
    if d is None:
        raise problem("not_found", status=404)
    r = d["result"]
    return _filled({**_job(v, d), "path": d["path"], "result": d["out_path"], "detail": d["detail"], "done": [*(x if isinstance(x, str) else x.get("text", "") for x in r["more"]), *(x["text"] for x in r["dts"] + r["gap"])],
                    "captions_to_look_at": d["words"]["doubt"] if d["words"] else None,
                    "link": v.link("library", d["film_id"]) if d["outcome"] == "waiting" and d["film_id"] else v.link("done" if d["status"] == "COMPLETED" else "queue", id)})


@action("look", "Log", "Lines of the log, the newest last: what was done and why something failed.", _twice=True,
        job=Arg("integer", "Only lines of this job, from the whole month"), hours=Arg("integer", "How far back", default=24, low=1, high=168), level=Arg("string", "warn = warnings and errors, error = only errors", default="info", one_of=("info", "warn", "error")),
        q=Arg("string", "Only lines with these words"), limit=Arg("integer", "How many lines at most", default=100, low=1, high=500))
def log(v, job, hours, level, q, limit):
    order = ("info", "warn", "error")
    rows = logs.history(logs.KEEP_DAYS, job) if job else [r for r in logs.history(-(-hours // 24)) if r["ts"] >= time.time() - hours * 3600]
    rows = [r for r in rows if order.index(r["level"] if r["level"] in order else "info") >= order.index(level) and _words(q, r["msg"])]
    return {"total": len(rows), "lines": [f"{_at(r['ts'])}{'' if r['level'] == 'info' else ' ' + r['level'].upper()} {r['msg']}" for r in rows[-limit:]]}


@action("look", "Dubs that were found", "What the last search (search_dubs) found in the folders: for every film without a dub the files that may have it. level: likely = title, year and length agree, heard = the sound of both was compared and is "
        "the same film, maybe = only a guess.", _twice=True, q=Arg("string", "Only films with these words"), limit=LIMIT, offset=OFFSET)
def found_dubs(v, q, limit, offset):
    p = finder.page()
    rows = [f for f in p["films"] if _words(q, f["film"])]
    return {"searching": p["search"]["running"], "films_without_dub": p["without"], "languages": p["langs"], "total": len(rows), "films": [
        {"film": f["film"], "files": [_filled({"id": x["id"], "file": x["file"], "level": x["level"], "gb": _gb(x["size"]), "minutes": _min(x["duration"]), "added": x["state"] == "added" or None}) for x in f["files"][:10]]}
        for f in rows[offset:offset + limit]]}


# --- work ---------------------------------------------------------------------------------------------------
@action("work", "Add a film and its dub", "Adds a pair: the film with the good picture and the file its dub or subtitles come from. Both are read and measured at once (dub with wait_s says when it is done). Two folders = a series, the "
        "episodes find each other by their names or by sound. Nothing is made yet and neither file is ever changed.", _twice=True,
        film=Arg("string", "Path of the film with the good picture, or the folder of a series", need=True), dub=Arg("string", "Path of the file with the dub, or the folder with the dubs of the series", need=True))
def add_dub(v, film, dub):
    a, b = (config.readable(p) or config.real(p) or p for p in (film, dub))
    if os.path.isdir(a) and os.path.isdir(b):
        group, n, of = dubs.add_series(a, b)
        return {"series": group, "episodes": of, "with_dub": n, "next": "dubs with this series"}
    with read() as s:
        old = s.query(Dub).filter(Dub.good == a, Dub.dub == b, Dub.done_at == 0).first()
    i = old.id if old is not None else dubs.add(a, b)
    return _filled({**_dub(v, _row(i)), "was_there": True if old is not None else None})


@action("work", "Measure again", "Measures pairs again, or for the first time when TrackForge does not measure by itself. whole = compares both films from the beginning to the end, for another cut of the film or when single places "
        "were not enough; it takes longer.", _twice=True, ids=Arg("numbers", "Numbers of pairs", need=True), whole=Arg("boolean", "Compare the whole films", default=False))
def measure_dub(v, ids, whole):
    return {"measuring": dubs.ask(_some(ids), "whole" if whole else "measure"), "next": "dub with wait_s"}


@action("work", "Make the film", "Puts films that are ready into the queue: a new film with the good picture and the dub. Only pairs in the state ready are made; for the others the answer says why, and what needs a person.",
        ids=Arg("numbers", "Numbers of pairs", need=True), replace=REPLACE)
def create_film(v, ids, replace):
    v.replace(replace)
    made, left = [], []
    for i in _some(ids):
        with read() as s:
            d = s.get(Dub, i)
        row = _row(i) if d is not None else None
        why = "not_found" if row is None else None
        if why is None and replace is None and dubs.over(d) and not v.may("replace"):
            why = "set_to_replace"
        if why is None:
            if replace is not None and replace != dubs.over(d) and row["state"] == "ready":
                dubs.change(i, {"opts": {"in_place": replace}})
            added, skipped = dubs.queue([i])
            if added:
                made.append({"dub": i, "job": added[0], "name": row["name"]})
                continue
            why = next(iter(skipped), "not_found")
        person = why == "confirm" or row is not None and row["state"] in PERSON
        left.append(_filled({"dub": i, "name": row["name"] if row else None, "reason": why, "text": _why(row) if person else texts.tr("ag_" + why), "needs_person": person or None, "link": v.link("dubs", i) if person else None}))
    return {"made": made, "not_made": left, **({"next": "job with wait_s"} if made else {})}


@action("work", "Take a pair off the list", "Removes pairs this or another program has added from the list; files stay as they are. What a person has added only a person can remove.", _twice=True, ids=Arg("numbers", "Numbers of pairs", need=True))
def remove_dub(v, ids):
    with read() as s:
        rows = {d.id: d for d in s.query(Dub).filter(Dub.id.in_(_some(ids))).all()}
    mine = [i for i, d in rows.items() if d.by]
    return {"removed": dubs.remove(mine) if mine else 0, "not_removed": [{"dub": i, "reason": "not_yours", "text": texts.tr("ag_not_yours")} for i in rows if i not in mine]}


CHECKS = {"library": "", "files": library.FILES, "dubs": library.DUBS, "roles": library.ROLES, "captions": library.TEXTS, "forced": library.FORCED}


@action("work", "Check films", "Reads films of the library. library = finds new and changed films and what could be repaired in them (quick); files = is the file whole (after a download or a copy); dubs = do the dubs of finished films fit; "
        "roles = listens which tracks are commentaries or audio description; captions = reads picture subtitles as text; forced = looks for forced captions. Only reads, the results are in films and film. One check at a time.", _twice=True,
        what=Arg("string", "What to check", need=True, one_of=tuple(CHECKS)), films=Arg("numbers", "Only these films, also those that were checked already"), folder=Arg("string", "Only this folder or file (path)"),
        how=Arg("string", "For files: quick = about a second per film, read = the whole file, decode = also every picture", default="quick", one_of=("quick", "read", "decode")), again=Arg("boolean", "Also films that were checked already", default=False))
def check_films(v, what, films, folder, how, again):
    place = ""
    if folder:
        place = config.inside(folder) or config.inside(config.real(folder) or "")
        if not place or not os.path.exists(place):
            raise Problem("not_a_folder", texts.tr("err_not_a_folder"), 404)
    if not tools.ready.is_set():
        raise Problem("tools_missing", texts.tr("err_tools_missing"), 409)
    if not library.CHECK.start(None, again, films or None, CHECKS[what], under=place, how=how if what == "files" else ""):
        raise problem("check_running")
    return {"started": what, "next": "status says how far it is"}


@action("work", "Look for dubs", "Searches the folders with sources (or the given ones) for dubs of films that have none: by title, year and length, and by sound where they are not enough. Results: found_dubs.", _twice=True,
        folders=Arg("words", "Names of connected folders (status)"), listen=Arg("boolean", "Compare also the sound of uncertain ones, takes longer", default=True))
def search_dubs(v, folders, listen):
    if not finder.wanted():
        raise Problem("no_langs", texts.tr("err_no_langs"), 409)
    if not finder.SEARCH.start(folders or None, listen):
        raise problem("search_running")
    return {"started": True, "next": "found_dubs"}


@action("work", "Stop a check or a search", "Stops the check of films or the search for dubs. What was read so far stays.", _twice=True, what=Arg("string", "What to stop", need=True, one_of=("check", "search")))
def stop(v, what):
    (library.CHECK if what == "check" else finder.SEARCH).stop()
    return {"stopped": what}


@action("work", "Add found dubs", "Adds chosen files of found_dubs to the pairs, as add_dub does. A file with the level maybe is only a guess: the measurement will tell.", _twice=True, ids=Arg("numbers", "Numbers of the files (found_dubs)", need=True))
def add_found(v, ids):
    with read() as s:
        rows = [(h.film, h.file) for h in s.query(Hint).filter(Hint.id.in_(_some(ids))).all()]
    n = finder.add(ids)
    with read() as s:
        pairs = [s.query(Dub).filter(Dub.good == a, Dub.dub == b).order_by(Dub.id.desc()).first() for a, b in rows]
    return {"added": n, "dubs": [{"dub": d.id, "name": d.name} for d in pairs if d is not None], "next": "dub with wait_s"}


@action("work", "Repair films", "Puts repairs of films of the library into the queue: what the check found and what is watched in Settings, or only the chosen kinds. What needs a person (a dub to listen to, a core at another time) is not "
        "repaired, the answer names it.", ids=Arg("numbers", "Numbers of films", need=True), what=Arg("words", "Only these kinds", one_of=settings.KINDS), replace=REPLACE)
def repair(v, ids, what, replace):
    over = v.replace(replace, settings.get("in_place"))
    made, left = [], []
    with read() as s:
        names = {f.id: f.name for f in s.query(Film).filter(Film.id.in_(_some(ids))).all()}
    for i in _some(ids):
        added, skipped = jobs.add([i], over, what or None)
        if added:
            made.append({"film": i, "job": added[0], "name": names.get(i)})
            continue
        why = next(iter(skipped), "not_found")
        person = why in ("confirm", "listen", "read")
        left.append(_filled({"film": i, "name": names.get(i), "reason": why, "text": texts.tr("ag_" + why), "needs_person": person or None, "link": v.link("library", i) if person else None}))
    return {"made": made, "not_made": left, **({"replaces_the_original": over, "next": "job with wait_s"} if made else {})}


DOES = {"stop": "cancel", "again": "requeue", "postpone": "pause", "first": "top", "last": "bottom", "now": "now", "hold": "freeze", "go_on": "unfreeze"}


@action("work", "Control jobs", "stop = ends running and waiting jobs (an unfinished film is removed, the originals stay), again = back into the queue, postpone = waits until somebody lets it go on, first / last = order in the queue, now = starts at "
        "once beside the others, hold / go_on = a running job.", ids=Arg("numbers", "Numbers of jobs", need=True), do=Arg("string", "What to do", need=True, one_of=tuple(DOES)))
def control_jobs(v, ids, do):
    ids, left = _some(ids), []
    if do in ("again", "now") and not v.may("replace"):        # what a person has stopped or postponed, and what would take the place of the original, only he starts again
        with read() as s:
            held = {i for i, in s.query(Job.id).filter(Job.id.in_(ids), Job.in_place.is_(True), Job.status.in_(("PAUSED", "CANCELLED", "ERROR"))).all()}
        left = [{"job": i, "reason": "job_replaces", "text": texts.tr("ag_job_replaces")} for i in ids if i in held]
        ids = [i for i in ids if i not in held]
    return {"changed": jobs.act(ids, DOES[do]) if ids else 0, **({"not_changed": left} if left else {})}


# --- for MCP ---------------------------------------------------------------------------------------------------
class Server:
    """What mcp.answer asks for, for one visit."""
    name, title, version, instructions = "trackforge", "TrackForge", config.VERSION, INSTRUCTIONS

    def __init__(self, visit):
        self.visit = visit

    def tools(self):
        return [{"name": a.name, "title": a.title, "description": a.about, "inputSchema": a.schema(),
                 "annotations": {"title": a.title, "readOnlyHint": a.level == "look", "destructiveHint": a.level != "look" and "replace" in a.args, "idempotentHint": a.twice, "openWorldHint": False}} for a in offered(self.visit.key)]

    def call(self, name, args):
        if name not in ACTIONS or not self.visit.may(ACTIONS[name].level):
            raise LookupError(name)
        try:
            return json.dumps(run(name, args, self.visit), ensure_ascii=False), False
        except Problem as e:
            return json.dumps({"error": e.args[0], "text": e.args[1]}, ensure_ascii=False), True
