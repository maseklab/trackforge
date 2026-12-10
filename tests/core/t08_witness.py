"""t08 – the witness of DTS cores (0.35.0-dev.3, CLAUDE.md 8.6): which track is out of sync when the separate core has
the same sound as the core inside DTS-HD, but at another time. Units (the shift by segments in the proof, the choice of
the witness, the decision, the confirmation, the check of a shifted track) and the measurement on synthetic files with
a known answer (tests/synthetic/make_witness_media.py). No DTS sample needed – t05 goes the whole way with one."""
import json
import os
import sys

from tfcheck import Checker, args, ensure_witness_media

from trackforge_core.context import Ctx
from trackforge_core.dts import compare_core, find_shift, verdict, witness
from trackforge_core.dts.merge import _same_packets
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
        c.update(found_pct=100.0, shift_ms=None, segments=[], cover_pct=100.0)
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
    c = Checker("t08_witness")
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

    # --- U6: which shift belongs to a place ---------------------------------------------------------------------------
    sg = [{"start": 0.5, "end": 40.0, "shift_ms": 0.0}, {"start": 40.02, "end": 99.0, "shift_ms": -10.7}]
    got = [witness.expected_at(sg, t, 20.0) for t in (0.0, 15.0, 25.0, 41.0, 80.0)]
    c.check("U6 a place gets the shift of its segment, a place over the border none", got == [0.0, 0.0, None, -10.7, -10.7], str(got))

    # --- U7: choice of the witness ------------------------------------------------------------------------------------
    st = [stream(0, "dts", "eng", 6, profile="DTS-HD MA"), stream(1, "dts", "eng", 6, profile="DTS"),
          stream(2, "ac3", "cze", 6), stream(3, "ac3", "eng", 2), stream(4, "ac3", "eng", 6, title="Director's commentary"),
          stream(5, "eac3", "eng", 6), stream(6, "dts", "eng", 2), stream(7, "ac3", "eng", 6, comment=1),
          stream(8, "ac3", "eng", 6, title="Audio description")]
    w1 = witness.choose_witness(st, pair())
    w2 = witness.choose_witness([s for s in st if s["index"] != 5], pair())
    w3 = witness.choose_witness([s for s in st if s["index"] not in (3, 5)], pair())
    w4 = witness.choose_witness(st, pair(lang="und"))
    w5 = witness.choose_witness(st, pair(), pairs=[pair(hd=5, core=3)])
    c.check("U7 witness: same language, 5.1 first, not a commentary / description (flag or title), not DTS when there is "
            "another, never a track of a pair, none for an unknown language",
            [x["index"] if x else None for x in (w1, w2, w3, w4, w5)] == [5, 3, 6, None, 6],
            str([x["index"] if x else None for x in (w1, w2, w3, w4, w5)]))

    # --- U8: the decision ---------------------------------------------------------------------------------------------
    const69 = [{"start": 0.0, "end": DUR, "shift_ms": 69.0}]
    pl = [place(t, -5.3, 63.7) for t in (5, 15, 25, 35, 45, 55, 65, 75)]
    d1 = witness.decide(pl, const69, window=WINDOW)
    pl = [place(t, -5.3, 5.4) for t in (5, 15, 25, 35, 45, 55, 65, 75)]
    d2 = witness.decide(pl, [{"start": 0.0, "end": DUR, "shift_ms": 10.7}], window=WINDOW)
    pl = [place(t, 0.0, 10.7) for t in (5, 15, 25, 35, 45, 55, 65, 75)]
    d3 = witness.decide(pl, [{"start": 0.0, "end": DUR, "shift_ms": 10.7}], window=WINDOW)
    gap = [{"start": 0.0, "end": GAP_AT, "shift_ms": 0.0}, {"start": GAP_AT + F, "end": DUR, "shift_ms": -10.7}]
    pl = [place(t, -5.3, -5.3) for t in (5, 15, 25, 35)] + [place(t, -5.3, -16.0) for t in (55, 65, 75, 85)]
    d4 = witness.decide(pl, gap, window=WINDOW)
    pl = [place(t, -5.3, 63.7 if t < 40 else 30.0) for t in (5, 15, 25, 35, 45, 55, 65, 75)]
    d5 = witness.decide(pl, const69, window=WINDOW)
    pl = [place(t, -5.3, 63.7) for t in (5, 15, 25, 35)] + [place(t, None, 63.7) for t in (45, 55, 65, 75)]
    d6 = witness.decide(pl, const69, window=WINDOW)
    pl = [place(t, 63.7, -5.3) for t in (5, 15, 25, 35, 45, 55, 65, 75)]
    d7 = witness.decide(pl, [{"start": 0.0, "end": DUR, "shift_ms": -69.0}], window=WINDOW)
    pl = [place(t, -5.3, -5.3) for t in (5, 15, 25, 35)] + [place(t, -16.0, -5.3) for t in (55, 65, 75, 85)]
    d8 = witness.decide(pl, [{"start": 0.0, "end": GAP_AT, "shift_ms": 0.0}, {"start": GAP_AT, "end": DUR, "shift_ms": 10.7}],
                        window=WINDOW)
    got = [(d["decision"], d["reason"]) for d in (d1, d2, d3, d4, d5, d6, d7, d8)]
    want = [("remove_core", None), (None, "witness_unclear"), ("remove_core", None), ("remove_core", None),
            (None, "witness_unreliable"), (None, "witness_few_points"), ("shift_hd", None), (None, "hd_segments")]
    c.check("U8 decision: constant +69 ms → remove the core; +10.7 ms with an unknown offset of the witness → unclear; "
            "with offset 0 → remove; a missing frame with the offset measured where both agree → remove; places that do "
            "not repeat the proof → unreliable; 4 places → too few; the core agrees → shift DTS-HD; DTS-HD with a gap → "
            "no constant fix", got == want, str(got))
    c.check("U9 shift of DTS-HD = the shift of the proof (−69 ms), offset of the witness measured in the common part",
            d7["sync_ms"] == -69 and d4["bias_known"] and abs(d4["bias_ms"] + 5.3) < 0.01 and not d1["bias_known"],
            json.dumps([d7, d4])[:300])

    # --- U10: confirmation --------------------------------------------------------------------------------------------
    pr1 = {"hd": 0, "core": 1, "action": "remove_core"}
    pr2 = {"hd": 0, "core": 1, "action": "shift_hd", "sync_ms": -69}
    got = [witness.accepted(pr1, True), witness.accepted(pr1, False), witness.accepted(pr1, [pr1]),
           witness.accepted(pr2, [dict(pr2, sync_ms=-70)]), witness.accepted(pr2, [pr2]), witness.accepted(pr1, [pr2])]
    c.check("U10 confirmation: all (command line), none, only what the user confirmed (another shift is not confirmed)",
            got == [True, False, True, False, True, False], str(got))

    # --- U11: check of a shifted DTS-HD -------------------------------------------------------------------------------
    a0 = frames(200)
    moved = [(t - 0.069, sz, h) for t, sz, h in a0 if t - 0.069 >= 0]
    ok1 = _same_packets(a0, [(round(t, 3), sz, h) for t, sz, h in moved], 0.0055, expect=-0.069)
    ok2 = _same_packets(a0, [(round(t, 3), sz, h) for t, sz, h in moved], 0.0055, expect=-0.058)
    ok3 = _same_packets(a0, [(round(t, 3), sz, h) for t, sz, h in moved][2:], 0.0055, expect=-0.069)
    ok4 = _same_packets(a0, a0, 0.0055)
    c.check("U11 check of the result: DTS-HD moved by −69 ms passes (frames before the start left out), another shift "
            "or a missing frame inside does not", ok1[0] and not ok2[0] and not ok3[0] and ok4[0], str([ok1, ok2, ok3]))

    # --- M: measurement on synthetic files -------------------------------------------------------------------------
    d = ensure_witness_media(a.work)
    ctx = Ctx()
    runs = [("w_core69.mkv", 2, const69, "remove_core", None, "M1 core 69 ms later, witness AC-3 5.1"),
            ("w_core69.mkv", 3, const69, "remove_core", None, "M2 the same with a stereo witness"),
            ("w_core69.mkv", 4, const69, None, "witness_unclear", "M3 the witness itself 35 ms later: agrees with neither"),
            ("w_core69.mkv", 5, const69, None, "witness_few_points", "M4 a witness with another sound: no clear place"),
            ("w_hd69.mkv", 2, [{"start": 0.0, "end": DUR, "shift_ms": -69.0}], "shift_hd", None,
             "M5 DTS-HD 69 ms later: shift DTS-HD by −69 ms"),
            ("w_gap.mkv", 2, gap, "remove_core", None, "M6 a frame missing in the core (witness raw AC-3, +5.3 ms)"),
            ("w_gap.mkv", 3, gap, "remove_core", None, "M7 the same, the witness with CodecDelay (0 ms)"),
            ("w_hdgap.mkv", 2, [{"start": 0.0, "end": GAP_AT, "shift_ms": 0.0}, {"start": GAP_AT, "end": DUR, "shift_ms": 10.7}],
             None, "hd_segments", "M8 a frame missing in DTS-HD: no constant fix")]
    for fname, widx, segs_, want_dec, want_reason, label in runs:
        path = os.path.join(d, fname)
        pl = witness.measure_places(ctx, path, DUR, widx, 0, 1, points=POINTS, window=WINDOW)
        res = witness.decide(pl, segs_, window=WINDOW)
        out["files"][f"{fname}[{widx}]"] = {"decision": res, "places": pl}
        c.check(f"{label}: {res['decision'] or res['reason']} (DTS-HD {res['hd_ms']} ms, core {res['core_ms']} ms, "
                f"offset of the witness {res['bias_ms']} ms{' measured' if res['bias_known'] else ''}, "
                f"{res['agree']}/{res['measured']} places)",
                (res["decision"], res["reason"]) == (want_dec, want_reason), json.dumps(res))
        if fname == "w_gap.mkv":
            want_bias = -5.33 if widx == 2 else 0.0
            c.check(f"{label}: own offset of the witness measured {res['bias_ms']} ms (expected {want_bias})",
                    res["bias_known"] and res["bias_ms"] is not None and abs(res["bias_ms"] - want_bias) < 0.5)
        if fname == "w_hd69.mkv":
            c.check(f"{label}: sync {res['sync_ms']} ms", res["sync_ms"] == -69)

    from trackforge_core.dts.proof import _ffprobe_full
    streams = _ffprobe_full(ctx, os.path.join(d, "w_core69.mkv")).get("streams", [])
    w = witness.choose_witness(streams, pair())
    c.check("M9 witness chosen in the file: AC-3 5.1 eng [2] (never the Czech [6])", w is not None and w["index"] == 2)
    cm = {"verdict": "core_shifted", "segments": const69}
    r1 = witness.assess(ctx, os.path.join(d, "w_core69.mkv"), streams, DUR, pair(), cm, points=POINTS, window=WINDOW)
    streams2 = _ffprobe_full(ctx, os.path.join(d, "w_hd69.mkv")).get("streams", [])
    cm2 = {"verdict": "core_shifted", "segments": [{"start": 0.0, "end": DUR, "shift_ms": -69.0}]}
    hd_c = frames(9000, start=0.069)
    core_c = [(t - 0.069, sz, h) for t, sz, h in hd_c]
    r2 = witness.assess(ctx, os.path.join(d, "w_hd69.mkv"), streams2, DUR, pair(), cm2, hd_c, core_c, points=POINTS,
                        window=WINDOW)
    r3 = witness.assess(ctx, os.path.join(d, "w_hd69.mkv"), streams2, DUR, pair(), cm2, hd_c, core_c[5:] + core_c[:5],
                        points=POINTS, window=WINDOW)
    r4 = witness.assess(ctx, os.path.join(d, "w_core69.mkv"), [s for s in streams if s["index"] in (0, 1, 6)], DUR, pair(),
                        cm, points=POINTS, window=WINDOW)
    got = [(r1["decision"], r1["witness"]), (r2["decision"], r2["sync_ms"], r2["drop_ms"]), (r3["decision"], r3["reason"]),
           (r4["decision"], r4["reason"])]
    c.check("M10 whole witness: remove the core [2]; shift DTS-HD −69 ms when the core is an exact copy after the shift "
            "(nothing before the start lost), else not; without a track of the same language no witness",
            got == [("remove_core", 2), ("shift_hd", -69, 0), (None, "shift_unproven"), (None, "no_witness")], str(got))
    p1 = witness.proposal_of(r1)
    p2 = witness.proposal_of(r2)
    c.check("M11 proposals for the confirmation", p1 == {"hd": 0, "core": 1, "lang": "eng", "action": "remove_core", "witness": 2}
            and p2["action"] == "shift_hd" and p2["sync_ms"] == -69 and witness.proposal_of(r3) is None, str([p1, p2]))
    with open(os.path.join(a.work, "t08_witness.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1, default=str)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
