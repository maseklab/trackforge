"""t37 – a dub of another cut in the web application (0.36.0-dev.3).

A  measured by itself: single places do not fit, the whole film does; what the page gets (parts, pieces, joins, points)
B  samples along the map, also with a change that is not saved yet        C  changes by hand, measured again, impossible ones
D  the film: the same as from the core, the job in words, captions, tags  E  silence instead of the original, whole films on demand
F  another film; only single places when Settings say so"""
import hashlib
import io
import os
import shutil
import subprocess
import wave

import numpy as np

from webcheck import Checker, Server, args, ensure_parts_media


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def sound_of(path, idx):
    """md5 of the packets of one track with their times"""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:{idx}", "-c", "copy", "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
    return hashlib.md5("\n".join(x for x in r.stdout.splitlines() if not x.startswith("#")).encode()).hexdigest()


def main():
    a = args(__doc__)
    c = Checker("t37_map")
    d = ensure_parts_media(a.work)
    s = Server(a.work, "t37")
    films, src = os.path.join(s.media, "Filmy"), os.path.join(s.sources, "Stažené")

    def put(folder, name, path):
        os.makedirs(folder, exist_ok=True)
        shutil.copy(path, os.path.join(folder, name))
        return os.path.join(folder, name)
    good = put(os.path.join(films, "Film (2001)"), "Film (2001).mkv", os.path.join(d, "good.mkv"))
    dub = {n: put(src, n + ".mkv", os.path.join(d, n + ".mkv")) for n in ("cuts", "steady", "other")}
    before = {p: sha(p) for p in [good, *dub.values()]}
    act = lambda ids, what, **k: s.api("/api/dubs/action", {"ids": ids, "action": what, **k})[1]          # noqa: E731
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs"}})

        # --- A
        i = s.pair(good, dub["cuts"])[1]["id"]
        row = s.measured([i])[i]
        c.check("A1 another cut: ready by itself, the list says from how many parts", row["state"] == "ready" and row["parts"] == 5, (row["state"], row["why_code"], row["parts"], row["text"]))
        x = s.dub(i)
        m = x["sync"]["maps"][0]
        c.check("A2 … in words", "Jiný sestřih: 5 částí" in x["sync"]["text"] and "ověřeno" in x["sync"]["text"], x["sync"]["text"])
        kinds = [p["kind"] for p in m["pieces"]]
        c.check("A3 what is heard where", kinds == ["dub", "original", "dub", "dub", "original", "dub", "dub"] and abs(m["pieces"][-1]["b"] - 360) < 0.1, kinds)
        j = m["joins"]
        c.check("A4 what happens at the places", len(j) == 4 and abs(j[0]["missing"] - 24.48) < 0.1 and abs(j[1]["extra"] - 25.0) < 0.1 and abs(j[3]["step"] + 0.084) < 0.003 and j[0]["by"] == "picture"
                and not any(y["ask"] for y in j), j)
        c.check("A5 the measured places for the graph", len(m["points"]) >= 40 and all(0 <= p["p"] <= 100 and abs(p["ms"]) < 10 for p in m["points"]), len(m["points"]))

        # --- B
        def pcm(q):
            code, b, _h = s.api(f"/api/dubs/{i}/sound?{q}", raw="bytes")
            if code != 200:
                return code, None, 0
            with wave.open(io.BytesIO(b)) as w:
                return code, np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2).astype(float), w.getframerate()

        def same(y, a_, b, sr):
            u, v = y[int(a_ * sr):int(b * sr), 0], y[int(a_ * sr):int(b * sr), 1]
            return float((u * v).sum() / np.sqrt((u * u).sum() * (v * v).sum() + 1e-9))
        code, y, sr = pcm("t=76&seconds=10&mode=both&dub=1")
        at = m["joins"][0]["a"] - 76
        first, second = same(y, 0.2, at - 0.2, sr), same(y, at + 0.2, 9.8, sr)
        c.check(f"B1 a sample over a cut: first the dub, then the original ({first:.2f}, {second:.2f})", code == 200 and abs(len(y) / sr - 10) < 0.01 and second > 0.995 and first < 0.9, (code, first, second))
        rows = [[p["a"], p["b"], p["delay"]] for p in m["parts"]]
        rows[0][1] -= 2
        q = ";".join(",".join(f"{v:.4f}" for v in r) for r in rows)
        code, y, sr = pcm("t=76&seconds=10&mode=both&dub=1&map=" + q)
        c.check("B2 a change that is not saved yet is heard", code == 200 and same(y, at - 1.8, at - 0.2, sr) > 0.995, code and same(y, at - 1.8, at - 0.2, sr))
        c.check("B3 nonsense is refused", s.api(f"/api/dubs/{i}/sound?t=76&seconds=5&map=1,2;x")[1].get("detail") == "bad_numbers")

        # --- C
        rows = [{"a": p["a"], "b": p["b"], "delay": p["delay"]} for p in m["parts"]]
        bad = [dict(y) for y in rows]
        bad[1]["delay"] += 90
        over = [dict(y) for y in rows]
        over[1]["a"] = 50
        r = [s.api(f"/api/dubs/{i}", {"map": x_})[1].get("detail") for x_ in (bad, over, [], [{"a": 1}], "x")]
        c.check("C1 impossible changes are refused, with the reason", r == ["map_overlap", "map_order", "map_empty", "map_outside", "map_outside"], r)
        mine = [dict(y) for y in rows]
        mine[0]["b"] -= 0.3
        mine[1]["a"] -= 0.3
        x = s.api(f"/api/dubs/{i}", {"map": mine, "track": 1, "verify": True})[1]
        c.check("C2 a place moved by hand is measured", x["state"] == "measuring", x["state"])
        row = s.measured([i])[i]
        x = s.dub(i)
        c.check("C3 … and fits", row["state"] == "ready" and x["sync"]["manual"] and "Upraveno ručně" in x["sync"]["text"] and "potvrzuje" in x["sync"]["text"] and x["sync"]["maps"][0]["joins"][0]["by"] == "user"
                and abs(x["sync"]["maps"][0]["joins"][0]["a"] - (j[0]["a"] - 0.3)) < 0.002, x["sync"]["text"])
        wrong = [dict(y) for y in rows]
        wrong[2]["delay"] += 0.25
        s.api(f"/api/dubs/{i}", {"map": wrong, "verify": True})
        s.measured([i])
        x = s.dub(i)
        c.check("C4 a part that does not fit is pointed out", "nepotvrzuje" in x["sync"]["text"] and [p["ok"] for p in x["sync"]["maps"][0]["parts"]][2] is False, (x["sync"]["text"], x["sync"]["maps"][0]["parts"]))
        act([i], "measure")
        s.measured([i])
        c.check("C5 measured again: as it was", abs(s.dub(i)["sync"]["maps"][0]["joins"][0]["a"] - j[0]["a"]) < 0.001)

        # --- D
        r = act([i], "queue")
        s.idle()
        x = s.dub(i)
        out = os.path.join(s.media, x["out_path"])
        c.check("D1 the film is made", r["added"] == 1 and x["state"] == "done" and os.path.exists(out), (r, x["state"], s.jobs()))
        job = next(y for y in s.api("/api/done")[1]["rows"] if y["dub_id"] == i)
        said = [y["text"] for y in s.job(job["id"])["result"]["more"]]
        c.check("D2 the job in words", any("složený z 5 částí" in t and "56 s doplněno z originálu" in t and "bez ztráty kvality" in t for t in said) and any("vynucené titulky (cze" in t for t in said)
                and any("hotový film změřený na" in t for t in said), said)
        from trackforge_core import Ctx, dub as core, finish, plan
        ctx = Ctx()
        pair = core.Pair.read(ctx, good, dub["cuts"])
        st = core.measure(ctx, pair, core.pick_reference(pair.tracks_good, pair.tracks_dub), [1], [1])
        own = os.path.join(s.dir, "core.mkv")
        core.make(ctx, pair, own, plan.build(pair.tracks_good, pair.tracks_dub, plan.Conventions(order=["orig", "cze", "slo"]), plan.Wanted(dub_audio=["cze"], dub_subs=["cze"])), st, finish.Finish())
        lang = lambda p: [(t["idx"], t["lang_raw"]) for t in core.probe_tracks(ctx, p)["audio"]]          # noqa: E731
        k1, k2 = (next(n for n, v in lang(p) if v == "cze") for p in (out, own))
        c.check("D3 the dub is the same as from the core, packet by packet", sound_of(out, k1) == sound_of(own, k2), (lang(out), lang(own)))
        said = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "default=nw=1", out], capture_output=True, text=True).stdout
        c.check("D4 the tags", "AUDIO_SYNC_CHECK=verified" in said and "AUDIO_SYNC_METHOD=parts" in said, said)

        # --- E
        s.api(f"/api/dubs/{i}", {"opts": {"fill": "silence", "out_name": "Ticho"}})
        x = s.dub(i)
        c.check("E1 silence instead of the original", [p["kind"] for p in x["sync"]["maps"][0]["pieces"]].count("silence") == 2 and x["opts"]["fill"] == "silence" and x["state"] == "ready", x["opts"])
        c.check("E2 another word for it is ignored", s.api(f"/api/dubs/{i}", {"opts": {"fill": "xy"}})[1]["opts"]["fill"] == "original")
        i2 = s.pair(good, dub["steady"])[1]["id"]
        row = s.measured([i2])[i2]
        c.check("E3 an ordinary pair: nobody reads whole films", row["state"] == "ready" and row["parts"] == 0 and s.dub(i2)["sync"]["maps"] == [], row)
        act([i2], "whole")
        row = s.measured([i2])[i2]
        x = s.dub(i2)
        c.check("E4 whole films on demand: one part, the same delay", row["state"] == "ready" and row["parts"] == 1 and abs(x["sync"]["delay_ms"] + 1500) <= 1 and len(x["sync"]["maps"]) == 1, (row, x["sync"] and x["sync"]["text"]))

        # --- F
        i3 = s.pair(good, dub["other"])[1]["id"]
        row = s.measured([i3])[i3]
        c.check("F1 another film is refused, in words", row["state"] == "check" and row["why_code"] == "refused" and "nenašel" in row["text"], row)
        c.check("F2 … and cannot be forced into the queue", act([i3], "queue", confirm=True)["added"] == 0)
        s.api("/api/settings", {"values": {"compare": "quick"}})
        act([i], "measure")
        row = s.measured([i])[i]
        c.check("F3 only single places: the other cut waits", row["state"] == "check" and row["parts"] == 0, row)
        c.check("F4 the sources and the good film are untouched", all(sha(p) == h for p, h in before.items()))
        c.check("F5 nothing unfinished anywhere", not s.leftovers(), s.leftovers())
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
