"""t06 – the desktop app with a real window: starts, builds all tabs (including Jádra DTS), the tab Jádra DTS analyses
and merges the DTS test files through the same functions as the buttons (the confirmation is answered yes); a file with
a shifted core waits for a confirmation and is merged after the confirmation of the selected file.

Linux: needs a display (xvfb-run). Windows: runs only with --gui (a window appears for a few seconds).
Optionally saves screenshots (--shots folder, ImageMagick `import`)."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from tfcheck import REPO, Checker, args, ensure_dts_media, ensure_gap_media


def main():
    a = args(__doc__, lambda ap: (ap.add_argument("--gui", action="store_true"), ap.add_argument("--shots")))
    c = Checker("t06_gui_smoke")
    if os.name == "nt" and not a.gui:
        c.skip("all", "on Windows only with --gui (a window would appear)")
        return c.done()
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        c.skip("all", "no display (run under xvfb-run)")
        return c.done()
    try:
        import tkinter as tk
        from tkinter import messagebox
    except ImportError:
        c.skip("all", "tkinter is not installed")
        return c.done()
    have_dts = bool(a.dts_sample and os.path.exists(a.dts_sample))
    target = os.path.join(a.work, "t06_dts")
    if have_dts:
        src = ensure_dts_media(a.work, a.dts_sample)
        shutil.rmtree(target, ignore_errors=True)
        os.makedirs(target)
        for f in ("pair_h264.mkv", "two_langs.mkv", "core_differs.mkv", "default_core.mkv", "partial.mkv",
                  "shifted_hd.mkv"):
            shutil.copy(os.path.join(src, f), os.path.join(target, f))
    asked = []
    messagebox.askyesno = lambda *x, **k: asked.append(x) or True
    messagebox.showinfo = messagebox.showwarning = messagebox.showerror = lambda *x, **k: None

    import importlib.util
    spec = importlib.util.spec_from_file_location("tf_gui_app", os.path.join(REPO, "legacy", "TrackForge.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # The tool set: an empty folder and no internet – the app must go on with the own tools (PATH). Another version of
    # the state (set on the disk) is checked at the end.
    os.environ["TRACKFORGE_TOOLS_DIR"] = os.path.join(a.work, "t06_toolset")
    shutil.rmtree(os.environ["TRACKFORGE_TOOLS_DIR"], ignore_errors=True)
    mod.CONFIG_FILE = os.path.join(a.work, "t06_config.json")
    mod.LEGACY_CONFIG_FILE = os.path.join(a.work, "t06_config_old.json")
    own_ffmpeg = shutil.which("ffmpeg")
    with open(mod.CONFIG_FILE, "w", encoding="utf-8") as fh:      # settings as saved by 0.35.0-dev.4: only the paths
        json.dump({"ffmpeg": own_ffmpeg, "ffprobe": shutil.which("ffprobe"), "style_enabled": False}, fh)
    ts = mod.tfc_toolset

    def no_internet(*x, **k):
        k["on_step"]("download")
        raise ts.ToolsetError("network", "test")
    real_install, ts.install = ts.install, no_internet
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *e: errors.append(e)
    app = mod.TrackForgeApp(root)
    log = []
    orig_log = app.log
    app.log = lambda t: (log.append(t), orig_log(t))
    tabs = [app.notebook.tab(t, "text").strip() for t in app.notebook.tabs()]
    c.check("A1 window with 12 tabs, Jádra DTS is tab 9, Začátek zvuku tab 10", len(tabs) == 12 and tabs[8] == "💾 9. Jádra DTS"
            and tabs[9] == "⏱️ 10. Začátek zvuku (Plex)", str(tabs))
    for t in app.notebook.tabs():
        app.notebook.select(t)
        root.update()
    c.check("A2 every tab shows without an error", not errors, str(errors[:1]))

    def shot(name):
        if a.shots and shutil.which("import"):
            os.makedirs(a.shots, exist_ok=True)
            subprocess.run(["import", "-window", "root", os.path.join(a.shots, name)], capture_output=True)

    # The app's worker threads talk to the window through root.after – that needs a running mainloop,
    # so the steps run as callbacks inside mainloop (polling every 200 ms).
    state = {"step": "start", "t0": time.time(), "result": {}}

    def poll():
        st = state["step"]
        el = time.time() - state["t0"]
        if st == "start":
            if not have_dts:
                state["step"] = "end"
            else:
                app.notebook.select(app.tab_dts)
                app.dts_target_var.set(target)
                app.start_dts_scan()
                state.update(step="scan", t0=time.time())
        elif st == "scan":
            if app.btn_dts_scan["state"] == "normal" and app.dts_items:
                state["result"]["scan"] = (len(app.dts_items), all(it["checked"] for it in app.dts_items.values()),
                                           app.lbl_dts_summary.cget("text"))
                shot("dts_analyza.png")
                names = lambda: [app.dts_items[i]["name"] for i in app.tv_dts.get_children()]  # noqa: E731
                click = lambda col: root.tk.call(app.tv_dts.heading(col, "command"))  # noqa: E731
                first, sizes = names(), lambda: [app.dts_items[i]["scan"].saving for i in app.tv_dts.get_children()]
                click("saving")
                so = {"big": sizes(), "head": app.tv_dts.heading("saving", "text")}
                click("saving")
                so.update(small=sizes(), head2=app.tv_dts.heading("saving", "text"))
                shot("dts_razeni.png")
                click("#0")
                so.update(names=names(), first=first, head3=app.tv_dts.heading("saving", "text"))
                one = app.dts_items[app.tv_dts.get_children()[2]]
                pair = one["scan"].pairs[0]
                was, pair.frames_equal = pair.frames_equal, False
                app.dts_uncheck_mismatched()
                so["unchecked"] = [it["name"] for it in app.dts_items.values() if not it["checked"]] == [one["name"]]
                pair.frames_equal = was
                app.dts_set_checks(True)
                state["result"]["sort"] = so
                app.start_dts_merge()
                state.update(step="merge", t0=time.time())
            elif el > 60:
                state["result"]["scan"] = None
                state["step"] = "end"
        elif st == "merge":
            if app.btn_dts_merge["state"] == "normal" and any("Jádra DTS: sloučeno" in x for x in log):
                state["result"]["merge"] = [app.tv_dts.set(iid, "state") for iid in app.dts_items]
                shot("dts_slouceno.png")
                waiting = [iid for iid, it in app.dts_items.items() if it.get("proposals")]
                if waiting:
                    app.tv_dts.selection_set(waiting[0])
                    state["result"]["n_log"] = len(log)
                    app.dts_confirm_selected()
                    state.update(step="confirm", t0=time.time(), iid=waiting[0])
                else:
                    state["step"] = "end"
            elif el > 180:
                state["result"]["merge"] = None
                state["step"] = "end"
        elif st == "confirm":
            if app.btn_dts_merge["state"] == "normal" and any("Jádra DTS: sloučeno" in x for x in log[state["result"]["n_log"]:]):
                state["result"]["confirm"] = app.tv_dts.set(state["iid"], "state")
                shot("dts_potvrzeno.png")
                state["step"] = "end"
            elif el > 120:
                state["result"]["confirm"] = None
                state["step"] = "end"
        if state["step"] == "end":
            root.after(200, root.quit)
            return
        root.after(200, poll)

    root.after(300, poll)
    root.mainloop()
    res = state["result"]
    if have_dts:
        sc = res.get("scan")
        c.check("B1 analysis in the tab: 6 files listed and pre-checked", sc is not None and sc[0] == 6 and sc[1], str(sc))
        c.check("B2 summary line with the saving", sc is not None and "uvolní se" in sc[2], str(sc))
        states = res.get("merge") or []
        c.check("B3 merge in the tab: 4 merged (one of them partly), 1 refused (core differs), 1 with a shifted core "
                "waits", sum(s.startswith("✔") for s in states) == 4 and sum(s.startswith("nesloučeno") for s in states) == 1
                and sum(s.startswith("⏸ čeká na potvrzení: odebrat jádro [2] – hraje o 69 ms dřív než DTS-HD") for s in states) == 1, str(states))
        c.check("B5 partly merged file: state '1 z 2 jader' and the kept core in the log",
                any("sloučeno 1 z 2 jader" in s for s in states) and any("Jádro [4] (cze) zůstává" in x for x in log), str(states))
        so = res.get("sort") or {}
        c.check("B10 a click on a heading sorts, the second one turns the order round, an arrow shows it; names without accents",
                so and so["big"] == sorted(so["big"], reverse=True) and so["small"] == so["big"][::-1] and len(set(so["big"])) > 1
                and so["head"].endswith("▼") and so["head2"].endswith("▲") and so["names"] == sorted(so["first"]) and so["head3"] == "Uvolní se", str(so))
        c.check("B11 'Odškrtnout nesedící' leaves the others checked", so.get("unchecked") is True, str(so))
        c.check("B4 log with numbers (frames proven, saved size)", any("bit po bitu stejných" in x for x in log)
                and any("uvolněno" in x for x in log))
        c.check("B6 the log: the control track plays with the core (warning), the default track changes the timing",
                any("⚠️ Kontrolní stopa [3] hraje shodně s jádrem" in x and "(DTS-HD" in x for x in log)
                and any("⚠️ Přehrávač teď jako první vybírá jádro" in x and "o 69 ms později než dosud" in x for x in log),
                str([x for x in log if "ontrolní stopa" in x or "řehrávač" in x][:3]))
        cf = res.get("confirm")
        c.check("B7 confirmation of the selected file: the core removed", cf is not None and cf.startswith("✔ sloučeno")
                and any("Po potvrzení odebráno posunuté jádro [2] (hraje o 69 ms dřív než DTS-HD)" in x for x in log), str(cf))
        dlg = next((x[1] for x in asked if "posunuté" in str(x[0])), "")
        c.info("dialog: " + dlg.replace("\n", " | "))
        c.check("B8 the confirmation dialog shows both warnings before anything is written", dlg.count("⚠️") == 2
                and "DTS-HD zůstane beze změny" in dlg, dlg)
        c.check("B9 the word 'svědek' is nowhere in the log or the dialogs", not any("svěd" in str(x).lower() for x in log + asked))
    else:
        c.skip("B1-B4 tab Jádra DTS", "no DTS-HD MA sample (--dts-sample)")
    # --- tab Začátek zvuku: scan of a folder, repair into copies ---
    gdir = os.path.join(a.work, "t06_gap")
    shutil.rmtree(gdir, ignore_errors=True)
    os.makedirs(gdir)
    media = ensure_gap_media(a.work)
    for f in ("library.mkv", "library_lost.mkv", "good.mkv"):
        shutil.copy(os.path.join(media, f), gdir)
    g = {"step": "scan", "t0": time.time()}

    def gap_poll():
        idle = app.btn_gap_scan["state"] == "normal"
        if g["step"] == "scan" and idle and app.gap_items:
            g["rows"] = sorted(app.tv_gap.set(i, "tracks") for i in app.gap_items)
            g["summary"] = app.lbl_gap_summary.cget("text")
            shot("zacatek_zvuku.png")
            app.start_gap_fix()
            g["step"] = "fix"
        elif g["step"] == "fix" and idle and any("Začátek zvuku: opraveno" in x for x in log):
            g["states"] = [app.tv_gap.set(i, "state") for i in app.gap_items]
            root.quit()
            return
        if time.time() - g["t0"] > 120:
            root.quit()
            return
        root.after(200, gap_poll)
    app.notebook.select(app.tab_gap)
    app.gap_target_var.set(gdir)
    app.start_gap_scan()
    root.after(300, gap_poll)
    root.mainloop()
    c.check("G1 scan in the tab: two of three films listed, with the tracks and the fallback that lost its delay", len(g.get("rows", [])) == 2
            and any("[2] CZE eac3 6ch od 21.0 s" in x for x in g["rows"]) and any("hraje o 8.0 s dřív než stopa [1]" in x for x in g["rows"])
            and "zvuk začíná pozdě: 2" in g["summary"], str(g))
    c.check("G2 repair in the tab: both into copies", g.get("states") == ["✔ opraveno"] * 2 and sorted(os.listdir(gdir)) == [
        "good.mkv", "library.bez_mezery.mkv", "library.mkv", "library_lost.bez_mezery.mkv", "library_lost.mkv"], str(g.get("states")) + str(os.listdir(gdir)))
    # --- the tool set in the window ---
    text = "\n".join(log)
    c.check("T1 no set and no internet: own tools stay in use, marked as not verified, the reason is in the log",
            app.tools_source == "own" and app.ffmpeg_var.get() == own_ffmpeg and "neověřené" in text
            and "sadu se nepodařilo stáhnout (test)" in text and "Zůstávají dosavadní nástroje" in text, text[-600:])
    c.check("T2 settings of the older version: the paths are kept as the own choice, the set is preferred",
            app.own_tool_vars["ffmpeg"].get() == own_ffmpeg and app.tools_mode.get() == "set" and app.tools_auto.get())
    fake = {t: os.path.join(a.work, "t06_set", t) for t in ts.NAMES}
    ready = ts.Status("ready", app.tools_root, "tools-test", "tools-test", a.work, {"ffmpeg": "9.9", "mkvtoolnix": "99.0"},
                      mod.CoreTools(**fake))
    state_now = {"st": app.tools_status}
    real_status, ts.status = ts.status, lambda *x, **k: state_now["st"]

    def fake_install(*x, **k):
        state_now["st"] = ready
        return ready
    ts.install = fake_install
    stop_job = threading.Event()
    job = threading.Thread(target=stop_job.wait, name="job", daemon=True)
    job.start()                                                    # a running job: the switch must wait for its end
    seen = {}

    def wait_for(cond, then, limit=60):
        if cond() or limit <= 0:
            then()
        else:
            root.after(100, lambda: wait_for(cond, then, limit - 1))

    def during():
        seen["during"] = (app.ffmpeg_var.get(), any("až doběhne" in x for x in log))
        stop_job.set()
        wait_for(lambda: app.tools_source == "set", after)

    def after():
        seen["after"] = (app.tools_source, app.ffmpeg_var.get(), app.mkvpropedit_var.get(), app.lbl_tools.cget("text"))
        app.save_config()
        with open(mod.CONFIG_FILE, encoding="utf-8") as fh:
            seen["config"] = json.load(fh)
        app.tools_mode.set("own")
        app.tools_mode_changed()
        wait_for(lambda: app.tools_source == "own", own)

    def own():
        app.own_tool_vars["ffmpeg"].set("/another/ffmpeg")
        seen["own"] = (app.tools_source, app.ffmpeg_var.get())
        app.own_tool_vars["ffmpeg"].set(own_ffmpeg)
        app.notebook.select(app.tab_settings)
        root.update()
        shot("nastaveni.png")
        root.quit()

    app.tools_install(asked=True)
    wait_for(lambda: any("až doběhne" in x for x in log), during)
    root.mainloop()
    c.check("T3 the set is ready during a job: the job keeps its tools, the switch waits", seen.get("during") == (own_ffmpeg, True),
            str(seen.get("during")))
    af = seen.get("after") or ("", "", "", "")
    c.check("T4 after the job: all paths from the set, named in the window as verified", af[:3] == ("set", fake["ffmpeg"], fake["mkvpropedit"])
            and "tools-test (FFmpeg 9.9, MKVToolNix 99.0) – ověřená" in af[3], str(af))
    cfg = seen.get("config") or {}
    c.check("T5 the settings keep the own paths (not the paths of the set)", cfg.get("ffmpeg") == own_ffmpeg
            and cfg.get("tools_mode") == "set" and cfg.get("tools_auto") is True, str(cfg.get("ffmpeg")))
    c.check("T6 choice of the own tools: back to the own paths, an edited path is used at once",
            seen.get("own") == ("own", "/another/ffmpeg"), str(seen.get("own")))
    ts.status, ts.install = real_status, real_install
    c.check("C1 no error in the window callbacks", not errors, str(errors[:1]))
    root.destroy()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
