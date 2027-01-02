"""t45 – what belongs together: episodes of a series (make_series_media.py) – every one has the same theme at the beginning and the same jingle in
the middle, at the same time, so they have a tenth of the sound in common and are still different episodes –, names, lengths, quality.

A  0.36.0-dev.4: another episode is never taken for the right one – neither by single places (also in the desktop app) nor by the whole
   film; the right one is confirmed, also as the second episode of one file and from a tape with another speed
B  0.36.0-dev.5: which file belongs to which episode, by sound only (alike.py), and the command `pair`
C  what the names of files say (names.py) and which files may be a dub of which film (sources.py)
D  how good an audio track really is (quality.py), and the command `quality`"""
import os
import shutil
import subprocess
import sys
import time
import wave

import numpy as np

from tfcheck import Checker, args, cli, ensure_series_media, media_env, media_tool

WRONG = [("e2", "e1", "the same language"), ("e4", "a", "the dub of episode 3"), ("e4", "b", "the dub of episodes 1 and 2"), ("e1", "d", "something else")]
RIGHT = [("e3", "a", 1.0, -7.0), ("e1", "b", 1.0, 0.0), ("e2", "b", 1.0, -240.0), ("e5", "c", 24000 / 1001 / 25, 11.0)]
PAIRS = [("e1", "b"), ("e2", "b"), ("e3", "a"), ("e5", "c")]


def episodes(a, c, d):
    from trackforge_core import dub, texts
    from trackforge_core.context import Ctx
    w = os.path.join(a.work, "t45")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    ctx = Ctx()

    def measure(film, other, way=dub.AUTO):
        """(what was found out, what single places said)"""
        p = dub.Pair.read(ctx, os.path.join(d, film + ".mkv"), os.path.join(d, other + ".mkv"))
        s = dub.measure(ctx, p, dub.pick_reference(p.tracks_good, p.tracks_dub), [1], [1], folder=os.path.join(w, film + other), way=way)
        return s, next((x for x in (s["verification"] or {}).get("checks", []) if x["role"] == "reference"), {})

    for n, (film, other, what) in enumerate(WRONG, 1):
        t0 = time.time()
        s, _check = measure(film, other)
        check = measure(film, other, dub.QUICK)[1]
        c.check(f"A{n} {film} with {what}: refused ({s['status']}), by single places as well "
                f"({check.get('ok')} of {check.get('total')} fit, {(check.get('limits') or {}).get('apart')} different ones), {time.time() - t0:.0f} s",
                s["status"] != "verified" and check.get("passed") is False and not s.get("parts"), [s["status"], s["message"], check])
        if check.get("ok", 0) >= 3:
            c.check(f"A{n} and the reason says why", "episode" in texts.verify_reason_text(check, "en"), texts.verify_reason_text(check, "en"))
    for n, (film, other, tempo, delay) in enumerate(RIGHT, 1):
        t0 = time.time()
        s, _check = measure(film, other)
        c.check(f"A{len(WRONG) + n} {film} + {other}: verified, {s['delay']:+.3f} s, speed {s['tempo']:.5f}, {'the whole film' if s.get('parts') else 'single places'}, "
                f"{time.time() - t0:.0f} s", s["status"] == "verified" and abs(s["tempo"] / tempo - 1) < 2e-5 and abs(s["delay"] - delay) < 0.03, [s["status"], s["delay"], s["tempo"], s["message"]])


