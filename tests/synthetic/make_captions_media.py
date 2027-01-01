"""A film with sentences at known times, for separate subtitles that were made for another version of it (0.36.0-dev.3, t38).

Twelve minutes: voices in the centre channel exactly where SAID says, music and effects around them.

  film.mkv     English 5.1 E-AC-3; subtitles: English SRT, English PGS, German ASS, French VobSub (made from PGS times), Czech forced (4 captions)
  silent.mkv   the same film without any subtitles

captions(…) makes the subtitles of a translator for it, other(…) moves them to another version.

Requires: ffmpeg, mkvmerge, numpy, scipy.   Usage:  python make_captions_media.py <output_folder>
"""
import os
import struct
import subprocess
import sys

import numpy as np
from scipy.signal import butter, sosfilt

import make_subs_media as subs

DUR, SR = 720, 16000
MEDIA_VERSION = "1"


def said(seed=5, dur=DUR):
    """[(start, length)] of the sentences: dialogues of several sentences, pauses between the scenes."""
    rng = np.random.default_rng(seed)
    out, t = [], 4.0
    while t < dur - 12:
        for _ in range(rng.integers(3, 14)):
            d = float(np.clip(rng.lognormal(0.5, 0.5), 0.6, 5.5))
            if t + d > dur - 6:
                break
            out.append((round(t, 3), round(d, 3)))
            t += d + float(rng.exponential(0.9)) + 0.15
        t += float(rng.uniform(4, 26))
    return out


SAID = said()


def captions(sentences, seed=1, lead=0.0, drop=0.08):
    """What a translator makes of them: a caption begins with its sentence and stays a little longer, short ones are put together, some are
    missing."""
    rng = np.random.default_rng(seed)
    out, i = [], 0
    while i < len(sentences):
        a, d = sentences[i]
        b = a + d
        i += 1
        while i < len(sentences) and sentences[i][0] - b < 0.5 and sentences[i][0] + sentences[i][1] - a < 6 and rng.random() < 0.5:
            b = sentences[i][0] + sentences[i][1]
            i += 1
        if rng.random() >= drop:
            out.append([a - lead + rng.normal(0, 0.05), b + rng.uniform(0.2, 1.0)])
    for x, y in zip(out, out[1:]):
        x[1] = min(x[1], y[0] - 0.08)
    return [(max(0.0, a), max(b, a + 0.5), f"Věta číslo {n}") for n, (a, b) in enumerate(out, 1)]


def other(caps, tempo=1.0, off=0.0, cuts=(), extra=()):
    """The captions in the time of another version: cuts [(from, to)] of the film it has not, extra [(at, length)] it has on top (with captions of
    its own). t_film = delay + t / tempo; returns (captions, [delay or None])."""
    rows = []
    for a, b, x in caps:
        if any(c[0] <= a < c[1] for c in cuts):
            continue
        s = off - sum(c[1] - c[0] for c in cuts if c[1] <= a) + sum(e[1] for e in extra if e[0] <= a)
        rows.append(((a + s) * tempo, (b + s) * tempo, x, -s))
    for at, length in extra:
        t = at + off - sum(c[1] - c[0] for c in cuts if c[1] <= at) + sum(e[1] for e in extra if e[0] < at)
        rows += [((t + u) * tempo, (t + u + 1.9) * tempo, f"Scéna navíc {u}", None) for u in range(2, int(length) - 3, 4)]
    rows.sort()
    return [r[:3] for r in rows], [r[3] for r in rows]


