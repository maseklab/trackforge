"""t04 – tracks and the command line: get_tracks of the new desktop app (core) = frozen app on every synthetic file,
probe / verify / errors of the command line, tool paths only as parameters."""
import glob
import os
import sys

from tfcheck import REPO, Checker, args, cli, ensure_roles_media, ensure_sync_media, load_suite, make_app, ref_legacy


def main():
    a = args(__doc__)
    c = Checker("t04_cli_probe")
    sync = ensure_sync_media(a.work)
    roles = ensure_roles_media(a.work)
    files = sorted(glob.glob(os.path.join(sync, "*.mkv")) + glob.glob(os.path.join(roles, "*.mkv")))
    dts_dir = os.path.join(a.work, "dts")
    files += sorted(glob.glob(os.path.join(dts_dir, "*.mkv")))
    ref = ref_legacy(a)
    if ref:
        old = make_app(load_suite(ref, "tf_ref4"))
        new = make_app(load_suite(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new4"))
        bad = []
        for f in files:
            t_old, t_new = old.get_tracks(f), new.get_tracks(f)
            if t_old != t_new:
                bad.append(os.path.basename(f))
        c.check(f"A1 get_tracks of the new app = frozen app on {len(files)} files (labels, flags, mkvmerge IDs, bit rate)",
                not bad, ", ".join(bad))
        d_old = [old.get_duration(f) for f in files[:5]]
        d_new = [new.get_duration(f) for f in files[:5]]
        c.check("A2 get_duration the same", d_old == d_new)
    else:
        c.skip("A1-A2 get_tracks", "frozen desktop app not available (--ref)")

    rc, data, err = cli("probe", *files[:3])
    c.check("B1 probe: JSON with tracks of 3 files", rc == 0 and data and data["ok"] and len(data["files"]) == 3, err[-300:])
    if data and data.get("files"):
        f0 = data["files"][0]
        c.check("B2 probe fields: audio with idx, mkv_id, lang_raw, codec, channels, flags; subs; mkv_v; duration",
                all(k in f0["audio"][0] for k in ("idx", "mkv_id", "lang_raw", "codec", "channels", "is_default", "is_ad", "is_comm"))
                and "subs" in f0 and "mkv_v" in f0 and f0["duration"])
    good, badf = os.path.join(sync, "good_24.mkv"), os.path.join(sync, "bad_pal24.mkv")
    # known solution −3.3333 s; the encoder's 256 samples of the dub (raw AC-3) and the start of the good file at −5 ms
    # make it −3.3386 s exactly (CLAUDE.md 8.5 point 13a) – anchors see the difference
    rc, data, err = cli("verify", good, badf, "--tempo", "0.96", "--delay", "-3.3335")
    ch = data["checks"][0] if rc == 0 and data and data.get("checks") else {}
    c.check("C1 verify of the known solution passes: anchors agree, residual −5.1 ms (±1 ms)",
            rc == 0 and data and data["passed"] and data["rule"] == "anchors" and ch.get("ok", 0) >= 20
            and ch.get("median") is not None and abs(ch["median"] + 0.0051) < 0.001, str(ch.get("median")) + err[-300:])
    rc, data, err = cli("verify", good, badf, "--tempo", "0.96", "--delay", "-3.3335", "--rule", "legacy")
    c.check("C1b --rule legacy: as up to 0.35.0-dev.2 (7 of 7 points within 80 ms)",
            rc == 0 and data and data["passed"] and data["rule"] == "legacy" and data["checks"][0]["ok"] == 7, err[-300:])
    rc, data, err = cli("verify", good, badf, "--tempo", "0.96", "--delay", "-2.5")
    c.check("C2 verify of a wrong delay (0.84 s off) fails (residual above 0.5 s)",
            rc == 0 and data and data["passed"] is False and data["checks"][0]["reason"] == "offset", str(data and data.get("checks", [{}])[0].get("reason")))
    rc, data, err = cli("verify", good, badf, "--tempo", "0.96", "--delay", "-3.3386", "--add", "2")
    roles = [x["role"] for x in data["checks"]] if rc == 0 and data else []
    c.check("C3 verify --add: the Czech track of the dub is checked too (reference + added, both pass)",
            roles == ["reference", "added"] and data["passed"] and data["added"] == [{"idx": 2, "lang": "cze", "same_lang_good": None}],
            str(data and [(x["role"], x["passed"], x["reason"]) for x in data.get("checks", [])]))
    rc, data, err = cli("solve", good, badf, "--add", "9")
    c.check("C4 solve --add of a track that is not there: error added_track_not_found",
            rc == 1 and data and data["ok"] is False and "added_track_not_found" in data["error"]["message"], str(data)[:200])
    rc, data, err = cli("solve", os.path.join(a.work, "missing.mkv"), badf)
    c.check("D1 missing file: error as JSON, exit code 1", rc == 1 and data and data["ok"] is False and data["error"]["code"], err[-200:])
    for cmd in (["probe"], ["roles"], ["dts", "scan"]):
        rc, data, err = cli(*cmd, files[0], os.path.join(a.work, "missing.mkv"))
        c.check(f"D4 {' '.join(cmd)} with a missing path: error not_found, nothing else (no empty result)",
                rc == 1 and data and data["ok"] is False and data["error"]["code"] == "not_found"
                and "missing.mkv" in data["error"]["message"] and "files" not in data, str(data)[:200])
    rc, data, err = cli("--ffprobe", "/nonexistent/ffprobe", "--ffmpeg", "/nonexistent/ffmpeg", "solve", good, badf)
    c.check("D2 tool path from the parameter (a wrong path = error, nothing found on PATH instead)",
            rc == 1 and data and data["ok"] is False, str(data)[:300])
    rc, data, err = cli("--pretty", "--out", os.path.join(a.work, "t04_probe.json"), "probe", files[0])
    c.check("D3 --out writes the JSON into a file", rc == 0 and os.path.exists(os.path.join(a.work, "t04_probe.json")))
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
