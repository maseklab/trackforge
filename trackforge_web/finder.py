"""Looks for dubs: films of the library that have none against the files of the connected folders. Names, years, episodes and lengths say
most (trackforge_core.sources); where they do not, the sound of both is compared (trackforge_core.alike). Nothing is made by itself: the
user chooses from what was found, and the pair is then measured like any other."""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from trackforge_core import Cancelled, Ctx, ToolError
from trackforge_core import sources as core_sources
from trackforge_core import texts as core_texts
from trackforge_core.probe import get_duration, get_video_fps, probe_tracks

from . import config, dubs, live, logs, settings, texts, tools
from .db import Dub, Film, Hint, Source, read, write
from .proc import Proc, progress_view

EARS = 40                                    # pairs at most whose sound is compared in one search
SMALL = 30_000_000                           # bytes: samples and trailers


def wanted():
    """Languages of dubs the user looks for."""
    return [x for x in settings.langs() if x not in ("orig", "*")]


_without = {"key": None, "films": []}


def without():
    """Films of the library without a dub: [(path, seconds, [languages])]. The window asks every few seconds: a big library is read again only
    when something in it has changed."""
    langs = set(wanted())
    key = (live.revs()["library"], tuple(sorted(langs)))
    if _without["key"] == key:
        return _without["films"]
    with read() as s:
        rows = s.query(Film.path, Film.duration, Film.look).filter(Film.state != "error", Film.fixed_out == "", Film.quick.isnot(True)).all()
    out = []
    for path, seconds, look in rows:
        have = [a["lang"] for a in ((look or {}).get("tracks") or {}).get("audio", [])]
        if have and not langs & set(have):
            out.append((path, seconds or 0.0, have))
    _without.update(key=key, films=out)
    return out


