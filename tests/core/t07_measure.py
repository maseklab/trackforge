"""t07 – measurement of 0.35.0-dev.3 (CLAUDE.md 8.5) on synthetic pairs with known answers (make_measure_media.py):
anchors without the centre channel (5.1), laughter in a mono sitcom, the check of an added track (in sync, shifted,
cut; also against a track of the same language), jumps, the same frame rate (only 1:1), codec delay and the start of
a file, exact reading and a track starting at 11.84 s. Each case goes through the command line (`solve` / `verify`),
like the desktop app it calls the core. Writes the protocol t07_measure.json (anchors of every case for the graph)."""
import json
import os
import subprocess
import sys

import numpy as np

from tfcheck import Checker, args, cli, ensure_measure_media

# (name, good, dub, extra arguments, expected)
SOLVE = [
    ("c51", "c51_good", "c51_dub", ["--mode", "envelope"],
     {"status": "verified", "tempo": 1.0, "delay": -1.234, "tol": 0.002, "signals": ("bands",)}),
    ("sit", "sit_good", "sit_dub", ["--mode", "envelope"],
     {"status": "verified", "tempo": 1.0, "delay": 0.800, "tol": 0.005, "signals": ("bands",)}),
    ("add_ok", "add_good", "add_ok", ["--add", "1"],
     {"status": "verified", "tempo": 1.0, "delay": -2.0, "tol": 0.002, "roles": ("reference", "added")}),
    ("add_shift", "add_good", "add_shift", ["--add", "1"],
     {"status": "verified", "tempo": 1.0, "delay": -2.0, "tol": 0.002, "extra": -0.350}),
    ("add_cut", "add_good", "add_cut", ["--add", "1"],
     {"status": "unverified", "reason": "added", "failed": {"added": "jump"}}),
    ("add_cz_ok", "add_good_cz", "add_ok", ["--add", "1"],
     {"status": "verified", "tempo": 1.0, "delay": -2.0, "tol": 0.002, "roles": ("reference", "added", "dub_vs_dub")}),
    ("add_cz_shift", "add_good_cz", "add_shift", ["--add", "1"],
     {"status": "verified", "tempo": 1.0, "delay": -2.0, "tol": 0.002, "extra": -0.350}),
    ("jmp_small", "jmp_good", "jmp_small", [],
     {"status": "verified", "tempo": 1.0, "jump": (-0.070, 0.50)}),
    ("jmp_big", "jmp_good", "jmp_big", [],
     {"status": "unverified", "reason": "jump", "jump": (-0.200, 0.50)}),
    ("fps_same", "fps_good", "fps_dub", [],
     {"status": "unverified", "candidate": "1:1", "event": "tempo.same_fps"}),
    ("fps_nofps", "fps_good", "fps_dub", ["--no-fps"],
     {"status": "verified", "candidate": "23.976>24"}),
    ("late", "late_good", "cd_raw", [],
     {"status": "verified", "tempo": 1.0, "delay": 11.840, "tol": 0.001}),
]
# Residual of the same sound read differently (model 1:1, delay 0): CodecDelay and the start of the file (8.5 13a).
# cd_raw: raw AC-3 by mkvmerge – the encoder's 256 samples (5.333 ms) are not compensated; cd_prop: the same with
# CodecDelay. The good file (FFmpeg) has them marked by a start of −5 ms (1 ms timestamps of FFmpeg 6.1) or −5.333 ms
# (another version) – so −5.0 or −5.333 ms, and +0.333 or 0 ms; the band allows both and ±0.3 ms of measuring.
VERIFY = [("cd_raw", "cd_ffmpeg", "cd_raw", (-0.0056, -0.0047)), ("cd_prop", "cd_ffmpeg", "cd_prop", (-0.0003, 0.00065))]


def anchors_of(check):
    return [{"pct": p["pct"], "t": p["t_good"], "offset": p["offset"], "psr": p.get("psr"), "signal": p.get("method"),
             "counted": p.get("counted")} for p in check["points"]]


