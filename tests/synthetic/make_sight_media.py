"""Synthetic films that have only their picture in common (0.36.0-dev.8) with a KNOWN correct answer (TV, SCAN, SWAP, LATER, STEP).

  good.mkv    6 minutes, 23.976 fps, a wide picture with black bars, English 5.1 E-AC-3
  tv.mkv      a recording of a broadcast, 25 pictures a second: 4:3 cut out of the wide picture, noise, a logo, something before the film, an advert,
              two scenes missing. Only a Czech track with another music: what it has in common with the film is 26 dB quieter; it is heard 60 ms
              later than it is seen, from STEP_AT on 80 ms more
  scan.mkv    one scene is missing, and the 4:3 picture goes after what happens: another part of the wide one in every scene. Czech with other music
              and effects – only the voices speak at the same time as the English ones
  pan.mkv     the picture of scan.mkv, but with the music and effects of the film: the sound says where the parts are, the picture where they are cut
  swap.mkv    the middle of the film with its music and effects: an advert is in the place of a scene, something else before it and after it, although
              the film has begun long ago and goes on
  other.mkv   another film made in the same rooms, with the same first 18 seconds

Requires: ffmpeg, mkvmerge, numpy, scipy.   Usage:  python make_sight_media.py <output_folder>
"""
import os
import subprocess
import sys

import numpy as np

import make_parts_media as M
from make_captions_media import said, voice
from make_dub_media import curve
from make_measure_media import effects, ff, n_of, run, write_wav

DUR, FPS, PAL_TEMPO = 360.0, M.FPS, M.PAL_TEMPO
W, H = 160, 72                               # the picture without its bars
NARROW = 96                                  # columns of it in a 4:3 picture
MEDIA_VERSION = "4"                          # 3 = the number of threads is given (every computer makes the same pictures), versions of them that are hard to get right, 4 = swap
at = M.at
LATER, STEP_AT, STEP = 0.060, 232.0, 0.080
COMMON = 10 ** (-21 / 20)


def parts_of(pieces):
    """[(from, to in the film, delay)] of a dub put together from pieces: (from, to) of the film or a length of something else."""
    out, t = [], 0.0
    for p in pieces:
        if isinstance(p, tuple):
            out.append((at(p[0]), at(p[1]), at(at(p[0]) - t)))
            t += at(p[1]) - at(p[0])
        else:
            t += at(p)
    return out


TV = parts_of([12.0, (8.0, 95.0), (118.5, 190.0), 21.0, (190.0, 262.0), (266.0, 352.0)])
SCAN = parts_of([5.0, (3.0, 170.0), (186.0, 358.0)])
SWAP, TAIL = parts_of([4.0, (20.0, 120.0), 16.5, (134.0, 250.0)]), 6.0


