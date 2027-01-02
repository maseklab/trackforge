"""The queue. Every job runs in its own process (runner.py): its memory goes back to the system when it ends and an error in it
never stops the server. The rules are those of HB Cluster: an interrupted job returns to the top of the queue by itself and
after the third failure it ends as an error; only the unfinished files of the job are removed, never anything else."""
import os
import re
import shutil
import threading
import time

from sqlalchemy import func

from trackforge_core import texts as core_texts
from trackforge_core.context import PART_NAME

from . import bench, config, dubs, library, live, logs, reading, settings, texts, tools
from .db import ACTIVE, Dub, Film, Job, read, write
from .proc import Proc, progress_view

MAX_ATTEMPTS = 3
SUFFIX = {"cs": ".opraveno", "en": ".fixed"}
CLEAN_DAYS = 30


# --- adding -----------------------------------------------------------------------------------------
def out_name(path, lang):
    stem, ext = os.path.splitext(path)
    return stem + SUFFIX[lang] + ext


def free_name(path, lang):
    """The same for the page Tools, where one film can be repaired several times: film.fixed.mkv, film.fixed-2.mkv, …"""
    stem, ext = os.path.splitext(path)
    stem, n = re.sub(rf"(?:{'|'.join(re.escape(x) for x in SUFFIX.values())})(?:-\d+)?$", "", stem), 1
    while True:
        out = f"{stem}{SUFFIX[lang]}{'' if n == 1 else f'-{n}'}{ext}"
        if not os.path.exists(out):
            return out
        n += 1


def add_rows(rows, in_place=None):
    """Jobs of the page Tools: rows = [(film, {"fixes", "opts", "drop", "accept"})] (bench.prepare). Returns (added job ids, how many films have a job already)."""
    in_place = settings.get("in_place") if in_place is None else bool(in_place)
    added, twice = [], 0
    with write() as s:
        busy = {i for (i,) in s.query(Job.film_id).filter(Job.status.in_(ACTIVE), Job.film_id != 0).all()}
        pos = (s.query(func.max(Job.pos)).filter(Job.status.in_(ACTIVE)).scalar() or 0) + 1
        for f, w in rows:
            if f.id in busy:
                twice += 1
                continue
            j = Job(film_id=f.id, path=f.path, folder=f.folder, name=f.name, pos=pos, fixes=w["fixes"], opts=w["opts"], drop=w["drop"], accept=w["accept"], in_place=in_place,
                    created=time.time(), findings=bench.card(f, w), size_before=f.size)
            s.add(j)
            s.flush()
            added.append(j.id)
            busy.add(f.id)
            pos += 1
    if added:
        logs.say("log_jobs_added", len(added), src="job")
        live.bump("queue", "library")
        QUEUE.wake()
    return added, twice


