"""One piece of long work in its own process (runner.py): its memory goes back to the system when it ends and an error in it never
stops the server. Used by the queue (jobs.py) and by the measuring of films (dubs.py)."""
import json
import os
import signal
import subprocess
import sys
import threading
import time

from . import config, tools, winproc


def children(pid):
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


WHOLE = 600.0                             # s: how long a header may be written before the process is killed even so (the disk does not answer)


def _signal(pids, sig):
    for p in pids:
        try:
            os.kill(p, sig)
        except OSError:
            pass


class Proc:
    """view: dictionary the pages read (progress 0..1, step, started, paused, held)."""

    def __init__(self, task, temp, view):
        self.why = ""                     # why it was stopped: cancel (the user) | stop (the server ends)
        self.result = None
        self.temp = temp
        self.err = b""
        self.paused = False
        self.whole = False                # a header is being written inside of a finished film: the process must not be killed now
        self.view = view
        view.update(progress=0.0, step="", started=time.time(), paused=False, held=0.0)
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(config.ROOT), os.environ.get("PYTHONPATH", "")]), "PYTHONUTF8": "1"}
        cmd, kw = [sys.executable, "-B", "-m", "trackforge_web.runner"], dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        if os.name == "nt":                               # the folder of the program must not be in use, an update moves it
            self.proc, self.job = winproc.popen(cmd, cwd=config.DATA, **kw)
        else:
            self.proc, self.job = subprocess.Popen(cmd, cwd=str(config.ROOT), start_new_session=True, **kw), None
        threading.Thread(target=self._errors, daemon=True).start()
        self._write(json.dumps({**task, "temp": temp, "tools": tools.get().to_dict()}, ensure_ascii=False))

    def _write(self, line):
        try:
            self.proc.stdin.write((line + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def _errors(self):
        for ln in self.proc.stderr:
            self.err = (self.err + ln)[-2000:]

    def error(self):
        return self.err.decode("utf-8", "replace").strip()[-400:]

    def heard(self, kind, m):
        """A message other than progress, step and result (part, place)."""

    def follow(self):
        """Reads what the process says until it ends."""
        for raw in self.proc.stdout:
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            t = m.pop("t", "")
            if t == "progress":
                self.view["progress"] = m["v"]
            elif t == "step":
                self.view["step"] = m
            elif t == "result":
                self.result = m
            elif t == "whole":
                self.whole = bool(m["on"])
            else:
                self.heard(t, m)
        self.proc.wait()
        if self.job:
            self.job.close()

    def cancel(self, why):
        self.why = self.why or why
        self.hold(False)
        self._write("cancel")
        t = threading.Thread(target=self._end, args=(20.0,), daemon=True)      # must not keep the server from ending
        t.start()

    def _end(self, wait):
        try:
            self.proc.wait(wait)
        except subprocess.TimeoutExpired:
            self.settle(WHOLE)
            self.kill()

    def settle(self, seconds):
        """Waits until the process has ended or no header is being written any more."""
        end = time.time() + seconds
        while self.whole and self.proc.poll() is None and time.time() < end:
            time.sleep(0.05)

    def kill(self):
        if self.proc.poll() is None:
            if self.job:
                self.job.kill()
            else:
                _signal(children(self.proc.pid) + [self.proc.pid], signal.SIGKILL)

    def hold(self, on):
        """Pauses the process with its tools, or lets it go on."""
        v = self.view
        if on == self.paused or self.proc.poll() is not None:
            return False
        kids = [] if self.job else children(self.proc.pid)
        if on:
            if self.job:
                self.job.pause(True)
            else:
                _signal([self.proc.pid] + kids[::-1], signal.SIGSTOP)
            v["hold_from"] = time.time()
        else:
            if self.job:
                self.job.pause(False)
            else:
                _signal(kids + [self.proc.pid], signal.SIGCONT)
            v["held"] += time.time() - v.pop("hold_from", time.time())
        self.paused = v["paused"] = on
        return True


def progress_view(v):
    """Progress of one process ready for a page."""
    held = v["held"] + (time.time() - v["hold_from"] if v.get("hold_from") else 0.0)
    el, p = max(0.0, time.time() - v["started"] - held), v["progress"]
    return {"progress": round(p * 100, 1), "elapsed": round(el), "paused": v["paused"], "eta": round(el * (1 - p) / p) if p > 0.04 and el > 5 else 0}
