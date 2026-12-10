"""Synthetic pairs for the measurement of 0.35.0-dev.3 (CLAUDE.md 8.5) with a KNOWN correct answer.

Every pair is 3 minutes long. A "film" is made of music and effects (the bed, shared by all language versions),
speech (different in every language) and laughter (shared, a sitcom). Signals are made at 16 kHz and encoded into
AC-3 48 kHz in MKV, the same way for the good file and the dub, unless the case is about the difference.

  c51_good / c51_dub        5.1, the speech only in the centre channel, Czech speech instead of English; dub later
                            by 1.234 s → delay −1.234 s (point 2: measure without the centre)
  sit_good / sit_dub        mono sitcom: the theme only at the start and the end, laughter, effects and speech in between;
                            the dub starts 0.8 s later in the content → delay +0.800 s (points 1 and 2: laughter)
  add_good / add_good_cz    stereo English; the second file has also another Czech dub (dub_vs_dub)
  add_ok / add_shift /      dub file with English (later by 2.0 s → delay −2.0 s) and Czech: in sync, shifted by
  add_cut                   0.35 s against its English, cut by 1.0 s in the middle (point 3: RM DL Blackadder)
  jmp_small / jmp_big       English only, a jump of +70 ms / +200 ms in the middle (point 6)
  fps_good / fps_dub        both videos 25 fps, the dub played 0.1 % slower (24 → 23.976 without a change of the
                            video) → with the same frame rate only 1:1 is tried (point 7)
  cd_ffmpeg / cd_raw /      the same sound: encoded by FFmpeg into MKV (start −5 ms), raw AC-3 by mkvmerge
  cd_prop                   (+5.33 ms of the encoder), the same with CodecDelay set by mkvpropedit (point 13a)
  late_good                 the sound of cd_raw placed by mkvmerge at 11.84 s (point 11; without CodecDelay, so the
                            answer does not depend on how an FFmpeg version handles it)

Requires: ffmpeg, mkvmerge, mkvpropedit, numpy, scipy.   Usage:  python make_measure_media.py <output_folder>
"""
import os
import subprocess
import sys

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

SR = 16000
DUR = 180.0
MEDIA_VERSION = "2"   # 2 = late_good from cd_raw (0.35.0-dev.3, after the first run on Windows)


def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def ff(*args):
    run(["ffmpeg", "-v", "error", "-y", *args])


def n_of(sec):
    return int(round(sec * SR))


