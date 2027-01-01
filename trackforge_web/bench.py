"""The page Tools: one thing done with chosen films – one film, a folder or the whole library – with choices of its own, as the tabs of the desktop window do it.
A tool first shows what it would change in every film; what it does is a job of the queue like any other (jobs.py), or a check that only reads (library.Check)."""
import threading

from sqlalchemy import and_, case, false, func, or_

from trackforge_core import health as core_health
from trackforge_core import look as core_look
from trackforge_core import texts as core_texts
from trackforge_core.finish import Finish

from . import config, library, reading, settings, texts
from .db import Film, Setting, read, write

ROW = "bench"                     # row of the settings with the choices of the tools
RATES = {"ac3": ("640k", "448k", "384k", "256k", "192k"), "eac3": ("1024k", "768k", "640k", "448k", "384k", "256k")}
STEREO = ("384k", "256k", "224k", "192k")

# every tool with its choices as they are at first. All but the check of files have one more: "over", where the result goes (None = by Settings)
TOOLS = {
    "subs": {"ass": True, "fonts": True, "twice": True, "empty": True},
    "forced": {"langs": []},                                                 # [] = all languages
    "text": {"langs": []},
    "clean": {"title": True, "tags": True, "attachments": True, "defaults": False},
    "style": {},                                                             # order, names and default flags are in Settings
    "roles": {"do": "drop"},                                                 # drop | mark (only the labels)
    "ac3": {"codec": "ac3", "rate": "640k", "rate2": "256k", "stereo": False, "name": ""},
    "dts": {},
    "gap": {},
    "sync": {},
    "files": {"how": core_health.QUICK},
}
DEEP = {"roles": library.ROLES, "forced": library.FORCED, "text": library.TEXTS, "sync": library.DUBS, "files": library.FILES}      # what reading whole films can tell it
FIXES = {"forced": "subs"}        # the repair in the process of a job, when it is not called as the tool
BY_FACTS = ("subs", "forced", "text", "clean", "roles", "ac3")      # library.facts_of says what these would do; the others go by the finding of the library
STATES = ("todo", "wait", "rest", "all", "bad", "warn", "ok")

_lock = threading.Lock()
_kept = None                      # what the user has chosen: {tool: {…}}


# --- choices ----------------------------------------------------------------------------------------
def allowed(tool, v):
    """The choices of a tool: what is missing or makes no sense is as at first."""
    d, v = TOOLS[tool], v if isinstance(v, dict) else {}
    out = {} if tool == "files" else {"over": v["over"] if isinstance(v.get("over"), bool) else None}
    for k, first in d.items():
        x = v.get(k, first)
        if isinstance(first, bool):
            ok = isinstance(x, bool)
        elif k == "langs":
            x = settings.languages(x)
            ok = x is not None
        elif k == "name":
            x = " ".join(str(x).split())[:80]
            ok = True
        else:
            ok = x in {"do": ("drop", "mark"), "codec": tuple(RATES), "how": core_health.HOWS, "rate": RATES.get(out.get("codec"), ()), "rate2": STEREO}[k]
        out[k] = x if ok else first
    return out


def _all():
    global _kept
    with _lock:
        if _kept is None:
            with read() as s:
                r = s.get(Setting, ROW)
            _kept = dict(r.value) if r is not None and isinstance(r.value, dict) else {}
        return dict(_kept)


def forget():
    """A new database (tests): the choices are read again."""
    global _kept
    with _lock:
        _kept = None


def choices(tool):
    return allowed(tool, _all().get(tool))


def choose(tool, new):
    """The user changes choices of a tool; returns all of them."""
    global _kept
    have = _all()
    have[tool] = allowed(tool, {**choices(tool), **(new or {})})
    with write() as s:
        s.merge(Setting(key=ROW, value=have))
    with _lock:
        _kept = have
    return have[tool]


# --- which films ------------------------------------------------------------------------------------
def words(tool, o):
    """The facts of a film (library.facts_of) this tool would do something about."""
    if tool == "subs":
        return [w for w in ("ass", "twice", "empty") if o[w]]
    if tool == "forced":
        return [f"forced.{x}" for x in o["langs"]] or ["forced"]
    if tool == "text":
        return [f"pics.{x}" for x in o["langs"]] or ["pics"]
    if tool == "clean":
        return [w for w, on in (("title", o["title"]), ("tags", o["tags"]), ("attachments", o["attachments"]), ("pictures", o["attachments"]), ("defaults", o["defaults"])) if on]
    if tool == "roles":
        return ["role"] if o["do"] == "drop" else ["unflagged", "mislabel"]
    return ["ac3"]


