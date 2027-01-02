"""t21 – subtitles in the core (0.35.0-dev.10, make_subs_media.py). The desktop app 0.35.0-dev.8 with its own code and the new one
give the same: roles of all subtitle tracks with the same sentences, forced captions taken out of PGS and VobSub byte by byte, and films
after ASS → SRT, removing of duplicates and empty tracks and adding of a forced track (tracks, flags, names, packets, attachments).
On purpose different: an empty PGS track is found, and a film is never replaced by one that has other tracks than it should."""
import json
import os
import shutil
import subprocess
import sys

from t14_mux import info, meta, packets
from tfcheck import REPO, Checker, args, cli, denied, ensure_subs_media, load_suite, make_app, ref_subs_legacy

STEPS = [("deduplicate_subtitles_in_mkv", "dups", 3), ("deduplicate_subtitles_in_mkv", "roles", 0), ("deduplicate_subtitles_in_mkv", "pgs_none", 0),
         ("clean_single_mkv_subtitles", "dups", 1), ("clean_single_mkv_subtitles", "roles", 0),
         ("convert_ass_to_srt_in_mkv", "ass", 2), ("convert_ass_to_srt_in_mkv", "roles", 0), ("convert_ass_to_srt_in_mkv", "dups", 1), ("convert_ass_to_srt_in_mkv", "pgs", 0),
         ("process_forced_pgs_on_single_file", "pgs", -1), ("process_forced_pgs_on_single_file", "pgs_has", 0),
         ("process_forced_pgs_on_single_file", "pgs_none", 0), ("process_forced_pgs_on_single_file", "ass", 0)]


def subs_of(path):
    return [t for t in info(path)["tracks"] if t["type"] == "subtitles"]


def words(path):
    return "\n".join(subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:s:{n}", "-f", "srt", "-"], capture_output=True, text=True, encoding="utf-8").stdout
                     for n in range(len(subs_of(path))))


