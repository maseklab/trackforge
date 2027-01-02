"""t36 – a dub of another cut made into the film (make_parts_media.py): measured over the whole film, put together by parts, what is
missing filled with the original, subtitles and chapters moved along, captions for the filled places, and the finished film measured.

A frames and pieces (no files)     B another cut, without encoding     C 25 pictures a second, the pitch     D an end that is missing
E another film      F a map changed by a person     G a film that does not fit is never given out
"""
import io
import json
import os
import shutil
import sys
from types import SimpleNamespace

import numpy as np

from tfcheck import SYNTH, Checker, args, ensure_parts_media

sys.path.insert(0, SYNTH)
import make_parts_media as M  # noqa: E402


def units(c):
    from trackforge_core import compose
    from trackforge_core.align import Map, Part
    from trackforge_core.compose import DUB, ORIGINAL, REPEAT, SILENCE, pieces, tempo_filter
    m = Map(status="found", tempo=1.0, film=100, dub=80, parts=[Part(5, 30, 5), Part(50, 70, 25), Part(70.1, 90, 25.1)])
    got = [(p.kind, round(p.a, 2), round(p.b, 2)) for p in pieces(m, 100.0)]
    c.check("A1 the film as pieces: the beginning, a missing scene and the end from the original, a small hole from the sound around it",
            got == [(ORIGINAL, 0, 5), (DUB, 5, 30), (ORIGINAL, 30, 50), (DUB, 50, 70), (REPEAT, 70, 70.1), (DUB, 70.1, 90), (ORIGINAL, 90, 100)], str(got))
    got = [p.kind for p in pieces(m, 100.0, SILENCE)]
    c.check("A2 … or silence", got == [SILENCE, DUB, SILENCE, DUB, REPEAT, DUB, SILENCE], str(got))
    for tempo in (M.PAL_TEMPO, 25 / 24, 1001 / 1000, 0.9731):
        f = tempo_filter(tempo)
        up, play = int(f.split("aresample=")[1].split(":")[0]), int(f.split("asetrate=")[1].split(",")[0])
        if not c.check(f"A3 the speed {tempo:.6f} is made exactly: {up} samples played as {play}", abs(up / play * tempo - 1) < 2e-9 and play > 8000, f):
            break
    data = bytes([0x0B, 0x77, 0, 0, 0x14, 0x40, 0x43, 0xE0, 0, 0, 0, 0])
    h = compose.header(data)
    c.check("A4 the header of an AC-3 frame: 192 kbit/s = 768 bytes, 48 kHz", h and (h["codec"], h["size"], h["rate"]) == ("ac3", 768, 48000), str(h))
    c.check("A5 something else is no frame", compose.header(b"RIFF" + bytes(20)) is None and compose.split(b"\x00" * 50) == [])
    x = np.arange(1, 4 * compose.RATE + 1, dtype=np.float32)
    src = compose._Source(io.BytesIO(x.tobytes()), 1)
    first = src.take(-5, 15)[:, 0]
    got = [src.take(a, 100)[:, 0] for a in (1000, 1050, 100000, 99900)]
    c.check("A6 the dub read forward, the last second once more, silence before its beginning", first.tolist() == [0] * 5 + x[:10].tolist()
            and all((y == x[a:a + 100]).all() for a, y in zip((1000, 1050, 100000, 99900), got)))
    try:
        src.take(2000, 100)
        why = ""
    except compose.ComposeError as e:
        why = e.code
    c.check("A7 what was read long ago is an error, not silence", why == "order", why)


def packets(ctx, path, idx, tmp):
    out = os.path.join(tmp, "packets.txt")
    ctx.run([ctx.tools.ffmpeg, "-v", "error", "-y", "-i", path, "-map", f"0:{idx}", "-c", "copy", "-f", "framemd5", out])
    with open(out, encoding="utf-8") as fh:
        return [(int(x.split(",")[4]), x.split(",")[5].strip()) for x in fh if x.strip() and not x.startswith("#")]


def holes(ctx, path, idx, limit=0.0015):
    """Places of a track where a packet does not follow right after the one before (s). HandBrake cuts a hole in a copied track out of the
    whole film (HB-013), so a dub made of pieces must not have any."""
    got = json.loads(ctx.run([ctx.tools.ffprobe, "-v", "error", "-select_streams", str(idx), "-show_entries", "packet=pts_time,duration_time", "-of", "json", path]))
    at = [(float(p["pts_time"]), float(p["duration_time"])) for p in got["packets"]]
    return [round(b[0] - a[0] - a[1], 4) for a, b in zip(at, at[1:]) if abs(b[0] - a[0] - a[1]) > limit], at[0][0]


