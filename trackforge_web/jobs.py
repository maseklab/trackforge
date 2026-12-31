"""The queue. Every job runs in its own process (runner.py): its memory goes back to the system when it ends and an error in it
never stops the server. The rules are those of HB Cluster: an interrupted job returns to the top of the queue by itself and
after the third failure it ends as an error; only the unfinished files of the job are removed, never anything else."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from sqlalchemy import func

from trackforge_core import texts as core_texts

from . import config, library, live, logs, settings, texts, tools
from .db import ACTIVE, Film, Job, read, write

MAX_ATTEMPTS = 3
PART_RE = re.compile(r"^_(tf|gap|dts|move)_tmp_[0-9a-f]{8}\.part$")
SUFFIX = {"cs": ".opraveno", "en": ".fixed"}
CLEAN_DAYS = 30


# --- adding -----------------------------------------------------------------------------------------
def out_name(path, lang):
    stem, ext = os.path.splitext(path)
    return stem + SUFFIX[lang] + ext


def add(film_ids, in_place=None, fixes=None, confirm=False):
    """Films into the queue. fixes None = everything found. confirm: the user agrees with the removal of shifted cores that the
    last run of the film proposed. Returns (added job ids, skipped {reason: count})."""
    in_place = settings.get("in_place") if in_place is None else bool(in_place)
    added, skipped = [], {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1
    with write() as s:
        busy = {i for (i,) in s.query(Job.film_id).filter(Job.status.in_(ACTIVE)).all()}
        pos = (s.query(func.max(Job.pos)).filter(Job.status.in_(ACTIVE)).scalar() or 0) + 1
        films = {f.id: f for f in s.query(Film).filter(Film.id.in_(film_ids)).all()}
        for fid in film_ids:
            f = films.get(fid)
            if f is None:
                continue
            if fid in busy:
                skip("queued")
                continue
            can = [k for k, st in (("dts", f.dts), ("gap", f.gap)) if st == "todo" or (st == "check" and confirm)]
            want = [k for k in can if fixes is None or k in fixes]
            if not want:
                skip("confirm" if f.dts == "check" and not confirm else "nothing")
                continue
            j = Job(film_id=f.id, path=f.path, folder=f.folder, name=f.name, pos=pos, fixes=want, in_place=in_place, created=time.time(),
                    accept=list(f.proposals or []) if "dts" in want and confirm else [], findings=library.findings(f), size_before=f.size)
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


def leave(film_ids):
    """The user decides to leave shifted cores as they are: the films are not offered again until they are read once more."""
    with write() as s:
        busy = {i for (i,) in s.query(Job.film_id).filter(Job.status.in_(ACTIVE)).all()}
        films = [f for f in s.query(Film).filter(Film.id.in_(film_ids), Film.dts == "check").all() if f.id not in busy]
        for f in films:
            f.dts, f.reason = "kept", " ".join([x for x in (f.reason or "").split() if not x.startswith("dts:")] + ["dts:left"])
            f.state = library.state_of(f.gap, f.dts, f.fixed_at)
    if films:
        live.bump("library")
        logs.say("log_left", len(films), src="job")
    return len(films)


# --- running ----------------------------------------------------------------------------------------
def _children(pid):
    """All processes under pid (Linux), the deepest first."""
    kids = {}
    for d in os.listdir("/proc") if os.path.isdir("/proc") else ():
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat", encoding="utf-8", errors="replace") as fh:
                    ppid = int(fh.read().rsplit(")", 1)[1].split()[1])
                kids.setdefault(ppid, []).append(int(d))
            except (OSError, ValueError, IndexError):
                continue
    out, todo = [], [pid]
    while todo:
        for k in kids.get(todo.pop(), []):
            out.append(k)
            todo.append(k)
    return out[::-1]


def _signal(pids, sig):
    for p in pids:
        try:
            os.kill(p, sig)
        except OSError:
            pass


class Running:
    """One job that runs now."""

    def __init__(self, job):
        self.id = job.id
        self.why = ""                     # cancel (the user) | stop (the server ends)
        self.result = None
        self.parts = list(job.parts or [])
        self.temp = os.path.join(config.TEMP, f"job_{job.id}")
        self.err = b""
        self.paused = False
        lang = settings.get("lang")
        self.task = {"path": job.path, "fixes": job.fixes, "in_place": job.in_place, "accept": job.accept or [], "out": out_name(job.path, lang),
                     "temp": self.temp, "tools": tools.get().to_dict()}
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(config.ROOT), os.environ.get("PYTHONPATH", "")]), "PYTHONUTF8": "1"}
        self.proc = subprocess.Popen([sys.executable, "-B", "-m", "trackforge_web.runner"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, cwd=str(config.ROOT), start_new_session=os.name == "posix")
        live.jobs[self.id] = {"progress": 0.0, "step": "", "started": time.time(), "paused": False, "held": 0.0}
        threading.Thread(target=self._errors, daemon=True).start()
        self._write(json.dumps(self.task, ensure_ascii=False))

    def _write(self, line):
        try:
            self.proc.stdin.write((line + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def _errors(self):
        for ln in self.proc.stderr:
            self.err = (self.err + ln)[-2000:]

    def follow(self):
        """Reads what the process says until it ends."""
        for raw in self.proc.stdout:
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            t, v = m.pop("t", ""), live.jobs.get(self.id, {})
            if t == "progress":
                v["progress"] = m["v"]
            elif t == "step":
                v["step"] = m
            elif t == "part":
                self.parts.append(m["path"])
                _set(self.id, parts=list(self.parts))
            elif t == "place":
                _set(self.id, placing=m)
            elif t == "result":
                self.result = m
        self.proc.wait()

    def cancel(self, why):
        self.why = self.why or why
        self.hold(False)
        self._write("cancel")
        t = threading.Timer(20.0, self.kill)
        t.daemon = True                                   # must not keep the server from ending
        t.start()

    def kill(self):
        if self.proc.poll() is None:
            _signal(_children(self.proc.pid) + [self.proc.pid], signal.SIGKILL if os.name == "posix" else signal.SIGTERM)

    def hold(self, on):
        """Pauses the process with its tools, or lets it go on."""
        v = live.jobs.get(self.id)
        if os.name != "posix" or on == self.paused or v is None or self.proc.poll() is not None:
            return False
        kids = _children(self.proc.pid)
        if on:
            _signal([self.proc.pid] + kids[::-1], signal.SIGSTOP)
            v["hold_from"] = time.time()
        else:
            _signal(kids + [self.proc.pid], signal.SIGCONT)
            v["held"] += time.time() - v.pop("hold_from", time.time())
        self.paused = v["paused"] = on
        live.bump("queue")
        return True


def _set(job_id, **values):
    with write() as s:
        s.query(Job).filter(Job.id == job_id).update(values)


def remove_parts(paths):
    """Unfinished files of a job. Only names the core gives to such files, only in connected folders. Returns those that could
    not be removed now (the folder is not connected) – the job remembers them."""
    left = []
    for p in paths or []:
        if not PART_RE.match(os.path.basename(p)) or not config.inside(p):
            continue
        try:
            os.remove(p)
            logs.say("log_part_removed", os.path.basename(p), src="job")
        except FileNotFoundError:
            if not config.alive(config.root_of(p)):
                left.append(p)
        except OSError as e:
            left.append(p)
            logs.say("log_part_left", p, str(e)[:160], level="warn", src="job")
    return left


class Queue:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = {}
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
            if pl and not os.path.exists(pl["part"]) and os.path.exists(pl["out"]) and os.path.getsize(pl["out"]) == pl["size"]:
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
        end = time.time() + wait_s
        while self.running and time.time() < end:
            time.sleep(0.05)
        for r in runs:
            r.kill()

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
                while self._next():
                    pass
            except Exception as e:                        # a full disk or a busy database: try again in a moment
                logs.say("log_queue_failed", str(e)[:300], level="error", src="job")
                self.ending.wait(5)

    def _free(self):
        return not self.ending.is_set() and settings.get("intake") and tools.ready.is_set() and len(self.running) < settings.get("slots")

    def _pick(self):
        """The first waiting job whose folder is connected; the others wait for theirs, they do not fail one after another.
        Reads the disk, so nothing may be locked here."""
        with read() as s:
            rows = s.query(Job.id, Job.path, Job.info, Job.parts).filter(Job.status == "WAITING").order_by(Job.pos, Job.id).all()
        known, away, pick = {}, [], None
        for i, path, info, parts in rows:
            root = config.root_of(path)
            if root not in known:
                known[root] = config.alive(root)
            if known[root]:
                pick = i
                if parts:
                    _set(i, parts=remove_parts(parts))
                break
            if info != "folder_away":
                away.append(i)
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
                    self._failed(run.id, "crashed", run.err.decode("utf-8", "replace").strip()[-400:])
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
            live.bump("queue", "library", "done")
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
        final = reason.split(":")[-1] in ("output_exists", "no_space", "read_only", "replace_failed")
        with read() as s:
            j = s.get(Job, job_id)
        if j is None:
            return
        gone = not os.path.exists(j.path)
        if gone and not config.alive(config.root_of(j.path)):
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
            j.outcome, j.reason, j.detail, j.result = r["outcome"], r.get("reason") or "", r.get("detail") or "", {"dts": r.get("dts"), "gap": r.get("gap")}
            j.out_path, j.size_after, j.parts, j.placing, j.info = r.get("out_path") or "", r.get("size_after") or 0, [], {}, ""
            j.size_before = r.get("size_before") or j.size_before
            f = s.get(Film, j.film_id)
            name, in_place, fixed = j.name, j.in_place, r["outcome"] == "fixed"
            if f is not None:
                _note_film(f, j, r, now)
            film_id = j.film_id
        if fixed and in_place:
            # the film on the disk is another one now: read it again, the list must show what is really there
            library.recheck([film_id])
            with write() as s:
                f = s.get(Film, film_id)
                if f is not None:
                    _note_kept(f, r)
                    f.fixed_at = now
                    f.state = library.state_of(f.gap, f.dts, f.fixed_at)
        logs.say("log_job_" + r["outcome"], job_id, name, src="job", job=job_id, level="info" if r["outcome"] in ("fixed", "nothing") else "warn")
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
    if kept:
        f.reason = " ".join(kept)


def _note_film(f, j, r, now):
    """What the job says about the film it did not change."""
    if r["outcome"] == "waiting":
        f.dts, f.proposals = "check", (r.get("dts") or {}).get("proposals") or []
    elif r["outcome"] == "kept":
        _note_kept(f, r)
    elif r["outcome"] in ("fixed", "nothing"):
        _note_kept(f, r)
        for k in j.fixes:
            if getattr(f, k) in ("todo", "check"):
                setattr(f, k, "")
        f.proposals = [] if "dts" in j.fixes else f.proposals
        if r["outcome"] == "fixed":
            f.fixed_at, f.fixed_out = now, "" if j.in_place else r.get("out_path") or ""
    f.state = library.state_of(f.gap, f.dts, f.fixed_at)


QUEUE = Queue()


# --- what the user can do with jobs -----------------------------------------------------------------
def act(ids, action):
    """cancel, freeze, unfreeze (running), pause, requeue, delete, top, up, down, bottom. Returns how many jobs changed."""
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
                busy = {f for (f,) in s.query(Job.film_id).filter(Job.status.in_(ACTIVE)).all()}
                for j in jobs:
                    if j.status == "PAUSED" or (j.status in ("CANCELLED", "ERROR") and j.film_id not in busy):
                        if j.status != "PAUSED":             # a postponed job keeps its place, as in HB Cluster
                            j.pos = pos
                            pos += 1
                        j.status, j.info, j.attempts, j.reason, j.detail, j.finished = "WAITING", "", 0, "", "", 0.0
                        n += 1
            elif action == "delete":
                for j in jobs:
                    s.delete(j)
                    n += 1
            elif action in ("top", "bottom", "up", "down"):
                n = _move(s, [j.id for j in jobs], action)
    if n:
        live.bump("queue", "library", "done")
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
        if fixes:
            f = s.get(Film, j.film_id)
            can = [k for k in ("dts", "gap") if (f is not None and getattr(f, k) in ("todo", "check")) or k in j.fixes]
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
        else:
            out.append(texts.tr("why_" + c))
    return "; ".join(out)


def step_text(step):
    if not step:
        return ""
    return core_texts.step_text({"code": step["code"], **step.get("data", {})}, texts.current)


def job_view(j, full=False):
    v = live.jobs.get(j.id)
    d = {"id": j.id, "film_id": j.film_id, "name": j.name, "folder": j.folder, "status": j.status, "fixes": j.fixes, "in_place": j.in_place,
         "confirmed": bool(j.accept), "found": j.findings or {}, "attempts": j.attempts, "info": j.info, "created": j.created, "started": j.started,
         "finished": j.finished, "seconds": j.seconds, "outcome": j.outcome, "reason": reason_text(j.reason, j.detail), "size_before": j.size_before,
         "size_after": j.size_after, "out_name": os.path.basename(j.out_path) if j.out_path else ""}
    if v and j.status == "RUNNING":
        held = v["held"] + (time.time() - v["hold_from"] if v.get("hold_from") else 0.0)
        el = max(0.0, time.time() - v["started"] - held)
        p = v["progress"]
        d.update(progress=round(p * 100, 1), step=step_text(v["step"]), elapsed=round(el), paused=v["paused"],
                 eta=round(el * (1 - p) / p) if p > 0.04 and el > 5 else 0)
    if full:
        d.update(path=j.path, out_path=j.out_path, detail=j.detail, result=result_view(j.result or {}), confirmed_text=[
            core_texts.dts_proposal_text(p, texts.current) for p in j.accept or []])
    return d


def result_view(r):
    """The result of a job in sentences, one per track."""
    lang, out = texts.current, {"dts": [], "gap": []}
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


def numbers():
    with read() as s:
        by = dict(s.query(Job.status, func.count(Job.id)).group_by(Job.status).all())
    return {k: by.get(k, 0) for k in ("WAITING", "PAUSED", "RUNNING", "ERROR", "CANCELLED", "COMPLETED")}
