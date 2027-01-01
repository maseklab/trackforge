"""Synthetic episodes of a series (0.36.0-dev.4), with a KNOWN correct answer (DUBS): for telling one episode from another.

Five "episodes" of 4 minutes: every one has the same theme at the beginning and the same jingle in the middle, its own picture, music,
effects and speech. The names of the dubs say nothing.

  e1.mkv … e5.mkv    23.976 fps, English 5.1 E-AC-3
  a.mkv              episode 3, Czech stereo, later by 7 s
  b.mkv              episodes 1 and 2 in one file, Czech stereo
  c.mkv              episode 5 from a tape: mono, noise, no high sounds, 25 fps (4 % faster), the beginning missing
  d.mkv              something else
  p.mkv              episode 5 whole, Czech stereo, 25 fps (for finding it in a folder by length and sound)
  (episode 4 has no dub)

Requires: ffmpeg, mkvmerge, numpy, scipy.   Usage:  python make_series_media.py <output_folder>
"""
import os
import subprocess
import sys

import numpy as np
from scipy.signal import butter, sosfilt

from make_dub_media import pauses
from make_measure_media import SR, effects, ff, n_of, run, speech, write_wav
from make_parts_media import music

DUR = 240.0
MEDIA_VERSION = "3"
W, H = 96, 54
DUBS = {"a": (3,), "b": (1, 2), "c": (5,), "d": ()}
LATE, LESS = 7.0, 11.0


def episode(n):
    """(music and effects, English, Czech) of an episode"""
    me = 0.8 * pauses(music(200 + n, DUR), 200 + n) + pauses(2.5 * effects(210 + n, DUR), 200 + n)
    theme, jingle = 1.4 * music(199, 18.0), 1.4 * music(198, 6.0)
    me[:len(theme)] = theme
    me[n_of(120.0):n_of(120.0) + len(jingle)] = jingle
    return me, pauses(speech(220 + n, DUR), 200 + n), pauses(speech(230 + n, DUR), 200 + n)


def scenes(n):
    """[(from, wide picture, pixels per second)] of an episode: a new scene every 1 to 4 s, each a slow pan."""
    rng = np.random.default_rng(260 + n)
    out, t = [], 0.0
    yy, xx = np.mgrid[0:H, 0:3 * W]
    while t < DUR:
        img = np.full((H, 3 * W), rng.uniform(20, 90))
        for _ in range(12):
            x, y, size, level = rng.uniform(0, 3 * W), rng.uniform(0, H), rng.uniform(6, 20), rng.uniform(-60, 160)
            img += level * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * size ** 2))
        out.append((t, np.clip(img, 0, 255).astype(np.uint8), rng.uniform(4, 30)))
        t += rng.uniform(1.0, 4.0)
    return out


def picture(path, rate, parts):
    """parts: [(episode or None for grey, its time at the beginning, length)] in seconds of the episode; rate: (fps of the file, speed)."""
    fps, speed = rate
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", fps, "-i", "-", "-vf", "scale=192:108,format=yuv420p",
                          "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", path], stdin=subprocess.PIPE)
    step = speed / (24000 / 1001 if fps == "24000/1001" else 25.0)
    for n, begin, length in parts:
        cut, k = scenes(n) if n else [(0.0, np.full((H, 3 * W), 40, np.uint8), 0.0)], 0
        for i in range(int(round(length / step))):
            t = begin + i * step
            while k + 1 < len(cut) and cut[k + 1][0] <= t:
                k += 1
            x = int((t - cut[k][0]) * cut[k][2])
            p.stdin.write(cut[k][1][:, x:x + W].tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg")


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda name: os.path.join(out, name)   # noqa: E731
    film, tape = ("24000/1001", 1.0), ("25", 25 * 1001 / 24000)
    for name, rate, parts in [(f"v{n}", film, [(n, 0.0, DUR)]) for n in range(1, 6)] + [
            ("va", film, [(None, 0.0, LATE), (3, 0.0, DUR)]), ("vb", film, [(1, 0.0, DUR), (2, 0.0, DUR)]), ("vc", tape, [(5, LESS, DUR - LESS)]), ("vd", tape, [(6, 0.0, DUR)]), ("vp", tape, [(5, 0.0, DUR)])]:
        picture(p(f"{name}.mkv"), rate, parts)
    sound = {}
    for n in range(1, 6):
        me, en, cz = episode(n)
        film = np.stack([me, 0.9 * me + 0.1 * np.roll(me, 90), 1.3 * en, 0 * me, 0.4 * np.roll(me, 200), 0.4 * np.roll(me, 260)], axis=1)
        write_wav(p("x.wav"), film)
        ff("-channel_layout", "5.1", "-i", p("x.wav"), "-ar", "48000", "-c:a", "eac3", "-b:a", "384k", p("x.eac3"))
        run(["mkvmerge", "-q", "-o", p(f"e{n}.mkv"), p(f"v{n}.mkv"), "--language", "0:eng", p("x.eac3")])
        sound[n] = 0.6 * me + 1.2 * cz

    def dub(name, x, *more, channels=2):
        y = np.stack([x, 0.9 * x + 0.1 * np.roll(x, 60)], axis=1) if channels == 2 else x[:, None]
        write_wav(p("x.wav"), y * 0.6 / np.max(np.abs(y)))
        ff("-i", p("x.wav"), *more, "-ar", "48000", "-c:a", "ac3", "-b:a", "192k", p("x.ac3"))
        run(["mkvmerge", "-q", "-o", p(f"{name}.mkv"), p(f"v{name}.mkv"), "--language", "0:cze", p("x.ac3")])
    dub("a", np.concatenate([np.zeros(n_of(LATE)), sound[3]]))
    dub("b", np.concatenate([sound[1], sound[2]]))
    rng = np.random.default_rng(240)
    tape = sosfilt(butter(4, [150, 3200], btype="band", fs=SR, output="sos"), sound[5][n_of(LESS):])
    dub("c", tape + 0.03 * np.std(tape) * rng.standard_normal(len(tape)), "-af", "aresample=48000,asetrate=50050,aresample=48000", channels=1)
    dub("p", sound[5], "-af", "aresample=48000,asetrate=50050,aresample=48000")
    dub("d", 0.6 * (music(251, DUR) + effects(252, DUR)) + 1.2 * speech(253, DUR))
    for f in ("x.wav", "x.ac3", "x.eac3", *(f"v{n}.mkv" for n in "12345abcdp")):
        os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "series_media")
