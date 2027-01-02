"""t52 – the quick start of a measurement (0.36.0-dev.9): a few short pieces say where the dub is, and only when they do not, the radar is asked.

A  the parts of it: where a piece lies in a longer one, places that agree, which speeds are worth trying
B  the pairs of t03 with known answers: the same speed and the exact delay, verified over the whole film, without the radar and with a
   fraction of both files read; without the option nothing has changed
C  when it says nothing or too little: another cut, another film, a dub farther from its place than it looks – the radar decides as before, or
   nobody does when the caller reads the whole films anyway
D  a part of the film that lies elsewhere in the dub (stray.py): a shorter beginning or end is not overlooked because nothing was heard there, and an
   ordinary dub whose beginning or end is quiet, different or repeats itself stays what it is"""
import os
import subprocess
import sys

import numpy as np

from t03_sync_synthetic import NTSC, exact_delay
from tfcheck import SYNTH, Checker, args, ensure_sync_media, media_env, media_tool

from trackforge_core import Ctx, align, dub, start, stray, sync
from trackforge_core.align import place
from trackforge_core.measure import SR_MEASURE
from trackforge_core.probe import get_duration, probe_tracks

CASES = [                                    # (good, dub, speed expected, delay of its source in s, speed of its source, frame rates)
    ("good_2398", "bad_one", 1.0, 2.5, 1.0, None),
    ("good_2398", "bad_pal2398", NTSC / 25, 3.2, 25 / NTSC, (NTSC, 25.0)),
    ("good_24", "bad_pal24", 0.96, 3.2, 25 / 24, (24.0, 25.0)),
    ("good_24", "bad_pal24", 0.96, 3.2, 25 / 24, None),
]


class Counted(Ctx):
    """Counts the seconds of sound FFmpeg was asked for and keeps the codes of the events."""

    def __init__(self):
        super().__init__(on_event=lambda e: self.codes.append(e["code"]))
        self.codes, self.seconds = [], 0.0

    def _count(self, cmd):
        cmd = [str(x) for x in cmd]
        if "ffmpeg" in os.path.basename(cmd[0]) and "-t" in cmd:
            self.seconds += float(cmd[cmd.index("-t") + 1])

    def run_raw(self, cmd, *a, **k):
        self._count(cmd)
        return super().run_raw(cmd, *a, **k)

    def run(self, cmd, *a, **k):
        self._count(cmd)
        return super().run(cmd, *a, **k)


def solve(good, bad, fps=None, **options):
    ctx = Counted()
    tg, tb = probe_tracks(ctx, good)["audio"], probe_tracks(ctx, bad)["audio"]
    r = sync.solve_sync(ctx, sync.track_of(good, tg[0]), sync.track_of(bad, tb[0]), get_duration(ctx, good), get_duration(ctx, bad), sync.SolveOptions(**options), fps=fps,
                        added=sync.added_pairs(good, bad, tg, tb[1:]))
    return r, ctx