def run_solve(c, media, n, case, proto):
    name, g, b, extra, exp = case
    rc, d, err = cli("solve", os.path.join(media, g + ".mkv"), os.path.join(media, b + ".mkv"), *extra)
    if not c.check(f"{n}.1 {name}: solve ran", rc == 0 and d and d.get("ok"), err[-300:] or str(d)[:300]):
        return
    checks = (d.get("verification") or {}).get("checks", [])
    by_role = {ch["role"]: ch for ch in checks}
    c.info(f"{name}: {d['status']}, tempo {d.get('tempo')}, delay {d.get('delay')}, " +
           ", ".join(f"{ch['role']} {ch['ok']}/{ch['measured']} of {ch['total']} median "
                     f"{'-' if ch['median'] is None else round(ch['median'] * 1000, 1)} ms {ch['reason'] or ''}"
                     for ch in checks))
    c.check(f"{n}.2 {name}: status {exp['status']}", d["status"] == exp["status"], f"{d['status']} {d.get('message')}")
    if "tempo" in exp:
        c.check(f"{n}.3 {name}: tempo {exp['tempo']}", d.get("tempo") is not None and abs(d["tempo"] - exp["tempo"]) < 1e-9,
                str(d.get("tempo")))
    if "delay" in exp:
        c.check(f"{n}.4 {name}: delay {exp['delay']:+.4f} s (±{exp['tol'] * 1000:.0f} ms)",
                d.get("delay") is not None and abs(d["delay"] - exp["delay"]) <= exp["tol"], str(d.get("delay")))
    if "signals" in exp:
        ref = by_role.get("reference", {})
        used = [p.get("method", "").split("+")[0] for p in ref.get("points", []) if p.get("counted")]
        share = sum(1 for u in used if u in exp["signals"]) / max(1, len(used))
        c.check(f"{n}.5 {name}: anchors from {' / '.join(exp['signals'])} (at least half)", share >= 0.5 and len(used) >= 0.9 * ref.get("total", 1),
                f"{share:.0%} of {len(used)}: {sorted(set(used))}")
    if "roles" in exp:
        c.check(f"{n}.6 {name}: checks {', '.join(exp['roles'])} all passed",
                sorted(by_role) == sorted(exp["roles"]) and all(ch["passed"] for ch in checks),
                str({r: (ch["passed"], ch["reason"]) for r, ch in by_role.items()}))
    if "reason" in exp:
        c.check(f"{n}.7 {name}: reason {exp['reason']}", (d.get("message") or {}).get("reason") == exp["reason"],
                str(d.get("message")))
    for role, why in (exp.get("failed") or {}).items():
        ch = by_role.get(role)
        c.check(f"{n}.8 {name}: {role} failed with {why}", ch is not None and not ch["passed"] and ch["reason"] == why,
                str(ch and (ch["passed"], ch["reason"], ch["median"], ch["jumps"])))
    for role, med in (exp.get("median") or {}).items():
        ch = by_role.get(role)
        c.check(f"{n}.9 {name}: {role} median {med * 1000:+.0f} ms (±5 ms)",
                ch is not None and ch["median"] is not None and abs(ch["median"] - med) <= 0.005, str(ch and ch["median"]))
    if "extra" in exp:       # since 0.35.0-dev.9 the same offset in the whole film is added to the delay of the track
        a = (d.get("added_tracks") or [{}])[0]
        c.check(f"{n}.13 {name}: the track gets {exp['extra'] * 1000:+.0f} ms of its own (±3 ms)",
                a.get("ok") and abs(a["extra"] - exp["extra"]) <= 0.003, str(a))
    if "jump" in exp:
        size, pct = exp["jump"]
        ref = by_role.get("reference", {})
        jumps = [j for j in ref.get("jumps", []) if j.get("consistent")]
        c.check(f"{n}.10 {name}: jump {size * 1000:+.0f} ms around {pct:.0%} reported",
                len(jumps) == 1 and abs(jumps[0]["size"] - size) <= 0.005 and abs(jumps[0]["pct"] - pct) <= 0.05,
                str(ref.get("jumps")))
    if "candidate" in exp:
        c.check(f"{n}.11 {name}: candidate {exp['candidate']}", d.get("candidate") == exp["candidate"], str(d.get("candidate")))
    if "event" in exp:
        c.check(f"{n}.12 {name}: event {exp['event']}", any(e["code"] == exp["event"] for e in d.get("events", [])))
    proto.append({"case": name, "status": d["status"], "tempo": d.get("tempo"), "delay": d.get("delay"),
                  "candidate": d.get("candidate"), "message": d.get("message"), "expected": exp,
                  "checks": [{"role": ch["role"], "passed": ch["passed"], "reason": ch["reason"], "median": ch["median"],
                              "ok": ch["ok"], "measured": ch["measured"], "total": ch["total"], "jumps": ch["jumps"],
                              "limits": ch.get("limits"), "anchors": anchors_of(ch)} for ch in checks]})


def decode_all(path, sr=8000):
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.int16).astype(np.float64)


