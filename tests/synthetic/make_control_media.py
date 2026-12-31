"""Synthetic files for the control track of DTS cores (t08_control, CLAUDE.md 8.6) with a KNOWN answer.

FFmpeg cannot encode DTS-HD, so here "DTS-HD" and "the core" are two FLAC tracks of the same 5.1 sound (lossless,
without an encoder delay – like the bit-exact core inside DTS-HD and its separate copy); a control track is the same sound
encoded into AC-3 and muxed raw by mkvmerge (+5.3 ms of the encoder's 256 samples, as in real files), or the same with
CodecDelay set (0 ms). The proof's segments are given by the test (the real proof needs DTS; t05 with a DTS-HD sample
goes the whole way). The sound is 100 s long; "a frame" = 512 samples at 48 kHz (one DTS frame, 10.67 ms) cut at 50 s.

  w_core69.mkv  [0] DTS-HD, [1] core 69 ms later (mkvmerge --sync); control tracks:
                [2] AC-3 5.1 eng → agrees_hd, [3] AC-3 2.0 eng → agrees_hd, [4] AC-3 5.1 eng 35 ms later itself →
                unclear, [5] AC-3 5.1 eng of another sound → few_points, [6] AC-3 5.1 cze (not a control track)
  w_hd69.mkv    [0] DTS-HD 69 ms later, [1] core, [2] AC-3 eng → agrees_core (an AC-3 made from the older core)
  w_gap.mkv     [0] DTS-HD, [1] core without a frame at 50 s, [2] AC-3 eng → agrees_hd (its own offset is
                measured in the first half), [3] AC-3 eng with CodecDelay → agrees_hd
  w_hdgap.mkv   [0] DTS-HD without a frame at 50 s, [1] core, [2] AC-3 eng → agrees_core

Requires: ffmpeg, mkvmerge, mkvpropedit, numpy, scipy.   Usage:  python make_control_media.py <output_folder>
"""
import os
import subprocess
import sys

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_measure_media import bed, effects, speech  # noqa: E402

DUR = 100.0
SR = 48000
GAP_AT = 50.0
GAP = 512                       # one DTS frame
MEDIA_VERSION = "1"


def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def ff(*args):
    run(["ffmpeg", "-v", "error", "-y", *args])


def master(seed):
    """5.1 film sound at 48 kHz: music and effects everywhere, speech in the centre."""
    fl, fr = bed(seed + 1, DUR) + 0.3 * bed(seed + 5, DUR), bed(seed + 2, DUR) + 0.3 * bed(seed + 5, DUR)
    lfe = np.convolve(bed(seed + 3, DUR), np.ones(40) / 40, mode="same")
    sl, sr_ = 0.5 * bed(seed + 4, DUR) + effects(seed + 7, DUR), 0.5 * bed(seed + 6, DUR)
    c = 1.6 * speech(seed + 21, DUR) + 0.4 * effects(seed + 8, DUR)
    x = np.stack([fl, fr, c, lfe, sl, sr_], axis=1)
    x = resample_poly(x, 3, 1, axis=0)
    return x / (np.max(np.abs(x)) + 1e-9) * 0.7


def write_wav(path, x):
    wavfile.write(path, SR, (np.asarray(x) * 32767).astype(np.int16))


def cut(x, at, n):
    i = int(round(at * SR))
    return np.concatenate([x[:i], x[i + n:]])


def main(out):
    os.makedirs(out, exist_ok=True)
    p = lambda name: os.path.join(out, name)   # noqa: E731
    m = master(100)
    write_wav(p("m.wav"), m)
    write_wav(p("gap.wav"), cut(m, GAP_AT, GAP))
    write_wav(p("other.wav"), master(300))
    for name in ("m", "gap"):
        ff("-i", p(f"{name}.wav"), "-c:a", "flac", p(f"{name}.flac"))
    ff("-i", p("m.wav"), "-c:a", "ac3", "-b:a", "448k", "-f", "ac3", p("w.ac3"))
    ff("-i", p("m.wav"), "-ac", "2", "-c:a", "ac3", "-b:a", "192k", "-f", "ac3", p("w20.ac3"))
    ff("-i", p("other.wav"), "-c:a", "ac3", "-b:a", "448k", "-f", "ac3", p("other.ac3"))

    def mkv(name, tracks):
        """tracks: (source, language, title, sync ms)"""
        cmd = ["mkvmerge", "-q", "-o", p(name)]
        for src, lang, title, sync in tracks:
            cmd += ["--language", f"0:{lang}", "--track-name", f"0:{title}"]
            if sync:
                cmd += ["--sync", f"0:{sync}"]
            cmd.append(p(src))
        run(cmd)

    mkv("w_core69.mkv", [("m.flac", "eng", "DTS-HD", 0), ("m.flac", "eng", "core", 69), ("w.ac3", "eng", "AC-3", 0),
                         ("w20.ac3", "eng", "AC-3 2.0", 0), ("w.ac3", "eng", "AC-3 late", 35),
                         ("other.ac3", "eng", "AC-3 other", 0), ("w.ac3", "cze", "AC-3 cze", 0)])
    mkv("w_hd69.mkv", [("m.flac", "eng", "DTS-HD", 69), ("m.flac", "eng", "core", 0), ("w.ac3", "eng", "AC-3", 0)])
    mkv("w_gap.mkv", [("m.flac", "eng", "DTS-HD", 0), ("gap.flac", "eng", "core", 0), ("w.ac3", "eng", "AC-3", 0),
                      ("w.ac3", "eng", "AC-3 CodecDelay", 0)])
    run(["mkvpropedit", "-q", p("w_gap.mkv"), "--edit", "track:a4", "--set", "codec-delay=5333333"])
    mkv("w_hdgap.mkv", [("gap.flac", "eng", "DTS-HD", 0), ("m.flac", "eng", "core", 0), ("w.ac3", "eng", "AC-3", 0)])
    for f in os.listdir(out):
        if f.endswith((".wav", ".flac", ".ac3")):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "control_media")