class Search:
    """At most one search at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.view = {"running": False, "phase": "", "done": 0, "total": 0, "films": 0, "files": 0, "found": 0, "stopped": False, "finished": 0.0, "error": "", "work": None}

    def start(self, folders=None, ears=True):
        """folders: names of the connected folders (None = those with sources, and the library when there are none)."""
        with self.lock:
            if self.view["running"]:
                return False
            self.stop_flag.clear()
            self.view = {**Search().view, "running": True, "phase": "files"}
            threading.Thread(target=self._run, args=(folders, ears), name="finder", daemon=True).start()
            return True

    def stop(self):
        self.stop_flag.set()

    def state(self):
        w = self.view.get("work")
        return {**self.view, "work": {**progress_view(w), "step": core_texts.step_text({"code": w["step"]["code"], **w["step"].get("data", {})}, texts.current) if w.get("step") else ""}
                if w and w.get("started") else None}

    def _run(self, folders, ears):
        v = self.view
        try:
            tools.wait_ready(self.stop_flag)
            roots = self._roots(folders)
            logs.say("log_find_start", ", ".join(r["name"] for r in roots) or "–", src="dub")
            self._files(roots)
            if not self.stop_flag.is_set():
                self._compare(roots, ears)
        except Cancelled:
            pass
        except Exception as e:                            # the thread must never end without saying why
            v["error"] = str(e)[:300]
            logs.say("log_check_failed", str(e)[:300], level="error", src="dub")
        finally:
            v.update(running=False, stopped=self.stop_flag.is_set(), finished=time.time(), work=None)
            live.bump("dubs")
            logs.say("log_find_done", v["found"], v["films"], v["files"], src="dub")

    @staticmethod
    def _roots(names):
        own, more = config.folders(), config.folders(config.SOURCES)
        if names is None:
            return more or own
        return [r for r in [*more, *own] if r["name"] in names]

    def _files(self, roots):
        """Reads the headers of new and changed files."""
        v, todo = self.view, []
        for r in roots:
            seen, stack = {}, [r["path"]]
            while stack and not self.stop_flag.is_set():
                d = stack.pop()
                try:
                    with os.scandir(d) as it:
                        for e in it:
                            if e.is_dir(follow_symlinks=False):
                                if not r["self"] and not config.skipped_dir(e.name):
                                    stack.append(e.path)
                            elif e.name.lower().endswith(config.VIDEO_EXT) and e.is_file(follow_symlinks=False):
                                st = e.stat()
                                if st.st_size >= SMALL or os.environ.get("TRACKFORGE_FIND_SMALL"):
                                    seen[e.path] = st.st_size, st.st_mtime_ns
                except OSError as err:
                    logs.say("log_folder_unreadable", d, str(err)[:160], level="warn", src="dub")
            if self.stop_flag.is_set():
                return
            with read() as s:
                known = {x.path: (x.size, x.mtime_ns, x.error) for x in s.query(Source).filter(Source.folder == r["name"]).all()}
            new = [p for p, k in seen.items() if (*k, "") != known.get(p)]
            if not config.is_source(r["path"]):
                new = self._from_library(new, r["name"], seen)
            todo += [(p, r["name"], *seen[p]) for p in new]
            gone = [p for p in known if p not in seen]
            with write() as s:
                for i in range(0, len(gone), 500):
                    s.query(Source).filter(Source.path.in_(gone[i:i + 500])).delete()
        v.update(phase="read", total=len(todo), done=0)
        ctx = Ctx(tools=tools.get(), cancel=self.stop_flag.is_set)

        def look(row):
            path, folder, size, mtime_ns = row
            out = {"path": path, "folder": folder, "size": size, "mtime_ns": mtime_ns, "duration": 0.0, "fps": 0.0, "langs": [], "error": ""}
            try:
                t = probe_tracks(ctx, path, estimate=False)
                out.update(duration=get_duration(ctx, path) or 0.0, fps=get_video_fps(ctx, path) or 0.0, langs=sorted({a["lang_raw"] for a in t["audio"]}))
            except (ToolError, OSError, ValueError, RuntimeError) as e:
                out["error"] = str(e)[:200] or "?"
            return out
        with ThreadPoolExecutor(settings.get("check_threads")) as pool:
            for i in range(0, len(todo), 32):
                if self.stop_flag.is_set():
                    return
                rows = list(pool.map(look, todo[i:i + 32]))
                with write() as s:
                    have = {x.path: x for x in s.query(Source).filter(Source.path.in_([r["path"] for r in rows])).all()}
                    for r in rows:
                        x = have.get(r["path"]) or Source(path=r["path"])
                        for k, val in r.items():
                            setattr(x, k, val)
                        s.add(x)
                v["done"] = min(len(todo), i + len(rows))

    @staticmethod
    def _from_library(paths, folder, seen):
        """What the check of the library has read already; returns the files it does not know."""
        left = []
        for i in range(0, len(paths), 500):
            some = paths[i:i + 500]
            with read() as s:
                films = {f.path: f for f in s.query(Film).filter(Film.path.in_(some), Film.state != "error").all()}
            with write() as s:
                s.query(Source).filter(Source.path.in_(list(films))).delete()
                for p in some:
                    f = films.get(p)
                    if f is None or (f.size, f.mtime_ns) != seen[p] or not (f.look or {}).get("tracks"):
                        left.append(p)
                        continue
                    s.add(Source(path=p, folder=folder, size=f.size, mtime_ns=f.mtime_ns, duration=f.duration or 0.0, langs=sorted({a["lang"] for a in f.look["tracks"]["audio"]}), error=""))
        return left

    def _compare(self, roots, ears):
        """Names and lengths, then the ears for what is only a guess."""
        v = self.view
        v["phase"] = "names"
        names = [r["name"] for r in roots]
        with read() as s:
            files = [core_sources.File(x.path, x.duration or 0.0, x.fps or None, tuple(x.langs or ())) for x in s.query(Source).filter(Source.folder.in_(names), Source.error == "").all()]
            taken = {(g, d) for g, d in s.query(Dub.good, Dub.dub).filter(Dub.dub != "").all()}
        films = [core_sources.File(p, sec, None, tuple(langs)) for p, sec, langs in without()]
        v.update(films=len(films), files=len(files))
        found = [h for h in core_sources.suggest(films, files, wanted(), self._stopped) if (h.film, h.file) not in taken]
        sure, guess = [h for h in found if h.level == core_sources.LIKELY], [h for h in found if h.level != core_sources.LIKELY]
        self._save(sure, guess)
        if ears and guess and not self.stop_flag.is_set():
            v["phase"] = "ears"
            self._listen(sure, guess)

    def _stopped(self):
        if self.stop_flag.is_set():
            raise Cancelled()

    def _listen(self, sure, guess):
        """The best guesses are compared by sound: what is the same film becomes certain, the rest is no guess any more."""
        some = sorted(guess, key=lambda h: -h.score)[:EARS]
        rest = [h for h in guess if h not in some]
        films, files = sorted({h.film for h in some}), sorted({h.file for h in some})
        self.view["work"] = w = {"what": "pair"}
        p = Proc({"kind": "pair", "films": films, "dubs": files, "allowed": [[h.film, h.file] for h in some], "langs": wanted(), "whole": False}, os.path.join(config.TEMP, "find"), w)
        t = threading.Thread(target=p.follow, daemon=True)
        t.start()
        while t.is_alive():
            t.join(0.3)
            if self.stop_flag.is_set() and not p.why:
                p.cancel("cancel")
        r = p.result
        if r is None or r.get("outcome") != "ok":
            if not self.stop_flag.is_set():
                raise RuntimeError((r or {}).get("detail") or p.error() or "crashed")
            return
        heard = {(x["film"], x["dub"]): x for x in r["data"]["pairs"]}
        for h in some:
            x = heard.get((h.film, h.file))
            if x:
                h.level, h.tempo = "heard", x["tempo"]
        self._save(sure + [h for h in some if h.level == "heard"], rest)

    def _save(self, sure, guess):
        with write() as s:
            s.query(Hint).delete()
            for h in [*sure, *guess]:
                s.add(Hint(film=h.film, file=h.file, level=h.level, score=h.score, facts={"title": h.title, "year": h.year, "length": h.length, "tempo": h.tempo, "episode": h.episode}))
        self.view["found"] = len({h.film for h in sure})
        live.bump("dubs")


SEARCH = Search()


def page():
    """What the last search found, one entry for every film: {film, files: [{id, …}]}, and what can be searched."""
    with read() as s:
        rows = s.query(Hint).order_by(Hint.film, Hint.score.desc()).all()
        size = {x.path: (x.size, x.duration) for x in s.query(Source.path, Source.size, Source.duration).filter(Source.path.in_([h.file for h in rows][:5000])).all()} if rows else {}
    films = {}
    for h in rows:
        f = films.setdefault(h.film, {"film": config.shown(h.film), "name": os.path.basename(h.film), "folder": config.shown_dir(h.film), "files": []})
        b, sec = size.get(h.file, (0, 0.0))
        f["files"].append({"id": h.id, "file": config.shown(h.file), "name": os.path.basename(h.file), "level": h.level, "state": h.state or "", "size": b or 0, "duration": sec or 0.0, **(h.facts or {})})
    return {"search": SEARCH.state(), "films": list(films.values()), "without": len(without()), "langs": wanted(),
            "folders": [{"name": r["name"], "source": True} for r in config.folders(config.SOURCES)] + [{"name": r["name"], "source": False} for r in config.folders()]}


def add(ids):
    """Chosen pairs go to the page of dubs. Episodes of one folder become a series. Returns how many."""
    with read() as s:
        rows = [(h.id, h.film, h.file) for h in s.query(Hint).filter(Hint.id.in_(ids), Hint.state == "").all()]
    rows = [r for r in rows if os.path.isfile(r[1]) and os.path.isfile(r[2])]
    n = dubs.add_pairs([(film, file) for _i, film, file in rows])
    with write() as s:
        for h in s.query(Hint).filter(Hint.id.in_([r[0] for r in rows])).all():
            h.state = "added"
    live.bump("dubs")
    return n