def add(film_ids, in_place=None, fixes=None, confirm=False, drop=None):
    """Films into the queue. fixes None = everything found of what the user watches. confirm: the user agrees with the removal of shifted
    cores that the last run of the film proposed. drop: audio tracks to remove (only with one film; None = the found commentaries).
    Returns (added job ids, skipped {reason: count})."""
    in_place = settings.get("in_place") if in_place is None else bool(in_place)
    added, skipped = [], {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1
    wanted = settings.get("watch") if fixes is None else fixes
    with write() as s:
        busy = {i for (i,) in s.query(Job.film_id).filter(Job.status.in_(ACTIVE), Job.film_id != 0).all()}
        pos = (s.query(func.max(Job.pos)).filter(Job.status.in_(ACTIVE)).scalar() or 0) + 1
        films = {f.id: f for f in s.query(Film).filter(Film.id.in_(film_ids)).all()}
        for fid in film_ids:
            f = films.get(fid)
            if f is None:
                continue
            if fid in busy:
                skip("queued")
                continue
            can = [k for k, st in library.states(f).items() if st == "todo" or st == "check" and k == "dts" and confirm]
            if drop and len(film_ids) == 1 and "roles" not in can:
                can.append("roles")
            want = [k for k in can if k in wanted]
            if not want:
                skip("confirm" if f.dts == "check" and not confirm else "listen" if f.sync == "check" and "sync" in wanted else "read" if f.text == "check" and "text" in wanted else "nothing")
                continue
            j = Job(film_id=f.id, path=f.path, folder=f.folder, name=f.name, pos=pos, fixes=want, in_place=in_place, created=time.time(),
                    accept=list(f.proposals or []) if "dts" in want and confirm else [], findings=library.findings(f), size_before=f.size,
                    drop=[int(i) for i in drop] if drop and len(film_ids) == 1 and "roles" in want else None)
            s.add(j)
            s.flush()
            added.append(j.id)
            busy.add(fid)
            pos += 1
    if added:
        logs.say("log_jobs_added", len(added), src="job")
        live.bump("queue", "library")
        QUEUE.wake()
    return added, skipped


def add_text(film_id, in_place=None):
    """The text that was read (and put right) goes into the film, also when an older version of it is there already. Returns the id of the job."""
    with write() as s:
        f = s.get(Film, film_id)
        if f is None or not reading.ready(f) or s.query(Job.id).filter(Job.film_id == film_id, Job.status.in_(ACTIVE)).first():
            return 0
        f.texts = reading.change(f, "", ok=True)
        j = Job(film_id=f.id, path=f.path, folder=f.folder, name=f.name, pos=(s.query(func.max(Job.pos)).filter(Job.status.in_(ACTIVE)).scalar() or 0) + 1, fixes=["text"],
                in_place=settings.get("in_place") if in_place is None else bool(in_place), created=time.time(), findings=library.findings(f), size_before=f.size)
        s.add(j)
        s.flush()
        job_id = j.id
        library.judge(f, fresh=False)
    logs.say("log_jobs_added", 1, src="job")
    live.bump("queue", "library")
    QUEUE.wake()
    return job_id


def leave(film_ids, kind="dts"):
    """The user decides to leave shifted cores (or dubs, kind "sync") as they are: the films are not offered again until they are read once more."""
    if kind not in ("dts", "sync"):
        return 0
    with write() as s:
        busy = {i for (i,) in s.query(Job.film_id).filter(Job.status.in_(ACTIVE), Job.film_id != 0).all()}
        films = [f for f in s.query(Film).filter(Film.id.in_(film_ids)).all() if f.id not in busy and getattr(f, kind) in (("check",) if kind == "dts" else ("check", "todo"))]
        for f in films:
            setattr(f, kind, "kept")
            f.reason = " ".join([x for x in (f.reason or "").split() if not x.startswith(kind + ":")] + [kind + ":left"])
            f.state = library.state_of(library.states(f), f.fixed_at)
    if films:
        live.bump("library")
        logs.say("log_left", len(films), src="job")
    return len(films)


# --- running ----------------------------------------------------------------------------------------
class Running(Proc):
    """One job of the queue that runs now."""

    def __init__(self, job):
        self.id = job.id
        self.needs, self.writes = files_of(job)
        self.parts = list(job.parts or [])
        live.jobs[job.id] = {}
        super().__init__(task_of(job), os.path.join(config.TEMP, f"job_{job.id}"), live.jobs[job.id])

    def heard(self, kind, m):
        if kind == "part":
            self.parts.append(m["path"])
            _set(self.id, parts=list(self.parts))
        elif kind == "place":
            _set(self.id, placing=m)

    def hold(self, on):
        done = super().hold(on)
        if done:
            live.bump("queue")
        return done


def task_of(j):
    """What the process gets to do."""
    tool = (j.opts or {}).get("tool")
    if j.kind == "dub":
        task = dubs.task_of(j)
    else:
        task = {"kind": "fix", "path": j.path, "fixes": j.fixes, "in_place": j.in_place, "accept": j.accept or [], "out": (free_name if tool else out_name)(j.path, settings.get("lang")),
                **library.task_for(j.film_id, j.fixes, j.drop if not tool else j.drop or [])}
    if tool:
        with read() as s:
            f = s.get(Film, j.film_id)
        task.update(finish=bench.finish(f, j.opts).__dict__, strict=bool(j.opts.get("tracks") or j.opts.get("mark")))
    if (task.get("finish") or {}).get("text"):
        task["finish"]["text_to"] = reading.job_folder(j.id)
    return task


def files_of(j):
    """(files a job reads, files it writes), under names that are the same for the same file. Asks the disk, so nothing may be locked."""
    name = lambda p: os.path.normcase(os.path.realpath(p))  # noqa: E731
    needs = {name(p) for p in [j.path] + (dubs.sources(j) if j.kind == "dub" else []) if p}
    if j.in_place:
        return needs, {name(j.path)}
    if j.kind != "dub":
        return needs, {name((free_name if (j.opts or {}).get("tool") else out_name)(j.path, settings.get("lang")))}
    with read() as s:
        d = s.get(Dub, j.dub_id)
    out = dubs.out_path(d) if d is not None else ""
    return needs, {name(out)} if out else set()


def _set(job_id, **values):
    with write() as s:
        s.query(Job).filter(Job.id == job_id).update(values)


def _untouched(pl):
    """Is the film still the one from before the job? pl: placing; was: its size, time and number on the disk then (None = there was no such file)."""
    if "was" not in pl or pl["was"] is None:
        return False
    st = os.stat(pl["out"])
    return [st.st_size, st.st_mtime_ns, st.st_ino] == list(pl["was"])


def remove_parts(paths):
    """Unfinished files of a job. Only names the core gives to such files, only in connected folders. Returns those that could
    not be removed now (the folder is not connected) – the job remembers them."""
    left = []
    for p in paths or []:
        if not PART_NAME.match(os.path.basename(p)) or not config.inside(p):
            continue
        try:
            pieces = re.compile(re.escape(os.path.basename(p)[:-5]) + r"-\d{3}\.part")      # a film that is cut at the end is written in numbered pieces
            for name in os.listdir(os.path.dirname(p)) if os.path.isdir(os.path.dirname(p)) else ():
                if pieces.fullmatch(name):
                    os.remove(os.path.join(os.path.dirname(p), name))
            if os.path.exists(p):
                os.remove(p)
                logs.say("log_part_removed", os.path.basename(p), src="job")
            elif not config.alive(config.root_of(p)):
                left.append(p)
        except OSError as e:
            left.append(p)
            logs.say("log_part_left", p, str(e)[:160], level="warn", src="job")
    return left


class Queue:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = {}
        self.urgent = []                  # jobs the user wants right now
        self.aside = set()                # running jobs paused because of them; they go on by themselves
        self.ending = threading.Event()
        self._wake = threading.Event()
        self.thread = None

    def wake(self):
        self._wake.set()

    def start(self):
        self.ending.clear()
        shutil.rmtree(config.TEMP, ignore_errors=True)
        os.makedirs(config.TEMP, exist_ok=True)
        self.thread = threading.Thread(target=self._loop, name="queue", daemon=True)
        self.thread.start()

    def recover(self):
        """Jobs that ran when the server ended without saying so (power cut, a killed container)."""
        with read() as s:
            left = s.query(Job).filter(Job.status == "RUNNING").order_by(Job.pos.desc()).all()
        for j in left:
            pl = j.placing or {}
            if pl and not os.path.exists(pl["part"]) and os.path.exists(pl["out"]) and os.path.getsize(pl["out"]) == pl["size"] and not _untouched(pl):
                # the result had already got its name; only the answer was lost
                self._finish(j.id, {"outcome": "fixed", "out_path": pl["out"], "size_before": j.size_before, "size_after": pl["size"], "reason": ""})
                continue
            _set(j.id, parts=remove_parts(j.parts))
            self._failed(j.id, "interrupted", "")
            logs.say("log_job_interrupted", j.id, j.name, level="warn", src="job", job=j.id)

    def stop(self, wait_s=8.0):
        """The server ends: running jobs stop, clean up and return to the top of the queue; the attempt does not count."""
        self.ending.set()
        self.wake()
        with self.lock:
            runs = list(self.running.values())
        for r in runs:
            r.cancel("stop")
        self._gone(wait_s)
        if any(r.whole for r in runs):                    # a header is written in a moment, unless the disk sleeps
            for r in runs:
                r.settle(60.0)
            self._gone(3.0)                               # the process says how it ended
        for r in runs:
            r.kill()
        self._gone(1.0)

    def _gone(self, seconds):
        end = time.time() + seconds
        while self.running and time.time() < end:
            time.sleep(0.05)

    def _loop(self):
        cleaned = 0.0
        self.recover()
        while not self.ending.is_set():
            self._wake.wait(1.0)
            self._wake.clear()
            try:
                if time.time() - cleaned > 3600:
                    cleaned = time.time()
                    self._clean_old()
                self._now_over()
                while self._next():
                    pass
                self._now_over()
            except Exception as e:                        # a full disk or a busy database: try again in a moment
                logs.say("log_queue_failed", str(e)[:300], level="error", src="job")
                self.ending.wait(5)

    def _free(self):
        if self.ending.is_set() or not tools.ready.is_set():
            return False
        if self.urgent:                                   # right now: also when no more jobs are taken, and beside the ones set aside
            return len([i for i in self.running if i not in self.aside]) < settings.get("slots")
        return settings.get("intake") and len(self.running) < settings.get("slots")

    def now(self, ids):
        """These jobs right now: what runs is paused and goes on by itself when they are done."""
        with self.lock:
            self.urgent += [i for i in ids if i not in self.urgent and i not in self.running]
            for r in list(self.running.values()):
                if r.id not in ids and r.hold(True):
                    self.aside.add(r.id)
                    logs.say("log_job_aside", r.id, ", ".join(f"#{i}" for i in ids[:4]), src="job", job=r.id)
        self.wake()

    def _now_over(self):
        """When no urgent job is left, those set aside go on."""
        with self.lock:
            if self.urgent:
                wait = ["folder_away"]
                if self.aside and not [i for i in self.running if i not in self.aside]:
                    wait.append("same_film")              # the film is used by a job set aside because of this one: that one has to end first
                with read() as s:
                    left = {i for (i,) in s.query(Job.id).filter(Job.id.in_(self.urgent), Job.status == "WAITING", func.coalesce(Job.info, "").notin_(wait)).all()}
                self.urgent = [i for i in self.urgent if i in left]
            if self.aside and not self.urgent and not [i for i in self.running if i not in self.aside]:
                for i in self.aside:
                    if i in self.running:
                        self.running[i].hold(False)
                self.aside = set()

    def _pick(self):
        """The first waiting job whose folder is connected; the others wait for theirs, they do not fail one after another. A film that one job
        writes is not touched by another one at the same time. Reads the disk, so nothing may be locked here."""
        with read() as s:
            rows = s.query(Job).filter(Job.status == "WAITING").order_by(Job.pos, Job.id).all()
        if self.urgent:
            rows = [j for j in rows if j.id in self.urgent]
        with self.lock:
            runs = [(r.needs, r.writes) for r in self.running.values()]
        known, away, same, pick = {}, [], [], None
        for j in rows:
            root = config.root_of(j.path)
            if root not in known:
                known[root] = config.alive(root)
            if not known[root]:
                if j.info != "folder_away":
                    away.append(j.id)
                continue
            if runs:
                needs, writes = files_of(j)
                if any(writes & (n | w) or needs & w for n, w in runs):
                    if j.info != "same_film":
                        same.append(j.id)
                    continue
            pick = j.id
            if j.parts:
                _set(j.id, parts=remove_parts(j.parts))
            break
        if same:
            with write() as s:
                s.query(Job).filter(Job.id.in_(same)).update({"info": "same_film", "reason": ""}, synchronize_session=False)
            live.bump("queue")
        if away:
            with write() as s:
                s.query(Job).filter(Job.id.in_(away)).update({"info": "folder_away", "reason": ""}, synchronize_session=False)
            for root, ok in known.items():
                if not ok:
                    logs.say("log_folder_away", os.path.basename(root), level="warn", src="job")
            live.bump("queue")
        return pick

    def _next(self):
        pick = self._pick() if self._free() else None
        if pick is None:
            return False
        with self.lock:
            if not self._free():
                return False
            with write() as s:
                j = s.get(Job, pick)
                if j is None or j.status != "WAITING":     # the user changed it meanwhile
                    return True
                j.status, j.started, j.finished, j.parts, j.placing, j.reason, j.detail, j.result = "RUNNING", time.time(), 0.0, [], {}, "", "", {}
                s.flush()
                s.expunge(j)
            try:
                run = Running(j)
            except OSError as e:
                self._failed(j.id, "os_error", str(e)[:300])
                return False
            self.running[j.id] = run
            self.urgent = [i for i in self.urgent if i != j.id]
        logs.say("log_job_start", j.id, j.name, src="job", job=j.id)
        live.bump("queue", "library")
        threading.Thread(target=self._watch, args=(run, j.name), name=f"job-{j.id}", daemon=True).start()
        return True

    def _watch(self, run, name):
        try:
            run.follow()
            r = run.result
            if r is None or r.get("outcome") in ("cancelled", "error"):
                _set(run.id, parts=remove_parts(run.parts))
                shutil.rmtree(run.temp, ignore_errors=True)
            if r is None:
                if run.why == "stop":
                    self._back(run.id, "stopped")
                elif run.why == "cancel":
                    self._cancelled(run.id, name)
                else:
                    self._failed(run.id, "crashed", run.error())
            elif r["outcome"] == "cancelled":
                if run.why == "cancel":
                    self._cancelled(run.id, name)
                else:
                    self._back(run.id, "stopped")
            elif r["outcome"] == "error":
                self._failed(run.id, r.get("reason") or "os_error", r.get("detail") or "", r)
            else:
                self._finish(run.id, r)
        except Exception as e:
            logs.say("log_queue_failed", str(e)[:300], level="error", src="job", job=run.id)
        finally:
            with self.lock:
                self.running.pop(run.id, None)
                live.jobs.pop(run.id, None)
            live.bump("queue", "library", "done", "dubs")
            self.wake()

    # --- how a job ends ---
    def _top(self, s):
        return (s.query(func.min(Job.pos)).filter(Job.status.in_(("WAITING", "PAUSED"))).scalar() or 1.0) - 1

    def _back(self, job_id, info):
        """Back to the top of the queue; it was not the fault of the job."""
        with write() as s:
            j = s.get(Job, job_id)
            if j:
                j.status, j.info, j.pos, j.started, j.placing = "WAITING", info, self._top(s), 0.0, {}
        logs.say("log_job_back", job_id, src="job", job=job_id)

    def _cancelled(self, job_id, name):
        with write() as s:
            j = s.get(Job, job_id)
            if j:
                j.status, j.info, j.finished, j.placing = "CANCELLED", "", time.time(), {}
        logs.say("log_job_cancelled", job_id, name, level="warn", src="job", job=job_id)

    def _failed(self, job_id, reason, detail, result=None):
        """A failure: again from the top of the queue, after the third one it is an error. What cannot change by trying again
        (the result exists, no space, the film is gone) is an error at once."""
        final = reason.split(":")[-1] in ("output_exists", "no_space", "read_only", "replace_failed", "no_folder", "pair_gone", "pair_changed", "output_is_source", "repaired_gone", "track_map",
                                            "file_gone", "file_empty", "file_changed", "sync_check", "dub_silent", "empty_track") or \
            reason.startswith("check:")
        with read() as s:
            j = s.get(Job, job_id)
        if j is None:
            return
        need = [j.path] + dubs.sources(j) if j.kind == "dub" else [j.path]
        lost = [p for p in need if not os.path.exists(p)]
        gone = bool(lost)
        if any(not config.alive(config.root_of(p)) for p in lost):
            return self._back(job_id, "folder_away")      # the drive fell off; the job goes on when it is back
        with write() as s:
            j = s.get(Job, job_id)
            if j is None:
                return
            j.attempts += 1
            j.reason, j.detail, j.result, j.placing = reason, detail, result or {}, {}
            if gone:
                j.reason = "film_gone"
            if final or gone or j.attempts >= MAX_ATTEMPTS:
                j.status, j.finished, j.info = "ERROR", time.time(), ""
            else:
                j.status, j.info, j.pos, j.started = "WAITING", "interrupted" if reason == "interrupted" else "failed", self._top(s), 0.0
            name, reason, st = j.name, j.reason, j.status
        if reason != "interrupted" or st == "ERROR":
            logs.say("log_job_error" if st == "ERROR" else "log_job_again", job_id, name, reason_text(reason, detail), level="error" if st == "ERROR" else "warn",
                     src="job", job=job_id)
        live.bump("queue", "library", "done")

    def _finish(self, job_id, r):
        now = time.time()
        with write() as s:
            j = s.get(Job, job_id)
            if j is None:
                return
            held = live.jobs.get(job_id, {}).get("held", 0.0)
            j.status, j.finished, j.seconds = "COMPLETED", now, max(0.0, now - j.started - held) if j.started else 0.0
            j.outcome, j.reason, j.detail = r["outcome"], r.get("reason") or "", r.get("detail") or ""
            j.result = {k: r[k] for k in ("dts", "sync", "gap", "dub", "more") if r.get(k)}
            j.out_path, j.size_after, j.parts, j.placing, j.info = r.get("out_path") or "", r.get("size_after") or 0, [], {}, ""
            j.size_before = r.get("size_before") or j.size_before
            f = s.get(Film, j.film_id) if j.film_id else None
            name, in_place, fixed, kind, dub_id, out, fixes, opts = j.name, j.in_place, r["outcome"] == "fixed", j.kind, j.dub_id, j.out_path, j.fixes, j.opts or {}
            measured, heard = ((f.dubs or {}), library.heard_after(f.heard or {}, r)) if f is not None else ({}, {})
            if f is not None:
                _note_film(f, j, r, now)
            film_id = j.film_id
        if fixed:                                         # before the library looks at the film
            reading.keep(out, job_id)
            reading.touch(out)
        if kind == "dub":
            dubs.finished(dub_id, out)
            if fixed:
                library.look_new(out, (r.get("dub") or {}).get("sync") or "")
        elif fixed and not in_place and ("text" in fixes or opts.get("tool")):
            library.look_new(out)                         # so that its captions can be looked at, and the next tool can go on with it
        elif fixed and in_place:
            # the film on the disk is another one now: read it again, the list must show what is really there
            library.recheck([film_id])
            with write() as s:
                f = s.get(Film, film_id)
                if f is not None:
                    f.dubs = library.dubs_after(measured, r.get("sync") or {})
                    f.sync, f.dub = "", library.dub_state(f.look, f.dubs)
                    if heard:
                        f.heard = heard
                        library.judge(f, fresh=False)
                    _note_kept(f, r)
                    if opts.get("tool") in bench.BY_FACTS:
                        f.tried = bench.after(f, opts)
                        library.judge(f, fresh=False)
                    else:
                        _note_same(f, fixes)
                    f.fixed_at = now
                    f.state = library.state_of(library.states(f), f.fixed_at)
        logs.say("log_job_made" if kind == "dub" and fixed else "log_job_" + r["outcome"], job_id, name, src="job", job=job_id, level="info" if r["outcome"] in ("fixed", "nothing") else "warn")
        live.bump("queue", "library", "done")

    def _clean_old(self):
        if settings.get("auto_clean"):
            with write() as s:
                n = s.query(Job).filter(Job.status == "COMPLETED", Job.finished < time.time() - CLEAN_DAYS * 86400).delete()
            if n:
                live.bump("done")


def _note_kept(f, r):
    """Findings a check refused to repair stay as they are and are not offered again."""
    kept = (r.get("reason") or "").split()
    if any(k.startswith("dts:") for k in kept) and f.dts == "todo":
        f.dts = "kept"
    if any(k.startswith("gap:") for k in kept) and f.gap == "todo":
        f.gap = "kept"
    if any(k.startswith("sync:") for k in kept):          # what could not be confirmed waits for a person
        f.sync = "check" if "sync:own_unsure" in kept else "kept"
    if kept:
        f.reason = " ".join(kept)


def _note_same(f, fixes):
    """A finding that is there also after its repair (two subtitle tracks that only look alike by their labels, for example) is not offered
    again."""
    left = [k for k in fixes if k in library.LOOKS and getattr(f, k) == "todo"]
    for k in left:
        setattr(f, k, "kept")
    if left:
        f.reason = " ".join([x for x in (f.reason or "").split() if x.split(":")[0] not in left] + [f"{k}:same" for k in left])


def _note_film(f, j, r, now):
    """What the job says about the film it did not change."""
    opts = j.opts or {}
    if opts.get("tool") in bench.BY_FACTS:                # it did only what was chosen: other findings of the same kind stay
        if r["outcome"] == "fixed":
            f.fixed_at, f.fixed_out = now, "" if j.in_place else r.get("out_path") or ""
        elif r["outcome"] in ("nothing", "kept"):
            f.tried = sorted({*(f.tried or []), *bench.after(f, opts, done=False)})
        library.judge(f, fresh=False)
        return
    if r["outcome"] == "waiting":
        f.dts, f.proposals = "check", (r.get("dts") or {}).get("proposals") or []
    elif r["outcome"] == "kept":
        _note_kept(f, r)
    elif r["outcome"] in ("fixed", "nothing"):
        _note_kept(f, r)
        if r["outcome"] == "nothing":
            _note_same(f, j.fixes)
        for k in j.fixes:
            if getattr(f, k) in ("todo", "check") and not (k == "sync" and "sync:own_unsure" in f.reason):
                setattr(f, k, "")
        f.proposals = [] if "dts" in j.fixes else f.proposals
        if r["outcome"] == "fixed":
            f.fixed_at, f.fixed_out = now, "" if j.in_place else r.get("out_path") or ""
    f.state = library.state_of(library.states(f), f.fixed_at)


QUEUE = Queue()


# --- what the user can do with jobs -----------------------------------------------------------------
def act(ids, action):
    """cancel, freeze, unfreeze (running), pause, requeue, delete, now, top, up, down, bottom. Returns how many jobs changed."""
    n = 0
    if action in ("cancel", "freeze", "unfreeze"):
        with QUEUE.lock:
            runs = [QUEUE.running[i] for i in ids if i in QUEUE.running]
        for r in runs:
            if action == "cancel":
                r.cancel("cancel")
                n += 1
            else:
                n += bool(r.hold(action == "freeze"))
        rest = [i for i in ids if i not in [r.id for r in runs]]
        if action == "cancel" and rest:
            with write() as s:
                n += s.query(Job).filter(Job.id.in_(rest), Job.status.in_(("WAITING", "PAUSED"))).update(
                    {"status": "CANCELLED", "finished": time.time(), "info": ""}, synchronize_session=False)
    else:
        with write() as s:
            jobs = s.query(Job).filter(Job.id.in_(ids), Job.status != "RUNNING").order_by(Job.pos, Job.id).all()
            if action == "pause":
                for j in jobs:
                    if j.status == "WAITING":
                        j.status = "PAUSED"
                        n += 1
            elif action == "requeue":
                pos = QUEUE._top(s) - len(jobs)
                busy = {(f or 0, d or 0) for f, d in s.query(Job.film_id, Job.dub_id).filter(Job.status.in_(ACTIVE)).all()}
                for j in jobs:
                    if j.status == "PAUSED" or (j.status in ("CANCELLED", "ERROR") and (j.film_id or 0, j.dub_id or 0) not in busy):
                        if j.status != "PAUSED":             # a postponed job keeps its place, as in HB Cluster
                            j.pos = pos
                            pos += 1
                        j.status, j.info, j.attempts, j.reason, j.detail, j.finished = "WAITING", "", 0, "", "", 0.0
                        n += 1
            elif action == "delete":
                for j in jobs:
                    s.delete(j)
                    n += 1
            elif action in ("top", "bottom", "up", "down", "now"):
                n = _move(s, [j.id for j in jobs], "top" if action == "now" else action)
                if action == "now":
                    for j in jobs:
                        if j.status == "PAUSED":
                            j.status = "WAITING"
                    urgent = [j.id for j in jobs if j.status == "WAITING"]
    if n:
        live.bump("queue", "library", "done", "dubs")
        if action == "now":
            QUEUE.now(urgent)
        QUEUE.wake()
        if action in ("cancel", "pause", "requeue", "delete", "freeze", "unfreeze"):
            logs.say("log_act_" + action, n, ", ".join(f"#{i}" for i in ids[:8]) + (" …" if len(ids) > 8 else ""), src="job")
    return n


def _order(s):
    return [j for j in s.query(Job).filter(Job.status.in_(("WAITING", "PAUSED"))).order_by(Job.pos, Job.id).all()]


def _move(s, ids, how):
    rows = _order(s)
    old = [j.id for j in rows]
    pick = [i for i in old if i in set(ids)]
    if not pick:
        return 0
    rest = [i for i in old if i not in set(ids)]
    if how == "top":
        new = pick + rest
    elif how == "bottom":
        new = rest + pick
    else:
        new = old[:]
        for i in (pick if how == "up" else pick[::-1]):
            k = new.index(i)
            to = k - 1 if how == "up" else k + 1
            if 0 <= to < len(new) and new[to] not in pick:
                new[k], new[to] = new[to], new[k]
    return _renumber(rows, new)


def _renumber(rows, new):
    where = {i: n for n, i in enumerate(new, 1)}
    for j in rows:
        j.pos = float(where[j.id])
    return len(rows)


def reorder(ids):
    """The order after dragging: ids of the waiting jobs as the page shows them; jobs the page does not know stay behind."""
    with write() as s:
        rows = _order(s)
        known = {j.id for j in rows}
        new = [i for i in ids if i in known]
        new += [j.id for j in rows if j.id not in set(new)]
        n = _renumber(rows, new)
    live.bump("queue")
    return n


def change(job_id, in_place=None, fixes=None):
    """Edits a job that does not run."""
    with write() as s:
        j = s.get(Job, job_id)
        if j is None or j.status not in ("WAITING", "PAUSED", "CANCELLED", "ERROR"):
            return False
        if in_place is not None:
            j.in_place = bool(in_place)
        if fixes and j.kind != "dub" and not (j.opts or {}).get("tool"):
            f = s.get(Film, j.film_id)
            can = [k for k in settings.KINDS if (f is not None and getattr(f, k) in ("todo", "check")) or k in j.fixes]
            j.fixes = [k for k in can if k in fixes] or j.fixes
    live.bump("queue")
    return True


# --- what the pages show ----------------------------------------------------------------------------
def reason_text(reason, detail=""):
    out = []
    for c in (reason or "").split():
        if c.startswith("dts:"):
            out.append(core_texts.dts_reason_text(c[4:], texts.current))
        elif c.startswith("gap:"):
            out.append(core_texts.gap_reason_text(c[4:], texts.current))
        elif c.startswith("sync:"):
            out.append(core_texts.own_reason_text(c[5:], texts.current))
        elif c.startswith("mux:"):
            out.append(core_texts.mux_error_text(c[4:], detail, texts.current))
        elif c.startswith("check:"):
            out.append(core_texts.check_problem_text(c[6:], texts.current))
        else:
            out.append(texts.tr("why_" + c))
    return "; ".join(out)


def step_text(step):
    if not step:
        return ""
    return core_texts.step_text({"code": step["code"], **step.get("data", {})}, texts.current)


def job_view(j, full=False):
    v = live.jobs.get(j.id)
    d = {"id": j.id, "kind": j.kind or "fix", "film_id": j.film_id, "dub_id": j.dub_id or 0, "name": j.name, "folder": j.folder, "status": j.status, "fixes": j.fixes, "in_place": j.in_place,
         "tool": (j.opts or {}).get("tool") or "", "said": bench.said(j.opts), "confirmed": bool(j.accept), "found": j.findings or {}, "attempts": j.attempts, "info": j.info, "created": j.created, "started": j.started,
         "finished": j.finished, "seconds": j.seconds, "outcome": j.outcome, "reason": reason_text(j.reason, j.detail), "size_before": j.size_before,
         "size_after": j.size_after, "out_name": os.path.basename(j.out_path) if j.out_path else "", "by": j.by or ""}
    if v and j.status == "RUNNING":
        d.update(progress_view(v), step=step_text(v["step"]), aside=j.id in QUEUE.aside)
    if full:
        d.update(path=j.path, out_path=j.out_path, detail=j.detail, result=result_view(j.result or {}), confirmed_text=[
            core_texts.dts_proposal_text(p, texts.current) for p in j.accept or []], words=_words(j))
    return d


def _words(j):
    """The film whose subtitles this job has read, when somebody should look at some captions."""
    if j.outcome != "fixed" or not j.out_path:
        return None
    with read() as s:
        f = s.query(Film).filter(Film.path == j.out_path).first()
    n = reading.doubt(f.texts) if f is not None else 0
    return {"film": f.id, "doubt": n} if n else None


def result_view(r):
    """The result of a job in sentences, one per track."""
    lang, out = texts.current, {"dts": [], "gap": [], "more": []}
    out["more"] = core_texts.made_texts(r["dub"], lang) if r.get("dub") else core_texts.own_fixed_texts(r.get("sync") or {}, lang) + core_texts.finish_texts(
        (r.get("more") or {}).get("done"), lang)
    d, g = r.get("dts") or {}, r.get("gap") or {}
    if d:
        gone = {p["core"]["idx"] for p in d.get("pairs", [])} - {x["core"] for x in d.get("skipped", [])}
        for p in d.get("pairs", []):
            left = next((x for x in d.get("skipped", []) if x["core"] == p["core"]["idx"]), None)
            out["dts"].append({"ok": p["core"]["idx"] in gone and d.get("status") == "merged", "track": p["core"]["idx"], "lang": p["core"]["lang"],
                               "text": core_texts.dts_reason_text(left["reason"], lang) if left else texts.tr("res_core_removed")})
    for x in g.get("fixed", []):
        out["gap"].append({"ok": True, "track": x["idx"], "ms": x["gap_ms"], "text": core_texts.gap_method_text(x["method"], lang)})
    for x in g.get("kept", []):
        out["gap"].append({"ok": True, "track": x["idx"], "ms": x["gap_ms"], "text": core_texts.gap_method_text("keep", lang) if x["ac3_added"]
                           else texts.tr("res_original_stays")})
    return out


def queue_view():
    with read() as s:
        rows = s.query(Job).filter(Job.status != "COMPLETED").order_by(Job.pos, Job.id).all()
    n, out = 0, []
    for j in rows:
        d = job_view(j)
        if j.status in ("WAITING", "PAUSED"):
            n += 1
            d["no"] = n
        out.append(d)
    rank = {"RUNNING": 0, "WAITING": 1, "PAUSED": 1, "ERROR": 2, "CANCELLED": 2}
    out.sort(key=lambda d: (rank[d["status"]], d.get("no", 0), d["started"] if d["status"] == "RUNNING" else -d["finished"]))
    return out


def done_view(q="", sort="finished", desc=True, offset=0, limit=100):
    cols = {"finished": Job.finished, "id": Job.id, "name": func.lower(Job.name), "size": Job.size_after, "seconds": Job.seconds,
            "saved": Job.size_before - Job.size_after}
    with read() as s:
        x = s.query(Job).filter(Job.status == "COMPLETED")
        for w in (q or "").split():
            x = x.filter(Job.path.ilike("%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))
        total = x.count()
        col = cols.get(sort, Job.finished)
        rows = x.order_by(col.desc() if desc else col, Job.id.desc()).offset(max(0, offset)).limit(max(1, min(500, limit))).all()
        saved = s.query(func.sum(Job.size_before - Job.size_after)).filter(Job.status == "COMPLETED", Job.outcome == "fixed", Job.in_place.is_(True)).scalar() or 0
        every = s.query(func.count(Job.id)).filter(Job.status == "COMPLETED").scalar()
    return {"total": total, "all": every, "saved": int(saved), "rows": [job_view(j) for j in rows]}


def one(job_id):
    with read() as s:
        j = s.get(Job, job_id)
    return job_view(j, full=True) if j else None


def busy():
    """Work that an exchange for a newer version would interrupt: running jobs, measured films, a check of the library."""
    return numbers()["RUNNING"] + len(live.work) + (1 if library.CHECK.view.get("running") else 0)


def numbers():
    with read() as s:
        by = dict(s.query(Job.status, func.count(Job.id)).group_by(Job.status).all())
    return {k: by.get(k, 0) for k in ("WAITING", "PAUSED", "RUNNING", "ERROR", "CANCELLED", "COMPLETED")}
