"""t19 – lossless repair of an added dub that drifts or jumps (0.35.0-dev.9, make_dub_media.py): silent frames put in and frames
left out in quiet places, every other frame stays the same, the finished track is measured again. Also over the original of the
dub's own file when the good film has another mix. What must not be repaired: a jump over a second (another cut), another
format than AC-3 / E-AC-3, a track that would not fit in the end. The desktop app then makes the film."""
import os
import shutil

import numpy as np

from tfcheck import REPO, Checker, args, cli, ensure_dub_media, load_suite, make_app
from t18_added import measured


def packets(ctx, path, idx, tmp):
    from trackforge_core.gap import _packets
    return [(s, h) for _t, s, h in _packets(ctx, path, [idx], tmp)[idx]]


def planning(c):
    """The plan itself: places of the frames for a known curve."""
    from trackforge_core.repair import FRAME_S, layout, parts_of, plan
    rng = np.random.default_rng(1)
    n = 20000                                              # 10.7 minutes
    t = np.arange(n) * FRAME_S
    level = rng.uniform(-35, -20, n)
    quiet = np.arange(150, n, 700)
    for q in quiet:
        level[q:q + 20] = -75

    def far(times, shift):
        """How far the frames are from their place (s) and the places."""
        sync, p = plan(times, level[:len(times)], shift)
        out = sync + p * FRAME_S
        return np.abs(out - times - shift(times + FRAME_S / 2)), p
    off, p = far(t, lambda u: np.zeros(len(u)) - 1.256)
    c.check("A1 a constant offset: no change, the rest under 2 ms", off.max() <= 0.0021 and set(np.diff(p)) == {1}, f"{off.max()}")
    off, p = far(t, lambda u: np.interp(u, [0, t[-1]], [0.265, 0.150]))
    off2, p2 = far(t + 1.256, lambda u: np.zeros(len(u)) - 1.0)
    c.check("A1 the same when the dub begins later in its file", off2.max() <= 0.0021 and p2[0] == 8 and set(np.diff(p2)) == {1}, f"{off2.max()} {p2[0]}")
    where = np.nonzero(np.diff(p) != 1)[0]
    c.check(f"A2 a drift of 115 ms: {len(where)} frames in or out, all in quiet places, never further than 32 ms", 3 <= len(where) <= 5
            and off.max() <= 0.032 and all(min(level[w - 1:w + 3]) < -70 for w in where), f"{where} {off.max()}")
    off, p = far(t, lambda u: np.where(np.asarray(u) < 300, -0.1, 0.2))
    where = np.nonzero(np.diff(p) != 1)[0]
    c.check("A3 a jump of 300 ms: one change of 9 or 10 frames within a second", len(where) == 1 and p[where[0] + 1] - p[where[0]] in (10, 11)
            and abs(where[0] * FRAME_S - 300) < 1.0, f"{where} {np.diff(p)[where]}")
    gap = t.copy()
    gap[9000:] += 0.500                                   # a hole in the container (not in the frames)
    off, p = far(gap, lambda u: np.zeros(len(u)))
    keep, first = layout(p)
    c.check("A4 a hole of half a second in the container is filled with 16 silent frames", keep.count(-1) in (15, 16) and first == 0 and off.max() < 0.02,
            f"{keep.count(-1)} {off.max()}")
    keep, first = layout(np.array([-2, -1, 0, 1, 4, 5, 5, 6]))
    c.check("A5 frames before the beginning are left out, holes get silence, two frames in one place are one", (keep, first) == ([2, 3, -1, -1, 4, 5, 7], 0),
            f"{keep} {first}")
    pts = [(4.0 * i, o) for i, o in enumerate([0.0] * 20 + [0.3] * 2 + [0.0] * 20 + [0.06] * 20)]
    c.check("A6 two wrong places in the middle are no jump, 60 ms for the rest of the film is", [len(x) for x in parts_of(pts)] == [40, 20],
            str([len(x) for x in parts_of(pts)]))


