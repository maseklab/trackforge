"""t14 – putting the resulting film together (0.35.0-dev.6): the desktop app 0.35.0-dev.5, which did it itself, × the new
app, which calls trackforge_core.mux. The same decision about the sync is given to both, so nothing is measured.

A  the same mkvmerge and FFmpeg commands (order of the options aside) and the same result: every packet with its time,
   names, flags, languages, chapters, order of the tracks
B  the errors fixed in dev.6: the old app is shown wrong, the new one right
C  the core by itself: nothing left behind, sources untouched"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np

from tfcheck import Checker, Var, args, cli, denied, ensure_mux_media, load_suite, make_app, ref_mux_legacy, REPO

from trackforge_core import fallback, gap, mux, probe, recording
from trackforge_core.context import Cancelled, Ctx

NO_VALUE = {"--no-audio", "--no-subtitles", "--no-video", "--no-chapters", "--no-attachments"}
RECORD = []
_Popen = subprocess.Popen


class Recorder(_Popen):
    def __init__(self, cmd, *a, **k):
        RECORD.append([str(x) for x in cmd] if isinstance(cmd, (list, tuple)) else [str(cmd)])
        super().__init__(cmd, *a, **k)


def tool(cmd):
    return os.path.splitext(os.path.basename(cmd[0]))[0].lower()


def fname(path):
    n = os.path.basename(path)
    return "STRETCHED" if re.match(r"(cz_fixed|dub)_\d+\.ac3$", n) else n


def mux_command(cmd):
    """mkvmerge command → (inputs with their options in any order, order of the tracks)."""
    inputs, opts, order, i = [], [], None, 1
    while i < len(cmd):
        x = cmd[i]
        if x == "-o":
            i += 2
        elif x == "--track-order":
            order = cmd[i + 1]
            i += 2
        elif x in NO_VALUE:
            opts.append((x, ""))
            i += 1
        elif x.startswith("--"):
            opts.append((x, cmd[i + 1]))
            i += 2
        else:
            inputs.append((fname(x), sorted(opts)))
            opts = []
            i += 1
    return inputs, order


def audio_command(cmd):
    """FFmpeg command without what changed on purpose (-copyts, how much it prints) and without folders."""
    c = [x for x in cmd[1:] if x != "-copyts"]
    k = c.index("-v")
    del c[k:k + 2]
    return [fname(x) if os.sep in x or "/" in x else x for x in c]


def commands(rec):
    m = [mux_command(c) for c in rec if tool(c) == "mkvmerge" and "-o" in c]
    a = [audio_command(c) for c in rec if tool(c) == "ffmpeg" and "ac3" in c]
    return m, a


def packets(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-map", "0", "-c", "copy", "-f", "framemd5", "-"],
                       capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x and not x.startswith("#")]


def info(path):
    return json.loads(subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True, encoding="utf-8").stdout)


def meta(path):
    d = info(path)
    keys = ("language", "track_name", "default_track", "forced_track", "flag_commentary", "flag_visual_impaired",
            "flag_hearing_impaired", "minimum_timestamp", "codec_id", "audio_channels")
    return [(t["id"], t["type"]) + tuple(t["properties"].get(k) for k in keys) for t in d.get("tracks", [])], \
        [c.get("num_entries") for c in d.get("chapters", [])], len(d.get("attachments", []))


def onset(path, idx):
    """When the tone of a track starts on the timeline of the MKV (s)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-map", f"0:{idx}", "-af",
                        "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True)
    x = np.abs(np.frombuffer(r.stdout, "f4"))
    return float(np.argmax(x > 0.1)) / 48000 if len(x) and x.max() > 0.1 else None


def near(a, b, tol=0.012):
    return a is not None and abs(a - b) <= tol


def solution(tempo, delay, drift):
    return SimpleNamespace(radar={"all": [], "valid": [], "win_sec": 0}, source="radar", status="verified", message={},
                           verification=SimpleNamespace(passed=True), tempo=tempo, delay=delay, drift=drift, added=[],
                           apply=lambda items: None, verified_by=lambda: "")


class Sel(list):
    """A list box with everything selected."""
    def curselection(self):
        return range(len(self))


