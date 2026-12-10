"""t05 – DTS cores: analysis, proof, merge (new file and in place), check of the result, refusals, command line,
the witness for a shifted core (0.35.0-dev.3: proposal, confirmation, a shifted DTS-HD in the result).
Needs a DTS-HD MA sample (--dts-sample, see tests/synthetic/make_dts_media.py); without it the test is skipped."""
import hashlib
import json
import os
import shutil
import subprocess
import sys

from tfcheck import Checker, args, cli, ensure_dts_media

from trackforge_core import dts
from trackforge_core.context import Ctx

EXPECTED = {
    "pair_h264.mkv": (1, "merged", None),
    "pair_hevc.mkv": (1, "merged", None),
    "pair_av1.mkv": (1, "merged", None),
    "pair_mpeg2.mkv": (1, "merged", None),
    "default_core.mkv": (1, "merged", None),
    "two_langs.mkv": (2, "merged", None),
    "core_differs.mkv": (1, "refused", "core_differs"),
    "core_extra1.mkv": (1, "merged", None),
    "core_extra3.mkv": (1, "refused", "core_differs"),
    "core_short.mkv": (1, "merged", None),
    "stereo_dts.mkv": (0, "nothing", "no_pairs"),
    "hd_only.mkv": (0, "nothing", "no_pairs"),
    "core_only.mkv": (0, "nothing", "no_pairs"),
    "core_jitter.mkv": (1, "merged", None),
    "core_shifted.mkv": (1, "refused", "core_shifted"),
    "partial.mkv": (2, "merged", None),
    "witness_core_shifted.mkv": (1, "waiting", "needs_confirmation"),
    "witness_hd_shifted.mkv": (1, "waiting", "needs_confirmation"),
    "witness_gap.mkv": (1, "waiting", "needs_confirmation"),
}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def mkv_json(path):
    return json.loads(subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True).stdout)


