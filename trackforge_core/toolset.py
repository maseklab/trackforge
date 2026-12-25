"""The tool set: FFmpeg, FFprobe and MKVToolNix that belong to this version of TrackForge.

Every version of the core names one exact set in toolset.json (built, tested and published by the workflow Tools of the
TrackForge repository). The set is downloaded once, checked by SHA-256, started for a trial and only then used, so
everybody with the same version of TrackForge gets the same results.

  status(root)    what is on the disk: "ready" (the set of this version), "older" (only the last working set) or
                  "missing"; reads only, never connects anywhere
  install(root)   downloads the set (or takes it from a file), checks it, starts it for a trial and switches to it; when
                  anything fails, nothing changes and the last working set stays
  find_tools()    tools for one run: given paths > the set > PATH, and where they come from (for the log and the JSON)

The folder (root) is a parameter; default_root() is the usual place. In the folder:
  tools-YYYY.MM.DD/   one set (programs, MANIFEST.json, LICENSES.md, .checked.json = sizes and times after the check)
  history.json        the sets that worked, the newest use first; the last two are kept
  .new-…              an unfinished download or unpacking (removed next time)
"""
import hashlib
import json
import os
import platform as _platform
import re
import shutil
import ssl
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field

from .context import Cancelled, Ctx, ToolError, Tools

NAMES = ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract", "mkvpropedit")
PIN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "toolset.json")
ENV_ROOT = "TRACKFORGE_TOOLS_DIR"
KEEP = 2                        # sets kept on the disk: the one in use and the one before
RETRIES = 4                     # attempts of one download (each goes on where the last one stopped)
CHUNK = 1 << 18
STALE = 24 * 3600               # an unfinished folder older than this is left over from an interrupted run
TRIAL_TIMEOUT = 180             # the first start of new programs is slow when an antivirus looks at them


class ToolsetError(Exception):
    """The set could not be prepared; nothing on the disk has changed. code: platform, network, checksum, file, archive,
    trial, space, disk."""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = str(detail)
        super().__init__(f"{code}: {self.detail}" if self.detail else code)


@dataclass
class Status:
    state: str                                      # ready | older | missing | unsupported
    root: str
    wanted: str                                     # the set of this version of TrackForge
    set: str = None                                 # the set found (ready, older)
    dir: str = None
    versions: dict = field(default_factory=dict)    # {"ffmpeg": "9.1", "mkvtoolnix": "104.0"}
    tools: Tools = None

    @property
    def usable(self):
        return self.tools is not None

    def to_dict(self):
        return {"state": self.state, "wanted": self.wanted, "set": self.set, "dir": self.dir, "root": self.root,
                "versions": self.versions, "tools": self.tools.to_dict() if self.tools else None}


# ---------------------------------------------------------------------------------------------------
# What belongs to this version and to this computer

def load_pin(path=PIN_FILE):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def platform_key():
    """Name of the platform in the set, or None when no set is made for it."""
    machine = _platform.machine().lower()
    if os.name == "nt":
        return "windows" if machine in ("amd64", "x86_64", "arm64") else None     # Windows on ARM runs x64 programs
    if sys.platform.startswith("linux"):
        return {"x86_64": "linux", "amd64": "linux", "aarch64": "linux_arm64", "arm64": "linux_arm64"}.get(machine)
    return None


def default_root():
    env = os.environ.get(ENV_ROOT)
    if env:
        return os.path.abspath(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "TrackForge", "tools")
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "trackforge", "tools")


def _exe(name, plat):
    return name + ".exe" if plat == "windows" else name


# ---------------------------------------------------------------------------------------------------
# Reading the folder

def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def _sha256(path, cancel=None):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            if cancel and cancel():
                raise Cancelled()
            h.update(block)
    return h.hexdigest()


def _stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _files_ok(folder, files, cancel=None):
    """Are all programs in the folder the right ones? files = {tool: {name, sha256, size}} of the set. A file whose size
    and time did not change since the last check is not read again."""
    marks = _read_json(os.path.join(folder, ".checked.json")) or {}
    new = {}
    for tool in NAMES:
        fi = files.get(tool)
        if not fi:
            return False
        p = os.path.join(folder, fi["name"])
        try:
            now = _stamp(p)
            if now[0] != fi["size"]:
                return False
            if marks.get(tool) != [fi["sha256"], *now] and _sha256(p, cancel) != fi["sha256"]:
                return False
        except OSError:
            return False
        new[tool] = [fi["sha256"], *now]
    if new != marks:
        try:
            _write_json(os.path.join(folder, ".checked.json"), new)
        except OSError:
            pass
    return True


