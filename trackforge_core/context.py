"""Runtime context of the core: tool paths, cancellation, progress and events.

The core never reads any application's configuration. Whoever calls it (the desktop app, the command line,
HB Cluster) passes the tool paths and callbacks in a Ctx object.
"""
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


PART_NAME = re.compile(r"^_[a-z0-9]+_tmp_[0-9a-f]{8}(-\d{3})?\.part$")
part_hook = None                  # function(path): told about every unfinished file, so that it can be removed after a crash


def part_path(folder, tag):
    """Name for a film that is still being written next to its final place. Not .mkv, so Plex, Radarr and others do not take
    an unfinished file into their library."""
    path = os.path.join(folder, f"_{tag}_tmp_{uuid.uuid4().hex[:8]}.part")
    if part_hook:
        part_hook(path)
    return path


class Cancelled(Exception):
    """The caller asked to stop (Ctx.cancel returned True). Running tools are killed."""


class ToolError(Exception):
    """A tool (FFmpeg, MKVToolNix) failed. The message has the same form as in the desktop app since v35."""

    def __init__(self, returncode, stderr="", stdout=""):
        self.returncode = returncode
        self.stderr = stderr or ""
        self.stdout = stdout or ""
        detail = self.stderr.strip() if self.stderr.strip() else self.stdout.strip()
        super().__init__(f"Proces selhal s kódem {returncode}:\n{detail[-500:]}")


@dataclass
class Tools:
    """Paths to the external tools. Empty or missing values fall back to the name on PATH."""
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    mkvmerge: str = "mkvmerge"
    mkvextract: str = "mkvextract"
    mkvpropedit: str = "mkvpropedit"

    @classmethod
    def find(cls, **paths):
        """Tools from explicit paths, otherwise found on PATH (otherwise the bare name)."""
        out = {}
        for name in ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract", "mkvpropedit"):
            out[name] = paths.get(name) or shutil.which(name) or name
        return cls(**out)

    def to_dict(self):
        return asdict(self)


def _own_group():
    """Linux: a tool gets its own process group. MKVToolNix of the tool set is packed in a small starter that runs the
    program as its child, and stopping only the starter would leave the program writing on."""
    return {"start_new_session": True} if os.name == "posix" else {}


def _stop(proc):
    """Stops a tool together with its children. MKVToolNix on Linux politely first, so that its starter removes the files
    it unpacked; the rest at once."""
    if os.name != "posix":
        proc.kill()
        return
    if os.path.basename(str(proc.args[0])).startswith("mkv"):
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            end = time.time() + 2.0
            while proc.poll() is None and time.time() < end:
                time.sleep(0.02)
        except OSError:
            pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)             # also a child that outlived its starter
    except OSError:
        pass


def ok_codes_for(cmd):
    """MKVToolNix returns 1 = warning (result is fine). FFmpeg and the rest return 1 = ERROR."""
    exe = os.path.basename(str(cmd[0])).lower()
    return (0, 1) if exe.startswith("mkv") else (0,)


def named(cmd):
    """MKVToolNix takes an argument that begins with @ for a file with options: a film of such a name (given without its folder) gets the folder in front."""
    if not os.path.basename(str(cmd[0])).lower().startswith("mkv"):
        return cmd
    return [os.path.join(os.curdir, x) if isinstance(x, str) and x.startswith("@") and os.path.exists(x) else x for x in cmd]


def writes_in_place(cmd):
    """mkvpropedit rewrites the header inside of a finished film. Stopped in the middle it could leave the film damaged, so it
    is never stopped: it takes a moment and a cancellation waits for it (HB-004)."""
    return os.path.splitext(os.path.basename(str(cmd[0])))[0].lower() == "mkvpropedit"