def main():
    a = args(__doc__)
    c = Checker("t19_repair")
    d = ensure_dub_media(a.work)
    m = lambda n: os.path.join(d, n + ".mkv")   # noqa: E731
    outd = os.path.join(a.work, "t19")
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(outd)
    planning(c)

    from trackforge_core.context import Ctx
    from trackforge_core.measure import Model, Track, measure_anchor
    ctx = Ctx()
    late = os.path.join(outd, "d_late.mkv")               # the Czech track begins 0.5 s later in its file
    ctx.run([ctx.tools.mkvmerge, "-q", "-o", late, "--sync", "2:500", m("d_drift")])
    paths = lambda n: late if n == "d_late" else m(n)   # noqa: E731
    for n, (g, b, via, inside) in enumerate((("g_same", "d_drift", "direct", None), ("g_same", "d_late", "direct", None), ("g_mix", "d_drift", "dub_file", None),
                                             ("g_same", "d_jumps", "direct", (110, 235)), ("g_mix", "d_jumps", "dub_file", (110, 235)),
                                             ("g_little", "d_drift", "dub_file", None))):      # the good film says that it drifts, but too little for the repair
        out = os.path.join(outd, f"{g}_{b}")
        rc, r, err = cli("solve", m(g), paths(b), "--add", "2", "--repair", out)
        t = (r.get("added_tracks") or [{}])[0] if r else {}
        tag = f"B{n} {g} + {b}"
        if not c.check(f"{tag}: repaired and verified, {via}", rc == 0 and r["status"] == "verified" and t.get("repaired") and t["via"] == via
                       and r["verification"]["passed"], f"{err[-300:]} {str(t)[:300]}"):
            continue
        off = []
        for x in np.linspace(5, 330, 30):
            p = measure_anchor(ctx, Track(m("g_same"), 1, 2, "eng"), Track(t["path"], 0, 2, "cze"), Model(1.0, t["delay_ms"] / 1000), x, 12.0, same_lang=False)
            if p.counted and p.offset is not None and not (inside and any(abs(x + 6 - j) < 8 for j in inside)):
                off.append(p.offset)
        worst = max(map(abs, off), default=9)
        c.check(f"{tag}: against the good film worst {worst * 1000:.0f} ms of {len(off)} places", len(off) >= 20 and worst <= 0.030, str(off))
        old, new = packets(ctx, paths(b), 2, outd), packets(ctx, t["path"], 0, outd)
        k = extra = 0
        for p in new:
            try:
                k = old.index(p, k, k + 60) + 1        # (digital silence at the end of the film looks like our frames)
            except ValueError:
                extra += 1
        c.check(f"{tag}: every other frame is the same and in order, {t['inserted']} silent in, {t['dropped']} out", extra == t["inserted"]
                and t["edits"] and abs(len(new) - len(old) - t["inserted"] + t["dropped"]) <= 60, f"{extra} {len(old)} {len(new)}")
        if inside:
            c.check(f"{tag}: the changes are at the jumps ({', '.join(str(e['t']) for e in t['edits'])} s)", len(t["edits"]) == 2
                    and all(abs(e["t"] - j) <= 1.0 for e, j in zip(t["edits"], inside)), str(t["edits"]))
        else:
            c.check(f"{tag}: the changes are in quiet places", all(e["level"] < -55 for e in t["edits"]), str(t["edits"]))
        c.check(f"{tag}: nothing else is left in the folder", os.listdir(out) == ["track_2_repaired.mka"], str(os.listdir(out)))

    for n, (b, code) in enumerate((("d_cut", "cut"), ("d_aac", "format")), 6):
        out = os.path.join(outd, b)
        rc, r, err = cli("solve", m("g_same"), m(b), "--add", "2", "--repair", out)
        t = (r.get("added_tracks") or [{}])[0] if r else {}
        c.check(f"B{n} {b}: not repaired ({code}), stays unverified, no file", rc == 0 and r["status"] == "unverified" and t.get("repair_error") == code
                and not t["repaired"] and os.listdir(out) == [], f"{err[-300:]} {str(t)[:300]} {os.listdir(out)}")
    # 0.35.0-dev.13: the place of a jump where the film has only speech
    for n, (g, b, found) in enumerate((("g_faint", "d_faint", True), ("g_talk", "d_talk", False)), 8):
        out = os.path.join(outd, b)
        rc, r, err = cli("solve", m(g), m(b), "--add", "2", "--repair", out)
        t = (r.get("added_tracks") or [{}])[0] if r else {}
        at = [e["t"] for e in t.get("edits") or []]
        if found:
            c.check(f"B{n} {b}: quiet music under the speech, the jump at 160 s is found ({at})", rc == 0 and r["status"] == "verified" and t["ok"]
                    and not t["unsure"] and len(at) == 1 and abs(at[0] - 160) <= 2.0, f"{err[-300:]} {str(t)[:400]}")
        else:
            u = (t.get("unsure") or [{}])[0]
            c.check(f"B{n} {b}: nothing but speech, the stretch {u.get('from')}–{u.get('to')} s is reported and the result is not verified", rc == 0
                    and r["status"] == "unverified" and not r["verification"]["passed"] and t["repaired"] and not t["ok"] and len(t["unsure"]) == 1
                    and 138 <= u["from"] <= 156 and 164 <= u["to"] <= 198 and abs(u["jump"] + 0.4) < 0.02 and os.path.isfile(t["path"]), f"{err[-300:]} {str(t)[:400]}")
    from trackforge_core import repair
    from trackforge_core.repair import RepairError, jump_between
    # a place measured on the long piece (45 s) may say the offset before a jump although its middle is behind it
    x, y = repair.read_sounds(ctx, [(Track(m("g_talk"), 1, 2, "eng"), None), (Track(m("d_talk"), 2, 2, "cze"), None)], outd, keep=True)
    points = [z for z in repair.curve(ctx, x, y, -1.256, False)[0] if not 148 < z[0] < 188]
    before = float(np.median([o for t, o in points if t < 148]))
    points = sorted(points + [(t, before) for t in (150.0, 154.0, 158.0, 162.0, 166.0, 170.0)])
    found = repair.wanted(x, y, -1.256, points, False)[1]
    for z in (x, y):
        os.remove(z.pcm)
    c.check(f"B9 places of the long piece behind the jump do not move the stretch: {found[0][3]:.1f}–{found[0][4]:.1f} s, the jump is at 160", len(found) == 1
            and found[0][3] <= 160 <= found[0][4], str(found))
    pts = [(x / 2, 0, 2.0) for x in range(40)] + [(x / 2, 1, 2.0) for x in range(100, 140)]
    more = sorted(pts + [(30.0 + x, 0, 8.0) for x in range(6)] + [(33.0, 0, 2.0), (34.5, 0, 2.0), (40.0, 0, 2.0), (41.0, 1, 2.0)])
    thin = sorted(pts + [(20.5, 0, 2.0), (22.0, 0, 2.0), (23.5, 0, 2.0)])
    c.check("A7 the thin end of a row does not count (chance matches just after a jump)", jump_between(thin, 10.0, 60.0)[0] <= 20.5, str(jump_between(thin, 10.0, 60.0)))
    c.check("A7 chance matches here and there do not move the borders", jump_between(pts, 10.0, 60.0) == (19.5, 50.0)
            and jump_between(more, 10.0, 60.0) == (19.5, 50.0) and jump_between([(5.0, 0, 2.0)], 1.0, 9.0) == (1.0, 9.0), str(jump_between(more, 10.0, 60.0)))
    real, detail = repair.plan, ""
    repair.plan = lambda times, level, shift: (0.0, np.arange(len(times)) + 8)        # a wrong plan: 256 ms late everywhere
    try:
        repair.repair_track(ctx, Track(m("g_same"), 1, 2, "eng"), Track(m("d_drift"), 2, 2, "cze"), -1.256, outd)
    except RepairError as e:
        detail = e.code
    finally:
        repair.plan = real
    c.check("B8 a track that does not fit when measured again is not used", detail == "check", detail)

    # ------------------------------------------------------------------------- C: the desktop app
    suite = load_suite(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new")
    for name, g, b in (("jumps", "g_mix", "d_jumps"), ("drift", "g_same", "d_drift")):
        app = make_app(suite)
        app.save_config = lambda *x: None
        tg, tb = app.get_tracks(m(g)), app.get_tracks(m(b))
        out = os.path.join(outd, name + ".mkv")
        ok = app.analyze_and_mux_pair(m(g), m(b), out, 1, 1, 10, "Klasický", list(tg["audio"]), True, [t for t in tb["audio"] if t["idx"] == 2], False,
                                      [], tg["mkv_v"], interactive=False)
        log = "\n".join(app._lines)
        off = [x for x in measured(ctx, m("g_same"), out, 2, 360.0) if abs(x) < 0.1] if ok is True else []
        c.check(f"C {name}: the film is made and the dub fits (worst {max(map(abs, off), default=9) * 1000:.0f} ms of {len(off)} places)",
                ok is True and len(off) >= 8 and max(map(abs, off)) <= 0.030, f"{ok} {off}\n{log[-1500:]}")
        tags = ctx.run([ctx.tools.ffprobe, "-v", "error", "-show_entries", "format_tags:stream_tags=language", "-of", "default=nw=1", out]) if ok is True else ""
        c.check(f"C {name}: the log and the tag say it was repaired, the language is kept", "opravena bez převodu" in log and "repaired" in tags
                and "AUDIO_SYNC_CHECK=verified" in tags and "language=cze" in tags, tags)
    app = make_app(suite)
    app.save_config = lambda *x: None
    tg, tb = app.get_tracks(m("g_talk")), app.get_tracks(m("d_talk"))
    out = os.path.join(outd, "talk.mkv")
    ok = app.analyze_and_mux_pair(m("g_talk"), m("d_talk"), out, 1, 1, 10, "Klasický", list(tg["audio"]), True, [t for t in tb["audio"] if t["idx"] == 2], False,
                                  [], tg["mkv_v"], interactive=False)
    log = "\n".join(app._lines)
    c.check("C talk: the batch makes no film of a guess, the log says what to listen to", ok is False and not os.path.exists(out)
            and "poslechněte si: 0:02:" in log and "není ověřená celá" in log, log[-1500:])
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
