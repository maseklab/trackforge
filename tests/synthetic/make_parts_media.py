"""Synthetic films for a dub of another cut (0.36.0-dev.3) with a KNOWN correct answer (TRUTH, PAL).

A "film" of 6 minutes: music with tones and effects (shared), English and Czech speech, moving picture with scenes.

  good.mkv       23.976 fps, English 5.1 E-AC-3, subtitles: Czech full (SRT), Czech forced (SRT), English (PGS)
  cuts.mkv       the same film as broadcast: an advert before it, two scenes missing, an advert in the middle, 84 ms more at 300 s;
                 Czech stereo AC-3 (quieter), English stereo AC-3, Czech subtitles (SRT, PGS) and chapters in its own time
  pal.mkv        without the first 15 s, a scene in the middle and the end, played at 25 fps (the sound higher); Czech and English
  kept.mkv       the same with the pitch of the Czech sound put back (as some releases have it)
  steady.mkv     the whole film, Czech later by 1.5 s (an ordinary sync) – with an end that is missing (the last 12 s)
  other.mkv      another film

Requires: ffmpeg, mkvmerge, numpy, scipy.   Usage:  python make_parts_media.py <output_folder>
"""
import os
import sys

import numpy as np
from scipy.signal import butter, sosfilt

import make_dub_media
import make_subs_media as subs
from make_dub_media import pauses
from make_measure_media import SR, effects, ff, n_of, run, speech, write_wav

DUR = 360.0
FPS = 24000 / 1001
MEDIA_VERSION = "2"                          # 2 = other.mkv has a picture of its own (0.36.0-dev.8)
F = 1 / FPS


def at(t):
    """A time on a frame of the picture."""
    return round(round(t * FPS) / FPS, 6)


# parts of the film in the dub: (from, to in the film, delay) with t_film = delay + t_dub / tempo
LEAD, GONE, ADVERT = at(20.0), ((at(80.0), at(104.5)), (at(190.0), at(221.0))), (at(140.0), at(25.0))
STEP_AT, STEP = 300.0, 0.084
TRUTH = [(0.0, GONE[0][0], -LEAD), (GONE[0][1], ADVERT[0], GONE[0][1] - GONE[0][0] - LEAD),
         (ADVERT[0], GONE[1][0], GONE[0][1] - GONE[0][0] - LEAD - ADVERT[1]),
         (GONE[1][1], STEP_AT, GONE[1][1] - GONE[1][0] + GONE[0][1] - GONE[0][0] - LEAD - ADVERT[1]),
         (STEP_AT, DUR, GONE[1][1] - GONE[1][0] + GONE[0][1] - GONE[0][0] - LEAD - ADVERT[1] - STEP)]
PAL_TEMPO = FPS / 25
PAL = [(at(15.0), at(200.0), at(15.0)), (at(230.0), at(350.0), at(230.0) - at(200.0) + at(15.0))]
LATER, SHORT = 1.5, 12.0
CHAPTERS = [0.0, 60.0, 90.0, 150.0, 210.0, 310.0]


def music(seed, dur=DUR):
    """Chords of plucked tones: something new about three times a second, with harmonics up to 3 kHz."""
    rng = np.random.default_rng(seed)
    y = np.zeros(n_of(dur) + SR * 3)
    t = 0.2
    while t < dur:
        for _ in range(rng.integers(1, 4)):
            f = 110.0 * 2 ** (rng.integers(0, 30) / 12)
            k = np.arange(int(rng.uniform(0.5, 1.6) * SR))
            tone = sum(np.sin(2 * np.pi * f * h * k / SR + rng.uniform(0, 6)) / h ** 1.2 for h in range(1, int(min(12, 3000 / f)) + 1))
            a = n_of(t)
            y[a:a + len(k)] += tone * np.exp(-k / (0.35 * SR)) * (1 - np.exp(-k / (0.004 * SR))) * rng.uniform(0.3, 1.0)
        t += rng.uniform(0.15, 0.55)
    return y[:n_of(dur)] / np.std(y)