def main():
    a = args(__doc__)
    c = Checker("t36_parts")
    from trackforge_core import align, assemble, dub, finish, mux, plan, retime, subs
    from trackforge_core.context import Ctx
    from trackforge_core.measure import Model, Track, extract_window, measure_anchor
    units(c)
    d = ensure_parts_media(a.work)
    w = os.path.join(a.work, "t36")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    seen = []
    ctx = Ctx(on_event=seen.append)
    good = os.path.join(d, "good.mkv")

    def read(name):
        p = dub.Pair.read(ctx, good, os.path.join(d, name + ".mkv"))
        return p, dub.pick_reference(p.tracks_good, p.tracks_dub)

    def film(name, pair, state, chapters=False, subtitles=True, **k):
        out = os.path.join(w, name + ".mkv")
        e = plan.build(pair.tracks_good, pair.tracks_dub, plan.Conventions(order=["cze", "eng"]), plan.Wanted(dub_audio=["cze"], dub_subs=["cze"] if subtitles else []))
        return out, dub.make(ctx, pair, out, e, state, finish.Finish(), chapters_good=not chapters, chapters_dub=chapters, **k)

    def compare(path, idx, at, window=12.0, other=Track(good, 1, 6, "eng")):
        """ms the track of the finished film is off at the given times, where it is clear"""
        out = []
        for t in at:
            p = measure_anchor(ctx, other, Track(path, idx, 0, "cze"), Model(), t, window, same_lang=False)
            if p.counted:
                out.append(round(p.offset * 1000, 1))
        return out

    def loud(path, idx, t, seconds=4.0):
        x = extract_window(ctx, Track(path, idx), t, seconds)
        return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)

    # ------------------------------------------------------------------------- B another cut
    pair, ref = read("cuts")
    s = dub.measure(ctx, pair, ref, [1], [1])
    c.check("B1 single places do not fit, the whole film says how: verified", s["status"] == "verified" and s["parts"] and s["method"] == "parts", f"{s['status']} {s['message']} {s['method']}")
    m = align.Map.from_dict(s["whole"]["tracks"][0]["map"])
    want = M.TRUTH
    off = [abs(p.delay - t[2]) * 1000 for p, t in zip(m.parts, want)]
    c.check(f"B2 five parts, each to the millisecond (worst {max(off):.1f} ms)", len(m.parts) == len(want) and max(off) < 2.0, str([(p.a, p.b, p.delay) for p in m.parts]))
    edge = [(abs(j.a - t[1]) * 1000, j.by) for j, t in zip(m.joins, want)]
    c.check("B3 the scenes are cut where the picture is cut", [x[1] for x in edge][:1] == ["picture"] and all(x[0] < 60 for x in edge[:3]), str(edge))
    out, r = film("cuts", pair, s, chapters=True)
    one = r["made"][0]
    c.check(f"B4 put together without encoding: {one['frames']} frames, {one['filled']:.0f} s of the original, {one['left_out']:.0f} s left out", one["lossless"] and one["codec"] == "ac3"
            and abs(one["filled"] - 55.5) < 0.6 and abs(one["left_out"] - 45.1) < 0.8, str({k: v for k, v in one.items() if k != "pieces"}))
    old, new = packets(ctx, pair.dub, 1, w), packets(ctx, out, 1, w)
    have = set(old)
    c.check("B5 … and every frame of it is as it was", sum(p in have for p in new) >= one["frames"] and one["frames"] > 9000, f"{sum(p in have for p in new)} {one['frames']} {len(new)}")
    inside = [t for a_, b, _d in want for t in np.arange(a_ + 2, b - 15, 14.0)]
    off = compare(out, 1, inside)
    gaps = holes(ctx, out, 1)
    c.check("B5b … one after another, without a hole", gaps[0] == [] and gaps[1] < 0.033, str(gaps)[:200])
    c.check(f"B6 the dub fits everywhere: {len(off)} of {len(inside)} places, worst {max(map(abs, off), default=99):.0f} ms", len(off) >= 0.85 * len(inside) and max(map(abs, off)) <= 20, str(off))
    off = compare(out, 1, [84.0, 200.0], 14.0)
    c.check("B7 where a scene is missing the original is heard, in its place", len(off) == 2 and max(map(abs, off)) <= 2, str(off))
    levels = [loud(out, 1, t, 20.0) for t in (55.0, 82.0, 160.0, 195.0)]
    c.check("B8 … as loud as the dub", max(levels) - min(levels) < 3.0, str([round(float(x), 1) for x in levels]))
    c.check("B9 the finished film was measured against the dub", r["checked"]["ok"] and r["checked"]["places"] >= 8 and r["checked"]["worst_ms"] <= 17, str(r["checked"]))
    t = dub.probe_tracks(ctx, out)
    names = [(x["codec"], x["lang_raw"], x["forced"]) for x in t["subs"]]
    c.check("B10 the tracks of the film", [x["lang_raw"] for x in t["audio"]] == ["cze", "eng"] and names.count(("subrip", "cze", 1)) == 1 and ("hdmv_pgs_subtitle", "cze", 0) in names, str(names))
    files = retime.take(ctx, out, t["subs"], w)
    full = [(e[0], e[3]) for e in subs.text_events(os.path.join(d, "full.srt"))]
    here = {x: t0 for t0, x in full}
    moved = [x for x in t["subs"] if x["codec"] == "subrip" and x["lang_raw"] == "cze" and not x["forced"]]
    got = [subs.text_events(files[x["idx"]]) for x in moved]
    of_dub = min(got, key=len)
    gone = {x for t0, x in full if any(g[0] - 2.2 < t0 < g[1] for g in M.GONE)}
    c.check(f"B11 subtitles of the dub are where their scenes are ({len(of_dub)} captions)", len(of_dub) >= len(full) - len(gone) - 4 and all(abs(e[0] - here[e[3]]) < 0.02 for e in of_dub),
            str([(e[0], here.get(e[3])) for e in of_dub if abs(e[0] - here.get(e[3], -9)) >= 0.02][:5]))
    pic = next(x for x in t["subs"] if x["codec"] == "hdmv_pgs_subtitle" and x["lang_raw"] == "cze")
    ev = subs.pgs_events(subs.pgs_read(files[pic["idx"]]))
    c.check("B12 … the pictures too", len(ev) == len(of_dub) and all(abs(x[0] - y[0]) < 0.02 for x, y in zip(ev, of_dub)), f"{len(ev)} {len(of_dub)}")
    forced = next(x for x in t["subs"] if x["forced"])
    got = [e[3] for e in subs.text_events(files[forced["idx"]])]
    lost = [x for t0, x in full if any(g[0] <= t0 + 0.5 and t0 + 1.7 <= g[1] for g in M.GONE)]
    c.check(f"B13 forced captions for the scenes that are in English ({r['captions']['captions']}), joined with the forced ones of the film", r["captions"]["status"] == "joined"
            and set(lost) <= set(got) and len([x for x in got if x.startswith("NÁPIS")]) == 4 and len(got) <= len(lost) + 6, f"{r['captions']} {got}")
    ch = ctx.run([ctx.tools.ffprobe, "-v", "error", "-show_chapters", "-of", "csv=p=0", out])
    at = [round(float(x.split(",")[3]), 1) for x in ch.splitlines() if x]
    c.check("B14 chapters of the dub where they belong, without the one of a missing scene", at == [0.0, 60.0, 150.0, 310.0], str(at))
    said = ctx.run([ctx.tools.ffprobe, "-v", "error", "-show_entries", "format_tags", "-of", "default=nw=1", out])
    c.check("B15 the tags say it was verified and made of parts", "AUDIO_SYNC_CHECK=verified" in said and "AUDIO_SYNC_METHOD=parts" in said, said[:400])
    out, r = film("silent", pair, s, subtitles=False, fill="silence")
    c.check("B16 without filling there is silence and no captions", loud(out, 1, 86.0) < -70 and loud(out, 1, 60.0) > -45 and r["captions"]["status"] == "none" and r["made"][0]["filled"] == 0, str((loud(out, 1, 86.0), r["captions"])))

    # ------------------------------------------------------------------------- C another speed
    for name, how, tol in (("pal", "resample", 3), ("kept", "atempo", 30)):
        pair, ref = read(name)
        s2 = dub.measure(ctx, pair, ref, [1], [1])
        m2 = align.Map.from_dict(s2["whole"]["tracks"][0]["map"]) if s2.get("parts") else None
        if not c.check(f"C {name}: verified, the speed exactly 25 → 23.976, two parts", s2["status"] == "verified" and m2 and abs(s2["tempo"] / M.PAL_TEMPO - 1) < 1e-7 and len(m2.parts) == 2,
                       f"{s2['status']} {s2['message']} {s2['tempo']}"):
            continue
        out, r = film(name, pair, s2)
        one = r["made"][0]
        c.check(f"C {name}: the pitch – {one['pitch']}", one["pitch"] == how and one["pitch_sure"], str([e for e in seen if e["code"] == "compose.pitch"][-1]))
        inside = [t for a_, b, _d in M.PAL for t in np.arange(a_ + 1, b - 14, 15.0)]
        off = compare(out, 1, inside)
        c.check(f"C {name}: fits everywhere, worst {max(map(abs, off), default=99):.1f} ms of {len(off)} places", len(off) >= 0.8 * len(inside) and max(map(abs, off)) <= tol, str(off))
        off = compare(out, 1, [205.0], 20.0)
        gaps = holes(ctx, out, 1)
        c.check(f"C {name}: the track has no hole", gaps[0] == [] and gaps[1] < 0.033, str(gaps)[:200])
        c.check(f"C {name}: the missing scene from the original", len(off) == 1 and abs(off[0]) <= 2 and r["checked"]["ok"], str(off))

    # ------------------------------------------------------------------------- D an ordinary sync, the end is missing
    pair, ref = read("steady")
    s3 = dub.measure(ctx, pair, ref, [1], [1])
    c.check("D1 an ordinary sync needs no listening to the whole film", s3["status"] == "verified" and "whole" not in s3 and s3["delay_ms"] == -1500, f"{s3['status']} {s3['delay_ms']}")
    out, r = film("steady", pair, s3)
    one = (r["made"] or [{}])[0]
    c.check("D2 the end the dub has not is from the original, the rest as it was", one.get("lossless") and abs(one["filled"] - 12.0) < 0.3, str({k: v for k, v in one.items() if k != "pieces"}))
    off = compare(out, 1, [30.0, 150.0, 300.0, 348.0], 11.0)
    c.check("D3 … both fit", len(off) == 4 and max(map(abs, off)) <= 18, str(off))
    out, r = film("steady_plain", pair, s3, fill="silence")
    c.check("D4 without filling mkvmerge only moves it", r["made"] == [] and r["checked"]["ok"] and packets(ctx, out, 1, w)[100:300] == packets(ctx, pair.dub, 1, w)[100 + 47:300 + 47], str(r["checked"]))

    # ------------------------------------------------------------------------- E another film
    pair, ref = read("other")
    s4 = dub.measure(ctx, pair, ref, [1], [1])
    c.check("E another film is refused", s4["status"] in ("refused_parts", "refused_cut") and not s4["parts"] and s4["whole"]["tracks"][0]["status"] == "not_found", f"{s4['status']} {s4['message']}")

    # ------------------------------------------------------------------------- F by hand
    pair, ref = read("cuts")
    rows = [{"a": p.a, "b": p.b, "delay": p.delay} for p in m.parts]
    early = [dict(x) for x in rows]
    early[0]["b"] -= 0.5
    early[1]["a"] -= 0.5
    e = dub.edit(pair, s, early)
    c.check("F1 a join moved by a person: the state says so", e["status"] == "manual" and e["edited"] and e["whole"]["tracks"][0]["map"]["joins"][0]["by"] == "user" and dub.sync_status(e) == "manual")
    v = dub.verify_maps(ctx, pair, e)
    c.check("F2 measured again it fits", v["checked"] and dub.sync_status(v) == "verified" and all(p["ok"] in (True, None) for p in v["checks"][0]["parts"]), str(v.get("checks"))[:400])
    wrong = [dict(x) for x in rows]
    wrong[2]["delay"] += 0.2
    v = dub.verify_maps(ctx, pair, dub.edit(pair, s, wrong))
    c.check("F3 a part moved by 200 ms does not", not v["checked"] and [p["ok"] for p in v["checks"][0]["parts"]][2] is False, str(v["checks"][0]["parts"]))
    flat = dub.edit(read("steady")[0], s3, [{"a": 0.0, "b": 200.0, "delay": -1.5}, {"a": 200.0, "b": 340.0, "delay": -1.4}])
    c.check("F4 an ordinary sync can be divided too", flat["parts"] and len(flat["whole"]["tracks"][0]["map"]["parts"]) == 2)

    # ------------------------------------------------------------------------- G nothing wrong leaves
    real = assemble.compose.track

    said = []
    for ms in (150, -3_600_000):                                                       # the second one is so far away that nothing of it is left in the film
        def late(*x, **k):
            r = real(*x, **k)
            r.delay_ms += ms                                                           # noqa: B023
            return r
        assemble.compose.track = late
        try:
            film("wrong", pair, s, subtitles=False)
            said.append("")
        except mux.MuxError as err:
            said.append(err.code)
        finally:
            assemble.compose.track = real
    anchor = assemble.measure_anchor
    assemble.measure_anchor = lambda *x, **k: SimpleNamespace(counted=False, offset=None)
    try:
        film("wrong", pair, s, subtitles=False)
        said.append("")
    except mux.MuxError as err:
        said.append(err.code)
    finally:
        assemble.measure_anchor = anchor
    c.check("G a film whose dub is not where it should be is an error, and so is one where it is empty or cannot be heard", said == ["sync_check", "empty_track", "dub_silent"], said)
    c.check("G the sources are as they were", not [f for f in os.listdir(d) if f.endswith(".part")])
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
