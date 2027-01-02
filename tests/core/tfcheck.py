"""Shared helpers of the core tests: OK / FAIL / SKIP lines and a summary (as the HB Cluster tests), paths,
loading the desktop app headless (also the frozen reference 0.35.0-dev.1) and synthetic media."""
import argparse
import contextlib
import importlib.util
import os
import shutil
import subprocess
import sys
import time
import traceback
import types

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SYNTH = os.path.join(REPO, "tests", "synthetic")
if REPO not in sys.path:
    sys.path.insert(0, REPO)


def annotate(test, fails):
    """On GitHub the reason of a failure is shown on the page of the run (readable without logging in)."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for fl in fails[:5]:
            text = fl[:900].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title={test}::{text}", flush=True)


def one_path(p):
    """The same name for the same file, whatever slashes it was written with (on GitHub the working folder of Windows has both)."""
    return os.path.normcase(os.path.realpath(p))


class Checker:
    def __init__(self, name):
        self.name = name
        self.ok = self.fail = self.skipped = 0
        self.t0 = time.time()
        self.failed = []
        self.said = []
        if not os.environ.get("TF_RUN_ALL"):              # run_all reads the output and says it itself
            sys.excepthook = self._ended

    def _ended(self, kind, error, trace):
        """The test ended by an exception: on GitHub its last lines have to be seen as well."""
        lines = traceback.format_exception(kind, error, trace)
        sys.stderr.write("".join(lines))
        annotate(self.name, [*self.said[-4:], "".join(lines[-3:])])

    def check(self, label, cond, detail=""):
        if cond:
            self.ok += 1
            print(f"OK   {label}", flush=True)
        else:
            self.fail += 1
            self.failed.append(label)
            self.said.append(f"FAIL {label}" + (f" – {detail}" if detail else ""))
            print(self.said[-1], flush=True)
        return bool(cond)

    def skip(self, label, why):
        self.skipped += 1
        print(f"SKIP {label} – {why}", flush=True)

    def info(self, text):
        print(f"     {text}", flush=True)

    def done(self):
        print(f"== {self.name}: OK={self.ok} FAIL={self.fail} SKIP={self.skipped} t={time.time() - self.t0:.0f}s", flush=True)
        if not os.environ.get("TF_RUN_ALL"):
            annotate(self.name, self.said)
        return 1 if self.fail else 0


@contextlib.contextmanager
def denied(film, waits=0.0):
    """As on Windows when another program has the film open: nothing can be moved to its name (deleting it may still work)."""
    from trackforge_core import mux
    real = os.replace, shutil.move, getattr(mux, "REPLACE_WAIT", None)

    def no(fn):
        def moved(src, dst, *a, **k):
            if os.path.abspath(dst) == os.path.abspath(film):
                raise PermissionError(13, "The process cannot access the file because it is being used by another process", dst)
            return fn(src, dst, *a, **k)
        return moved
    os.replace, shutil.move, mux.REPLACE_WAIT = no(real[0]), no(real[1]), waits
    try:
        yield
    finally:
        os.replace, shutil.move, mux.REPLACE_WAIT = real


def args(desc, extra=None):
    ap = argparse.ArgumentParser(description=desc)
    ap.add_argument("--work", default=os.environ.get("TF_TEST_WORK", os.path.join(os.path.expanduser("~"), "tf_test_work")),
                    help="working folder for synthetic media and outputs (created when missing)")
    ap.add_argument("--ref", default=os.environ.get("TF_REF_LEGACY"),
                    help="frozen desktop app to compare with (default: git show f0211a2:legacy/TrackForge.py)")
    ap.add_argument("--dts-sample", default=os.environ.get("TF_DTS_SAMPLE"),
                    help="raw DTS-HD MA stream for the DTS tests (see tests/synthetic/make_dts_media.py)")
    if extra:
        extra(ap)
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    return a


REF_COMMIT = "f0211a2"   # 0.35.0-dev.1 – the last desktop app with its own copies of the computations


def ref_legacy(a):
    """Path of the frozen desktop app 0.35.0-dev.1 (results of the core must agree with it)."""
    if a.ref and os.path.exists(a.ref):
        return a.ref
    out = os.path.join(a.work, "TrackForge_0.35.0-dev.1.py")
    if not os.path.exists(out):
        r = subprocess.run(["git", "-C", REPO, "show", f"{REF_COMMIT}:legacy/TrackForge.py"], capture_output=True,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        if r.returncode != 0 or not r.stdout:
            return None
        with open(out, "wb") as fh:
            fh.write(r.stdout)
    return out


SUBS_REF_COMMIT = "bc8f507"  # 0.35.0-dev.8 – its code for subtitles is the same as in dev.9, the last app that had it
MUX_REF_COMMIT = "986b222"   # 0.35.0-dev.5 – the last desktop app that put the film together itself


def ref_mux_legacy(a):
    """Path of the desktop app 0.35.0-dev.5 (putting the film together; it uses the core of the tested tree)."""
    return _old_app(a, "TF_REF_MUX", MUX_REF_COMMIT, "0.35.0-dev.5")


def ref_subs_legacy(a):
    """Path of the desktop app 0.35.0-dev.8 – the last one but one with its own code for subtitles."""
    return _old_app(a, "TF_REF_SUBS", SUBS_REF_COMMIT, "0.35.0-dev.8")


def _old_app(a, env, commit, version):
    given = os.environ.get(env)
    if given and os.path.exists(given):
        return given
    out = os.path.join(a.work, f"TrackForge_{version}.py")
    if not os.path.exists(out):
        r = subprocess.run(["git", "-C", REPO, "show", f"{commit}:legacy/TrackForge.py"], capture_output=True,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        if r.returncode != 0 or not r.stdout:
            return None
        with open(out, "wb") as fh:
            fh.write(r.stdout)
    return out


def load_suite(path, name):
    """Loads the desktop app without the Tk window (as tests/synthetic/run_legacy.py)."""
    for mod in ["tkinter", "tkinter.filedialog", "tkinter.ttk", "tkinter.messagebox", "tkinter.scrolledtext"]:
        if mod not in sys.modules or not getattr(sys.modules[mod], "_tf_stub", False):
            m = types.ModuleType(mod)
            m._tf_stub = True
            m.ScrolledText = object
            m.LabelFrame = object
            sys.modules[mod] = m
    for sub in ["filedialog", "ttk", "messagebox"]:
        setattr(sys.modules["tkinter"], sub, sys.modules["tkinter." + sub])
    spec = importlib.util.spec_from_file_location(name, path)
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    return suite


class Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


def make_app(suite, log=None):
    cls = getattr(suite, "TrackForgeApp")
    app = cls.__new__(cls)
    app.cancel_flag = False
    app.current_proc = None
    app.last_radar_debug = None
    app.ffmpeg_var = Var(shutil.which("ffmpeg") or "ffmpeg")
    app.ffprobe_var = Var(shutil.which("ffprobe") or "ffprobe")
    app.mkvmerge_var = Var(shutil.which("mkvmerge") or "mkvmerge")
    app.mkvextract_var = Var(shutil.which("mkvextract") or "mkvextract")
    app.mkvpropedit_var = Var(shutil.which("mkvpropedit") or "mkvpropedit")
    app.bdsup2sub_var = Var("")
    app.temp_dir_var = Var("")
    app.default_flag_mode = Var("Vypnout u všech stop (vše NE)")
    for n in ["post_forced_pgs", "post_ass_to_srt", "post_dedup_subs", "post_clean_empty", "post_clean_junk", "post_ac3_fallback"]:
        setattr(app, n, Var(False))
    app.post_verify_integrity = Var(True)
    app.style_enabled = Var(False)
    app.ass_remove_fonts = Var(True)
    app.ac3_fallback_mode = Var("640k (AC3)")
    app.progress_var = Var(0)
    lines = []
    app.log = (lambda t: lines.append(t)) if log is None else log
    app._lines = lines
    return app


def media_env():
    """Environment for the generators of synthetic media: FFmpeg with video encoders (run_all.py keeps the original PATH
    in TF_MEDIA_PATH when the tests themselves run on the tool set)."""
    return dict(os.environ, PATH=os.environ.get("TF_MEDIA_PATH") or os.environ.get("PATH", ""))


def media_tool(name):
    """A program of media_env with its whole path: Windows looks for a bare name in the PATH of the calling process, not in the given one."""
    return shutil.which(name, path=media_env()["PATH"]) or name


def _media_version(d):
    try:
        with open(os.path.join(d, "media_version.txt"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def ensure_sync_media(work):
    """Synthetic pairs of make_media.py; an older set (another MEDIA_VERSION) is built again."""
    d = os.path.join(work, "sync")
    want = "2"
    if not os.path.exists(os.path.join(d, "bad_cut.mkv")) or _media_version(d) != want:
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_media.py"), d], check=True, env=media_env())
    return d


def ensure_measure_media(work):
    """Synthetic pairs of make_measure_media.py (measurement of 0.35.0-dev.3); another MEDIA_VERSION is built again."""
    d = os.path.join(work, "measure")
    if not os.path.exists(os.path.join(d, "late_good.mkv")) or _media_version(d) != "2":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_measure_media.py"), d], check=True, env=media_env())
    return d


def ensure_control_media(work):
    """Synthetic files of make_control_media.py (the control track of shifted DTS cores)."""
    d = os.path.join(work, "control")
    if not os.path.exists(os.path.join(d, "w_hdgap.mkv")) or _media_version(d) != "1":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_control_media.py"), d], check=True, env=media_env())
    return d


def ensure_mux_media(work):
    """Small films of make_mux_media.py (putting the result together)."""
    d = os.path.join(work, "mux")
    if not os.path.exists(os.path.join(d, "silent.mkv")) or _media_version(d) != "1":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_mux_media.py"), d], check=True, env=media_env())
    return d


def ensure_clean_media(work):
    """Small films with junk of make_clean_media.py (cleaning, conventions, tags)."""
    d = os.path.join(work, "clean")
    if not os.path.exists(os.path.join(d, "late.mkv")) or _media_version(d) != "1":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_clean_media.py"), d], check=True, env=media_env())
    return d


def ensure_gap_media(work):
    """Small films of make_gap_media.py (gap at the start of an audio track)."""
    d = os.path.join(work, "gap")
    if not os.path.exists(os.path.join(d, "library_other.mkv")) or _media_version(d) != "6":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_gap_media.py"), d], check=True, env=media_env())
    return d


def ensure_dub_media(work):
    """Pairs of make_dub_media.py (another mix, an offset, a drift and jumps of the added dub, the picture)."""
    d = os.path.join(work, "dub")
    if not os.path.exists(os.path.join(d, "d_wobble.mkv")) or _media_version(d) != "4":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_dub_media.py"), d], check=True, env=media_env())
    return d


def ensure_sight_media(work):
    """Films that have only their picture in common (make_sight_media.py)."""
    d = os.path.join(work, "sight")
    if not os.path.exists(os.path.join(d, "other.mkv")) or _media_version(d) != "4":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_sight_media.py"), d], check=True, env=media_env())
    return d


def ensure_parts_media(work):
    """Films of make_parts_media.py (a dub of another cut, of another speed, without the end, of another film)."""
    d = os.path.join(work, "parts")
    if not os.path.exists(os.path.join(d, "other.mkv")) or _media_version(d) != "2":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_parts_media.py"), d], check=True, env=media_env())
    return d


def ensure_series_media(work):
    """Episodes and files with their dubs whose names say nothing (make_series_media.py)."""
    d = os.path.join(work, "series")
    if not os.path.exists(os.path.join(d, "d.mkv")) or _media_version(d) != "3":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_series_media.py"), d], check=True, env=media_env())
    return d


def ensure_captions_media(work):
    """A film with sentences at known times (make_captions_media.py), for separate subtitles."""
    d = os.path.join(work, "captions")
    if not os.path.exists(os.path.join(d, "silent.mkv")) or _media_version(d) != "1":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_captions_media.py"), d], check=True, env=media_env())
    return d


def ensure_subs_media(work):
    """Small films of make_subs_media.py (subtitles of every kind)."""
    d = os.path.join(work, "subs")
    if not os.path.exists(os.path.join(d, "pgs_none.mkv")) or _media_version(d) != "1":
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_subs_media.py"), d], check=True, env=media_env())
    return d


def ensure_pictures_media(work):
    """Picture subtitles with known words (make_pictures_media.py); None = there are no fonts to draw them with."""
    d = os.path.join(work, "pictures")
    if not os.path.exists(os.path.join(d, "texts.json")) or _media_version(d) != "2":
        names = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True).stdout if shutil.which("fc-list") else ""
        if not all(n in names for n in ("Liberation Sans", "Liberation Serif", "DejaVu Sans")):
            return None
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_pictures_media.py"), d], check=True, env=media_env(), stdout=subprocess.DEVNULL)
    return d


def ensure_roles_media(work):
    d = os.path.join(work, "roles")
    if not os.path.exists(os.path.join(d, "roles.mkv")):
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_roles_media.py"), d], check=True, env=media_env(),
                       stdout=subprocess.DEVNULL)
    return d


def ensure_dts_media(work, sample):
    d = os.path.join(work, "dts")
    if not os.path.exists(os.path.join(d, "shifted_gap.mkv")) or _media_version(d) != "5":   # an older set is built again
        subprocess.run([sys.executable, os.path.join(SYNTH, "make_dts_media.py"), sample, d], check=True, env=media_env(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return d


def cli(*argv, cwd=None):
    """Runs python -m trackforge_core …; returns (exit code, parsed JSON or None, stderr)."""
    import json
    r = subprocess.run([sys.executable, "-m", "trackforge_core", *argv], capture_output=True, cwd=cwd or REPO)
    try:
        data = json.loads(r.stdout.decode("utf-8"))
    except ValueError:
        data = None
    return r.returncode, data, r.stderr.decode("utf-8", "ignore")