def _tools_in(folder, files):
    return Tools(**{t: os.path.join(folder, files[t]["name"]) for t in NAMES})


def _history(root):
    h = _read_json(os.path.join(root, "history.json"))
    sets = h.get("sets") if isinstance(h, dict) else None
    return [s for s in sets if isinstance(s, str) and re.fullmatch(r"[\w.-]+", s)] if isinstance(sets, list) else []


def status(root=None, pin=None, plat=None):
    """What is ready to use. Reads only the folder of the sets, never connects anywhere."""
    root = os.path.abspath(root or default_root())          # one spelling of the path (Windows: both slashes)
    pin = pin or load_pin()
    plat = plat or platform_key()
    spec = pin["platforms"].get(plat) if plat else None
    if not spec:
        return Status("unsupported", root, pin["set"])
    folder = os.path.join(root, pin["set"])
    if _files_ok(folder, spec["files"]):
        return Status("ready", root, pin["set"], pin["set"], folder, dict(pin["versions"]), _tools_in(folder, spec["files"]))
    for name in _history(root):
        folder = os.path.join(root, name)
        man = _read_json(os.path.join(folder, "MANIFEST.json")) or {}
        files = man.get("files")
        if name != pin["set"] and man.get("platform") == plat and isinstance(files, dict) and _files_ok(folder, files):
            return Status("older", root, pin["set"], name, folder, dict(man.get("versions") or {}), _tools_in(folder, files))
    return Status("missing", root, pin["set"])


# ---------------------------------------------------------------------------------------------------
# Download, check, trial, switch