def bed(seed, dur=DUR):
    """Music and effects: noise with a random envelope of 10 values per second (onsets everywhere)."""
    rng = np.random.default_rng(seed)
    n = n_of(dur)
    x = np.convolve(rng.standard_normal(n), np.ones(4) / 4, mode="same")
    env = np.repeat(rng.uniform(0, 1, int(dur * 10) + 1) ** 3, SR // 10)[:n]
    env = np.convolve(env, np.ones(800) / 800, mode="same")
    y = x * env
    return y / np.std(y)


def speech(seed, dur=DUR):
    """Speech: voiced syllables – harmonics of a voice moving between 90 and 220 Hz, 300–3400 Hz (tonal like real
    speech; plain noise would look like laughter), 5 syllables per second with pauses of words."""
    rng = np.random.default_rng(seed)
    n = n_of(dur)
    f0 = np.repeat(rng.uniform(90, 220, int(dur * 5) + 1), SR // 5)[:n]
    f0 = np.convolve(f0, np.ones(800) / 800, mode="same")
    phase = 2 * np.pi * np.cumsum(f0) / SR
    x = np.zeros(n)
    for k in range(1, 25):
        x += np.sin(k * phase) / k
    sos = butter(4, [300, 3400], btype="band", fs=SR, output="sos")
    x = sosfilt(sos, x)
    syl = rng.uniform(0.2, 1.0, int(dur * 5) + 1) * (rng.uniform(0, 1, int(dur * 5) + 1) > 0.25)
    words = np.repeat(rng.uniform(0, 1, int(dur / 2) + 1) > 0.2, 10).astype(float)[:len(syl)]
    env = np.repeat(syl * words, SR // 5)[:n]
    env = np.convolve(env, np.ones(320) / 320, mode="same")
    y = x * env
    return y / np.std(y)


def laughter(seed, dur=DUR):
    """Laughter and applause: bursts of 1–3 s of broadband noise every 4–10 s."""
    rng = np.random.default_rng(seed)
    n = n_of(dur)
    y = np.zeros(n)
    t = rng.uniform(2, 5)
    while t < dur - 3:
        ln = rng.uniform(1.0, 3.0)
        a, b = n_of(t), min(n, n_of(t + ln))
        k = np.arange(b - a)
        env = (1 - np.exp(-k / (0.02 * SR))) * np.exp(-k / (0.8 * SR)) * (1 + 0.5 * np.sin(2 * np.pi * 6 * k / SR))
        y[a:b] += rng.standard_normal(b - a) * env
        t += ln + rng.uniform(4, 10)
    return y / max(1e-9, float(np.std(y[y != 0])) if np.any(y) else 1.0)


def effects(seed, dur=DUR):
    """Effects: short knocks and steps (decaying noise of 0.1–0.3 s) every 2–5 s."""
    rng = np.random.default_rng(seed)
    n = n_of(dur)
    y = np.zeros(n)
    sos = butter(2, [80, 2500], btype="band", fs=SR, output="sos")
    t = rng.uniform(0.5, 2)
    while t < dur - 1:
        ln = rng.uniform(0.1, 0.3)
        a, b = n_of(t), min(n, n_of(t + ln))
        k = np.arange(b - a)
        y[a:b] += sosfilt(sos, rng.standard_normal(b - a)) * np.exp(-k / (0.05 * SR))
        t += ln + rng.uniform(2, 5)
    return y / max(1e-9, float(np.max(np.abs(y))))


def shift(x, sec):
    """Content later by sec (positive: silence in front) or earlier (negative: the start cut off)."""
    k = n_of(abs(sec))
    if sec >= 0:
        return np.concatenate([np.zeros((k,) + x.shape[1:]), x])
    return x[k:]


def jump(x, at, sec):
    """From time `at` on, the content later by sec (silence inserted) or earlier (a piece removed)."""
    i = n_of(at)
    if sec >= 0:
        return np.concatenate([x[:i], np.zeros((n_of(sec),) + x.shape[1:]), x[i:]])
    return np.concatenate([x[:i], x[i + n_of(-sec):]])


def write_wav(path, x):
    x = np.asarray(x, dtype=np.float64)
    x = x / (np.max(np.abs(x)) + 1e-9) * 0.7
    wavfile.write(path, SR, (x * 32767).astype(np.int16))


def to_mkv(out, wav, lang="eng", layout=None, extra=()):
    """FFmpeg: WAV → AC-3 48 kHz in MKV (the encoder's 256 samples are marked by a start of −5 ms)."""
    cmd = ["-i", wav]
    if layout:
        cmd = ["-channel_layout", layout] + cmd
    ff(*cmd, *extra, "-map", "0:a", "-ar", "48000", "-c:a", "ac3", "-b:a", "384k",
       "-metadata:s:a:0", f"language={lang}", out)


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda name: os.path.join(out, name)   # noqa: E731
    dur = DUR

    # --- 5.1 with the speech in the centre (point 2) ----------------------------------------------------------------
    fl, fr = bed(1) + 0.3 * bed(5), bed(2) + 0.3 * bed(5)
    lfe = np.convolve(bed(3), np.ones(40) / 40, mode="same")
    sl, sr_ = 0.5 * bed(4), 0.5 * bed(6)
    en, cz = 1.6 * speech(21), 1.6 * speech(22)
    good = np.stack([fl, fr, en, lfe, sl, sr_], axis=1)
    dub = shift(np.stack([fl, fr, cz, lfe, sl, sr_], axis=1), 1.234)
    write_wav(p("c51_good.wav"), good)
    write_wav(p("c51_dub.wav"), dub)
    to_mkv(p("c51_good.mkv"), p("c51_good.wav"), "eng", "5.1(side)")
    to_mkv(p("c51_dub.mkv"), p("c51_dub.wav"), "cze", "5.1(side)")

    # --- mono sitcom: theme at the start and the end, laughter and speech (points 1 and 2) ------------------------
    theme = bed(7)
    mask = np.zeros(n_of(dur))
    mask[:n_of(25)] = 1.0
    mask[n_of(dur - 25):] = 1.0
    laugh, fx = laughter(8), effects(15)
    s_en = 0.7 * theme * mask + speech(23) + 1.5 * laugh + 3.0 * fx
    s_cz = 0.7 * theme * mask + speech(24) + 1.5 * laugh + 3.0 * fx
    write_wav(p("sit_good.wav"), s_en)
    write_wav(p("sit_dub.wav"), shift(s_cz, -0.8))
    to_mkv(p("sit_good.mkv"), p("sit_good.wav"), "eng")
    to_mkv(p("sit_dub.mkv"), p("sit_dub.wav"), "cze")

    # --- added track of the dub file (point 3) ---------------------------------------------------------------------
    bl, br = bed(9) + 0.4 * bed(10), bed(11) + 0.4 * bed(10)
    sp_en, sp_cz, sp_cz2 = speech(25), speech(26), speech(27)
    st_en = np.stack([bl + sp_en, br + sp_en], axis=1)
    st_cz = np.stack([0.8 * bl + sp_cz, 0.8 * br + sp_cz], axis=1)
    st_cz2 = np.stack([0.9 * bl + sp_cz2, 0.9 * br + sp_cz2], axis=1)
    write_wav(p("add_en.wav"), st_en)
    write_wav(p("add_cz2.wav"), st_cz2)
    write_wav(p("add_dub_en.wav"), shift(st_en, 2.0))
    write_wav(p("add_dub_cz_ok.wav"), shift(st_cz, 2.0))
    write_wav(p("add_dub_cz_shift.wav"), shift(st_cz, 2.35))
    write_wav(p("add_dub_cz_cut.wav"), jump(shift(st_cz, 2.0), dur / 2, -1.0))
    to_mkv(p("add_good.mkv"), p("add_en.wav"), "eng")
    to_mkv(p("add_good_cz2.mka"), p("add_cz2.wav"), "cze")
    run(["mkvmerge", "-q", "-o", p("add_good_cz.mkv"), p("add_good.mkv"), p("add_good_cz2.mka")])
    to_mkv(p("add_dub_en.mka"), p("add_dub_en.wav"), "eng")
    for case in ("ok", "shift", "cut"):
        to_mkv(p(f"add_dub_cz_{case}.mka"), p(f"add_dub_cz_{case}.wav"), "cze")
        run(["mkvmerge", "-q", "-o", p(f"add_{case}.mkv"), p("add_dub_en.mka"), p(f"add_dub_cz_{case}.mka")])

    # --- jumps (point 6) -------------------------------------------------------------------------------------------
    jb = bed(12) + 0.5 * speech(28)
    write_wav(p("jmp_good.wav"), jb)
    write_wav(p("jmp_small.wav"), jump(jb, dur / 2, 0.07))
    write_wav(p("jmp_big.wav"), jump(jb, dur / 2, 0.20))
    for name in ("jmp_good", "jmp_small", "jmp_big"):
        to_mkv(p(f"{name}.mkv"), p(f"{name}.wav"), "eng")

    # --- the same frame rate (point 7): both videos 25 fps, the dub 0.1 % slower -------------------------------------
    fb = bed(13) + 0.5 * speech(29)
    write_wav(p("fps_good.wav"), fb)
    ff("-i", p("fps_good.wav"), "-af", f"asetrate={SR}*{1000 / 1001:.10f},aresample={SR}", p("fps_dub.wav"))
    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=25", "-t", f"{dur + 1:.0f}", "-c:v", "libx264",
       "-preset", "ultrafast", "-pix_fmt", "yuv420p", p("v25.mkv"))
    for name in ("fps_good", "fps_dub"):
        ff("-i", p("v25.mkv"), "-i", p(f"{name}.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-ar", "48000",
           "-c:a", "ac3", "-b:a", "384k", "-metadata:s:a:0", "language=eng", "-shortest", p(f"{name}.mkv"))

    # --- codec delay, start of the file, exact seek and a track starting at 11.84 s (points 11 and 13a) ----------
    cb = bed(14) + 0.5 * speech(30)
    write_wav(p("cd.wav"), cb)
    to_mkv(p("cd_ffmpeg.mkv"), p("cd.wav"), "eng")
    ff("-i", p("cd.wav"), "-ar", "48000", "-c:a", "ac3", "-b:a", "384k", p("cd.ac3"))
    run(["mkvmerge", "-q", "-o", p("cd_raw.mkv"), "--language", "0:eng", p("cd.ac3")])
    run(["mkvmerge", "-q", "-o", p("cd_prop.mkv"), "--language", "0:eng", p("cd.ac3")])
    run(["mkvpropedit", "-q", p("cd_prop.mkv"), "--edit", "track:a1", "--set", "codec-delay=5333333"])
    run(["mkvmerge", "-q", "-o", p("late_good.mkv"), "--sync", "0:11840", p("cd_raw.mkv")])

    for f in os.listdir(out):
        if f.endswith((".wav", ".mka", ".ac3")) or f == "v25.mkv":
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "measure_media")