def main():
    a = args(__doc__)
    c = Checker("t05_dts")
    if not a.dts_sample or not os.path.exists(a.dts_sample):
        c.skip("all", "no DTS-HD MA sample (--dts-sample / TF_DTS_SAMPLE)")
        return c.done()
    src = ensure_dts_media(a.work, a.dts_sample)
    work = os.path.join(a.work, "t05")
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(src, work)
    before = {f: sha(os.path.join(work, f)) for f in EXPECTED}
    ctx = Ctx()

    # --- analysis ---------------------------------------------------------------------------------------------
    rep = dts.scan(ctx, [work])
    tot = rep["totals"]
    by = {os.path.basename(f.path): f for f in rep["files"]}
    c.check("A1 analysis: 19 files, 16 with a pair, 18 pairs, no read error",
            (tot["files"], tot["files_with_pairs"], tot["pairs"], tot["errors"]) == (19, 16, 18, 0), json.dumps(tot)[:300])
    c.check("A2 pairs per file as expected", all(len(by[f].pairs) == v[0] for f, v in EXPECTED.items()))
    c.check("A3 savings exactly from mkvmerge statistics (no estimate)", tot["saving_estimated_files"] == 0 and tot["saving"] > 0)
    c.check("A4 frame counts: 4 pairs disagree (+1, +3, −1, −200)",
            sorted(p.frames_diff for f in rep["files"] for p in f.pairs if p.frames_equal is False) == [-200, -1, 1, 3])
    paths = dts.write_report(rep, os.path.join(a.work, "t05_report"), roots=[work])
    c.check("A5 protocol md / csv / json", all(os.path.exists(p) for p in paths.values())
            and "Uvolní se" in open(paths["md"], encoding="utf-8").read())
    rc, data, err = cli("dts", "scan", work)
    c.check("A6 command line dts scan = core", rc == 0 and data and data["totals"]["saving"] == tot["saving"], err[-300:])

    # --- merge into new files -----------------------------------------------------------------------------------
    results = {}
    for f, (npairs, status, reason) in EXPECTED.items():
        r = dts.merge_file(ctx, os.path.join(work, f))
        results[f] = r
        c.check(f"B {f}: {status}" + (f" ({reason})" if reason else ""), (r.status, r.reason) == (status, reason),
                f"{r.status} {r.reason} {r.detail[:300]}")
    c.check("C1 originals unchanged after merging into new files", all(sha(os.path.join(work, f)) == before[f] for f in EXPECTED))
    leftovers = [f for f in os.listdir(work) if f.startswith("_dts_tmp_")]
    c.check("C2 no temporary files left", not leftovers, str(leftovers))
    out = os.path.join(work, "pair_h264.dts_slouceno.mkv")
    j0, j1 = mkv_json(os.path.join(work, "pair_h264.mkv")), mkv_json(out)
    c.check("C3 result: the separate core is gone, the rest is there (video, DTS-HD, AC3, subtitles)",
            [t["codec"] for t in j1["tracks"]] == [t["codec"] for t in j0["tracks"] if t["id"] != 2])
    c.check("C4 result: attachments, chapters and global tags kept",
            j1["attachments"] == j0["attachments"] or [(x["file_name"], x["size"]) for x in j1["attachments"]] == [(x["file_name"], x["size"]) for x in j0["attachments"]])
    tags = subprocess.run(["mkvextract", out, "tags", "-"], capture_output=True, text=True).stdout
    c.check("C5 result: ENCODING_* and AUDIO_SYNC_* tags kept", "ENCODING_PRESET" in tags and "AUDIO_SYNC_CHECK" in tags)
    r = results["pair_h264.mkv"]
    c.check("C6 saved = size of the core track (±1 %)", r.saved > 0 and abs(r.saved - by["pair_h264.mkv"].saving) / by["pair_h264.mkv"].saving < 0.01,
            f"{r.saved} vs {by['pair_h264.mkv'].saving}")
    jd = mkv_json(os.path.join(work, "default_core.dts_slouceno.mkv"))
    aud = [t for t in jd["tracks"] if t["type"] == "audio"]
    c.check("C7 core was the default track → DTS-HD is default now", len(aud) == 1 and aud[0]["properties"].get("default_track") is True
            and results["default_core.mkv"].default_moved == [1])
    pr = results["core_extra1.mkv"].proof[0]
    c.check("C8 one extra core frame at the end tolerated and reported", pr["trail_extra"] == 1 and pr["ok"])
    r2 = dts.merge_file(ctx, os.path.join(work, "pair_h264.mkv"))
    c.check("C9 existing result is not overwritten", (r2.status, r2.reason) == ("refused", "output_exists"))

    # --- real-world variants: timestamp jitter, a shifted core, only some pairs proven ------------------------------
    pj = results["core_jitter.mkv"].proof[0]
    c.check("G1 core with 2 ms jitter of every 25th frame (same frames) is proven and merged",
            pj["ok"] and pj["matched"] == pj["core_frames"] and results["core_jitter.mkv"].status == "merged", json.dumps(pj))
    rs = results["core_shifted.mkv"]
    ps = rs.proof[0]
    c.check("G2 core with the same sound 69 ms later: refused as core_shifted, shift measured from the frames",
            rs.reason == "core_shifted" and ps["found_pct"] > 99 and ps["shift_ms"] is not None and abs(ps["shift_ms"] - 69) <= 1,
            json.dumps(ps))
    pd = results["core_differs.mkv"].proof[0]
    c.check("G3 one changed frame is not a shift (core_differs, no shift_ms)", pd["shift_ms"] is None and pd["found_pct"] > 99)
    rp = results["partial.mkv"]
    jp = mkv_json(os.path.join(work, "partial.dts_slouceno.mkv"))
    aud = [(t["codec"], t["properties"].get("language")) for t in jp["tracks"] if t["type"] == "audio"]
    c.check("G4 partly: the proven eng core removed, the differing cze core kept and reported",
            rp.status == "merged" and [(s["core"], s["reason"]) for s in rp.skipped] == [(4, "core_differs")]
            and aud == [("DTS-HD Master Audio", "eng"), ("DTS-HD Master Audio", "cze"), ("DTS", "cze")]
            and abs(rp.saved - by["partial.mkv"].pairs[0].saving) / by["partial.mkv"].pairs[0].saving < 0.01,
            f"{rp.status} {rp.skipped} {aud} {rp.saved}")

    # --- the witness (0.35.0-dev.3, CLAUDE.md 8.6): which track is out of sync ---------------------------------------
    wc, wh, wg = (results[f] for f in ("witness_core_shifted.mkv", "witness_hd_shifted.mkv", "witness_gap.mkv"))
    c.check("H1 core 69 ms later + AC-3 of the same sound: waits with the proposal to remove the core, nothing written",
            wc.proposals == [{"hd": 1, "core": 2, "lang": "eng", "action": "remove_core", "witness": 3}]
            and not os.path.exists(os.path.join(work, "witness_core_shifted.dts_slouceno.mkv")), json.dumps(wc.witness)[:400])
    c.check("H2 DTS-HD 69 ms later: waits with the proposal to shift DTS-HD by −69 ms (nothing lost at the start)",
            [(x["action"], x.get("sync_ms"), x.get("drop_ms")) for x in wh.proposals] == [("shift_hd", -69, 0)], json.dumps(wh.proposals))
    pg = wg.proof[0]
    c.check("H3 a frame missing in the core: proof by segments (0 ms, then −10.7 ms ±0.6), the witness's own offset measured "
            "where both agree, proposal to remove the core",
            pg["verdict"] == "core_segments" and len(pg["segments"]) == 2 and pg["segments"][0]["shift_ms"] == 0.0
            and abs(pg["segments"][1]["shift_ms"] + 10.67) <= 0.6 and wg.witness[0]["bias_known"]
            and [x["action"] for x in wg.proposals] == ["remove_core"], json.dumps(pg["segments"]) + json.dumps(wg.witness)[:300])
    w0 = results["core_shifted.mkv"]
    c.check("H4 a shifted core without another track of the same language: refused as before (no witness)",
            (w0.status, w0.reason) == ("refused", "core_shifted") and w0.witness and w0.witness[0]["reason"] == "no_witness")
    for f in ("witness_core_shifted.mkv", "witness_hd_shifted.mkv", "witness_gap.mkv"):
        wr = results[f].witness[0]
        c.info(f"{f}: witness [{wr['witness']}] DTS-HD {wr['hd_ms']} ms, core {wr['core_ms']} ms, offset {wr['bias_ms']} ms"
               f"{' measured' if wr['bias_known'] else ''}, {wr['agree']}/{wr['measured']} places, {wr['seconds']} s → {wr['decision']}")
    r = dts.merge_file(ctx, os.path.join(work, "witness_hd_shifted.mkv"),
                       accept_witness=[dict(wh.proposals[0], sync_ms=-70)])
    c.check("H5 a confirmation of another proposal (−70 ms) carries out nothing", r.status == "waiting"
            and not os.path.exists(os.path.join(work, "witness_hd_shifted.dts_slouceno.mkv")))
    rc_ = dts.merge_file(ctx, os.path.join(work, "witness_core_shifted.mkv"), accept_witness=wc.proposals)
    jc = mkv_json(os.path.join(work, "witness_core_shifted.dts_slouceno.mkv")) if rc_.out_path else {"tracks": []}
    c.check("H6 confirmed: the shifted core removed, DTS-HD and AC-3 kept, the check passed",
            rc_.status == "merged" and rc_.applied == wc.proposals
            and [t["codec"] for t in jc["tracks"] if t["type"] == "audio"] == ["DTS-HD Master Audio", "AC-3"],
            f"{rc_.status} {rc_.reason} {rc_.detail[:200]}")
    rh = dts.merge_file(ctx, os.path.join(work, "witness_hd_shifted.mkv"), accept_witness=wh.proposals)
    first, ja = None, []
    if rh.out_path:
        pk = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_packets", "-read_intervals", "%+#1",
                             "-show_entries", "packet=pts_time", "-of", "csv=p=0", rh.out_path], capture_output=True, text=True).stdout.split()
        first = float(pk[0]) if pk else None
        ja = [t["codec"] for t in mkv_json(rh.out_path)["tracks"] if t["type"] == "audio"]
    c.check("H7 confirmed: DTS-HD shifted by −69 ms (starts at 0 like the core did), the core removed, the check of the "
            "shifted frames passed", rh.status == "merged" and first is not None and abs(first) <= 0.001
            and ja == ["DTS-HD Master Audio", "AC-3"], f"{rh.status} {rh.reason} {rh.detail[:200]} first={first}")
    rg = dts.merge_file(ctx, os.path.join(work, "witness_gap.mkv"), accept_witness=True)
    c.check("H8 confirmed (all proposals): the core with a missing frame removed", rg.status == "merged" and rg.saved > 0,
            f"{rg.status} {rg.reason}")

    # --- in place --------------------------------------------------------------------------------------------------
    ip = os.path.join(work, "inplace.mkv")
    shutil.copy(os.path.join(src, "pair_hevc.mkv"), ip)
    size0 = os.path.getsize(ip)
    r = dts.merge_file(ctx, ip, in_place=True)
    c.check("D1 in place: original replaced, smaller by the core", r.status == "merged" and r.out_path == ip
            and os.path.getsize(ip) == size0 - r.saved and r.saved > 0, f"{r.status} {r.reason}")
    rep2 = dts.scan(ctx, [ip])
    c.check("D2 in place: a second analysis finds nothing (idempotent)", rep2["totals"]["files_with_pairs"] == 0)

    # --- the check catches a damaged result (e.g. read error over a network) ---------------------------------------
    ip2 = os.path.join(work, "damaged.mkv")
    shutil.copy(os.path.join(src, "pair_h264.mkv"), ip2)
    h0 = sha(ip2)

    class DamagingCtx(Ctx):
        def run(self, cmd, **kw):
            out_ = super().run(cmd, **kw)
            if os.path.basename(str(cmd[0])).startswith("mkvmerge") and "-o" in cmd:
                tmp = cmd[cmd.index("-o") + 1]
                with open(tmp, "r+b") as fh:
                    fh.seek(os.path.getsize(tmp) // 2)
                    fh.write(b"\x00" * 4096)
            return out_
    r = dts.merge_file(DamagingCtx(), ip2, in_place=True)
    c.check("E1 damaged result (4 KB of zeros) is refused, original untouched", r.status == "refused" and sha(ip2) == h0,
            f"{r.status} {r.reason} {r.detail[:200]}")
    c.check("E2 no temporary file left after the refusal", not [f for f in os.listdir(work) if f.startswith("_dts_tmp_")])
    real_du = shutil.disk_usage
    try:
        shutil.disk_usage = lambda p: real_du(p)._replace(free=1024)
        r = dts.merge_file(ctx, ip2, in_place=True)
    finally:
        shutil.disk_usage = real_du
    c.check("E3 not enough free space → nothing is written", (r.status, r.reason) == ("error", "no_space") and sha(ip2) == h0)

    # --- command line ------------------------------------------------------------------------------------------------
    cl = os.path.join(work, "cli")
    os.makedirs(cl, exist_ok=True)
    shutil.copy(os.path.join(src, "two_langs.mkv"), os.path.join(cl, "two_langs.mkv"))
    rc, data, err = cli("dts", "merge", cl)
    c.check("F1 command line dts merge (new file)", rc == 0 and data and data["totals"]["merged"] == 1
            and os.path.exists(os.path.join(cl, "two_langs.dts_slouceno.mkv")), err[-300:])
    rc, data, err = cli("dts", "merge", "--in-place", os.path.join(cl, "two_langs.mkv"))
    c.check("F2 command line dts merge --in-place", rc == 0 and data and data["results"][0]["status"] == "merged"
            and data["results"][0]["out_path"].endswith("two_langs.mkv"), err[-300:])
    cw = os.path.join(work, "cli_witness")
    os.makedirs(cw, exist_ok=True)
    shutil.copy(os.path.join(src, "witness_gap.mkv"), os.path.join(cw, "witness_gap.mkv"))
    rc, data, err = cli("dts", "verify", cw)
    f0 = (data or {}).get("files", [{}])[0]
    c.check("F3 command line dts verify: proof by segments and the witness's decision (nothing written)",
            rc == 0 and [p["verdict"] for p in f0.get("proof", [])] == ["core_segments"]
            and [w["decision"] for w in f0.get("witness", [])] == ["remove_core"] and len(os.listdir(cw)) == 1, err[-300:])
    rc, data, err = cli("dts", "merge", cw)
    c.check("F4 command line dts merge: waits for a confirmation", rc == 0 and data and data["totals"]["waiting"] == 1
            and data["results"][0]["proposals"][0]["action"] == "remove_core" and len(os.listdir(cw)) == 1, err[-300:])
    rc, data, err = cli("dts", "merge", "--accept-witness", cw)
    c.check("F5 command line dts merge --accept-witness: merged", rc == 0 and data and data["totals"]["merged"] == 1
            and os.path.exists(os.path.join(cw, "witness_gap.dts_slouceno.mkv")), err[-300:])
    with open(os.path.join(a.work, "t05_dts.json"), "w", encoding="utf-8") as fh:
        json.dump({"totals": tot, "results": {f: r.to_dict() for f, r in results.items()}}, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