def make(path, name):
    suite = load_suite(path, name)
    app = make_app(suite)
    app.style_names = Var(suite.STYLE_NAMES_OPTIONS[0])
    app.style_clear_default = Var(False)
    app.style_order = Var(False)
    app.root = SimpleNamespace(after=lambda *a: None)
    app.save_config = lambda *a: None
    app.plan_prepare_forced = lambda e, src, tmp: e["virtual"]["ready"]
    app.current_proc = None
    return suite, app


def pair(app, suite, good, bad, out, tempo, delay, drift, plan=None, chap=(True, False), subs=True):
    tg, tb = app.get_tracks(good), app.get_tracks(bad)
    suite.tfc_sync.solve_sync = lambda *a, **k: solution(tempo, delay, drift)
    all_subs = [(0, t) for t in tg["subs"]] + [(1, t) for t in tb["subs"]] if subs else []
    p = plan(app, tg, tb) if plan else None
    ga, ba = (([e["t"] for e in p if e["src"] == s and e["kind"] == "audio"] for s in (0, 1)) if p else
              (tg["audio"], tb["audio"]))
    return app.analyze_and_mux_pair(good, bad, out, 1, 1, 10, "Klasický", list(ga), chap[0], list(ba), chap[1],
                                    all_subs, tg["mkv_v"], interactive=False, plan=p)


def manual(app, suite, good, bad, out, delay, fps_src, fps_tgt):
    box = SimpleNamespace(config=lambda **k: None)
    app.m_file_good, app.m_file_bad = good, bad
    app.m_t_good, app.m_t_bad = app.get_tracks(good), app.get_tracks(bad)
    app.lb_m_good_aud, app.lb_m_bad_aud = Sel(app.m_t_good["audio"]), Sel(app.m_t_bad["audio"])
    app.lb_m_good_sub, app.lb_m_bad_sub = Sel(app.m_t_good["subs"]), Sel(app.m_t_bad["subs"])
    app.ent_m_delay, app.ent_m_fps_src, app.ent_m_fps_tgt = Var(delay), Var(fps_src), Var(fps_tgt)
    app.var_m_chap_good, app.var_m_chap_bad = Var(True), Var(False)
    app.btn_global_cancel = app.btn_m_start = box
    said = []
    suite.filedialog.asksaveasfilename = lambda **k: out
    for n in ("showinfo", "showerror", "showwarning"):
        setattr(suite.messagebox, n, lambda *a, _n=n, **k: said.append((_n, a)))
    before = set(threading.enumerate())
    app.start_manual_sync()
    for t in set(threading.enumerate()) - before:
        t.join(120)
    return bool(said) and said[-1][0] == "showinfo"


def big_plan(media, stretch_forced=True):
    """The preview with everything: another order, a renamed track, flags, a left out track, external files, extracted
    forced subtitles of the dub file."""
    def build(app, tg, tb):
        es = app.plan_build_entries(tg, tb, lambda *a: True)
        by = {(e["src"], e["kind"], e["t"]["lang_raw"]): e for e in es}
        cz, sk = by[(1, "audio", "cze")], by[(1, "audio", "slo")]
        cz.update(name="Dabing ČT", default=True)
        sk.update(vi=True)
        by[(0, "subs", "eng")].update(hi=True, name="SDH")
        ext_t = {"idx": "x1", "mkv_id": 0, "lang_raw": "cze", "codec": "subrip", "title_raw": ""}
        ext = dict(cz, src=2, kind="subs", t=ext_t, external={"path": os.path.join(media, "cp1250.srt"), "delay_ms": 700},
                   name="Externí", default=False, forced=False)
        ext_a = dict(cz, src=2, kind="audio", t=dict(ext_t, idx="x2", codec="ac3"), name="", default=False,
                     external={"path": os.path.join(media, "en2.ac3"), "delay_ms": -300})
        subs = [e for e in es if e["kind"] == "subs"]
        virt = dict(cz, src=1, kind="subs", t=dict(ext_t, idx="v5"), forced=True, name="", default=False,
                    virtual={"source": subs[0]["t"], "ready": os.path.join(media, "forced.srt")})
        gone = dict(virt, virtual={"source": subs[0]["t"], "ready": None})
        audio = [e for e in es if e["kind"] == "audio" and not e["comment"]]
        return [ext_a] + audio[::-1] + [virt, gone] + subs[::-1] + [ext]
    return build


