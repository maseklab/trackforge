"""t01 – units of the core without media: package rules, numpy instead of scipy, roles rules, DTS pairing and proof,
interfaces for later versions, texts. Fast (seconds)."""
import ast
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

from tfcheck import REPO, Checker, args

import trackforge_core
from trackforge_core import dsp, dts, roles, texts
from trackforge_core.measure import Signal
from trackforge_core.verify import Rule


def main():
    args(__doc__)
    c = Checker("t01_units")
    pkg = os.path.join(REPO, "trackforge_core")

    # --- package rules ------------------------------------------------------------------------------------
    with open(os.path.join(REPO, "VERSION"), encoding="utf-8-sig") as fh:
        ver = fh.read().strip()
    c.check("A1 version of the package = VERSION", trackforge_core.__version__ == ver, f"{trackforge_core.__version__} != {ver}")
    c.check("A2 JSON schema is an integer", isinstance(trackforge_core.SCHEMA, int))
    bad_imports, abs_imports, config_reads = [], [], []
    py_files = sorted(os.path.relpath(os.path.join(d, n), pkg) for d, _dirs, names in os.walk(pkg)
                      if "__pycache__" not in d for n in names if n.endswith(".py"))
    for f in py_files:
        tree = ast.parse(open(os.path.join(pkg, f), encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    if n.name.split(".")[0] in ("scipy", "tkinter", "trackforge_core"):
                        bad_imports.append(f"{f}: import {n.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level == 0 and mod.split(".")[0] in ("scipy", "tkinter"):
                    bad_imports.append(f"{f}: from {mod}")
                if node.level == 0 and mod.split(".")[0] == "trackforge_core":
                    abs_imports.append(f"{f}: from {mod}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith("_config.json"):
                config_reads.append(f"{f}: {node.value}")
    c.check("A3 no scipy / tkinter in the core", not bad_imports, "; ".join(bad_imports))
    c.check("A4 only relative imports inside the package", not abs_imports, "; ".join(abs_imports))
    c.check("A5 the core reads no application configuration", not config_reads, "; ".join(config_reads))
    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(pkg, os.path.join(tmp, "tfcore_copy"), ignore=shutil.ignore_patterns("__pycache__"))
        code = ("import numpy as np, tfcore_copy; from tfcore_copy import dsp; "
                "x=np.random.default_rng(1).standard_normal(16000).astype(np.float32); "
                "o,q=dsp.xcorr_offset(np.roll(x,800), x); print(tfcore_copy.__version__, round(o,3))")
        r = subprocess.run([sys.executable, "-c", code], cwd=tmp, capture_output=True, text=True)
        c.check("A6 package works copied under another name (HB Cluster)", r.returncode == 0 and r.stdout.split()[-1] == "0.1",
                r.stdout + r.stderr[-300:])
        r = subprocess.run([sys.executable, "-m", "tfcore_copy", "--version"], cwd=tmp, capture_output=True, text=True)
        c.check("A7 command line works under another name", r.returncode == 0 and ver in r.stdout, r.stdout + r.stderr[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # --- numpy instead of scipy -----------------------------------------------------------------------------
    rng = np.random.default_rng(3)
    x = (rng.standard_normal(8000 * 40) * 3000).astype(np.float32)
    try:
        from fractions import Fraction

        from scipy import signal
        worst = 0.0
        from trackforge_core.sync import STANDARD_TEMPOS
        for code, tempo in STANDARD_TEMPOS + [("odd", 0.98731)]:
            if abs(1 - tempo) < 1e-9:
                continue
            fr = Fraction(1.0 / tempo).limit_denominator(5000)
            ref = signal.resample_poly(x, fr.numerator, fr.denominator).astype(np.float32)
            got = dsp.stretch_by_resample(x, tempo)
            rel = float(np.max(np.abs(ref - got)) / np.max(np.abs(ref))) if len(ref) == len(got) else 1.0
            worst = max(worst, rel)
            c.check(f"B1 resample {code}: same length and samples as scipy", len(ref) == len(got) and rel < 1e-5, f"rel {rel:.2e}")
        c.info(f"largest relative difference from scipy.resample_poly: {worst:.2e}")
        y = np.roll(x, 1234)
        c1 = signal.correlate(x, y, mode="full", method="fft")
        c2 = dsp.correlate_full(x, y)
        c.check("B2 correlation = scipy.signal.correlate (argmax and values)",
                int(np.argmax(c1)) == int(np.argmax(c2)) and float(np.max(np.abs(c1 - c2)) / np.max(np.abs(c1))) < 1e-5)
    except ImportError:
        c.skip("B1-B2 numpy = scipy", "scipy is not installed (only needed for this comparison)")
    o, q = dsp.xcorr_offset(np.roll(x, 2000), x)
    c.check("B3 classic correlation finds a known offset (0.25 s) with a clear peak", abs(o - 0.25) < 1e-9 and q > 1.5, f"{o} {q}")
    env = np.repeat(rng.uniform(0, 1, 400) ** 3, 800)
    xe = (rng.standard_normal(len(env)) * env * 3000).astype(np.float32)
    o, q = dsp.xcorr_offset(np.roll(xe, 4000), xe, envelope=True)
    c.check("B4 envelope correlation finds a known offset (0.5 s)", abs(o - 0.5) < 0.011, f"{o} {q}")
    c.check("B5 radar offset (classic) finds a known offset", abs(dsp.radar_offset(np.roll(x, 800), x) - 0.1) < 1e-9)
    c.check("B6 radar offset of an empty piece is None (not 0.0)", dsp.radar_offset(np.array([]), x) is None)

    # --- roles rules (thresholds as since 0.1.0-dev.1) ------------------------------------------------------------
    lr = roles.label_role
    c.check("C1 label: Commentary / Director / komentář", lr({"title": "Director's commentary"}) == "commentary"
            and lr({"title": "Komentář režiséra"}) == "commentary" and lr({"comment": True}) == "commentary")
    c.check("C2 label: AD / audio description / nevidomé", lr({"title": "English AD"}) == "ad"
            and lr({"title": "Audiopopis"}) == "ad" and lr({"visual_impaired": True}) == "ad")
    c.check("C3 label: isolated score; plain name = none", lr({"title": "Isolated Score"}) == "score" and lr({"title": "English 5.1"}) is None)
    cl = roles.classify
    c.check("C4 classify same (match 0.80, extra 0.039)", cl({"match": 0.80, "extra": 0.039})[0] == "same")
    c.check("C5 classify AD (extra 0.04, match 0.60) medium / (extra 0.08) high",
            cl({"match": 0.60, "extra": 0.04})[:2] == ("ad", "medium") and cl({"match": 0.7, "extra": 0.08})[:2] == ("ad", "high"))
    c.check("C6 classify commentary high only with match < 0.45",
            cl({"match": 0.44, "extra": 0.08})[:2] == ("commentary", "high") and cl({"match": 0.45, "extra": 0.08})[:2] == ("commentary", "medium"))
    c.check("C7 classify other", cl({"match": 0.79, "extra": 0.0})[0] == "other")
    r = {"label": "commentary", "audio": "same", "reason": "label_but_same", "audio_reason": "audio_same",
         "metrics": {"match": 0.996, "extra": 0.0}, "confidence": "high"}
    c.check("C8 Czech sentence identical to the desktop app",
            texts.reason_text(r) == "označeno jako komentář, ale zní stejně jako hlavní stopa – nejspíš chybný název; zní stejně jako "
                                    "hlavní stopa (jiný formát, kopie, fallback); shoda s hlavní stopou 100 %, řeč navíc 0 %",
            texts.reason_text(r))
    c.check("C9 English sentence exists", texts.reason_text(r, "en").startswith("labeled as commentary, but it sounds the same"))
    c.check("C10 tempo names (cs) as in the desktop app", texts.tempo_name("25>23.976") == "25 -> 23.976 FPS (Zpomalení)"
            and texts.tempo_name("nonstandard") == "Nestandardní tempo")

    # --- interfaces for later versions ---------------------------------------------------------------------------------
    c.check("D1 Signal: dev.2 has only the full mix; no_center is refused (comes with dev.3)",
            Signal().mix == "full" and _raises(lambda: Signal(mix="no_center"), ValueError))
    c.check("D2 Rule legacy: 40 s, 8 points, 5–95 %, 80 / 120 ms, 4 points, 75 %",
            (Rule().window, Rule().points, Rule().span, Rule().tolerance(Signal()), Rule().tolerance(Signal(feature="onset")),
             Rule().min_points, Rule().min_share) == (40.0, 8, (0.05, 0.95), 0.08, 0.12, 4, 0.75))

    # --- DTS ------------------------------------------------------------------------------------------------------
    k = dts.dts_kind
    s = lambda prof, ch=6, idx=1, lang="eng", **tags: {"index": idx, "codec_type": "audio", "codec_name": "dts",  # noqa: E731
                                                       "profile": prof, "channels": ch, "tags": {"language": lang, **tags}}
    c.check("E1 DTS kinds: HD MA / HRA / DTS:X = hd, DTS / ES / 96/24 = core, Express = none",
            [k(s(p)) for p in ("DTS-HD MA", "DTS-HD HRA", "DTS-HD MA + DTS:X", "DTS", "DTS-ES", "DTS 96/24", "DTS Express")]
            == ["hd", "hd", "hd", "core", "core", "core", None])
    cc = dts.channels_compatible
    c.check("E2 channels like HB Cluster: 5.1→5.1 / 7.1 yes, 2.0→5.1 no, 2.0→2.0 yes, unknown yes",
            cc(6, 6) and cc(6, 8) and not cc(2, 6) and cc(2, 2) and cc(0, 6))
    pairs, _ = dts.find_pairs([s("DTS-HD MA", 8, 1), s("DTS", 6, 2), s("DTS", 2, 3, title="Commentary")], 100)
    c.check("E3 7.1 DTS-HD + 5.1 core paired, stereo commentary not", [(p.hd.idx, p.core.idx) for p in pairs] == [(1, 2)])
    pairs, _ = dts.find_pairs([s("DTS-HD MA", 6, 1), s("DTS", 6, 2), s("DTS-HD MA", 6, 3, "cze"), s("DTS", 6, 4, "ces")], 100)
    c.check("E4 two languages = two pairs (ces = cze)", [(p.hd.idx, p.core.idx) for p in pairs] == [(1, 2), (3, 4)])
    pairs, _ = dts.find_pairs([s("DTS-HD MA", 6, 1, NUMBER_OF_FRAMES="100"), s("DTS-HD MA", 6, 2, NUMBER_OF_FRAMES="200"),
                               s("DTS", 6, 3, NUMBER_OF_FRAMES="100", NUMBER_OF_BYTES="5000")], 100)
    c.check("E5 neighbour track first (core right after its DTS-HD)", [(p.hd.idx, p.core.idx) for p in pairs] == [(2, 3)]
            and pairs[0].saving == 5000 and not pairs[0].saving_estimated and pairs[0].frames_equal is False)
    pairs, _ = dts.find_pairs([s("DTS-HD MA", 6, 1), s("DTS", 6, 5, NUMBER_OF_FRAMES="100"), s("DTS-HD MA", 6, 3, NUMBER_OF_FRAMES="100")], 100)
    c.check("E6 without a neighbour the equal frame count decides", [(p.hd.idx, p.core.idx) for p in pairs] == [(3, 5)])
    st = s("DTS", 6, 2)
    st["bit_rate"] = "1509000"
    pairs, _ = dts.find_pairs([s("DTS-HD MA", 6, 1), st], 1000.0)
    c.check("E7 saving estimated from the bit rate when statistics are missing", pairs[0].saving_estimated and pairs[0].saving == 188625000)
    _, info = dts.find_pairs([{"index": 1, "codec_type": "audio", "codec_name": "truehd", "tags": {"language": "eng"}},
                              {"index": 2, "codec_type": "audio", "codec_name": "ac3", "bit_rate": "640000", "tags": {"language": "eng"}}], 100)
    c.check("E8 TrueHD + AC3 only as information", len(info) == 1 and info[0]["ac3_bytes"] == 8000000)

    fr = lambda n, start=0, step=0.0107, bad=(): [(round((start + i) * step, 3), 2012, "x" if i in bad else f"h{i}")  # noqa: E731
                                                  for i in range(n)]
    hd = fr(100)
    cmp_ = dts.compare_core
    c.check("E9 proof: identical core", cmp_(hd, fr(100))["ok"])
    c.check("E10 proof: shorter core is fine", cmp_(hd, fr(90))["ok"] and cmp_(hd, fr(90))["hd_extra"] == 10)
    c.check("E11 proof: 2 extra core frames at the end tolerated, 3 refused",
            cmp_(fr(98), fr(100))["ok"] and not cmp_(fr(97), fr(100))["ok"])
    lead = [(round(-0.0107 * 2, 3), 2012, "a"), (round(-0.0107, 3), 2012, "b")] + fr(100)
    c.check("E12 proof: extra frames at the start tolerated", cmp_(hd, lead)["ok"] and cmp_(hd, lead)["lead_extra"] == 2)
    holes = [x for i, x in enumerate(hd) if i != 50]
    c.check("E13 proof: a frame missing in DTS-HD inside the film = refused", not cmp_(holes, fr(100))["ok"])
    c.check("E14 proof: one different frame = refused", not cmp_(hd, fr(100, bad=(40,)))["ok"])
    c.check("E15 proof: core shifted by one frame = refused", not cmp_(hd, fr(100, start=1))["ok"] or
            cmp_(hd, fr(100, start=1))["matched"] == 0)
    jit = [(round(t + (0.002 if i % 10 == 5 else 0.0), 3), z, h) for i, (t, z, h) in enumerate(fr(100))]
    far = [(round(t + (0.004 if i == 50 else 0.0), 3), z, h) for i, (t, z, h) in enumerate(fr(100))]
    c.check("E15b proof: single frames 2 ms off (whole-ms rounding per track) pass, 4 ms off is refused",
            cmp_(hd, jit)["ok"] and cmp_(hd, jit)["matched"] == 100 and not cmp_(hd, far)["ok"])
    shifted = [(round(t + 0.069, 3), z, h) for t, z, h in fr(100)]
    fs_ = dts.find_shift
    c.check("E15c same frames 69 ms later = shift +69 ms (from the content), other frames = no shift, a few found = no shift",
            not cmp_(hd, shifted)["ok"] and fs_(hd, shifted) == {"found_pct": 100.0, "shift_ms": 69.0}
            and fs_(hd, fr(100, bad=range(100))) == {"found_pct": 0.0, "shift_ms": None}
            and abs(fs_(hd, [(round(t - 0.0107 * 3, 3), z, h) for t, z, h in fr(100)])["shift_ms"] + 32.1) <= 1
            and fs_(hd, shifted[:40])["shift_ms"] is None)
    c.check("E16 bytes in Czech format", dts.fmt_bytes(1069629500) == "1,07 GB" and dts.fmt_bytes(512) == "512 B")
    sp = dts._same_packets
    c.check("E17 check: ±2 ms rounding of audio passes, a 2 ms shift of the whole stream does not",
            sp(fr(50), [(t + (0.002 if i % 7 == 0 else 0), z, h) for i, (t, z, h) in enumerate(fr(50))], 0.0055)[0]
            and not sp(fr(50), [(t + 0.002, z, h) for t, z, h in fr(50)], 0.0055)[0])

    # --- command line -------------------------------------------------------------------------------------------------
    r = subprocess.run([sys.executable, "-m", "trackforge_core", "--help"], cwd=REPO, capture_output=True, text=True)
    c.check("F1 --help", r.returncode == 0 and "dts" in r.stdout)
    r = subprocess.run([sys.executable, "-m", "trackforge_core", "nonsense"], cwd=REPO, capture_output=True, text=True)
    c.check("F2 wrong command = exit code 2", r.returncode == 2)
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "bump_version.py"), "--check"], cwd=REPO, capture_output=True, text=True)
    c.check("F3 bump_version --check", r.returncode == 0, r.stdout[-400:])
    return c.done()


def _raises(fn, exc):
    try:
        fn()
    except exc:
        return True
    return False


if __name__ == "__main__":
    sys.exit(main())