def noise(seed, dur):
    """An advert or another scene: nothing of it is in the film."""
    rng = np.random.default_rng(seed)
    x = sosfilt(butter(2, [200, 4000], btype="band", fs=SR, output="sos"), rng.standard_normal(n_of(dur)))
    env = np.repeat(rng.uniform(0.1, 1, int(dur * 4) + 1), SR // 4)[:len(x)]
    return 0.8 * x * env / np.std(x)


def cut(x, parts, before=(), between=None):
    """The sound of the film as the dub has it: parts in the order of TRUTH, pieces that are not in the film where they belong."""
    out, end = [], 0.0
    for a, b, d in parts:
        start = a - d                                 # s in the dub (before another speed)
        if start > end + 1e-6:
            out.append(between[n_of(end):n_of(end) + n_of(start) - n_of(end)] if between is not None else np.zeros(n_of(start) - n_of(end)))
        out.append(x[n_of(a):n_of(b)])
        end = start + b - a
    return np.concatenate(out)


def picture(src, dst, parts, rate=None):
    """The picture of the film with the same cuts; adverts are another picture. rate: played at so many frames a second."""
    pieces, end = [], 0.0
    for a, b, d in parts:
        start = a - d
        if start > end + 1e-3:
            pieces.append((None, start - end))
        pieces.append((a, b - a))
        end = start + b - a
    chains = []
    for n, (a, length) in enumerate(pieces):
        if a is None:
            chains.append(f"mandelbrot=size=320x180:rate=24000/1001:start_scale={2 + n},trim=duration={length:.6f},format=yuv420p,setpts=PTS-STARTPTS[p{n}]")
        else:
            i, j = int(round(a * FPS)), int(round((a + length) * FPS))
            chains.append(f"[0:v]trim=start_frame={i}:end_frame={j},setpts=PTS-STARTPTS,format=yuv420p[p{n}]")
    tail = f",setpts=N/{rate}/TB,fps={rate}" if rate else ""
    ff("-i", src, "-filter_complex", ";".join(chains) + ";" + "".join(f"[p{n}]" for n in range(len(pieces)))
       + f"concat=n={len(pieces)}:v=1:a=0,crop=iw*0.9:ih,scale=288:160,pad=288:180:0:10,eq=brightness=0.03{tail}[v]",
       "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-g", "50", dst)


def moved(caps, parts):
    """Captions of the film in the time of the dub."""
    out = []
    for a, b, x in caps:
        p = next((p for p in parts if p[0] <= a and b <= p[1]), None)
        if p:
            out.append((a - p[2], b - p[2], x))
    return sorted(out)


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda name: os.path.join(out, name)   # noqa: E731

    def put(name, content):
        with open(p(name), "wb") as fh:
            fh.write(content if isinstance(content, bytes) else content.encode("utf-8"))
    tunes, steps = pauses(music(71), 73), pauses(2.5 * effects(72, DUR), 73)
    me = tunes + steps
    en, cz = pauses(speech(74, DUR), 73), pauses(speech(75, DUR), 73)
    other = noise(77, 200.0)
    # the good film: the voices in the centre
    left, right = me + 0.3 * np.roll(tunes, 40), me + 0.3 * np.roll(tunes, 95)
    film51 = np.stack([left, right, 1.3 * en, 0.5 * me, 0.4 * np.roll(me, 200), 0.4 * np.roll(me, 260)], axis=1)
    write_wav(p("good.wav"), film51)
    ff("-channel_layout", "5.1", "-i", p("good.wav"), "-ar", "48000", "-c:a", "eac3", "-b:a", "448k", p("good.eac3"))
    own = {"cze": 0.7 * me + 1.2 * cz, "eng": me + 1.3 * en}
    tracks = {}
    for lang, x in own.items():
        y = cut(x, TRUTH, between=np.concatenate([other, other[::-1]]))
        tracks["cuts", lang] = y
        tracks["pal", lang] = cut(x, PAL)
        tracks["steady", lang] = np.concatenate([np.zeros(n_of(LATER)), x])[:n_of(DUR - SHORT + LATER)]
        tracks["other", lang] = 0.8 * (music(91, 200.0) + effects(92, 200.0)) + speech(93 + len(tracks), 200.0)
    for (name, lang), y in tracks.items():
        write_wav(p(f"{name}_{lang}.wav"), np.stack([y, 0.9 * y + 0.1 * np.roll(y, 60)], axis=1) * (0.35 if lang == "cze" else 0.7) / np.max(np.abs(y)))
        # played faster: the same samples in a shorter time, 25 / (24000/1001) = 1001/960
        speed = ["-af", "aresample=48000,asetrate=50050,aresample=48000"] if name == "pal" else []
        ff("-i", p(f"{name}_{lang}.wav"), *speed, "-ar", "48000", "-c:a", "ac3", "-b:a", "192k", p(f"{name}_{lang}.ac3"))
    ff("-i", p("pal_cze.wav"), "-af", "aresample=48000,atempo=1.042708333", "-c:a", "ac3", "-b:a", "192k", p("kept.ac3"))
    make_dub_media.film(p("v_good.mkv"), 0.0, int(DUR * FPS))
    picture(p("v_good.mkv"), p("v_cuts.mkv"), [(a, b, d) if n < 4 else (a, b, d + STEP) for n, (a, b, d) in enumerate(TRUTH)])     # the small step is only in the sound
    picture(p("v_good.mkv"), p("v_pal.mkv"), PAL, rate=25)
    ff("-i", p("v_pal.mkv"), "-vf", "hflip,vflip,negate", "-c:v", "libx264", "-preset", "ultrafast", "-g", "50", p("v_other.mkv"))
    rng = np.random.default_rng(78)
    full = [(a, a + 2.2, f"řádek {n}") for n, a in enumerate(t + rng.uniform(0, 1.5) for t in np.arange(3.0, DUR - 6, 5.0))]
    put("full.srt", subs.srt(full))
    put("forced.srt", subs.srt([(a, b, "NÁPIS " + x) for a, b, x in full[::20]]))
    put("english.sup", subs.pgs([(a, b, False) for a, b, _x in full]))
    put("cuts.srt", subs.srt(moved(full, TRUTH)))
    put("cuts.sup", subs.pgs([(a, b, False) for a, b, _x in moved(full, TRUTH)]))
    marks = [(t - next(d for a, b, d in TRUTH if a <= t < b), n) for n, t in enumerate(CHAPTERS) if any(a <= t < b for a, b, _d in TRUTH)]
    put("chapters.txt", "".join(f"CHAPTER{k:02d}={subs.stamp(t).replace(',', '.')}\nCHAPTER{k:02d}NAME=Kapitola {n}\n" for k, (t, n) in enumerate(sorted(marks), 1)))
    lang = lambda code, *f: ["--language", f"0:{code}", *f]   # noqa: E731
    run(["mkvmerge", "-q", "-o", p("good.mkv"), p("v_good.mkv"), *lang("eng", p("good.eac3")), *lang("cze", p("full.srt")),
         *lang("cze", "--forced-display-flag", "0:yes", p("forced.srt")), *lang("eng", p("english.sup"))])
    run(["mkvmerge", "-q", "-o", p("cuts.mkv"), "--chapters", p("chapters.txt"), p("v_cuts.mkv"), *lang("cze", p("cuts_cze.ac3")), *lang("eng", p("cuts_eng.ac3")),
         *lang("cze", p("cuts.srt")), *lang("cze", p("cuts.sup"))])
    run(["mkvmerge", "-q", "-o", p("pal.mkv"), p("v_pal.mkv"), *lang("cze", p("pal_cze.ac3")), *lang("eng", p("pal_eng.ac3"))])
    run(["mkvmerge", "-q", "-o", p("kept.mkv"), p("v_pal.mkv"), *lang("cze", p("kept.ac3")), *lang("eng", p("pal_eng.ac3"))])
    run(["mkvmerge", "-q", "-o", p("steady.mkv"), p("v_good.mkv"), *lang("cze", p("steady_cze.ac3")), *lang("eng", p("steady_eng.ac3"))])
    run(["mkvmerge", "-q", "-o", p("other.mkv"), p("v_other.mkv"), *lang("cze", p("other_cze.ac3")), *lang("eng", p("other_eng.ac3"))])
    for f in os.listdir(out):
        if f.endswith((".wav", ".ac3", ".eac3", ".sup", ".txt")) or f in ("cuts.srt",) or f.startswith("v_"):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "parts_media")
