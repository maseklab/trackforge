"""t18 – checking an added dub when the simple measurement is not enough (0.35.0-dev.9, make_dub_media.py): another mix of the
original in the good film (checked over the original of the dub's own file), the same offset in the whole film (added to the
delay of that track), the picture as the referee (also with black bars and darker), and what must never pass: a dub that drifts
or jumps, a picture with another cut, clear places that say something else. The desktop app then makes the film and the result
is measured."""
import os
import shutil
import subprocess

import numpy as np

from tfcheck import REPO, Checker, args, cli, ensure_dub_media, load_suite, make_app

LATER = 1.256
CASES = [   # good, dub, status, verdict, via, own offset, relation, roles that must be there, limit of the common delay (s)
    ("g_same", "d_ok", "verified", "fits", "direct", 0.0, "sound", {"reference", "added"}),
    ("g_mix", "d_ok", "verified", "fits", "dub_file", 0.0, "sound", {"reference", "added", "added_vs_bad_ref"}),
    ("g_same", "d_offset", "verified", "offset", "direct", -0.091, "sound", {"reference", "added"}),
    ("g_mix", "d_offset", "verified", "offset", "dub_file", -0.091, "sound", {"reference", "added", "added_vs_bad_ref"}),
    ("g_same", "d_drift", "unverified", "drifts", None, 0.0, "sound", {"reference", "added"}),
    ("g_mix", "d_drift", "unverified", "drifts", None, 0.0, "sound", {"reference", "added", "added_vs_bad_ref"}),
    ("g_same", "d_jumps", "unverified", "jumps", None, 0.0, "sound", {"reference", "added"}),
    ("g_mix", "d_jumps", "unverified", "jumps", None, 0.0, "sound", {"reference", "added", "added_vs_bad_ref"}),
    ("g_same", "d_wobble", "verified", "fits", "direct", 0.0, "picture", {"reference", "picture", "added"}),
    ("p_good", "d_wobble", "verified", "fits", "direct", 0.0, "picture", {"reference", "picture", "added"}),
    ("p_cut", "d_wobble", "unverified", None, None, 0.0, "sound", {"reference", "picture"}),
    ("g_little", "d_offset", "verified", "offset", "direct", -0.091, "sound", {"reference", "added"}),
    ("g_wander", "d_ok", "verified", "fits", "dub_file", 0.0, "picture", {"reference", "picture", "added", "added_vs_bad_ref"}),
]


def measured(ctx, good, film, idx, dur):
    """Offsets of a track of the finished film against the good one (s)."""
    from trackforge_core.measure import Model, Track, measure_anchor
    out = [measure_anchor(ctx, Track(good, 1, 2, "eng"), Track(film, idx, 2, "cze"), Model(), t, 20.0, same_lang=False)
           for t in np.linspace(5, dur - 30, 12)]
    return [p.offset for p in out if p.counted and p.offset is not None]


def judgement(c):
    """The decisions themselves, with made up places."""
    from trackforge_core.added import DRIFTS, FITS, JUMPS, OFFSET, against, shape
    from trackforge_core.measure import Point, Track
    from trackforge_core.verify import RULE_ADDED, Check, _evaluate_anchors
    rng = np.random.default_rng(3)

    def check(offs):
        pts = [Point(0.03 + 0.94 * i / 59, 10.0 + 90 * i, 20.0, None if o is None else float(o), counted=o is not None) for i, o in enumerate(offs)]
        return _evaluate_anchors(Check("added", Track("g", 1), Track("b", 2), rule=RULE_ADDED), pts, 0.04, 20.0)
    wild = list(rng.uniform(-1.5, 1.5, 60))
    mostly = [0.02 if i % 4 == 0 else x for i, x in enumerate(wild)]
    c.check("B1 scattered places say nothing (another mix), also when a quarter of them fits", shape(check(wild)) is None and shape(check(mostly)) is None)
    c.check("B2 fits, offset, drift and jumps are told apart", [shape(check(x)) for x in (
        [0.01] * 60, [-0.091] * 60, list(np.linspace(0.27, 0.15, 60)), [-0.1] * 20 + [-0.3] * 20 + [0.2] * 20)] == [FITS, OFFSET, DRIFTS, JUMPS])
    c.check("B3 an offset only in one part of the film is not a constant one", shape(check([-0.1] * 30 + [None] * 30)) is None)
    c.check("B4 a quarter of the places at +20 ms does not contradict 0, but does contradict +300 ms",
            not against(check(mostly), 0.0) and against(check(mostly), 0.3))
    few = [None] * 60
    few[10], few[40] = 0.4, 0.41
    c.check("B5 two clear places that agree on +400 ms contradict 0; one alone does not", against(check(few), 0.0)
            and not against(check([0.4] + [None] * 59), 0.0))


