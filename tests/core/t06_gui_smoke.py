"""t06 – the desktop app with a real window: starts, builds all tabs (including Jádra DTS), the tab Jádra DTS analyses
and merges the DTS test files through the same functions as the buttons (the confirmation is answered yes); a file with
a shifted core waits for a confirmation and is merged after the confirmation of the selected file.

Linux: needs a display (xvfb-run). Windows: runs only with --gui (a window appears for a few seconds).
Optionally saves screenshots (--shots folder, ImageMagick `import`)."""
import os
import shutil
import subprocess
import sys
import time

from tfcheck import REPO, Checker, args, ensure_dts_media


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
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *e: errors.append(e)
    app = mod.TrackForgeApp(root)
    log = []
    orig_log = app.log
    app.log = lambda t: (log.append(t), orig_log(t))
    tabs = [app.notebook.tab(t, "text").strip() for t in app.notebook.tabs()]
    c.check("A1 window with 11 tabs, Jádra DTS is tab 9", len(tabs) == 11 and tabs[8] == "💾 9. Jádra DTS", str(tabs))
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
    c.check("C1 no error in the window callbacks", not errors, str(errors[:1]))
    root.destroy()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
