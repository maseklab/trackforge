"""t15 – cleaning, the owner's conventions, tags and the integrity check (0.35.0-dev.6): the desktop app 0.35.0-dev.5, which did
it itself, × the new app, which calls trackforge_core.clean and trackforge_core.tags.

A  the same mkvmerge and mkvpropedit commands, the same file (packets, names, flags, tags, chapters, attachments) and log
B  what changed on purpose: the integrity check notices a missing video, a failed mkvpropedit is said clearly
C  the core by itself: a failure or a cancellation leaves the file alone; tools/mkv_tags.py and tools/fix_dub_sync.py"""
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import t14_mux as t14
from tfcheck import REPO, Checker, Var, args, denied, ensure_clean_media, ref_mux_legacy

from trackforge_core import clean, tags
from trackforge_core.context import Cancelled, Ctx, ToolError, Tools

LOG_SAME = [(re.compile(r"_SYNC_DATE=[^,\s]+"), "_SYNC_DATE=*"),
            # dev.5 wrote two lines about the cover picture, the new app one
            (re.compile(r"-> odstraňuji přes mkvmerge\.\.\.|-> odstraněno přes mkvmerge \(\d+\)\."), "")]


def raw_tags(path):
    """All tags as mkvextract writes them, without the identifiers of the tracks and dates of today."""
    out = path + ".tags.xml"
    subprocess.run(["mkvextract", path, "tags", out], capture_output=True)
    if not os.path.exists(out):
        return ""
    with open(out, encoding="utf-8-sig") as fh:
        x = fh.read()
    os.remove(out)
    x = re.sub(r"<TrackUID>\d+</TrackUID>", "<TrackUID/>", x)
    x = re.sub(r"(_SYNC_DATE</Name>\s*<String>)20[^<]+", r"\1*", x)
    return re.sub(r"(_STATISTICS_WRITING_DATE_UTC</Name>\s*<String>)[^<]+", r"\1*", x)


def state(path):
    d = t14.info(path)
    return {"packets": t14.packets(path), "tracks": t14.meta(path), "title": d["container"]["properties"].get("title"),
            "files": [(a["file_name"], a["content_type"]) for a in d.get("attachments", [])], "tags": raw_tags(path)}


def commands(rec, path):
    """Changing commands: what, options without folders and temporary names."""
    out = []
    for c in rec:
        if t14.tool(c) == "mkvpropedit":
            out.append(["mkvpropedit"] + [x for x in c[1:] if os.path.abspath(x) != os.path.abspath(path)])
        elif t14.tool(c) == "mkvmerge" and "-o" in c:
            inputs, order = t14.mux_command(c)
            out.append(["mkvmerge", inputs, order])
    return out