def units(c):
    rng = np.random.default_rng(5)
    sr, n = SR_MEASURE, 200 * SR_MEASURE
    loud = lambda: np.repeat(rng.uniform(0, 1, 2000) ** 3, n // 2000)      # noqa: E731
    bed = 3000 * rng.standard_normal(n) * loud()
    film, dub_ = bed[60 * sr:100 * sr], bed + 1500 * rng.standard_normal(n) * loud()
    f = {"full": place.features(film)}
    r = start.match(f, {"full": place.features(dub_)})
    c.check("A1 forty seconds are found in a longer piece of the dub, to a hundredth of a second", r is not None and abs(r[0] - 60.0) < 0.011 and r[1] > start.CLEAR, str(r))
    r = start.match(f, {"full": place.features(dub_[75 * sr:])})
    c.check("A2 also when its beginning is not there", r is not None and abs(r[0] + 15.0) < 0.011 and r[1] > start.CLEAR, str(r))
    r = start.match(f, {"full": place.features(3000 * rng.standard_normal(n))})
    c.check("A3 another sound is not clear, silence says nothing", (r is None or r[1] < start.CLEAR) and start.match({"full": None}, {"full": place.features(dub_)}) is None, str(r))
    usual = list(sync.STANDARD_TEMPOS)
    got = start.agreed([(100.0, 2.5, 20), (900.0, 2.52, 20), (1500.0, 9.0, 20), (2000.0, 2.49, 20)], 1.0, usual)
    c.check("A4 three places that say the same and one that does not", got[0] == 1.0 and abs(got[1] - 2.5) < 0.02 and got[2] == [0, 1, 3], str(got))
    t, near = np.array([500.0, 2500.0, 4500.0]), next(x for _c, x in usual if 0 < abs(x - 1) < start.ALIKE)
    got = start.agreed([(x, x - (x - 1.0) * near, 20) for x in t], 1.0, usual)
    c.check("A5 places that run apart by a tenth of a per cent: the other usual speed puts them together", abs(got[0] - near) < 1e-12 and len(got[2]) == 3, str(got))
    c.check("A6 speeds worth trying: by the frame rates, by the lengths, none",
            [x[1] for x in start.likely(7200, 6912, (24.0, 25.0), usual)][0] == 0.96 and [x[1] for x in start.likely(7200, 7200, (24.0, 24.0), usual)] == [1.0]
            and [x[1] for x in start.likely(7200, 6912, None, usual)][0] == 0.96 and 1.0 in [x[1] for x in start.likely(7200, 5000, None, usual)],
            str(start.likely(7200, 6912, None, usual)))


def edges(c, work):
    sys.path.insert(0, SYNTH)
    import make_parts_media as M
    from make_dub_media import pauses
    from make_measure_media import effects, n_of, speech, write_wav

    def piece(a, where, q, here, bits):
        return [a, a + stray.PIECE, where, q, here, [a + stray.BIT * b for b in bits]]
    far = [piece(15.0 * k, 7.26, 12, 1.0, (0, 1, 2, 3)) for k in range(4)]
    r = stray.elsewhere(far + [piece(60.0, 0.0, 14, 14, (0, 1, 2))])
    c.check("D1 pieces that all say another place, then those that are where they should be", r == [{"from": 0.0, "to": 75.0, "by": 7.26}], str(r))
    weak = [piece(15.0 * k, 11.045 + 0.002 * k, q, 1.0, (0, 1, 2)) for k, q in enumerate((6.5, 6.0, 7.0, 6.2, 6.4))]
    c.check("D2 no piece is clear alone, but they say the same to a few ms", len(stray.elsewhere(weak)) == 1 and not stray.elsewhere(weak[:2]), str((stray.elsewhere(weak), stray.elsewhere(weak[:2]))))
    c.check("D3 one jingle that two pieces share is not enough, nor is what fits at its place nearly as well", not stray.elsewhere([piece(0, 50.0, 12, 1, (3,)), piece(15, 50.0, 12, 1, (1,))])
            and not stray.elsewhere([piece(15.0 * k, 7.26, 12, 8.0, (0, 1, 2, 3)) for k in range(4)]))
    bars = [piece(15.0 * k, 0.44 + 2.291 * n, 20, 2.0, (0, 1, 2, 3)) for k, n in enumerate((0, 4, 11))]
    c.check("D3b repeated bars that fit anywhere but not where they should be", [(x["from"], x["to"], x["by"]) for x in stray.elsewhere(bars)] == [(0.0, 60.0, 0.44)] and not stray.elsewhere(bars[:2]),
            str(stray.elsewhere(bars)))
    r = stray.zones([20.0, 60.0, 500.0, 540.0], 20.0, 600.0)
    c.check("D4 what is looked at: the beginning, the end and long stretches without a clear place", r == [(0.0, 20.0, "start"), (80.0, 500.0, "inside"), (560.0, 600.0, "end")], str(r))

    dur, folder = 500.0, os.path.join(work, "t52")
    os.makedirs(folder, exist_ok=True)
    n, rng = n_of(dur), np.random.default_rng(7)
    me = pauses(np.resize(M.music(301), n), 303) + pauses(2.5 * effects(302, dur)[:n], 303)
    en, cz = (pauses(speech(x, dur)[:n], 303) for x in (304, 305))
    jingle = 1.5 * M.music(306, 4.0)[:n_of(4.0)]
    for t in np.arange(11.0, dur - 10, 37.0):                # the same jingle again and again
        me[n_of(t):n_of(t) + len(jingle)] += jingle

    def put(name, film, heard, parts):
        x = np.stack([film, film + 0.2 * np.roll(film, 300), 1.3 * en, 0 * film, 0.4 * np.roll(film, 200), 0.3 * np.roll(film, 260)], axis=1)
        write_wav(os.path.join(folder, f"{name}_g.wav"), x / np.max(np.abs(x)) * 0.8)
        y = M.cut(heard, parts, between=M.noise(307, 2 * dur))
        write_wav(os.path.join(folder, f"{name}_d.wav"), (y / np.max(np.abs(y)) * 0.8)[:, None])
        out = []
        for x, lang in (("g", "eng"), ("d", "cze")):
            out.append(os.path.join(folder, f"{name}_{x}.mka"))
            subprocess.run([media_tool("ffmpeg"), "-v", "error", "-y", "-i", os.path.join(folder, f"{name}_{x}.wav"), "-ar", "48000", "-c:a", "flac", "-metadata:s:a:0", f"language={lang}", out[-1]],
                           check=True, env=media_env())
        return out
    heard = 0.6 * me + 1.2 * cz
    for k, (name, what, parts, by) in enumerate((("intro", "a scene is missing 62 s after the beginning", [(0.5, 62.0, 0.5), (69.5, dur, 8.0)], -7.5),
                                                 ("titles", "11 s are missing before the last 70 s, and the music is quiet there", [(3.0, 418.0, 3.0), (429.0, dur, 14.0)], 11.0)), 5):
        sound = heard.copy()
        if name == "titles":
            sound[n_of(418.0):] = (0.25 * me + 1.2 * cz)[n_of(418.0):]
        good, bad = put(name, me, sound, parts)
        old, _ctx = solve(good, bad, start=True)
        r, ctx = solve(good, bad, start=True, edges=True)
        ref = r.verification.reference
        found = ref.limits.get("stray") or [{}]
        c.check(f"D{k}.1 {what}: single places say that it fits everywhere, the edges say that it does not", old.status == sync.STATUS_VERIFIED and r.status == sync.STATUS_UNVERIFIED and ref.reason == "jump"
                and len(found) == 1 and abs(found[0].get("by", 0) - by) < 0.02 and "stray.found" in ctx.codes, f"{old.status} {r.status} {ref.reason} {found}")
        ctx = Counted()
        pair = dub.Pair.read(ctx, good, bad)
        s = dub.measure(ctx, pair, dub.pick_reference(pair.tracks_good, pair.tracks_dub), [0])
        m = align.Map.from_dict(s["whole"]["tracks"][0]["map"]) if s.get("parts") else None
        c.check(f"D{k}.2 so the whole films are listened to, and both parts are where they belong", s["status"] == sync.STATUS_VERIFIED and m is not None and len(m.parts) == 2
                and all(abs(p.delay - x[2]) < 0.004 for p, x in zip(m.parts, parts)) and abs(m.parts[0].b - parts[0][1]) < 2.5, f"{s['status']} {s['message']} {m and [(p.a, p.b, p.delay) for p in m.parts]}")
    other = np.resize(M.music(308), n)
    for k, (name, what) in enumerate((("quiet", "a quiet beginning and end"), ("logo", "other music at the beginning and under the titles"), ("loop", "two bars that are repeated all the time"),
                                      ("talk", "only speech at the beginning and at the end")), 7):
        film, sound = me.copy(), heard.copy()
        for a, b in ((0, n_of(70.0)), (n - n_of(80.0), n)):
            if name == "quiet":
                film[a:b] = 0.002 * rng.standard_normal(b - a)
                sound[a:b] = film[a:b]
            elif name == "logo":
                film[a:b], sound[a:b] = other[a:b], other[::-1][a:b]
            elif name == "loop":
                film[a:b] = np.resize(M.music(309, 3.7)[:n_of(3.7)], b - a)
                sound[a:b] = 0.6 * film[a:b] + 1.2 * cz[a:b]
            else:
                film[a:b] *= 0.02
                sound[a:b] = 0.6 * film[a:b] + 1.2 * cz[a:b]
        good, bad = put(name, film, sound, [(2.0, dur, 2.0)])
        r, ctx = solve(good, bad, start=True, edges=True)
        c.check(f"D{k} {what}, and a jingle every 37 s: nothing to object to", r.status == sync.STATUS_VERIFIED and "stray.look" in ctx.codes and "stray.found" not in ctx.codes and abs(r.delay - 2.0) < 0.003,
                f"{r.status} {r.delay} {r.verification.reference.limits.get('stray')}")
    for x in os.listdir(folder):
        os.remove(os.path.join(folder, x))


def main():
    a = args(__doc__)
    c = Checker("t52_start")
    units(c)
    edges(c, a.work)
    d = ensure_sync_media(a.work)
    path = lambda n: os.path.join(d, n + ".mkv")     # noqa: E731
    for n, (g, b, tempo, src, speed, fps) in enumerate(CASES, 1):
        good, bad = path(g), path(b)
        want = exact_delay(good, bad, src, speed)
        r, ctx = solve(good, bad, fps, start=True)
        old, slow = solve(good, bad, fps)
        c.check(f"B{n}.1 {b}{' (frame rates unknown)' if fps is None and tempo != 1 else ''}: speed {tempo:.6f}, delay {want:+.4f} s within 2 ms, verified",
                r.status == sync.STATUS_VERIFIED and r.source == "start" and abs(r.tempo - tempo) < 1e-9 and abs(r.delay - want) < 0.002 and all(x.ok for x in r.added),
                f"{r.status} {r.source} {r.tempo} {r.delay} {[x.to_dict() for x in r.added]}"[:300])
        c.check(f"B{n}.2 {b}: no radar, much less read ({ctx.seconds:.0f} × {slow.seconds:.0f} s)",
                not any(x.startswith(("radar", "prescan")) for x in ctx.codes) and "start.found" in ctx.codes and ctx.seconds < (0.8 if old.source == "prescan" else 0.6) * slow.seconds)
        c.check(f"B{n}.3 {b}: without the option as before, the same answer ({old.source})", old.source in ("radar", "prescan") and old.status == r.status
                and abs(old.tempo - r.tempo) < 1e-9 and abs(old.delay - r.delay) < 0.003 and not any(x.startswith("start") for x in slow.codes), f"{old.source} {old.delay} × {r.delay}")

    cut, one = path("bad_cut"), path("bad_one")
    r, asked = solve(path("good_2398"), cut, start=True)
    old, _ = solve(path("good_2398"), cut)
    c.check("C1 another cut: what a few places say does not hold over the whole film, the radar decides as before", r.status == old.status != sync.STATUS_VERIFIED and r.source != "start"
            and any(x.startswith("radar") for x in asked.codes), f"{r.status} {old.status} {r.source}")
    r, ctx = solve(path("good_2398"), cut, start=True, radar=False)
    c.check("C2 the same when the whole films are read afterwards: not verified and no radar", r.status in (sync.STATUS_UNVERIFIED, sync.STATUS_REFUSED_PARTS)
            and not any(x.startswith("radar") for x in ctx.codes) and ctx.seconds < 0.7 * asked.seconds, f"{r.status} {ctx.seconds:.0f} × {asked.seconds:.0f}")
    ff = [media_tool("ffmpeg"), "-v", "error", "-y", "-i", os.path.join(d, "good_en.wav")]
    made = {}
    for name, af in (("far75", "adelay=75000"), ("far150", "adelay=150000"), ("other", "areverse")):
        made[name] = os.path.join(d, f"t52_{name}.mka")
        if not os.path.exists(made[name]):
            subprocess.run(ff + ["-af", af, "-c:a", "ac3", "-b:a", "384k", "-metadata:s:a:0", "language=eng", made[name]], check=True, env=media_env())
    r, ctx = solve(path("good_2398"), made["far75"], start=True)
    c.check("C3 a dub 75 s from its place is found", r.source == "start" and r.status == sync.STATUS_VERIFIED and abs(r.delay + 75.0) < 0.02, f"{r.source} {r.status} {r.delay}")
    r, ctx = solve(path("good_2398"), made["far150"], start=True)
    old, _ = solve(path("good_2398"), made["far150"])
    c.check("C4 a dub 150 s from its place is not looked for so far away: the radar answers as before", "start.none" in ctx.codes and r.source == old.source == "radar"
            and r.status == old.status and r.delay == old.delay, f"{r.source} {r.status} {r.delay} × {old.status} {old.delay}")
    r, ctx = solve(path("good_2398"), made["other"], start=True, radar=False)
    c.check("C5 another film: nothing is found, and it is said", r.status == sync.STATUS_REFUSED_PARTS and r.tempo is None and "start.none" in ctx.codes, f"{r.status} {r.tempo}")

    ctx = Counted()
    pair = dub.Pair.read(ctx, path("good_2398"), one)
    s = dub.measure(ctx, pair, dub.pick_reference(pair.tracks_good, pair.tracks_dub), [pair.tracks_dub["audio"][1]["idx"]])
    c.check("C6 the page of dubs measures this way: verified, nothing but single places read", s["status"] == sync.STATUS_VERIFIED and "start.found" in ctx.codes
            and not any(x.startswith(("radar", "whole")) for x in ctx.codes) and abs(s["delay"] - exact_delay(path("good_2398"), one, 2.5, 1.0)) < 0.002, str(s["status"]))
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
