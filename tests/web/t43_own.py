"""t43 – the dubs of finished films in the Library (0.36.0-dev.4, alpha).

A  the scan of headers says which films have a dub; nothing is measured by itself
B  measuring all of them: in place, moved, jumping, not certain, verified before; a server that restarts in the middle goes on
C  the repair of the library: a new file, in place, together with the other repairs in one job
D  what is not certain opens on the page of dubs: it is measured there, can be heard, and the user decides
E  Settings decide without measuring again; "leave it"; an older database"""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import time

from webcheck import Checker, Server, args, ensure_dub_media, media_env


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name:stream_tags=language", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return [tuple(x.split(",")[:2]) for x in r.stdout.split()]


def main():
    a = args(__doc__)
    c = Checker("t43_own")
    m = ensure_dub_media(a.work)
    env = media_env()
    s = Server(a.work, "t43")
    d = os.path.join(s.media, "Filmy")
    os.makedirs(d)
    src = lambda n: os.path.join(m, n + ".mkv")                                         # noqa: E731

    def mux(name, *more):
        out = os.path.join(d, name + ".mkv")
        r = subprocess.run(["mkvmerge", "-q", "-o", out, *more], capture_output=True, text=True, env=env)
        assert r.returncode in (0, 1), r.stdout
        return out
    F = {"Sedi": shutil.copy(src("d_ok"), os.path.join(d, "Sedi.mkv")), "Posunuty": mux("Posunuty", "--sync", "2:-360", src("d_ok")), "Skace": shutil.copy(src("d_jumps"), os.path.join(d, "Skace.mkv")),
         "Nejisty": shutil.copy(src("d_cut"), os.path.join(d, "Nejisty.mkv")), "Original": mux("Original", "--audio-tracks", "1", src("d_ok")),
         "Spolu": mux("Spolu", "--sync", "1:3000", "--sync", "2:2640", src("d_ok"), "-D", "--language", "1:eng", "--track-name", "1:Commentary", "--commentary-flag", "1:1", "--audio-tracks", "1", src("d_offset"))}
    tag = os.path.join(a.work, "tag43.xml")
    with open(tag, "w", encoding="utf-8") as fh:
        fh.write("<Tags><Tag><Targets/><Simple><Name>AUDIO_SYNC_CHECK</Name><String>verified</String></Simple></Tag></Tags>")
    F["Overeny"] = mux("Overeny", "--global-tags", tag, F["Posunuty"])
    film = lambda n: s.film(n + ".mkv")                                                 # noqa: E731
    one = lambda n: s.api(f"/api/library/{film(n)['id']}")[1]                           # noqa: E731

    def queue(names, **k):
        r = s.api("/api/library/queue", {"films": [film(n)["id"] for n in names], **k})[1]
        s.idle()
        return [s.job(i) for i in r["jobs"]], r
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs", "measure_slots": 1}})

        # --- A
        s.scan()
        st = s.state()["library"]
        c.check("A1 films with a dub wait, the others have none", {n: film(n)["dub"] for n in F} == {**{n: "wait" for n in F}, "Original": ""} and st["dubs"]["wait"] == 6, {n: film(n)["dub"] for n in F})
        c.check("A2 nothing was measured and nothing is to be repaired because of it", not any(film(n)["sync"] for n in F) and st["kinds"]["sync"] == 0)
        c.check("A3 the detail says so", one("Sedi")["dubs"]["state"] == "wait" and one("Original")["dubs"] is None)

        # --- B
        c.check("B1 measuring of all dubs starts", s.api("/api/library/check", {"dubs": True})[0] == 200)
        s.until(lambda q: q["check"]["done"] >= 2, every=0.05)
        v = s.state()["check"]
        c.check("B2 what is going on", v["deep"] == "sync" and v["total"] == 6, v)
        s.stop()
        half = {}
        con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))
        import json
        for name, dubs in con.execute("select name, dubs from films"):
            half[name] = (json.loads(dubs or "{}") or {}).get("at")
        con.close()
        s.start()
        s.ready()
        went = s.until(lambda q: q["check"]["running"] and q["check"]["deep"] == "sync", 30)
        s.until(lambda q: not q["check"]["running"] and q["check"]["finished"], 300)
        c.check("B3 after a restart it goes on by itself, what is measured is not measured again", bool(went) and sum(bool(x) for x in half.values()) >= 2 and all(
            one(n[:-4])["dubs"]["at"] == at for n, at in half.items() if at), half)
        states = {n: (film(n)["dub"], film(n)["sync"], film(n)["state"]) for n in F}
        c.check("B4 what was found", states == {"Sedi": ("fits", "", "ok"), "Posunuty": ("off", "todo", "fix"), "Skace": ("off", "todo", "fix"), "Nejisty": ("off", "check", "check"), "Original": ("", "", "ok"),
                                                "Spolu": ("off", "todo", "fix"), "Overeny": ("fits", "", "ok")}, states)
        x = {n: film(n)["found"]["sync"] for n in ("Posunuty", "Skace", "Nejisty")}
        c.check("B5 in numbers and words", abs(x["Posunuty"][0]["ms"] - 360) <= 10 and x["Posunuty"][0]["status"] == "moved" and "dřív" in x["Posunuty"][0]["text"] and "na 2 místech" in x["Skace"][0]["text"] and not x["Nejisty"][0]["sure"], x)
        c.check("B6 a dub verified by TrackForge is not measured", one("Overeny")["dubs"]["tag"] == "verified" and one("Overeny")["dubs"]["tracks"] == [])
        st = s.state()["library"]
        c.check("B7 counts and the filter", st["dubs"] == {"wait": 0, "fits": 2, "off": 4, "unknown": 0} and st["kinds"]["sync"] == 4 and {f["name"] for f in s.films(state="fix", find="sync")} == {"Posunuty.mkv", "Skace.mkv", "Spolu.mkv"}, (st["dubs"], st["kinds"]["sync"]))
        s.api("/api/library/check", {"films": [film("Overeny")["id"]], "dubs": True})
        s.until(lambda q: not q["check"]["running"])
        c.check("B8 a chosen film is measured whatever its tags say", film("Overeny")["sync"] == "todo", film("Overeny")["sync"])
        at = one("Sedi")["dubs"]["at"]
        s.scan(again=True)
        c.check("B9 another scan of the headers keeps the measurement", one("Sedi")["dubs"]["at"] == at and film("Posunuty")["sync"] == "todo")

        # --- C
        h = sha(F["Posunuty"])
        (j,), _ = queue(["Posunuty"], in_place=False)
        out = os.path.join(d, "Posunuty.opraveno.mkv")
        c.check("C1 a new file, the film is untouched", j["outcome"] == "fixed" and j["fixes"] == ["sync"] and os.path.exists(out) and sha(F["Posunuty"]) == h, j)
        c.check("C2 what was done", len(j["result"]["more"]) == 1 and "360" in j["result"]["more"][0]["text"].replace("359", "360").replace("361", "360"), j["result"]["more"])
        s.scan()
        c.check("C3 the new film is known, its tags say that it was verified", film("Posunuty.opraveno")["dub"] == "wait" and film("Posunuty")["state"] == "done", (film("Posunuty.opraveno")["dub"], film("Posunuty")["state"]))
        (j,), _ = queue(["Skace"], in_place=True)
        x = one("Skace")
        c.check("C4 in place: verified, no measuring needed", j["outcome"] == "fixed" and x["dub"] == "fits" and x["sync"] == "" and x["dubs"]["tag"] == "verified" and x["state"] == "done" and audio(F["Skace"]) == [("ac3", "eng"), ("eac3", "cze")], (j["outcome"], j["reason"], x["dub"], x["sync"], audio(F["Skace"])))
        kinds = {k for k in ("sync", "gap", "roles") if film("Spolu")[k] == "todo"}
        (j,), _ = queue(["Spolu"], in_place=True)
        x = one("Spolu")
        c.check(f"C5 together with the others ({', '.join(sorted(kinds))})", kinds == {"sync", "gap", "roles"} and j["outcome"] == "fixed" and set(j["fixes"]) == kinds and audio(F["Spolu"]) == [("ac3", "eng"), ("ac3", "cze")]
                and not any(x[k] for k in kinds), (kinds, j["outcome"], j["reason"], j["detail"], audio(F["Spolu"]), {k: x[k] for k in kinds}))
        s.api("/api/library/check", {"films": [film("Spolu")["id"], film("Skace")["id"]], "dubs": True})
        s.until(lambda q: not q["check"]["running"])
        c.check("C6 measured again: both are in place", film("Spolu")["dub"] == film("Skace")["dub"] == "fits" and max(t["ms"] for n in ("Spolu", "Skace") for t in one(n)["dubs"]["tracks"]) <= 25, [one(n)["dubs"]["tracks"] for n in ("Spolu", "Skace")])
        _, r = queue(["Nejisty"], in_place=True)
        c.check("C7 what is not certain does not go into the queue", r["added"] == 0 and r["skipped"] == {"listen": 1}, r)

        # --- D
        code, r, _ = s.api(f"/api/library/{film('Nejisty')['id']}/dub", {})
        i = r["id"]
        row = s.measured([i])[i]
        x = s.dub(i)
        c.check("D1 it opens on the page of dubs and is measured there", code == 200 and row["own"] and row["state"] == "check" and row["why_code"] == "unsure" and [e["src"] for e in x["plan"] if e["kind"] == "audio"] == [0, 1], (code, row, [(e["src"], e["kind"]) for e in x["plan"]]))
        maps = x["sync"]["maps"]
        c.check("D2 the map shows the place to be heard", len(maps) == 1 and len(maps[0]["parts"]) == 2 and any(j["ask"] for j in maps[0]["joins"]), maps and maps[0]["joins"])
        c.check("D3 opened twice is the same one", s.api(f"/api/library/{film('Nejisty')['id']}/dub", {})[1]["id"] == i)
        at = maps[0]["joins"][0]["a"]
        code, body, hd = s.api(f"/api/dubs/{i}/sound?t={at - 4:.1f}", raw="bytes")
        c.check("D4 the place can be heard", code == 200 and len(body) > 1000, (code, hd.get("Content-Type"), body[:120]))
        s.api("/api/dubs/action", {"ids": [i], "action": "queue", "confirm": True})
        s.idle()
        row = next(f for f in s.api("/api/dubs")[1]["films"] if f["id"] == i)
        made = os.path.join(d, "Nejisty.dabing.mkv")
        c.check("D5 after the decision the film is made", row["state"] == "done" and os.path.exists(made) and len(audio(made)) == 2, (row["state"], row["job"], os.listdir(d)))
        end = time.time() + 30
        while time.time() < end and not [f for f in s.films(q="dabing") if f["dub"] == "fits"]:
            time.sleep(0.3)
        c.check("D6 … and belongs to the library with a known dub", [f["dub"] for f in s.films(q="dabing")] == ["fits"], s.films(q="dabing"))

        # --- E
        s.api("/api/settings", {"values": {"sync_limit_ms": 400}})
        c.check("E1 a higher limit: nothing is off but the cut", film("Overeny")["sync"] == "" and film("Overeny")["dub"] == "fits" and film("Nejisty")["dub"] == "off", (film("Overeny")["dub"], film("Nejisty")["dub"]))
        s.api("/api/settings", {"values": {"sync_limit_ms": 120}})
        c.check("E2 … and back, without measuring", film("Overeny")["sync"] == "todo" and film("Overeny")["state"] == "fix")
        s.api("/api/settings", {"values": {"watch": ["gap"]}})
        c.check("E3 not watched: seen, but not to be repaired", film("Overeny")["sync"] == "todo" and film("Overeny")["state"] == "ok" and film("Nejisty")["state"] == "ok")
        s.api("/api/settings", {"values": {"watch": ["gap", "sync"]}})
        n = s.api("/api/library/leave", {"films": [film("Overeny")["id"]], "kind": "sync"})[1]["changed"]
        x = film("Overeny")
        c.check("E4 left as it is, with the reason", n == 1 and x["sync"] == "kept" and x["state"] == "kept" and "nechat" in " ".join(x["reason"]), x)
        s.stop()
        con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))
        con.execute("drop index if exists ix_films_dub")
        for k in ("sync", "dub", "dubs"):
            con.execute(f"alter table films drop column {k}")
        con.execute("insert or replace into settings (key, value) values ('watch', '[\"gap\", \"dts\"]')")
        con.execute("delete from settings where key = 'watch_known'")
        con.commit()
        con.close()
        s.start()
        s.ready()
        s.until(lambda q: q["library"]["dubs"]["wait"] > 0, 30)
        st = s.state()
        c.check("E5 a database of an older version: its films wait, the new finding is watched", st["library"]["dubs"]["wait"] == 8 and st["settings"]["watch"] == ["sync", "gap", "dts"] and film("Sedi")["dub"] == "wait", (st["library"]["dubs"], st["settings"]["watch"]))
        c.check("E6 nothing is left behind", not s.leftovers(), s.leftovers())
        time.sleep(0.2)
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
