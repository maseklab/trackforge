"""t42 – does the dub of a finished film fit it? (trackforge_core.own, 0.36.0-dev.4, alpha)

A  which track is the original and which are dubs: languages, the flag of the original, a commentary, nothing to compare with
B  a dub in place, moved, drifting, jumping, with a place nobody can know; a dub that shares nothing with the original is unknown
C  the repair: the dub is in place, without an encoding where it can be, everything else packet by packet the same; what is not
   certain is refused and nothing is written
D  several dubs, only one is off; tags of the result; the command line"""
import json
import os
import subprocess
import sys

from tfcheck import REPO, Checker, args, ensure_dub_media, ensure_measure_media, media_env

from trackforge_core import Ctx, own, texts
from trackforge_core.probe import probe_tracks


def t(idx, lang, channels=2, **more):
    return {"idx": idx, "mkv_id": idx, "lang_raw": lang, "channels": channels, "is_comm": 0, "is_ad": 0, "is_default": 0, **more}


def packets(path, rel):
    """Hashes of the packets of an audio track."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:a:{rel}", "-c", "copy", "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
    return [x.split(",")[-1].strip() for x in r.stdout.splitlines() if x and not x.startswith("#")]


def main():
    a = args(__doc__)
    c = Checker("t42_own")
    ctx, d, w = Ctx(), ensure_dub_media(a.work), os.path.join(a.work, "own")
    os.makedirs(w, exist_ok=True)
    env = media_env()

    def mux(name, *more):
        out = os.path.join(w, name)
        r = subprocess.run(["mkvmerge", "-q", "-o", out, *more], capture_output=True, text=True, env=env)
        assert r.returncode in (0, 1), r.stdout
        return out
    src = {n: os.path.join(d, n + ".mkv") for n in ("d_ok", "d_offset", "d_drift", "d_jumps", "d_cut", "g_same")}

    # --- A
    pick = lambda rows, *k, **kw: (lambda r: (r[0] and r[0]["idx"], [x["idx"] for x in r[1]]))(own.choose({"audio": rows}, *k, **kw))      # noqa: E731
    c.check("A1 the original is the other language", pick([t(1, "cze", 6, is_default=1), t(2, "eng", 6), t(3, "slo")], ("cze", "slo")) == (2, [1, 3]))
    c.check("A2 every language: the default track is the original", pick([t(1, "eng"), t(2, "jpn", 6, is_default=1), t(3, "cze", 6)]) == (2, [1, 3]))
    c.check("A3 the best track is the original, a commentary never", pick([t(1, "cze"), t(2, "eng", 2), t(3, "eng", 6), t(4, "ger", 8, is_comm=1)], ("cze",)) == (3, [1]))
    c.check("A4 a Czech film has no Czech dub", pick([t(1, "cze", 6), t(2, "eng", 6)], ("cze", "slo"), original=1) == (1, []))
    c.check("A5 nothing to compare with", pick([t(1, "cze", 6), t(2, "cze")], ("cze",)) == (None, [1, 2]))
    flagged = mux("flagged.mkv", "--original-flag", "2:1", src["d_ok"])
    tr = probe_tracks(ctx, flagged)
    c.check("A6 the flag of Matroska is read", own.original_of(ctx, flagged, tr) == 2 and own.original_of(ctx, src["d_ok"], tr) is None)
    got = own.check(ctx, flagged, ("cze",))
    c.check("A7 a film whose original is in the language of the dubs is left alone", got["ref"] == 2 and got["tracks"] == [], got)

    # --- B
    moved = mux("moved.mkv", "--sync", "2:-360", src["d_ok"])
    found, films = {}, {"ok": src["d_ok"], "offset": src["d_offset"], "moved": moved, "drift": src["d_drift"], "jumps": src["d_jumps"], "cut": src["d_cut"]}
    for n, p in films.items():
        found[n] = own.check(ctx, p, limit=0.06)
    one = {n: r["tracks"][0] for n, r in found.items()}
    c.check("B1 in place", one["ok"]["status"] == own.FITS and one["ok"]["worst_ms"] <= 10 and one["ok"]["map"] is None and one["ok"]["via"] == "places", one["ok"])
    c.check("B2 moved by 360 ms", one["moved"]["status"] == own.MOVED and abs(one["moved"]["worst_ms"] - 360) <= 10 and one["moved"]["sure"], one["moved"]["worst_ms"])
    c.check("B3 91 ms are a mistake only when the limit says so", one["offset"]["status"] == own.MOVED and abs(one["offset"]["worst_ms"] - 91) <= 10
            and own.check(ctx, src["d_offset"])["tracks"][0]["status"] == own.FITS, one["offset"]["worst_ms"])
    c.check("B4 drifts", one["drift"]["status"] in (own.SPEED, own.PARTS) and abs(one["drift"]["worst_ms"] - 265) <= 30 and one["drift"]["via"] == "whole", (one["drift"]["status"], one["drift"]["worst_ms"]))
    steps = [round(p["delay"] * 1000) for p in one["jumps"]["map"]["parts"]]
    c.check("B5 jumps, every part where it really is", one["jumps"]["status"] == own.PARTS and len(steps) == 3 and all(abs(x - y) <= 15 for x, y in zip(steps, (120, 290, -230))), steps)
    c.check("B6 a place nobody can know is for a person", one["cut"]["status"] == own.PARTS and not one["cut"]["sure"] and one["cut"]["message"]["reason"] == "unsure", one["cut"]["message"])
    quick = own.check(ctx, src["d_jumps"], whole=False)["tracks"][0]
    c.check("B7 without reading the whole film a jump stays unknown", quick["status"] == own.UNKNOWN and quick["via"] == "places", quick["status"])
    other = os.path.join(ensure_measure_media(a.work), "sit_dub.mkv")
    if os.path.exists(other):
        alien = mux("alien.mkv", src["d_ok"], "-D", "--language", "0:slo", other)
        r = own.check(ctx, alien)["tracks"]
        c.check("B8 a track of another film is unknown, the right one fits", {x["lang"]: x["status"] for x in r} == {"cze": own.FITS, "slo": own.UNKNOWN}, {x["lang"]: (x["status"], x["worst_ms"]) for x in r})
    words = {n: texts.own_text(x, "cs") for n, x in one.items()}
    c.check("B9 in words", "sedí" in words["ok"] and "360 ms dřív" in words["moved"].replace("359", "360").replace("361", "360") and "na 2 místech" in words["jumps"] and "rozchází" in words["drift"] + "rozchází" * (one["drift"]["status"] == own.PARTS), words)

    # --- C
    for n in ("moved", "drift", "jumps"):
        out = os.path.join(w, n + "_fixed.mkv")
        if os.path.exists(out):
            os.remove(out)
        r = own.repair(ctx, films[n], out, [2])
        after = own.check(ctx, out, limit=0.02)["tracks"][0] if r["status"] == "fixed" else None
        same = packets(films[n], 0) == packets(out, 0) if after else False
        old, new = (set(packets(films[n], 1)), packets(out, 1)) if after else (set(), [])
        kept = sum(x in old for x in new) / max(1, len(new))
        c.check(f"C1 {n}: in place ({after and after['worst_ms']} ms), the original untouched", bool(after) and after["status"] == own.FITS and same, (r["status"], r["reason"], r["detail"], after and after["status"]))
        c.check(f"C2 {n}: without an encoding ({kept:.1%} of the packets are those of the dub)", kept > 0.97, r["fixed"])
        c.check(f"C3 {n}: said in words", len(texts.own_fixed_texts(r, "cs")) == 1, texts.own_fixed_texts(r, "cs"))
    c.check("C4 the tags of the result say that it was verified", own.said_before(ctx, os.path.join(w, "moved_fixed.mkv")) == "verified" and own.said_before(ctx, moved) == "")
    out = os.path.join(w, "cut_fixed.mkv")
    if os.path.exists(out):
        os.remove(out)
    seen = []
    r = own.repair(Ctx(on_event=lambda e: seen.append(e["code"])), src["d_cut"], out, [2])
    c.check("C5 what is not certain is refused, nothing is written; the picture of the same file is not read for nothing", r["status"] == "refused" and r["reason"] == "own_unsure" and not os.path.exists(out)
            and "whole.find" in seen and not {"whole.look", "whole.see"} & set(seen), (r["status"], r["reason"], sorted(set(seen))))
    c.check("C6 nothing to do", own.repair(ctx, src["d_ok"], out, [])["status"] == "nothing" and not os.path.exists(out))

    # --- D
    both = mux("both.mkv", src["d_ok"], "-D", "--language", "2:slo", "--audio-tracks", "2", src["d_jumps"])
    r = own.check(ctx, both, limit=0.06)
    st = {x["lang"]: x["status"] for x in r["tracks"]}
    off = [x["track"] for x in r["tracks"] if x["status"] in own.OFF]
    out = os.path.join(w, "both_fixed.mkv")
    if os.path.exists(out):
        os.remove(out)
    f = own.repair(ctx, both, out, off)
    langs = [x["lang_raw"] for x in probe_tracks(ctx, out)["audio"]] if f["status"] == "fixed" else []
    c.check("D1 only the wrong dub is changed, the order stays", st == {"cze": own.FITS, "slo": own.PARTS} and langs == ["eng", "cze", "slo"] and packets(both, 1) == packets(out, 1)
            and all(x["status"] == own.FITS for x in own.check(ctx, out)["tracks"]), (st, f["status"], f["reason"], f["detail"], langs))
    p = subprocess.run([sys.executable, "-m", "trackforge_core", "--lang", "en", "own", moved, "--langs", "cze"], capture_output=True, text=True, cwd=REPO)
    j = json.loads(p.stdout)
    c.check("D2 command line", p.returncode == 0 and j["ok"] and j["files"][0]["tracks"][0]["status"] == own.MOVED and "early" in j["files"][0]["tracks"][0]["text"], (p.stderr[-300:], p.stdout[-300:]))
    bad = os.path.join(w, "broken.mkv")
    with open(bad, "wb") as fh:
        fh.write(bytes(5000))
    p = subprocess.run([sys.executable, "-m", "trackforge_core", "own", bad, src["d_ok"], "--langs", "cze", "--quick"], capture_output=True, text=True, cwd=REPO)
    j = json.loads(p.stdout)
    c.check("D3 a film that cannot be read does not stop the others", p.returncode == 0 and [bool(f["error"]) for f in j["files"]] == [True, False], (p.stderr[-300:], p.stdout[-300:]))
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