def voice(sentences, dur, seed):
    """Syllables of noise in the band of a voice, only while somebody speaks."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    x = sosfilt(butter(2, [250, 3200], btype="band", fs=SR, output="sos"), rng.standard_normal(n))
    env = np.zeros(n)
    for a, d in sentences:
        i, j = int(a * SR), int((a + d) * SR)
        k = np.arange(j - i) / SR
        env[i:j] = rng.uniform(0.5, 1.0) * (0.35 + 0.65 * np.sin(np.pi * rng.uniform(3.5, 5.5) * k + rng.uniform(0, 3)) ** 2)
    return x / np.std(x) * env


def around(dur, seed):
    """Music and effects: tones and knocks, louder and quieter."""
    rng = np.random.default_rng(seed)
    y, t = np.zeros(int((dur + 3) * SR)), 0.3
    while t < dur:
        k = np.arange(int(rng.uniform(0.3, 1.5) * SR))
        f = 100 * 2 ** (rng.integers(0, 30) / 12)
        tone = sum(np.sin(2 * np.pi * f * h * k / SR) / h for h in range(1, 6)) if rng.random() < 0.7 else rng.standard_normal(len(k))
        a = int(t * SR)
        y[a:a + len(k)] += tone * np.exp(-k / (0.25 * SR)) * rng.uniform(0.2, 1)
        t += rng.uniform(0.1, 0.9)
    y = y[:int(dur * SR)]
    slow = np.repeat(rng.uniform(0.2, 1, int(dur // 15) + 1), 15 * SR)[:len(y)]
    return y / np.std(y) * slow


def vobsub(caps, base):
    """A minimal DVD subtitle: every caption the same small picture (the times are what matters)."""
    lines, data = ["# VobSub index file, v7 (do not modify this line!)\n", "size: 720x576\n", "palette: " + ", ".join(["000000"] * 16) + "\n", "id: fr, index: 0\n"], bytearray()
    for a, b, _x in caps:
        ms = int(round(a * 1000))
        lines.append(f"timestamp: {ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}:{ms % 1000:03d}, filepos: {len(data):09x}\n")
        rle = b"\x01\x00\x00\x00" * 2
        off, stop = 4 + len(rle), int((b - a) * 90000 / 1024)
        second = off + 4 + 3 + 3 + 7 + 5 + 1 + 1
        ctrl = struct.pack(">HH", 0, second) + bytes([3, 0x32, 0x10, 4, 0xFF, 0xF0, 5, 0x01, 0x00, 0x1F, 0x19, 0x00, 0x1B, 6, 0, 4, 0, 8, 1, 0xFF])
        end = struct.pack(">HH", stop, second) + bytes([2, 0xFF])
        spu = struct.pack(">HH", off + len(ctrl) + len(end), off) + rle + ctrl + end
        pts = int(a * 90000)
        stamp = bytes([0x21 | (pts >> 29) & 0x0E, (pts >> 22) & 0xFF, 0x01 | (pts >> 14) & 0xFE, (pts >> 7) & 0xFF, 0x01 | (pts << 1) & 0xFE])
        body = bytes([0x81, 0x80, 5]) + stamp + b"\x20" + spu
        pack = b"\x00\x00\x01\xba\x44\x00\x04\x00\x04\x01\x01\x89\xc3\xf8" + b"\x00\x00\x01\xbd" + struct.pack(">H", len(body)) + body
        rest = 2048 - len(pack)
        data += pack + b"\x00\x00\x01\xbe" + struct.pack(">H", rest - 6) + b"\xff" * (rest - 6)
    with open(base + ".idx", "w", encoding="latin-1", newline="") as fh:
        fh.write("".join(lines))
    with open(base + ".sub", "wb") as fh:
        fh.write(data)


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda n: os.path.join(out, n)   # noqa: E731

    def put(name, content):
        with open(p(name), "wb") as fh:
            fh.write(content if isinstance(content, bytes) else content.encode("utf-8"))

    def run(cmd):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode not in (0, 1 if "mkvmerge" in cmd[0] else 0):
            raise RuntimeError(r.stdout + r.stderr)
    me, v = around(DUR, 8), voice(SAID, DUR, 9)
    left, right = me + 0.3 * np.roll(me, 300), me + 0.3 * np.roll(me, 700)
    x = np.stack([left, right, 1.4 * v + 0.25 * me, 0.4 * me, 0.4 * np.roll(me, 900), 0.4 * np.roll(me, 1300)], axis=1)
    with open(p("film.raw"), "wb") as fh:
        fh.write((x / np.max(np.abs(x)) * 30000).astype("<i2").tobytes())
    run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ch_layout", "5.1", "-i", p("film.raw"), "-f", "lavfi", "-i", "testsrc=size=64x36:rate=5", "-t", str(DUR),
         "-map", "1", "-map", "0", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "eac3", "-b:a", "384k", "-ar", "48000", p("v.mkv")])
    en = captions(SAID, 11, lead=0.02, drop=0.04)
    put("en.srt", subs.srt(en))
    put("en.sup", subs.pgs([(a, b, False) for a, b, _x in en]))
    put("de.ass", subs.ass(captions(SAID, 12)))
    vobsub(captions(SAID, 13), p("fr"))
    put("forced.srt", subs.srt(captions(SAID, 14)[::40]))
    lang = lambda code, *f: ["--language", f"0:{code}", *f]   # noqa: E731
    run(["mkvmerge", "-q", "-o", p("film.mkv"), *lang("und", "--language", "1:eng", p("v.mkv")), *lang("eng", p("en.srt")), *lang("eng", p("en.sup")), *lang("ger", p("de.ass")),
         *lang("fre", p("fr.idx")), *lang("cze", "--forced-display-flag", "0:yes", p("forced.srt"))])
    run(["mkvmerge", "-q", "-o", p("silent.mkv"), *lang("und", "--language", "1:eng", p("v.mkv"))])
    os.remove(p("film.raw"))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "captions_media")
