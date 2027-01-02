"""t50 – is the file of a film whole, and what a person can choose for every repair (0.36.0-dev.7).

A  health: a film without a fault; a piece replaced by zeros, a piece cut out, a file cut off, a broken place in the sound and in the picture, each of them in the right
   place of the film and only as deep as it was asked to look; nothing is written, a cancel ends the tools
B  health: what the header says – no picture, no sound, sound that begins late, a file that is no film, a copy that was not finished, sound missing inside of a track; the texts
C  finish: a fallback for chosen tracks with a format, bit rate, channels and a name; numbers of another film are refused
D  finish: labels put right, forced captions of one or of all languages, only chosen parts of the cleaning
E  the command line"""
import hashlib
import os
import shutil
import subprocess
import threading
import time

from tfcheck import Checker, args, cli, ensure_clean_media, ensure_gap_media, ensure_subs_media, media_env, media_tool

from trackforge_core import Cancelled, Ctx, clean, finish, health, texts
from trackforge_core.mux import MuxError
from trackforge_core.probe import probe_tracks

S = 120                                # s, length of the film


def sha(p):
    with open(p, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def mkv(*a):
    """mkvmerge, mkvpropedit: their code 1 is a warning, not an error."""
    r = subprocess.run(a, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode > 1:
        raise RuntimeError(f"{a[0]} {r.returncode}: {(r.stdout + r.stderr)[-500:]}")


def make(work):
    """Two minutes: a moving picture, AC-3 5.1, FLAC stereo and AAC, subtitles."""
    p = os.path.join(work, "health.mkv")
    if os.path.exists(p):
        return p
    env, srt = media_env(), os.path.join(work, "h.srt")
    with open(srt, "w", encoding="utf-8") as fh:
        fh.write("".join(f"{i}\n00:{i * 5 // 60:02d}:{i * 5 % 60:02d},000 --> 00:{(i * 5 + 2) // 60:02d}:{(i * 5 + 2) % 60:02d},000\nVěta {i}\n\n" for i in range(1, S // 5)))
    ff = [media_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=480x270:rate=24:d={S}", "-f", "lavfi", "-i", f"anoisesrc=d={S}:a=0.2:seed=5:r=48000:c=pink", "-i", srt]
    subprocess.run(ff + ["-map", "0", "-map", "1", "-map", "1", "-map", "1", "-map", "2", "-c:v", "libx264", "-preset", "veryfast", "-g", "48", "-c:a:0", "ac3", "-ac:a:0", "6", "-b:a:0", "448k",
                         "-c:a:1", "flac", "-ac:a:1", "2", "-c:a:2", "aac", "-ac:a:2", "2", "-c:s", "srt", "-metadata:s:a:0", "language=cze", "-metadata:s:a:1", "language=eng",
                         "-metadata:s:a:2", "language=ger", "-metadata:s:s:0", "language=cze", os.path.join(work, "h_raw.mkv")], check=True, env=env)
    mkv("mkvmerge", "-q", "-o", p, os.path.join(work, "h_raw.mkv"))
    for x in (srt, os.path.join(work, "h_raw.mkv")):
        os.remove(x)
    return p


def place(film, stream, t):
    """(position in the file, size) of the first packet of a stream at a time of the film."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "packet=pts_time,pos,size", "-of", "csv=p=0", film], capture_output=True, text=True, check=True)
    for ln in r.stdout.splitlines():
        v = dict(zip(("t", "size", "pos"), ln.split(",")))
        if v["t"] != "N/A" and float(v["t"]) >= t:
            return int(v["pos"]), int(v["size"])
    raise AssertionError((stream, t))


def spoil(film, out, *places):
    """A copy with bytes changed in the middle of packets: places = (position, size)."""
    with open(film, "rb") as fh:
        b = bytearray(fh.read())
    for pos, size in places:
        for k in range(pos + size // 3, pos + 2 * size // 3):
            b[k] ^= 0x5A
    with open(out, "wb") as fh:
        fh.write(b)
    return out


def near(t, want, tol=1.5):
    return t is not None and abs(t - want) <= tol


def main():
    a = args(__doc__)
    c, ctx = Checker("t50_health"), Ctx()
    w = os.path.join(a.work, "t50")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    film, gap_d, clean_d, subs_d = make(a.work), ensure_gap_media(a.work), ensure_clean_media(a.work), ensure_subs_media(a.work)
    with open(film, "rb") as fh:
        whole = fh.read()
    at = lambda t: place(film, "v:0", t)[0]                                            # noqa: E731

    # --- A
    for how in health.HOWS:
        seen = []
        r = health.examine(Ctx(progress=seen.append) if how != "quick" else ctx, film, how)
        ok = r.state == "ok" and not r.problem and not r.errors and not r.holes and not r.track_holes and abs(r.duration - S) < 1 and (how == "quick" or near(r.ends, S, 1) and len(seen) > 5 and seen == sorted(seen))
        c.check(f"A1 a film without a fault, {how}", ok, r)
    p = os.path.join(w, "zeros.mkv")
    with open(p, "wb") as fh:
        fh.write(whole[:at(40)] + bytes(at(52) - at(40)) + whole[at(52):])
    q, r = health.examine(ctx, p, "quick"), health.examine(ctx, p, "read")
    c.check("A2 a piece of zeros: the header knows nothing, reading finds the place", q.state == "ok" and not r.short and r.problem == "holes" and r.state == "bad" and len(r.holes) == 1 and near(r.holes[0]["a"], 40) and near(r.holes[0]["b"], 52, 2.5), (q.state, r))
    p = os.path.join(w, "cut.mkv")
    with open(p, "wb") as fh:
        fh.write(whole[:at(70)] + whole[at(75):])
    r = health.examine(ctx, p, "read")
    c.check("A3 a piece cut out of the file", r.problem == "holes" and len(r.holes) == 1 and not r.errors and near(r.holes[0]["a"], 70) and near(r.holes[0]["b"], 75, 2.5), r)
    p = os.path.join(w, "short.mkv")
    with open(p, "wb") as fh:
        fh.write(whole[:at(80)])
    q, r = health.examine(ctx, p, "quick"), health.examine(ctx, p, "read")
    c.check("A4 a file that was not copied to its end: the quick check knows it too, reading says where the film ends", (q.problem, q.short, q.size) == ("incomplete", len(whole) - at(80), len(whole)) and q.state == "bad" and
            r.problem == "ends_early" and r.short == q.short and r.state == "bad" and near(r.ends, 80, 2) and abs(r.duration - S) < 1 and not r.errors, (q, r))
    p = spoil(film, os.path.join(w, "sound.mkv"), place(film, "a:0", 30), place(film, "a:1", 90), place(film, "a:1", 91))
    q, r = health.examine(ctx, p, "quick"), health.examine(ctx, p, "read")
    got = [(e["what"], e["codec"], e["idx"], e["lang"]) for e in r.errors]
    c.check("A5 broken sound: which track and where", q.state == "ok" and r.problem == "" and r.state == "warn" and got == [("sound", "ac3", 1, "cze"), ("sound", "flac", 2, "eng")] and near(r.errors[0]["t"], 30) and
            near(r.errors[1]["t"], 90), r.errors)
    p = spoil(film, os.path.join(w, "picture.mkv"), place(film, "v:0", 60), place(film, "v:0", 60.2))
    q, r = health.examine(ctx, p, "read"), health.examine(ctx, p, "decode")
    c.check("A6 a broken picture shows only when it is decoded", q.state == "ok" and r.state == "warn" and {e["what"] for e in r.errors} == {"picture"} and near(r.errors[0]["t"], 60, 2.5), (q.errors, r.errors))
    # what an independent review of 0.36.0-dev.8 found: a track that ends in the middle, a film without its beginning
    only, half, end, late = (os.path.join(w, x) for x in ("only.mka", "half.mkv", "credits.mkv", "begins.mkv"))
    for t, out in ((60, half), (110, end)):
        mkv("mkvmerge", "-q", "-o", only, "--split", f"parts:-00:{t // 60:02d}:{t % 60:02d}", "--no-video", "--no-subtitles", "--audio-tracks", "1", film)
        mkv("mkvmerge", "-q", "-o", out, "--audio-tracks", "2,3", film, only)
        os.remove(only)
    real, health.TAIL_GAP = health.TAIL_GAP, 5.0
    try:
        rows = {(f, how): health.examine(ctx, f, how) for f in (half, end, film) for how in ("quick", "read")}
    finally:
        health.TAIL_GAP = real
    c.check("A6b the sound of one language ends in the middle of the film: a warning that says where, also from the header alone", all(rows[half, h].state == "warn" and not rows[half, h].problem and not rows[half, h].early
            and [(x["lang"], round(x["a"]), round(x["b"]), x["end"]) for x in rows[half, h].track_holes] == [("cze", 60, 120, True)] for h in ("quick", "read")), {k: v.to_dict() for k, v in rows.items() if k[0] == half})
    c.check("A6c it ends with the closing titles: only a word about it, the film is in order", all(rows[end, h].state == "ok" and not rows[end, h].track_holes and [(x["lang"], round(x["s"])) for x in rows[end, h].early] == [("cze", 10)]
            for h in ("quick", "read")) and not any(rows[film, h].early or rows[film, h].track_holes for h in ("quick", "read")), {k: v.to_dict() for k, v in rows.items() if k[0] == end})
    said = [[x["text"] for x in texts.health_texts(rows[f, "read"].to_dict(), lang)] for f, lang in ((half, "cs"), (end, "en"))]
    c.check("A6d … in words", "končí v 1:00, o 60 s dřív než film" in said[0][0] and "before the film (most likely only the closing titles)" in said[1][0], said)
    mkv("mkvmerge", "-q", "-o", late, *[x for n in range(5) for x in ("--sync", f"{n}:12000")], film)
    r = health.examine(ctx, late, "read")
    c.check("A6e nothing at all in the first 12 s: a piece of the film is missing", r.problem == "holes" and len(r.holes) == 1 and r.holes[0]["a"] == 0 and near(r.holes[0]["b"], 12, 0.2) and not r.track_holes, r)
    with open(os.path.join(w, "tiny.mkv"), "wb") as fh:
        fh.write(b"\x1a\x45\xdf\xa3")
    c.check("A6f a file of four bytes is no film and no crash", health.missing_end(os.path.join(w, "tiny.mkv")) == (0, 0) and health.examine(ctx, os.path.join(w, "tiny.mkv"), "read").state == "bad")
    for f in (half, end, late, os.path.join(w, "tiny.mkv")):
        os.remove(f)
    before = {f: sha(os.path.join(w, f)) for f in os.listdir(w)}
    for f in before:
        health.examine(ctx, os.path.join(w, f), "read")
    c.check("A7 nothing was written", before == {f: sha(os.path.join(w, f)) for f in os.listdir(w)} and len(before) == 5)
    stop, t0 = threading.Event(), time.time()
    threading.Timer(0.4, stop.set).start()
    try:
        health.examine(Ctx(cancel=stop.is_set), film, "decode")
        ended = "finished"
    except Cancelled:
        ended = "cancelled"
    c.check("A8 a cancel ends it at once", ended == "cancelled" and time.time() - t0 < 5, (ended, time.time() - t0))

    # --- B
    nopic, nosound, junk = (os.path.join(w, x) for x in ("nopicture.mkv", "nosound.mkv", "junk.mkv"))
    mkv("mkvmerge", "-q", "-o", nopic, "--no-video", film)
    mkv("mkvmerge", "-q", "-o", nosound, "--no-audio", film)
    with open(junk, "wb") as fh:
        fh.write(os.urandom(200000))
    got = {n: health.examine(ctx, p, "read").problem for n, p in (("picture", nopic), ("sound", nosound), ("film", junk), ("file", os.path.join(w, "no.mkv")))}
    c.check("B1 what the header says", got == {"picture": "no_video", "sound": "no_audio", "film": "duration", "file": "missing"}, got)
    r = health.examine(ctx, os.path.join(gap_d, "library.mkv"), "read")
    c.check("B2 sound that begins late is no hole in the film", r.state == "ok" and len(r.late) == 3 and not r.track_holes, r)
    r = health.examine(ctx, os.path.join(clean_d, "picture.mkv"), "quick")
    c.check("B3 a cover stored as video", r.pictures == 1 and r.state == "warn", r)
    p = os.path.join(w, "explorer.mkv")                                                  # what Windows copies has its full size at once
    with open(p, "wb") as fh:
        fh.write(whole[:at(60)] + bytes(len(whole) - at(60)))
    q = health.examine(ctx, p, "quick")
    pieces = [health.missing_end(x) for x in (film, os.path.join(gap_d, "library.mkv"), os.path.join(clean_d, "junk.mkv"), os.path.join(subs_d, "pgs.mkv"), junk)]
    c.check("B3b a copy Windows did not finish: full size, zeros at the end", q.problem == "incomplete" and q.size == len(whole) and abs(q.short - (len(whole) - at(60))) <= 2 * health.TAIL and [x for x, _ in pieces] == [0] * 5 and
            [n for _, n in pieces[:4]] == [os.path.getsize(x) for x in (film, os.path.join(gap_d, "library.mkv"), os.path.join(clean_d, "junk.mkv"), os.path.join(subs_d, "pgs.mkv"))], (q.short, len(whole) - at(60), pieces))
    got = []                                                                              # a program that took something out may leave a filling of zeros at the end
    for size, n in ((200000, 4), (70000, 5), (3000000, 8), (70 * 2 ** 20, 8), (100, 1)):
        p = os.path.join(w, "filling.mkv")
        head = b"\xec" + (size | 1 << (7 * n)).to_bytes(n, "big")
        k = whole.index(b"\x18\x53\x80\x67") + 4
        long, m = health._number(whole, k)
        with open(p, "wb") as fh:
            fh.write(whole[:k] + (long + len(head) + size | 1 << (7 * m)).to_bytes(m, "big") + whole[k + m:] + head)
            fh.truncate(len(whole) + len(head) + size)
        got.append((health.missing_end(p), os.path.getsize(p)))
        if n == 5:
            read = health.examine(ctx, p, "read")
        with open(p, "r+b") as fh:                                                        # the same without the head of the filling: nobody wrote the end of it
            fh.seek(len(whole))
            fh.write(bytes(len(head)))
        got.append((health.missing_end(p), os.path.getsize(p)))
    os.remove(p)
    with open(os.path.join(w, "after.mkv"), "wb") as fh:                                  # zeros behind the end of the film are not the film
        fh.write(whole + bytes(300000))
    c.check("B3e zeros that are a filling at the end of a whole film are no unfinished copy", [x for x, _ in got[::2]] == [(0, n) for _, n in got[::2]] and read.state == "ok" and
            [x for x, _ in got[1:-1:2]] == [(n - len(whole), n) for _, n in got[1:-1:2]] and health.missing_end(os.path.join(w, "after.mkv")) == (0, len(whole)), (got, read))
    os.remove(os.path.join(w, "after.mkv"))
    times, hole = os.path.join(w, "times.txt"), os.path.join(w, "hole.mkv")                # eight seconds of the first track are not there
    with open(times, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# timestamp format v2\n" + "".join(f"{i * 32 + (8000 if i >= 1500 else 0)}\n" for i in range(3800)))          # newer versions of FFmpeg make one frame more than 3750
    mkv("mkvmerge", "-q", "-o", hole, "--timestamps", "1:" + times, film)
    q, r = health.examine(ctx, hole, "quick"), health.examine(ctx, hole, "read")
    c.check("B3c sound missing inside of a track: the quick check knows how much, reading also where", q.state == "warn" and [(x["idx"], x["lang"], x["s"]) for x in q.thin] == [(1, "cze", 8.0)] and r.state == "warn" and not r.holes and
            [(x["idx"], round(x["a"]), round(x["b"])) for x in r.track_holes] == [(1, 48, 56)] and not r.thin, (q.thin, r.track_holes))
    mkv("mkvpropedit", "-q", hole, "--edit", "info", "--set", "title=x")
    c.check("B3d a change of the header does not matter", health.missing_end(hole)[0] == 0 and [x["s"] for x in health.examine(ctx, hole, "quick").thin] == [8.0], health.missing_end(hole))
    said = {lang: [x["text"] for f in ("zeros", "cut", "short", "sound", "picture", "nopicture", "nosound", "junk", "explorer", "hole") for x in texts.health_texts(health.examine(ctx, os.path.join(w, f + ".mkv"), "read").to_dict(), lang)]
            for lang in ("cs", "en")}
    c.check("B4 a sentence about everything, in both languages", len(said["cs"]) == len(said["en"]) >= 8 and not any("None" in x or "{" in x for v in said.values() for x in v) and
            not set(said["cs"]) & set(said["en"]) and any(x.startswith("chybí kus filmu") and "0:40" in x for x in said["cs"]), said)

    # --- C
    copy = os.path.join(w, "work.mkv")
    F = finish.Finish
    audio = lambda p: probe_tracks(ctx, p)["audio"]                                   # noqa: E731

    def ac3(src=film, **o):
        shutil.copy(src, copy)
        r = finish.run(ctx, copy, F(ac3={"codec": "ac3", "rate": "448k", "rate2": "192k", "channels": 6, "name": None, "tracks": None, **o}))
        return r, [(t["idx"], t["lang_raw"], t["codec"], t["channels"], t["title_raw"]) for t in audio(copy)]
    r, t = ac3()
    c.check("C1 by itself: only for a language that needs it, right behind its source, named by the format", [x[1:4] for x in t] == [("cze", "ac3", 6), ("eng", "flac", 2), ("eng", "ac3", 2), ("ger", "aac", 2)] and
            t[2][4] == "AC-3 2.0 192 kb/s" and not r.problem, t)
    r, t = ac3(tracks=[1], codec="eac3", rate="768k", name="Pro televizi")
    c.check("C2 a chosen track gets one although its language has AC-3", [x[1:] for x in t][:2] == [("cze", "ac3", 6, ""), ("cze", "eac3", 6, "Pro televizi")] and len(t) == 4, t)
    r, t = ac3(tracks=[1], channels=2, name="")
    c.check("C3 stereo with the bit rate for stereo, without a name", t[1][2:] == ("ac3", 2, "") and r.done[0]["added"][0]["rate"] == "192k", (t, r.done))
    shutil.copy(film, copy)
    was, why = sha(copy), []
    for o in ({"tracks": [7]}, {"tracks": [5]}, {"codec": "mp3", "tracks": [1]}):
        try:
            finish.run(ctx, copy, F(ac3={"codec": "ac3", "rate": "448k", "rate2": "192k", "channels": 6, "name": None, **o}))
            why.append("done")
        except MuxError as e:
            why.append(e.code)
    c.check("C4 numbers that are not in this film and a strange format: nothing happens", why == ["track_map"] * 3 and sha(copy) == was, why)

    # --- D
    n = clean.mark(ctx, copy, [{"idx": 1, "role": "comment"}, {"idx": 2, "role": "ad"}])
    flags = lambda p: [(bool(t["is_comm"]), bool(t["is_ad"])) for t in audio(p)]           # noqa: E731
    one = flags(copy)
    r = finish.run(ctx, copy, F(mark=[{"idx": 1, "role": "main"}, {"idx": 3, "role": "comment"}]))
    c.check("D1 labels of the sound", n == 2 and one == [(True, False), (False, True), (False, False)] and flags(copy) == [(False, False), (False, True), (True, False)] and r.done[0]["step"] == "mark" and r.done[0]["marked"] == 2,
            (n, one, flags(copy), r.done))
    subs = lambda p: [(t["lang_raw"], t["codec"], t["forced"]) for t in probe_tracks(ctx, p)["subs"]]           # noqa: E731
    pgs, bare = os.path.join(subs_d, "pgs.mkv"), os.path.join(w, "bare.mkv")              # the first one has forced Czech captions as text already
    mkv("mkvmerge", "-q", "-o", bare, "--subtitle-tracks", ",".join(str(t["mkv_id"]) for t in probe_tracks(ctx, pgs)["subs"] if not t["forced"]), pgs)
    got = {}
    for k, v, src in (("one", "cze", pgs), ("list", ["cze"], pgs), ("all", ["*"], bare), ("have", ["*"], pgs), ("other", ["ger"], pgs)):
        shutil.copy(src, copy)
        r = finish.run(ctx, copy, F(forced=v))
        got[k] = [(lang, f) for lang, codec, f in subs(copy) if "pgs" in codec and f]
    c.check("D2 forced captions of one language, of several, of all that have none", got == {"one": [("cze", 1)], "list": [("cze", 1)], "all": [("cze", 1)], "have": [], "other": []}, got)
    junk, got = os.path.join(clean_d, "junk.mkv"), {}
    for k, o in (("title", dict(clear_title=True, clean_tags=False, clean_attachments=False)), ("tags", dict(clear_title=False, clean_tags=True, clean_attachments=False)),
                 ("attachments", dict(clear_title=False, clean_tags=False, clean_attachments=True)), ("nothing", dict(clear_title=False, clean_tags=False, clean_attachments=False))):
        shutil.copy(junk, copy)
        r = finish.run(ctx, copy, F(clean=True, **o)).done[0]
        got[k] = (bool(r["title"]), r["tags"] > 0, r["attachments"] > 0, r["status"])
    c.check("D3 only the chosen parts of the cleaning", got == {"title": (True, False, False, "changed"), "tags": (False, True, False, "changed"), "attachments": (False, False, True, "changed"), "nothing": (False, False, False, "unchanged")}, got)

    # --- E
    rc, out, err = cli("health", os.path.join(w, "zeros.mkv"), film, "--how", "read")
    rows = (out or {}).get("files", [])
    c.check("E1 the command line", rc == 0 and [(os.path.basename(x["path"]), x["state"], x["problem"]) for x in rows] == [("zeros.mkv", "bad", "holes"), ("health.mkv", "ok", "")] and rows[0]["texts"], (rc, out, err[-300:]))
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
