"""Films that get a dub: two films (or two series) are read, measured and shown with the plan of the result; what is ready goes into
the queue. Everything long runs in a process of its own (proc.py), beside the queue, so a pair is measured also while films are
being written."""
import copy                       # a changed plan has to be another object, otherwise the database does not see the change
import os
import shutil
import threading
import time

from sqlalchemy import func

from trackforge_core import compose as core_compose
from trackforge_core import dub as core_dub
from trackforge_core import mux as core_mux
from trackforge_core import names as core_names
from trackforge_core import own as core_own
from trackforge_core import parts as core_parts
from trackforge_core import plan as core_plan
from trackforge_core import quality as core_quality
from trackforge_core import sync as core_sync
from trackforge_core import texts as core_texts
from trackforge_core.align import Map

from . import config, library, live, logs, settings, subtitles, texts, tools
from .db import ACTIVE, Dub, DubGroup, Film, Hint, Job, read, write
from .proc import Proc, progress_view

SUFFIX = {"cs": ".dabing", "en": ".dub"}
EDIT = ("include", "name", "default", "forced", "comment", "vi", "hi")
PLAN_KEYS = {"langs", "order", "names", "default_flag", "keep_audio", "keep_subs", "lang"}      # Settings the plans are made from
TEMPOS = {"1": 1.0, "25_23976": core_sync.FPS_23976 / 25, "25_24": 24 / 25, "24_25": 25 / 24, "23976_25": 25 / core_sync.FPS_23976,
          "24_23976": core_sync.FPS_23976 / 24, "23976_24": 24 / core_sync.FPS_23976}


def work_dir(dub_id):
    """Repaired tracks wait here until the film is made."""
    return os.path.join(config.DATA, "work", f"dub_{int(dub_id)}")


def recordings_dir(dub_id):
    """A recording as a Matroska file (trackforge_core.recording), as long as it is worked with."""
    return work_dir(dub_id) + "_source"


def _tidy(dub_id):
    for d in (work_dir(dub_id), recordings_dir(dub_id)):
        shutil.rmtree(d, ignore_errors=True)


# --- what the result looks like -----------------------------------------------------------------------
def wanted(info):
    """The tracks chosen at first. Without languages in Settings: those the good film does not have."""
    langs, w = settings.langs(), core_plan.Wanted(good_audio=settings.get("keep_audio"), good_subs=settings.get("keep_subs"))
    good, dub = info.get("tracks_good") or {}, info.get("tracks_dub") or {}
    for kind, attr in (("audio", "dub_audio"), ("subs", "dub_subs")):
        have = {t["lang_raw"] for t in good.get(kind, []) if not t.get("is_comm") and not t.get("is_ad")}
        setattr(w, attr, langs or sorted({t["lang_raw"] for t in dub.get(kind, [])} - have))
    return w


def is_own(d):
    """A finished film whose dub is put in place: both films are the same file."""
    return bool((d.opts or {}).get("own"))


def finish_options(own=False):
    from trackforge_core.finish import Finish
    g = settings.get
    if own:
        return Finish()                                   # everything but the dub stays as it is
    return Finish(fallback=g("fallback"), forced=(settings.langs() or ["cze"])[0] if g("take_forced") else "", text=(settings.text_langs() or ["*"]) if g("sub_text") else None,
                  ass=g("ass_to_srt"), empty=g("drop_empty"),
                  dedup=g("dedup_subs"), ads=g("drop_ads"), clean=g("clean"), style=g("clean"), locked=True)


def new_plan(info, group=None):
    p = core_plan.build(info["tracks_good"], info.get("tracks_dub"), library.conventions(), wanted(info))
    if group is not None and group.sample:
        p = core_plan.follow(p, group.sample)
    return p


def replan():
    """Settings of finished films changed: plans the user did not touch are made anew."""
    with write() as s:
        groups = {g.id: g for g in s.query(DubGroup).all()}
        for d in s.query(Dub).filter(Dub.done_at == 0).all():
            if d.info and d.plan and not d.edited and not is_own(d) and _busy(s, d) is None:
                p = new_plan(d.info, groups.get(d.group_id))
                d.plan = with_roles(p, d.found) if d.found else p
                _again(d)
    live.bump("dubs")


def with_roles(p, found):
    return core_plan.apply_conventions(core_plan.apply_roles(p, found), library.conventions())


def own_plan(d, info):
    """The film as it is; its dubs come from the "second" film, which is the same file: those that were found off, or all of them."""
    with read() as s:
        f = s.query(Film).filter(Film.path == d.good).first()
    ref, rows = core_own.choose(info["tracks_good"], library.dub_langs())
    have = {t["idx"] for t in rows}
    off = {t["track"] for t in library.off_dubs(f.dubs)} if f is not None and f.size == info.get("size") else set()
    return core_own.as_it_is(info["tracks_good"], off & have or have), [ref["idx"], ref["idx"]] if ref else None


def added_audio(d):
    return [e["t"]["idx"] for e in d.plan or [] if e["src"] == core_plan.DUB and e["kind"] == "audio" and e["include"]]


def kept_audio(d):
    return [e["t"]["idx"] for e in d.plan or [] if e["src"] == core_plan.GOOD and e["kind"] == "audio" and e["include"]]


def reference(d):
    own = (d.opts or {}).get("ref")
    return own or core_dub.pick_reference(d.info["tracks_good"], d.info["tracks_dub"]) if d.info and d.info.get("tracks_dub") else None


def needs_measure(d):
    """Was everything that goes into the film measured?"""
    if not d.dub or not d.info or reference(d) is None:
        return False
    s = d.sync
    if not s:
        return True
    if s["status"] == core_dub.MANUAL:
        return False
    return list(s.get("ref") or []) != list(reference(d)) or not set(added_audio(d)) <= set(s.get("tracks") or [])


def out_path(d, lang=None):
    """Where the finished film goes: its folder and name can be set for the pair, then Settings, then next to the good film."""
    o = d.opts or {}
    folder = o.get("out_dir") or settings.get("dub_out") or os.path.dirname(d.good)
    if not config.inside(folder):                         # the good film lies in a folder with sources: there nothing is written
        folder = settings.get("dub_out") or ""
    name = o.get("out_name") or os.path.splitext(os.path.basename(d.good))[0]
    if folder and os.path.normcase(os.path.join(folder, name + ".mkv")) == os.path.normcase(os.path.splitext(d.good)[0] + ".mkv"):
        name += SUFFIX[lang or settings.get("lang")]
    return os.path.join(folder, name + ".mkv") if folder else ""


# --- adding and removing --------------------------------------------------------------------------------
class NotAllowed(ValueError):
    """args[0]: code of the reason (err_<code> in locales.js)."""


def _video(path):
    p = config.readable(path)
    if not p or not os.path.isfile(p) or not p.lower().endswith(config.VIDEO_EXT):
        raise NotAllowed("not_a_film")
    return p


def add(good, dub="", hand=False):
    """hand: the user will set the delay himself, the films are not measured by themselves."""
    good, dub = _video(good), _video(dub) if dub else ""
    if dub and core_mux.same_file(good, dub):
        raise NotAllowed("same_film")
    with write() as s:
        d = Dub(good=good, dub=dub, name=os.path.basename(good), pos=(s.query(func.max(Dub.pos)).scalar() or 0) + 1, created=time.time(), opts={"hand": True} if hand and dub else {})
        s.add(d)
        s.flush()
        i = d.id
    logs.say("log_dub_added", os.path.basename(good), os.path.basename(dub) or "–", src="dub")
    live.bump("dubs")
    WORK.wake()
    return i


