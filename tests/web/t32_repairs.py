"""t32 – the other repairs of the library in the web application (0.36.0-dev.2).

A  the scan finds every kind; what is watched decides what is "to fix"; counts and filters
B  repairs: a new file, in place, several kinds in one job; the film is read again and the finding is gone
C  removing commentaries: the found ones, only chosen ones, a film that changed meanwhile
D  only the header: the same file, not written anew
E  late sound and a spare DTS core together with the others (with the sample of DTS-HD)
F  listening on demand finds what no label says
G  a finding the repair cannot remove is not offered again; an older database learns the new findings and keeps decisions"""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys

from webcheck import Checker, Server, args, ensure_clean_media, ensure_dts_media, ensure_gap_media, ensure_roles_media, ensure_subs_media

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
from t30_upkeep import make  # noqa: E402

KINDS = ("gap", "dts", "ac3", "roles", "subs", "clean", "style")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name:stream_tags=language", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return [tuple(x.split(",")[:2]) for x in r.stdout.split()]


def picture(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-c", "copy", "-f", "md5", "-"], capture_output=True, text=True, check=True).stdout


def main():
    a = args(__doc__)
    c = Checker("t32_repairs")
    clean_d, subs_d, roles_d, gap_d, film = ensure_clean_media(a.work), ensure_subs_media(a.work), ensure_roles_media(a.work), ensure_gap_media(a.work), make(a.work)
    s = Server(a.work, "t32")
    d = os.path.join(s.media, "Filmy")
    os.makedirs(d)
    put = lambda n, p: shutil.copy(p, os.path.join(d, n + ".mkv"))                      # noqa: E731
    F = {n: put(n, p) for n, p in (("Lossless", film), ("Lossless2", film), ("Junk", os.path.join(clean_d, "junk.mkv")), ("Junk2", os.path.join(clean_d, "junk.mkv")), ("Cover", os.path.join(clean_d, "picture.mkv")),
                                   ("Subs", os.path.join(subs_d, "dups.mkv")), ("Pgs", os.path.join(subs_d, "pgs_none.mkv")), ("Late", os.path.join(gap_d, "library.mkv")), ("Clean", os.path.join(clean_d, "clean.mkv")))}
    open_ = lambda n: {k for k in KINDS if s.film(n + ".mkv")[k] in ("todo", "check")}      # noqa: E731

    def do(names, wait=True, **k):
        r = s.api("/api/library/queue", {"films": [s.film(n + ".mkv")["id"] for n in names], **k})[1]
        if wait:
            s.idle()
        return [s.job(i) for i in r["jobs"]], r
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs"}})
        s.scan()

        # --- A
        got = {n: open_(n) for n in F}
        c.check("A1 findings of every film", got["Lossless"] >= {"ac3", "roles", "subs"} and got["Junk"] >= {"roles", "clean", "style"} and "clean" in got["Cover"] and "subs" in got["Subs"] and "gap" in got["Late"] and not got["Clean"], got)
        kinds = s.state()["library"]["kinds"]
        c.check("A2 counts of the kinds", kinds["ac3"] >= 2 and kinds["gap"] == 1 and kinds["roles"] >= 4 and kinds["clean"] >= 3 and kinds["dts"] == 0, kinds)
        c.check("A3 only what is watched is to be fixed", s.film("Cover")["state"] == "ok" and s.film("Junk.mkv")["state"] == "fix", (s.film("Cover")["state"], s.film("Junk.mkv")["state"]))
        c.check("A4 the filter shows it all the same", {f["name"] for f in s.films(state="all", find="clean")} >= {"Cover.mkv", "Junk.mkv"} and not s.films(state="fix", find="gap", q="Junk"))
        s.api("/api/settings", {"values": {"watch": ["clean"]}})
        c.check("A5 another choice applies at once, without reading", s.film("Cover")["state"] == "fix" and s.film("Lossless.mkv")["state"] in ("ok", "fix") and s.film("Late")["state"] == ("fix" if "clean" in got["Late"] else "ok"), s.film("Late"))
        s.api("/api/settings", {"values": {"watch": ["gap", "dts", "ac3", "roles", "subs"], "fallback": ""}})
        c.check("A6 without a fallback in Settings nobody looks for AC-3", "ac3" not in open_("Lossless"))
        s.api("/api/settings", {"values": {"fallback": "ac3_640"}})
        c.check("A7 … and back", "ac3" in open_("Lossless"))

        # --- B
        before, pic = sha(F["Lossless"]), picture(F["Lossless"])
        (j,), _ = do(["Lossless"], in_place=False)
        out = os.path.join(d, "Lossless.opraveno.mkv")
        c.check("B1 all watched findings in one job, a new file", j["outcome"] == "fixed" and set(j["fixes"]) == {"ac3", "roles", "subs"} and audio(out) == [("truehd", "eng"), ("ac3", "eng"), ("flac", "cze"), ("ac3", "cze")], (j, os.path.exists(out) and audio(out)))
        c.check("B2 the original is untouched, the picture the same", sha(F["Lossless"]) == before and picture(out) == pic)
        texts = [x["text"] for x in j["result"]["more"]]
        c.check("B3 what was done in words", len(texts) == 4 and "AC-3" in " ".join(texts), texts)
        c.check("B4 the film counts as repaired", s.film("Lossless.mkv")["state"] == "done")
        (j,), _ = do(["Lossless2"], in_place=True, fixes=["ac3"])
        c.check("B5 in place, only the chosen kind", j["outcome"] == "fixed" and j["fixes"] == ["ac3"] and len(audio(F["Lossless2"])) == 5 and open_("Lossless2") >= {"roles", "subs"} and "ac3" not in open_("Lossless2") and picture(F["Lossless2"]) == pic,
                (j, open_("Lossless2")))
        c.check("B6 it is still to be repaired", s.film("Lossless2")["state"] == "fix")
        (j,), _ = do(["Subs"], in_place=True)
        c.check("B7 subtitles", j["outcome"] == "fixed" and "subs" not in open_("Subs"), (j, open_("Subs")))

        # --- C
        x = s.api(f"/api/library/{s.film('Lossless2')['id']}")[1]
        c.check("C1 the detail knows the tracks", len(x["tracks"]["audio"]) == 5 and len(x["tracks"]["subs"]) == 2 and [t["role"] for t in x["found"]["roles"]] == ["commentary"], x["tracks"])
        com = x["found"]["roles"][0]["idx"]
        (j,), _ = do(["Lossless2"], in_place=True, fixes=["roles"], drop=[com, x["tracks"]["audio"][1]["idx"]])
        c.check("C2 the chosen tracks go", j["outcome"] == "fixed" and audio(F["Lossless2"]) == [("truehd", "eng"), ("flac", "cze"), ("ac3", "cze")], (j, audio(F["Lossless2"])))
        i = s.film("Junk2")["id"]
        s.api("/api/settings", {"values": {"intake": False}})
        (j,), _ = do(["Junk2"], wait=False, in_place=True, fixes=["roles"])
        with open(F["Junk2"], "ab") as fh:
            fh.write(b"\x00" * 10)
        h = sha(F["Junk2"])
        s.api("/api/settings", {"values": {"intake": True}})
        s.idle()
        j = s.job(j["id"])
        c.check("C3 a film that changed since it was read: no track is removed by an old number", j["status"] == "ERROR" and "změnil" in j["reason"] and sha(F["Junk2"]) == h, j)
        s.api("/api/library/check", {"films": [i]})
        s.until(lambda q: not q["check"]["running"])
        s.api("/api/jobs/action", {"ids": [j["id"]], "action": "requeue"})
        s.idle()
        c.check("C4 after reading it again it works", s.job(j["id"])["outcome"] == "fixed" and "roles" not in open_("Junk2"), s.job(j["id"]))

        # --- D
        ino, pk = os.stat(F["Junk"]).st_ino, audio(F["Junk"])
        (j,), _ = do(["Junk"], in_place=True, fixes=["clean"])
        c.check("D1 the header is cleaned in the film itself", j["outcome"] == "fixed" and os.stat(F["Junk"]).st_ino == ino and "clean" not in open_("Junk") and audio(F["Junk"]) == pk, (j, open_("Junk")))
        (j,), _ = do(["Junk"], in_place=True, fixes=["style"])
        c.check("D2 another order is written into a new copy that takes its place", j["outcome"] == "fixed" and os.stat(F["Junk"]).st_ino != ino and "style" not in open_("Junk"), (j, open_("Junk")))
        h = sha(F["Cover"])
        (j,), _ = do(["Cover"], in_place=False, fixes=["clean"])
        c.check("D3 a cover stored as video, a new file", j["outcome"] == "fixed" and sha(F["Cover"]) == h and os.path.exists(os.path.join(d, "Cover.opraveno.mkv")), j)

        # --- E
        kinds = sorted(open_("Late"))
        (j,), _ = do(["Late"], in_place=True, fixes=list(KINDS))
        c.check(f"E1 late sound together with the others ({', '.join(kinds)})", j["outcome"] == "fixed" and "gap" in j["fixes"] and not open_("Late") & {"gap", "ac3", "subs", "clean", "style"}, (j, open_("Late"), s.film("Late")["reason"]))
        if a.dts_sample:
            dts = ensure_dts_media(a.work, a.dts_sample)
            src = os.path.join(dts, "pair_h264.mkv")
            mixed = os.path.join(d, "Dts.mkv")
            subprocess.run(["mkvmerge", "-q", "-o", mixed, src, "--language", "0:cze", "--track-name", "0:Commentary", "--commentary-flag", "0:1", "-D", "-S", "--no-chapters", os.path.join(gap_d, "library.mkv")], check=False)
            s.scan()
            was, n = open_("Dts"), len(audio(mixed))
            pic2 = picture(mixed)
            (j,), _ = do(["Dts"], in_place=True, fixes=["dts", "ac3", "roles", "subs", "clean"])
            c.check(f"E2 a spare core and the others ({', '.join(sorted(was))}; {n} → {len(audio(mixed))} tracks)", "dts" in was and j["outcome"] == "fixed" and "dts" not in open_("Dts") and "ac3" not in open_("Dts") and picture(mixed) == pic2, (j, open_("Dts"), audio(mixed)))
        else:
            c.skip("E2 a spare core together with the others", "--dts-sample")

        # --- F
        roles = put("Roles", os.path.join(roles_d, "roles.mkv"))
        plain = os.path.join(d, "Unlabelled.mkv")
        n = len(audio(roles))
        cmd = ["mkvmerge", "-q", "-o", plain, "-A", "-S", "-M", "--no-chapters", os.path.join(clean_d, "clean.mkv")]        # a film has a picture
        for i in range(n):
            cmd += ["--track-name", f"{i}:", "--commentary-flag", f"{i}:0", "--visual-impaired-flag", f"{i}:0"]
        subprocess.run(cmd + ["-S", roles], check=False)
        s.scan()
        c.check("F1 without labels nothing is known", "roles" not in open_("Unlabelled"), s.film("Unlabelled")["found"]["roles"])
        code = s.api("/api/library/check", {"films": [s.film("Unlabelled")["id"]], "listen": True})[0]
        s.until(lambda q: not q["check"]["running"], 300)
        x = s.film("Unlabelled")
        c.check("F2 listening finds commentaries and audio description", code == 200 and x["heard"] and {t["role"] for t in x["found"]["roles"]} == {"commentary", "ad"} and x["state"] == "fix", x["found"]["roles"])
        s.scan(again=True)
        c.check("F3 what was heard stays after another scan", "roles" in open_("Unlabelled"))
        (j,), _ = do(["Unlabelled"], in_place=True, fixes=["roles"])
        c.check("F4 they are removed", j["outcome"] == "fixed" and len(audio(plain)) == n - len(x["found"]["roles"]) and "roles" not in open_("Unlabelled"), (j, len(audio(plain))))

        # --- G
        twin = os.path.join(d, "Twin.mkv")                 # two subtitles with the same number of captions, but another text
        srts = []
        for k in "ab":
            p = os.path.join(a.work, f"twin_{k}.srt")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("".join(f"{i}\n00:00:0{i},000 --> 00:00:0{i},900\n{k * 3} {i}\n\n" for i in range(1, 9)))
            srts += ["--language", "0:cze", p]
        subprocess.run(["mkvmerge", "-q", "-o", twin, "-S", os.path.join(clean_d, "clean.mkv")] + srts, check=True)
        s.scan()
        was = open_("Twin")
        (j,), _ = do(["Twin"], in_place=True, fixes=["subs"])
        x = s.film("Twin")
        c.check("G1 subtitles that only look the same stay and are not offered again", "subs" in was and j["outcome"] == "nothing" and x["subs"] == "kept" and x["state"] != "fix" and x["reason"], (j["outcome"], x))
        put("Later", os.path.join(gap_d, "library.mkv"))
        s.scan()
        i = s.film("Later")["id"]
        s.stop()
        con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))      # as the first version left it: the check refused the repair
        con.execute("UPDATE films SET rev=1, gap='kept', reason='gap:check_packets', state='kept', look=NULL, heard=NULL, ac3=NULL, roles=NULL, subs=NULL, clean=NULL, style=NULL WHERE id=?", (i,))
        # the tables as well: 0.36.0-dev.1 did not know these columns and had no dubs
        con.execute("DROP INDEX ix_jobs_dub_id")
        for t, cols in {"films": ("ac3", "roles", "subs", "clean", "style", "look", "heard"), "jobs": ("drop", "kind", "dub_id")}.items():
            for col in cols:
                con.execute(f'ALTER TABLE {t} DROP COLUMN "{col}"')
        for t in ("dubs", "dub_groups"):
            con.execute(f"DROP TABLE {t}")
        con.commit()
        con.close()
        s.start()
        s.ready()
        old = s.api("/api/done")[1]["rows"]
        c.check("G2a the data of the first version are taken over", len(old) >= 5 and all(s.api(f"/api/jobs/{j['id']}")[0] == 200 for j in old) and s.api("/api/dubs")[1]["films"] == [], old[:1])
        s.api("/api/settings", {"values": {"watch": ["gap"]}})
        x = s.film("Later")
        c.check("G2 a film of an older version is shown as it was", x["state"] == "kept" and x["reason"], x)
        s.scan()
        x = s.api(f"/api/library/{i}")[1]
        c.check("G3 it is read once more by itself, the decision stays", x["gap"] == "kept" and x["state"] == "kept" and x["reason"] and x["tracks"]["audio"], x)
        c.check("I1 nothing unfinished anywhere", not s.leftovers(), s.leftovers())
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