def main():
    a = args(__doc__)
    c = Checker("t21_subs")
    d = ensure_subs_media(a.work)
    m = lambda n: os.path.join(d, n + ".mkv")   # noqa: E731
    outd = os.path.join(a.work, "t21")
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(outd)
    new_s = load_suite(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new21")
    ref = ref_subs_legacy(a)
    old_s = load_suite(ref, "tf_dev8") if ref else None
    if not ref:
        c.skip("A comparison with 0.35.0-dev.8", "the old app is not in the git history here")
    from trackforge_core import subs, subs_fix
    from trackforge_core.context import Cancelled, Ctx
    ctx = Ctx()

    # ------------------------------------------------------------------------------------------------- A: analysis
    tracks, res = subs.scan_file(ctx, m("roles"))
    want = ["full", "sdh", "forced", "commentary", "full", "forced", "sdh", "full", "sdh", "commentary"]
    c.check(f"A1 roles of {len(tracks)} tracks", [res[t["idx"]]["role"] for t in tracks][:10] == want, str([res[t["idx"]]["role"] for t in tracks]))
    some = res[tracks[4]["idx"]]
    c.check("A2 a PGS with some forced captions: 6 of 96 can be taken out", (some["forced"], some["n_forced"], some["n"], some["extractable"]) == ("some", 6, 96, True), str(some))
    if ref:
        old = old_s.subs_analyze(m("roles"), tracks, subs.get_duration(ctx, m("roles")), "ffmpeg", shutil.which("mkvextract"))
        same = [k for k in old for f in ("role", "label", "confidence", "reason", "mismatch", "n", "n_forced", "extractable", "forced_info")
                if old[k][f] != new_s.subs_result_cs(res[k])[f]]
        c.check(f"A3 the same roles, numbers and Czech sentences as in dev.8 ({len(old)} tracks)", len(old) == len(tracks) and not same, str(same))
        for label, tool in (("without mkvextract (FFmpeg)", ""),):
            part = Ctx()
            part.tools.mkvextract = tool
            r2 = subs.analyze(part, m("roles"), tracks, 600.0)
            o2 = old_s.subs_analyze(m("roles"), tracks, 600.0, "ffmpeg", None)
            c.check(f"A4 {label}: the same as dev.8", all(o2[k]["reason"] == new_s.subs_result_cs(r2[k])["reason"] for k in o2)
                    and any("mkvextract" in o2[k]["reason"] for k in o2))
    ex = os.path.join(outd, "x")
    os.makedirs(ex)
    files = subs.extract(ctx, m("roles"), tracks, ex)
    for name, f, n in (("PGS", files[tracks[4]["idx"]], 6), ("VobSub", files.get(tracks[10]["idx"]) if len(tracks) > 10 else None, 6)):
        if not f:
            c.skip(f"A5 {name}", "FFmpeg did not make DVD subtitles")
            continue
        o = [os.path.join(outd, f"{who}{os.path.splitext(f)[1]}") for who in ("new", "old")]
        got = subs.filter_forced(f, o[0])
        both = got == (old_s.subs_filter_forced(f, o[1]) if ref else got)
        parts = [o] + ([[x[:-4] + ".sub" for x in o]] if name == "VobSub" else [])
        c.check(f"A5 {name}: {got} forced captions taken out" + (", the same bytes as dev.8" if ref else ""), got == n and both and (not ref or all(
            open(x, "rb").read() == open(y, "rb").read() for x, y in parts)))
    ev = subs.pgs_events(subs.pgs_read(os.path.join(outd, "new.sup")))
    src = [e for e in subs.pgs_events(subs.pgs_read(files[tracks[4]["idx"]])) if e[2]]
    c.check("A6 the taken out PGS has the same times", [e[:2] for e in ev] == [e[:2] for e in src] and len(ev) == 6, f"{ev[:2]} {src[:2]}")
    rc, r, _e = cli("--lang", "en", "subs", m("roles"))
    c.check("A7 command line subs", rc == 0 and [t["role"] for t in r["files"][0]["tracks"]][:10] == want
            and r["files"][0]["tracks"][4]["forced_text"] == "forced: 6 of 96 → can be taken out", str(r)[:300])
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "sub_roles.py"), m("pgs")], capture_output=True, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    c.check("A8 tools/sub_roles.py", r.returncode == 0 and "lze vytáhnout" in r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")[-300:])
    seen = []
    c.check("A9 cancel stops the reading", _cancelled(lambda: subs.scan_file(Ctx(cancel=lambda: len(seen) > 3 or seen.append(1)), m("roles")), Cancelled))

    # ------------------------------------------------------------------------------------------------- B: changes of a film
    def app_of(suite):
        app = make_app(suite)
        app.temp_dir_var.set(outd)
        app.current_proc = None
        return app
    new, old_app = app_of(new_s), app_of(old_s) if ref else None
    for what, name, gone in STEPS:
        got = {}
        for who, app in (("old", old_app), ("new", new)):
            if app is None:
                continue
            f = os.path.join(outd, who, name + ".mkv")
            os.makedirs(os.path.dirname(f), exist_ok=True)
            shutil.copyfile(m(name), f)
            del app._lines[:]
            getattr(app, what)(f)
            got[who] = (meta(f), packets(f), sorted(os.listdir(os.path.dirname(f))), "\n".join(app._lines), words(f) if name == "ass" else "")
            shutil.rmtree(os.path.dirname(f))
        n = len(subs_of(m(name))) - sum(1 for t in got["new"][0][0] if "S_" in json.dumps(t) or "subtitles" in json.dumps(t))
        tag = f"B {what} on {name}"
        c.check(f"{tag}: {n} tracks less, nothing left behind", n == gone and got["new"][2] == [name + ".mkv"], f"{n} × {gone} {got['new'][2]}\n{got['new'][3][-600:]}")
        if name == "ass" and what.startswith("convert"):       # on purpose different: dev.8 left the drawings in the text
            c.check(f"{tag}: no drawing is left as text" + (f" (dev.8 kept {len(got['old'][0][0]) - len(got['new'][0][0])} track of them)" if ref else ""),
                    "m 0 0 l" not in got["new"][4] and (not ref or "m 0 0 l" in got["old"][4]), got["new"][4][:300])
        elif name == "dups" and what.startswith("convert"):    # … and it took a cover for a font
            c.check(f"{tag}: the cover stays" + (", otherwise the same film as from dev.8" if ref else ""), got["new"][0][-1] and (not ref or not got["old"][0][-1]
                    and got["old"][0][:-1] == got["new"][0][:-1] and len(got["new"][1]) == len(got["old"][1]) + 1 and not set(got["old"][1]) - set(got["new"][1])),
                    f"{got['new'][0][-1]} {len(got['new'][1])}")
        elif ref:
            c.check(f"{tag}: the same film as from dev.8 ({len(got['new'][1])} packets)", got["old"][:2] == got["new"][:2],
                    f"{got['old'][0]}\n × {got['new'][0]}\n{got['new'][3][-500:]}")

    # ------------------------------------------------------------------------------------------------- C: what is new
    f = os.path.join(outd, "empty.mkv")
    shutil.copyfile(m("empty"), f)
    before = len(subs_of(f))
    r = subs_fix.drop_empty(ctx, f)
    left = [t["codec"] for t in subs_of(f)]
    c.check(f"C1 empty tracks: PGS without a packet and SRT without a word go away ({before} → {len(left)})", r.status == "changed" and before == 3 and left == ["SubRip/SRT"],
            f"{r} {left}")
    f = os.path.join(outd, "wrong.mkv")
    shutil.copyfile(m("ass"), f)
    size = os.path.getsize(f), packets(f)
    real = subs_fix.mkvmerge_info
    subs_fix.mkvmerge_info = lambda x, p: real(x, p) if p == f else {"tracks": [{"type": "video"}]}       # the new film lost its sound
    try:
        r = subs_fix.ass_to_srt(ctx, f)
    finally:
        subs_fix.mkvmerge_info = real
    c.check("C2 the new film has other tracks than it should: the old one stays", (r.status, r.reason) == ("failed", "check_streams") and not r.removed
            and (os.path.getsize(f), packets(f)) == size and not [x for x in os.listdir(outd) if ".part" in x], str(r))
    broken = Ctx()
    broken.tools.ffmpeg = sys.executable
    for what in (subs_fix.dedup, subs_fix.drop_empty, subs_fix.ass_to_srt):
        shutil.copyfile(m("ass"), f)
        r = what(broken, f)
        c.check(f"C3 {what.__name__}: FFmpeg fails = nothing changes", r.status == "unchanged" and packets(f) == size[1], str(r))
    for name, what in (("ass", subs_fix.ass_to_srt), ("empty", subs_fix.drop_empty)):
        shutil.copyfile(m(name), f)
        was = packets(f)
        with denied(f):
            r = what(ctx, f)
        c.check(f"C5 {what.__name__}: the film is open in another program = it stays as it was", (r.status, r.reason, r.removed) == ("failed", "replace_failed", [])
                and os.path.exists(f) and packets(f) == was and not [x for x in os.listdir(outd) if ".part" in x], str(r))
    # what an independent review of 0.36.0-dev.8 found: the cover went away with the fonts, and other subtitles lost their Default flag
    cover, film = os.path.join(outd, "cover.jpg"), os.path.join(outd, "covered.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", cover], check=True)
    subprocess.run(["mkvmerge", "-q", "-o", film, m("ass"), "--attachment-mime-type", "image/jpeg", "--attach-file", cover], check=False)
    files = [x["file_name"] for x in info(film)["attachments"]]
    r = subs_fix.ass_to_srt(ctx, film)
    c.check(f"C6 ASS to SRT takes the fonts away, the cover stays ({files})", r.status == "changed" and len(files) == 2 and [x["file_name"] for x in info(film)["attachments"]] == ["cover.jpg"],
            f"{r.status} {info(film)['attachments']}")
    flags = {}
    for clear in (False, True):
        shutil.copyfile(m("pgs"), f)
        r = subs_fix.add_forced(ctx, f, clear_default=clear)
        flags[clear] = r.status, [t["properties"]["default_track"] for t in subs_of(f)]
    was = [t["properties"]["default_track"] for t in subs_of(m("pgs"))]
    c.check("C7 a forced track is added and the other subtitles keep their Default flag, unless it is to be cleared", flags[False][0] == flags[True][0] == "changed"
            and len(flags[False][1]) == len(was) + 1 and flags[False][1].count(True) == was.count(True) > 0 and not any(flags[True][1]), f"{was} {flags}")
    r = subs_fix.drop_empty(ctx, os.path.join(d, "media_version.txt"))
    c.check("C4 not a film: a reason, no exception", (r.status, r.reason) == ("failed", "probe_failed"), str(r))
    return c.done()


def _cancelled(fn, kind):
    try:
        fn()
    except kind:
        return True
    return False


if __name__ == "__main__":
    raise SystemExit(main())