def add_own(film_id):
    """A finished film of the library whose dub does not fit: it becomes both films, so the page of dubs can measure it, play it and put
    its dub in place. Returns the id; a film that is there already is opened again."""
    with read() as s:
        f = s.get(Film, film_id)
        old = s.query(Dub).filter(Dub.good == f.path, Dub.dub == f.path, Dub.done_at == 0).first() if f is not None else None
    if f is None:
        raise NotAllowed("not_found")
    if old is not None:
        return old.id
    path = _video(f.path)
    with write() as s:
        d = Dub(good=path, dub=path, name=os.path.basename(path), pos=(s.query(func.max(Dub.pos)).scalar() or 0) + 1, created=time.time(),
                opts={"own": True, "in_place": bool(settings.get("in_place"))})
        s.add(d)
        s.flush()
        i = d.id
    logs.say("log_dub_own", os.path.basename(path), src="dub")
    live.bump("dubs")
    WORK.wake()
    return i


def films_in(folder, want=lambda name: name.lower().endswith(config.VIDEO_EXT)):
    """Films of a series (or other files of it): the folder and its seasons. Links that lead out of the connected folders are left out. Reads the disk."""
    out, todo = [], [(folder, 0)]
    while todo:
        d, depth = todo.pop()
        if not config.readable(d):
            continue
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir() and depth < 2 and not config.skipped_dir(e.name):
                        todo.append((e.path, depth + 1))
                    elif e.is_file() and want(e.name) and not e.name.startswith(".") and (not e.is_symlink() or config.readable(e.path)):
                        out.append(e.path)
        except OSError as err:
            logs.say("log_folder_unreadable", d, str(err)[:160], level="warn", src="dub")
    return sorted(out, key=lambda p: (core_plan.episode_key(p) or (999, 999), p.lower()))


def add_series(good_dir, dub_dir):
    good_dir, dub_dir = config.readable(good_dir), config.readable(dub_dir)
    if not good_dir or not dub_dir or not os.path.isdir(good_dir) or not os.path.isdir(dub_dir):
        raise NotAllowed("not_a_folder")
    good, dub = films_in(good_dir), films_in(dub_dir)
    dub = [p for p in dub if p not in set(good)]
    if not good or not dub:
        raise NotAllowed("no_films")
    if len(good) > 1000:
        raise NotAllowed("too_many")
    pairs, spare = core_plan.pair_episodes(good, dub)
    by_sound = settings.get("auto_measure") and not any(b for _a, b in pairs)            # the names say nothing at all
    with write() as s:
        g = DubGroup(name=os.path.basename(good_dir), spare=spare, want="pair" if by_sound else "", created=time.time())
        s.add(g)
        s.flush()
        for n, (a, b) in enumerate(pairs):
            s.add(Dub(group_id=g.id, good=a, dub=b or "", name=os.path.basename(a), pos=n, want="read" if b else "", created=time.time()))
        i, name = g.id, g.name
    n = sum(1 for _, b in pairs if b)
    logs.say("log_dub_series", name, n, len(pairs), src="dub")
    live.bump("dubs")
    WORK.wake()
    return i, n, len(pairs)


def add_pairs(pairs):
    """Films with files that were found for them (finder.py): [(film, file)]. Episodes of one series come into one group. Returns how many
    films were added."""
    def show(path):
        d = os.path.dirname(path)
        return os.path.dirname(d) if core_names.PLAIN_FOLDERS.match(os.path.basename(d)) else d
    by = {}
    for film, file in pairs:
        by.setdefault(show(film) if core_plan.episode_key(film) else "", []).append((film, file))
    n = 0
    with write() as s:
        for folder, rows in by.items():
            g = None
            if folder and len(rows) > 1:
                g = DubGroup(name=os.path.basename(folder), spare=[], created=time.time())
                s.add(g)
                s.flush()
                rows.sort(key=lambda r: (core_plan.episode_key(r[0]), r[0]))
            for k, (film, file) in enumerate(rows):
                s.add(Dub(group_id=g.id if g else 0, good=film, dub=file, name=os.path.basename(film), pos=k, want="read", created=time.time()))
                n += 1
    live.bump("dubs")
    WORK.wake()
    return n


def foreign(d):
    """Measured, and the second file is another film or episode."""
    s = d.sync or {}
    return s.get("status") in (core_sync.STATUS_REFUSED_CUT, core_sync.STATUS_REFUSED_PARTS) or bool((s.get("whole") or {}).get("tracks")) and (s.get("message") or {}).get("reason") == "whole"


def open_ends(rows, spare):
    """(films of a series that have no dub or a foreign one, files that may be theirs)"""
    films = [d for d in rows if not d.done_at and (not d.dub or foreign(d))]
    return films, sorted({*(spare or []), *(d.dub for d in films if d.dub)})


def pair_by_sound(group_id):
    """The films of a series without a dub look for it among the files nobody wanted, by their sound."""
    with write() as s:
        g = s.get(DubGroup, group_id)
        if g is None:
            raise NotAllowed("not_found")
        films, files = open_ends(s.query(Dub).filter(Dub.group_id == group_id).all(), g.spare)
        if not films or not files:
            raise NotAllowed("nothing_to_pair")
        g.want, g.error = "pair", ""
    live.bump("dubs")
    WORK.wake()


def _busy(s, d):
    """The job of this film when it waits or runs."""
    j = s.get(Job, d.job_id) if d.job_id else None
    return j if j is not None and j.status in ACTIVE else None


def remove(ids):
    WORK.stop(ids)
    n = 0
    with write() as s:
        rows = s.query(Dub).filter(Dub.id.in_(ids)).all()
        gone = []
        for d in rows:
            if _busy(s, d) is None:
                gone.append(d.id)
                s.delete(d)
                n += 1
        s.flush()
        empty = [g for g in s.query(DubGroup).all() if not s.query(Dub.id).filter(Dub.group_id == g.id).first()]
        for g in empty:
            s.delete(g)
    WORK.stop([f"g{g.id}" for g in empty])
    for i in gone:
        _tidy(i)
    live.bump("dubs")
    return n


# --- changes of the user --------------------------------------------------------------------------------
def _editable(s, dub_id):
    d = s.get(Dub, dub_id)
    if d is None:
        raise NotAllowed("not_found")
    j = _busy(s, d)
    if j is not None and j.status == "RUNNING":
        raise NotAllowed("job_running")
    return d


def _merge_plan(plan, rows, own=False):
    """The order and the editable values from the page; everything else stays as the server knows it. External files the page does not
    send any more are gone. own: names and flags are left as they are in the film."""
    by, out = {e["key"]: e for e in plan}, []
    for r in rows:
        e = by.pop(str(r.get("key")), None)
        if e is None:
            continue
        was = e["include"]
        for k in EDIT:
            if k in r and r[k] != e[k]:
                e[k] = str(r[k])[:200] if k == "name" else bool(r[k])
                if k != "include":
                    e["edited"] = sorted(set(e.get("edited") or []) | {k})
        if e.get("external"):
            if "include" in r and bool(r["include"]) != was:
                e["external"]["own"] = True                   # the user chose: of several files nothing is chosen for him any more
            if "delay_ms" in r:
                e["external"]["delay_ms"] = max(-3600000, min(3600000, int(r["delay_ms"] or 0)))
            if r.get("lang"):
                from trackforge_core.probe import normalize_lang
                e["t"]["lang_raw"] = normalize_lang(str(r["lang"]))
        out.append(e)
    out += [e for e in by.values() if not e.get("external") and not (e.get("virtual") and e["virtual"]["of"].startswith("2:"))]
    out.sort(key=lambda e: e["kind"] != "audio")          # audio first, the order inside of a kind stays
    return out if own else core_plan.apply_conventions(out, library.conventions())