def main():
    a = args(__doc__)
    c = Checker("t15_clean")
    d = ensure_clean_media(a.work)
    outd = os.path.join(a.work, "t15")
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(outd)
    new_s, new = t14.make(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new15")
    ref = ref_mux_legacy(a)
    old_s, old = t14.make(ref, "tf_dev5_15") if ref else (None, None)
    apps = ([("old", old)] if ref else []) + [("new", new)]
    for _w, app in apps:
        app.style_order_langs, app.style_clear_title = Var("orig, cze, slo"), Var(True)
        app.style_order, app.style_clear_default = Var(True), Var(True)
    names = new_s.STYLE_NAMES_OPTIONS
    subprocess.Popen = t14.Recorder

    def run(who, app, name, fn):
        folder = os.path.join(outd, who)
        os.makedirs(folder, exist_ok=True)
        f = os.path.join(folder, "film.mkv")
        shutil.copy(os.path.join(d, name), f)
        del t14.RECORD[:]
        del app._lines[:]
        try:
            ret = fn(app, f)
        except Exception as e:
            ret = f"{type(e).__name__}: {e}"
        rec = commands(list(t14.RECORD), f)
        lines = []
        for x in "\n".join(app._lines).split("\n"):
            for rx, to in LOG_SAME:
                x = rx.sub(to, x)
            if x.strip() and "obrázkových video stop" not in x:
                lines.append(x.rstrip())
        left = sorted(os.listdir(folder))
        st = state(f if not (isinstance(ret, str) and os.path.exists(ret)) else ret)
        shutil.rmtree(folder)
        return ret if not isinstance(ret, str) else os.path.basename(ret), rec, lines, left, st

    def both(tag, name, fn, changes=True):
        if not ref:
            c.skip(f"A {tag}", "0.35.0-dev.5 is not available (git show 986b222)")
            return
        o, n = run("old", old, name, fn), run("new", new, name, fn)
        c.check(f"A {tag}: the same commands ({len(n[1])}) and log", o[0] == n[0] and o[1] == n[1] and o[2] == n[2]
                and o[3] == n[3] and bool(n[1]) == changes, f"\n   {o[:4]}\n × {n[:4]}")
        bad = [k for k in n[4] if o[4][k] != n[4][k]]
        c.check(f"A {tag}: the same file", not bad and len(n[4]["packets"]) > 0, str([(k, o[4][k], n[4][k]) for k in bad])[:900])

    # ---------------------------------------------------------------- A
    full = lambda app, f: app.clean_junk_in_mkv(f, True, True, True, True)  # noqa: E731
    both("cleaner, everything", "junk.mkv", full)
    both("cleaner, ASS subtitles keep the font", "junk_ass.mkv", full)
    both("cleaner, cover picture as a video track", "picture.mkv", full)
    both("cleaner, only a picture", "only_picture.mkv", full)
    both("cleaner, a clean file", "clean.mkv", full, changes=False)
    both("cleaner, only the title", "junk.mkv", lambda app, f: app.clean_junk_in_mkv(f, True, False, False, False))
    both("cleaner, only the tags", "junk.mkv", lambda app, f: app.clean_junk_in_mkv(f, False, True, False, False))
    for i, opt in enumerate(names):
        for _w, app in apps:
            app.style_names = Var(opt)
        both(f"conventions, names: {('keep', 'drop', 'distinct')[i]}", "junk.mkv", lambda app, f: app.apply_house_style(f))
    both("conventions, already in order", "clean.mkv", lambda app, f: app.apply_house_style(f), changes=False)
    both("conventions after the preview (order, names and Default stay)", "junk.mkv",
         lambda app, f: app.apply_house_style(f, order=False, names=False, defaults=False))
    for _w, app in apps:
        app.style_order_langs = Var("cze, slo, orig")
    both("conventions, Czech first", "junk.mkv", lambda app, f: app.apply_house_style(f))
    for _w, app in apps:
        app.style_order_langs = Var("orig, cze, slo")
    both("remove commentary into a copy", "junk.mkv", lambda app, f: app.roles_remove_tracks(f, [2], False))
    both("remove commentary in place", "junk.mkv", lambda app, f: app.roles_remove_tracks(f, [2], True))
    both("not all audio tracks can go", "junk.mkv", lambda app, f: app.roles_remove_tracks(f, [1, 2, 3, 4, 5, 6], True), changes=False)
    both("integrity", "junk.mkv", lambda app, f: [app.verify_mkv_integrity(f, x) for x in (None, 20, 30)], changes=False)
    both("integrity, cover picture", "picture.mkv", lambda app, f: app.verify_mkv_integrity(f), changes=False)

    def pipeline(filtered, bad, status, styled):
        def fn(app, f):
            app.post_clean_junk, app.style_enabled = Var(filtered), Var(styled)
            src = app.mkv_read_tags(os.path.join(d, "junk.mkv"))
            app.run_postprocessing_pipeline(f, 20, tag_plan=app.tags_plan_for_mux(src, None, bad, [], status))
        return fn
    for filtered in (True, False):
        for tag, bad, status in (("dub added, verified", [1], "verified"), ("dub added, not verified", [1], None), ("no dub", [], None)):
            both(f"after the mux, cleaner {'on' if filtered else 'off'}: {tag}", "junk_ass.mkv", pipeline(filtered, bad, status, False))
    both("after the mux with the conventions", "junk.mkv", pipeline(True, [1], "manual", True))
    if ref:
        tr = new.get_tracks(os.path.join(d, "junk.mkv"))
        same = True
        for opt in names:
            for on in (True, False):
                res = []
                for _w, app in apps:
                    app.style_names, app.style_enabled = Var(opt), Var(on)
                    es = app.plan_build_entries(tr, {"audio": [], "subs": []}, lambda *x: True)
                    res.append([(e["key"], e["name"], e["default"]) for e in es])
                same = same and res[0] == res[1]
        c.check("A preview: the same order, names and Default for every setting of the conventions", same, str(res))

    # ---------------------------------------------------------------- B
    f = os.path.join(d, "no_video.mkv")
    c.check("B1 integrity: a result without video does not pass" + (" (dev.5 let it pass)" if ref else ""),
            new.verify_mkv_integrity(f) is False and (not ref or old.verify_mkv_integrity(f) is True))
    f = os.path.join(outd, "broken.mkv")
    shutil.copy(os.path.join(d, "junk.mkv"), f)
    before = state(f)
    broken = Tools.find(mkvpropedit=sys.executable)            # a program that fails at once with these arguments
    r = clean.clean(Ctx(tools=broken), f)
    c.check("B2 mkvpropedit fails: said in the result, the file stays as it was", r.error and not r.changed and state(f) == before, str(r))
    good, new.mkvpropedit_var = new.mkvpropedit_var, Var(sys.executable)
    del new._lines[:]
    new.clean_junk_in_mkv(f)
    new.mkvpropedit_var = good
    c.check("B2 the log says so", any("❌ Úklid hlavičky se nepovedl" in x for x in new._lines), str(new._lines))
    r = clean.clean(Ctx(tools=Tools.find(mkvextract=os.path.join(outd, "missing"))), f)
    c.check("B3 tags that cannot be read are never deleted", r.tags_unreadable and r.changed and raw_tags(f) == before["tags"], str(r))

    # ---------------------------------------------------------------- C
    f = os.path.join(outd, "c.mkv")
    shutil.copy(os.path.join(d, "picture.mkv"), f)
    before, err = state(f), None
    try:
        clean.drop_tracks(Ctx(tools=Tools.find(mkvmerge=sys.executable)), f, video=[1])
    except Exception as e:
        err = e
    c.check("C1 mkvmerge fails: an error, the file stays, nothing left behind", err is not None and state(f) == before
            and not [x for x in os.listdir(outd) if x.startswith("_")], repr(err))
    err = None
    try:
        clean.clean(Ctx(cancel=lambda: True), f)
    except Cancelled as e:
        err = e
    c.check("C2 cancelled: the file stays", err is not None and state(f) == before)
    c.check("C3 nothing to remove = nothing is written", clean.drop_tracks(Ctx(), f) is None and state(f) == before)
    c.check("C4 a file that is not MKV: not readable, no exception", clean.clean(Ctx(), os.path.join(d, "ch.txt")).readable is False
            and clean.check(Ctx(), os.path.join(d, "ch.txt")).problem == "missing")
    # HB-004: mkvpropedit writes inside of the film, so a cancellation waits until it ends
    script = os.path.join(outd, "slow_header.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write("import os, subprocess, sys, time\nm = os.environ.get('TF_MARK') or sys.argv[1]\nopen(m + '.started', 'w').close()\ntime.sleep(2)\n"
                 "code = subprocess.call([os.environ['TF_REAL']] + sys.argv[1:]) if os.environ.get('TF_REAL') else 0\n"
                 "open(m + '.finished', 'w').close()\nsys.exit(code)\n")
    for tool, whole in (("mkvpropedit", True), ("mkvmerge", False)):
        exe = os.path.join(outd, "bin", tool + (".cmd" if os.name == "nt" else ""))
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write(f'@"{sys.executable}" "{script}" %*\n' if os.name == "nt" else f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        os.chmod(exe, 0o755)
        for how in ("run", "run_raw", "kill_all"):
            mark = os.path.join(outd, f"{tool}_{how}")
            ctx, err = Ctx(cancel=(lambda m=mark: os.path.exists(m + ".started")) if how != "kill_all" else None), None
            if how == "kill_all":
                threading.Timer(1.0, ctx.kill_all).start()
            try:
                getattr(ctx, how if how != "kill_all" else "run")([exe, mark])
            except (Cancelled, ToolError) as e:
                err = e
            time.sleep(0.2)
            done = os.path.exists(mark + ".finished")
            if whole or os.name != "nt":                   # on Windows .cmd is a shell of its own, its child runs on
                c.check(f"C8 stopped by {how}: {tool} " + ("ends its work first" if whole else "is stopped at once"),
                        done == whole and (err is None) == whole, f"{done} {err!r}")
    mark, exe = os.path.join(outd, "real"), os.path.join(outd, "bin", "mkvpropedit" + (".cmd" if os.name == "nt" else ""))
    os.environ.update(TF_MARK=mark, TF_REAL=shutil.which("mkvpropedit"))
    try:
        r = clean.clean(Ctx(tools=Tools.find(mkvpropedit=exe), cancel=lambda: os.path.exists(mark + ".started")), f)
    finally:
        del os.environ["TF_MARK"], os.environ["TF_REAL"]
    c.check("C9 cancelled while the header is written: the film is whole and clean", r.changed and not r.error and os.path.exists(mark + ".finished")
            and len(state(f)) and not clean.clean(Ctx(), f).changed, str(r))
    if os.name == "posix":
        slow = os.path.join(outd, "mkvextract")
        with open(slow, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nsleep 30 &\necho $! > \"$0.pid\"\nwait\n")
        os.chmod(slow, 0o755)
        limit, tags.READ_TIMEOUT = tags.READ_TIMEOUT, 1
        t0 = time.time()
        r = tags.read(Ctx(tools=Tools.find(mkvextract=slow)), f)
        tags.READ_TIMEOUT = limit
        with open(slow + ".pid", encoding="utf-8") as fh:
            pid = int(fh.read())
        time.sleep(0.3)
        try:
            os.kill(pid, 0)
            with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
                alive = fh.read().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            alive = False
        c.check("C5 reading of the tags hangs: given up in time, its child does not run on (HB-002)", r is None and time.time() - t0 < 15
                and not alive, f"{r} {time.time() - t0:.1f} s, alive {alive}")

    sys.path.insert(0, os.path.join(REPO, "tools"))
    import fix_dub_sync as fix
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "mkv_tags.py"), os.path.join(d, "junk.mkv")], capture_output=True,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    text = r.stdout.decode("utf-8", "replace")
    c.check("C6 tools/mkv_tags.py: what stays and what goes", r.returncode == 0 and "ENCODING_PRESET=Film HQ" in text
            and "WEBSITE=example.org" in text.split("vyhodí")[1], text + r.stderr.decode("utf-8", "replace")[-300:])
    tools = tuple(shutil.which(x) for x in ("ffmpeg", "ffprobe", "mkvmerge"))
    late = os.path.join(d, "late.mkv")
    out = fix.fix_file(late, {}, {1: (0.0, 1000.0)}, [], False, os.path.join(outd, "fixed"), tools, verify=False, manual=True)
    got = t14.onset(out, 1)
    c.check("C7 tools/fix_dub_sync.py, drift in a file that starts 1 s later: the track keeps its place (5.994 s)",
            t14.near(got, 6 / 1.001, 0.012), str(got))
    c.check("C7 and the sync status is in the tags", "<Name>AUDIO_SYNC_CHECK</Name>" in raw_tags(out) and "manual" in raw_tags(out))
    f = os.path.join(outd, "open.mkv")
    shutil.copy(os.path.join(d, "junk.mkv"), f)
    before, code = t14.packets(f), None
    try:
        with denied(f):
            clean.drop_tracks(Ctx(), f, subs=[t["id"] for t in clean.mkvmerge_info(Ctx(), f)["tracks"] if t["type"] == "subtitles"][:1])
    except clean.MuxError as e:
        code = e.code
    c.check("C10 the film is open in another program: an error, the film stays as it was, nothing left behind", code == "replace_failed"
            and os.path.exists(f) and t14.packets(f) == before and not [x for x in os.listdir(outd) if x.endswith(".part")], f"{code} {os.listdir(outd)}")
    subprocess.Popen = t14._Popen
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
