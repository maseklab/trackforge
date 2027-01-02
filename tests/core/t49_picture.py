"""t49 – dubs whose sound has nothing in common with the film (make_sight_media.py): the pictures of both files say where the parts are, and where a
scene was cut.

A how two pictures lie over each other (no files)     B a recording of a broadcast, 4:3, other music     C the film made of it
D only the voices have something in common, the picture wanders     E the sound knows the parts, the picture the cuts     F another film
"""
import os
import shutil
import sys

import numpy as np

from tfcheck import SYNTH, Checker, args, cli, ensure_sight_media

sys.path.insert(0, SYNTH)
import make_sight_media as M  # noqa: E402


def units(c):
    from trackforge_core.align import cuts, seen, sight
    # a wide film with bars, a 4:3 picture cut out of it
    f = sight.Frames((0.1, 0.9, 0.0, 1.0), (1920, 1080, 1.0), (0.0, 1.0, 0.0, 1.0), (720, 576, 16 / 15))
    a, b = f.parts(0.6, 0.6 * f.ratio, 0.1, 0.0)
    wide, high = (a[3] - a[2]) * 1920, (a[1] - a[0]) * 1080
    c.check("A1 the common part has the same shape in both films", abs(wide / high - (b[3] - b[2]) * 768 / ((b[1] - b[0]) * 576)) < 1e-6 and abs(a[2] - 0.3) < 1e-9, f"{a} {b}")
    boxes, own = f.places(0.6, 1.0, 0.1, 0.0)
    c.check("A2 a picture that wanders may show any part of the film", len(boxes) >= 9 and boxes[0][2] == 0.0 and abs(boxes[-1][3] - 1.0) < 1e-9 and abs(own[2]) + abs(own[3] - 1.0) < 1e-9 and f.places(1.0, 1.0, 0, 0)[0] == [], str((boxes[:2], own)))
    up = seen.rising(np.array([1.0, 3, 2, 8, 5]), np.array([10.0, 10, 10, 10, 1]))
    c.check("A3 the more alike, the more it says", np.all(np.diff(up) >= -1e-12) and abs(up[1] - up[2]) < 1e-12, str(up))

    # cuts of made-up pictures: the same scene goes on after a cut, so the pictures are all alike
    rng = np.random.default_rng(5)
    t = np.arange(0, 40, 1 / 24)
    still = rng.normal(size=576)
    move = np.cumsum(rng.normal(size=(len(t), 576)), 0) / np.sqrt(len(t))

    def eyes(share, noise, views=1):
        film = still + share * move
        film = (film - film.mean(1, keepdims=True)) / film.std(1, keepdims=True)
        keep = (t < 18.0) | (t >= 20.0)                                    # two seconds are missing in the dub
        dub, td = film[keep] + noise * rng.normal(size=(int(keep.sum()), 576)), np.arange(int(keep.sum())) / 24

        class Fake:
            shift = 0.0

            def see(self, which, at, length):
                x, y = (td, [dub]) if which else (t, [np.roll(film, 40 * k, 1) for k in range(views)][::-1])
                i, j = np.searchsorted(x, (at, at + length))
                return x[i:j], [v[i:j] for v in y]
        return Fake()
    for label, share, noise, views in (("the same scene before and after the cut", 4.0, 0.05, 1), ("… in a noisy recording", 6.0, 0.35, 1), ("… and the right one of more parts of the picture", 4.0, 0.05, 3)):
        r = cuts.turn(eyes(share, noise, views), 1.0, 0.0, 2.0, 16.0, 19.0)
        c.check(f"A4 {label}: to a picture", r and r["sure"] and abs(r["at"] - 18.0) < 0.05, str(r))
    r = cuts.turn(eyes(0.03, 0.3), 1.0, 0.0, 2.0, 16.0, 19.0)
    c.check("A5 a picture that stands still does not say where", r and not r["sure"], str(r))

    # places of four parts that lean by so many ppm, each scene a little off, a step hidden in one of them
    def leaning(ppm):
        out = []
        for a, b in ((8, 95), (118, 190), (190, 262), (266, 352)):
            x = np.arange(a + 2.0, b - 2, 2.0)
            y = ppm * 1e-6 * (x - (a + b) / 2) + 0.02 * rng.normal(size=len(x) // 3 + 1).repeat(3)[:len(x)] + 0.006 * rng.normal(size=len(x)) + 0.08 * ((x > 232) & (x < 262))
            out.append([(float(u), float(v), 20.0) for u, v in zip(x, y)])
        return out
    got = {p: seen.lean(leaning(p)) for p in (-976, 0, 600)}
    c.check("A6 the speed from places of short parts, whatever is hidden in them: " + ", ".join(f"{p:+d} → {s * 1e6:+.0f} ± {u * 1e6:.0f} ppm" for p, (s, u) in got.items()),
            all(abs(s * 1e6 - p) < 2 * u * 1e6 < 1000 for p, (s, u) in got.items()) and seen.lean([]) == (0.0, 1.0), str(got))


def main():
    a = args(__doc__)
    c = Checker("t49_picture")
    from trackforge_core import align, dub, finish, parts, plan
    from trackforge_core import texts
    from trackforge_core.context import Ctx
    from trackforge_core.measure import Track
    units(c)
    d = ensure_sight_media(a.work)
    w = os.path.join(a.work, "t49")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    seen = []
    ctx = Ctx(on_event=seen.append)
    good = os.path.join(d, "good.mkv")

    def whole(name):
        t = Track(os.path.join(d, name + ".mkv"), 1, 2, "cze")
        r = parts.measure(ctx, Track(good, 1, 6, "eng"), t, [t], (M.FPS, None))[0]
        return r, align.Map.from_dict(r["map"])

    # ------------------------------------------------------------------------- B a recording
    pair = dub.Pair.read(ctx, good, os.path.join(d, "tv.mkv"))
    ref = dub.pick_reference(pair.tracks_good, pair.tracks_dub)
    s = dub.measure(ctx, pair, ref, [1], [1])
    one = (s.get("whole") or {"tracks": [{}]})["tracks"][0]
    c.check("B1 the sound says nothing, the picture where everything is, and the sound along it how exactly: verified", s["status"] == "verified" and s["parts"] and s["method"] == "parts,picture" and one["via"] == "picture",
            f"{s['status']} {s['message']} {s['method']}")
    m = align.Map.from_dict(one["map"])
    c.check("B2 the speed is exactly 25 → 23.976", abs(m.tempo / M.PAL_TEMPO - 1) < 1e-7, str(m.tempo))
    want = [(x, y, o - M.LATER) for x, y, o in M.TV[:2]] + [(M.TV[2][0], M.STEP_AT, M.TV[2][2] - M.LATER), (M.STEP_AT, M.TV[2][1], M.TV[2][2] - M.LATER - M.STEP), (*M.TV[3][:2], M.TV[3][2] - M.LATER - M.STEP)]
    off = [abs(p.delay - x[2]) * 1000 for p, x in zip(m.parts, want)]
    c.check(f"B3 five parts, the sound of each within a few ms (worst {max(off):.1f} ms), also where it changes against its own picture", len(m.parts) == len(want) and max(off) < 6.0, str([(round(p.a, 2), round(p.b, 2), round(p.delay, 3)) for p in m.parts]))
    at = [(round(j.early if j.by == "picture" else j.a, 2), j.by) for j in m.joins]
    c.check("B4 the scenes end where the picture is cut, the advert and what was before the film are left out", len(at) == 4 and all(abs(x[0] - y) < 0.07 for x, y in zip((at[0], at[1], at[3]), (M.TV[0][1], M.TV[1][1], M.TV[2][1])))
            and at[2][1] == "sound" and abs(at[2][0] - M.STEP_AT) < 4.0 and abs(m.parts[0].a - M.TV[0][0]) < 0.3, str(at))

    # The few key pictures can say a wrong speed (it happened on another computer): the second reading has to put it right
    from trackforge_core.align import search, seen as eye
    real, wrong = search.slope, {}
    for ppm in (-976, 700):
        answers = [(ppm * 1e-6, 1e-6), (0.0, 1e-4)]
        search.slope = lambda way, tempo, a=answers: a.pop(0) if a else real(way, tempo)        # noqa: B023
        try:
            r, _common = eye.find(ctx, good, pair.dub, w, (pair.fps_good, pair.fps_dub), pair.duration_good, pair.duration_dub)
        finally:
            search.slope = real
        wrong[ppm] = (r.tempo / M.PAL_TEMPO - 1) * 1e6, max((abs(p.delay - x[2]) * 1000 for p, x in zip(r.parts, M.TV)), default=999), len(r.parts)
    c.check("B5 a speed that is a thousandth off after the first look is put right: " + ", ".join(f"{k:+d} → {v[0]:+.1f} ppm, parts within {v[1]:.0f} ms" for k, v in wrong.items()),
            all(abs(v[0]) < 0.1 and v[1] < 6 and v[2] == len(M.TV) for v in wrong.values()), str(wrong))

    # ------------------------------------------------------------------------- C the film
    out = os.path.join(w, "tv.mkv")
    e = plan.build(pair.tracks_good, pair.tracks_dub, plan.Conventions(order=["cze", "eng"]), plan.Wanted(dub_audio=["cze"], dub_subs=[]))
    r = dub.make(ctx, pair, out, e, s, finish.Finish())
    made = r["made"][0]
    c.check(f"C1 the finished film: {made['filled']:.0f} s of the original, {made['left_out']:.0f} s of the dub left out, every piece where the map says", r["checked"]["ok"] and r["checked"]["places"] >= 8 and r["sync"] == "verified"
            and abs(made["left_out"] - 33.0) < 1.0, str({k: v for k, v in r.items() if k in ("checked", "sync")}))
    said = ctx.run([ctx.tools.ffprobe, "-v", "error", "-show_entries", "format_tags", "-of", "default=nw=1", out])
    c.check("C2 its tags say that the picture led", "AUDIO_SYNC_CHECK=verified" in said and "AUDIO_SYNC_METHOD=parts,picture" in said, said[:400])

    # ------------------------------------------------------------------------- D nothing in common but the voices
    r, m = whole("scan")
    c.check("D1 only the voices agree: placed by the picture, a person has to listen", r["status"] == "unverified" and r["via"] == "picture" and r["message"] == {"reason": "picture", "voices": True}, str(r["message"]))
    off = [max(abs(p.a - x[0]), abs(p.b - x[1]), abs(p.delay - x[2])) * 1000 for p, x in zip(m.parts, M.SCAN)]
    c.check(f"D2 a picture that wanders, two parts, worst {max(off, default=999):.0f} ms", len(m.parts) == 2 and max(off) < 60, str([(p.a, p.b, p.delay) for p in m.parts]))
    cs, en = (texts.map_reason_text(r["message"], x) for x in ("cs", "en"))
    c.check("D3 and it says so", "podle obrazu" in cs and "ve stejnou dobu" in cs and "by the picture" in en and "(podle obrazu)" in texts.map_text(r["map"], "cs", "picture"), f"{cs} | {en}")

    # ------------------------------------------------------------------------- E the cuts
    r, m = whole("pan")
    j = (m.joins or [None])[0]
    c.check("E the sound has enough in common: the map is made by it, the cut by the picture", r["status"] == "verified" and r["via"] == "direct" and len(m.parts) == 2 and j.by == "picture" and abs(j.early - M.SCAN[0][1]) < 0.05
            and max(abs(p.delay - x[2]) for p, x in zip(m.parts, M.SCAN)) < 0.004, str((r["status"], r["message"], [(p.a, p.b, p.delay) for p in m.parts], j)))

    r, m = whole("swap")
    at = [(round(p.a, 2), round(p.b, 2), round(p.delay, 3)) for p in m.parts]
    c.check("E2 an advert in the place of a scene, something else before and after: two parts, every edge to a picture or two, and nobody has to be asked", r["status"] == "verified" and len(at) == 2
            and all(max(abs(p[0] - x[0]), abs(p[1] - x[1])) < 0.1 and abs(p[2] - x[2]) < 0.004 for p, x in zip(at, M.SWAP)) and m.joins[0].by == "picture", str((r["status"], r["message"], at, M.SWAP)))

    # ------------------------------------------------------------------------- F another film
    r, m = whole("other")
    c.check("F1 another film from the same rooms, with the same beginning, is another film", r["status"] == "not_found" and not m.parts, str((r["status"], r["message"])))
    rc, r, err = cli("map", good, os.path.join(d, "tv.mkv"), "--no-picture")
    r = r["tracks"][0] if r else {}
    c.check("F2 the recording without the pictures, on the command line: nothing found", rc == 0 and r.get("status") == "not_found" and r["via"] == "direct" and r["reason_text"], err[-300:] or str(r)[:300])
    c.check("F3 the sources are as they were", sorted(x for x in os.listdir(d) if x.endswith(".mkv")) == ["good.mkv", "other.mkv", "pan.mkv", "scan.mkv", "swap.mkv", "tv.mkv"])
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