def _again(d):
    """Measured again when something new goes into the film; separate subtitles get their turn when nothing else waits."""
    if needs_measure(d):
        d.sync, d.decided = None, False
        if settings.get("auto_measure") and d.want != "read":
            d.want, d.error = "measure", ""
    if not d.want and d.info and subtitles.waiting(d.plan):
        d.want = "fit"


MAP_ERRORS = ("order", "overlap", "outside", "empty")


def _rows(data):
    """Parts of a map from the page: [{"a", "b", "delay"}] in s."""
    if not isinstance(data, list) or len(data) > 500:
        raise ValueError("outside")
    return [{k: float(x[k]) for k in ("a", "b", "delay")} for x in data]


def about(d):
    """What was read about the two films, for the core (dub.Pair)."""
    return {k: v for k, v in d.info.items() if k not in ("size", "size_dub", "recordings")}


def over(d):
    """Does the finished film take the place of the good one? Only a Matroska file can: the result is one."""
    return bool((d.opts or {}).get("in_place")) and d.good.lower().endswith(config.MEDIA_EXT)


def pair_of(d):
    return core_dub.Pair(**about(d))


def change(dub_id, data):
    """data: plan [{key, include, name, …}], opts {out_name, out_dir, in_place, chapters_good, chapters_dub, trim, ref}, manual {tempo, delay_ms} or None,
    decided, dub (another second film, "" = none), map [{a, b, delay}] (the parts of the film changed by hand; track = only this one, verify = measure
    them at once)."""
    with write() as s:
        d = _editable(s, dub_id)
        if "plan" in data and d.plan:
            d.plan, d.edited = _merge_plan(copy.deepcopy(d.plan), data["plan"] or [], is_own(d)), True
            d.done_at, d.out_path = 0.0, ""               # a finished film that is changed can be made again
        if "opts" in data:
            o = dict(d.opts or {})
            for k, v in (data["opts"] or {}).items():
                if k == "out_name":
                    o[k] = _name(v)
                elif k == "out_dir":
                    if v and not (config.inside(v) and os.path.isdir(v)):
                        raise NotAllowed("not_a_folder")
                    o[k] = config.inside(v) if v else ""
                elif k == "ref":
                    ok = isinstance(v, (list, tuple)) and len(v) == 2 and d.info and all(
                        any(t["idx"] == x for t in (d.info.get(side) or {}).get("audio", [])) for x, side in zip(v, ("tracks_good", "tracks_dub")))
                    o[k] = [int(v[0]), int(v[1])] if ok else None
                elif k in ("in_place", "chapters_good", "chapters_dub", "trim"):
                    o[k] = bool(v)
                elif k == "fill":
                    o[k] = v if v in settings.CHOICES["fill"] else None
            d.opts, d.done_at = o, 0.0
        if data.get("manual") is not None:
            m = data["manual"]
            tempo, delay = float(m.get("tempo") or 1.0), float(m.get("delay_ms") or 0)
            if not 0.8 < tempo < 1.25 or abs(delay) > 3600000:
                raise NotAllowed("bad_numbers")
            WORK.stop([d.id])
            d.done_at, d.out_path = 0.0, ""
            new = core_dub.manual(tempo, int(round(delay)), (d.info or {}).get("duration_dub") or 0.0)
            d.sync, d.decided, d.want, d.error = {**new, "quality": (d.sync or {}).get("quality")}, False, "", ""
        if data.get("map") is not None:
            if not d.sync or not d.info:
                raise NotAllowed("not_measured")
            try:
                new = core_dub.edit(pair_of(d), d.sync, _rows(data["map"]), data.get("track"))
            except (ValueError, TypeError, KeyError) as e:
                raise NotAllowed("map_" + (str(e) if str(e) in MAP_ERRORS else "outside")) from e
            WORK.stop([d.id])
            d.done_at, d.out_path = 0.0, ""
            d.sync, d.decided, d.want, d.error = {**new, "quality": (d.sync or {}).get("quality")}, False, "verify" if data.get("verify") else "", ""
        if "decided" in data:
            d.decided = bool(data["decided"])
        if "dub" in data:
            new = _video(data["dub"]) if data["dub"] else ""
            if new and core_mux.same_file(d.good, new):
                raise NotAllowed("same_film")
            WORK.stop([d.id])
            old, d.dub, d.info, d.plan, d.sync, d.found, d.decided, d.edited = d.dub, new, {}, [], None, {}, False, False
            d.want, d.error, d.opts = "read", "", {k: v for k, v in (d.opts or {}).items() if k not in ("ref", "own")}
            _spare(s, d.group_id, new, old)
        _again(d)
    live.bump("dubs")
    WORK.wake()


def _spare(s, group_id, taken, given):
    g = s.get(DubGroup, group_id) if group_id else None
    if g is not None:
        g.spare = sorted((set(g.spare or []) - {taken}) | ({given} if given else set()))


def _name(v):
    """A name of a file every system accepts; the folder and the extension do not belong to it."""
    v = "".join(c for c in str(v or "") if c not in '<>:"/\\|?*' and ord(c) >= 32).strip().rstrip(".")
    return (v[:-4] if v.lower().endswith(".mkv") else v)[:180].strip()


def add_file(dub_id, path):
    """A separate file with subtitles or one audio track."""
    p = config.readable(path)
    if not p or not os.path.isfile(p) or not core_plan.is_external(p):
        raise NotAllowed("not_a_track")
    with read() as s:
        d = s.get(Dub, dub_id)
    if d is None or not d.plan:
        raise NotAllowed("not_found")
    from trackforge_core import Ctx, ToolError
    n = 1 + max([int(str(e["t"]["idx"])[1:]) for e in d.plan if e.get("external")] or [0])
    try:
        e = core_plan.external(Ctx(tools=tools.get()), p, n)
    except (ToolError, OSError, ValueError, RuntimeError) as err:
        raise NotAllowed("not_a_track") from err
    with write() as s:
        d = _editable(s, dub_id)
        rows = copy.deepcopy(d.plan)
        last = max([i for i, x in enumerate(rows) if x["kind"] == e["kind"]] or [-1 if e["kind"] == "audio" else len(rows) - 1])
        if subtitles.is_ours(e):
            e["external"]["want"] = "auto"
            if e["t"]["lang_raw"] == "und" and settings.langs():
                e["t"]["lang_raw"] = settings.langs()[0]      # the name does not say it: probably what the user adds to his films
        d.plan, d.edited, d.done_at, d.out_path = rows[:last + 1] + [e] + rows[last + 1:], True, 0.0, ""
        _again(d)
    live.bump("dubs")
    WORK.wake()
    return e["key"]


