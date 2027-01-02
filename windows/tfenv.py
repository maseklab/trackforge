"""The Windows application: where it lives, its Python environment and the exchange of the program for a newer one.

Only the standard library – it runs before anything is installed. Used by run.pyw (the supervisor) and by trackforge_web/update.py.

  <program>/TrackForge.exe     starts app/windows/run.pyw with the Python of this computer
  <program>/app/               the program; an update prepares app.new and the supervisor exchanges them (app.old = the way back)
  %LOCALAPPDATA%/TrackForge/   data/ (settings, queue, logs), tools/ (FFmpeg, MKVToolNix), env-…/ (libraries of the program)

An environment belongs to one list of libraries and one Python (env_name), so an update can prepare its own while the running one
is in use."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(APP)
WIN = os.name == "nt"
HIDDEN = {"creationflags": 0x08000000} if WIN else {}          # no console window
QUIT, UPDATE, RESTART = 0, 42, 43                              # how the server ends: for good | app.new is ready | start me again
IMPORTS = "import fastapi, uvicorn, sqlalchemy, numpy, webauthn"


def home():
    p = os.environ.get("TRACKFORGE_HOME")
    if p:
        return os.path.abspath(p)
    if WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "TrackForge")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "trackforge-app")


def data():
    return os.path.join(home(), "data")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def version(app=APP):
    try:
        with open(os.path.join(app, "VERSION"), encoding="utf-8-sig") as fh:
            return fh.read().strip()
    except OSError:
        return ""


# --- the environment ----------------------------------------------------------------------------------
def base_python():
    """The Python of this computer, also when asked from inside an environment. One name for one Python: started as python it calls itself
    python, inside an environment python3.12 – with two names the updating server and the supervisor would each have an environment."""
    p = getattr(sys, "_base_executable", None) or sys.executable
    if not WIN:
        return os.path.realpath(p)
    return p[:-len("pythonw.exe")] + "python.exe" if p.lower().endswith("pythonw.exe") else p


def env_name(app=APP):
    h = hashlib.sha256(f"{sys.version_info[0]}.{sys.version_info[1]} {base_python().lower()}".encode())
    for n in ("requirements.txt", "requirements-web.txt"):
        with open(os.path.join(app, n), encoding="utf-8") as fh:
            h.update(fh.read().encode())                       # as text: the end of a line does not matter
    return "env-" + h.hexdigest()[:10]


def env_dir(app=APP):
    return os.path.join(home(), env_name(app))


def python_of(env, windowed=False):
    if WIN:
        return os.path.join(env, "Scripts", "pythonw.exe" if windowed else "python.exe")
    return os.path.join(env, "bin", "python")


def env_ready(app=APP):
    env = env_dir(app)
    return os.path.exists(os.path.join(env, "ready")) and os.path.exists(python_of(env))


class EnvError(Exception):
    """args[0]: venv | pip | import, args[1]: the end of what the tool said."""


def _run(cmd, line=None, env=None):
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": "", **(env or {})}, cwd=home(), **HIDDEN)
    out = []
    for ln in p.stdout:
        out.append(ln)
        if line:
            line(ln)
    p.wait()
    return p.returncode, "".join(out[-25:])[-1500:]


def make_env(app=APP, say=lambda step, detail="": None):
    """Prepares the libraries for the program in app: an environment of its own, nothing in the Python of the computer changes."""
    env = env_dir(app)
    if env_ready(app):
        return env
    os.makedirs(home(), exist_ok=True)
    shutil.rmtree(env, ignore_errors=True)
    say("venv")
    rc, out = _run([base_python(), "-m", "venv", env])
    if rc:
        raise EnvError("venv", out)
    say("pip")

    def line(ln):
        if ln.startswith("Collecting "):
            say("pip", ln.split()[1].split("<")[0].split(">")[0].split("=")[0].split("[")[0])
        elif ln.startswith("Installing collected"):
            say("pip_install")
    rc, out = _run([python_of(env), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--no-warn-script-location", "--only-binary=:all:",
                    "-r", os.path.join(app, "requirements-web.txt")], line)
    if rc:
        raise EnvError("pip", out)
    say("check")
    rc, out = _run([python_of(env), "-c", IMPORTS])
    if rc:
        raise EnvError("import", out)
    with open(os.path.join(env, "ready"), "w", encoding="utf-8") as fh:
        fh.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    return env


def tidy_envs(keep):
    """Environments of older versions; keep: the ones in use. The one of a version that waits stays, and so does one that is being made
    right now (by the server that prepares an update)."""
    keep = {os.path.normcase(k) for k in keep}
    if os.path.exists(path_of("app.new/requirements.txt")):
        keep.add(os.path.normcase(env_dir(path_of("app.new"))))
    for n in os.listdir(home()) if os.path.isdir(home()) else ():
        p = os.path.join(home(), n)
        if not n.startswith("env-") or os.path.normcase(p) in keep:
            continue
        try:
            fresh = time.time() - os.path.getmtime(p) < 3600 and not os.path.exists(os.path.join(p, "ready"))
        except OSError:
            continue
        if not fresh:
            shutil.rmtree(p, ignore_errors=True)


# --- the exchange of the program ----------------------------------------------------------------------
def path_of(name):
    return os.path.join(ROOT, name)


def staged():
    """The version waiting in app.new, "" when there is none or it is not complete."""
    m = read_json(path_of("app.new/ready.json"))
    v = version(path_of("app.new"))
    return v if m and m.get("version") == v else ""


def _move(a, b, tries=40):
    """Windows holds files for a moment after a program ends (antivirus, indexing)."""
    for n in range(tries):
        try:
            os.rename(a, b)
            return
        except OSError:
            if n == tries - 1:
                raise
            time.sleep(0.5)


def exchange():
    """app → app.old, app.new → app. Nothing of the program may be running. An error leaves the old program in its place, and the version
    that could not be put there does not wait for the next try: it is downloaded again after a day (update.AGAIN)."""
    try:
        shutil.rmtree(path_of("app.old"), ignore_errors=True)
        _move(path_of("app"), path_of("app.old"))
        try:
            _move(path_of("app.new"), path_of("app"))
        except OSError:
            _move(path_of("app.old"), path_of("app"))
            raise
    except OSError:
        try:
            os.remove(path_of("app.new/ready.json"))               # first: a folder that cannot be removed whole does not count any more
        except OSError:
            pass
        shutil.rmtree(path_of("app.new"), ignore_errors=True)
        raise
    root_files()


def _trial():
    return os.path.join(home(), "trial.json")


def trial_begins(old, new):
    """Written before the exchange: the computer may be switched off while the new version starts for the first time."""
    write_json(_trial(), {"from": old, "to": new, "at": time.time()})


def trial_ends():
    try:
        os.remove(_trial())
    except OSError:
        pass


def trial_left():
    """(old, new) of a version that was put in its place and has not started yet, None = there is none."""
    t = read_json(_trial())
    if isinstance(t, dict) and t.get("to") and t["to"] == version(path_of("app")) and os.path.isdir(path_of("app.old")):
        return t.get("from") or "", t["to"]
    return None


def go_back():
    """The new program did not start: the old one gets its place again."""
    shutil.rmtree(path_of("app.bad"), ignore_errors=True)
    _move(path_of("app"), path_of("app.bad"))
    _move(path_of("app.old"), path_of("app"))
    shutil.rmtree(path_of("app.bad"), ignore_errors=True)
    root_files()


def root_files():
    """Files next to the folder app (TrackForge.exe, the uninstaller, README) as the program has them. A running .exe can be renamed,
    not overwritten; the new one is written whole before the old one gives way."""
    src = path_of("app/windows/root")
    for n in os.listdir(src) if os.path.isdir(src) else ():
        a, b = os.path.join(src, n), path_of(n)
        try:
            with open(a, "rb") as fh:
                new = fh.read()
            if os.path.exists(b):
                with open(b, "rb") as fh:
                    if fh.read() == new:
                        continue
            with open(b + ".new", "wb") as fh:
                fh.write(new)
            had = os.path.exists(b)
            if had:
                if os.path.exists(b + ".old"):
                    os.remove(b + ".old")
                os.rename(b, b + ".old")
            try:
                os.rename(b + ".new", b)
            except OSError:
                if had:
                    os.rename(b + ".old", b)
                raise
        except OSError:
            continue                                           # the old one stays, it works as well
