"""t08 – shifted DTS cores (CLAUDE.md 8.6): the separate core has the same sound as the core inside DTS-HD, but at another
time. Units: the shift by segments in the proof, how much of the core may be missing in DTS-HD, the choice and the
findings of the control track, the proposal (always and only to remove the core), its confirmation and texts. Then the
control track measured on synthetic files with a known answer (tests/synthetic/make_control_media.py). No DTS sample
needed – t05 goes the whole way with one."""
import json
import os
import sys

from tfcheck import Checker, args, ensure_control_media

from trackforge_core import texts
from trackforge_core.context import Ctx
from trackforge_core.dts import compare_core, control, find_shift, verdict
from trackforge_core.dts.model import DtsPair, DtsTrack

F = 512 / 48000.0                     # one DTS frame
POINTS, WINDOW, DUR, GAP_AT = 10, 10.0, 100.0, 50.0


def frames(n, start=0.0, repeat_first=0):
    """Frame list of a core: (time, size, md5); the first repeat_first frames have the same content (silence)."""
    return [(start + i * F, 100 + (0 if i < repeat_first else i % 7), "sil" if i < repeat_first else f"h{i}") for i in range(n)]


def drop(lst, k):
    """The core without frame k: the following frames play one frame earlier."""
    return [(j * F, sz, h) for j, (_t, sz, h) in enumerate(lst[:k] + lst[k + 1:])]


def proof_of(hd, core):
    c = compare_core(hd, core)
    if not c["ok"]:
        c.update(find_shift(hd, core))
    else:
        c.update(found_pct=100.0, shift_ms=None, segments=[], cover_pct=100.0, not_found=0)
    c["verdict"] = verdict(c)
    return c


def place(t, hd_ms, core_ms):
    return {"t": t, "hd_ms": hd_ms, "core_ms": core_ms}


def stream(idx, codec, lang, ch, title="", profile=None, **disp):
    s = {"index": idx, "codec_type": "audio", "codec_name": codec, "channels": ch, "tags": {"language": lang}}
    if title:
        s["tags"]["title"] = title
    if profile:
        s["profile"] = profile
    s["disposition"] = disp
    return s


def pair(hd=0, core=1, lang="eng"):
    return DtsPair(hd=DtsTrack(idx=hd, lang=lang, channels=6, profile="DTS-HD MA"),
                   core=DtsTrack(idx=core, lang=lang, channels=6, profile="DTS"))