def add_subtitles(group_id, folder):
    """Separate subtitles for a whole series: every file goes to the episode its name belongs to. Returns (episodes, files)."""
    folder = config.readable(folder)
    if not folder or not os.path.isdir(folder):
        raise NotAllowed("not_a_folder")
    with read() as s:
        rows = [(d.id, core_plan.episode_key(d.good), {e["external"]["path"] for e in d.plan or [] if e.get("external")}) for d in s.query(Dub).filter(Dub.group_id == group_id).all()
                if d.plan and _busy(s, d) is None]
    langs, by = settings.langs(), {}
    for p in films_in(folder, core_plan.is_subtitles):
        if os.path.splitext(p)[1].lower() == ".sub" and os.path.exists(os.path.splitext(p)[0] + ".idx"):
            continue                                          # the second file of a VobSub
        if not langs or core_plan.guess_language(p) in ("und", *langs):
            by.setdefault(core_plan.episode_key(p), []).append(p)
    films = files = 0
    for i, key, have in rows:
        n = 0
        for p in by.get(key, []) if key else []:
            if p not in have:
                try:
                    add_file(i, p)
                    n += 1
                except NotAllowed:
                    continue
        films, files = films + (n > 0), files + n
    if not files:
        raise NotAllowed("no_subtitles")
    return films, files


def captions(dub_id, key):
    """All captions of a separate file as they will be in the film."""
    with read() as s:
        d = s.get(Dub, dub_id)
    if d is None or subtitles.find(d.plan, key) is None:
        raise NotAllowed("not_found")
    try:
        return subtitles.rows(d, key)
    except (OSError, ValueError, IndexError) as e:
        raise NotAllowed("film_gone" if isinstance(e, FileNotFoundError) else "not_a_track") from e


def fit_captions(dub_id, key, by=None, pins=None):
    """Separate subtitles fitted again (by: auto | subs | speech), or by captions whose place the user knows."""
    with write() as s:
        d = _editable(s, dub_id)
        plan = copy.deepcopy(d.plan)
        e = subtitles.find(plan, key)
        if e is None:
            raise NotAllowed("not_found")
        if pins is not None:
            try:
                subtitles.by_hand(e, [(int(n), float(t)) for n, t in pins])
            except (ValueError, TypeError) as err:
                raise NotAllowed("bad_pins") from err
            except OSError as err:
                raise NotAllowed("film_gone") from err
        else:
            e["external"]["want"] = by if by in subtitles.BY else "auto"
            e["external"]["delay_ms"] = 0
        d.plan, d.done_at, d.out_path, d.decided = plan, 0.0, "", False
        _again(d)
    live.bump("dubs")
    WORK.wake()


def apply_to_all(dub_id):
    """The choice, order, names and flags of this episode for the whole series."""
    n = 0
    with write() as s:
        d = s.get(Dub, dub_id)
        g = s.get(DubGroup, d.group_id) if d is not None and d.group_id else None
        if g is None or not d.plan:
            raise NotAllowed("not_found")
        g.sample = core_plan.sample_of([e for e in d.plan if not e.get("external")])
        for x in s.query(Dub).filter(Dub.group_id == g.id, Dub.id != d.id).all():
            if x.plan and not x.done_at and _busy(s, x) is None:
                own = copy.deepcopy(x.plan)
                x.plan, x.edited = core_plan.follow(own, g.sample), True
                _again(x)
                n += 1
        opts = {k: v for k, v in (d.opts or {}).items() if k in ("out_dir", "in_place", "chapters_good", "chapters_dub", "trim", "fill")}
        for x in s.query(Dub).filter(Dub.group_id == g.id, Dub.id != d.id).all():
            if not x.done_at and _busy(s, x) is None:
                x.opts = {**(x.opts or {}), **opts}
        g.opts = opts
    live.bump("dubs")
    WORK.wake()
    return n


def stop_pairing(group_id):
    with write() as s:
        g = s.get(DubGroup, group_id)
        if g is not None:
            g.want = ""
    WORK.stop([f"g{group_id}"])
    live.bump("dubs")


def ask(ids, what):
    """measure | whole (from the beginning to the end at once) | listen | verify | read (again) | stop."""
    if what == "stop":
        WORK.stop(ids)
    n = 0
    with write() as s:
        for d in s.query(Dub).filter(Dub.id.in_(ids)).all():
            j = _busy(s, d)
            if j is not None and j.status == "RUNNING":
                continue
            if what == "stop":
                n += d.want != ""
                d.want = "" if d.info else d.want
            elif what == "read" or not d.info:
                if d.dub or not d.group_id:
                    d.want, d.error, d.info, d.plan, d.sync, d.found, d.decided, d.edited = "read", "", {}, [], None, {}, False, False
                    n += 1
            elif what in ("measure", "whole") and d.dub:
                d.want, d.error, d.sync, d.decided, d.done_at = what, "", None, False, 0.0
                n += 1
            elif what in ("listen", "verify") and (what == "listen" or d.sync and d.sync["status"] == core_dub.MANUAL):
                d.want, d.error = what, ""
                n += 1
    live.bump("dubs")
    WORK.wake()
    return n


