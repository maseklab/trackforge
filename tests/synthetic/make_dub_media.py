"""Synthetic pairs for checking and repairing an added dub (0.35.0-dev.9) with a KNOWN correct answer.

A "film" of 6 minutes: music and effects (shared), English and Czech speech, moving picture with scenes. The good film
comes in four sound versions: g_same (the same mix as in the dub file), g_mix (another mix of the original: the shared music and
effects are gone, other ones are there instead – only the English speech is common), g_wander (g_mix whose English lies up to
140 ms here and there, another time every 15 s, so it says nothing about the files) and g_little (the shared ones are there, 25 dB
under the other ones: enough for the measuring in bands since 0.36.0-dev.3). Every dub file starts
later by 1.256 s (delay −1.256 s) and has English (0:1) and Czech (0:2, E-AC-3 in d_jumps, AAC in d_aac, else AC-3).

  d_ok       Czech in sync                       d_offset   Czech later by 91 ms than its English, all the way
  d_drift    Czech drifts from +265 to +150 ms   d_jumps    Czech −120 / −290 / +230 ms in three parts
  d_cut      Czech jumps by 1.3 s in the middle  d_aac      d_drift in a format that cannot be repaired
  d_wobble   English of the dub file wanders by 40–140 ms, Czech in sync with the picture
  g_talk + d_talk    nothing but speech from 150 to 185 s, Czech jumps by +0.4 s at 160 s: the place cannot be known
  g_faint + d_faint  the same with quiet music under the speech there: the place can be found by the sound waves
  p_good     the picture of g_same with black bars and darker (as HDR read as SDR); p_cut: 0.5 s of the picture missing

Requires: ffmpeg, mkvmerge, numpy, scipy.   Usage:  python make_dub_media.py <output_folder>
"""
import os
import subprocess
import sys

import numpy as np

from make_measure_media import SR, bed, effects, ff, n_of, run, shift, speech, write_wav

DUR = 360.0
FPS = 24000 / 1001
LATER = 1.256
MEDIA_VERSION = "4"
WANDERS = [(0, 0.04), (60, 0.04), (60, 0.14), (120, 0.14), (120, -0.05), (190, -0.05), (190, 0.10), (270, 0.10), (270, 0.0), (DUR, 0.0)]
TALK, TALK_JUMP, FAINT = (150.0, 185.0), 160.0, 0.25        # s, s, how loud the music is under the speech in g_faint


def curve(x, points):
    """Content of x moved by a changing offset: points = [(time, offset)], linear between them; two points at the same time
    make a jump. Positive = the content comes later."""
    t = np.arange(len(x)) / SR
    tp, op = np.array([p[0] for p in points], float), np.array([p[1] for p in points], float)
    tp = tp + np.arange(len(tp)) * 1e-6
    return np.interp(t - np.interp(t, tp, op), t, x, left=0.0, right=0.0)


def here_and_there(seed, every=15.0, far=0.14):
    """Points for curve: another offset in every piece."""
    rng = np.random.default_rng(seed)
    return [p for t in np.arange(0, DUR, every) for o in [float(rng.uniform(-far, far))] for p in ((t, o), (min(DUR, t + every), o))]


def pauses(x, seed, every=20.0):
    """A quiet second about every 20 s, as films have."""
    rng = np.random.default_rng(seed)
    y = x.copy()
    for t in np.arange(8.0, DUR - 2, every):
        a = n_of(t + rng.uniform(0, 6))
        y[a:a + SR] *= 0.003
    return y