def main():
    a = args(__doc__)
    c = Checker("t14_mux")
    d = ensure_mux_media(a.work)
    m = lambda n: os.path.join(d, n)  # noqa: E731
    outd = os.path.join(a.work, "t14")
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(outd)
    new_s, new = make(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new")
    ref = ref_mux_legacy(a)
    old_s, old = make(ref, "tf_dev5") if ref else (None, None)
    subprocess.Popen = Recorder
    PAL = 24 / 25

    # ---------------------------------------------------------------- A: the same as before
    def both(tag, fn):
        res = {}
        for who, suite, app in (("old", old_s, old), ("new", new_s, new)):
            out = os.path.join(outd, f"{who}_{re.sub(r'[^A-Za-z0-9]+', '_', tag)}", "OUT.mkv")
            os.makedirs(os.path.dirname(out))
            del RECORD[:]
            try:
                ok = fn(app, suite, out)
            except Exception as e:
                ok = f"{type(e).__name__}: {e}"
            res[who] = (ok, commands(list(RECORD)), out, sorted(os.listdir(os.path.dirname(out))))
        o, n = res["old"], res["new"]
        c.check(f"A {tag}: the same commands", o[0] is True and n[0] is True and n[1][0] and o[1] == n[1],
                f"{o[0]} × {n[0]}\n   old {o[1]}\n   new {n[1]}")
        if o[0] is True and n[0] is True:
            po, pn = packets(o[2]), packets(n[2])
            c.check(f"A {tag}: the same result ({len(pn)} packets, tracks, flags, names, chapters)",
                    len(pn) > 900 and po == pn and meta(o[2]) == meta(n[2]) and n[3] == ["OUT.mkv"],
                    f"{len(po)} × {len(pn)} {meta(o[2])} × {meta(n[2])} {n[3]}")
        return res

    if ref:
        g, b = m("good.mkv"), m("dub.mkv")
        both("move later", lambda app, s, o: pair(app, s, g, b, o, 1.0, 0.45, 0.0))       # over 0.5 s: t17
        both("move earlier, no trim", lambda app, s, o: pair(app, s, g, b, o, 1.0, -5.5, 0.0))
        both("stretched (PAL), subtitles", lambda app, s, o: pair(app, s, g, b, o, PAL, -0.8, 1.6))
        both("FLAC = never trimmed", lambda app, s, o: pair(app, s, g, m("dub_flac.mkv"), o, 1.0, 0.4, 0.0))
        both("no subtitles", lambda app, s, o: pair(app, s, g, b, o, PAL, 0.5, 1.6, subs=False))
        both("preview, moved", lambda app, s, o: pair(app, s, g, b, o, 1.0, 0.5, 0.0, plan=big_plan(d)))
        both("preview, stretched", lambda app, s, o: pair(app, s, g, b, o, PAL, 0.5, 1.6, plan=big_plan(d)))

        def remux(app, s, o):
            app.s_t_good = app.get_tracks(g)
            plan = [e for e in big_plan(d)(app, app.s_t_good, {"audio": [dict(app.s_t_good["audio"][0], lang_raw=x) for x in ("cze", "slo")],
                                                              "subs": []}) if e["src"] != 1]
            return app.single_remux_plan(g, o, plan, False)
        both("remux without a dub", remux)
        both("Chirurg, moved", lambda app, s, o: manual(app, s, g, b, o, "-1200", "25", "25"))
        both("Chirurg, stretched", lambda app, s, o: manual(app, s, g, b, o, "400", "25", "24"))
        for keep in ("Ponechat původní ze zdroje", "Automaticky (1. zvuk ANO, titulky NE)"):
            for app in (old, new):
                app.default_flag_mode = Var(keep)
            both(f"Default: {keep.split()[0]}", lambda app, s, o: pair(app, s, g, b, o, 1.0, 0.5, 0.0))
        for app in (old, new):
            app.default_flag_mode = Var("Vypnout u všech stop (vše NE)")
    else:
        c.skip("A the same as 0.35.0-dev.5", "the app is not available (git show 986b222)")

    # ---------------------------------------------------------------- B: fixed errors
    apps = ([("dev.5", old)] if ref else []) + [("new", new)]
    n_copy = [0]

    def copy(name):
        n_copy[0] += 1
        dst = os.path.join(outd, f"b{n_copy[0]}_{name}")
        shutil.copy(m(name), dst)
        return dst

    for name, want in (("loss_0.mkv", 5.0), ("loss_plus.mkv", 7.5), ("loss_minus.mkv", 3.5)):
        got = {}
        for who, app in apps:
            f1, f2 = copy(name), copy(name)
            app.generate_ac3_fallback_in_mkv(f1)
            tab = app.create_fallback_tracks(f2, app.get_tracks(f2)["audio"], "E-AC3", "640k", "256k", False, "", False)
            got[who] = (onset(f1, 2), onset(tab, 2), onset(f1, 1))
        c.check(f"B1 fallback of {name[:-4]}: plays with its source at {want} s (automatic and the tab)",
                all(near(x, want) for x in got["new"]), str(got))
        if ref and want == 5.0:
            fb = [subprocess.run(["mkvextract", os.path.join(outd, x), "tracks", f"2:{os.path.join(outd, x)}.ac3"],
                                 capture_output=True) and open(os.path.join(outd, x) + ".ac3", "rb").read()
                  for x in ("b1_loss_0.mkv", "b3_loss_0.mkv")]
            c.check("B1 a source without a shift: the fallback is byte for byte the same as before", fb[0] and fb[0] == fb[1])
        elif ref and want == 7.5:
            c.check(f"B1 (dev.5 was wrong: {got['dev.5'][0]:.3f} s)", not near(got["dev.5"][0], want))
        elif ref:               # dev.5 lost a part of one packet; how much depends on the size of the FLAC blocks of the encoder
            c.info(f"dev.5: {got['dev.5'][0]:.3f} s")
    # commentary flag of a fallback made in the tab
    f = copy("good.mkv")
    out = new.create_fallback_tracks(f, new.get_tracks(f)["audio"][1:], "AC3", "640k", "256k", False, "", False)
    c.check("B1 fallback of a commentary keeps the commentary flag",
            info(out)["tracks"][3]["properties"].get("flag_commentary") is True, str(meta(out)))

    got = {}
    for who, suite, app in ((("dev.5", old_s, old),) if ref else ()) + (("new", new_s, new),):
        out = os.path.join(outd, f"late_{who}.mkv")
        pair(app, suite, m("good.mkv"), m("dub_late.mkv"), out, PAL, 0.0, 1.6)
        got[who] = onset(out, 3)
    c.check("B2 the dub file starts 1 s later as a whole, stretched: the dub at 6.25 s", near(got["new"], 6 / PAL, 0.03), str(got))
    if ref:
        c.check(f"B2 (dev.5 was wrong: {got['dev.5']:.3f} s)", not near(got["dev.5"], 6 / PAL, 0.03))

    for tag, tempo, delay, want in (("moved later", 1.0, 0.5, [0.5, 20.5]), ("moved earlier", 1.0, -1.256, [0.0, 18.744]), ("stretched (PAL)", PAL, 0.5, [0.5, 20 / PAL + 0.5])):
        out = os.path.join(outd, f"chapters_{delay}_{tempo:.2f}.mkv")
        pair(new, new_s, m("good.mkv"), m("dub.mkv"), out, tempo, delay, 1.6 if tempo != 1 else 0.0, chap=(False, True))
        txt = subprocess.run(["mkvextract", out, "chapters", "-s", "-"], capture_output=True, text=True, encoding="utf-8").stdout
        got = [int(h) * 3600 + int(k) * 60 + float(s) for h, k, s in re.findall(r"CHAPTER\d+=(\d+):(\d+):([\d.]+)", txt)]
        c.check(f"B2b chapters of the dub go with it, {tag}", len(got) == 2 and all(abs(x - y) < 0.003 for x, y in zip(got, want)) and "Dub" in txt, (got, want))

    broken = Var(sys.executable)       # a program that fails at once with FFmpeg's arguments
    for tag, what, src in (("ASS → SRT", "convert_ass_to_srt_in_mkv", "ass.mkv"),
                           ("empty subtitles", "clean_single_mkv_subtitles", "good.mkv")):
        left = {}
        for who, app in apps:
            f = copy(src)
            good_ff, app.ffmpeg_var = app.ffmpeg_var, broken
            getattr(app, what)(f)
            app.ffmpeg_var = good_ff
            left[who] = meta(f)
        c.check(f"B3 {tag}: FFmpeg fails = the file stays as it was", left["new"] == meta(m(src)), str(left["new"]))
        if ref:
            c.check(f"B3 (dev.5 lost {len(meta(m(src))[0]) - len(left['dev.5'][0])} tracks)", len(left["dev.5"][0]) < len(meta(m(src))[0]))
    f = copy("ass.mkv")
    new.convert_ass_to_srt_in_mkv(f)
    tr = [t["properties"] for t in info(f)["tracks"]]
    c.check("B4 ASS → SRT keeps the flags hearing impaired and commentary, and the cover (it used to go with the fonts)",
            [t["codec_id"] for t in tr[2:]] == ["S_TEXT/UTF8"] * 2 and tr[2].get("flag_hearing_impaired") is True
            and tr[3].get("flag_commentary") is True and [x["file_name"] for x in info(f)["attachments"]] == ["cover.jpg"], str(tr[2:]))
    f = copy("good.mkv")
    before = packets(f)
    new.clean_single_mkv_subtitles(f)
    c.check("B4 the cleaner keeps subtitles with text", packets(f) == before)

    try:
        new.run_postprocessing_pipeline(copy("silent.mkv"), expected_dur=40)
        got = "no error"
    except new_s.IntegrityError as e:
        got = str(e)
    c.check("B5 a result without sound: error instead of 'done', the file stays", "neprošel kontrolou integrity" in got
            and any(x.endswith("silent.mkv") for x in os.listdir(outd)), got)
    new.run_postprocessing_pipeline(copy("silent.mkv"), expected_dur=40, expect_audio=False)
    c.check("B5 without sound on purpose (nothing chosen in the preview): no error", True)

    src = copy("good.mkv")
    size = os.path.getsize(src), packets(src)[:50]
    try:
        pair(new, new_s, src, m("dub.mkv"), src, 1.0, 0.5, 0.0)
        got = "written"
    except Exception as e:
        got = str(e)
    c.check("B6 output = source: refused before the measurement, the source untouched", "přes zdrojový soubor" in got
            and (os.path.getsize(src), packets(src)[:50]) == size, got)
    if ref:
        o_src = copy("good.mkv")
        pair(old, old_s, o_src, m("dub.mkv"), o_src, 1.0, 0.5, 0.0)
        c.check("B6 (dev.5 overwrote the source)", os.path.getsize(o_src) != size[0])

    # ---------------------------------------------------------------- C: the core by itself
    tg = new.get_tracks(m("good.mkv"))
    tb = new.get_tracks(m("dub.mkv"))
    job = lambda out, **k: mux.Job(good=m("good.mkv"), dub=m("dub.mkv"), out=out, video_ids=tg["mkv_v"],  # noqa: E731
                                   items=[mux.Item(0, "audio", tg["audio"][0]), mux.Item(1, "audio", tb["audio"][0])], **k)
    cdir = os.path.join(outd, "core", "new folder")
    out = os.path.join(cdir, "film.mkv")
    mux.run(Ctx(), job(out, delay_ms=300))
    first = packets(out)
    c.check("C1 a folder that does not exist is made, nothing but the result in it", os.listdir(cdir) == ["film.mkv"] and first)
    err = None
    bad = job(out, delay_ms=300)
    bad.items[1].track = dict(bad.items[1].track, lang_raw="this is not a language")
    try:
        mux.run(Ctx(), bad)
    except Exception as e:
        err = e
    c.check("C2 mkvmerge fails: an error, the older result stays, nothing left behind", err is not None
            and os.listdir(cdir) == ["film.mkv"] and packets(out) == first, repr(err))
    t0, err = time.time(), None
    try:
        mux.run(Ctx(cancel=lambda: time.time() - t0 > 0.05), job(out, tempo=PAL, stretch=True))
    except Cancelled as e:
        err = e
    c.check("C3 cancelled: the older result stays, nothing left behind", err is not None
            and os.listdir(cdir) == ["film.mkv"] and packets(out) == first)
    codes = []
    for o in (m("dub.mkv"), m("good.mkv")):
        try:
            mux.run(Ctx(), job(o))
        except mux.MuxError as e:
            codes.append(e.code)
    c.check("C4 output over the dub or the good file is refused", codes == ["output_is_source"] * 2, str(codes))
    f = copy("loss_0.mkv")
    size = os.path.getsize(f)
    err = None
    try:
        fallback.add_tracks(Ctx(), f, [fallback.Spec(dict(new.get_tracks(f)["audio"][0], idx=9))], f)
    except Exception as e:
        err = e
    c.check("C5 fallback fails: the file stays as it was, nothing left behind", err is not None and os.path.getsize(f) == size
            and not [x for x in os.listdir(outd) if x.startswith("_")], repr(err))
    subprocess.run(["mkvpropedit", "-q", f, "--edit", "track:v1", "--set", "flag-default=1", "--edit", "track:a1", "--set", "flag-default=1"], check=True)
    size = os.path.getsize(f)
    fallback.add_tracks(Ctx(), f, [fallback.Spec(new.get_tracks(f)["audio"][0])], os.path.join(cdir, "ac3.mkv"), clear_default=True)
    flags = [(t["type"], t["properties"]["default_track"]) for t in info(os.path.join(cdir, "ac3.mkv"))["tracks"]]
    os.remove(os.path.join(cdir, "ac3.mkv"))
    c.check("C5b with the Default flags cleared the picture keeps its own", flags[0] == ("video", True) and flags[1] == ("audio", False) and len(flags) == 3, str(flags))
    c.check("C6 trimming: how far the dub reaches, never with FLAC", abs(mux.overhang(40, 46, 0.96, -0.8) - 7.1167) < 1e-3
            and mux.can_trim([{"codec": "ac3"}]) and not mux.can_trim([{"codec": "ac3"}, {"codec": "FLAC"}])
            and mux.timecode(3723.4567) == "01:02:03.457")

    # 0.35.1: the film (or the older result) is open in another program at the very end
    err, there = [], (packets(out), packets(f), sorted(os.listdir(cdir)), sorted(os.listdir(outd)))
    for film, fn in ((out, lambda: mux.run(Ctx(), job(out, delay_ms=500))),
                     (f, lambda: fallback.add_tracks(Ctx(), f, [fallback.Spec(new.get_tracks(f)["audio"][0])], f))):
        try:
            with denied(film):
                fn()
        except mux.ReplaceError as e:
            err.append(e.code)
    c.check("C7 the film is open in another program: an error, the film stays as it was, nothing left behind", err == ["replace_failed"] * 2
            and os.path.exists(out) and os.path.exists(f) and (packets(out), packets(f), sorted(os.listdir(cdir)), sorted(os.listdir(outd))) == there, f"{err} {os.listdir(cdir)}")

    def pitch(path, idx):
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2", "-t", "2", "-i", path, "-map", f"0:{idx}", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True)
        x = np.frombuffer(r.stdout, "<i2").astype(float)
        return round(float(np.argmax(np.abs(np.fft.rfft(x * np.hanning(len(x)))))) * 8000 / len(x), -1) if len(x) else None
    # a recording: FFprobe has the tracks as they come in the data, mkvmerge sorts them or does not know all of them
    tone = lambda *f: [x for k in f for x in ("-f", "lavfi", "-i", f"sine={k}:r=48000:d=12")]                              # noqa: E731
    rec, lost = os.path.join(outd, "recording.mpg"), os.path.join(outd, "recording.m2ts")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=12", *tone(300, 700, 1100, 1500), *(x for k in range(5) for x in ("-map", str(k))),
                    "-c:v", "mpeg2video", "-c:a", "ac3", "-c:a:1", "mp2", "-f", "vob", rec], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", rec, "-map", "0", "-c", "copy", "-f", "mpegts", "-mpegts_m2ts_mode", "1", lost], check=True)
    got, said = [], []
    for path in (rec, lost):
        seen = Ctx(on_event=said.append)
        t = probe.probe_tracks(seen, path)
        order = [x["id"] for x in info(path)["tracks"] if x["type"] == "audio"]
        for a in t["audio"]:
            o = os.path.join(cdir, "rec.mkv")
            mux.run(Ctx(), mux.Job(good=m("good.mkv"), dub=path, out=o, video_ids=tg["mkv_v"], items=[mux.Item(0, "audio", tg["audio"][0]), mux.Item(1, "audio", a)], delay_ms=0))
            got.append((os.path.basename(path), a["idx"], a["mkv_id"], pitch(path, a["idx"]), pitch(o, 2), len(probe.probe_tracks(Ctx(), o)["audio"]) == 2))
            os.remove(o)
        got.append((order, [a["mkv_id"] for a in t["audio"]]))
    c.check("C8 a recording, where the tools count the tracks differently: the chosen track is the one that gets into the film", len([x for x in got if len(x) > 2]) >= 6 and
            all(x[3] == x[4] and x[5] for x in got if len(x) > 2) and {x[3] for x in got if len(x) > 2 and x[0] == "recording.mpg"} == {300, 700, 1100, 1500}, got)
    c.check("C8b … a track mkvmerge cannot read is not offered, the log says which one", [e["codec"] for e in said if e["code"] == "probe.unread"] in (["mp2"], []) and
            len(probe.probe_tracks(Ctx(), lost)["audio"]) + len([e for e in said if e["code"] == "probe.unread"]) == 4, [e for e in said if e["code"] == "probe.unread"])
    mix = [{"index": 1, "codec_name": "ac3"}, {"index": 2, "codec_name": "dts"}]
    c.check("C8c a Matroska file goes by the order, as always", probe.same_tracks(mix, [{"id": 4, "codec": "DTS", "properties": {"number": 9}}]) == {1: {"id": 4, "codec": "DTS", "properties": {"number": 9}}, 2: {}} and
            probe.same_tracks([dict(x, id="0x1") for x in mix], []) == {1: {}, 2: {}})
    where, text = os.path.join(outd, "recordings"), os.path.join(outd, "note.ts")
    with open(text, "w") as fh:
        fh.write("no recording " * 50)
    made, seen = recording.as_mkv(Ctx(), rec, where), []
    kinds = [recording.is_recording(Ctx(), x) for x in (rec, lost, m("dub.mkv"), text, made, os.path.join(outd, "nothing.ts"))]
    first = [(s.mkv_id, s.first_ms) for s in gap.starts(Ctx(), made)]
    c.check("C9 a recording as a Matroska file: every sound, from zero", kinds == [True, True, False, False, False, False] and [n for n, _ in first] == [1, 2, 3, 4] and all(0 <= t <= 40 for _, t in first) and
            min(s.first_ms for s in gap.starts(Ctx(), rec)) > 400 and [pitch(made, n) for n in range(1, 5)] == [pitch(rec, s["idx"]) for s in sorted(probe.probe_tracks(Ctx(), rec)["audio"], key=lambda s: s["mkv_id"])],
            (kinds, first, [pitch(made, n) for n in range(1, 5)]))
    plain, cut = os.path.join(outd, "plain.mp4"), os.path.join(outd, "cut.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=12", *tone(300), "-c:v", "mpeg4", "-g", "100", "-c:a", "aac", plain], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1.37", "-i", plain, "-c", "copy", cut], check=True)
    kinds = [recording.needs_mkv(Ctx(), x) for x in (plain, cut, rec, m("dub.mkv"), text)]
    c.check("C9c an MP4 with a piece cut off only on paper needs it as well, an ordinary one does not", kinds == [False, True, True, False, False], kinds)
    when = os.stat(made).st_mtime_ns
    again = recording.as_mkv(Ctx(on_event=seen.append), rec, where)
    os.utime(rec, (time.time() + 9, time.time() + 9))
    other = recording.place(rec, where)
    full, shutil.disk_usage = shutil.disk_usage, lambda p: SimpleNamespace(free=1000)
    codes = []
    try:
        recording.as_mkv(Ctx(), rec, where)
    except recording.RecordingError as e:
        codes.append(e.code)
    finally:
        shutil.disk_usage = full
    t0 = time.time()
    try:
        recording.as_mkv(Ctx(cancel=lambda: time.time() - t0 > 0.05), rec, where)
    except Cancelled:
        codes.append("cancelled")
    left = [f for _d, _s, fs in os.walk(where) for f in fs]
    c.check("C9b it is used again until the recording changes; no room or a cancel: nothing is left behind", again == made and os.stat(made).st_mtime_ns == when and not seen and other != made and
            codes == ["no_space", "cancelled"] and left == ["recording.mkv"], (codes, left, seen))
    got, o = "written", os.path.join(outd, "from_recording.mkv")
    try:
        pair(new, new_s, m("good.mkv"), rec, o, 1.0, 0.5, 0.0)
    except Exception as e:
        got = str(e)
    by_hand = manual(new, new_s, m("good.mkv"), rec, o, 0, 25, 25)
    rc, said, _err = cli("solve", m("good.mkv"), rec)
    c.check("C10 the desktop window and the command line refuse a recording before measuring, the window says what to do", "MKVToolNix" in got and not by_hand and not os.path.exists(o) and
            rc != 0 and said and "recording" in json.dumps(said["error"]), (got, by_hand, rc, said))
    subprocess.Popen = _Popen
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