def _download(url, size, dest, cancel, progress, sleep):
    """Downloads one file; an interrupted download goes on where it stopped."""
    last = ""
    for attempt in range(RETRIES):
        if attempt:
            for _ in range(int(10 * 2 ** (attempt - 1))):       # 1, 2, 4 s
                if cancel():
                    raise Cancelled()
                sleep(0.1)
        have = os.path.getsize(dest) if os.path.exists(dest) else 0
        if have > size:
            have = 0
        if have == size:
            return
        req = urllib.request.Request(url, headers={"User-Agent": "TrackForge", "Accept": "application/octet-stream"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if have and r.status != 206:
                    have = 0                                   # the server sent the whole file again
                with open(dest, "ab" if have else "wb") as fh:
                    while True:
                        if cancel():
                            raise Cancelled()
                        block = r.read1(CHUNK)
                        if not block:
                            break
                        try:
                            fh.write(block)
                        except OSError as e:
                            raise ToolsetError("disk", e)
                        have += len(block)
                        if have > size:
                            raise ToolsetError("checksum", f"the file is larger than {size} B")
                        progress(have / size)
            if have == size:
                return
            last = f"the download ended after {have} of {size} B"
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404, 410):
                break
        except (urllib.error.URLError, ssl.SSLError, TimeoutError, ConnectionError) as e:
            last = str(getattr(e, "reason", None) or e) or type(e).__name__
        except OSError as e:
            if getattr(e, "filename", None):                   # the file in our folder, not the connection
                raise ToolsetError("disk", e)
            last = str(e) or type(e).__name__
        except Exception as e:                                # http.client.IncompleteRead and the like
            if isinstance(e, (Cancelled, ToolsetError)):
                raise
            last = f"{type(e).__name__}: {e}"
    raise ToolsetError("network", last)


def _unpack(archive, dest, wanted, cancel):
    """Unpacks only the expected files (name -> path in dest); nothing else from the archive is written."""
    os.makedirs(dest, exist_ok=True)

    def put(name, src):
        with open(os.path.join(dest, name), "wb") as out:
            while True:
                if cancel():
                    raise Cancelled()
                block = src.read(1 << 20)
                if not block:
                    break
                out.write(block)

    left = set(wanted)
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    if info.filename in left:
                        left.discard(info.filename)
                        with z.open(info) as src:
                            put(info.filename, src)
        else:
            with tarfile.open(archive, "r:*") as tf:
                for m in tf:
                    if m.isreg() and m.name in left:
                        left.discard(m.name)
                        put(m.name, tf.extractfile(m))
    except Cancelled:
        raise
    except OSError as e:
        if getattr(e, "errno", None):
            raise ToolsetError("disk", e)
        raise ToolsetError("archive", e)
    except Exception as e:
        raise ToolsetError("archive", f"{type(e).__name__}: {e}")
    if left:
        raise ToolsetError("archive", "missing: " + ", ".join(sorted(left)))


def tool_version(path, ctx=None, timeout=TRIAL_TIMEOUT):
    """Version reported by a program, or None."""
    name = os.path.basename(str(path)).lower()
    ff = name.startswith("ff")
    ctx = ctx or Ctx(tools=Tools())
    try:
        out = ctx.run([path, "-version"] if ff else [path, "--version"], ok_codes=(0,), timeout=timeout)
    except (OSError, ToolError):
        return None
    m = re.search(r"version\s+(\S+)", out) if ff else re.search(r"\bv(\d\S*)", out)
    return m.group(1) if m else None


def trial(tools, versions, cancel=None, work=None):
    """Starts all five programs and lets them do a small job together (sound -> MKV -> name -> track out). Raises
    ToolsetError("trial") when anything is not as it should be."""
    ctx = Ctx(tools=tools, cancel=cancel)
    want = {t: versions["ffmpeg" if t.startswith("ff") else "mkvtoolnix"] for t in NAMES}
    for t in NAMES:
        try:
            out = ctx.run([getattr(tools, t), "-version" if t.startswith("ff") else "--version"], ok_codes=(0,),
                          timeout=TRIAL_TIMEOUT)
        except (OSError, ToolError) as e:
            raise ToolsetError("trial", f"{t}: {e}")
        m = re.search(r"version\s+(\S+)", out) if t.startswith("ff") else re.search(r"\bv(\d\S*)", out)
        if not m or m.group(1) != want[t]:
            raise ToolsetError("trial", f"{t}: version {m.group(1) if m else '?'} instead of {want[t]}")
    a, b, x = (os.path.join(work, n) for n in ("a.mka", "b.mka", "c.ac3"))
    step = ""
    try:
        for step, cmd in (
                ("ffmpeg", [tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=48000:duration=1", "-c:a", "ac3", a]),
                ("mkvmerge", [tools.mkvmerge, "-o", b, a]),
                ("mkvpropedit", [tools.mkvpropedit, b, "--edit", "track:a1", "--set", "name=TrackForge"]),
                ("mkvextract", [tools.mkvextract, b, "tracks", f"0:{x}"])):
            ctx.run(cmd, ok_codes=(0,), timeout=TRIAL_TIMEOUT)
        step = "ffprobe"
        s = json.loads(ctx.run([tools.ffprobe, "-v", "error", "-print_format", "json", "-show_streams", b], ok_codes=(0,),
                               timeout=TRIAL_TIMEOUT))["streams"][0]
        if s.get("codec_name") != "ac3" or (s.get("tags") or {}).get("title") != "TrackForge" or os.path.getsize(x) < 1000:
            raise ToolsetError("trial", f"ffprobe: unexpected result {str(s)[:200]}")
    except (OSError, ToolError, ValueError, KeyError, IndexError) as e:
        raise ToolsetError("trial", f"{step}: {e}")


def _rename(src, dst):
    """Rename of a folder; on Windows an antivirus may still hold the new files for a moment."""
    for i in range(20):
        try:
            os.rename(src, dst)
            return
        except OSError:
            if i == 19:
                raise
            time.sleep(0.25)


def _mark_used(root, name):
    """The set works: first in the history; sets older than the previous one are removed."""
    old = _history(root)
    hist = [name] + [s for s in old if s != name]
    if hist[:KEEP] != old:
        _write_json(os.path.join(root, "history.json"), {"sets": hist[:KEEP]})
    for s in hist[KEEP:]:
        shutil.rmtree(os.path.join(root, s), ignore_errors=True)


def _clean_stale(root):
    for n in os.listdir(root):
        p = os.path.join(root, n)
        try:
            if n.startswith(".new-") and time.time() - os.path.getmtime(p) > STALE:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


_lock = threading.Lock()


def install(root=None, archive=None, base_url=None, pin=None, plat=None, cancel=None, progress=None, on_step=None,
            trial_run=None, sleep=time.sleep):
    """Prepares the set of this version and returns its Status (state "ready").

    archive    take the set from this file instead of the internet (the archive tf-tools-… of the same set)
    base_url   another place with the archives (default: the release in the TrackForge repository)
    progress   function(fraction 0..1) during the download; on_step function(code): download, check, unpack, trial
    Raises ToolsetError (nothing has changed) or Cancelled."""
    root = os.path.abspath(root or default_root())
    pin = pin or load_pin()
    plat = plat or platform_key()
    spec = pin["platforms"].get(plat) if plat else None
    cancel = cancel or (lambda: False)
    progress = progress or (lambda x: None)
    step = on_step or (lambda code: None)
    if not spec:
        raise ToolsetError("platform", f"{_platform.system()} {_platform.machine()}")
    with _lock:
        ready = status(root, pin, plat)
        if ready.state == "ready":
            _mark_used(root, pin["set"])
            return ready
        arc, files = spec["archive"], spec["files"]
        new = None
        try:
            os.makedirs(root, exist_ok=True)
            _clean_stale(root)
            need = (0 if archive else arc["size"]) + sum(f["size"] for f in files.values()) + (50 << 20)
            if shutil.disk_usage(root).free < need:
                raise ToolsetError("space", f"{need >> 20} MB")
            new = os.path.join(root, f".new-{os.getpid()}-{time.time_ns()}")
            os.makedirs(new)
            if archive:
                path = os.path.abspath(archive)
                if not os.path.isfile(path):
                    raise ToolsetError("file", archive)
            else:
                step("download")
                path = os.path.join(new, arc["name"])
                url = f"{(base_url or pin['url']).rstrip('/')}/{arc['name']}"
                _download(url, arc["size"], path, cancel, progress, sleep)
            step("check")
            if os.path.getsize(path) != arc["size"] or _sha256(path, cancel) != arc["sha256"]:
                raise ToolsetError("file" if archive else "checksum", os.path.basename(path))
            step("unpack")
            stage = os.path.join(new, "set")
            _unpack(path, stage, [f["name"] for f in files.values()] + ["MANIFEST.json", "LICENSES.md"], cancel)
            if os.name != "nt":
                for f in files.values():
                    os.chmod(os.path.join(stage, f["name"]), 0o755)
            if not _files_ok(stage, files, cancel):
                raise ToolsetError("checksum", "a program in the archive")
            step("trial")
            work = os.path.join(new, "trial")
            os.makedirs(work)
            (trial_run or trial)(_tools_in(stage, files), pin["versions"], cancel=cancel, work=work)
            if cancel():
                raise Cancelled()
            dest = os.path.join(root, pin["set"])
            if os.path.exists(dest):
                if status(root, pin, plat).state != "ready":            # damaged: out of the way
                    _rename(dest, os.path.join(new, "damaged"))
            if not os.path.exists(dest):
                _rename(stage, dest)
            _mark_used(root, pin["set"])
        except (OSError, shutil.Error) as e:
            raise ToolsetError("disk", e)
        finally:
            if new:
                shutil.rmtree(new, ignore_errors=True)
        res = status(root, pin, plat)
        if res.state != "ready":
            raise ToolsetError("disk", "the set is not readable after the switch")
        return res


# ---------------------------------------------------------------------------------------------------
# Tools for one run

def describe(tools, st=None):
    """Where the tools come from and their versions, for the log and the JSON: source (set, own), set, wanted,
    verified (True only for the set of this version) and versions of the programs."""
    in_set = st is not None and st.usable and tools == st.tools
    if in_set:
        vers = {t: st.versions.get("ffmpeg" if t.startswith("ff") else "mkvtoolnix") for t in NAMES}
    else:
        vers = {}

        def ask(t):
            vers[t] = tool_version(getattr(tools, t), timeout=30)
        th = [threading.Thread(target=ask, args=(t,), name="tf-tools-ask", daemon=True) for t in NAMES]
        for x in th:
            x.start()
        for x in th:
            x.join()
        vers = {t: vers.get(t) for t in NAMES}
    return {"source": "set" if in_set else "own", "set": st.set if in_set else None, "wanted": st.wanted if st else None,
            "verified": bool(in_set and st.state == "ready"), "versions": vers}


def find_tools(root=None, mode="auto", **paths):
    """Tools and the status of the set. mode: auto (the set when it is on the disk, otherwise PATH), set (only the set,
    otherwise ToolsetError) or path (never the set). A given path always wins."""
    given = {k: v for k, v in paths.items() if v}
    if mode == "path":
        return Tools.find(**given), None
    st = status(root)
    if st.usable:
        base = st.tools.to_dict()
        base.update(given)
        return Tools(**base), st
    if mode == "set" and len(given) < len(NAMES):
        raise ToolsetError("missing", st.wanted)
    return Tools.find(**given), st


__all__ = ["NAMES", "Status", "ToolsetError", "default_root", "describe", "find_tools", "install", "load_pin",
           "platform_key", "status", "tool_version", "trial"]