def main():
    a = args(__doc__)
    c = Checker("t18_added")
    d = ensure_dub_media(a.work)
    m = lambda n: os.path.join(d, n + ".mkv")   # noqa: E731
    outd = os.path.join(a.work, "t18")
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(outd)

    for n, (g, b, status, verdict, via, extra, relation, roles) in enumerate(CASES, 1):
        rc, r, err = cli("solve", m(g), m(b), "--add", "2")
        tag = f"A{n} {g} + {b}"
        if not c.check(f"{tag}: {status}", rc == 0 and r and r["status"] == status, err[-300:] or str(r and (r["status"], r["message"]))[:300]):
            continue
        t = (r["added_tracks"] or [{}])[0]
        seen = {x["role"] for x in r["verification"]["checks"]}
        c.check(f"{tag}: {verdict}, {via}, own offset {extra * 1000:+.0f} ms, files by {relation}",
                t.get("verdict") == verdict and t.get("via") == via and abs(t.get("extra", 0) - extra) <= 0.002 and r["relation"] == relation
                and seen == roles, f"{t} {r['relation']} {seen}")
        if status == "verified":
            left = [x["role"] for x in r["verification"]["checks"] if not x["passed"] and not x["replaced"]]
            c.check(f"{tag}: delay {r['delay']:.4f} s, no failed check left", abs(r["delay"] + LATER) <= 0.003 and not left, f"{r['delay']} {left}")
        elif verdict:
            c.check(f"{tag}: the reason says so", r["message"]["reason"] == "added" and r["message"]["checks"][0]["verdict"] == verdict
                    and r["message"]["checks"][0]["where"] == ("own" if g == "g_mix" else "good"), str(r["message"])[:300])
    # a recording whose sound lies 300 ms beside its own picture: the picture says how the files fit together, but the dub only agrees with the other sound of its file
    rec = os.path.join(outd, "recorded.mkv")
    subprocess.run(["mkvmerge", "-q", "-o", rec, "--sync", "1:300", "--sync", "2:300", m("d_ok")], check=True)
    rc, r, err = cli("solve", m("g_wander"), rec, "--add", "2")
    c.check("A12b a dub that agrees only with a sound beside its picture is not verified by the picture", rc == 0 and r and r["status"] == "unverified" and [x["passed"] for x in r["verification"]["checks"] if x["role"] == "picture"] == [True]
            and not r["added_tracks"][0]["via"], err[-300:] or str(r and (r["status"], r["added_tracks"], [(x["role"], x["passed"], x["median"]) for x in r["verification"]["checks"]])))
    rc, r, err = cli("solve", m("g_same"), rec, "--add", "2")
    c.check("A12c where the dub can be measured in the good film, it is put into its place", rc == 0 and r and r["status"] == "verified" and abs(r["delay"] + r["added_tracks"][0]["extra"] + LATER + 0.3) <= 0.003,
            err[-300:] or str(r and (r["status"], r["delay"], r["added_tracks"])))
    rc, r, _e = cli("verify", m("g_mix"), m("d_ok"), "--tempo", "1", "--delay", str(-LATER), "--add", "2")
    c.check("A13 verify over the original of the dub's own file", rc == 0 and r["passed"] and r["added_tracks"][0]["via"] == "dub_file")
    rc, r, _e = cli("verify", m("g_same"), m("d_offset"), "--tempo", "1", "--delay", str(-LATER), "--add", "2")
    c.check("A14 verify of a given delay does not pass when the track needs another one", rc == 0 and not r["passed"]
            and abs(r["added_tracks"][0]["extra"] + 0.091) < 0.002, str(r and r["added_tracks"]))

    # the delay of the picture and a dub 40 ms later than its picture: it gets the 40 ms, though it would be within the limit
    from trackforge_core.added import judge
    from trackforge_core.context import Ctx
    from trackforge_core.measure import Model, Track
    ctx, dur = Ctx(), 360.0
    pair = Track(m("g_same"), 1, 2, "eng"), Track(m("d_ok"), 1, 2, "eng"), Track(m("d_ok"), 2, 2, "cze"), None, Model(1.0, -LATER - 0.04), dur, dur + LATER
    small, picture = judge(ctx, *pair)[0], judge(ctx, *pair, refine=True)[0]
    c.check("A15 a small offset is kept after a measurement by sound and added after one by the picture", small.ok and small.extra == 0.0
            and picture.ok and abs(picture.extra - 0.04) < 0.002, f"{small} {picture}")
    judgement(c)

    # ------------------------------------------------------------------------- C: the desktop app
    suite = load_suite(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new")

    def make(g, b, name):
        app = make_app(suite)
        app.save_config = lambda *x: None
        tg, tb = app.get_tracks(m(g)), app.get_tracks(m(b))
        out = os.path.join(outd, name + ".mkv")
        ok = app.analyze_and_mux_pair(m(g), m(b), out, 1, 1, 10, "Klasický", list(tg["audio"]), True, [t for t in tb["audio"] if t["idx"] == 2], False,
                                      [], tg["mkv_v"], interactive=False)
        return ok, out, "\n".join(app._lines)
    for name, g, b, said, method in (("mix", "g_mix", "d_ok", "přes originál ze svého souboru", "dub_file"),
                                     ("mix_offset", "g_mix", "d_offset", "přičítám -91 ms", "dub_file,offset"),
                                     ("offset", "g_same", "d_offset", "přičítám -91 ms", "offset"),
                                     ("picture", "p_good", "d_wobble", "POSUN SOUBORŮ POTVRZEN", "picture"), ("plain", "g_same", "d_ok", "přímo proti", "")):
        ok, out, log = make(g, b, name)
        off = measured(ctx, m("g_same"), out, 2, 360.0) if ok else []
        c.check(f"C {name}: the film is made and the dub is in sync (worst {max(map(abs, off), default=9) * 1000:.1f} ms of {len(off)} places)",
                ok is True and len(off) >= 8 and max(map(abs, off)) <= 0.003, f"{ok} {off}\n{log[-600:]}")
        c.check(f"C {name}: the log says how", said in log, log[-900:])
        tags = ctx.run([ctx.tools.ffprobe, "-v", "error", "-show_entries", "format_tags", "-of", "default=nw=1", out]) if ok else ""
        got = next((x.split("=", 1)[1].strip() for x in tags.splitlines() if x.upper().startswith("TAG:AUDIO_SYNC_METHOD=")), "")
        c.check(f"C {name}: tags verified, method '{method}'", "AUDIO_SYNC_CHECK=verified" in tags and got == method, tags)
    for name, b, said in (("cut", "d_cut", "jiný sestřih"), ("aac", "d_aac", "plave")):         # what can be repaired: t19
        ok, out, log = make("g_mix", b, name)
        c.check(f"C {name}: no film, the log says why", ok is False and not os.path.exists(out) and said in log and "NESEDÍ" in log, log[-600:])
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
