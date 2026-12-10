"""t03 – sync on the synthetic set with known answers: frozen desktop app 0.35.0-dev.1 × new desktop app (calls the
core) × command line `solve`. Same decision, tempo and delay, the log of the new app identical line by line, the
resulting MKV with the same tracks. Writes a protocol of the points (radar and verification) for the graph."""
import json
import os
import re
import subprocess
import sys

from tfcheck import REPO, SYNTH, Checker, args, cli, ensure_sync_media, ref_legacy

NTSC = 24000 / 1001
# (good, dub, mode, expected tempo or None = refused, expected delay)
CASES = [
    ("good_2398", "bad_one", "classic", 1.0, -2.5),
    ("good_2398", "bad_one", "envelope", 1.0, -2.5),
    ("good_2398", "bad_pal2398", "classic", NTSC / 25, -3.2 * 25 / NTSC),
    ("good_2398", "bad_pal2398", "envelope", NTSC / 25, -3.2 * 25 / NTSC),
    ("good_24", "bad_pal24", "classic", 0.96, -3.2 * 25 / 24),
    ("good_24", "bad_pal24", "envelope", 0.96, -3.2 * 25 / 24),
    ("good_2398", "bad_palpc", "classic", NTSC / 25, -3.2 * 25 / NTSC),
    ("good_2398", "bad_cut", "classic", None, None),
    ("good_2398", "bad_one", "optical", "any", None),
]
DATE_RE = re.compile(r"(AUDIO|SUB)_SYNC_DATE=[^,\s]+")


def run_app(suite, good, bad, out, mode):
    r = subprocess.run([sys.executable, os.path.join(SYNTH, "run_legacy.py"), "sync", suite, good, bad, out, mode],
                       capture_output=True)
    text = r.stdout.decode("utf-8", "ignore")
    res = None
    for line in text.splitlines():
        if line.startswith("RESULT "):
            res = json.loads(line[7:])
    lines = [DATE_RE.sub(r"\1_SYNC_DATE=*", ln.replace(os.path.basename(out), "OUT.mkv")) for ln in text.splitlines()]
    return res, lines, r.returncode


def tracks_of(path):
    if not os.path.exists(path):
        return None
    d = json.loads(subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True).stdout)
    return [(t["type"], t["codec"], t["properties"].get("language"), t["properties"].get("default_track"),
             t["properties"].get("audio_channels")) for t in d["tracks"]]


def main():
    a = args(__doc__)
    c = Checker("t03_sync_synthetic")
    media = ensure_sync_media(a.work)
    ref = ref_legacy(a)
    if not ref:
        c.skip("A reference", "frozen desktop app not available (--ref)")
        return c.done()
    new = os.path.join(REPO, "legacy", "TrackForge.py")
    outd = os.path.join(a.work, "t03")
    os.makedirs(outd, exist_ok=True)
    protocol = []
    for n, (g, b, mode, exp_tempo, exp_delay) in enumerate(CASES, 1):
        tag = f"{b}_{mode}"
        good, bad = os.path.join(media, g + ".mkv"), os.path.join(media, b + ".mkv")
        r_old, l_old, _ = run_app(ref, good, bad, os.path.join(outd, f"old_{tag}.mkv"), mode)
        r_new, l_new, _ = run_app(new, good, bad, os.path.join(outd, f"new_{tag}.mkv"), mode)
        c.check(f"{n}.1 {tag}: new app = frozen app (ok, tempo, delay)", r_old is not None and r_old == r_new, f"{r_old} != {r_new}")
        diff = [(x, y) for x, y in zip(l_old, l_new) if x != y]
        c.check(f"{n}.2 {tag}: log identical line by line ({len(l_new)} lines)", not diff and len(l_old) == len(l_new),
                f"{len(diff)} different, first: {diff[:1]}")
        if exp_tempo is None:
            c.check(f"{n}.3 {tag}: refused (different cut)", r_new and r_new["ok"] is False)
        elif exp_tempo != "any":
            c.check(f"{n}.3 {tag}: known answer tempo {exp_tempo:.6f}, delay {exp_delay:.3f} s (±20 ms)",
                    r_new and r_new["ok"] and abs(r_new["tempo"] - exp_tempo) < 1e-6 and abs(r_new["delay"] - exp_delay) < 0.02,
                    f"{r_new}")
        if r_new and r_new["ok"]:
            c.check(f"{n}.4 {tag}: resulting MKV has the same tracks", tracks_of(os.path.join(outd, f"old_{tag}.mkv"))
                    == tracks_of(os.path.join(outd, f"new_{tag}.mkv")))
        rc, data, err = cli("solve", good, bad, "--mode", mode, "--points", "10")
        okc = rc == 0 and data and data.get("ok")
        if okc and r_new:
            if r_new["ok"] or data["status"] in ("refused_cut", "refused_parts", "unverified"):
                same = (data["status"] in ("refused_cut", "refused_parts", "unverified")) == (not r_new["ok"])
                if r_new["ok"]:
                    same = same and abs(data["tempo"] - r_new["tempo"]) < 1e-12 and abs(data["delay"] - r_new["delay"]) < 1e-9
                c.check(f"{n}.5 {tag}: command line solve = app (status {data['status']})", same, f"{data.get('status')} {data.get('tempo')} {data.get('delay')}")
            protocol.append({"case": tag, "status": data["status"], "tempo": data.get("tempo"), "delay": data.get("delay"),
                             "radar": data.get("radar"), "verification": data.get("verification"),
                             "app_old": r_old, "app_new": r_new})
        else:
            c.check(f"{n}.5 {tag}: command line solve", False, err[-300:])
    with open(os.path.join(a.work, "t03_sync.json"), "w", encoding="utf-8") as fh:
        json.dump(protocol, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