def rooms(seed, count=9):
    """Backgrounds: soft light and dark places, twice as large as the picture."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(count):
        coarse = rng.uniform(30, 200, (9, 17))
        y, x = np.linspace(0, 7.999, 2 * H), np.linspace(0, 15.999, 2 * W)
        i, j = y.astype(int), x.astype(int)
        f, g = (y - i)[:, None], (x - j)[None]
        out.append((1 - f) * ((1 - g) * coarse[np.ix_(i, j)] + g * coarse[np.ix_(i, j + 1)]) + f * ((1 - g) * coarse[np.ix_(i + 1, j)] + g * coarse[np.ix_(i + 1, j + 1)]))
    return out


def scenes(seed, dur=DUR, count=9):
    """[(first picture, one after the last, room, zoom, x, y, [people])]: a new scene every 1.5 to 8 s, often in the same room"""
    rng = np.random.default_rng(seed)
    out, i, n = [], 0, int(round(dur * FPS))
    while i < n:
        k = min(n, i + int(np.clip(rng.gamma(2.2, 1.7), 1.5, 8) * FPS))
        people = [(rng.uniform(0, W), rng.uniform(0.2 * H, H), rng.uniform(-14, 14), rng.uniform(5, 15), rng.uniform(4, 9) * rng.choice([-9, 9]), rng.uniform(0.2, 1.1), rng.uniform(0, 6)) for _ in range(3)]
        out.append((i, k, int(rng.integers(count)), float(rng.choice([1.0, 0.62, 0.45])), *rng.uniform(0, 1, 2), people))
        i = k
    return out


def film(rows, backs):
    """All pictures of a film: [number, H, W]"""
    out = np.zeros((rows[-1][1], H, W), np.uint8)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    for i, k, room, zoom, x, y, people in rows:
        b = backs[room]
        h, w = b.shape[0] * zoom, b.shape[1] * zoom
        back = b[np.ix_((y * (b.shape[0] - h) + np.arange(H) * h / H).astype(int), (x * (b.shape[1] - w) + np.arange(W) * w / W).astype(int))].astype(np.float32)
        for n in range(i, k):
            s, img = (n - i) / FPS, back.copy()
            for px, py, v, size, light, sway, phase in people:
                img += light * np.exp(-((xx - px - v * s) ** 2 + (yy - py - 3 * np.sin(6.28 * sway * s + phase)) ** 2 / 3) / (2 * size * size))
            out[n] = np.clip(img, 0, 255)
    return out


def put(path, pictures, rate, vf, *codec):
    """A video made of pictures ([number, rows, columns], or a list of such pieces)."""
    pieces = pictures if isinstance(pictures, list) else [pictures]
    h, w = pieces[0].shape[1:]
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", rate, "-i", "-", "-vf", vf + ",format=yuv420p", *codec, path],
                         stdin=subprocess.PIPE)
    for x in pieces:
        p.stdin.write(np.ascontiguousarray(x).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError(path)


def dubbed(pictures, parts, strange, where):
    """The pictures of a dub: parts of the film and something else between them, each picture only NARROW columns wide. where: the first column for every picture."""
    def narrow(a, b, x=pictures):
        cols = (where[a:b] if x is pictures else np.zeros(b - a, int))[:, None] + np.arange(NARROW)[None]
        return np.take_along_axis(x[a:b], np.broadcast_to(cols[:, None, :], (b - a, H, NARROW)), 2)
    out, end, used = [], 0, 0
    for a, b, d in parts:
        i, j, start = (int(round(v * FPS)) for v in (a, b, a - d))
        if start > end:
            out.append(narrow(used, used + start - end, strange))
            used += start - end
        out.append(narrow(i, j))
        end = start + j - i
    return out


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda name: os.path.join(out, name)   # noqa: E731
    same = rooms(3)
    rows = scenes(11)
    good = film(rows, same)
    wide, h264 = "scale=320:144,pad=320:180:0:18:black", ("-c:v", "libx264", "-threads", "6", "-preset", "ultrafast", "-bf", "2")
    put(p("v_good.mkv"), good, "24000/1001", wide, *h264, "-crf", "20", "-g", "120")
    strange = film(scenes(97, 60.0), rooms(98))
    mpeg = ("-c:v", "mpeg2video", "-threads", "4", "-b:v", "700k", "-g", "15", "-bf", "2")
    tv = "scale=352:288,setsar=12/11,eq=brightness=0.03:contrast=0.92,noise=alls=8:allf=t,drawbox=x=300:y=20:w=25:h=16:color=white@0.7:t=fill"
    put(p("v_tv.mkv"), dubbed(good, TV, strange, np.full(len(good), 18)), "25", tv, *mpeg)
    rng = np.random.default_rng(12)
    where = np.zeros(len(good), int)
    for i, k, *_ in rows:
        where[i:k] = rng.integers(0, W - NARROW + 1)
    put(p("v_scan.mkv"), dubbed(good, SCAN, strange, where), "24000/1001", "scale=320:240,noise=alls=6:allf=t:all_seed=1", *h264, "-crf", "26", "-g", "250")
    put(p("v_swap.mkv"), dubbed(good, SWAP, strange, np.full(len(good), 30)) + [strange[-int(TAIL * FPS):][:, :, :NARROW]], "24000/1001", "scale=320:240,noise=alls=4:allf=t:all_seed=2",
        *h264, "-crf", "26", "-g", "250")
    second = film(scenes(13), same)
    second[:int(18 * FPS)] = good[:int(18 * FPS)]
    put(p("v_other.mkv"), second, "24000/1001", wide, *h264, "-crf", "22", "-g", "120")

    sentences = said(21, DUR)
    later = [(a + float(rng.normal(0.06, 0.05)), d * float(rng.uniform(0.9, 1.1))) for a, d in sentences]
    n = n_of(DUR)
    me = (M.music(81) + 2.0 * effects(82, DUR))[:n]
    strange_me = (M.music(83) + 2.0 * effects(84, DUR))[:n]
    en, cz = (1.6 * voice(s, int(DUR), q)[:n] for s, q in ((sentences, 85), (later, 86)))
    film51 = np.stack([me, 0.9 * me + 0.2 * np.roll(me, 90), 1.3 * en, 0.5 * me, 0.4 * np.roll(me, 200), 0.4 * np.roll(me, 260)], axis=1)
    write_wav(p("good.wav"), film51)
    ff("-channel_layout", "5.1", "-i", p("good.wav"), "-ar", "48000", "-c:a", "eac3", "-b:a", "448k", p("good.eac3"))
    advert = M.noise(87, DUR + 30)
    heard = curve(COMMON * me + strange_me + 1.2 * cz, [(0.0, LATER), (STEP_AT, LATER), (STEP_AT, LATER + STEP), (DUR, LATER + STEP)])
    sounds = {"tv": M.cut(heard, TV, between=advert), "scan": M.cut(strange_me + 1.2 * cz, SCAN, between=advert), "pan": M.cut(0.8 * me + 1.2 * cz, SCAN, between=advert),
              "swap": np.concatenate([M.cut(0.8 * me + 1.2 * cz, SWAP, between=advert), advert[-n_of(TAIL):]]),
              "other": 0.9 * strange_me[::-1] + 1.2 * voice(said(22, DUR), int(DUR), 88)[:n]}
    for name, y in sounds.items():
        write_wav(p(name + ".wav"), np.stack([y, 0.9 * y + 0.1 * np.roll(y, 60)], axis=1) * 0.5 / np.max(np.abs(y)))
        speed = ["-af", "aresample=48000,asetrate=50050,aresample=48000"] if name == "tv" else []
        ff("-i", p(name + ".wav"), *speed, "-ar", "48000", "-c:a", "ac3", "-b:a", "192k", p(name + ".ac3"))
    run(["mkvmerge", "-q", "-o", p("good.mkv"), p("v_good.mkv"), "--language", "0:eng", p("good.eac3")])
    for name in sounds:
        run(["mkvmerge", "-q", "-o", p(name + ".mkv"), p(f"v_{'scan' if name == 'pan' else name}.mkv"), "--language", "0:cze", p(name + ".ac3")])
    for f in os.listdir(out):
        if f.endswith((".wav", ".ac3", ".eac3")) or f.startswith("v_"):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sight_media")