# --- into the queue ---------------------------------------------------------------------------------------
def queue(ids, confirm=False):
    """Ready films into the queue. confirm: also those that are not verified (the user decided so). Returns (added, {reason: count})."""
    from . import jobs
    added, skipped = [], {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1
    with read() as s:                                     # the disk is asked before anything is locked
        outs = {d.id: out_path(d) for d in s.query(Dub).filter(Dub.id.in_(ids)).all() if not over(d)}
    there = {i for i, p in outs.items() if p and os.path.exists(p)}
    with write() as s:
        pos = (s.query(func.max(Job.pos)).filter(Job.status.in_(ACTIVE)).scalar() or 0) + 1
        rows = {d.id: d for d in s.query(Dub).filter(Dub.id.in_(ids)).all()}
        for i in ids:
            d = rows.get(i)
            if d is None:
                continue
            st, why = state_of(d, _busy(s, d))
            if st == "check" and confirm and why in CONFIRMABLE:
                d.decided = True
                st = "ready"
            if st != "ready":
                skip({"queued": "queued", "running": "queued", "done": "done", "check": "confirm"}.get(st, "not_ready"))
                continue
            out = d.good if over(d) else out_path(d)
            if not out:
                skip("no_folder")
                continue
            if i in there:
                skip("output_exists")
                continue
            j = Job(kind="dub", dub_id=d.id, film_id=0, path=d.good, folder=config.folder_name(d.good), name=d.name, pos=pos, fixes=["dub"],
                    in_place=over(d), created=time.time(), findings=summary(d), size_before=(d.info or {}).get("size", 0))
            s.add(j)
            s.flush()
            d.job_id = j.id
            added.append(j.id)
            pos += 1
    if added:
        logs.say("log_jobs_added", len(added), src="job")
        live.bump("queue", "dubs")
        jobs.QUEUE.wake()
    return added, skipped


def fill_of(d):
    """What is heard in the film where the dub has nothing."""
    return (d.opts or {}).get("fill") or settings.get("fill")


def task_of(j):
    """What the process of a job gets: the film as it is set at the moment the job starts."""
    with read() as s:
        d = s.get(Dub, j.dub_id)
    if d is None or not d.info:
        return {"kind": "dub", "path": j.path, "gone": True}
    o, lang = d.opts or {}, settings.get("lang")
    return {"kind": "dub", "path": d.good, "in_place": j.in_place, "out": d.good if j.in_place else out_path(d, lang), "pair": about(d), "sizes": [d.info.get("size"), d.info.get("size_dub")], "plan": d.plan,
            "recordings": d.info.get("recordings"), "recordings_in": recordings_dir(d.id),
            "sync": d.sync if d.dub else None, "finish": finish_options(is_own(d)).__dict__, "chapters_good": o.get("chapters_good", settings.get("keep_chapters")),
            "chapters_dub": o.get("chapters_dub", False) and not is_own(d), "trim": o.get("trim", True) and not is_own(d), "fill": fill_of(d), "captions": settings.get("fill_captions"), "untouched": is_own(d)}


def sources(j):
    with read() as s:
        d = s.get(Dub, j.dub_id)
    return [p for p in ([d.dub] if d is not None and d.dub else [])]


def finished(dub_id, out):
    """The film is made: the repaired tracks are not needed any more."""
    with write() as s:
        d = s.get(Dub, dub_id)
        if d is not None:
            d.done_at, d.out_path = time.time(), out or ""
            s.query(Hint).filter(Hint.film == d.good).delete()            # nobody has to look for its dub any more
    _tidy(dub_id)
    live.bump("dubs")


# --- measuring ---------------------------------------------------------------------------------------------
class Work:
    """Reads and measures films, several at once, beside the queue."""

    def __init__(self):
        self.lock = threading.RLock()
        self.running = {}
        self.ending = threading.Event()
        self._wake = threading.Event()

    def wake(self):
        self._wake.set()

    def start(self):
        self.ending.clear()
        threading.Thread(target=self._loop, name="measure", daemon=True).start()

    def end(self, wait_s=6.0):
        self.ending.set()
        self.wake()
        with self.lock:
            runs = list(self.running.values())
        for r in runs:
            r.cancel("stop")
        end = time.time() + wait_s
        while self.running and time.time() < end:
            time.sleep(0.05)
        for r in runs:
            r.kill()

    def stop(self, ids):
        with self.lock:
            runs = [self.running[i] for i in ids if i in self.running]
        for r in runs:
            r.cancel("cancel")

    def _loop(self):
        while not self.ending.is_set():
            self._wake.wait(2.0)
            self._wake.clear()
            try:
                while self._next():
                    pass
            except Exception as e:
                logs.say("log_queue_failed", str(e)[:300], level="error", src="dub")
                self.ending.wait(5)

    def _next(self):
        if self.ending.is_set() or not tools.ready.is_set() or len(self.running) >= settings.get("measure_slots"):
            return False
        if self._next_series():
            return True
        with read() as s:
            rows = s.query(Dub).filter(Dub.want != "", Dub.id.notin_([i for i in self.running if isinstance(i, int)])).all()
        # reading takes a moment and shows the tracks, so it goes first
        rows.sort(key=lambda d: (d.want != "read", d.group_id != 0, d.group_id, d.pos))
        for d in rows:
            if all(config.alive(config.root_of(p)) for p in (d.good, d.dub) if p):
                break
        else:
            return False
        return self._run(d.id, d.want, d.name, self._task(d))

    def _next_series(self):
        """A series whose episodes look for their files."""
        with read() as s:
            for g in s.query(DubGroup).filter(DubGroup.want != "").order_by(DubGroup.id).all():
                films, files = open_ends(s.query(Dub).filter(Dub.group_id == g.id).order_by(Dub.pos).all(), g.spare)
                if f"g{g.id}" not in self.running and all(config.alive(config.root_of(p)) for p in {d.good for d in films} | set(files)):
                    return self._run(f"g{g.id}", "pair", g.name, {"kind": "pair", "films": [d.good for d in films], "dubs": files, "langs": [x for x in settings.langs() if x != "orig"]})
        return False

    def _run(self, key, what, name, task):
        """key: a film, or "g7" = a series"""
        with self.lock:
            view = live.work[key] = {"what": what}
            try:
                run = Proc(task, os.path.join(config.TEMP, f"dub_{key}"), view)
            except OSError as e:
                live.work.pop(key, None)
                self._failed(key, str(e)[:300])
                return False
            self.running[key] = run
        live.bump("dubs")
        threading.Thread(target=self._watch, args=(run, key, what, name), name=f"dub-{key}", daemon=True).start()
        return True

    @staticmethod
    def _task(d):
        t = {"kind": d.want, "path": d.good, "dub": d.dub, "recordings_in": recordings_dir(d.id)}
        if d.want != "read":
            t.update(pair=about(d), recordings=d.info.get("recordings"), ref=reference(d), add=added_audio(d), keep=kept_audio(d), folder=work_dir(d.id), points=settings.get("measure_points"), way=settings.get("compare"),
                     sync=d.sync if d.want == "verify" else None)
            if d.want == "fit":
                t.update(subtitles.task(d, work_dir(d.id)))
        return t

    def _watch(self, run, dub_id, what, name):
        try:
            run.follow()
            r = run.result
            shutil.rmtree(run.temp, ignore_errors=True)
            if run.why == "stop":
                return                                    # the server ends; it goes on after the start
            if run.why == "cancel" or r is not None and r.get("outcome") == "cancelled":
                return
            if r is None:
                self._failed(dub_id, run.error() or "crashed")
            elif r.get("outcome") == "error":
                why = r.get("reason") or ""
                self._failed(dub_id, texts.tr("dub_" + why) if why.startswith("recording_") else r.get("detail") or why)
            else:
                self._done(dub_id, what, r["data"], name)
        except Exception as e:
            self._failed(dub_id, f"{type(e).__name__}: {e}"[:300])
        finally:
            with self.lock:
                self.running.pop(dub_id, None)
                live.work.pop(dub_id, None)
            live.bump("dubs")
            self.wake()

    @staticmethod
    def _failed(dub_id, why):
        with write() as s:
            d = s.get(DubGroup, int(dub_id[1:])) if isinstance(dub_id, str) else s.get(Dub, dub_id)
            if d is not None:
                d.want, d.error, name = "", why[:400] or "?", d.name
                logs.say("log_dub_failed", name, why[:200], level="warn", src="dub")

    @staticmethod
    def _paired(group_id, data, name):
        """The answer of the ears: the films that found their file are read and measured like any other."""
        n = 0
        with write() as s:
            g = s.get(DubGroup, group_id)
            if g is None or g.want != "pair":             # stopped or removed meanwhile
                return
            films, files = open_ends(s.query(Dub).filter(Dub.group_id == group_id).all(), g.spare)
            by_path, free = {d.good: d for d in films if _busy(s, d) is None}, set(files)
            for p in data["pairs"]:
                d = by_path.get(p["film"])
                if d is not None and p["dub"] in files:
                    n += 1
                    if d.dub != p["dub"]:
                        d.dub, d.info, d.plan, d.sync, d.found, d.decided, d.edited = p["dub"], {}, [], None, {}, False, False
                        d.want, d.error, d.opts = "read", "", {k: v for k, v in (d.opts or {}).items() if k != "ref"}
            g.spare = sorted(free - {d.dub for d in films if d.dub})
            g.want, g.error = "", "" if n else "none"
        logs.say("log_pair_done", name, n, len(films), src="dub", level="info" if n else "warn")

    def _done(self, dub_id, what, data, name):
        if isinstance(dub_id, str):
            return self._paired(int(dub_id[1:]), data, name)
        with write() as s:
            d = s.get(Dub, dub_id)
            if d is None or d.want != what:               # changed meanwhile: this answer is about something else
                return
            d.want, d.error = "", ""
            if what == "read":
                d.info = data
                if is_own(d):
                    d.plan, ref = own_plan(d, data)
                    d.opts = {**d.opts, "ref": ref}
                else:
                    d.plan = new_plan(data, s.get(DubGroup, d.group_id) if d.group_id else None)
                if d.dub and settings.get("auto_measure") and needs_measure(d) and not (d.opts or {}).get("hand"):
                    d.want = "measure"
            elif what in ("measure", "whole", "verify"):
                d.sync = {"quality": (d.sync or {}).get("quality"), **data}
                _again(d)
            elif what == "listen":
                d.found = {k: _slim(v) for k, v in data.items()}
                d.plan = core_plan.apply_roles(copy.deepcopy(d.plan), data) if is_own(d) else with_roles(copy.deepcopy(d.plan), data)
                _again(d)
            elif what == "fit":
                d.plan = subtitles.done(copy.deepcopy(d.plan), data)
                d.decided = False if subtitles.asks([e for e in d.plan if e["include"]]) else d.decided
            _again(d)
            st, why = state_of(d)
        if what in ("measure", "whole", "verify"):
            logs.say("log_dub_ok" if st == "ready" else "log_dub_check", name, headline(d), src="dub", level="info" if st == "ready" else "warn")


def _slim(r):
    return {k: v for k, v in r.items() if k not in ("metrics", "file")} | ({"metrics": r["metrics"]} if r.get("metrics") else {})


WORK = Work()


# --- what the pages show -------------------------------------------------------------------------------------
CONFIRMABLE = ("unverified", "optical", "unsure", "captions")
DEEP = ("measure", "whole", "verify", "listen", "fit")


def state_of(d, job=None):
    """(state, why). reading, measuring: something runs or waits for it; ready; check: the user has to look (why says at what);
    new: not measured; lone: an episode without a partner; error; queued, running, done."""
    if job is not None:
        return ("running" if job.status == "RUNNING" else "queued"), ""
    if d.done_at:
        return "done", ""
    if d.want == "read":
        return "reading", ""
    if d.group_id and not d.dub and not d.info:
        return "lone", ""
    if not d.info:
        return "error", "unreadable"
    if d.want in DEEP:
        return "measuring", d.want
    if d.error and not d.sync:
        return "error", "failed"
    inc = [e for e in d.plan or [] if e["include"]]
    if not any(e["kind"] == "audio" for e in inc):
        return "check", "no_audio"
    st, why = _state_of_dub(d, inc)
    if st == "ready" and not d.decided and subtitles.asks(inc):
        return "check", "captions"
    return st, why


def _state_of_dub(d, inc):
    if not d.dub:
        return "ready", "single"
    if not any(e["src"] == core_plan.DUB for e in inc):
        return "check", "nothing_added"
    s = d.sync
    if not s:
        return ("check", "no_reference") if reference(d) is None else ("new", "")
    st = s["status"]
    if st in (core_sync.STATUS_VERIFIED, core_dub.MANUAL):
        return "ready", "" if st == core_sync.STATUS_VERIFIED else "manual"
    if st in (core_sync.STATUS_REFUSED_CUT, core_sync.STATUS_REFUSED_PARTS):
        return "check", "refused"
    m = s.get("message") or {}
    if s.get("parts"):
        why = "unsure" if all(x.get("reason") == "unsure" for x in m.get("tracks") or []) else "unverified"
        return ("ready", "decided") if d.decided else ("check", why)
    why = "optical" if st == core_sync.STATUS_OPTICAL else "unsure" if all(a.get("ok") or a.get("repaired") for a in s.get("added") or []) and any(
        a.get("unsure") for a in s.get("added") or []) else "unverified"
    return ("ready", "decided") if d.decided else ("check", why)


def headline(d):
    """One sentence about how the films fit."""
    s, lang = d.sync, texts.current
    if not s:
        return ""
    ms = core_texts.offset_text(s["delay_ms"])
    tempo = f", {core_texts.tempo_name(s['candidate'], lang)}" if s.get("stretch") and s.get("candidate") else f", ×{s['tempo']:.6f}" if s.get("stretch") else ""
    if s.get("parts"):
        return _parts_line(s, lang)
    if s["status"] == core_dub.MANUAL:
        ver = s.get("verification")
        return texts.tr("sync_manual", ms + tempo) + ("" if not ver else " " + texts.tr("sync_manual_ok" if s.get("checked") else "sync_manual_bad"))
    if s["status"] == core_sync.STATUS_VERIFIED:
        return texts.tr("sync_ok", ms + tempo)
    m = s.get("message") or {}
    if (s.get("whole") or {}).get("tracks") and m.get("reason") == "whole":
        return texts.tr("sync_whole_none")
    if s["status"] == core_sync.STATUS_REFUSED_CUT:
        return texts.tr("sync_cut", round(m.get("offset_before", 0), 2), round(m.get("offset_after", 0), 2), round(m.get("around_pct", 0) * 100))
    if s["status"] == core_sync.STATUS_REFUSED_PARTS:
        return texts.tr("sync_parts", m.get("valid", 0), m.get("points", 0))
    if s["status"] == core_sync.STATUS_OPTICAL:
        return texts.tr("sync_optical", ms + tempo)
    bad = [a for a in s.get("added") or [] if not a.get("ok")]
    if m.get("reason") == "added" and bad:
        return texts.tr("sync_added_bad" if any(a["verdict"] != "unmeasurable" for a in bad) else "sync_added_unknown") + " " + "; ".join(
            f"[{a['track']}] {a['lang'].upper()} {core_texts.added_text(a, lang)}" for a in bad)
    ref = next((c for c in (s.get("verification") or {}).get("checks", []) if c.get("role") == "reference"), None)
    return texts.tr("sync_bad", core_texts.verify_reason_text(ref, lang) if ref else "")


def _parts_line(s, lang):
    """The same for a film that was compared as a whole."""
    tracks = s["whole"]["tracks"]
    text = core_texts.map_text(tracks[0]["map"], lang, tracks[0]["via"])
    text = text[0].upper() + text[1:]
    if s.get("stretch"):
        text += ", " + (core_texts.tempo_name(s["candidate"], lang) if s["candidate"] != "nonstandard" else f"×{s['tempo']:.6f}")
    if s["status"] == core_sync.STATUS_VERIFIED:
        return texts.tr("sync_whole_ok", text)
    if s["status"] == core_dub.MANUAL:
        return texts.tr("sync_whole_manual", text) + ("" if s.get("checked") is None else " " + texts.tr("sync_manual_ok" if s["checked"] else "sync_manual_bad"))
    bad = (s.get("message") or {}).get("tracks") or []
    why = "; ".join((f"[{x['track']}] {x['lang'].upper()} " if len(tracks) > 1 else "") + core_texts.map_reason_text(x, lang) for x in bad)
    return text + ". " + why[:1].upper() + why[1:] + "."


def summary(d):
    """What the job and the list show of the result: languages and formats of the tracks."""
    def label(e):
        return {"lang": e["t"]["lang_raw"], "src": e["src"], "label": track_label(e), "forced": bool(e["forced"]) and e["kind"] == "subs"}
    inc = [e for e in d.plan or [] if e["include"]]
    return {"audio": [label(e) for e in inc if e["kind"] == "audio"], "subs": [label(e) for e in inc if e["kind"] == "subs"], "dub": os.path.basename(d.dub or "")}



def track_label(e):
    t = e["t"]
    return library.codec_label(t.get("codec", ""), t.get("profile", ""), int(t.get("channels") or 0)) if e["kind"] == "audio" else library.SUB_NAMES.get(t.get("codec", ""), t.get("codec", ""))


def role_view(e):
    """What is known about a track: {text, tip, warn}."""
    r, lang = e.get("role"), texts.current
    if not r:
        return None
    audio = e["kind"] == "audio"
    name = core_texts.role_text(r["role"], lang) if audio else core_texts.subs_role_text(r["role"], lang)
    if r["by"] == "label":
        return {"text": texts.tr("role_label", name), "tip": texts.tr("role_label_tip"), "warn": bool(r.get("warn"))}
    if r["by"] == "count":
        return {"text": texts.tr("role_count", name), "tip": texts.tr("role_count_tip", r["n"], r["of"]), "warn": True}
    if r["by"] == "taken":
        return {"text": texts.tr("role_taken", r["n"]), "tip": texts.tr("role_taken_tip"), "warn": False}
    x = r["result"]
    conf = core_texts.confidence_text(x["confidence"], lang) if audio else core_texts.subs_confidence_text(x["confidence"], lang)
    tip = core_texts.reason_text(x, lang) if audio else core_texts.subs_reason_text(x, lang)
    more = "" if audio else core_texts.subs_forced_text(x, lang)
    return {"text": name + (f" ({conf})" if conf and conf != "-" else ""), "tip": tip + (f" · {more}" if more else ""), "warn": bool(r.get("warn")), "heard": True}


def quality_of(d, e):
    """What is heard in an added audio track: {grade: good | fair | poor, text}, None = not known."""
    q = ((d.sync or {}).get("quality") or {}).get(str(e["t"]["idx"])) if e["kind"] == "audio" and e["src"] == core_plan.DUB else None
    return {"grade": core_quality.grade(q), "text": core_texts.quality_text(q, texts.current)} if q else None


def best_of(rows):
    """Films the user tries with several files: {id: True} for the one with the best sound. rows: [Dub]"""
    by, out = {}, {}
    for d in rows:
        q = [x for x in ((d.sync or {}).get("quality") or {}).values() if x]
        if q and d.dub:
            by.setdefault(d.good, []).append((max(core_quality.score(x) for x in q), d.id))
    for some in by.values():
        some.sort(reverse=True)
        if len(some) > 1 and some[0][0] - some[1][0] >= 0.3:
            out[some[0][1]] = True
    return out


def entry_view(e, d=None):
    t = e["t"]
    rate, est = int(t.get("bit_rate") or 0), int(t.get("bit_rate_est") or 0)
    out = {k: e[k] for k in ("key", "src", "kind") + EDIT}
    out.update(lang=t["lang_raw"], idx=t["idx"], label=track_label(e), rate=round((rate or est) / 1000), est=not rate and bool(est), title=t.get("title_raw") or "",
               frames=t.get("frames") or 0, role=role_view(e), taken=bool(e.get("virtual")), quality=quality_of(d, e) if d is not None else None)
    if e.get("external"):
        out.update(file=os.path.basename(e["external"]["path"]), delay_ms=e["external"].get("delay_ms") or 0, fit=subtitles.view(e) if subtitles.is_ours(e) else None)
    return out


def sync_view(d):
    """The measurement in sentences and points for the graph."""
    s, lang = d.sync, texts.current
    if not s:
        return None
    checks = []
    for c in (s.get("verification") or {}).get("checks", []):
        if c.get("replaced"):
            continue
        med = c.get("median") or 0.0
        checks.append({"role": c.get("role"), "text": core_texts.check_role_text(c.get("role"), lang), "track": c.get("track"), "ok": bool(c.get("passed")),
                       "fits": c.get("ok") or 0, "measured": c.get("measured") or 0, "total": c.get("total") or len(c.get("points") or []), "tol": round((c.get("tol") or 0) * 1000),
                       "median": round(med * 1000, 1) if c.get("median") is not None else None, "why": core_texts.verify_reason_text(c, lang),
                       "points": [{"p": round(p["pct"] * 100, 2), "ms": round(p["offset"] * 1000, 1), "in": abs(p["offset"] - med) <= (c.get("tol") or 0)}
                                  for p in c.get("points") or [] if p.get("offset") is not None and p.get("counted", True)],
                       "jumps": [{"p": round(j["pct"] * 100, 1), "ms": round(j["size"] * 1000)} for j in c.get("jumps") or [] if j.get("consistent", True)]})
    return {"status": s["status"], "text": headline(d), "tempo": s["tempo"], "delay_ms": s["delay_ms"], "stretch": bool(s.get("stretch")),
            "tempo_name": core_texts.tempo_name(s["candidate"], lang) if s.get("candidate") and s.get("stretch") else "", "ref": s.get("ref"), "checks": checks,
            "added": [{"track": a["track"], "lang": a["lang"], "ok": bool(a["ok"]), "repaired": bool(a.get("repaired")), "text": core_texts.added_text(a, lang),
                       "error": core_texts.repair_error_text(a, lang), "unsure": a.get("unsure") or [],
                       "edits": [{"t": x["t"], "ms": x["frames"] * 32} for x in a.get("edits") or []]} for a in s.get("added") or []],
            "radar": s.get("radar") or [], "manual": s["status"] == core_dub.MANUAL, "maps": maps_view(d)}


def maps_view(d):
    """The parts of the film for the page, one entry for every track that was compared as a whole. A track that was not found has no parts."""
    s, lang = d.sync, texts.current
    used, out = bool(s.get("parts")), []
    checks = {x["track"]: x for x in s.get("checks") or []}
    for x in (s.get("whole") or {}).get("tracks") or []:
        m = Map.from_dict(x["map"])
        why = core_texts.map_reason_text(x["message"], lang) if x.get("message") else ""
        v = {"track": x["track"], "lang": x["lang"], "ok": x["status"] == core_parts.VERIFIED, "used": used, "via": x["via"], "text": core_texts.map_text(x["map"], lang, x["via"]), "why": why,
             "tempo": m.tempo, "parts": [], "pieces": [], "joins": [], "points": []}
        if m.parts:
            film = (d.info or {}).get("duration_good") or m.film
            fits = {p["part"]: p for p in (checks.get(x["track"]) or {}).get("parts", [])}
            v["parts"] = [{"a": p.a, "b": p.b, "delay": p.delay, "ok": fits.get(n, {}).get("ok"), "offset": fits.get(n, {}).get("offset")} for n, p in enumerate(m.parts)]
            v["pieces"] = [{"a": p.a, "b": p.b, "kind": p.kind} for p in core_compose.pieces(m, film, fill_of(d))]
            ask = {round(p["at"], 1) for p in (x.get("message") or {}).get("places") or []}
            v["joins"] = [{"a": j.a, "b": j.b, "missing": max(0.0, j.b - j.a), "extra": max(0.0, (j.d - j.c) / m.tempo), "step": m.parts[n + 1].delay - m.parts[n].delay, "by": j.by,
                           "range": max(0.0, (j.late or j.a) - (j.early or j.a)), "ask": round(j.a, 1) in ask} for n, j in enumerate(m.joins)]
            v["points"] = [{"p": round(c[0] / film * 100, 2), "ms": round(c[1] * 1000, 1), "q": c[2]} for p in m.parts for c in p.curve if c[2] >= core_parts.CLEAR]
        out.append(v)
    return out


def _count_parts(d):
    """How many pieces the dub is put together from, 0 = it is not."""
    w = (d.sync or {}).get("whole") or {}
    return max([len(x["map"]["parts"]) for x in w.get("tracks") or []] or [0]) if (d.sync or {}).get("parts") else 0


def view(d, job=None):
    """One row of the list."""
    st, why = state_of(d, job if job is not None and job.status in ACTIVE else None)
    info = d.info or {}
    out = {"id": d.id, "group": d.group_id, "name": d.name, "good": config.shown(d.good), "dub": config.shown(d.dub) if d.dub else "", "dub_name": os.path.basename(d.dub or ""),
           "state": st, "why": texts.tr("dub_why_" + why) if why else "", "why_code": why, "text": headline(d) if st not in ("reading", "error") and why not in ("no_audio", "nothing_added", "no_reference") else "", "error": d.error,
           "size": info.get("size", 0), "duration": info.get("duration_good", 0), "edited": bool(d.edited), "in_place": over(d),
           "job": {"id": job.id, "status": job.status, "reason": _job_reason(job)} if job is not None and job.status != "COMPLETED" else None,
           "out": os.path.basename(d.out_path) if d.out_path else "", "done_at": d.done_at, "stretch": bool((d.sync or {}).get("stretch")), "parts": _count_parts(d), "by": d.by or "",
           "repaired": any(a.get("repaired") for a in (d.sync or {}).get("added") or []),
           "poor": next((q["text"] for q in (quality_of(d, e) for e in d.plan or [] if e["include"]) if q and q["grade"] == "poor"), "")}
    out.update(summary(d) if d.plan else {"audio": [], "subs": []}, dub_name=os.path.basename(d.dub or ""))
    out["dub"], out["own"] = config.shown(d.dub) if d.dub else "", is_own(d)
    w = work_view(d.id)
    if w:
        out["work"] = w
    return out


def work_view(key):
    w = live.work.get(key)
    return {**progress_view(w), "what": w["what"], "step": _step(w)} if w and w.get("started") else None


def _job_reason(j):
    from .jobs import reason_text
    return reason_text(j.reason, j.detail) if j.reason else ""


def _step(w):
    s = w.get("step")
    return core_texts.step_text({"code": s["code"], **s.get("data", {})}, texts.current) if s else ""


def page():
    with read() as s:
        rows = s.query(Dub).order_by(Dub.group_id, Dub.pos, Dub.id).all()
        groups = {g.id: g for g in s.query(DubGroup).all()}
        ids = [d.job_id for d in rows if d.job_id]
        jobs = {j.id: j for i in range(0, len(ids), 500) for j in s.query(Job).filter(Job.id.in_(ids[i:i + 500])).all()}
    best = best_of(rows)
    films = [{**view(d, jobs.get(d.job_id)), "best": best.get(d.id, False)} for d in rows]
    for f in films:                                       # an episode whose dub is being looked for by sound: nothing to decide yet
        if f["state"] == "lone" and f["group"] in groups and groups[f["group"]].want:
            f["state"] = "pairing"
    def series(g):
        lone, files = open_ends([d for d in rows if d.group_id == g.id], g.spare)
        return {"id": g.id, "name": g.name, "spare": [{"path": p, "name": os.path.basename(p)} for p in g.spare or []], "set": bool(g.sample), "want": g.want or "", "error": g.error or "",
                "lone": len(lone) if files else 0, "work": work_view(f"g{g.id}")}
    return {"films": films, "groups": [series(g) for g in sorted(groups.values(), key=lambda g: -g.id)]}


def counts():
    with read() as s:
        rows = s.query(Dub).filter(Dub.done_at == 0).all()
        busy = {i for (i,) in s.query(Job.dub_id).filter(Job.status.in_(ACTIVE), Job.kind == "dub").all()}
        pairing = {i for (i,) in s.query(DubGroup.id).filter(DubGroup.want != "").all()}
    out = {"all": len(rows), "ready": 0, "check": 0, "measuring": 0}
    for d in rows:
        if d.id not in busy:
            st = state_of(d)[0]
            st = "measuring" if st == "reading" or st == "lone" and d.group_id in pairing else "check" if st in ("error", "new", "lone") else st
            if st in out:
                out[st] += 1
    return out


def detail(dub_id):
    with read() as s:
        d = s.get(Dub, dub_id)
        if d is None:
            return None
        job = s.get(Job, d.job_id) if d.job_id else None
        g = s.get(DubGroup, d.group_id) if d.group_id else None
        around = [i for (i,) in s.query(Dub.id).filter(Dub.group_id == d.group_id).order_by(Dub.pos).all()] if g else []
    o, info = d.opts or {}, d.info or {}
    out = out_path(d)
    folder = os.path.dirname(out) if out else ""

    def film(side):
        t, path = info.get("tracks_" + side) or {}, d.good if side == "good" else d.dub
        return {"path": config.shown(path), "duration": info.get("duration_" + side) or 0, "fps": round(info.get("fps_" + side) or 0, 3), "size": info.get("size" if side == "good" else "size_dub", 0),
                "audio": [{"idx": x["idx"], "lang": x["lang_raw"], "label": track_label({"kind": "audio", "t": x}), "title": x.get("title_raw") or ""} for x in t.get("audio", [])]} if path else None
    return {**view(d, job), "plan": [entry_view(e, d) for e in d.plan or []], "sync": sync_view(d), "films": [film("good"), film("dub")], "ref": reference(d),
            "series": {"id": g.id, "name": g.name, "films": around, "spare": [{"path": p, "name": os.path.basename(p)} for p in g.spare or []]} if g else None,
            "opts": {"hand": bool(o.get("hand")), "out_name": o.get("out_name") or "", "out_dir": o.get("out_dir") or "", "in_place": over(d), "trim": o.get("trim", True),
                     "chapters_good": o.get("chapters_good", settings.get("keep_chapters")), "chapters_dub": bool(o.get("chapters_dub")), "fill": fill_of(d)},
            "out_path": config.shown(out) if out else "", "out_exists": bool(out) and not over(d) and os.path.exists(out), "out_folder": config.shown(folder) if folder else "",
            "can_replace": bool(config.inside(d.good)) and d.good.lower().endswith(config.MEDIA_EXT), "decided": bool(d.decided), "finish": finish_view(d), "listened": bool(d.found), "tempos": TEMPOS}


def finish_view(d):
    """What will be done with the film at the end, by Settings."""
    f = finish_options(is_own(d))
    out = []
    if f.fallback:
        from trackforge_core.finish import FALLBACKS, fallback_specs
        inc = [dict(e["t"], mkv_id=n) for n, e in enumerate(d.plan or []) if e["include"] and e["kind"] == "audio"]
        specs = fallback_specs({"audio": inc}, {"tracks": [{"id": t["mkv_id"], "codec": t.get("profile", "")} for t in inc]}, f.fallback)
        out += [texts.tr("fin_fallback", s.track["lang_raw"], FALLBACKS[f.fallback][0].upper().replace("EAC3", "E-AC-3").replace("AC3", "AC-3"), s.bitrate[:-1]) for s in specs]
    subs = [e for e in d.plan or [] if e["include"] and e["kind"] == "subs"]
    if f.ass and any(e["t"].get("codec") in ("ass", "ssa") for e in subs):
        out.append(texts.tr("fin_ass"))
    for k, on in (("fin_forced", f.forced and subs), ("fin_subs", (f.dedup or f.empty) and subs), ("fin_clean", f.clean)):
        if on:
            out.append(texts.tr(k))
    return out