def pairing(c, d):
    from trackforge_core import alike
    t = {"audio": [{"idx": 1, "lang_raw": "eng"}, {"idx": 2, "lang_raw": "cze"}]}
    only = {"audio": [{"idx": 1, "lang_raw": "cze"}]}
    c.check("B1 tracks to compare: a language most files of both sides have, otherwise the original with the dub",
            alike.tracks_to_compare([t, t], [only, only, None], ["cze"]) == ([2, 2], [1, 1, None])
            and alike.tracks_to_compare([{"audio": t["audio"][:1]}] * 2, [only] * 2, ["cze"]) == ([1, 1], [1, 1]))
    t0 = time.time()
    path = lambda n: os.path.join(d, n + ".mkv")                                        # noqa: E731
    bad = os.path.join(d, "broken.mkv")
    with open(bad, "wb") as fh:
        fh.write(b"nothing")
    live = os.path.join(d, "a.ts")                                                     # one of them as a recording, whose clock begins at an hour
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path("a"), "-map", "0:v?", "-map", "0:a", "-c", "copy", "-output_ts_offset", "3600", "-f", "mpegts", live], check=True)
    try:
        rc, r, err = cli("pair", *[path(f"e{n}") for n in range(1, 6)], "--with", live, *[path(x) for x in "bcd"], bad, "--langs", "cze")
    finally:
        os.remove(bad)
        os.remove(live)
    short = lambda p: os.path.splitext(os.path.basename(p))[0]                          # noqa: E731
    got = sorted((short(p["film"]), short(p["dub"])) for p in (r or {}).get("pairs", []))
    c.check(f"B2 every dub finds its episode by sound, the two in one file as well; episode 4 and the file with something else stay alone ({time.time() - t0:.0f} s)",
            rc == 0 and got == PAIRS and all(p["sure"] for p in r["pairs"]), err[-300:] or got)
    speed = {short(p["film"]): p["tempo"] for p in (r or {}).get("pairs", [])}
    c.check("B3 and it knows the speed of the tape", abs(speed.get("e5", 0) - 24000 / 1001 / 25) < 1e-4 and speed.get("e3") == 1.0, speed)
    c.check("B4 a file that cannot be read is only reported", r and list(map(short, r["errors"])) == ["broken"], r and r["errors"])


def naming(c):
    from trackforge_core import names, sources
    want = {
        "Some.Movie.1999.1080p.BluRay.x264-GROUP.mkv": ({"some", "movie"}, 1999, None, set(), False),
        "Nějaký film (2004)/film cz dabing tvrip.avi": ({"nejaky", "film"}, 2004, None, {"cze"}, True),
        "1917 (2019)/1917.2019.2160p.UHD.mkv": ({"1917"}, 2019, None, set(), False),
        "Show/Season 02/Show.S02E07.The.Return.720p.WEB-DL.mkv": ({"show"}, None, (2, 7), set(), False),
        "The.Film.Part.II.1974.Remastered.DVDRip.mkv": ({"film", "part", "2"}, 1974, None, set(), False),
        "downloads/Another_Film_CZ_SK_2011_HDTV.mkv": ({"another", "film"}, 2011, None, {"cze", "slo"}, False)}
    seen = {}
    for p, (title, year, episode, langs, dub) in want.items():
        n = names.read(p)
        seen[p] = (any(title == set(t) for t in n.titles), n.year == year, n.episode == episode, n.langs == langs, n.dub == dub)
    c.check("C1 titles, years, episodes and languages in the names of files and folders", all(all(x) for x in seen.values()), {p: x for p, x in seen.items() if not all(x)})
    f = lambda p, m, *langs, fps=None: sources.File(p, m * 60.0, fps, langs)            # noqa: E731
    films = [f("F/Ulice snů (1961)/Street.of.Dreams.1961.1080p.mkv", 100, "eng", fps=23.976), f("F/Tichý dům (1974)/Tichý dům (1974).mkv", 90, "eng"),
             f("F/Jiný film (1974)/Jiný film (1974).mkv", 90.2, "eng"), f("T/Show/S01/Show.S01E02.mkv", 43, "eng"), f("F/Osamělý (1990)/Osamělý (1990).mkv", 110, "eng")]
    files = [f("D/ulice_snu_1961_cz_dabing.mkv", 96, "cze", fps=25.0), f("D/Quiet.House.1974.DVDRip.mkv", 90.1, "cze"), f("D/Show.1x02.cz.mkv", 42, "cze"), f("D/Show.1x03.cz.mkv", 43, "cze"),
             f("D/Street.of.Dreams.1961.GERMAN.mkv", 100, "ger"), f("D/Osamely.1971.mkv", 80, "cze")]
    got = [(h.film.split("/")[-1][:12], h.file[2:], h.level) for h in sources.suggest(films, files, ["cze"])]
    c.check("C2 a dub is suggested by the local or the original name, year, episode and length (also at the speed of PAL), another title of the same year and length only as a guess",
            got == [("Street.of.Dr", "ulice_snu_1961_cz_dabing.mkv", "likely"), ("Tichý dům (1", "Quiet.House.1974.DVDRip.mkv", "maybe"), ("Jiný film (1", "Quiet.House.1974.DVDRip.mkv", "maybe"),
                    ("Show.S01E02.", "Show.1x02.cz.mkv", "likely")], got)


