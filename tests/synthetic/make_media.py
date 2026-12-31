"""Generates synthetic test pairs (quality file + dub source) with a KNOWN correct answer.

Every case has a known tempo and delay, so the sync engine can be checked automatically.
The Czech track of a dub source shares the "music and effects" with the English one (as a real dub does) and has
its own "speech" on top – since 0.35.0-dev.3 the added track is checked against the good file too (CLAUDE.md 8.5).
Requires: ffmpeg, mkvmerge, numpy, scipy.

Usage:  python make_media.py <output_folder>

Model:  t_good = delay + t_dub / tempo
"""
import os
import subprocess
import sys

import numpy as np
from scipy.io import wavfile

SR = 48000
DUR = 720  # 12 minutes is enough to see drift, short enough to run quickly
NTSC = 24000 / 1001
MEDIA_VERSION = "2"   # 2 = Czech track with the shared bed (0.35.0-dev.3); a different version is built again


def run(cmd):
    subprocess.run(cmd, check=True)


def ff(*args):
    run(["ffmpeg", "-v", "error", "-y", *args])


def make_audio(out_dir):
    rng = np.random.default_rng(7)
    n = SR * DUR
    x = rng.standard_normal(n).astype(np.float32)
    x = np.convolve(x, np.ones(12) / 12, mode="same")
    env = np.repeat(rng.uniform(0, 1, DUR * 10) ** 3, SR // 10)[:n]
    env = np.convolve(env, np.ones(2400) / 2400, mode="same")
    y = x * env
    y = y / np.max(np.abs(y)) * 0.8
    wavfile.write(os.path.join(out_dir, "good_en.wav"), SR, (y * 32767).astype(np.int16))
    # Czech: the same bed (music and effects) quieter + its own "speech" (noise with another envelope)
    rng_cz = np.random.default_rng(11)
    sp = np.convolve(rng_cz.standard_normal(n).astype(np.float32), np.ones(12) / 12, mode="same")
    env_cz = np.repeat(rng_cz.uniform(0, 1, DUR * 10) ** 3, SR // 10)[:n]
    sp = sp * np.convolve(env_cz, np.ones(2400) / 2400, mode="same")
    cz = 0.6 * y + 0.5 * sp / max(1e-9, float(np.std(sp))) * float(np.std(y))
    cz = cz / np.max(np.abs(cz)) * 0.8
    wavfile.write(os.path.join(out_dir, "cz_raw.wav"), SR, (cz * 32767).astype(np.int16))
    # cut variant: 0.8 s delay, 1.5 s missing at 60 %
    sr, g = wavfile.read(os.path.join(out_dir, "good_en.wav"))
    cut = np.concatenate([np.zeros(int(0.8 * sr), dtype=g.dtype), g[:432 * sr], g[int(433.5 * sr):]])
    wavfile.write(os.path.join(out_dir, "en_cut.wav"), sr, cut)


def video(out, rate, dur):
    ff("-f", "lavfi", "-i", f"testsrc=size=160x90:rate={rate}", "-t", str(dur),
       "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", out)


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    p = lambda name: os.path.join(out_dir, name)
    make_audio(out_dir)
    video(p("v2398.mkv"), "24000/1001", DUR)
    video(p("v24.mkv"), "24", DUR)
    video(p("v25.mkv"), "25", DUR - 20)

    for vid, name in (("v2398.mkv", "good_2398.mkv"), ("v24.mkv", "good_24.mkv")):
        ff("-i", p(vid), "-i", p("good_en.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
           "-c:a", "ac3", "-b:a", "384k", "-metadata:s:a:0", "language=eng", p(name))

    # (case, speed of dub source, delay in ms, how the speed-up was made)
    cases = [
        ("one", 1.0, 2500, "resample"),
        ("pal2398", 25 / NTSC, 3200, "resample"),   # classic PAL: faster and higher pitch
        ("pal24", 25 / 24, 3200, "resample"),
        ("palpc", 25 / NTSC, 3200, "atempo"),       # PAL with pitch correction
    ]
    for case, speed, delay_ms, how in cases:
        if how == "resample":
            af = f"asetrate={SR}*{speed:.10f},aresample={SR},adelay={delay_ms}"
        else:
            af = f"atempo={speed:.10f},adelay={delay_ms}"
        ff("-i", p("good_en.wav"), "-af", af, p(f"en_{case}.wav"))  # via WAV: atempo+adelay straight to AC3 gives broken timestamps
        ff("-i", p(f"en_{case}.wav"), "-c:a", "ac3", "-b:a", "384k", p(f"en_{case}.ac3"))
        ff("-i", p("cz_raw.wav"), "-af", f"asetrate={SR}*{speed:.10f},aresample={SR},adelay={delay_ms}",
           "-c:a", "ac3", "-b:a", "384k", p(f"cz_{case}.ac3"))
        ff("-i", p("v25.mkv"), "-i", p(f"en_{case}.ac3"), "-i", p(f"cz_{case}.ac3"), "-map", "0:v", "-map", "1:a", "-map", "2:a",
           "-c", "copy", "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=cze", "-shortest", p(f"bad_{case}.mkv"))

    ff("-i", p("en_cut.wav"), "-c:a", "ac3", "-b:a", "384k", p("en_cut.ac3"))
    ff("-i", p("v25.mkv"), "-i", p("en_cut.ac3"), "-i", p("cz_one.ac3"), "-map", "0:v", "-map", "1:a", "-map", "2:a",
       "-c", "copy", "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=cze", "-shortest", p("bad_cut.mkv"))

    # Cleaner test: file with a cover image attachment and two identical subtitles
    ff("-f", "lavfi", "-i", "color=c=red:s=300x300", "-frames:v", "1", p("cover.jpg"))
    srt = "1\n00:00:01,000 --> 00:00:03,000\nAhoj\n\n2\n00:00:05,000 --> 00:00:07,000\nSvete\n"
    for n in ("a.srt", "b.srt"):
        with open(p(n), "w", encoding="utf-8") as f:
            f.write(srt)
    run(["mkvmerge", "-q", "-o", p("cover_dupsubs.mkv"), p("good_2398.mkv"), "--language", "0:cze", p("a.srt"),
         "--language", "0:cze", p("b.srt"), "--attachment-mime-type", "image/jpeg", "--attach-file", p("cover.jpg")])

    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")
    print("Expected results (tempo, delay):")
    print("  good_2398 + bad_one      -> 1.000000, -2.500 s")
    print(f"  good_2398 + bad_pal2398  -> {NTSC / 25:.6f}, {-3.2 * 25 / NTSC:.3f} s")
    print(f"  good_24   + bad_pal24    -> {24 / 25:.6f}, {-3.2 * 25 / 24:.3f} s")
    print(f"  good_2398 + bad_palpc    -> {NTSC / 25:.6f}, {-3.2 * 25 / NTSC:.3f} s (pitch corrected)")
    print("  good_2398 + bad_cut      -> must be REFUSED (different cut: -0.8 s -> +0.7 s at 60 %)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "synthetic_media")
