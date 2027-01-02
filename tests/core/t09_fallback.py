"""t09 – choice of tracks for the AC3/EAC3 fallback (0.35.0-dev.4) without media: DTS-HD MA whose bit rate comes from
the BPS tag (statistics written by mkvmerge) used to look like a lossy DTS core, so no fallback was made; a commentary
in AC3 blocked the fallback of its language. Units of the desktop app and of the core (main track of a language).
The frozen desktop app 0.35.0-dev.1 is only used to show the intentional change (A0)."""
import os
import sys

from tfcheck import REPO, Checker, args, load_suite, make_app, ref_legacy

from trackforge_core import fallback, roles


def aud(idx, codec, br, ch=6, lang="eng", title="", comm=0, ad=0):
    return {"idx": idx, "mkv_id": idx, "lang_raw": lang, "title_raw": title, "channels": ch, "bit_rate": br,
            "codec": codec, "bit_rate_est": 0, "is_default": 0, "is_ad": ad, "is_comm": comm}


def mkv(*tracks):
    """mkvmerge -J: (id, codec name, codec id)"""
    return {"tracks": [{"id": i, "type": "audio", "codec": n, "properties": {"codec_id": cid}} for i, n, cid in tracks]}


MA = ("DTS-HD Master Audio", "A_DTS")


def main():
    a = args(__doc__)
    c = Checker("t09_fallback")
    app = make_app(load_suite(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new"))
    pick = lambda tr, info: [t["idx"] for t in app.ac3_fallback_candidates(tr, info)]  # noqa: E731

    ma = aud(1, "dts", 4437000, 8)
    ref = ref_legacy(a)
    if ref:
        old = make_app(load_suite(ref, "tf_ref"))
        c.check("A0 frozen app 0.35.0-dev.1: DTS-HD MA with a BPS tag was taken as lossy (the fixed bug)",
                old.is_lossless_or_hd_audio(ma, "A_DTS") is False)
    else:
        c.skip("A0 frozen app", "not available (--ref)")
    c.check("A1 DTS-HD MA 7.1 with a BPS tag (4437 kbit/s) and mkvmerge name = fallback", pick([ma], mkv((1,) + MA)) == [1])
    c.check("A2 the same only by the bit rate (no mkvmerge info) = fallback", pick([ma], None) == [1])
    c.check("A3 DTS without a bit rate (no tag) = fallback, as before", pick([aud(1, "dts", 0)], None) == [1])
    c.check("A4 DTS core 1509 kbit/s = no fallback", pick([aud(1, "dts", 1509000)], mkv((1, "DTS", "A_DTS"))) == [])
    c.check("A5 DTS 768 kbit/s = no fallback", pick([aud(1, "dts", 768000)], None) == [])
    c.check("A6 DTS-HD High Resolution (by mkvmerge name, 2046 kbit/s) = fallback",
            pick([aud(1, "dts", 2046000)], mkv((1, "DTS-HD High Resolution Audio", "A_DTS"))) == [1])

    comm = aud(2, "ac3", 448000, 6, title="English commentary", comm=1)
    c.check("B1 an English commentary in AC3 does not block the fallback of English DTS-HD", pick([ma, comm], mkv((1,) + MA)) == [1])
    c.check("B2 a commentary only by its name (no flag) does not block it either",
            pick([ma, aud(2, "ac3", 192000, 2, title="Director's commentary")], mkv((1,) + MA)) == [1])
    c.check("B3 an English AC3 main track = the language already has AC3, no fallback",
            pick([ma, aud(2, "ac3", 640000)], mkv((1,) + MA)) == [])
    c.check("B4 a Czech AC3 does not block English", pick([ma, aud(2, "ac3", 448000, lang="cze")], mkv((1,) + MA)) == [1])
    c.check("B5 a commentary in DTS-HD gets no fallback",
            pick([aud(1, "dts", 3000000, title="Commentary", comm=1)], None) == [])
    c.check("B6 audio description gets no fallback", pick([aud(1, "truehd", 0, ad=1)], None) == [])
    c.check("B7 one fallback per language (the first lossless track)",
            pick([ma, aud(2, "truehd", 0, 8)], mkv((1,) + MA, (2, "TrueHD Atmos", "A_TRUEHD"))) == [1])
    c.check("B8 TrueHD + AC3 compatibility track = no fallback, TrueHD alone = fallback",
            pick([aud(1, "truehd", 0, 8), aud(2, "ac3", 640000)], None) == [] and pick([aud(1, "truehd", 0, 8)], None) == [1])

    il = roles._is_lossless
    c.check("C1 core: DTS with 4437 kbit/s (BPS) is lossless, 1509 kbit/s and 768 kbit/s not, without a rate yes",
            [il({"codec": "dts", "bit_rate": b}) for b in (4437000, 1509000, 768000, 0)] == [1, 0, 0, 1])
    c.check("C2 core: TrueHD / FLAC / PCM lossless, AC3 / EAC3 not",
            [il({"codec": x, "bit_rate": 640000}) for x in ("truehd", "flac", "pcm_s24le", "ac3", "eac3")] == [1, 1, 1, 0, 0])
    c.check("C3 the name of a track decides only about DTS: an AC3 named \"from TrueHD\" is no lossless one",
            [fallback.is_lossless(aud(1, k, b, title=t)) for k, b, t in (("ac3", 640000, "from TrueHD"), ("aac", 0, "FLAC rip"), ("eac3", 1000000, "DTS-HD MA 7.1"), ("dts", 1509000, "DTS-HD MA 5.1"))]
            == [False, False, False, True])
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