def main():
    a = args(__doc__)
    c = Checker("t08_control")
    out = {"units": {}, "files": {}}

    # --- U1–U5: the shift by segments in the proof -------------------------------------------------------------------
    hd = frames(3000, repeat_first=40)
    pr = proof_of(hd, drop(hd, 1200))
    segs = pr["segments"]
    c.check("U1 a frame missing in the core: two segments 0 ms and −10.7 ms, verdict core_segments",
            pr["verdict"] == "core_segments" and [g["shift_ms"] for g in segs] == [0.0, -10.7]
            and abs(segs[1]["start"] - 1200 * F) < 0.02, json.dumps(pr)[:400])
    pr = proof_of(hd, [(t + 0.069, sz, h) for t, sz, h in hd])
    c.check("U2 the same core 69 ms later: one segment +69 ms, verdict core_shifted (as in dev.2)",
            pr["verdict"] == "core_shifted" and pr["shift_ms"] == 69.0 and [g["shift_ms"] for g in pr["segments"]] == [69.0])
    bad = list(hd)
    bad[1500] = (bad[1500][0], 1, "x")
    pr = proof_of(hd, bad)
    c.check("U3 one frame with other bits: core_differs, no shift", pr["verdict"] == "core_differs" and pr["shift_ms"] is None)
    pr = proof_of(hd, drop(drop(hd, 900), 2000))
    c.check("U4 two missing frames: segments 0, −10.7, −21.3 ms", pr["verdict"] == "core_segments"
            and [g["shift_ms"] for g in pr["segments"]] == [0.0, -10.7, -21.3], json.dumps(pr["segments"]))
    other = [(t, sz, h + "o") for t, sz, h in hd]
    pr = proof_of(hd, other)
    c.check("U5 another track: core_differs (nothing found)", pr["verdict"] == "core_differs" and pr["found_pct"] < 5)

    lost = [(t + 0.069, 1, f"x{i}") if i in (700, 1500) else (t + 0.069, sz, h) for i, (t, sz, h) in enumerate(hd)]
    lost3 = [(t, 1, "x9") if i == 2000 else (t, sz, h) for i, (t, sz, h) in enumerate(lost)]
    p2, p3 = proof_of(hd, lost), proof_of(hd, lost3)
    c.check("U5b a shifted core with 2 frames missing in DTS-HD still counts as the same sound, with 3 it differs",
            (p2["verdict"], p2["not_found"]) == ("core_shifted", 2) and (p3["verdict"], p3["not_found"]) == ("core_differs", 3))

    # --- U6: which shift belongs to a place ---------------------------------------------------------------------------
    sg = [{"start": 0.5, "end": 40.0, "shift_ms": 0.0}, {"start": 40.02, "end": 99.0, "shift_ms": -10.7}]
    got = [control.expected_at(sg, t, 20.0) for t in (0.0, 15.0, 25.0, 41.0, 80.0)]
    c.check("U6 a place gets the shift of its segment, a place over the border none", got == [0.0, 0.0, None, -10.7, -10.7], str(got))

    # --- U7: choice of the control track---------------------------------------------------------------------------------
    st = [stream(0, "dts", "eng", 6, profile="DTS-HD MA"), stream(1, "dts", "eng", 6, profile="DTS"),
          stream(2, "ac3", "cze", 6), stream(3, "ac3", "eng", 2), stream(4, "ac3", "eng", 6, title="Director's commentary"),
          stream(5, "eac3", "eng", 6), stream(6, "dts", "eng", 2), stream(7, "ac3", "eng", 6, comment=1),
          stream(8, "ac3", "eng", 6, title="Audio description")]
    w1 = control.choose_control(st, pair())
    w2 = control.choose_control([s for s in st if s["index"] != 5], pair())
    w3 = control.choose_control([s for s in st if s["index"] not in (3, 5)], pair())
    w4 = control.choose_control(st, pair(lang="und"))
    w5 = control.choose_control(st, pair(), pairs=[pair(hd=5, core=3)])
    c.check("U7 control track: same language, 5.1 first, not a commentary / description (flag or title), not DTS when there is "
            "another, never a track of a pair, none for an unknown language",
            [x["index"] if x else None for x in (w1, w2, w3, w4, w5)] == [5, 3, 6, None, 6],
            str([x["index"] if x else None for x in (w1, w2, w3, w4, w5)]))

    # --- U8: the findings ---------------------------------------------------------------------------------------------
    const69 = [{"start": 0.0, "end": DUR, "shift_ms": 69.0}]
    const11 = [{"start": 0.0, "end": DUR, "shift_ms": 10.7}]
    minus69 = [{"start": 0.0, "end": DUR, "shift_ms": -69.0}]
    gap = [{"start": 0.0, "end": GAP_AT, "shift_ms": 0.0}, {"start": GAP_AT + F, "end": DUR, "shift_ms": -10.7}]
    hdgap = [{"start": 0.0, "end": GAP_AT, "shift_ms": 0.0}, {"start": GAP_AT, "end": DUR, "shift_ms": 10.7}]
    ts, t1, t2 = (5, 15, 25, 35, 45, 55, 65, 75), (5, 15, 25, 35), (55, 65, 75, 85)
    cases = [([place(t, -5.3, 63.7) for t in ts], const69, "agrees_hd"),
             ([place(t, -5.3, 5.4) for t in ts], const11, "unclear"),
             ([place(t, 0.0, 10.7) for t in ts], const11, "agrees_hd"),
             ([place(t, -5.3, -5.3) for t in t1] + [place(t, -5.3, -16.0) for t in t2], gap, "agrees_hd"),
             ([place(t, -5.3, 63.7 if t < 40 else 30.0) for t in ts], const69, "unreliable"),
             ([place(t, -5.3, 63.7) for t in t1] + [place(t, None, 63.7) for t in (45, 55, 65, 75)], const69, "few_points"),
             ([place(t, 63.7, -5.3) for t in ts], minus69, "agrees_core"),
             ([place(t, -5.3, -5.3) for t in t1] + [place(t, -16.0, -5.3) for t in t2], hdgap, "agrees_core")]
    res = [control.find(pl, sg_, window=WINDOW) for pl, sg_, _w in cases]
    c.check("U8 findings: plays with DTS-HD; +10.7 ms with an unknown own offset → unclear; with offset 0 → with DTS-HD; a "
            "missing frame → with DTS-HD; places that do not repeat the proof → unreliable; 4 places → too few; plays "
            "with the core (constant shift, a frame missing in DTS-HD)", [r["finding"] for r in res] == [w for *_x, w in cases],
            str([r["finding"] for r in res]))
    c.check("U9 own offset of the control track measured in the common part", res[3]["bias_known"]
            and abs(res[3]["bias_ms"] + 5.3) < 0.01 and not res[0]["bias_known"], json.dumps(res[3])[:300])

    # --- U10–U12: proposal, confirmation, texts -------------------------------------------------------------------------
    two = [stream(0, "dts", "eng", 6), stream(1, "dts", "eng", 6), stream(2, "ac3", "eng", 6)]
    core_def = [stream(0, "dts", "eng", 6), stream(1, "dts", "eng", 6, default=1)]
    cm = {"verdict": "core_shifted", "shift_ms": -69.0, "segments": minus69, "not_found": 0}
    prs = [control.proposal_of(two, pair(), cm, {"track": 2, "finding": f}) for f in
           ("agrees_hd", "agrees_core", "unclear", "few_points", "unreliable")] + \
          [control.proposal_of(two, pair(), cm, {"track": None, "finding": "no_track"}), control.proposal_of(two, pair(), cm, None)]
    c.check("U10 whatever the control track says (or without one) the proposal is the same: remove the core, never a shift "
            "of DTS-HD; no proposal for another verdict", all(x["action"] == "remove_core" and "sync_ms" not in x for x in prs)
            and control.proposal_of(two, pair(), {"verdict": "core_differs"}, None) is None
            and control.proposal_of(two, pair(), {"verdict": "ok"}, None) is None)
    x = prs[0]
    got = [control.accepted(x, True), control.accepted(x, False), control.accepted(x, [x]), control.accepted(x, [dict(x, shift_ms=-70.0)]),
           control.accepted(x, [prs[1]]), control.accepted(x, [dict(x, plays_core=True)])]
    c.check("U11 confirmation: all (command line), none, only what the user saw (another shift, finding or warning is not "
            "confirmed)", got == [True, False, True, False, False, False], str(got))
    d = control.proposal_of(core_def, pair(), cm, {"track": 2, "finding": "agrees_core"})
    notes = texts.dts_proposal_notes(d, "cs")
    seg = dict(d, shift_ms=None, plays_core=False, segments=[{"start": 0.0, "end": 1835.5, "shift_ms": 0.0},
                                                            {"start": 1835.6, "end": 4510.0, "shift_ms": -11.0}])
    c.check("U12 texts: the shift, both warnings (default track, control track plays with the core), parts with the time",
            texts.dts_proposal_text(d, "cs") == "odebrat jádro [1] – hraje o 69 ms dřív než DTS-HD"
            and [w for w, _t in notes] == [True, True] and "o 69 ms později než dosud" in notes[0][1]
            and texts.dts_proposal_text(seg, "cs") == "odebrat jádro [1] – od 30:35 hraje o 11 ms dřív než DTS-HD (do té doby stejně)"
            and [w for w, _t in texts.dts_proposal_notes(prs[0], "en")] == [False], str(notes) + texts.dts_proposal_text(seg, "cs"))

    # --- M: measurement on synthetic files -------------------------------------------------------------------------
    d = ensure_control_media(a.work)
    ctx = Ctx()
    runs = [("w_core69.mkv", 2, const69, "agrees_hd", "M1 core 69 ms later, control track AC-3 5.1"),
            ("w_core69.mkv", 3, const69, "agrees_hd", "M2 the same with a stereo control track"),
            ("w_core69.mkv", 4, const69, "unclear", "M3 the control track itself 35 ms later: plays with neither"),
            ("w_core69.mkv", 5, const69, "few_points", "M4 a control track with another sound: no clear place"),
            ("w_hd69.mkv", 2, minus69, "agrees_core", "M5 DTS-HD 69 ms later (= AC-3 made from the older core)"),
            ("w_gap.mkv", 2, gap, "agrees_hd", "M6 a frame missing in the core (raw AC-3, +5.3 ms)"),
            ("w_gap.mkv", 3, gap, "agrees_hd", "M7 the same, the control track with CodecDelay (0 ms)"),
            ("w_hdgap.mkv", 2, hdgap, "agrees_core", "M8 a frame missing in DTS-HD")]
    for fname, widx, segs_, want, label in runs:
        pl = control.measure_places(ctx, os.path.join(d, fname), DUR, widx, 0, 1, points=POINTS, window=WINDOW)
        r = control.find(pl, segs_, window=WINDOW)
        out["files"][f"{fname}[{widx}]"] = {"finding": r, "places": pl}
        c.check(f"{label}: {r['finding']} (DTS-HD {r['hd_ms']} ms, core {r['core_ms']} ms, own offset {r['bias_ms']} ms"
                f"{' measured' if r['bias_known'] else ''}, {r['agree']}/{r['measured']} places)", r["finding"] == want, json.dumps(r))
        if fname == "w_gap.mkv":
            want_bias = -5.33 if widx == 2 else 0.0
            c.check(f"{label}: own offset measured {r['bias_ms']} ms (expected {want_bias})",
                    r["bias_known"] and r["bias_ms"] is not None and abs(r["bias_ms"] - want_bias) < 0.5)

    from trackforge_core.dts.proof import _ffprobe_full
    path = os.path.join(d, "w_core69.mkv")
    streams = _ffprobe_full(ctx, path).get("streams", [])
    cm = {"verdict": "core_shifted", "segments": const69}
    r1 = control.assess(ctx, path, streams, DUR, pair(), cm, points=POINTS, window=WINDOW)
    r2 = control.assess(ctx, path, [s for s in streams if s["index"] in (0, 1, 6)], DUR, pair(), cm, points=POINTS, window=WINDOW)
    c.check("M9 whole: the control track chosen in the file (AC-3 5.1 eng [2], never the Czech [6]); without a track of the "
            "same language none", [(r["finding"], r["track"]) for r in (r1, r2)] == [("agrees_hd", 2), ("no_track", None)],
            str([(r["finding"], r["track"]) for r in (r1, r2)]))
    with open(os.path.join(a.work, "t08_control.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