def does(tool, o):
    """The condition for films the tool would do something about."""
    if tool == "files":
        return func.coalesce(Film.whole, "").in_(("warn", "bad"))
    if tool in BY_FACTS:
        w = words(tool, o)
        c = or_(*[library.word(x) for x in w]) if w else false()
        return and_(c, func.coalesce(func.json_extract(Film.texts, "$.state"), "") != "added") if tool == "text" else c
    return func.coalesce(getattr(Film, tool), "").in_(("todo", "check"))


def waits(tool, o):
    """The condition for films nobody has read for this tool yet."""
    if tool == "files":                                   # checked, but not as deeply as is wanted now
        deep = [h for h in core_health.HOWS if library.DEPTH[h] >= library.DEPTH[o["how"]]]
        return func.coalesce(func.json_extract(Film.health, "$.how"), "").notin_(deep)
    return library.waits(DEEP[tool]) if tool in DEEP and tool != "text" else false()


def _films(s, place, q):
    x = s.query(Film).filter(library.within(place) if place else library.mine())
    for w in (q or "").split():
        x = x.filter(Film.path.ilike("%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))
    return x


def _state(tool, o, state):
    if state in ("bad", "warn", "ok"):
        return Film.whole == state
    return {"todo": does(tool, o), "wait": waits(tool, o), "rest": and_(~does(tool, o), ~waits(tool, o))}.get(state)


def _count(s, *conditions):
    return [func.coalesce(func.sum(case((c, 1), else_=0)), 0) for c in conditions]


def counts(place=""):
    """How many films of the library, or of a place, every tool would do something about: {"n": {tool: films}, "all": films there}"""
    names = list(TOOLS)
    with read() as s:
        row = _films(s, place, "").with_entities(func.count(Film.id), *_count(s, *[does(t, choices(t)) for t in names])).one()
    return {"all": row[0], "n": {t: int(n) for t, n in zip(names, row[1:])}}


def page(tool, place="", state="todo", q="", offset=0, limit=100):
    o = choices(tool)
    with read() as s:
        busy, x = library._active(s), _films(s, place, q)
        which = ("bad", "warn", "ok", "wait") if tool == "files" else ("todo", "wait", "rest")
        n = x.with_entities(func.count(Film.id), *_count(s, *[_state(tool, o, w) for w in which])).one()
        c = _state(tool, o, state)
        x = x.filter(c) if c is not None else x
        total = x.count()
        rows = [row(f, tool, o, busy.get(f.id)) for f in x.order_by(func.lower(Film.name), Film.id).offset(max(0, offset)).limit(max(1, min(500, limit))).all()]
    return {"opts": o, "n": {"all": n[0], **{w: int(v) for w, v in zip(which, n[1:])}}, "total": total, "rows": rows}


# --- one film ----------------------------------------------------------------------------------------
def _roles(f):
    return [t for t in (library.found(f.look, f.heard, [x for x in f.tried or [] if x != "role"]).get("roles") or {}).get("tracks", [])]


def _labels(f):
    """Tracks whose labels are wrong: [{"idx", "role": comment | ad | main}]"""
    look = f.look or {}
    return library.unflagged(look.get("tracks"), _roles(f)) + [{"idx": i, "role": "main"} for i in (f.heard or {}).get("main") or []]


def tracks_of(f, tool, o):
    """The audio tracks a person can choose from: on = chosen by the tool itself, can = may be chosen at all."""
    audio = ((f.look or {}).get("tracks") or {}).get("audio", [])
    if tool == "roles":
        roles, wrong = {t["idx"]: t["role"] for t in _roles(f)}, {t["idx"]: t["role"] for t in _labels(f)}
        out = []
        for a in audio:
            i, drop = a["idx"], o["do"] == "drop"
            out.append({**library.track_name(a), "role": roles.get(i) or ("wrong" if wrong.get(i) == "main" else ""), "on": i in (roles if drop else wrong), "can": drop or i in wrong})
        return out
    need = {t["idx"] for t in ((f.look or {}).get("ac3") or {}).get("tracks", [])} if "ac3" not in (f.tried or []) else set()
    return [{**library.track_name(a), "role": "ad" if a.get("vi") else "commentary" if a.get("comment") else "", "on": a["idx"] in need, "can": True} for a in audio]


def shown(f, tool, o):
    """What the tool would do, in the form of library.findings for the same labels."""
    out, look, tried = library.findings(f), f.look or {}, set(f.tried or [])
    if f.fixed_out:
        return {**out, "subs": {}, "clean": {}, "ac3": [], "text": []}
    if tool == "subs":
        out["subs"] = {k: v for k, v in (look.get("subs") or {}).items() if v and o[k] and k not in tried}
    elif tool == "forced":
        langs = [x["lang"] for x in (f.heard or {}).get("forced") or [] if not o["langs"] or x["lang"] in o["langs"]]
        out["subs"] = {"forced": langs} if langs and "forced" not in tried else {}
    elif tool == "text":
        out["text"] = [library.text_view(t) for t in core_look.text(look["tracks"], o["langs"] or None) or []] if look.get("tracks") else []
    elif tool == "clean":
        junk, t = look.get("clean") or {}, look.get("tracks") or {}
        out["clean"] = {k: junk.get(k) for k in ("title", "tags", "attachments", "pictures") if junk.get(k) and o["attachments" if k == "pictures" else k] and k not in tried}
        if o["defaults"]:
            out["clean"]["defaults"] = sum(bool(x.get("default")) for x in t.get("audio", []) + t.get("subs", []))
    elif tool == "ac3":
        out["ac3"] = [library.track_name(t) for t in (look.get("ac3") or {}).get("tracks", [])] if "ac3" not in tried else []
    return out


def row(f, tool, o, job=None):
    facts, st, why = set((f.facts or "").split()), "ok", ""
    if f.error:
        st, why = "error", library.error_text(f.error)
    if tool == "files":
        st, why = {"ok": "ok", "warn": "check", "bad": "error"}.get(f.whole, "wait"), ""
        if f.whole and library.DEPTH.get((f.health or {}).get("how"), 0) < library.DEPTH[o["how"]]:
            st = "wait" if f.whole == "ok" else st
    elif f.error:
        pass
    elif f.fixed_out:
        st, why = "done", texts.tr("bench_copy", f.fixed_out.replace("\\", "/").rsplit("/", 1)[-1])
    elif tool == "text" and facts & set(words(tool, o)) and (f.texts or {}).get("state") != "added":
        n = reading.doubt(f.texts) if (f.texts or {}).get("state") == "read" else 0
        st, why = ("check", texts.trn("bench_doubt", n)) if n else ("todo", "")
    elif tool in BY_FACTS and facts & set(words(tool, o)):
        st = "todo"
    elif tool not in BY_FACTS and getattr(f, tool) in ("todo", "check", "kept"):
        st = getattr(f, tool)
        why = "; ".join(library.reason_text(" ".join(c for c in (f.reason or "").split() if c.startswith(tool + ":")))) if st == "kept" else ""
    elif tool in DEEP and tool != "text" and _unread(f, tool, facts):
        st = "wait"
    elif set(f.tried or []) & set(words(tool, o) if tool in BY_FACTS else ()):
        why = texts.tr("bench_tried")
    elif f.fixed_at:
        st = "done"
    out = {"id": f.id, "name": f.name, "folder": f.folder, "dir": config.shown_dir(f.path), "size": f.size, "duration": f.duration, "links": f.links, "job": job, "state": st, "why": why,
           "found": shown(f, tool, o), "tracks": tracks_of(f, tool, o) if tool in ("roles", "ac3") and not f.error else [], "heard": "heard" in facts,
           "proposals": [{"text": core_texts.dts_core_shift_text(p, texts.current)} for p in f.proposals or []] if tool == "dts" else []}
    if tool == "files":
        h = f.health or {}
        out["health"] = {"at": h.get("at", 0), "how": h.get("how", ""), "texts": core_texts.health_texts(h, texts.current)} if h else None
    if tool == "sync":
        out["dubs"] = library.dubs_view(f)
    return out


def _unread(f, tool, facts):
    if tool == "sync":
        return f.dub == "wait"
    return {"roles": {"many"} <= facts and "heard" not in facts, "forced": {"pgs"} <= facts and "read" not in facts}[tool]


# --- into the queue -------------------------------------------------------------------------------------
def work(f, tool, o, chosen=None, confirm=False):
    """What a job for this film has to do: {"fixes", "opts", "drop", "accept"}, or a word why there is none: nothing | confirm | listen | read | all_audio."""
    opts, facts = {"tool": tool, **{k: v for k, v in o.items() if k != "over"}}, set((f.facts or "").split())
    out = {"fixes": [FIXES.get(tool, tool)], "opts": opts, "drop": None, "accept": []}
    if f.error:
        return "nothing"
    audio = [a["idx"] for a in ((f.look or {}).get("tracks") or {}).get("audio", [])]
    if tool == "roles":
        if o["do"] == "mark":
            opts["mark"] = [t for t in _labels(f) if chosen is None or t["idx"] in chosen]
            return out if opts["mark"] else "nothing"
        out["drop"] = [i for i in audio if i in (chosen if chosen is not None else [t["idx"] for t in _roles(f)])]
        return "nothing" if not out["drop"] else "all_audio" if len(out["drop"]) == len(audio) else out
    if tool == "ac3":
        need = [t["idx"] for t in tracks_of(f, tool, o) if t["on"]]
        opts["tracks"] = [i for i in audio if i in (chosen if chosen is not None else need)]
        return out if opts["tracks"] else "nothing"
    if tool == "forced" and not facts & {"pgs", "forced"} or tool == "text" and not facts & {"pics"}:
        return "nothing"
    if tool == "text" and (f.texts or {}).get("state") == "read" and reading.doubt(f.texts) and not confirm:
        return "read"
    if tool == "dts" and f.dts == "check":
        out["accept"] = list(f.proposals or [])
        return out if confirm else "confirm"
    if tool == "sync" and f.sync == "check":
        return "listen"
    if tool in ("dts", "gap", "sync") and getattr(f, tool) not in ("todo", "check"):
        return "nothing"
    return out


def chosen_films(tool, place="", q="", films=None):
    """[Film] the user wants: the given ones, or all the tool would do something about."""
    with read() as s:
        if films is not None:
            return s.query(Film).filter(Film.id.in_(films)).order_by(func.lower(Film.name), Film.id).all()
        return _films(s, place, q).filter(does(tool, choices(tool))).order_by(func.lower(Film.name), Film.id).all()


def prepare(tool, place="", q="", films=None, tracks=None, confirm=False):
    """([(film, job)], {reason: count}) for jobs.add_rows."""
    rows, skipped, o = [], {}, choices(tool)
    for f in chosen_films(tool, place, q, films):
        w = work(f, tool, o, (tracks or {}).get(f.id), confirm)
        if isinstance(w, str):
            skipped[w] = skipped.get(w, 0) + 1
        else:
            rows.append((f, w))
    return rows, skipped


def card(f, w):
    """The findings on the card of the job: the tracks that were really chosen."""
    tool, out = w["opts"]["tool"], shown(f, w["opts"]["tool"], w["opts"])
    if tool in ("roles", "ac3"):
        mine = w["drop"] or [t["idx"] for t in w["opts"].get("mark") or []] or w["opts"].get("tracks") or []
        out[tool] = [{k: v for k, v in t.items() if k not in ("on", "can")} for t in tracks_of(f, tool, w["opts"]) if t["idx"] in mine]
    return out


def finish(f, o):
    """trackforge_core.finish.Finish for a job of a tool."""
    tool = o.get("tool")
    if tool == "subs":
        return Finish(ass=o["ass"], remove_fonts=o["fonts"], empty=o["empty"], dedup=o["twice"])
    if tool == "forced":
        return Finish(forced=o["langs"] or ["*"])
    if tool == "text":
        return Finish(text=o["langs"] or ["*"], texts=reading.ready(f) if f is not None else None)
    if tool == "clean":
        return Finish(clean=True, clean_tags=o["tags"], clean_attachments=o["attachments"], clear_title=o["title"], clear_default=o["defaults"])
    if tool == "roles":
        return Finish(mark=o.get("mark") or None)
    if tool == "ac3":
        name = o["name"] or (None if settings.get("names") != "drop" else "")
        return Finish(ac3={"codec": o["codec"], "rate": o["rate"], "rate2": o["rate2"], "channels": 2 if o["stereo"] else 6, "name": name, "tracks": o["tracks"]})
    return library.finish_for(f, [tool])


def after(f, o, done=True):
    """What the tool could do nothing about although it has just been there: these facts of the film do not count any more. done: it has changed something; where tracks are
    chosen by a person, the others were left on purpose and can still be chosen."""
    if o.get("tool") not in BY_FACTS or done and o["tool"] in ("roles", "ac3"):
        return []
    return [w for w in words(o["tool"], o) if w in (f.facts or "").split()]


def said(o):
    """The choices of a job in a few words."""
    tr, tool = texts.tr, (o or {}).get("tool")
    if tool == "subs":
        out = [tr("bench_said_" + k) for k in ("ass", "twice", "empty") if o.get(k)]
    elif tool in ("forced", "text"):
        out = o.get("langs") or [tr("lang_all")]
    elif tool == "clean":
        out = [tr("bench_said_" + k) for k in ("title", "tags", "attachments", "defaults") if o.get(k)]
    elif tool == "roles":
        out = [tr("bench_said_" + o.get("do", "drop"))]
    elif tool == "ac3":
        out = [f"{'E-AC-3' if o['codec'] == 'eac3' else 'AC-3'} {(o['rate2'] if o['stereo'] else o['rate']).rstrip('k')} kb/s", tr("bench_said_stereo") if o["stereo"] else "",
               tr("bench_said_tracks", ", ".join(str(i) for i in o.get("tracks") or []))]
    else:
        out = []
    return ", ".join(x for x in out if x)
