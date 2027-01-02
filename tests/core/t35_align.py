"""t35 – the map of the whole film (trackforge_core.align) on made-up sounds, without files: another cut, another speed, small steps,
another film; single places in bands; the decision what such a map is worth (parts.judge), and a map changed by a person."""
import json
import sys

import numpy as np
from scipy.signal import resample_poly

from tfcheck import SYNTH, Checker, args

sys.path.insert(0, SYNTH)
import make_parts_media as M  # noqa: E402
from make_dub_media import curve, pauses  # noqa: E402
from make_measure_media import SR, effects, n_of, speech  # noqa: E402

HALF = SR // 2


def ear(x):
    """Ear of a sound: [samples] or [samples, channels] at SR"""
    from trackforge_core.align import listen
    y = resample_poly(np.atleast_2d(x.T).T, 1, 2, axis=0)
    y = (y / np.max(np.abs(y)) * 20000).astype(np.float32)

    def read(a, b):
        out = np.zeros((b - a, y.shape[1]), np.float32)
        i, j = max(0, a), min(len(y), b)
        if j > i:
            out[i - a:j - a] = y[i:j]
        return out
    return listen(read, len(y))


def played(x, tempo):
    """The same sound played faster: its length × tempo (t_film = t_dub / tempo)."""
    n = int(len(x) * tempo)
    return np.interp(np.arange(n) / tempo, np.arange(len(x)), x)


def right(m, truth, tol=0.002, edge=0.35):
    """None = the map is what it should be, otherwise what is wrong. truth: [(from, to, delay)]"""
    if m.status != "found" or len(m.parts) != len(truth):
        return f"{m.status} {[(round(p.a, 1), round(p.b, 1), round(p.delay, 3)) for p in m.parts]}"
    for p, (a, b, d) in zip(m.parts, truth):
        if abs(p.delay - d) > tol or abs(p.a - a) > edge or abs(p.b - b) > edge:
            return f"{p.a:.3f}–{p.b:.3f} {p.delay:.4f}, should be {a:.3f}–{b:.3f} {d:.4f}"
    return None


