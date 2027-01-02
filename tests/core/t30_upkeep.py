"""t30 – repairs of finished films and their full comparison (0.36.0-dev.2).

A  look: what the headers say (AC-3, commentaries, subtitles, junk, order and names)
B  every repair on a copy: the finding is gone, everything else is the same packet by packet, the film is untouched
C  the comparison notices every kind of damage: a missing, shifted, shortened or changed track, a lost chapter, a lost flag
D  header only: the film itself is written into, but not one packet; several repairs in one go
E  the plan of a film: languages, order, names, episodes of a series, the choice of one episode for the others"""
import hashlib
import os
import shutil
import subprocess

from tfcheck import Checker, args, ensure_clean_media, ensure_subs_media, media_env, media_tool

from trackforge_core import Ctx, finish, look, plan, tags, upkeep
from trackforge_core.mux import MuxError
from trackforge_core.probe import mkvmerge_info, probe_tracks


def sha(p):
    with open(p, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def packets(p, idx):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-map", f"0:{idx}", "-c", "copy", "-f", "md5", "-"], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def make(work):
    """A film with a picture, TrueHD and FLAC, a commentary, SRT stored twice, chapters."""
    p = os.path.join(work, "upkeep.mkv")
    if os.path.exists(p):
        return p
    env = media_env()
    srt, chap = os.path.join(work, "u.srt"), os.path.join(work, "u_chap.txt")
    with open(srt, "w", encoding="utf-8") as fh:
        fh.write("".join(f"{i}\n00:00:{i * 2:02d},000 --> 00:00:{i * 2 + 1:02d},500\nTitulek {i} – žluťoučký kůň\n\n" for i in range(1, 25)))
    with open(chap, "w", encoding="utf-8") as fh:
        fh.write("CHAPTER01=00:00:00.000\nCHAPTER01NAME=One\nCHAPTER02=00:00:20.000\nCHAPTER02NAME=Two\n")
    t = [os.path.join(work, x) for x in ("u_v.mkv", "u_a.thd", "u_b.flac", "u_c.ac3")]
    ff = [media_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i"]
    subprocess.run(ff + ["testsrc=size=320x180:rate=24:d=60", "-c:v", "libx265", "-x265-params", "log-level=none", "-preset", "ultrafast", t[0]], check=True, env=env)
    subprocess.run(ff + ["anoisesrc=d=60:a=0.1:seed=3:r=48000", "-ac", "2", "-c:a", "truehd", "-strict", "-2", t[1]], check=True, env=env)
    subprocess.run(ff + ["sine=f=440:d=60:r=48000", "-ac", "2", t[2]], check=True, env=env)
    subprocess.run(ff + ["sine=f=880:d=60:r=48000", "-ac", "2", "-c:a", "ac3", "-b:a", "192k", t[3]], check=True, env=env)
    subprocess.run(["mkvmerge", "-q", "-o", p, "--chapters", chap, t[0], "--language", "0:eng", t[1], "--language", "0:cze", "--track-name", "0:Dabing Praha", t[2], "--language", "0:eng", "--track-name",
                    "0:Director's commentary", "--commentary-flag", "0:1", t[3], "--language", "0:cze", srt, "--language", "0:cze", srt], check=True)
    for x in t + [srt, chap]:
        os.remove(x)
    return p


def main():
    a = args(__doc__)
    c, ctx, F = Checker("t30_upkeep"), Ctx(), finish.Finish
    w = os.path.join(a.work, "t30")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    clean_d, subs_d, film = ensure_clean_media(a.work), ensure_subs_media(a.work), make(a.work)
    copy = os.path.join(w, "_up_tmp_00000000.part")

    # --- A
    f = look.look(ctx, film)
    c.check("A1 languages without AC-3", [(t["lang"], t["codec"]) for t in f["ac3"]["tracks"]] == [("eng", "truehd"), ("cze", "flac")], f.get("ac3"))
    c.check("A2 the labelled commentary", [(t["idx"], t["role"]) for t in f["roles"]["tracks"]] == [(3, "commentary")], f.get("roles"))
    c.check("A3 subtitles stored twice", f["subs"] == {"ass": [], "empty": [], "twice": ["cze"]}, f.get("subs"))
    j = look.look(ctx, os.path.join(clean_d, "junk.mkv"))
    c.check("A4 junk in the header", j["clean"]["title"] and j["clean"]["tags"] >= 2 and j["clean"]["attachments"] == 2, j.get("clean"))
    st = look.style(j["tracks"], plan.Conventions())
    c.check("A5 order and names by the conventions", st and st["order"] and st["names"] == 4 and st["defaults"] == 7, st)
    c.check("A6 a clean film has nothing", not {k for k in look.look(ctx, os.path.join(clean_d, "clean.mkv")) if k != "tracks"})
    c.check("A7 empty subtitles and ASS", look.look(ctx, os.path.join(subs_d, "empty.mkv"))["subs"]["empty"] == ["cze", "eng"] and len(look.look(ctx, os.path.join(subs_d, "ass.mkv"))["subs"]["ass"]) == 4)

    # --- B
    def run(src, opt, drop=()):
        before = sha(src)
        if os.path.exists(copy):
            os.remove(copy)
        if drop:
            upkeep.drop_audio(ctx, src, copy, drop)
        r = upkeep.run(ctx, src, copy, opt, dropped=drop, started=bool(drop))
        return r, look.look(ctx, copy), sha(src) == before
    r, now, same = run(film, F(fallback="ac3_640"))
    a_now = probe_tracks(ctx, copy)["audio"]
    c.check("B1 AC-3 for both languages, right behind its source", r.changed and not r.problem and same and "ac3" not in now and [(t["lang_raw"], t["codec"]) for t in a_now] ==
            [("eng", "truehd"), ("eng", "ac3"), ("cze", "flac"), ("cze", "ac3"), ("eng", "ac3")], (r.to_dict(), [t["codec"] for t in a_now]))
    c.check("B2 the originals are the same to the bit", packets(copy, 1) == packets(film, 1) and packets(copy, 3) == packets(film, 2) and packets(copy, 0) and len(probe_tracks(ctx, copy)["subs"]) == 2)
    r, now, same = run(film, F(), drop=[3])
    c.check("B3 the commentary is gone, the rest stays", r.changed and not r.problem and same and "roles" not in now and len(now["tracks"]["audio"]) == 2, r.to_dict())
    r, now, same = run(film, F(ass=True, empty=True, dedup=True))
    c.check("B4 the second subtitles are gone", r.changed and not r.problem and same and "subs" not in now and len(now["tracks"]["subs"]) == 1, r.to_dict())
    for name, src, opt, key in (("B5 ASS → SRT", os.path.join(subs_d, "ass.mkv"), F(ass=True, empty=True, dedup=True), "subs"), ("B6 empty subtitles", os.path.join(subs_d, "empty.mkv"), F(empty=True), "subs"),
                                ("B7 duplicates of every kind", os.path.join(subs_d, "dups.mkv"), F(ass=True, empty=True, dedup=True), "subs"), ("B8 junk", os.path.join(clean_d, "junk.mkv"), F(clean=True), "clean"),
                                ("B9 a cover stored as video", os.path.join(clean_d, "picture.mkv"), F(clean=True), "clean")):
        r, now, same = run(src, opt)
        c.check(name, r.changed and not r.problem and same and key not in now, (r.to_dict(), now.get(key)))
    r, now, same = run(os.path.join(subs_d, "pgs.mkv"), F(forced="cze"))
    c.check("B10 forced captions taken out of PGS", r.changed and not r.problem and same and any(s["forced"] and s["lang"] == "cze" and s["codec"] == "hdmv_pgs_subtitle" for s in now["tracks"]["subs"]), r.to_dict())
    r, now, same = run(os.path.join(clean_d, "junk.mkv"), F(fallback="ac3_640", ass=True, empty=True, dedup=True, clean=True, style=True, order=["orig", "cze"], names="distinct", clear_default=True), drop=[2])
    c.check("B11 everything at once", r.changed and not r.problem and same and not {k for k in now if k != "tracks"} and look.style(now["tracks"], plan.Conventions()) is None, (r.to_dict(), now))
    r, now, same = run(os.path.join(clean_d, "clean.mkv"), F(fallback="ac3_640", empty=True, dedup=True))
    c.check("B12 nothing to do is said", not r.changed and not r.problem and same, r.to_dict())
    r, now, same = run(film, F(fallback="eac3_480"))
    c.check("B13 E-AC-3 instead of AC-3", r.changed and not r.problem and [t["codec"] for t in now["tracks"]["audio"]].count("eac3") == 2, r.to_dict())
    try:
        upkeep.drop_audio(ctx, film, copy, [1, 2, 3])
        c.check("B14 the last sound is never removed", False)
    except MuxError as e:
        c.check("B14 the last sound is never removed", e.code == "track_map")

    # --- C
    def damaged(name, cmd, expect=True, **kw):
        out = os.path.join(w, "damaged.mkv")
        if os.path.exists(out):
            os.remove(out)
        subprocess.run(cmd + [out] if cmd[0] == "ffmpeg" else ["mkvmerge", "-q", "-o", out] + cmd, check=True)
        why = upkeep.compare(ctx, film, out, **kw)
        c.check(f"C {name}: {'noticed' if expect else 'accepted'}", bool(why) is expect, why)
    damaged("a plain copy", [film], False)
    damaged("a lost audio track", ["--audio-tracks", "!2", film])
    damaged("the same, but it was meant to go", ["--audio-tracks", "!2", film], False, gone=[2])
    damaged("a lost subtitle track", ["--subtitle-tracks", "!4", film])
    damaged("the same, announced", ["--subtitle-tracks", "!4", film], False, lost_subs=1)
    damaged("a track moved by 20 ms", ["--sync", "2:20", film])
    damaged("TrueHD moved by 20 ms", ["--sync", "1:20", film])
    damaged("the end is missing", ["ffmpeg", "-v", "error", "-y", "-i", film, "-map", "0", "-c", "copy", "-t", "50"])
    damaged("lost chapters", ["--no-chapters", film])
    damaged("a lost name of a track", ["--track-name", "2:", film])
    damaged("the same, names may change", ["--track-name", "2:", film], False, names=True)
    damaged("another language", ["--language", "2:slo", film])
    damaged("a lost picture", ["--no-video", film])
    raw = bytearray(open(film, "rb").read())
    raw[len(raw) // 2] ^= 0xFF
    bad = os.path.join(w, "flipped.mkv")
    with open(bad, "wb") as fh:
        fh.write(raw)
    try:
        why = upkeep.compare(ctx, film, bad)
    except (MuxError, RuntimeError) as e:
        why = str(e)
    c.check("C one flipped byte: noticed", bool(why), why)

    # --- D
    junk = os.path.join(w, "junk.mkv")
    shutil.copy(os.path.join(clean_d, "junk.mkv"), junk)
    ino, pk = os.stat(junk).st_ino, [packets(junk, i) for i in range(5)]
    c.check("D1 cleaning needs the header only, another order does not", upkeep.header_only(["clean"], look.look(ctx, junk)) and not upkeep.header_only(["clean", "style"], {"style": {"order": True}}) and
            not upkeep.header_only(["clean", "ac3"], {}) and not upkeep.header_only(["clean"], look.look(ctx, os.path.join(clean_d, "picture.mkv"))))
    r = upkeep.run(ctx, junk, junk, F(clean=True))
    c.check("D2 cleaned in place without writing the film anew", r.changed and not r.problem and os.stat(junk).st_ino == ino and [packets(junk, i) for i in range(5)] == pk and "clean" not in look.look(ctx, junk), r.to_dict())
    shutil.copy(film, junk)
    ino, was = os.stat(junk).st_ino, [t["lang_raw"] for t in probe_tracks(ctx, junk)["audio"]]
    r = upkeep.run(ctx, junk, junk, F(order=[was[1], was[0]], clear_default=True))
    c.check("D4 another order of the tracks is never written straight into the film", os.stat(junk).st_ino == ino and [t["lang_raw"] for t in probe_tracks(ctx, junk)["audio"]] == was and not r.problem, r.to_dict())
    c.check("D5 a cover stored as video that the list does not know yet: not the header only", upkeep.header_only(["clean"], {}) and
            not upkeep.header_only(["clean"], {}, mkvmerge_info(ctx, os.path.join(clean_d, "picture.mkv"))) and upkeep.header_only(["clean"], {}, mkvmerge_info(ctx, junk)))
    c.check("D3 no unfinished files", [x for x in os.listdir(w) if x.endswith(".part") and x != os.path.basename(copy)] == [])

    # --- E
    good, dub = probe_tracks(ctx, film), probe_tracks(ctx, os.path.join(clean_d, "junk.mkv"))
    p = plan.build(good, dub, plan.Conventions(order=["orig", "cze", "slo"]), plan.Wanted(dub_audio=["cze"], dub_subs=["cze"]))
    inc = [(e["src"], e["t"]["lang_raw"], e["kind"]) for e in p if e["include"]]
    c.check("E1 the good film stays, the dub gives its language, no commentary", (0, "eng", "audio") in inc and (1, "cze", "audio") in inc and not any(s == 1 and lang != "cze" for s, lang, _ in inc) and
            not any(e["comment"] and e["include"] for e in p), inc)
    pairs = [("Show.S01E02.1080p.mkv", (1, 2)), ("show 1x03.mkv", (1, 3)), ("Show/Season 2/05 - Name.mkv", None)]
    c.check("E2 numbers of episodes", all(plan.episode_key(n) == k for n, k in pairs if k), [(n, plan.episode_key(n)) for n, _ in pairs])
    out, spare = plan.pair_episodes(["/a/S.S01E01.mkv", "/a/S.S01E02.mkv", "/a/S.S01E03.mkv"], ["/b/x.s01e03.cz.avi", "/b/x.s01e01.cz.avi", "/b/x.s01e07.cz.avi"])
    c.check("E3 pairs, a missing one and a spare one", [b and os.path.basename(b) for _, b in out] == ["x.s01e01.cz.avi", None, "x.s01e03.cz.avi"] and [os.path.basename(x) for x in spare] == ["x.s01e07.cz.avi"], (out, spare))
    q = [dict(e) for e in p]
    q[0]["include"], q[1]["name"], q[1]["edited"] = False, "Mine", ["name"]
    q = q[::-1]
    z = plan.follow([dict(e) for e in p], plan.sample_of(q))
    keys = lambda es, kind: [e["key"] for e in es if e["kind"] == kind]                       # noqa: E731
    c.check("E4 the choice, order and names of one episode for another", keys(z, "audio") == keys(q, "audio") and keys(z, "subs") == keys(q, "subs") and {e["key"] for e in z if e["include"]} == {e["key"] for e in q if e["include"]}
            and next(e for e in z if e["key"] == p[1]["key"])["name"] == "Mine",
            [e["key"] for e in z])
    srt, txt, said = os.path.join(w, "film.cs.srt"), os.path.join(w, "film.cs.vtt"), []
    for f in (srt, txt):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(("WEBVTT\n\n" if f == txt else "1\n") + "00:00:01,000 --> 00:00:03,000\nAhoj\n".replace(",", "." if f == txt else ","))
    with open(os.path.join(w, "two.srt"), "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:01,000 --> 00:00:03,000\nAhoj\n\n2\n00:00:05,000 --> 00:00:07,000\nNashle\n")
    chosen = [plan.external(ctx, f, n) for n, f in enumerate((srt, txt), 1)]
    with open(txt, "w", encoding="utf-8") as fh:
        fh.write("WEBVTT\n\n")
    os.remove(srt)
    shutil.copy(os.path.join(w, "two.srt"), os.path.join(w, "other.srt"))
    chosen.append(plan.external(ctx, os.path.join(w, "other.srt"), 3))
    chosen[2]["external"]["fit"] = {"status": "verified", "tempo": 1.0, "parts": [{"first": 0, "last": 6, "delay": 1.5}], "lines": 7}
    for e in chosen:
        try:
            said.append(plan.items(ctx, [*p, e], film, None, w))
        except MuxError as err:
            said.append(err.code)
    c.check("E5 a separate file that was chosen and is gone, or has nothing in it: an error, never a film without it", said == ["file_gone", "file_empty", "file_changed"], said)
    o = plan.origins([e for e in [*p, chosen[0]] if e["src"] != 1], tags.VERIFIED), plan.origins([e for e in p if e["src"] != 1], tags.VERIFIED)
    c.check("E6 the tags of a film without separate subtitles do not speak of them", o[0][1].changed and not o[1][1].changed, o)
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
