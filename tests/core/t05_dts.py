"""t05 – DTS cores: analysis, proof, merge (new file and in place), check of the result, refusals, command line,
a shifted core (removed only after a confirmation, DTS-HD never moved, the control track as information).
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
from trackforge_core.dts.scan import PROBE_TIMEOUT

EXPECTED = {
    "pair_h264.mkv": (1, "merged", None),
    "pair_hevc.mkv": (1, "merged", None),
    "pair_hevc_raw.mkv": (1, "merged", None),
    "pair_av1.mkv": (1, "merged", None),
    "pair_mpeg2.mkv": (1, "merged", None),
    "default_core.mkv": (1, "merged", None),
    "two_langs.mkv": (2, "merged", None),
    "core_differs.mkv": (1, "refused", "core_differs"),
    "core_extra1.mkv": (1, "merged", None),
    "core_extra6.mkv": (1, "merged", None),
    "core_extra7.mkv": (1, "refused", "core_differs"),
    "core_last.mkv": (1, "merged", None),
    "core_short.mkv": (1, "merged", None),
    "stereo_dts.mkv": (0, "nothing", "no_pairs"),
    "hd_only.mkv": (0, "nothing", "no_pairs"),
    "core_only.mkv": (0, "nothing", "no_pairs"),
    "core_jitter.mkv": (1, "merged", None),
    "core_shifted.mkv": (1, "waiting", "needs_confirmation"),
    "partial.mkv": (2, "merged", None),
    "shifted_core.mkv": (1, "waiting", "needs_confirmation"),
    "shifted_hd.mkv": (1, "waiting", "needs_confirmation"),
    "shifted_gap.mkv": (1, "waiting", "needs_confirmation"),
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
    c.check("A1 analysis: 22 files, 19 with a pair, 21 pairs, no read error",
            (tot["files"], tot["files_with_pairs"], tot["pairs"], tot["errors"]) == (22, 19, 21, 0), json.dumps(tot)[:300])
    c.check("A2 pairs per file as expected", all(len(by[f].pairs) == v[0] for f, v in EXPECTED.items()))
    c.check("A3 savings exactly from mkvmerge statistics, estimated only for the file mkvmerge has not made", tot["saving_estimated_files"] == 1 and tot["saving"] > 0)
    c.check("A4 frame counts: 5 pairs disagree (+1, +6, +7, −1, −200)",
            sorted(p.frames_diff for f in rep["files"] for p in f.pairs if p.frames_equal is False) == [-200, -1, 1, 6, 7])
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
    p6, pl = results["core_extra6.mkv"].proof[0], results["core_last.mkv"].proof[0]
    c.check("C8 0.35.0-dev.14: 6 extra frames at the end and other bits in the very last one are tolerated and said", p6["trail_extra"] == 6 and pl["last_differs"]
            and (pl["mismatched"], pl["matched"]) == (1, pl["core_frames"] - 1) and not p6["last_differs"], f"{p6} {pl}")
    r2 = dts.merge_file(ctx, os.path.join(work, "pair_h264.mkv"))
    c.check("C9 existing result is not overwritten", (r2.status, r2.reason) == ("refused", "output_exists"))

    # --- real-world variants: timestamp jitter, a shifted core, only some pairs proven ------------------------------
    pj = results["core_jitter.mkv"].proof[0]
    c.check("G1 core with 2 ms jitter of every 25th frame (same frames) is proven and merged",
            pj["ok"] and pj["matched"] == pj["core_frames"] and results["core_jitter.mkv"].status == "merged", json.dumps(pj))
    rs = results["core_shifted.mkv"]
    ps = rs.proof[0]
    c.check("G2 core with the same sound 69 ms later: proof core_shifted, shift measured from the frames",
            ps["verdict"] == "core_shifted" and ps["not_found"] == 0 and ps["found_pct"] > 99 and ps["shift_ms"] is not None and abs(ps["shift_ms"] - 69) <= 1,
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

    # --- a shifted core (CLAUDE.md 8.6): the only proposal is to remove it, always after a confirmation ----------------
    names = ("shifted_core.mkv", "shifted_hd.mkv", "shifted_gap.mkv", "core_shifted.mkv")
    sc, sh, sg, s0 = (results[f] for f in names)
    out_of = lambda f: os.path.join(work, f.replace(".mkv", ".dts_slouceno.mkv"))   # noqa: E731
    c.check("H1 every shifted core waits with the one proposal (remove the core), nothing written",
            all([x["action"] for x in results[f].proposals] == ["remove_core"] and not os.path.exists(out_of(f)) for f in names),
            str([results[f].proposals for f in names])[:400])
    x1, x2, x3, x0 = (results[f].proposals[0] for f in names)
    c.check("H2 control track: plays with DTS-HD / with the core (AC-3 made from the older core) / with DTS-HD after the "
            "missing frame / none in the file", [x["finding"] for x in (x1, x2, x3, x0)] ==
            ["agrees_hd", "agrees_core", "agrees_hd", "no_track"] and [x["track"] for x in (x1, x2, x3, x0)] == [3, 3, 3, None],
            str([(x["finding"], x["track"]) for x in (x1, x2, x3, x0)]))
    pg = sg.proof[0]
    c.check("H3 a frame missing in the core: proof by segments (0 ms, then −10.7 ms ±0.6), the control track's own offset "
            "measured where both agree", pg["verdict"] == "core_segments" and len(pg["segments"]) == 2
            and pg["segments"][0]["shift_ms"] == 0.0 and abs(pg["segments"][1]["shift_ms"] + 10.67) <= 0.6
            and sg.control[0]["bias_known"], json.dumps(pg["segments"]) + json.dumps(sg.control)[:300])
    c.check("H4 players start with the core only where it is the default track", [x["plays_core"] for x in (x1, x2, x3, x0)] ==
            [False, True, False, False])
    for f in names[:3]:
        wr = results[f].control[0]
        c.info(f"{f}: control track [{wr['track']}] DTS-HD {wr['hd_ms']} ms, core {wr['core_ms']} ms, offset {wr['bias_ms']} ms"
               f"{' measured' if wr['bias_known'] else ''}, {wr['agree']}/{wr['measured']} places, {wr['seconds']} s → {wr['finding']}")
    r = dts.merge_file(ctx, os.path.join(work, "shifted_hd.mkv"), accept_shifted=[dict(x2, shift_ms=-70.0)])
    c.check("H5 a confirmation of another shift (−70 ms) carries out nothing", r.status == "waiting"
            and not os.path.exists(out_of("shifted_hd.mkv")))

    def first_pts(path):
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_packets", "-read_intervals", "%+#1",
                              "-show_entries", "packet=pts_time", "-of", "json", path], capture_output=True, text=True).stdout
        pk = json.loads(out).get("packets") or []
        return float(pk[0]["pts_time"]) if pk else None

    for f, res, label in (("shifted_core.mkv", sc, "H6"), ("shifted_hd.mkv", sh, "H7"), ("shifted_gap.mkv", sg, "H8"),
                          ("core_shifted.mkv", s0, "H9")):
        r = dts.merge_file(ctx, os.path.join(work, f), accept_shifted=res.proposals)
        aud = [t for t in mkv_json(r.out_path)["tracks"] if t["type"] == "audio"] if r.out_path else []
        t_in, t_out = first_pts(os.path.join(work, f)), first_pts(r.out_path) if r.out_path else None
        want = ["DTS-HD Master Audio"] + (["AC-3"] if f != "core_shifted.mkv" else [])
        got = [t["codec"] for t in aud if t["codec"] in ("DTS-HD Master Audio", "DTS", "AC-3")]
        c.check(f"{label} {f} confirmed: the core removed, DTS-HD stays at its time ({t_in} s → {t_out} s), check passed",
                r.status == "merged" and r.applied == res.proposals and r.saved > 0 and got[:len(want)] == want
                and "DTS" not in got and t_out is not None and abs(t_in - t_out) <= 0.0011,
                f"{r.status} {r.reason} {r.detail[:200]} {got}")
        if f == "shifted_hd.mkv":
            c.check("H10 the core was the default track: Default moved to DTS-HD", r.default_moved == [1]
                    and aud and aud[0]["properties"].get("default_track"))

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

    # --- a network drive that stalls (0.35.0-dev.8) ---------------------------------------------------------------------
    class Stalled(Ctx):
        def __init__(self, times, **kw):
            super().__init__(**kw)
            self.times, self.asked, self.outs = times, {}, []

        def run_raw(self, cmd, **kw):
            if kw.get("timeout") == PROBE_TIMEOUT:
                self.asked[cmd[-1]] = self.asked.get(cmd[-1], 0) + 1
                if self.asked[cmd[-1]] <= self.times.get(os.path.basename(cmd[-1]), 0):
                    return -9, b"", b""
            return super().run_raw(cmd, **kw)

        def run(self, cmd, **kw):
            if "-o" in cmd:
                self.outs.append(cmd[cmd.index("-o") + 1])
            return super().run(cmd, **kw)
    st = os.path.join(work, "stalled")
    os.makedirs(st)
    for n in range(6):
        shutil.copy(os.path.join(src, "pair_hevc.mkv"), os.path.join(st, f"f{n}.mkv"))
    ev = []
    rep3 = dts.scan(Stalled({"f1.mkv": 1, "f2.mkv": 1, "f3.mkv": 2}, on_event=ev.append), [st])
    c.check("K1 files not read in time are read again: two found, one reported", (rep3["totals"]["files_with_pairs"], rep3["totals"]["errors"]) == (5, 1)
            and rep3["files"][3].error == "timeout" and [e["code"] for e in ev if "again" in e["code"]] == ["dts.scan.again", "dts.scan.again_done"] * 3
            and [e["error"] for e in ev if e.get("error")] == ["timeout"], str([e for e in ev if "again" in e["code"]]))
    sc = Stalled({f"f{n}.mkv": 9 for n in range(6)})
    rep3 = dts.scan(sc, [st])
    c.check("K2 the drive is gone: after three in a row no more waiting", rep3["totals"]["errors"] == 6 and sorted(sc.asked.values()) == [1, 1, 1, 2, 2, 2], str(sc.asked))
    seen = []
    sc = Stalled({}, progress=seen.append)
    r = dts.merge(sc, [os.path.join(st, "f0.mkv"), os.path.join(st, "f1.mkv")])
    c.check("K3 progress of the merge only grows, to the end; the unfinished film is not .mkv", r["totals"]["merged"] == 2 and seen == sorted(seen)
            and seen[-1] == 1.0 and len(seen) >= 6 and len(sc.outs) == 2 and all(x.endswith(".part") for x in sc.outs), f"{seen} {sc.outs}")

    # --- a pair that begins late (0.36.0-dev.1): FFprobe reads only the first 5 s, the kind of the DTS is not seen there -----
    lt = os.path.join(work, "late")
    os.makedirs(lt)
    film = os.path.join(lt, "late.mkv")
    subprocess.run(["mkvmerge", "-q", "-o", film, "--sync", "1:8000", "--sync", "2:8000", os.path.join(src, "pair_h264.mkv")], check=True)
    f = dts.scan_file(Ctx(), film)
    c.check("L1 DTS-HD that begins 8 s late is recognised, the pair is found", len(f.pairs) == 1 and f.pairs[0].hd.profile == "DTS-HD MA" and f.pairs[0].core.profile == "DTS", str(f))
    out, ev = os.path.join(lt, "elsewhere.mkv"), []
    r = dts.merge_file(Ctx(on_event=ev.append), film, out=out)
    c.check("L2 merged into the given file, the unfinished file was announced", r.status == "merged" and r.out_path == out and os.path.exists(out)
            and [e["path"].endswith(".part") and not os.path.exists(e["path"]) for e in ev if e["code"] == "file.part"] == [True], f"{r} {ev}")
    r = dts.merge_file(Ctx(), film, out=out)
    c.check("L3 the given file exists already: refused, nothing written", (r.status, r.reason) == ("refused", "output_exists") and sorted(os.listdir(lt)) == ["elsewhere.mkv", "late.mkv"], str(r))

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
    cw = os.path.join(work, "cli_shifted")
    os.makedirs(cw, exist_ok=True)
    shutil.copy(os.path.join(src, "shifted_gap.mkv"), os.path.join(cw, "shifted_gap.mkv"))
    rc, data, err = cli("dts", "verify", cw)
    f0 = (data or {}).get("files", [{}])[0]
    c.check("F3 command line dts verify: proof by segments, the control track and the proposal (nothing written)",
            rc == 0 and [p["verdict"] for p in f0.get("proof", [])] == ["core_segments"]
            and [w["finding"] for w in f0.get("control", [])] == ["agrees_hd"]
            and [x["action"] for x in f0.get("proposals", [])] == ["remove_core"] and len(os.listdir(cw)) == 1, err[-300:])
    rc, data, err = cli("dts", "merge", cw)
    c.check("F4 command line dts merge: waits for a confirmation", rc == 0 and data and data["totals"]["waiting"] == 1
            and data["results"][0]["proposals"][0]["action"] == "remove_core" and len(os.listdir(cw)) == 1, err[-300:])
    rc, data, err = cli("dts", "merge", "--accept-shifted", cw)
    c.check("F5 command line dts merge --accept-shifted: merged", rc == 0 and data and data["totals"]["merged"] == 1
            and os.path.exists(os.path.join(cw, "shifted_gap.dts_slouceno.mkv")), err[-300:])
    with open(os.path.join(a.work, "t05_dts.json"), "w", encoding="utf-8") as fh:
        json.dump({"totals": tot, "results": {f: r.to_dict() for f, r in results.items()}}, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
