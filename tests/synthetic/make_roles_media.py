"""Generates a synthetic MKV with audio tracks of KNOWN roles (main, same mix, audio description, commentary,
another mix, wrong labels) for the commentary / AD recognition (trackforge_core.roles).

Requires: ffmpeg, mkvmerge, numpy.   Usage:  python make_roles_media.py <output_folder>
Prints the expected result per track; the file is <output_folder>/roles.mkv.
"""
import os
import subprocess
import sys
import wave

import numpy as np

SR = 48000
DUR = 360  # 6 minutes: 8 pieces of 40 s between 10 and 90 %


def run(cmd):
    subprocess.run(cmd, check=True)


def write_wav(path, x):
    y = np.clip(x, -1.0, 1.0)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((y * 32767).astype("<i2").tobytes())


def band(x, lo, hi):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def speech_like(rng, n):
    """Band-limited noise 300–3400 Hz with syllables (~4 Hz) and short pauses."""
    s = band(rng.standard_normal(n), 300, 3400)
    t = np.arange(n) / SR
    syll = (0.55 + 0.45 * np.sin(2 * np.pi * 4.3 * t + rng.uniform(0, 6.28))) ** 2
    gate = np.repeat(rng.uniform(0, 1, n // (SR // 2) + 1) > 0.2, SR // 2)[:n].astype(float)
    gate = np.convolve(gate, np.ones(480) / 480, mode="same")
    s = s * syll * gate
    return s / (np.max(np.abs(s)) + 1e-9)


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    p = lambda name: os.path.join(out_dir, name)  # noqa: E731
    rng = np.random.default_rng(11)
    n = SR * DUR
    # "Film": low-passed noise with a strongly varying envelope (many quiet moments)
    x = np.convolve(rng.standard_normal(n), np.ones(12) / 12, mode="same")
    env = np.repeat(rng.uniform(0, 1, DUR * 10) ** 3, SR // 10)[:n]
    env = np.convolve(env, np.ones(2400) / 2400, mode="same")
    film = x * env
    film = film / np.max(np.abs(film)) * 0.6

    # Quiet moments of the film (100 ms frames under the 35th percentile) → pauses for the narrator
    fr = SR // 10
    e = np.sqrt(np.mean(film[: (n // fr) * fr].reshape(-1, fr) ** 2, axis=1))
    quiet = e < np.percentile(e, 35)
    voice = speech_like(rng, n)
    mask = np.repeat(quiet, fr)
    mask = np.concatenate([mask, np.zeros(n - len(mask))])
    mask = np.convolve(mask, np.ones(2400) / 2400, mode="same")
    ad = film + 0.35 * voice * mask

    comm_voice = speech_like(np.random.default_rng(12), n)
    commentary = 0.18 * film + 0.45 * comm_voice

    gains_db = np.random.default_rng(13).choice([-6.0, -4.5, 4.5, 6.0], size=DUR // 3 + 1)
    g = np.repeat(10 ** (gains_db / 20.0), SR * 3)[:n]
    g = np.convolve(g, np.ones(480) / 480, mode="same")
    other = film * g

    cz = band(np.random.default_rng(14).standard_normal(n), 100, 6000) * env
    cz = cz / np.max(np.abs(cz)) * 0.5

    for name, sig in (("film", film), ("ad", ad), ("comm", commentary), ("other", other), ("cz", cz)):
        write_wav(p(f"r_{name}.wav"), sig)
    ff = ["ffmpeg", "-v", "error", "-y"]
    run(ff + ["-i", p("r_film.wav"), "-c:a", "flac", p("r_main.flac")])
    for name in ("film", "ad", "comm", "other", "cz"):
        run(ff + ["-i", p(f"r_{name}.wav"), "-c:a", "ac3", "-b:a", "192k", p(f"r_{name}.ac3")])

    run(["mkvmerge", "-q", "-o", p("roles.mkv"),
         "--language", "0:eng", p("r_main.flac"),                                              # 1 main (lossless)
         "--language", "0:eng", p("r_film.ac3"),                                               # 2 same mix
         "--language", "0:eng", p("r_ad.ac3"),                                                 # 3 AD, not labeled
         "--language", "0:eng", "--track-name", "0:Commentary", p("r_comm.ac3"),               # 4 commentary, labeled
         "--language", "0:eng", "--track-name", "0:Director's commentary", p("r_film.ac3"),    # 5 "commentary" = same mix
         "--language", "0:eng", p("r_other.ac3"),                                              # 6 another mix
         "--language", "0:cze", p("r_cz.ac3"),                                                 # 7 only track of its language
         "--language", "0:eng", "--visual-impaired-flag", "0:1", p("r_ad.ac3")])               # 8 AD with the flag
    expected = {
        0: ("main", "none", False, False),
        1: ("same", "high", False, False),
        2: ("ad", "high", True, True),
        3: ("commentary", "certain", False, True),
        4: ("same", "high", True, False),
        5: ("other", "medium", False, False),
        6: ("main", "none", False, False),
        7: ("ad", "certain", False, True),
    }
    print("Expected roles (ffprobe index: role, confidence, mismatch, propose):")
    for i, v in expected.items():
        print(f"  {i}: {v}")
    return expected


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "synthetic_media")