def main():
    args(__doc__)
    c = Checker("t35_align")
    from trackforge_core import parts
    from trackforge_core.align import Map, Part, find, place
    dur = M.DUR
    me = pauses(M.music(171), 173) + pauses(2.5 * effects(172, dur), 173)
    en, cz = pauses(speech(174, dur), 173), pauses(speech(175, dur), 173)
    film51 = np.stack([me, me + 0.2 * np.roll(me, 300), 1.3 * en, 0 * me, 0.4 * np.roll(me, 200), 0.3 * np.roll(me, 260)], axis=1)
    film, dub = ear(film51), 0.6 * me + 1.2 * cz
    rng = np.random.default_rng(1)
    c.check("A0 what is listened to: the mix without the voices, the sides and the whole", {"no_center", "side", "full"} <= set(film.onsets), str(list(film.onsets)))

    def case(name, y, truth, tempo=1.0, fps=None, tol=0.002, edge=0.35):
        m = find(film, ear(y), fps)
        w = right(m, truth, tol, edge)
        c.check(f"A {name}: {len(truth)} parts, speed {m.tempo:.6f}, clear {m.clear:.1f}", w is None and abs(m.tempo / tempo - 1) < 2e-6, f"{w} {m.tempo / tempo - 1:.2e} {m.tried[:3]}")
        return m
    late = np.concatenate([np.zeros(n_of(3.217)), dub])
    case("the dub begins 3.217 s later", late, [(0.0, dur, -3.217)])
    cuts = M.cut(dub, M.TRUTH, between=np.concatenate([M.noise(177, 200.0)] * 2))
    full = case("another cut with an advert and a small step", cuts, M.TRUTH)
    c.check("A every clear place is where it should be", all(abs(x[1]) < 0.004 for p in full.parts for x in p.curve if x[2] >= 8), str(max(abs(x[1]) for p in full.parts for x in p.curve if x[2] >= 8)))
    pal = played(M.cut(dub, M.PAL), M.PAL_TEMPO)
    case("25 pictures a second and cuts", pal, M.PAL, M.PAL_TEMPO, (M.FPS, 25.0))
    case("… also when nobody says how fast", pal, M.PAL, M.PAL_TEMPO)
    case("a speed nobody uses", played(dub, 0.9731), [(0.0, dur, 0.0)], 0.9731, tol=0.004)
    steps = [(0.5, 100.0, 0.5), (100.0, 220.0, 0.44), (220.06, dur, 0.5)]
    case("steps of 60 ms there and back", M.cut(dub, steps, between=0.001 * rng.standard_normal(n_of(dur))), steps)
    # one step in the middle is not another speed: with it the whole dub would have to be encoded anew, and every part be a little off
    once = [(0.5, 150.0, 0.5), (150.0, dur, 0.42)]
    one = M.cut(dub, once, between=0.001 * rng.standard_normal(n_of(dur)))
    case("one step of 80 ms", one, once)
    case("… at 25 pictures a second", played(one, M.PAL_TEMPO), once, M.PAL_TEMPO)
    three = [(0.5, 90.0, 0.5), (90.05, 170.0, 0.55), (170.09, 280.0, 0.64), (280.06, dur, 0.70)]
    case("three steps in the same direction", M.cut(dub, three, between=0.001 * rng.standard_normal(n_of(dur))), three)
    case("a speed a little beside the usual one", played(dub, 1.00041), [(0.0, dur, 0.0)], 1.00041, tol=0.003)
    m = find(film, ear(0.8 * (M.music(191, 200.0) + effects(192, 200.0)) + speech(193, 200.0)))
    c.check("A another film is not found", m.status == "not_found" and not m.parts, f"{m.share} {m.tried[:3]}")
    quiet = ear(0.10 * me + 1.2 * cz + 0.5 * M.noise(178, dur))
    m = find(film, quiet)
    c.check(f"A music 20 dB under the voices and noise over it (clear {m.clear:.1f})", right(m, [(0.0, dur, 0.0)], 0.004) is None, right(m, [(0.0, dur, 0.0)], 0.004))
    # a jump of 0.4 s in a scene with nothing but speech: where it is cannot be said exactly, but no piece in between may be made up
    less = me.copy()
    less[n_of(150.0):n_of(185.0)] = 0
    talk = np.stack([less, less + 0.2 * np.roll(less, 300), 1.3 * en, 0 * less, 0.4 * np.roll(less, 200), 0.3 * np.roll(less, 260)], axis=1)
    m = find(ear(talk), ear(curve(0.9 * less + 1.2 * cz, [(0, -0.1), (160.0, -0.1), (160.0, 0.3), (dur, 0.3)])))
    c.check("A a jump among nothing but speech: two parts, nothing made up between them", len(m.parts) == 2 and abs(m.parts[0].delay - 0.1) < 0.002 and abs(m.parts[1].delay + 0.3) < 0.002
            and 149 < m.parts[0].b < 186, str([(round(p.a, 1), round(p.b, 1), round(p.delay, 3)) for p in m.parts]))

    # --- B what it is worth
    def worth(x):
        return parts.judge(x)
    c.check("B1 a clear map is verified", worth(full) == ("verified", None), str(worth(full)))
    c.check("B2 nothing found", worth(m.__class__())[0] == "not_found")
    lost = Map.from_dict(full.to_dict())
    lost.parts = lost.parts[:2]
    c.check("B3 a dub of a small piece of the film is not", worth(lost)[1]["reason"] == "little", str(worth(lost)))
    hole = Map.from_dict(full.to_dict())
    for p in hole.parts:
        p.curve = [x for x in p.curve if not 60 < x[0] < 270]
    c.check("B4 nor one with a long stretch nobody heard anything in", worth(hole)[1]["reason"] == "hole", str(worth(hole)))
    wide = Map.from_dict(full.to_dict())
    wide.joins[0].early, wide.joins[0].late, wide.joins[0].loud, wide.joins[0].by = 78.0, 82.0, 3.0, "sound"
    s, why = worth(wide)
    c.check("B5 a join that can be anywhere in four loud seconds has to be heard", s == "unverified" and why["reason"] == "unsure" and why["places"][0]["from"] == 78.0, str((s, why)))
    brief = Map.from_dict(full.to_dict())
    brief.parts[2].gain = 30.0
    s, why = worth(brief)
    c.check("B5b … and so has a short piece the sound does not say much about", s == "unverified" and why["reason"] == "unsure" and why["places"] == [
        {"from": round(brief.parts[2].a, 1), "to": round(brief.parts[2].b, 1), "at": round(brief.joins[1].a, 1)}], str((s, why)))
    for j in brief.joins[1:3]:
        j.by = "picture"
    c.check("B5b … unless the picture showed both its ends", worth(brief) == ("verified", None), str(worth(brief)))
    both = Map.from_dict(full.to_dict())
    both.joins[0].b, both.joins[0].d = both.joins[0].a + 30.0, both.joins[0].c + 12.0
    s, why = worth(both)
    c.check("B5c … and a place where a piece of the dub is left out although a scene is missing there", s == "unverified" and [p["at"] for p in why["places"]] == [round(both.joins[0].a, 1)], str((s, why)))
    for n, want in ((1, "verified"), (3, "unverified")):
        aside = Map.from_dict(full.to_dict())
        row = [x for x in max(aside.parts, key=lambda p: len(p.curve)).curve if x[2] >= parts.CLEAR][4:4 + n]
        for x in row:
            x[1] += 0.08
        s, why = worth(aside)
        c.check(f"B5d {n} clear place(s) in a row beside their part: {want}", s == want and (n == 1 or why["reason"] == "unsure" and [p["from"] for p in why["places"]] == [round(row[0][0], 1)]), str((s, why)))
    flat = parts.plain(full)
    c.check(f"B6 a map is plain data ({len(json.dumps(flat))} letters)", right(Map.from_dict(json.loads(json.dumps(flat))), M.TRUTH) is None)
    long = Map(status="found", parts=[Part(0, 7200, 0.0, curve=[[i * 4.0, 0.0, 9.0 + i % 7] for i in range(1800)])], film=7200, dub=7200)
    thin = parts.plain(long)["parts"][0]["curve"]
    c.check("B7 a long film keeps its clearest places only", 250 <= len(thin) <= 300 and min(x[2] for x in thin) >= 14, str((len(thin), min(x[2] for x in thin))))

    # --- C by hand
    rows = [{"a": p.a, "b": p.b, "delay": p.delay} for p in full.parts]
    moved = [dict(x) for x in rows]
    moved[0]["b"] -= 0.4
    moved[1]["a"] -= 0.4
    e = parts.edited(full, moved)
    c.check("C1 a join moved by a person", abs(e.joins[0].a - (full.joins[0].a - 0.4)) < 1e-3 and abs(e.joins[0].missing - full.joins[0].missing) < 1e-3 and e.joins[0].by == "user" and len(e.parts) == 5)
    c.check("C2 what was measured stays with the parts", sum(len(p.curve) for p in e.parts) >= 0.95 * sum(len(p.curve) for p in full.parts))

    def refused(x, **k):
        try:
            parts.edited(full, x, **k)
        except ValueError as err:
            return str(err)
        return ""
    back = [dict(x) for x in rows]
    back[1]["delay"] += 60
    over = [dict(x) for x in rows]
    over[1]["a"] = over[0]["b"] - 2
    out = [dict(x) for x in rows]
    out[-1]["b"] = 500
    c.check("C3 impossible films are refused", [refused(x) for x in (back, over, out, [])] == ["overlap", "order", "outside", "empty"], str([refused(x) for x in (back, over, out, [])]))

    # --- D single places in bands
    rng = np.random.default_rng(5)
    at = n_of(150.0)
    for name, mixed in (("another language, the same music", 0.6 * me + 1.2 * cz), ("the music 20 dB under the voices", 0.1 * me + 1.2 * cz)):
        x = resample_poly(film51[at:at + n_of(20.0)], 1, 2, axis=0) * 3000
        y = resample_poly(mixed[at - n_of(0.120):at + n_of(20.0) - n_of(0.120)], 1, 2) * 3000
        mix = {"full": x.mean(1), "no_center": x[:, [0, 1, 4, 5]].mean(1)}
        r = place.measure(mix, {"full": y}, [("full", "full"), ("no_center", "full")])
        c.check(f"D {name}: {r[0] * 1000:+.1f} ms, PSR {r[1]:.0f}", r is not None and abs(r[0] + 0.120) < 0.002 and r[1] >= 8, str(r))
    other = resample_poly((M.music(195, 20.0) + speech(196, 20.0)), 1, 2) * 3000
    r = place.measure({"full": resample_poly(film51[at:at + n_of(20.0)].mean(1), 1, 2) * 3000}, {"full": other}, [("full", "full")])
    c.check(f"D another sound is not clear: PSR {r[1] if r else 0:.1f}", r is None or r[1] < 8, str(r))
    c.check("D silence gives nothing", place.measure({"full": np.zeros(HALF * 20)}, {"full": other}, [("full", "full")]) is None)
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