def sound(a, c):
    """Known tracks: real 5.1, 5.1 spread out of stereo, a hissing mono tape in a stereo track, an overdriven one."""
    w = os.path.join(a.work, "t45", "sound")
    os.makedirs(w, exist_ok=True)
    rng = np.random.default_rng(45)
    sr, n = 48000, 48000 * 60

    quiet = np.convolve(np.repeat(rng.choice([0.0, 0.2, 1.0], n // 24000, p=[0.3, 0.3, 0.4]), 24000), np.ones(2400) / 2400, "same")

    def voice():
        """Bursts of noise, less of it the higher it is; every channel has its own, but the pauses are common."""
        x = np.fft.rfft(rng.standard_normal(n))
        hz = np.fft.rfftfreq(n, 1 / sr)
        x = np.fft.irfft(x / np.maximum(1.0, hz / 300.0) ** 0.7, n)
        level = np.convolve(np.repeat(rng.choice([0.3, 1.0], n // 12000), 12000), np.ones(2400) / 2400, "same")
        return x / np.std(x) * quiet * level
    ch = [voice() for _ in range(5)]
    low = np.fft.irfft(np.fft.rfft(ch[0]) * (np.fft.rfftfreq(n, 1 / sr) < 7000), n)
    made = {"disc": np.stack([ch[0], ch[1], ch[2], 0 * ch[0], ch[3], ch[4]], 1), "spread": np.stack([ch[0], ch[1], 0.5 * (ch[0] + ch[1]), 0 * ch[0], 0.7 * ch[0], 0.7 * ch[1]], 1),
            "old": np.stack([ch[0], ch[0], ch[2], 0 * ch[0], ch[3], ch[4]], 1), "blown": np.stack([ch[0], ch[0], ch[0], 0 * ch[0], ch[3], ch[3]], 1),
            "tape": np.stack([low + 0.03 * rng.standard_normal(n)] * 2, 1), "hot": np.clip(40.0 * np.stack([ch[0], ch[1]], 1), -6, 6)}
    for name, x in made.items():
        wav = os.path.join(w, name + ".wav")
        with wave.open(wav, "wb") as fh:
            fh.setnchannels(x.shape[1])
            fh.setsampwidth(2)
            fh.setframerate(sr)
            fh.writeframes((np.clip(x / (6.0 if name == "hot" else 5.5), -1, 1) * 32767).astype("<i2").tobytes())
        subprocess.run([media_tool("ffmpeg"), "-v", "error", "-y", *(["-channel_layout", "5.1"] if x.shape[1] == 6 else []), "-i", wav, "-c:a", "flac", os.path.join(w, name + ".mkv")], check=True, env=media_env())
        os.remove(wav)
    rc, r, err = cli("quality", w)
    q = {os.path.basename(f["path"])[:-4]: f["tracks"][0] for f in (r or {}).get("files", []) if f["tracks"]}
    if not c.check("D1 the command measures every track", rc == 0 and set(q) == set(made), err[-300:]):
        return
    c.check("D2 a disc: sound up to 20 kHz, real 5.1, no hiss", q["disc"]["top_khz"] >= 19 and q["disc"]["layout"] == "5.1" and not q["disc"]["spread"] and (q["disc"]["noise_db"] or 99) >= 40 and q["disc"]["grade"] == "good", q["disc"])
    c.check("D3 5.1 made from stereo is found out", q["spread"]["layout"] == "5.1" and q["spread"]["spread"] and q["spread"]["score"] < q["disc"]["score"] - 1, q["spread"])
    c.check("D3b the same sound left and right in front, but surrounds of their own: real 5.1; surrounds with one sound in common are made from mono", q["old"]["layout"] == q["blown"]["layout"] == "5.1" and not q["old"]["spread"]
            and q["blown"]["spread"], (q["old"], q["blown"]))
    c.check("D4 a tape: mono in two channels, nothing above 7 kHz, hiss", q["tape"]["layout"] == "mono" and 6 <= q["tape"]["top_khz"] <= 8 and 20 <= (q["tape"]["noise_db"] or 0) <= 45 and q["tape"]["grade"] == "poor", q["tape"])
    c.check("D5 an overdriven track", q["hot"]["clipped"] > 1e-3 and q["hot"]["grade"] != "good" and q["disc"]["clipped"] < 1e-5, q["hot"])
    c.check("D6 the order for choosing and the sentence", q["disc"]["score"] > q["spread"]["score"] > q["tape"]["score"] and "kHz" in q["tape"]["text"] and "mono" in q["tape"]["text"], {k: (v["score"], v["text"]) for k, v in q.items()})


def main():
    a = args(__doc__)
    c = Checker("t45_episodes")
    d = ensure_series_media(a.work)
    episodes(a, c, d)
    pairing(c, d)
    naming(c)
    sound(a, c)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
