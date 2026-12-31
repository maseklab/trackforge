"""t27 – what the web application makes is the same as what the command line makes (0.36.0-dev.1).

A  finding: the same films as the scans of the command line, the same space to be freed
B  repairs into new files: every result has the same tracks and packets as from the command line, the films are untouched
C  replacing the films: the same content under the original name
D  shifted cores: nothing is written without a decision; removed after it, or left
E  a film with both findings and a DTS-HD that begins late: one job, one result
The films with DTS need a sample (--dts-sample, see tests/synthetic/make_dts_media.py)."""
import glob
import hashlib
import json
import os
import shutil
import subprocess

from t26_queue import sha
from tfcheck import cli
from webcheck import Checker, Server, args, ensure_dts_media, ensure_gap_media

GAP = ("library.mkv", "library_lost.mkv", "library_dts.mkv", "library_hevc.mkv", "library_other.mkv", "good.mkv")


def content(path):
    """What a player gets: tracks with their labels, chapters, attachments and every packet with its time."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_packets", "-show_data_hash", "md5", "-show_entries", "packet=stream_index,pts_time,dts_time,size,flags,data_hash", "-of", "csv", path],
                       capture_output=True, text=True)
    j = json.loads(subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True).stdout)
    drop = ("uid", "muxing_application", "writing_application", "date_utc", "date_local", "segment_uid", "tag__statistics_writing_date_utc", "tag__statistics_writing_app")
    tracks = [{**{k: v for k, v in t["properties"].items() if k not in drop}, "codec": t["codec"]} for t in j["tracks"]]
    return hashlib.md5(json.dumps([tracks, j.get("chapters"), [a["file_name"] for a in j.get("attachments", [])]], sort_keys=True).encode()).hexdigest(), hashlib.md5(r.stdout.encode()).hexdigest(), len(r.stdout)


def main():
    a = args(__doc__)
    c = Checker("t27_results")
    src = [os.path.join(ensure_gap_media(a.work), x) for x in GAP]
    dts = bool(a.dts_sample and os.path.exists(a.dts_sample))
    s = Server(a.work, "t27")
    if dts:
        d = ensure_dts_media(a.work, a.dts_sample)
        src += [p for p in sorted(glob.glob(os.path.join(d, "*.mkv"))) if not os.path.basename(p).startswith("v_")]
        late = os.path.join(s.dir, "late.mkv")
        subprocess.run(["mkvmerge", "-q", "-o", late, "--sync", "1:8000", "--sync", "2:8000", os.path.join(d, "pair_h264.mkv")], check=True)
        src.append(late)
    else:
        c.skip("films with DTS", "no sample (--dts-sample)")
    web, over, line = os.path.join(s.media, "New"), os.path.join(s.media, "Over"), os.path.join(s.dir, "cli")
    for folder in (web, over, line):
        os.makedirs(folder)
        for p in src:
            shutil.copy(p, folder)
    names = [os.path.basename(p) for p in src]
    before = {n: sha(os.path.join(web, n)) for n in names}
    try:
        # the command line first: both scans, then both repairs one after the other
        scan_d, scan_g = cli("dts", "scan", line)[1], cli("gap", "scan", line)[1]
        merged = {os.path.basename(x["path"]): x for x in cli("dts", "merge", line, "--suffix", ".d")[1]["results"]}
        accepted = {os.path.basename(x["path"]): x for x in cli("dts", "merge", line, "--suffix", ".a", "--accept-shifted")[1]["results"]} if dts else {}
        want = {}
        for n in names:
            stem, res = os.path.join(line, n[:-4]), None
            if os.path.exists(stem + ".d.mkv"):
                res = stem + ".d.mkv"
            r = cli("gap", "fix", res or stem + ".mkv", "--suffix", ".g")[1]["results"]
            out = (res or stem + ".mkv")[:-4] + ".g.mkv"
            want[n] = out if r and r[0]["status"] == "fixed" else res
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"watch": ["gap", "dts"]}})          # the others are in t32
        s.scan()
        films = {f["name"]: f for f in s.films(folder="New")}

        # --- A
        found_d = {os.path.basename(x["path"]) for x in scan_d["files"] if x["pairs"]}
        found_g = {os.path.basename(x["path"]) for x in scan_g["files"]}
        c.check("A1 the same films with a DTS core as the command line", {n for n, f in films.items() if f["found"]["pairs"]} == found_d, (sorted(found_d), sorted(n for n, f in films.items() if f["found"]["pairs"])))
        mine = {n for n, f in films.items() if [x for x in f["found"]["gaps"] if not x["settled"]] or f["found"]["lost"]}
        c.check("A2 the same films with a late start of the audio", mine <= found_g and all(want[n] is None or n not in found_g for n in found_g - mine), (sorted(mine), sorted(found_g)))
        c.check("A3 every film is in the list", set(films) == set(names))

        # --- B
        r = s.api("/api/library/queue", {"films": [f["id"] for f in films.values()], "in_place": False})[1]
        s.idle(600)
        left, jobs = {f["name"]: f for f in s.films(folder="New")}, {j["name"]: j for j in s.api("/api/done?limit=500")[1]["rows"]}
        for n in names:
            out, w = os.path.join(web, n[:-4] + ".fixed.mkv"), want[n]
            if w is None:
                c.check(f"B1 {n}: no result, as from the command line", not os.path.exists(out) and (n not in jobs or jobs[n]["outcome"] in ("waiting", "kept", "nothing")), jobs.get(n))
            else:
                x, y = (content(out) if os.path.exists(out) else None), content(w)
                c.check(f"B1 {n}: the result is the same as from the command line", x == y and jobs[n]["outcome"] == "fixed" and left[n]["state"] in ("done", "check"), (x, y, jobs.get(n)))
        c.check("B2 the films are untouched", all(sha(os.path.join(web, n)) == h for n, h in before.items()))
        if dts:
            c.check("B3 what a check refused is left alone, with the reason, and not offered again", all(left[n]["state"] == "kept" and left[n]["reason"] for n in ("core_differs.mkv", "core_extra7.mkv")),
                    [left[n] for n in ("core_differs.mkv", "core_extra7.mkv")])
        c.check("B4 no errors", not [j for j in s.jobs() if j["status"] == "ERROR"], [j for j in s.jobs() if j["status"] == "ERROR"])

        # --- C
        ids = [f["id"] for f in s.films(folder="Over") if f["state"] == "fix"]
        s.api("/api/library/queue", {"films": ids, "in_place": True})
        s.idle(600)
        bad = [n for n in names if want[n] and content(os.path.join(over, n)) != content(want[n])]
        c.check("C1 replaced films have the same content as the new files", not bad, bad)
        c.check("C2 no other file next to them", sorted(os.listdir(over)) == sorted(names), sorted(set(os.listdir(over)) - set(names)))
        st = {f["name"]: f["state"] for f in s.films(folder="Over")}
        c.check("C3 a replaced film is read again and nothing is found in it", all(st[n] == "done" for n in names if want[n]), st)
        if dts:
            f = next(f for f in s.films(folder="Over") if f["name"] == "partial.mkv")
            c.check("C5 a film where one of two cores had to stay says so", f["reason"] and jobs["partial.mkv"]["reason"], (f, jobs["partial.mkv"]))
        same = [n for n in names if not want[n] and sha(os.path.join(over, n)) != before[n]]
        c.check("C4 the others are untouched", not same, same)

        # --- D
        if dts:
            shifted = sorted(n for n, x in merged.items() if x["status"] == "waiting")
            wait = {f["name"]: f for f in s.films(folder="New", state="check")}
            c.check("D1 shifted cores wait for a decision", sorted(wait) == shifted and len(shifted) == 4, (sorted(wait), shifted))
            det = s.api(f"/api/library/{wait[shifted[0]]['id']}")[1]
            c.check("D2 the film says how much the core is off", any("ms" in x for p in det["proposals"] for x in ([p] if isinstance(p, str) else [str(p)])), det["proposals"])
            r = s.api("/api/library/queue", {"films": [wait[shifted[0]]["id"]]})[1]
            c.check("D3 without a decision it does not get into the queue", not r["jobs"] and r["skipped"] == {"confirm": 1}, r)
            r = s.api("/api/library/leave", {"films": [wait[shifted[0]]["id"]]})[1]
            f = s.api(f"/api/library/{wait[shifted[0]]['id']}")[1]
            c.check("D4 left as it is: no longer offered", r["changed"] == 1 and f["state"] == "kept" and f["reason"], f)
            r = s.api("/api/library/queue", {"films": [wait[n]["id"] for n in shifted[1:]], "confirm": True, "in_place": False})[1]
            s.idle(600)
            for n in shifted[1:]:
                x, y = content(os.path.join(web, n[:-4] + ".fixed.mkv")), content(accepted[n]["out_path"] if "out_path" in accepted[n] else os.path.join(line, n[:-4] + ".a.mkv"))
                c.check(f"D5 {n}: removed after the decision, as with --accept-shifted", x == y, (x, y))

            # --- E
            j = jobs["late.mkv"]
            det = s.job(j["id"])
            c.check("E1 both findings in one job, one result", sorted(j["fixes"]) == ["dts", "gap"] and det["result"]["dts"] and det["result"]["gap"] and
                    [x for x in os.listdir(web) if x.startswith("late")].__len__() == 2, det["result"])
        c.check("F1 nothing unfinished stays", not s.leftovers(), s.leftovers())
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
