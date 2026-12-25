"""Runs all tests of the core (t01–t09, t13) and the regression of the desktop app on the synthetic set.

  python tests/core/run_all.py --work <folder> [--ref legacy_0.35.0-dev.1.py] [--dts-sample sample.dts] [--only t01,t03]

Prints one line per test (rc, OK, FAIL, SKIP, time) like run_all.sh of HB Cluster and writes souhrn.txt into --work.
Needs FFmpeg, MKVToolNix, numpy and scipy (pip install -r tests/requirements.txt). t06 opens the desktop app:
on Linux under xvfb-run, on Windows only when started alone with --gui (otherwise SKIP).
"""
import argparse
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
TESTS = ["t01_units", "t02_roles_synthetic", "t03_sync_synthetic", "t04_cli_probe", "t05_dts", "t06_gui_smoke",
         "t07_measure", "t08_control", "t09_fallback", "t13_toolset"]


def annotate(test, fails):
    """On GitHub the reason of a failure is shown on the page of the run (readable without logging in)."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for fl in fails[:5]:
            text = fl[:900].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title={test}::{text}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "tf_test_work"))
    ap.add_argument("--ref")
    ap.add_argument("--dts-sample")
    ap.add_argument("--only", help="comma separated prefixes, e.g. t01,t05")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    only = [x.strip() for x in a.only.split(",")] if a.only else None
    extra = ["--work", a.work] + (["--ref", a.ref] if a.ref else []) + (["--dts-sample", a.dts_sample] if a.dts_sample else [])
    lines, total_fail = [], 0
    for t in TESTS:
        if only and not any(t.startswith(o) for o in only):
            continue
        t0 = time.time()
        r = subprocess.run([sys.executable, os.path.join(HERE, t + ".py")] + extra, capture_output=True, text=True,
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
                import shutil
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