def film(path, start, frames, bars=False, dark=False, skip=None):
    """Moving picture with a new scene every 1–4 s, 320×180. start: seconds of grey before the film."""
    rng = np.random.default_rng(5)
    w, h, n = 320, 180, int(DUR * FPS)
    cuts, t = [0], 0.0
    while t < DUR:
        t += rng.uniform(1.0, 4.0)
        cuts.append(int(t * FPS))
    scenes = [(rng.uniform(0, 1, (4, 2)), rng.uniform(-0.4, 0.4, (4, 2)), rng.uniform(20, 60, 4), rng.uniform(60, 220, 4), rng.uniform(20, 90))
              for _ in cuts]
    yy, xx = np.mgrid[0:h // 2, 0:w // 2] * 2.0
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w // 2}x{h // 2}", "-r", "24000/1001",
                          "-i", "-", "-vf", (f"scale={w}:134,pad={w}:{h}:0:23:black" if bars else f"scale={w}:{h}") + ",format=yuv420p",
                          "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", path], stdin=subprocess.PIPE)
    lead = int(round(start * FPS))
    k = 0
    for i in range(-lead, frames):
        j = i if skip is None or i < skip[0] else i + skip[1]
        if j < 0 or j >= n:
            p.stdin.write(np.full((h // 2, w // 2), 40, np.uint8).tobytes())
            continue
        while k + 1 < len(cuts) and cuts[k + 1] <= j:
            k += 1
        pos, vel, size, level, back = scenes[k]
        s = (j - cuts[k]) / FPS
        img = np.full((h // 2, w // 2), back)
        for q in range(4):
            c = np.abs((pos[q] + vel[q] * s + 1) % 2 - 1) * (w, h)
            img += (level[q] - back) * np.exp(-((xx - c[0]) ** 2 + (yy - c[1]) ** 2) / (2 * size[q] ** 2))
        if dark:
            img = 255 * (np.clip(img, 0, 255) / 255) ** 1.6 * 0.6
        p.stdin.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg")


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda name: os.path.join(out, name)   # noqa: E731
    me = pauses(bed(41, DUR) + 2.0 * effects(42, DUR), 43)
    other = bed(44, DUR) + 2.0 * effects(45, DUR)
    en, cz = pauses(speech(46, DUR), 43), pauses(speech(47, DUR), 43)
    own_en, own_cz = me + 1.2 * en, 0.9 * me + 1.2 * cz
    sound = {"g_same": own_en, "g_mix": 0.9 * other + 1.6 * en, "g_little": 0.05 * me + 0.9 * other + 1.6 * en, "en": shift(own_en, LATER),
             "g_wander": 0.9 * other + 1.6 * curve(en, here_and_there(1)), "en_wobble": shift(curve(own_en, WANDERS), LATER),
             "cz_ok": shift(own_cz, LATER), "cz_offset": shift(own_cz, LATER + 0.091),
             "cz_drift": shift(curve(own_cz, [(0, 0.265), (DUR, 0.150)]), LATER),
             "cz_jumps": shift(curve(own_cz, [(0, -0.12), (110, -0.12), (110, -0.29), (235, -0.29), (235, 0.23), (DUR, 0.23)]), LATER),
             "cz_cut": shift(curve(own_cz, [(0, -0.1), (180, -0.1), (180, 1.2), (DUR, 1.2)]), LATER)}
    sound["cz_aac"] = sound["cz_drift"]
    for name, rest in (("talk", 0.0), ("faint", FAINT)):
        less = me.copy()
        less[n_of(TALK[0]):n_of(TALK[1])] *= rest
        sound[f"g_{name}"] = less + 1.2 * en
        sound[f"en_{name}"] = shift(sound[f"g_{name}"], LATER)
        sound[f"cz_{name}"] = shift(curve(0.9 * less + 1.2 * cz, [(0, -0.1), (TALK_JUMP, -0.1), (TALK_JUMP, 0.3), (DUR, 0.3)]), LATER)
    for name, x in sound.items():
        write_wav(p(name + ".wav"), x)
        codec = {"cz_jumps": "eac3", "cz_aac": "aac"}.get(name, "ac3")
        ff("-i", p(name + ".wav"), "-ar", "48000", "-ac", "2", "-c:a", codec, "-b:a", "192k", p(f"{name}.{codec}"))
    n = int(DUR * FPS)
    film(p("v_good.mkv"), 0.0, n)
    film(p("v_bars.mkv"), 0.0, n, bars=True, dark=True)
    film(p("v_cut.mkv"), 0.0, n - 12, skip=(n // 2, 12))
    film(p("v_dub.mkv"), LATER, n)
    lead = round((int(round(LATER * FPS)) / FPS - LATER) * 1000)      # whole frames: the picture is moved to the exact offset
    for name, v, a in (("g_same", "v_good", "g_same"), ("g_mix", "v_good", "g_mix"), ("g_wander", "v_good", "g_wander"), ("g_little", "v_good", "g_little"), ("p_good", "v_bars", "g_same"), ("p_cut", "v_cut", "g_same"),
                       ("g_talk", "v_good", "g_talk"), ("g_faint", "v_good", "g_faint")):
        run(["mkvmerge", "-q", "-o", p(name + ".mkv"), p(v + ".mkv"), "--language", "0:eng", p(a + ".ac3")])
    for name, e, c in (("d_ok", "en", "cz_ok.ac3"), ("d_offset", "en", "cz_offset.ac3"), ("d_drift", "en", "cz_drift.ac3"),
                       ("d_jumps", "en", "cz_jumps.eac3"), ("d_cut", "en", "cz_cut.ac3"), ("d_aac", "en", "cz_aac.aac"), ("d_wobble", "en_wobble", "cz_ok.ac3"),
                       ("d_talk", "en_talk", "cz_talk.ac3"), ("d_faint", "en_faint", "cz_faint.ac3")):
        run(["mkvmerge", "-q", "-o", p(name + ".mkv"), "--sync", f"0:{-lead}", p("v_dub.mkv"), "--language", "0:eng", p(e + ".ac3"),
             "--language", "0:cze", p(c)])
    for f in os.listdir(out):
        if f.endswith((".wav", ".ac3", ".eac3", ".aac")) or f.startswith("v_"):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dub_media")
