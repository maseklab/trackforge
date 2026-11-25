"""Runs the desktop app (legacy/TrackForge.py or MKV_Master_Suite_v35.py) headless (without the Tk window) for automated checks.

Usage:
  python run_legacy.py sync  <suite.py> <good.mkv> <dub.mkv> <out.mkv> [mode]
  python run_legacy.py clean <suite.py> <file.mkv> dedup|junk

mode: "classic" (default) | "envelope" | "optical"
Prints a last line  RESULT {"ok": ..., "tempo": ..., "delay": ...}  for the sync command.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
import types

MODES = {
    "classic": "Klasický + Doostření (Nejvyšší přesnost)",
    "envelope": "Obálkový radar ruchů (Pro odlišné jazyky EN vs CZ)",
    "optical": "Optický radar střihů obrazu (Podle kamery - bez zvuku)",
}


class Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


def load_suite(path):
    for name in ["tkinter", "tkinter.filedialog", "tkinter.ttk", "tkinter.messagebox", "tkinter.scrolledtext"]:
        m = types.ModuleType(name)
        m.ScrolledText = object
        m.LabelFrame = object  # MuxPlanView
        sys.modules[name] = m
    for sub in ["filedialog", "ttk", "messagebox"]:
        setattr(sys.modules["tkinter"], sub, sys.modules["tkinter." + sub])
    spec = importlib.util.spec_from_file_location("suite", path)
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    return suite


def make_app(suite):
    cls = getattr(suite, "TrackForgeApp", None) or getattr(suite, "MKVMasterSuiteApp")
    app = cls.__new__(cls)
    app.cancel_flag = False
    app.current_proc = None
    app.last_radar_debug = None
    app.ffmpeg_var = Var(shutil.which("ffmpeg") or "ffmpeg")
    app.ffprobe_var = Var(shutil.which("ffprobe") or "ffprobe")
    app.mkvmerge_var = Var(shutil.which("mkvmerge") or "mkvmerge")
    app.mkvextract_var = Var(shutil.which("mkvextract") or "mkvextract")
    app.mkvpropedit_var = Var(shutil.which("mkvpropedit") or "mkvpropedit")
    app.bdsup2sub_var = Var("")
    app.temp_dir_var = Var("")
    app.default_flag_mode = Var("Vypnout u všech stop (vše NE)")
    for n in ["post_forced_pgs", "post_ass_to_srt", "post_dedup_subs", "post_clean_empty", "post_clean_junk", "post_ac3_fallback"]:
        setattr(app, n, Var(False))
    app.post_verify_integrity = Var(True)
    app.style_enabled = Var(False)  # "Moje zvyklosti" se v testu nepoužívají
    app.ass_remove_fonts = Var(True)
    app.ac3_fallback_mode = Var("640k (AC3)")
    app.progress_var = Var(0)
    app.log = lambda t: print(t, flush=True)
    return app


def show_tracks(path):
    d = json.loads(subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True).stdout)
    print("   tracks:", [(t["id"], t["type"], t["properties"].get("codec_id")) for t in d["tracks"]],
          "attachments:", [a["file_name"] for a in d.get("attachments", [])])


def main():
    cmd, suite_path = sys.argv[1], sys.argv[2]
    suite = load_suite(suite_path)
    app = make_app(suite)
    if cmd == "sync":
        good, bad, out = sys.argv[3], sys.argv[4], sys.argv[5]
        mode = MODES[sys.argv[6] if len(sys.argv) > 6 else "classic"]
        tg, tb = app.get_tracks(good), app.get_tracks(bad)
        gi, bi = suite.auto_pick_reference_pair(tg["audio"], tb["audio"])
        sel_bad = [t for t in tb["audio"] if t["lang_raw"] == "cze"]
        ok = app.analyze_and_mux_pair(good, bad, out, tg["audio"][gi]["idx"], tb["audio"][bi]["idx"], 10, mode,
                                      tg["audio"], True, sel_bad, False, [], tg["mkv_v"],
                                      interactive=False, auto_stretch=True, auto_trim=True)
        dbg = app.last_radar_debug or {}
        print("RESULT", json.dumps({"ok": ok, "tempo": dbg.get("tempo"), "delay": dbg.get("delay_sec")}))
    elif cmd == "clean":
        path, what = sys.argv[3], sys.argv[4]
        print("== before")
        show_tracks(path)
        if what == "dedup":
            app.deduplicate_subtitles_in_mkv(path)
        else:
            app.clean_junk_in_mkv(path, True, True, True, True)
        print("== after")
        show_tracks(path)


if __name__ == "__main__":
    main()
