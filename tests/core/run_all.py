"""Runs all tests of the core (tests/core), of the web application (tests/web) and the regression of the desktop app on the
synthetic set.

  python tests/core/run_all.py --work <folder> [--ref legacy_0.35.0-dev.1.py] [--dts-sample sample.dts] [--only t01,t03]
                                [--tools set|path]

--only: prefixes of names; "web" = all tests of the web application, "core" = all the others.

Prints one line per test (rc, OK, FAIL, SKIP, time) like run_all.sh of HB Cluster and writes souhrn.txt into --work.
Needs FFmpeg, MKVToolNix, numpy and scipy (pip install -r tests/requirements.txt). t06 opens the desktop app:
on Linux under xvfb-run, on Windows only when started alone with --gui (otherwise SKIP).

--tools set (default): everything is computed with the tool set of the tested version, as in the app; it is downloaded into
<work>/toolset (or taken from TRACKFORGE_TOOLS_DIR). Only the synthetic media are made by FFmpeg from PATH, because the
set has no video encoders. --tools path: everything with FFmpeg and MKVToolNix from PATH.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
TESTS = ["t01_units", "t02_roles_synthetic", "t03_sync_synthetic", "t04_cli_probe", "t05_dts", "t06_gui_smoke",
         "t07_measure", "t08_control", "t09_fallback", "t13_toolset", "t14_mux", "t15_clean", "t17_gap", "t18_added", "t19_repair", "t21_subs", "t23_release", "t30_upkeep",
         "t34_retime", "t35_align", "t36_parts", "t38_captions", "t42_own", "t45_episodes", "t47_ocr", "t49_picture", "t50_health", "t52_start", "t53_once"]
# tests/web, the web application
WEB = ["t25_server", "t26_queue", "t27_results", "t31_dubs", "t32_repairs", "t33_desktop", "t37_map", "t39_caps", "t43_own", "t44_container", "t46_find", "t48_read", "t51_tools", "t28_browser", "t29_look"]


def web_missing(test):
    """Why a test of the web application cannot run here, or ""."""
    from importlib.util import find_spec
    need = [] if test == "t29_look" else ["fastapi", "uvicorn", "sqlalchemy"] + (["playwright"] if test == "t28_browser" else [])
    gone = [m for m in need if find_spec(m) is None]
    if gone:
        return "not installed: " + ", ".join(gone) + " (requirements-web.txt, tests/web/requirements.txt)"
    if test in ("t28_browser", "t33_desktop", "t51_tools") and not os.path.exists(os.path.join(REPO, "web", "vendor", "vue.js")):
        return "web/vendor is not built (npm ci && npm run build)"
    return ""


def annotate(test, fails):
    """On GitHub the reason of a failure is shown on the page of the run (readable without logging in)."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for fl in fails[:5]:
            text = fl[:900].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title={test}::{text}", flush=True)


