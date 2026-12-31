"""t03 – sync on the synthetic set with known answers: frozen desktop app 0.35.0-dev.1 × new desktop app (calls the
core) × command line `solve`. The same decision, the same radar (points within ±60 ms – since 0.35.0-dev.3 every
piece is read exactly), tempo identical; the delay of the new app is exact (anchors, codec delay and the start of the
file – CLAUDE.md 8.5), the frozen app keeps its ±20 ms. The added Czech track is checked too (8.5 point 3).
The resulting MKV has the same tracks. Writes a protocol of the points (radar and verification) for the graph."""
import json
import os
import re
import subprocess
import sys

from tfcheck import REPO, SYNTH, Checker, args, cli, ensure_sync_media, ref_legacy

NTSC = 24000 / 1001
PRIMING = 256 / 48000      # samples the AC-3 encoder puts in front (CLAUDE.md 8.5 point 13)
# (good, dub, mode, expected tempo / None = refused / "any", delay of the dub source in s, speed of the dub, how)
CASES = [
    ("good_2398", "bad_one", "classic", 1.0, 2.5, 1.0, "resample"),
    ("good_2398", "bad_one", "envelope", 1.0, 2.5, 1.0, "resample"),
    ("good_2398", "bad_pal2398", "classic", NTSC / 25, 3.2, 25 / NTSC, "resample"),
    ("good_2398", "bad_pal2398", "envelope", NTSC / 25, 3.2, 25 / NTSC, "resample"),
    ("good_24", "bad_pal24", "classic", 0.96, 3.2, 25 / 24, "resample"),
    ("good_24", "bad_pal24", "envelope", 0.96, 3.2, 25 / 24, "resample"),
    ("good_2398", "bad_palpc", "classic", NTSC / 25, 3.2, 25 / NTSC, "atempo"),
    ("good_2398", "bad_cut", "classic", None, None, None, None),
    ("good_2398", "bad_one", "optical", "any", None, None, None),
]
DATE_RE = re.compile(r"(AUDIO|SUB)_SYNC_DATE=[^,\s]+")
POINT_RE = re.compile(r"^\s+Bod \[(\d+)/(\d+)\] \((\d+) %\)\.\.\. (?:Posun: (-?[\d.]+) s|nelze)")
NUM_RE = re.compile(r"-?\d+\.\d+")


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


def first_pts(path, idx):
    # JSON: newer FFprobe adds side data (Skip Samples) to the csv line
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", str(idx), "-show_packets", "-read_intervals", "%+#1",
                          "-show_entries", "packet=pts_time", "-of", "json", path], capture_output=True, text=True).stdout
    packets = json.loads(out).get("packets") or []
    return float(packets[0]["pts_time"]) if packets else None


def exact_delay(good, bad, delay_src, speed):
    """Delay with the encoder's samples and the starts of the tracks: the content of each track starts at
    first packet + 256 samples (FFmpeg marks them in the good file by a start of −5 ms, not in the raw AC-3 of the dub)."""
    c_g = first_pts(good, 1) + PRIMING
    c_b = first_pts(bad, 1) + PRIMING
    return -(delay_src + c_b) * speed + c_g


def radar_lines(lines):
    """Decisions of the radar (stable groups, jump, rescue scan): text without the offsets + the offsets."""
    out = []
    for ln in lines:
        if "Stabilní body shody" in ln or "SKOK V POSUNU" in ln or "záchranný sken" in ln:
            out.append((NUM_RE.sub("#", ln), [float(x) for x in NUM_RE.findall(ln)]))
    return out


def same_radar_lines(a, b, tol=0.06):
    return len(a) == len(b) and all(ta == tb and len(na) == len(nb) and all(abs(x - y) <= tol for x, y in zip(na, nb))
                                    for (ta, na), (tb, nb) in zip(a, b))


