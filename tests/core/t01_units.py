"""t01 – units of the core without media: package rules, numpy instead of scipy, roles rules, DTS pairing and proof,
interfaces for later versions, texts. Fast (seconds)."""
import ast
import errno
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

from tfcheck import REPO, Checker, args

import trackforge_core
from trackforge_core import Ctx, context, dsp, dts, measure, mux as mux_core, roles, texts
from trackforge_core.measure import Point, Signal, Track as Track_, channel_mixes
from trackforge_core.sync import added_pairs
from trackforge_core.verify import (RULE_ADDED, RULE_ANCHORS, Rule, _evaluate_anchors, anchor_points, apart, find_drift, find_jumps, needed,
                                    reference_check, sparse)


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

    # --- measurement of 0.35.0-dev.3 (CLAUDE.md 8.5) ----------------------------------------------------------------
    c.check("D1 Signal: mixes full / no_center / side / auto, others refused",
            Signal().mix == "full" and all(Signal(mix=m).mix == m for m in ("no_center", "side", "auto"))
            and _raises(lambda: Signal(mix="center"), ValueError))
    c.check("D2 Rule legacy: 40 s, 8 points, 5–95 %, 80 / 120 ms, 4 points, 75 %",
            (Rule().window, Rule().points, Rule().span, Rule().tolerance(Signal()), Rule().tolerance(Signal(feature="onset")),
             Rule().min_points, Rule().min_share) == (40.0, 8, (0.05, 0.95), 0.08, 0.12, 4, 0.75))
    ra, rd = RULE_ANCHORS, RULE_ADDED
    c.check("D3 rules anchors / added: 20 s (60 s when few), PSR 8, ±40 ms, 5 / 3 anchors, 75 %, median 0.5 / 0.08 s, "
            "jump 0.12 s, drift 0.04 s, 3 / 2 thirds, more places than 5 minutes of common music",
            (ra.window, ra.long_window, ra.min_quality, ra.tol, ra.min_points, ra.min_share, ra.max_median, ra.max_jump,
             ra.max_drift, ra.min_thirds, ra.common, ra.anchors) == (20.0, 60.0, 8.0, 0.04, 5, 0.75, 0.5, 0.12, 0.04, 3, 300.0, True)
            and (rd.min_points, rd.min_thirds, rd.common, rd.max_median, rd.long_window, rd.anchors) == (3, 2, None, 0.08, 60.0, True))
    c.check("D4 number of anchors: one per 40 s, 24 to 60",
            [anchor_points(d) for d in (180, 1600, 2400, 7200)] == [24, 40, 60, 60])
    rng = np.random.default_rng(3)
    base = np.maximum(0, rng.standard_normal(4000)) ** 2
    rate = 200.0
    shifted = np.interp(np.arange(4000) - 7.3, np.arange(4000), base)
    off, psr, _r = dsp.xcorr_peak(shifted, base, rate)
    _o2, psr_noise, _r2 = dsp.xcorr_peak(rng.standard_normal(4000), rng.standard_normal(4000), rate)
    c.check(f"D5 xcorr_peak: shift 7.3 steps found as {off * rate:.2f}, PSR {psr:.0f} (noise {psr_noise:.1f} < 8)",
            abs(off * rate - 7.3) < 0.35 and psr >= 8 and psr_noise < 8)
    x = rng.standard_normal(80000)
    w_off, w_r = dsp.wave_peak(np.roll(x, 13), x, 8000, center=0.0017)
    tone = np.sin(2 * np.pi * 440 * np.arange(80000) / 8000)
    t_off, _t_r = dsp.wave_peak(np.roll(tone, 13), tone, 8000, center=0.0017)
    c.check(f"D6 wave_peak: shift of 13 samples found as {w_off * 8000:.2f} (r {w_r:.2f}); a held tone is not refined",
            w_off is not None and abs(w_off * 8000 - 13) < 0.2 and w_r > 0.9 and t_off is None)
    six = rng.standard_normal((100, 6))
    mx = channel_mixes(six)
    same = rng.standard_normal((100, 1))
    mono_st = channel_mixes(np.hstack([same, same]))
    c.check("D7 mixes: no_center leaves out channel 2 (FC), L−R only for a stereo with stereo content",
            np.allclose(mx["no_center"], six[:, [0, 1, 3, 4, 5]].sum(axis=1)) and "side" in mx
            and "side" not in mono_st and "no_center" not in mono_st)

    def pts(offs):
        return [Point(pct=0.03 + 0.94 * i / (len(offs) - 1), t_good=10.0 + 30.0 * i, window=20.0, offset=o) for i, o in enumerate(offs)]
    wrong, right = 0, 0                              # near silence with a few clicks: one click meeting another one is no clear place
    for n in range(200):
        quiet = [1e-6 * np.abs(rng.standard_normal(4000)) for _ in range(2)]
        for x in quiet:
            x[rng.integers(600, 3400, 3)] = rng.uniform(0.5, 1.5, 3)
        wrong += dsp.xcorr_peak(quiet[0], quiet[1], rate)[1] >= 8
        many = 1e-6 * np.abs(rng.standard_normal(4000))
        many[rng.integers(600, 3400, 9)] = rng.uniform(0.5, 1.5, 9)
        o, p, _r = dsp.xcorr_peak(np.roll(many, 20), many, rate)
        right += p >= 8 and abs(o * rate - 20) < 1
    c.check(f"D5b a click in silence that meets another one is not a clear place ({wrong} of 200), nine common ones are ({right} of 200)", wrong <= 6 and right >= 195)
    seen, real = [], measure.exact_args
    measure.exact_args = lambda _ctx, _track, _t, dur, tempo=1.0, preroll=3.0: seen.append((round(dur, 3), tempo))
    try:
        measure.radar_window(Ctx(), Track_("a", 1), Track_("b", 1), 0.0, 0.0, 60.0, Signal(), 0.959)
    finally:
        measure.exact_args = real
    c.check("D5c a window of the radar is equally long in both films after the speed of the dub was changed", seen == [(60.0, 1.0), (57.54, 0.959)], str(seen))
    here, folder = os.getcwd(), tempfile.mkdtemp()
    try:
        os.chdir(folder)
        with open("@film.mkv", "w") as fh:
            fh.write("x")
        got = [context.named(x) for x in (["/a/mkvmerge", "-J", "@film.mkv"], ["mkvmerge.exe", "@options.json", "a@b.mkv"], ["ffmpeg", "-i", "@film.mkv"])]
    finally:
        os.chdir(here)
        shutil.rmtree(folder)
    c.check("D5d a film whose name begins with @ is not taken for a file with options of MKVToolNix", got == [["/a/mkvmerge", "-J", os.path.join(os.curdir, "@film.mkv")], ["mkvmerge.exe", "@options.json", "a@b.mkv"],
            ["ffmpeg", "-i", "@film.mkv"]], str(got))
    jumps = find_jumps(pts([0.0] * 10 + [0.1] * 10), RULE_ANCHORS)
    scatter = find_jumps(pts(list(rng.uniform(-0.6, 0.6, 20))), RULE_ANCHORS)
    c.check(f"D8 jumps: +100 ms in the middle found ({jumps[0]['size'] * 1000 if jumps else None} ms at "
            f"{jumps[0]['pct'] if jumps else None}), scattered places are no consistent jump",
            len(jumps) == 1 and abs(jumps[0]["size"] - 0.1) < 1e-9 and jumps[0]["consistent"] and abs(jumps[0]["pct"] - 0.5) < 0.05
            and not any(j["consistent"] for j in scatter))
    # Two episodes with the same theme, jingle and end music (0.36.0-dev.4): which places fit, in a film of this length
    track = Track_("a.mkv", 1, "eng")
    rule = reference_check(track, track)

    def episode(film, fits, windows=None):
        n = anchor_points(film)
        return _evaluate_anchors(rule, [Point(pct=q, t_good=film * q, window=(windows or {}).get(i, 20.0), offset=0.0 if i in fits else 0.7, counted=i in fits)
                                        for i, q in enumerate(0.03 + 0.94 * i / (n - 1) for i in range(n))], 0.04, 20.0)
    short = episode(240, {0, 8, 9, 10, 11, 12}, {8: 60.0, 9: 60.0})
    anime = episode(1440, {0, 1, 17, 33, 34, 35})
    poor = episode(1740, {0, 1, 2, 9, 15, 29, 31, 33, 37, 40, 42})
    long_ = episode(7000, {3, 20, 31, 44, 52})
    c.check(f"D8b the same theme and jingle are not enough: {short.reason} ({short.limits['apart']} different places of {short.limits['min_points']}), "
            f"{anime.reason} ({anime.limits['apart']} of {anime.limits['min_points']}); a mono sitcom and an old film with few places pass",
            (short.passed, short.reason, short.limits["apart"]) == (False, "few_anchors", 2) and (anime.passed, anime.reason) == (False, "few_anchors")
            and poor.passed and long_.passed and sparse(poor) and not sparse(episode(1440, set(range(20)))) and needed(RULE_ADDED, anime.points) == 3
            and apart([]) == 0 and "theme" in texts.verify_reason_text(short.to_dict(), "en") and "znělkou" in texts.verify_reason_text(anime.to_dict(), "cs"))
    ramp = pts(list(np.linspace(0.0, 0.1, 20)))
    step = pts([0.0] * 10 + [0.1] * 10)
    d_ramp = find_drift(ramp, find_jumps(ramp, RULE_ANCHORS), 0.04)
    d_step = find_drift(step, find_jumps(step, RULE_ANCHORS), 0.04)
    c.check(f"D9 drift: a ramp of 100 ms = {d_ramp * 1000:.0f} ms, a jump is no drift ({d_step * 1000:.1f} ms)",
            0.06 < d_ramp < 0.11 and d_step < 0.005)
    # What an independent review of 0.36.0-dev.8 found: a stretch in the middle, a smaller step that was worse than a bigger one, thirds
    judged = lambda offs: _evaluate_anchors(rule, [Point(pct=0.03 + 0.94 * i / (len(offs) - 1), t_good=5400 * (0.03 + 0.94 * i / (len(offs) - 1)), window=20.0, offset=o,  # noqa: E731
                                                         counted=o is not None) for i, o in enumerate(offs)], 0.04, 20.0)
    reel = judged([0.0] * 12 + [0.22] * 6 + [0.0] * 12)
    c.check(f"D9b 18 minutes in the middle of a film 220 ms beside: {reel.reason}, {[round(j['size'], 2) for j in reel.jumps]}", reel.reason == "jump" and [round(j["size"], 2) for j in reel.jumps] == [0.22, -0.22]
            and abs(reel.jumps[0]["pct"] - 0.41) < 0.03 and abs(reel.jumps[1]["pct"] - 0.6) < 0.03, str(reel.jumps))
    two, odd = judged([0.0] * 14 + [0.5, 0.505] + [0.0] * 14), judged([0.0] * 14 + [0.5, -0.3] + [0.0] * 14)
    c.check("D9c two places next to each other that say the same are a stretch of their own, two that do not are nothing", two.reason == "jump" and odd.passed and not odd.jumps, f"{two.reason} {odd.reason} {odd.jumps}")
    steps = {ms: judged([0.0] * 15 + [ms / 1000] * 15) for ms in (30, 55, 75, 110, 145)}
    c.check("D9d a step in the middle: 30 ms is not worth a word, 55 and 75 ms are reported and pass, of 110 ms the places do not agree, 145 ms is a jump",
            [(steps[k].reason, len(steps[k].jumps)) for k in steps] == [(None, 0), (None, 1), (None, 1), ("inconsistent", 1), ("jump", 1)], str({k: (v.passed, v.reason, len(v.jumps)) for k, v in steps.items()}))
    slow = {ms: judged([ms / 1000 * i / 29 + 0.002 * (-1) ** i for i in range(30)]) for ms in (30, 50, 90)}
    c.check("D9d2 a slow drift is never taken for a step: 30 ms over the film pass, 50 and 90 ms do not", [slow[k].passed for k in slow] == [True, False, False] and not any(v.jumps for v in slow.values()),
            str({k: (v.reason, v.jumps) for k, v in slow.items()}))
    late = judged([0.0] * 24 + [0.145] * 6)
    c.check("D9e the last fifth of the film 145 ms beside", late.reason == "jump", f"{late.reason} {late.jumps}")
    third = judged([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, None, None, 0.5, -0.4])
    c.check("D9f a third of the film where no place agrees is a third nobody heard", third.reason == "spread", str(third.reason))
    from trackforge_core import dub, parts
    from types import SimpleNamespace
    some = {"status": "found", "tempo": 1.0, "parts": [{"a": 0.0, "b": 100.0, "delay": 0.0, "curve": []}], "joins": [], "film": 100.0, "dub": 100.0}
    found = [{"track": 1, "lang": "cze", "status": "unverified", "message": {"reason": "scatter"}, "via": "direct", "map": some},
             {"track": 2, "lang": "slo", "status": parts.NOT_FOUND, "message": {"reason": "not_found"}, "via": "direct", "map": {**some, "parts": []}}]
    r = dub.with_maps({"status": "verified", "message": None}, found, SimpleNamespace(duration_dub=100.0))
    c.check("D9g one of two added tracks is not in the film: nothing is verified", r["status"] == "unverified" and not r["parts"] and [x["track"] for x in r["message"]["tracks"]] == [1, 2], f"{r['status']} {r['message']}")
    c.check("D9h a verified dub that changes its offset by 75 ms is looked at as a whole, one that changes it by 50 ms is not",
            [dub.steps({"verification": {"checks": [judged([0.0] * 15 + [x] * 15).to_dict()]}}) for x in (0.075, 0.05)] == [True, False] and not dub.steps({}))
    kept = [{"idx": 1, "lang_raw": "eng", "channels": 6}, {"idx": 2, "lang_raw": "cze", "channels": 2, "is_comm": 1},
            {"idx": 3, "lang_raw": "cze", "channels": 6}, {"idx": 4, "lang_raw": "cze", "channels": 2}]
    added = [{"idx": 5, "lang_raw": "cze", "channels": 2}, {"idx": 6, "lang_raw": "und", "channels": 2},
             {"idx": 7, "lang_raw": "slo", "channels": 2}]
    ap_ = added_pairs("g.mkv", "b.mkv", kept, added)
    c.check("D10 added tracks: counterpart = the best kept track of the same language (no commentary), none for und",
            [(t.idx, t.lang, s_.idx if s_ else None) for t, s_ in ap_] == [(5, "cze", 3), (6, "und", None), (7, "slo", None)])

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
    c.check("E11 proof: 6 extra core frames at the end tolerated, 7 refused",
            cmp_(fr(94), fr(100))["ok"] and not cmp_(fr(93), fr(100))["ok"])
    one = cmp_(hd, fr(100, bad=(99,)))
    c.check("E11 proof: other bits in the very last frame tolerated and said, in the last but one or in both not", one["ok"] and one["last_differs"]
            and one["mismatched"] == 1 and not cmp_(hd, fr(100, bad=(98,)))["ok"] and not cmp_(hd, fr(100, bad=(98, 99)))["ok"]
            and not cmp_(fr(98), fr(100, bad=(97,)))["ok"], str(one))
    lead = [(round(-0.0107 * 2, 3), 2012, "a"), (round(-0.0107, 3), 2012, "b")] + fr(100)
    c.check("E12 proof: extra frames at the start tolerated", cmp_(hd, lead)["ok"] and cmp_(hd, lead)["lead_extra"] == 2
            and not cmp_(hd, [(-0.032, 2012, "c")] + lead)["ok"])
    holes = [x for i, x in enumerate(hd) if i != 50]
    c.check("E13 proof: a frame missing in DTS-HD inside the film = refused", not cmp_(holes, fr(100))["ok"])
    c.check("E14 proof: one different frame = refused", not cmp_(hd, fr(100, bad=(40,)))["ok"])
    c.check("E15 proof: core shifted by one frame = refused", not cmp_(hd, fr(100, start=1))["ok"] or
            cmp_(hd, fr(100, start=1))["matched"] == 0)
    jit = [(round(t + (0.002 if i % 10 == 5 else 0.0), 3), z, h) for i, (t, z, h) in enumerate(fr(100))]
    far = [(round(t + (0.004 if i == 50 else 0.0), 3), z, h) for i, (t, z, h) in enumerate(fr(100))]
    c.check("E15b proof: single frames 2 ms off (whole-ms rounding per track) pass, 4 ms off is refused",
            cmp_(hd, jit)["ok"] and cmp_(hd, jit)["matched"] == 100 and not cmp_(hd, far)["ok"])
    late = [(round(4000 + t, 3), z, h) for t, z, h in fr(3000)]
    c.check("E15b2 proof: exactly 3 ms off passes at any time of the film (FFmpeg 9.1; floats), 4 ms is refused",
            all(cmp_([(round(t + d, 3), z, h) for t, z, h in late], late)["ok"] for d in (0.003, -0.003))
            and not cmp_([(round(t + 0.004, 3), z, h) for t, z, h in late], late)["ok"])
    shifted = [(round(t + 0.069, 3), z, h) for t, z, h in fr(100)]
    def fs_(hd_, core_):
        """found_pct and shift_ms of find_shift (since 0.35.0-dev.3 it also returns segments, tested in t08)"""
        r = dts.find_shift(hd_, core_)
        return {"found_pct": r["found_pct"], "shift_ms": r["shift_ms"]}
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

    from trackforge_core.dts import first_frame as ff
    mg = sys.modules["trackforge_core.dts.merge"]                   # (dts.merge is the function)
    nal = lambda kind, text: bytes([kind << 1, 1]) + text   # noqa: E731
    vps, sps, sei, hdr, pic, pic2 = nal(32, b"v"), nal(33, b"s"), nal(39, b"x265 settings"), nal(39, b"HDR10+ of this frame"), nal(20, b"picture"), nal(1, b"next")
    head = [vps, sps, sei]
    box = b"\x01" + bytes(20) + b"\x03" + b"\x03" + b"".join(bytes([u[0] >> 1]) + b"\0\1" + len(u).to_bytes(2, "big") + u for u in head)
    raw = b"".join(len(u).to_bytes(4, "big") + u for u in (sei, pic))
    c.check("E18 H.265: header of the track and units of a frame are read", ff.header_units(box) == (head, 4) and ff.frame_units(raw, 4) == [sei, pic])
    add = ff.only_header_added
    c.check("E18 first frame: what is in the header may be put in, an SEI of the frame stays where it was", add([pic], [vps, sps, sei, pic], head)
            and add([hdr, pic], [vps, sei, hdr, pic], head) and add([pic], [pic], head) and add([vps, pic], [pic], head))
    c.check("E18 first frame: another SEI, a lost SEI, another picture, a lost or swapped unit = refused", not any(add(x, y, head) for x, y in (
        ([pic], [vps, sps, nal(39, b"x265 setting"), pic]), ([hdr, pic], [vps, sei, pic]), ([pic], [vps, sei, nal(20, b"pictura")]), ([pic, pic2], [sei, pic]),
        ([pic, pic2], [sei, pic2, pic]), ([pic], [sei, pic, hdr]), ([pic], [sei]), ([], [sei]))))
    real = mg.same_first_frame
    try:
        mg.same_first_frame = lambda *a: True
        vid, one, two = fr(50), fr(50, bad=(0,)), fr(50, bad=(0, 7))
        c.check("E18 only the first frame is looked at once more, a difference later = refused", mg._same_video(None, vid, one, 0.0015, "", 0, "", 0)[0]
                and mg._same_video(None, vid, two, 0.0015, "", 0, "", 0) == (False, "frame 7 differs") and not mg._same_packets(vid, one, 0.0015)[0])
    finally:
        mg.same_first_frame = real

    ch = lambda *ids: [(i, 10.0 * k, f"ch {k}") for k, i in enumerate(ids)]   # noqa: E731
    c.check("E19 chapters: new numbers only instead of 1, 2, 3; times and names always the same", mg._same_chapters(ch(1, 2, 3), ch(77, -5, 9)) and mg._same_chapters(ch(7, 9), ch(7, 9))
            and not mg._same_chapters(ch(7, 9), ch(7, 8)) and not mg._same_chapters(ch(1, 2), ch(7, 8)[::-1]) and not mg._same_chapters(ch(1, 2), ch(7, 8, 9))
            and mg._same_chapters([], []) and not mg._same_chapters([], ch(7)))

    # --- G: a finished film takes its place (0.35.1) -------------------------------------------------------------------
    real = os.replace, shutil.move, shutil.copy2, os.remove, mux_core.REPLACE_WAIT
    box = tempfile.mkdtemp(prefix="tf_replace_")
    film, part = os.path.join(box, "film.mkv"), os.path.join(box, "_gap_tmp_1.part")

    def put(**patch):
        """(error, what is in the folder, how many times it was tried) after replace_file with some calls replaced"""
        for n, t in ((film, "old film"), (part, "new film")):
            with open(n, "w", encoding="ascii") as fh:
                fh.write(t)
        tried, err = [], None
        os.replace = lambda s, d: tried.append(1) or patch.get("replace", lambda n, s, d: real[0](s, d))(len(tried), s, d)
        shutil.move = patch.get("move", real[1])
        shutil.copy2 = patch.get("copy", real[2])
        try:
            mux_core.replace_file(part, film)
        except OSError as e:
            err = e
        finally:
            os.replace, shutil.move, shutil.copy2 = real[:3]
        left = {}
        for n in os.listdir(box):
            with open(os.path.join(box, n), encoding="ascii") as fh:
                left[n] = fh.read()
            os.remove(os.path.join(box, n))
        return err, left, len(tried)

    def deny(*_a):
        raise PermissionError(errno.EACCES, "Access is denied")

    def other_disk(n, s, d):
        if s == part:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real[0](s, d)

    def full(s, d, **_k):
        with open(d, "w", encoding="ascii") as fh:
            fh.write("new")
        raise OSError(errno.ENOSPC, "No space left on device")

    def lost_answer(n, s, d):
        if n == 1:
            real[0](s, d)
        return deny() if n == 1 else real[0](s, d)
    mux_core.REPLACE_WAIT = 0
    both, new = {"film.mkv": "old film", "_gap_tmp_1.part": "new film"}, {"film.mkv": "new film"}
    try:
        err, left, n = put()
        c.check("G1 the new film replaces the old one at once", (err, left, n) == (None, new, 1), f"{err!r} {left}")
        err, left, n = put(replace=deny, move=deny)
        c.check("G2 the film is open elsewhere: tried several times, then an error; the old film is untouched, the new one is not lost here",
                isinstance(err, mux_core.ReplaceError) and err.code == "replace_failed" and left == both and n == mux_core.REPLACE_TRIES, f"{err!r} {left} {n}")
        c.check("G2 the error is said in both languages", all("Access is denied" in x and len(x) > 60 for x in (
            texts.mux_error_text(err.code, err.detail, "cs"), texts.mux_error_text(err.code, err.detail, "en"), texts.subs_fix_text(err.code, err.detail, "cs"),
            texts.subs_fix_text(err.code, err.detail, "en"))) and texts.gap_reason_text(err.code, "cs") != err.code, str(err))
        err, left, n = put(replace=lambda n, s, d: deny() if n < 3 else real[0](s, d), move=deny)
        c.check("G3 the other program lets go of it in a moment: done", (err, left, n) == (None, new, 3), f"{err!r} {left} {n}")
        err, left, n = put(replace=other_disk, move=deny)
        c.check("G4 from another disk: a copy next to the film first, nothing left behind", (err, left) == (None, new), f"{err!r} {left}")
        err, left, n = put(replace=other_disk, copy=full, move=deny)
        c.check("G5 from another disk without space: the old film is untouched, the unfinished copy is gone", isinstance(err, mux_core.ReplaceError) and left == both, f"{err!r} {left}")
        err, left, n = put(replace=lambda n, s, d: other_disk(n, s, d) if s == part else deny(), move=deny)
        c.check("G6 from another disk and the film is open: the same", isinstance(err, mux_core.ReplaceError) and left == both, f"{err!r} {left}")
        err, left, n = put(replace=lost_answer, move=deny)
        c.check("G7 a network disk moved the file and reported an error: done", (err, left) == (None, new), f"{err!r} {left}")
        if os.name == "nt":
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateFileW.restype = ctypes.c_void_p
            k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            for share, name in ((1, "reading only"), (3, "reading and writing"), (7, "everything, also deleting")):
                for n, t in ((film, "old film"), (part, "new film")):
                    with open(n, "w", encoding="ascii") as fh:
                        fh.write(t)
                h, err = k32.CreateFileW(film, 0x80000000, share, None, 3, 0, None), None
                try:
                    mux_core.replace_file(part, film)
                except OSError as e:
                    err = e
                finally:
                    k32.CloseHandle(h)
                left = {x: open(os.path.join(box, x), encoding="ascii").read() for x in os.listdir(box)}
                c.check(f"G8 Windows, the film is really open ({name}): the old film or the whole new one, never nothing"
                        f" – {'replaced' if err is None else 'left as it was'}", left == (new if err is None else both) and h not in (None, ctypes.c_void_p(-1).value), f"{err!r} {left}")
    finally:
        os.replace, shutil.move, shutil.copy2, os.remove, mux_core.REPLACE_WAIT = real
        shutil.rmtree(box, ignore_errors=True)

    # --- H: languages -------------------------------------------------------------------------------------------------
    from trackforge_core.plan import guess_language
    from trackforge_core.probe import normalize_lang
    got = {x: normalize_lang(x) for x in ("cs", "cs-CZ", "ces", "sk-SK", "en-US", "pt-BR", "de_DE", "el", "", None, "und", "xx")}
    c.check("H1 a code of two letters and one with a country", [got[x] for x in ("cs", "cs-CZ", "ces", "sk-SK", "en-US", "pt-BR", "de_DE", "el")] == ["cze", "cze", "cze", "slo", "eng", "por", "ger", "gre"]
            and got[""] == got[None] == got["und"] == "und", str(got))
    names = {"The.IT.Crowd.S01E01.mkv": "und", "English.Patient.1996.cze.srt": "cze", "Film (2001).cs.srt": "cze", "Film.2001.en.forced.srt": "eng", "Film.sk.ac3": "slo", "The Italian Job (2003).srt": "und",
             "It (2017).srt": "und", "Film.2001.1080p.CZ.ac3": "cze"}
    got = {n: guess_language(n) for n in names}
    c.check("H2 the language of a separate file: behind the title or at the end, never a word of the title", got == names, str({n: v for n, v in got.items() if v != names[n]}))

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
