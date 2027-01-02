"""t31 – films with a dub in the web application (0.36.0-dev.2).

A  adding: only connected folders, the pair is read and measured by itself, every kind of answer in words
B  the result: the same sound and picture as from the desktop app, tags, nothing in the folder with sources changes
C  the plan: choice, order, names and flags; a new track is measured; a separate file; what the page must not change
D  what is not verified waits for a person; by hand; verifying of hand-made numbers; a film without a dub
E  a series: pairs, one choice for all, a spare file, another file for an episode
F  stopping, a restart in the middle of measuring, a file that vanished
G  where the result goes: a name, a folder, in place, a name that exists already; repaired tracks are tidied up
H  samples: pictures and sound of both films at the same moment, choosing on the disk
J  a recording (.ts) as the second film"""
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import wave

import numpy as np

from webcheck import REPO, Checker, Server, args, ensure_clean_media, ensure_dub_media, ensure_sync_media


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def streams(path):
    """[(type, language, md5 of the packets with their times)]"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=index,codec_type,codec_name:stream_tags=language", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    out = []
    for ln in r.stdout.split():
        p = ln.split(",")
        h = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:{p[0]}", "-c", "copy", "-f", "framemd5", "-"], capture_output=True, text=True, check=True).stdout
        body = [x for x in h.splitlines() if not x.startswith("#")]
        out.append((p[2], p[1], p[3] if len(p) > 3 else "", hashlib.md5("\n".join(body).encode()).hexdigest(), len(body)))
    return out


def tags(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "default=nw=1", path], capture_output=True, text=True, check=True)
    return dict(x[4:].split("=", 1) for x in r.stdout.splitlines() if x.startswith("TAG:"))


def main():
    a = args(__doc__)
    c = Checker("t31_dubs")
    d, m, junk = ensure_dub_media(a.work), ensure_sync_media(a.work), ensure_clean_media(a.work)
    s = Server(a.work, "t31")
    films, src = os.path.join(s.media, "Filmy"), os.path.join(s.sources, "Stažené")

    def put(folder, name, path):
        os.makedirs(folder, exist_ok=True)
        shutil.copy(path, os.path.join(folder, name))
        return os.path.join(folder, name)
    good = put(os.path.join(films, "Dobrý film (2001)"), "Dobrý film (2001).mkv", os.path.join(d, "g_same.mkv"))
    mix = put(os.path.join(films, "Jiný mix"), "Jiný mix.mkv", os.path.join(d, "g_mix.mkv"))
    pal = put(os.path.join(films, "PAL"), "PAL.mkv", os.path.join(m, "good_2398.mkv"))
    dirty = put(films, "Junk.mkv", os.path.join(junk, "junk.mkv"))
    dub = {n: put(src, n + ".mkv", os.path.join(d, n + ".mkv")) for n in ("d_ok", "d_offset", "d_drift", "d_cut")}
    dub["pal"] = put(src, "pal.mkv", os.path.join(m, "bad_pal2398.mkv"))
    srt = os.path.join(src, "film.cs.forced.srt")
    with open(srt, "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:05,000 --> 00:00:07,000\nAhoj světe\n")
    before = {p: sha(p) for p in [good, mix, pal, dirty, srt, *dub.values()]}
    name = "Dobrý film (2001)"
    act = lambda ids, what, **k: s.api("/api/dubs/action", {"ids": ids, "action": what, **k})[1]          # noqa: E731
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs", "compare": "quick"}})

        # --- A
        outside = os.path.join(s.dir, "outside.mkv")
        shutil.copy(good, outside)
        os.symlink(outside, os.path.join(films, "link.mkv"))
        r = [s.pair(p)[1].get("detail") for p in ("/etc/passwd", outside, os.path.join(films, "link.mkv"), os.path.join(films, "..", "..", "outside.mkv"), srt, "", films)]
        c.check("A1 only films from the connected folders", r == ["not_a_film"] * 7, r)
        c.check("A2 the same file twice", s.pair(good, good)[1].get("detail") == "same_film")
        i1, i2, i3, i4, i5 = (s.pair(g, b)[1]["id"] for g, b in ((good, dub["d_ok"]), (mix, dub["d_offset"]), (good, dub["d_drift"]), (good, dub["d_cut"]), (pal, dub["pal"])))
        rows = s.measured()
        c.check("A3 measured by itself: ready", rows[i1]["state"] == "ready" and "−1 256 ms" in rows[i1]["text"], rows[i1])
        c.check("A4 another mix, an offset of the dub alone: ready", rows[i2]["state"] == "ready", rows[i2])
        c.check("A5 a drifting dub was repaired", rows[i3]["state"] == "ready" and rows[i3]["repaired"], rows[i3])
        c.check("A6 a dub that is cut differently waits, with the reason", rows[i4]["state"] == "check" and rows[i4]["why_code"] == "unverified" and "skáče" in rows[i4]["text"], rows[i4])
        x = s.dub(i5)
        c.check("A7 25 → 23.976 is found and named", x["state"] == "ready" and x["sync"]["stretch"] and abs(x["sync"]["tempo"] - 24000 / 1001 / 25) < 1e-4 and "25" in x["sync"]["tempo_name"], x["sync"] and (x["state"], x["sync"]["text"], x["sync"]["tempo_name"]))
        x = s.dub(i1)
        c.check("A8 points for the graph", all(len(k["points"]) >= 6 and all(0 <= p["p"] <= 100 for p in k["points"]) for k in x["sync"]["checks"]) and len(x["sync"]["checks"]) == 2)
        c.check("A9 Czech goes in, English of the second file does not", [(e["lang"], e["src"], e["include"]) for e in x["plan"]] == [("eng", 0, True), ("eng", 1, False), ("cze", 1, True)], x["plan"])

        # --- B
        r = act([i1, i2, i3, i4], "queue")
        c.check("B1 the ready ones go into the queue, the unverified one does not", r["added"] == 3 and r["skipped"] == {"confirm": 1}, r)
        s.idle()
        done = {i: s.dub(i) for i in (i1, i2, i3)}
        outs = {i: os.path.join(s.media, x["out_path"]) for i, x in done.items()}
        c.check("B2 finished next to the good film under a new name", done[i1]["state"] == "done" and outs[i1].endswith(f"/{name}/{name}.dabing.mkv") and os.path.exists(outs[i1]), done[i1]["out_path"])
        job = next(j for j in s.api("/api/done")[1]["rows"] if j["dub_id"] == i2)
        c.check("B3 the other one of the same film: the name exists, an error at once", next(j for j in s.jobs() if j["dub_id"] == i3)["status"] == "ERROR" and done[i3]["state"] == "ready", (done[i3]["state"], s.jobs()))
        act([i3], "queue")
        c.check("B4 … and before that the page says it", s.dub(i3)["out_exists"] and act([i3], "queue")["skipped"] == {"output_exists": 1})
        suite, env = os.path.join(REPO, "legacy", "TrackForge.py"), dict(os.environ)
        old = os.path.join(s.dir, "desktop.mkv")
        for tag, i, g, b in (("the plain case", i1, good, dub["d_ok"]), ("an offset of its own", i2, mix, dub["d_offset"])):
            if os.path.exists(old):
                os.remove(old)
            r = subprocess.run([sys.executable, os.path.join(REPO, "tests", "synthetic", "run_legacy.py"), "sync", suite, g, b, old], capture_output=True, text=True, env=env)
            c.check(f"B5 {tag}: the same packets at the same times as from the desktop app", os.path.exists(old) and streams(old) == streams(outs[i]), (streams(outs[i]), r.stdout[-300:]))
        t = tags(outs[i2])
        c.check("B6 the tags say how it was verified", t.get("AUDIO_SYNC_CHECK") == "verified" and "offset" in t.get("AUDIO_SYNC_METHOD", "") and tags(outs[i1]).get("AUDIO_SYNC_CHECK") == "verified", t)
        c.check("B7 the job in words", job["outcome"] == "fixed" and any("posunutý" in x["text"] for x in s.job(job["id"])["result"]["more"]), s.job(job["id"])["result"])
        c.check("B8 the finished film is in the library", any(f["name"].endswith(".dabing.mkv") for f in s.films()))

        # --- C
        plan = s.dub(i3)["plan"]
        body = [{"key": plan[2]["key"], "include": True, "name": "Dabing Praha", "default": True}, {"key": plan[0]["key"], "include": True, "comment": False}, {"key": plan[1]["key"], "include": False},
                {"key": "9:audio:77", "include": True}]
        x = s.api(f"/api/dubs/{i3}", {"plan": body, "opts": {"out_name": "Můj výběr.mkv", "neznámé": 1}})[1]
        c.check("C1 order, names and flags are kept, unknown things ignored", [e["key"] for e in x["plan"]] == [plan[2]["key"], plan[0]["key"], plan[1]["key"]] and x["plan"][0]["name"] == "Dabing Praha" and x["plan"][0]["default"]
                and x["state"] == "ready" and x["opts"]["out_name"] == "Můj výběr" and x["out_path"].endswith("/Můj výběr.mkv"), x)
        x = s.api(f"/api/dubs/{i3}/file", {"path": srt})[1]
        e = x["plan"][-1]
        c.check("C2 a separate file: language and forced from its name", e["src"] == 2 and e["lang"] == "cze" and e["forced"] and e["file"] == os.path.basename(srt), e)
        c.check("C3 a file that is no track", s.api(f"/api/dubs/{i3}/file", {"path": "/etc/passwd"})[1].get("detail") == "not_a_track")
        rows = [{k: y[k] for k in ("key", "include", "name", "default", "forced", "comment", "vi", "hi")} for y in x["plan"]]
        rows[-1].update(delay_ms=1500, lang="slo")
        x = s.api(f"/api/dubs/{i3}", {"plan": rows})[1]
        c.check("C4 its language and delay can be changed", x["plan"][-1]["lang"] == "slo" and x["plan"][-1]["delay_ms"] == 1500, x["plan"][-1])
        rows = [{**y, "include": True} for y in rows]
        x = s.api(f"/api/dubs/{i3}", {"plan": rows})[1]
        c.check("C5 one more track of the dub: measured again", x["state"] in ("measuring", "reading") or x["sync"] is None, x["state"])
        x = s.measured([i3])[i3]
        c.check("C6 … and ready with both", x["state"] == "ready" and len(x["audio"]) == 3, x)
        r = act([i3], "queue")
        s.idle()
        out = os.path.join(s.media, s.dub(i3)["out_path"])
        got = subprocess.run(["mkvmerge", "-J", out], capture_output=True, text=True).stdout
        tr = [(t["type"], t["properties"].get("language"), t["properties"].get("track_name"), t["properties"].get("default_track"), t["properties"].get("forced_track")) for t in json.loads(got)["tracks"]]
        c.check("C7 the film has exactly that", r["added"] == 1 and [t[1] for t in tr if t[0] == "audio"] == ["cze", "eng", "eng"] and tr[1][2] == "Dabing Praha" and tr[1][3] and tr[-1][:2] == ("subtitles", "slo") and tr[-1][4], tr)
        first = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0", out], capture_output=True, text=True).stdout.split()[0].strip(",")
        c.check("C8 the separate subtitles are moved by their delay", abs(float(first) - 6.5) < 0.01, first)

        # --- D
        s.api(f"/api/dubs/{i4}", {"opts": {"out_name": "Potvrzený"}})
        r = act([i4], "queue", confirm=True)
        c.check("D1 made after the confirmation", r["added"] == 1 and s.dub(i4)["decided"], r)
        s.idle()
        t = tags(os.path.join(s.media, s.dub(i4)["out_path"]))
        c.check("D2 the film says it was a decision of a person", t.get("AUDIO_SYNC_CHECK") == "manual", t)
        x = s.api(f"/api/dubs/{i5}", {"manual": {"tempo": 24000 / 1001 / 25, "delay_ms": 123}})[1]
        c.check("D3 numbers by hand", x["state"] == "ready" and x["why_code"] == "manual" and x["sync"]["delay_ms"] == 123 and x["sync"]["stretch"], x["sync"])
        act([i5], "verify")
        x = s.measured([i5]) and s.dub(i5)
        c.check("D4 verified: the wrong ones are not confirmed", x["sync"]["manual"] and x["sync"]["delay_ms"] == 123 and "nepotvrzuje" in x["sync"]["text"], x["sync"]["text"])
        c.check("D5 nonsense numbers are refused", s.api(f"/api/dubs/{i5}", {"manual": {"tempo": 3, "delay_ms": 0}})[1].get("detail") == "bad_numbers")
        i6 = s.pair(dirty)[1]["id"]
        x = s.measured([i6])[i6]
        c.check("D6 a film without a dub is ready at once", x["state"] == "ready" and x["why_code"] == "single" and not x["dub"], x)
        rows = [{"key": e["key"], "include": e["lang"] == "cze"} for e in s.dub(i6)["plan"]]
        s.api(f"/api/dubs/{i6}", {"plan": rows})
        act([i6], "queue")
        s.idle()
        out = s.dub(i6)["out_path"]
        got = streams(os.path.join(s.media, out))
        c.check("D7 only the chosen tracks of it stay", {g[2] for g in got if g[0] != "video"} == {"cze"} and any(g[0] == "video" for g in got) and "[example.org]" not in str(tags(os.path.join(s.media, out))), got)

        # --- E
        show, cz = os.path.join(s.media, "Seriály", "Show", "Season 1"), os.path.join(s.sources, "Show CZ")
        for n, g in enumerate(("g_same", "g_same", "g_mix"), 1):
            put(show, f"Show S01E0{n}.mkv", os.path.join(d, g + ".mkv"))
        for n, b in ((1, "d_ok"), (3, "d_offset"), (9, "d_ok")):
            put(cz, f"show.1x0{n}.mkv", os.path.join(d, b + ".mkv"))
        away = os.path.join(a.work, "t31_away")               # a link that leads out of the connected folders
        put(away, "show.1x02.mkv", os.path.join(d, "d_ok.mkv"))
        os.symlink(away, os.path.join(cz, "Link"))
        os.symlink(os.path.join(away, "show.1x02.mkv"), os.path.join(cz, "show.1x02.mkv"))
        r = s.api("/api/dubs/series", {"good": show, "dub": cz})[1]
        c.check("E1 paired by the number of the episode, a link that leads out is not followed", r.get("films") == 3 and r.get("paired") == 2, r)
        page = s.api("/api/dubs")[1]
        g = page["groups"][0]
        ep = {f["name"][5:11]: f for f in page["films"] if f["group"] == g["id"]}
        c.check("E2 an episode without a partner, a file without an episode", ep["S01E02"]["state"] == "lone" and [x["name"] for x in g["spare"]] == ["show.1x09.mkv"], (ep["S01E02"], g))
        s.measured()
        e1, e2, e3 = (ep[k]["id"] for k in ("S01E01", "S01E02", "S01E03"))
        x = s.dub(e1)
        c.check("E3 neighbours", x["series"]["films"] == [e1, e2, e3])
        p = x["plan"]
        s.api(f"/api/dubs/{e1}", {"plan": [{"key": p[2]["key"], "include": True, "name": "CZ"}, {"key": p[0]["key"], "include": True}, {"key": p[1]["key"], "include": False}]})
        r = s.api(f"/api/dubs/{e1}/series", {})[1]
        x = s.dub(e3)
        c.check("E4 one choice for all", r["changed"] == 1 and [(e["lang"], e["src"]) for e in x["plan"] if e["include"]] == [("cze", 1), ("eng", 0)] and x["plan"][0]["name"] == "CZ" and x["state"] == "ready", x["plan"])
        x = s.api(f"/api/dubs/{e2}", {"dub": os.path.join(cz, "show.1x09.mkv")})[1]
        s.measured([e2])
        x = s.dub(e2)
        c.check("E5 a file chosen for the lone episode: read, measured, with the choice of the series", x["state"] == "ready" and x["plan"][0]["name"] == "CZ" and not x["series"]["spare"], (x["state"], x["plan"][:1], x["series"]))
        r = act([e1, e2, e3], "queue")
        s.idle()
        c.check("E6 all three finished", r["added"] == 3 and all(s.dub(e)["state"] == "done" for e in (e1, e2, e3)), [s.dub(e)["state"] for e in (e1, e2, e3)])

        # --- F
        i7 = s.pair(good, dub["d_drift"])[1]["id"]
        s.until(lambda q: s.dub(i7)["state"] == "measuring" and s.dub(i7).get("work"), 60, 0.05)
        act([i7], "stop")
        s.until(lambda q: s.dub(i7)["state"] == "new", 30)
        c.check("F1 stopped: not measured, nothing left", s.dub(i7)["state"] == "new" and not os.listdir(os.path.join(s.data, "temp")), (s.dub(i7)["state"], os.listdir(os.path.join(s.data, "temp"))))
        act([i7], "measure")
        s.until(lambda q: s.dub(i7).get("work"), 60, 0.05)
        code = s.stop()
        s.start()
        s.ready()
        x = s.measured([i7])[i7]
        c.check("F2 after a restart the measuring goes on by itself", code in (0, -15) and x["state"] == "ready" and x["repaired"], (code, x))
        act([i7], "measure")
        s.until(lambda q: s.dub(i7).get("work"), 60, 0.05)
        s.stop(signal.SIGKILL)
        s.start()
        s.ready()
        x = s.measured([i7])[i7]
        c.check("F3 also after a hard kill", x["state"] == "ready", x)
        work = os.path.join(s.data, "work", f"dub_{i7}")
        c.check("F4 the repaired track waits for the film", os.path.isdir(work) and len(os.listdir(work)) == 1, os.path.isdir(work) and os.listdir(work))
        gone = put(src, "gone.mkv", dub["d_ok"])
        i8 = s.pair(mix, gone)[1]["id"]
        s.measured([i8])
        os.remove(gone)
        s.api(f"/api/dubs/{i8}", {"opts": {"out_name": "Zmizel"}})
        act([i8], "queue", confirm=True)
        s.idle()
        j = next((j for j in s.jobs() if j["dub_id"] == i8), None)
        c.check("F5 a source that vanished: an error in words, no film", j and j["status"] == "ERROR" and "není" in j["reason"] and not os.path.exists(os.path.join(films, "Jiný mix", "Zmizel.mkv")), j)

        # --- G
        target = os.path.join(s.media, "Hotové")
        os.makedirs(target)
        c.check("G1 a folder outside is refused", s.api(f"/api/dubs/{i7}", {"opts": {"out_dir": src}})[1].get("detail") == "not_a_folder" and s.api(f"/api/dubs/{i7}", {"opts": {"out_dir": "/tmp"}})[1].get("detail") == "not_a_folder")
        x = s.api(f"/api/dubs/{i7}", {"opts": {"out_dir": target, "out_name": "a/../b:*?"}})[1]
        c.check("G2 a chosen folder; the name cannot lead elsewhere", x["out_path"] == "Hotové/a..b.mkv", x["out_path"])
        s.api(f"/api/dubs/{i7}", {"opts": {"out_name": ""}})
        act([i7], "queue")
        s.idle()
        x = s.dub(i7)
        c.check("G3 in another folder the film keeps its name; the repaired track is tidied up", x["state"] == "done" and os.path.exists(os.path.join(target, name + ".mkv")) and not os.path.exists(work), (x["state"], x["out_path"], os.path.exists(work)))
        s.api("/api/settings", {"values": {"dub_out": target}})
        c.check("G4 the folder from Settings", s.dub(i2)["out_path"].startswith("Hotové/"), s.dub(i2)["out_path"])
        s.api("/api/settings", {"values": {"dub_out": ""}})
        only = put(src, "good in sources.mkv", os.path.join(d, "g_same.mkv"))
        i9 = s.pair(only, dub["d_ok"])[1]["id"]
        s.measured([i9])
        x = s.dub(i9)
        c.check("G5 a good film among the sources: no folder for the result, nothing may be written there", x["out_path"] == "" and not x["can_replace"] and act([i9], "queue")["skipped"] == {"no_folder": 1}, x["out_path"])
        place = put(os.path.join(films, "Na místě"), "Na místě.mkv", os.path.join(d, "g_same.mkv"))
        i10 = s.pair(place, dub["d_ok"])[1]["id"]
        s.measured([i10])
        s.api(f"/api/dubs/{i10}", {"opts": {"in_place": True}})
        act([i10], "queue")
        s.idle()
        c.check("G6 in place: the film has the dub, no other file", os.listdir(os.path.dirname(place)) == ["Na místě.mkv"] and [x[2] for x in streams(place)[1:]] == ["eng", "cze"], os.listdir(os.path.dirname(place)))

        # --- H
        def pcm(q):
            code, b, _h = s.api(f"/api/dubs/{i1}/sound?{q}", raw="bytes")
            with wave.open(io.BytesIO(b)) as w:
                x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2).astype(float)
                return code, x, w.getframerate()
        code, x, sr = pcm("t=100&seconds=6&mode=both&good=1&dub=1")
        n = 1 << 18
        cc = np.fft.irfft(np.fft.rfft(x[:, 0], n) * np.conj(np.fft.rfft(x[:, 1], n)), n)
        k = int(np.argmax(cc))
        lag = (k - n if k > n // 2 else k) / sr * 1000
        c.check(f"H1 the sound of both films plays at the same moment ({lag:.2f} ms)", code == 200 and abs(x.shape[0] / sr - 6) < 0.01 and abs(lag) < 1.0, (code, x.shape, lag))
        code, y, _ = pcm("t=100&seconds=6&mode=both&good=1&dub=1&delay_ms=-1156&tempo=1")
        cc = np.fft.irfft(np.fft.rfft(y[:, 0], n) * np.conj(np.fft.rfft(y[:, 1], n)), n)
        k = int(np.argmax(cc))
        lag = (k - n if k > n // 2 else k) / sr * 1000
        c.check(f"H2 numbers not saved yet are heard ({lag:.0f} ms)", abs(abs(lag) - 100) < 2, lag)
        code, b, h = s.api(f"/api/dubs/{i1}/frame?side=dub&t=50", raw="bytes")
        c.check("H3 a picture", code == 200 and b[:3] == b"\xff\xd8\xff" and h["Content-Type"] == "image/jpeg")
        r = s.api(f"/api/dubs/{i1}/pictures?side=good&t=50&seconds=3")[1]
        c.check("H4 a short piece of the picture", r["fps"] == 10 and 29 <= len(r["frames"]) <= 31, len(r.get("frames", [])))
        c.check("H5 past the end it says so", s.api(f"/api/dubs/{i1}/frame?side=good&t=99999")[1].get("detail") == "no_sample")
        r = s.api("/api/browse")[1]
        c.check("H6 the connected folders, sources marked", [(x["name"], x["source"]) for x in r["dirs"]] == [("Filmy", False), ("Hotové", False), ("Seriály", False), ("Show CZ", True), ("Stažené", True)], r["dirs"])
        r = {k: s.api("/api/browse?path=" + p)[1]["path"] for k, p in (("etc", "/etc"), ("up", s.dir), ("gone", films.replace(" ", "%20") + "/uz_neni/ani_toto"))}
        c.check("H7 nothing else can be seen; a folder that is gone opens the one above", r == {"etc": "", "up": "", "gone": films}, r)
        from urllib.parse import quote
        r = s.api("/api/browse?kind=track&path=" + quote(src))[1]
        c.check("H8 only what can be chosen is offered", [f["name"] for f in r["files"]] == ["film.cs.forced.srt"], r["files"])
        c.check("H9 folders for writing only from the library", {x["name"] for x in s.api("/api/browse?kind=out")[1]["dirs"]} == {"Filmy", "Hotové", "Seriály"})

        # --- J
        live = os.path.join(src, "nahrávka.ts")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", dub["d_ok"], "-map", "0:v", "-map", "0:a", "-c", "copy", "-output_ts_offset", "3600", "-f", "mpegts", live], check=True)
        before[live] = sha(live)
        i8 = s.pair(good, live)[1]["id"]
        x, kept = s.measured()[i8], os.path.join(s.data, "work", f"dub_{i8}_source")
        c.check("J1 a recording, whose clock begins at an hour: measured like the same dub in an MKV", x["state"] == "ready" and "−1 256 ms" in x["text"] and s.dub(i8)["dub_name"] == "nahrávka.ts" and
                [f for _r, _d, fs in os.walk(kept) for f in fs] == ["nahrávka.mkv"], (x["state"], x["text"], s.dub(i8)["dub_name"]))
        code, b, _h = s.api(f"/api/dubs/{i8}/sound?t=100&seconds=6&mode=both", raw="bytes")
        y = np.frombuffer(wave.open(io.BytesIO(b)).readframes(6 * sr), "<i2").reshape(-1, 2).astype(float) if code == 200 else None
        cc = np.fft.irfft(np.fft.rfft(y[:, 0], n) * np.conj(np.fft.rfft(y[:, 1], n)), n) if y is not None else [0]
        k = int(np.argmax(cc))
        c.check("J2 heard at the right place", code == 200 and abs((k - n if k > n // 2 else k) / sr * 1000) < 2, (code, k))

        def sound_of(path):
            r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-map", "0:a:1", "-c", "copy", "-f", "framemd5", "-"], capture_output=True, text=True, check=True).stdout
            return [(int(x.split(",")[2]), x.split(",")[5].strip()) for x in r.splitlines() if x[:1] != "#"]
        made = []
        for k in (1, 2):                                                                    # the second time its copy has to be made again
            s.api(f"/api/dubs/{i8}", {"opts": {"out_name": f"Z nahrávky {k}", "out_dir": os.path.dirname(good)}})
            r = act([i8], "queue")
            s.idle()
            made.append((r["added"], s.dub(i8)["state"], os.path.exists(kept)))
        one, *two = (sound_of(p) for p in (outs[i1], os.path.join(os.path.dirname(good), "Z nahrávky 1.mkv"), os.path.join(os.path.dirname(good), "Z nahrávky 2.mkv")))
        c.check("J3 the film has the same sound at the same times as from the MKV, also when it is made once more; the copy of the recording is tidied up", made == [(1, "done", False)] * 2 and
                all(len(x) == len(one) and all(a[1] == b[1] and abs(a[0] - b[0]) <= 2 for a, b in zip(x, one)) for x in two), (made, [len(x) for x in (one, *two)], [(a, b) for a, b in zip(one, two[0]) if a != b][:3]))

        short = os.path.join(src, "sestřih.mp4")                                            # nine tenths of a second cut off without encoding: they are hidden before zero
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.9", "-i", dub["d_ok"], "-map", "0:v", "-map", "0:a", "-c", "copy", short], check=True)
        before[short] = sha(short)
        i9 = s.pair(good, short)[1]["id"]
        x = s.measured()[i9]
        s.api(f"/api/dubs/{i9}", {"opts": {"out_name": "Ze sestřihu", "out_dir": os.path.dirname(good)}})
        r = act([i9], "queue")
        s.idle()
        film = os.path.join(os.path.dirname(good), "Ze sestřihu.mkv")
        where = {h: t for t, h in one}
        gone = [(t, where[h]) for t, h in (sound_of(film) if os.path.exists(film) else []) if h in where and abs(t - where[h]) > 2]
        c.check("J4 an MP4 with a piece cut off without encoding: the sound is where it was", x["state"] == "ready" and r["added"] == 1 and s.dub(i9)["state"] == "done" and os.path.exists(film) and
                len(sound_of(film)) > 0.98 * len(one) and len(gone) < 0.05 * len(one), (x["state"], x["text"], s.dub(i9)["state"], s.dub(i9).get("error"), gone[:5], len(gone)))

        n = act([i1, i2, i5, i6], "delete")["changed"]
        c.check("H10 removed from the list, the films stay", n == 4 and s.api(f"/api/dubs/{i1}")[0] == 404 and os.path.exists(outs[i1]))

        c.check("I1 the sources and the good films are untouched", all(sha(p) == h for p, h in before.items()), [p for p, h in before.items() if sha(p) != h])
        c.check("I2 nothing unfinished anywhere", not s.leftovers() and not [f for r_, _d, fs in os.walk(s.sources) for f in fs if ".part" in f], s.leftovers())
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