class Ctx:
    """What one run of the core gets from its caller.

    tools      Tools (paths)
    cancel     function without arguments; True = stop as soon as possible (raises Cancelled)
    progress   function(fraction 0..1) – optional
    on_event   function(event dict) – structured protocol (code + numbers); the caller turns it into text
    collect    keep events in self.events (the command line writes them into the JSON)
    temp_dir   folder for temporary files (None = system temp)
    workers    upper limit of parallel jobs (None = as in the desktop app)
    """

    def __init__(self, tools=None, cancel=None, progress=None, on_event=None, collect=False, temp_dir=None,
                 workers=None, creationflags=None):
        self.tools = tools if tools is not None else Tools.find()
        self._cancel = cancel
        self._progress = progress
        self._on_event = on_event
        self.collect = collect
        self.events = []
        self.temp_dir = temp_dir or None
        self.workers = workers
        self.creationflags = CREATE_NO_WINDOW if creationflags is None else creationflags
        self._lock = threading.Lock()
        self._procs = set()
        self.on_whole = None      # called with True and False around a tool that must not be stopped (writes_in_place)

    # --- cancellation -----------------------------------------------------------------------------
    def cancelled(self):
        try:
            return bool(self._cancel and self._cancel())
        except Exception:
            return False

    def check(self):
        if self.cancelled():
            raise Cancelled()

    def kill_all(self):
        with self._lock:
            procs = list(self._procs)
        for p in procs:
            try:
                _stop(p)
            except Exception:
                pass

    # --- progress and events ------------------------------------------------------------------------
    _span = (0.0, 1.0)

    def progress(self, fraction):
        if self._progress:
            try:
                lo, hi = self._span
                self._progress(lo + (hi - lo) * max(0.0, min(1.0, float(fraction))))
            except Exception:
                pass

    @contextmanager
    def span(self, lo, hi):
        """Inside the block progress(0..1) means this part of the whole. Can be nested; for one job at a time."""
        old = self._span
        a, b = old
        self._span = (a + (b - a) * lo, a + (b - a) * hi)
        try:
            yield
        finally:
            self._span = old

    def watch_output(self, path, expected):
        """tick for run(): progress by the size of the file a tool writes."""
        def tick():
            if expected > 0 and os.path.exists(path):
                self.progress(min(0.99, os.path.getsize(path) / expected))
        return tick

    def watch_ffmpeg(self, path, duration):
        """tick for run(): progress from the file FFmpeg writes with -progress PATH."""
        def tick():
            if duration > 0 and os.path.exists(path):
                with open(path, "rb") as fh:
                    fh.seek(max(0, os.path.getsize(path) - 2000))
                    seen = re.findall(rb"out_time_us=(\d+)", fh.read())
                if seen:
                    self.progress(min(0.99, int(seen[-1]) / 1e6 / duration))
        return tick

    @staticmethod
    def _tick(tick):
        """Progress is only information: an error in it never stops the work."""
        if tick:
            try:
                tick()
            except Exception:
                pass

    def emit(self, code, level="info", **data):
        ev = {"code": code, "level": level}
        ev.update(data)
        if self.collect:
            with self._lock:
                self.events.append(ev)
        if self._on_event:
            self._on_event(ev)
        return ev

    # --- running tools ------------------------------------------------------------------------------
    def run(self, cmd, text=True, ok_codes=None, timeout=None, cwd=None, tick=None):
        """Runs a tool: cancel kills it (but see writes_in_place), a bad return code raises ToolError.
        Returns stdout (str when text=True, else bytes). tick: called about twice a second while the tool runs."""
        self.check()
        kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=self.creationflags, cwd=cwd,
                  **_own_group())                         # FFmpeg takes what comes to its standard input for keys: it must not see ours
        if text:
            kw.update(text=True, encoding="utf-8", errors="ignore")
        proc = subprocess.Popen(named(cmd), **kw)
        whole = writes_in_place(cmd)
        with self._lock:
            if not whole:
                self._procs.add(proc)
        started = time.time()
        if whole and self.on_whole:
            self.on_whole(True)
        try:
            while True:
                if not whole and self.cancelled():
                    _stop(proc)
                    proc.communicate()
                    raise Cancelled()
                try:
                    out, err = proc.communicate(timeout=0.4)
                    break
                except subprocess.TimeoutExpired:
                    if timeout and time.time() - started > timeout:
                        _stop(proc)
                        out, err = proc.communicate()
                        raise ToolError(-9, "timeout")
                    self._tick(tick)
        finally:
            with self._lock:
                self._procs.discard(proc)
            if whole and self.on_whole:
                self.on_whole(False)
        if ok_codes is None:
            ok_codes = ok_codes_for(cmd)
        if proc.returncode not in ok_codes:
            if not text:
                err = err.decode("utf-8", "ignore") if isinstance(err, bytes) else err
                out = ""
            raise ToolError(proc.returncode, err, out)
        return out

    def run_lines(self, cmd, on_line):
        """Runs a tool and gives every line it writes (also those ended by a carriage return) to on_line at once – for tools that
        report their progress that way. Cancellable; returns the return code and judges nothing."""
        self.check()
        proc = subprocess.Popen(named(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=self.creationflags, **_own_group())
        with self._lock:
            self._procs.add(proc)
        buf = b""
        try:
            for ch in iter(lambda: proc.stdout.read1(4096), b""):
                parts = re.split(rb"[\r\n]", buf + ch)
                buf = parts.pop()
                for ln in parts:
                    if ln:
                        self._tick(lambda: on_line(ln.decode("utf-8", "ignore")))
                if self.cancelled():
                    _stop(proc)
                    raise Cancelled()
            return proc.wait()
        finally:
            proc.stdout.close()
            with self._lock:
                self._procs.discard(proc)

    def run_pipes(self, cmd, on_out, on_err):
        """Like run_lines, but the two outputs apart: data on the one, messages on the other. The lines of both are given at once, those of
        on_err from another thread. Returns the return code."""
        self.check()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=self.creationflags, **_own_group())
        with self._lock:
            self._procs.add(proc)

        def lines(pipe, fn, stop=None):
            buf = b""
            for ch in iter(lambda: pipe.read1(65536), b""):
                *done, buf = (buf + ch).split(b"\n")
                for ln in done:
                    self._tick(lambda: fn(ln.decode("utf-8", "ignore").rstrip("\r")))         # noqa: B023
                if stop and stop():
                    return
            if buf:
                self._tick(lambda: fn(buf.decode("utf-8", "ignore")))
        t = threading.Thread(target=lines, args=(proc.stderr, on_err), daemon=True)
        t.start()
        try:
            lines(proc.stdout, on_out, self.cancelled)
            if self.cancelled():
                _stop(proc)
                raise Cancelled()
            rc = proc.wait()
            t.join(5)
            return rc
        finally:
            if proc.poll() is None:
                _stop(proc)
                proc.wait()
            t.join(1)
            proc.stdout.close()
            proc.stderr.close()
            with self._lock:
                self._procs.discard(proc)

    def run_raw(self, cmd, timeout=None, cwd=None, tick=None):
        """Like subprocess.run(capture_output=True), but cancellable. Returns (returncode, stdout bytes, stderr bytes)
        and never raises ToolError – for callers that judge the result themselves (as the desktop app did)."""
        self.check()
        proc = subprocess.Popen(named(cmd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=self.creationflags,
                                cwd=cwd, **_own_group())
        whole = writes_in_place(cmd)
        with self._lock:
            if not whole:
                self._procs.add(proc)
        started = time.time()
        if whole and self.on_whole:
            self.on_whole(True)
        try:
            while True:
                if not whole and self.cancelled():
                    _stop(proc)
                    proc.communicate()
                    raise Cancelled()
                try:
                    out, err = proc.communicate(timeout=0.4)
                    break
                except subprocess.TimeoutExpired:
                    if timeout and time.time() - started > timeout:
                        _stop(proc)
                        out, err = proc.communicate()
                        return -9, out, err
                    self._tick(tick)
        finally:
            with self._lock:
                self._procs.discard(proc)
            if whole and self.on_whole:
                self.on_whole(False)
        return proc.returncode, out, err
