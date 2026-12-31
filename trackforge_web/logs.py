"""Log of the application: the last lines in memory, 30 days in a file, and the output of the container. The file is written by its
own thread, so a disk that does not answer never stops the server."""
import os
import queue
import threading
import time
from collections import deque

from . import config
from .texts import tr

KEEP_DAYS = 30
MEMORY = 3000
SEP = "\t"

_mem = deque(maxlen=MEMORY)
_lock = threading.Lock()
_q = queue.Queue(maxsize=20000)
_seq = 0
_thread = None
_dir = None


def _file(day):
    return os.path.join(_dir, f"trackforge-{day}.log")


def start():
    """Loads the end of the last file and starts the writing thread."""
    global _thread, _dir
    _dir = os.path.join(config.DATA, "logs")
    os.makedirs(_dir, exist_ok=True)
    with _lock:
        _mem.clear()
    for row in history(1)[-300:]:
        _remember(row["ts"], row["level"], row["src"], row["msg"], row["job"])
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_writer, name="log", daemon=True)
        _thread.start()


def _remember(ts, level, src, msg, job):
    global _seq
    with _lock:
        _seq += 1
        row = {"n": _seq, "ts": ts, "level": level, "src": src, "msg": msg, "job": job}
        _mem.append(row)
        return row


def add(msg, level="info", src="app", job=0):
    """One line. level: info | warn | error. src: app, check, job, security."""
    msg = " · ".join(x.strip() for x in str(msg).splitlines() if x.strip())
    row = _remember(time.time(), level, src, msg, int(job or 0))
    try:
        _q.put_nowait(row)
    except queue.Full:
        pass


def say(key, *args, level="info", src="app", job=0):
    add(tr(key, *args), level, src, job)


def _print(rows):
    """The same lines for "docker logs" and Portainer."""
    try:
        for r in rows:
            if r is not None:
                lev = "" if r["level"] == "info" else f" {r['level'].upper()}"
                print(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['ts']))}{lev} {r['msg']}", flush=True)
    except (OSError, ValueError):
        pass


def _writer():
    last_clean = 0.0
    while True:
        row = _q.get()
        rows = [row]
        while len(rows) < 500:
            try:
                rows.append(_q.get_nowait())
            except queue.Empty:
                break
        _print(rows)
        try:
            by_day = {}
            for r in rows:
                if r is None:
                    continue
                day = time.strftime("%Y-%m-%d", time.localtime(r["ts"]))
                by_day.setdefault(day, []).append(SEP.join((f"{r['ts']:.3f}", r["level"], r["src"], str(r["job"]), r["msg"].replace(SEP, " "))))
            for day, lines in by_day.items():
                with open(_file(day), "a", encoding="utf-8") as fh:
                    fh.write("\n".join(lines) + "\n")
            if time.time() - last_clean > 3600:
                last_clean = time.time()
                _clean()
        except OSError:
            pass
        finally:
            for _ in rows:
                _q.task_done()


def _clean():
    oldest = time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP_DAYS * 86400))
    for f in os.listdir(_dir):
        if f.startswith("trackforge-") and f.endswith(".log") and f[11:21] < oldest:
            os.remove(os.path.join(_dir, f))


def wait_written(timeout=5.0):
    end = time.time() + timeout
    while _q.unfinished_tasks and time.time() < end:
        time.sleep(0.02)


def tail(after=0):
    with _lock:
        return [r for r in _mem if r["n"] > after]


def last():
    with _lock:
        return _seq


def history(days, job=0):
    """Lines of the last days (or of one job) from the files, oldest first."""
    out, now = [], time.time()
    for back in range(int(days), -1, -1):
        p = _file(time.strftime("%Y-%m-%d", time.localtime(now - back * 86400)))
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    a = ln.rstrip("\n").split(SEP, 4)
                    if len(a) == 5 and a[3].isdigit():
                        ts = float(a[0])
                        if ts >= now - days * 86400 and (not job or int(a[3]) == job):
                            out.append({"n": 0, "ts": ts, "level": a[1], "src": a[2], "job": int(a[3]), "msg": a[4]})
        except (OSError, ValueError):
            continue
    return out


def clear():
    """Removes all lines, also from the files."""
    wait_written(2.0)
    with _lock:
        _mem.clear()
    for f in os.listdir(_dir):
        if f.startswith("trackforge-") and f.endswith(".log"):
            try:
                os.remove(os.path.join(_dir, f))
            except OSError:
                pass