def radar_points(lines):
    pts = {}
    for ln in lines:
        m = POINT_RE.match(ln)
        if m:
            pts[(int(m.group(1)), int(m.group(2)), int(m.group(3)))] = float(m.group(4)) if m.group(4) else None
    return pts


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
    for n, (g, b, mode, exp_tempo, delay_src, speed, how) in enumerate(CASES, 1):
        tag = f"{b}_{mode}"
        good, bad = os.path.join(media, g + ".mkv"), os.path.join(media, b + ".mkv")
        r_old, l_old, _ = run_app(ref, good, bad, os.path.join(outd, f"old_{tag}.mkv"), mode)
        r_new, l_new, _ = run_app(new, good, bad, os.path.join(outd, f"new_{tag}.mkv"), mode)
        c.check(f"{n}.1 {tag}: the same decision as the frozen app ({'ok' if r_new and r_new['ok'] else 'refused'})",
                r_old is not None and r_new is not None and r_old["ok"] == r_new["ok"], f"{r_old} × {r_new}")
        p_old, p_new = radar_points(l_old), radar_points(l_new)
        far = [(k, p_old[k], p_new.get(k)) for k in p_old
               if (p_old[k] is None) != (p_new.get(k) is None) or (p_old[k] is not None and abs(p_old[k] - p_new[k]) > 0.06)]
        stable_old, stable_new = radar_lines(l_old), radar_lines(l_new)
        c.check(f"{n}.2 {tag}: the same radar ({len(p_new)} points within ±60 ms, the same stable groups and jumps)",
                p_old.keys() == p_new.keys() and not far and same_radar_lines(stable_old, stable_new),
                f"{far[:3]} | {stable_old} × {stable_new}")
        if exp_tempo is None:
            c.check(f"{n}.3 {tag}: refused (different cut)", r_new and r_new["ok"] is False)
        elif exp_tempo != "any":
            exp_delay = exact_delay(good, bad, delay_src, speed)
            tol_new = 0.001 if how == "resample" else 0.02
            nominal = -delay_src * speed
            c.check(f"{n}.3 {tag}: tempo {exp_tempo:.6f}, delay {exp_delay:+.4f} s (±{tol_new * 1000:.0f} ms; frozen app "
                    f"{nominal:+.3f} s ±20 ms)",
                    r_new and r_new["ok"] and abs(r_new["tempo"] - exp_tempo) < 1e-6 and abs(r_new["delay"] - exp_delay) <= tol_new
                    and r_old and r_old["ok"] and abs(r_old["tempo"] - exp_tempo) < 1e-6 and abs(r_old["delay"] - nominal) < 0.02,
                    f"new {r_new}, old {r_old}, exact {exp_delay:.6f}")
        if r_new and r_new["ok"] and r_old and r_old["ok"]:
            c.check(f"{n}.4 {tag}: resulting MKV has the same tracks", tracks_of(os.path.join(outd, f"old_{tag}.mkv"))
                    == tracks_of(os.path.join(outd, f"new_{tag}.mkv")))
        if r_new and r_new["ok"] and mode != "optical":
            anchors = [ln for ln in l_new if "jednoznačných míst" in ln]
            added = [ln for ln in l_new if "KONTROLNÍ MĚŘENÍ" in ln and "přidávaná stopa" in ln]
            c.check(f"{n}.5 {tag}: log of the anchors and of the added Czech track, both OVĚŘENO",
                    anchors and added and all("OVĚŘENO" in ln and "NEOVĚŘENO" not in ln for ln in anchors[-2:]),
                    f"{anchors[-2:]} {added}")
        rc, data, err = cli("solve", good, bad, "--mode", mode, "--points", "10", "--add", "2")
        okc = rc == 0 and data and data.get("ok")
        if okc and r_new:
            refused = ("refused_cut", "refused_parts", "unverified")
            same = (data["status"] in refused) == (not r_new["ok"])
            if r_new["ok"]:
                same = same and abs(data["tempo"] - r_new["tempo"]) < 1e-12 and abs(data["delay"] - r_new["delay"]) < 1e-9
            c.check(f"{n}.6 {tag}: command line solve = app (status {data['status']})", same,
                    f"{data.get('status')} {data.get('tempo')} {data.get('delay')}")
            protocol.append({"case": tag, "status": data["status"], "tempo": data.get("tempo"), "delay": data.get("delay"),
                             "exact_delay": exact_delay(good, bad, delay_src, speed) if delay_src is not None else None,
                             "radar": data.get("radar"), "verification": data.get("verification"),
                             "app_old": r_old, "app_new": r_new, "radar_old": {f"{k[0]}/{k[1]}": v for k, v in p_old.items()},
                             "radar_new": {f"{k[0]}/{k[1]}": v for k, v in p_new.items()}})
        else:
            c.check(f"{n}.6 {tag}: command line solve", False, err[-300:])
    with open(os.path.join(a.work, "t03_sync.json"), "w", encoding="utf-8") as fh:
        json.dump(protocol, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