def direct_checks(c, media, n):
    """Reading of the core itself: start of a file, first packet, exact piece, silence in front of a late track.
    Prints what each source says about the starts (FFmpeg versions differ: 9.1 on Windows reported 0 where 6.1 has
    −5 ms) – the checks hold for every version."""
    from trackforge_core.context import Ctx, Tools
    from trackforge_core.measure import Track, extract_window, file_start, stream_info, track_start_sources
    ctx = Ctx(tools=Tools.find())
    p = lambda name: os.path.join(media, name + ".mkv")   # noqa: E731
    starts, firsts = {}, {}
    for name in ("cd_ffmpeg", "cd_raw", "cd_prop", "late_good"):
        starts[name] = file_start(ctx, p(name))
        firsts[name] = stream_info(ctx, Track(p(name), 0))[1]
        c.info(f"{name}: start of the file {starts[name] * 1000:+.3f} ms, first packet {firsts[name] * 1000:+.3f} ms, "
               f"sources {track_start_sources(ctx, Track(p(name), 0))}")

    def near(v, options, tol=0.0001):
        return any(abs(v - o) <= tol for o in options)
    c.check(f"{n}.1 start of a file: raw AC-3 0, CodecDelay −5.333 ms or 0, FFmpeg −5 / −5.333 ms or 0",
            near(starts["cd_raw"], (0.0,)) and near(starts["cd_prop"], (-0.005333, 0.0))
            and near(starts["cd_ffmpeg"], (-0.005, -0.005333, 0.0)), str(starts))
    first = firsts["late_good"]
    c.check(f"{n}.2 a track starting at 11.84 s: first packet {first:.4f} s", abs(first - 11.84) < 0.006, str(first))

    # exact piece = the same samples as a decode of the whole track (raw AC-3 without CodecDelay: sample i is at i / sr
    # in every FFmpeg version)
    sr = 8000
    full = decode_all(p("cd_raw"))
    t, dur = 100.0, 4.0
    w = extract_window(ctx, Track(p("cd_raw"), 0, 1), t, dur, sr=sr)[:, 0]
    i0 = int(round((t - starts["cd_raw"]) * sr))
    ref = full[i0 - 50:i0 + len(w) + 50]
    corr = [float(np.dot(w, ref[k:k + len(w)])) for k in range(101)]
    lag = int(np.argmax(corr)) - 50
    diff = float(np.max(np.abs(w - full[i0:i0 + len(w)]))) / max(1.0, float(np.max(np.abs(w))))
    c.check(f"{n}.3 exact reading at {t:.0f} s: shift {lag} samples, largest difference {diff:.1%}", lag == 0 and diff < 0.02,
            f"lag {lag}, diff {diff:.3f}")

    # a piece before the start of a late track: silence in front, then the sound from its first packet
    # (= the start of a decode of the whole track)
    w = extract_window(ctx, Track(p("late_good"), 0, 1), 5.0, 20.0, sr=sr)[:, 0]
    pad = int(round((first - 5.0) * sr))
    full = decode_all(p("late_good"))
    seg = w[max(0, pad):]
    ref = np.concatenate([np.zeros(50), full[:len(seg) + 50]])
    corr = [float(np.dot(seg, ref[k:k + len(seg)])) for k in range(101)]
    lag = 50 - int(np.argmax(corr))
    c.check(f"{n}.4 late track read from 5 s: {pad / sr:.3f} s of silence in front, then its first packet "
            f"(shift {lag} samples)", pad > 0 and not np.any(w[:pad]) and lag == 0 and len(w) == int(round(20.0 * sr)),
            f"silence {np.argmax(np.abs(w) > 0) / sr:.4f} s, lag {lag}, {len(w)} samples")


def main():
    a = args(__doc__)
    c = Checker("t07_measure")
    media = ensure_measure_media(a.work)
    proto = []
    for n, case in enumerate(SOLVE, 1):
        run_solve(c, media, n, case, proto)
    base = len(SOLVE)
    for k, (name, g, b, (lo, hi)) in enumerate(VERIFY, base + 1):
        rc, d, err = cli("verify", os.path.join(media, g + ".mkv"), os.path.join(media, b + ".mkv"), "--tempo", "1",
                         "--delay", "0")
        ok = rc == 0 and d and d.get("ok")
        ch = d["checks"][0] if ok and d.get("checks") else None
        got = f"{ch['median'] * 1000:+.2f} ms" if ch and ch.get("median") is not None else "-"
        c.check(f"{k}.1 {name}: residual {got} (expected {lo * 1000:+.2f}…{hi * 1000:+.2f} ms)",
                ch is not None and ch["passed"] and lo <= ch["median"] <= hi,
                str(ch and (ch["passed"], ch["median"], ch["reason"])) if ok else err[-300:])
        if ch:
            proto.append({"case": name, "verify": True, "expected_residual": [lo, hi], "median": ch["median"],
                          "anchors": anchors_of(ch)})
    direct_checks(c, media, base + len(VERIFY) + 1)
    with open(os.path.join(a.work, "t07_measure.json"), "w", encoding="utf-8") as fh:
        json.dump(proto, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