def use_tools(mode, work):
    """Prepares the environment of the tests: the chosen tools are the first on PATH, the media generators get the
    original PATH (TF_MEDIA_PATH). Returns a line about the tools; raises ToolsetError when the set is not available."""
    sys.path.insert(0, REPO)
    from trackforge_core import toolset
    from trackforge_core.context import Tools
    media = os.environ.setdefault("TF_MEDIA_PATH", os.environ.get("PATH", ""))
    if mode == "path":
        os.environ["PATH"] = media
        os.environ[toolset.ENV_ROOT] = os.path.join(work, "no_toolset")       # the command line must not find a set
        v = toolset.describe(Tools.find())["versions"]
        return f"from PATH – FFmpeg {v['ffmpeg']}, MKVToolNix {v['mkvmerge']}"
    root = os.environ.setdefault(toolset.ENV_ROOT, os.path.join(work, "toolset"))
    st = toolset.install(root)
    maker = toolset.tool_version(shutil.which("ffmpeg", path=media) or "ffmpeg")
    os.environ["PATH"] = st.dir + os.pathsep + media
    return (f"set {st.set} – FFmpeg {st.versions['ffmpeg']}, MKVToolNix {st.versions['mkvtoolnix']} "
            f"(synthetic media made by FFmpeg {maker} from PATH)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "tf_test_work"))
    ap.add_argument("--ref")
    ap.add_argument("--dts-sample")
    ap.add_argument("--only", help="comma separated prefixes, e.g. t01,t05; web, core")
    ap.add_argument("--tools", choices=("set", "path"), default="set")
    ap.add_argument("--shots", help="folder for the pictures of the pages (t28)")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    try:
        lines = ["tools: " + use_tools(a.tools, os.path.abspath(a.work))]
        print(lines[0], flush=True)
    except Exception as e:
        print(f"toolset rc=1 OK=0 FAIL=1 SKIP=0 t=0s | the tool set is not available: {e} (without it: --tools path)", flush=True)
        annotate("toolset", [str(e)])
        return 1
    only = [x.strip() for x in a.only.split(",")] if a.only else None
    extra = ["--work", a.work] + (["--ref", a.ref] if a.ref else []) + (["--dts-sample", a.dts_sample] if a.dts_sample else [])
    total_fail = 0
    for t in TESTS + WEB:
        if only and not any(t.startswith(o) for o in only) and ("web" if t in WEB else "core") not in only:
            continue
        why = web_missing(t) if t in WEB else ""
        if why:
            lines.append(f"{t} rc=0 OK=0 FAIL=0 SKIP=1 t=0s | {why}")
            print(lines[-1], flush=True)
            continue
        t0 = time.time()
        script = os.path.join(REPO, "tests", "web" if t in WEB else "core", t + ".py")
        more = ["--shots", a.shots] if a.shots and t in ("t28_browser", "t33_desktop") else []
        r = subprocess.run([sys.executable, script] + extra + more, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        out = r.stdout + r.stderr
        with open(os.path.join(a.work, t + ".txt"), "w", encoding="utf-8") as fh:
            fh.write(out)
        m = re.search(r"OK=(\d+) FAIL=(\d+) SKIP=(\d+)", out)
        ok, fail, skip = (m.groups() if m else ("?", "?", "?"))
        if r.returncode != 0:
            total_fail += 1
        last = out.strip().splitlines()[-1] if out.strip() else ""
        line = f"{t} rc={r.returncode} OK={ok} FAIL={fail} SKIP={skip} t={time.time() - t0:.0f}s | {last}"
        print(line, flush=True)
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        for fl in fails:
            print("    " + fl, flush=True)
        if r.returncode != 0:
            if not fails:                       # the test ended by an exception: its last lines say why
                fails = [" | ".join(out.strip().splitlines()[-4:])]
                print("    " + fails[0], flush=True)
            annotate(t, fails)
        lines.append(line)
    if not only or any("reg".startswith(o) or o.startswith("reg") for o in only):
        t0 = time.time()
        sync = os.path.join(a.work, "sync")
        reg_ok = True
        if os.path.exists(os.path.join(sync, "cover_dupsubs.mkv")):
            for what in ("dedup", "junk"):
                tmp = os.path.join(a.work, f"reg_{what}.mkv")
                shutil.copy(os.path.join(sync, "cover_dupsubs.mkv"), tmp)
                r = subprocess.run([sys.executable, os.path.join(REPO, "tests", "synthetic", "run_legacy.py"), "clean",
                                    os.path.join(REPO, "legacy", "TrackForge.py"), tmp, what], capture_output=True, text=True)
                reg_ok = reg_ok and r.returncode == 0 and "== after" in r.stdout
        r = subprocess.run([sys.executable, "-B", "-m", "py_compile"] + [os.path.join(REPO, p) for p in (
            "legacy/TrackForge.py", "tools/check_dub_sync.py", "tools/fix_dub_sync.py", "tools/mkv_tags.py", "tools/sub_roles.py",
            "tools/track_roles.py", "scripts/bump_version.py", "scripts/pin_tools.py")], capture_output=True, text=True)
        reg_ok = reg_ok and r.returncode == 0
        line = f"regrese rc={0 if reg_ok else 1} | čistič (dedup, junk) na umělé sadě, kompilace nástrojů t={time.time() - t0:.0f}s"
        print(line)
        lines.append(line)
        total_fail += 0 if reg_ok else 1
    with open(os.path.join(a.work, "souhrn.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
