"""How good an audio track really is (0.36.0-dev.5, alpha): not what its header promises, but what is heard in it.

A dub of 640 kb/s can be made from a worn tape, and 5.1 can be a stereo spread over six channels. A few seconds at a dozen places say how
high the sound reaches, which channels have something of their own, how much it hisses in quiet moments and whether it is overdriven –
enough to choose between two copies of the same dub. Only reads.
"""
import math

import numpy as np

from .measure import extract_window, stream_info

RATE, NFFT, HOP = 48000, 4096, 2048
PLACES, SECONDS = 16, 6.0
DOWN = 62.0                                  # dB under the loudest band: what lies lower is not heard as a part of the sound
NEEDLE = 9.0                                 # … and this much over what is left above 22.5 kHz, where there is usually nothing
RICH = 45.0                                  # dB under the loudest band: if more than this is left there and comes and goes with the sound, it belongs to it
MONO, EMPTY, ALIKE = -34.0, -50.0, 0.985     # dB of the sides against the middle; dB of a channel against the loudest one; correlation of two channels
FLAT = -5.0                                  # dB: how even the spectrum of a hiss is
CLIP, CLIPPED = 32600, 2e-5                  # a sample this high three times in a row is cut off; share of such samples that is too much
LAYOUTS = {1: ["C"], 2: ["L", "R"], 3: ["L", "R", "C"], 6: ["L", "R", "C", "LFE", "Ls", "Rs"], 8: ["L", "R", "C", "LFE", "Lb", "Rb", "Ls", "Rs"]}


def _db(x):
    return 10 * math.log10(max(float(x), 1e-12))


def _spectra(x):
    """Power of frames × frequencies of a mono signal (±1), in dB against a full sine."""
    n = (len(x) - NFFT) // HOP
    if n < 1:
        return None
    w = np.hanning(NFFT)
    f = np.lib.stride_tricks.sliding_window_view(x, NFFT)[::HOP][:n]
    return 10 * np.log10(np.abs(np.fft.rfft(f * w, axis=1)) ** 2 / (w.sum() ** 2 / 4) + 1e-14)


def _top(loud, swing):
    """The highest frequency (Hz) that still belongs to the sound. loud: dB of every frequency in loud moments; swing: how much louder (dB) it
    is above 22.5 kHz in them than in quiet ones."""
    f = np.fft.rfftfreq(NFFT, 1 / RATE)
    k = 17                                                     # 200 Hz
    s = np.convolve(np.pad(loud, k // 2, mode="edge"), np.ones(k) / k, "valid")
    silence = float(np.median(s[f > 22500]))
    most = float(np.max(s[(f > 100) & (f < 4000)]))
    if silence > most - RICH and swing > NEEDLE:               # the sound of a disc may reach to the very end: then that is no silence
        silence = most - 2 * DOWN
    ok = np.nonzero((s > max(most - DOWN, silence + NEEDLE)) & (f < 22500))[0]
    return float(f[ok[-1]]) if len(ok) else 0.0


def _noise(s, level, loud):
    """How far the hiss lies under the loud moments (dB), None = even the quietest moments are music, voices or a room, not a hiss."""
    some = s[level <= np.percentile(level, 3)][:, 70:430]                  # 0.8–5 kHz
    p = (10 ** (some / 10)).mean(axis=0)
    flat = float(np.mean(10 * np.log10(p + 1e-14)) - _db(p.mean()))
    return round(loud - float(np.median(level[level <= np.percentile(level, 3)])), 1) if flat > FLAT else None


def measure(ctx, track, seconds, places=PLACES):
    """What is heard of a track (measure.Track). seconds: length of the file. None = it cannot be read or is silent.
      top_khz   how high the sound reaches (16 = MP3 and older television, 20 and more = a disc)
      layout    what is really in it: "mono", "stereo", "5.1", "7.1"; spread = 5.1 made from stereo
      noise_db  how far the hiss lies under the loud moments (25 = a tape, 40 and more = clean), None = there is none to be heard
      clipped   share of overdriven samples;  loud_db = level of the loud moments"""
    channels = stream_info(ctx, track)[0]
    names = LAYOUTS.get(channels, [str(n) for n in range(channels)])
    at = np.linspace(0.06, 0.92, places) * max(0.0, seconds - SECONDS)
    spectra = []
    power, cross, side, cut, count = np.zeros(channels), np.zeros((channels, channels)), np.zeros(2), 0, 0
    for n, t in enumerate(at):
        ctx.check()
        x = extract_window(ctx, track, float(t), SECONDS, sr=RATE)
        ctx.progress((n + 1) / len(at))
        if x is None:
            continue
        hot = np.abs(x) >= CLIP
        cut += int((hot[2:] & hot[1:-1] & hot[:-2]).sum())
        count += x.size
        x = x / 32768.0
        power += (x ** 2).sum(axis=0)
        cross += x.T @ x
        if channels >= 2:
            side += [((x[:, 0] - x[:, 1]) ** 2).sum() / 2, ((x[:, 0] + x[:, 1]) ** 2).sum() / 2]
        whole = x.sum(axis=1) / max(1.0, math.sqrt(channels))
        s = _spectra(whole)
        if s is not None:
            spectra.append(s)
    if not spectra or not power.sum():
        return None
    s = np.concatenate(spectra)
    level = 10 * np.log10((10 ** (s[:, 8:700] / 10)).sum(axis=1))          # 100 Hz … 8 kHz of every moment
    heard = level > -75                                        # digital silence says nothing about a hiss
    if heard.sum() < 50:
        return None
    s, level = s[heard], level[heard]
    loud = float(np.percentile(level, 90))
    top = s[:, 8:340].max(axis=1)
    busy, end = top >= np.percentile(top, 60), 10 * np.log10((10 ** (s[:, int(22500 * NFFT / RATE) + 1:] / 10)).mean(axis=1))
    out = {"top_khz": round(_top(np.percentile(s[busy], 90, axis=0), float(np.median(end[busy]) - np.percentile(end, 10))) / 1000, 1), "channels": channels, "noise_db": _noise(s, level, loud), "loud_db": round(loud, 1),
           "clipped": round(cut / max(1, count), 7)}
    out.update(_channels(names, power, cross, side))
    return out


def _channels(names, power, cross, side):
    """Which channels have something of their own."""
    most = _db(power.max())
    empty = [n for n, p in zip(names, power) if _db(p) - most < EMPTY]
    r = cross / np.sqrt(np.outer(np.diag(cross), np.diag(cross)) + 1e-20)
    at = {n: i for i, n in enumerate(names)}
    spread = False
    if len(names) < 2:
        layout = "mono"
    else:
        flat = _db(side[0]) - _db(side[1]) < MONO
        layout = "mono" if flat else "stereo"
        back = [n for n in ("Ls", "Rs", "Lb", "Rb") if n in at and n not in empty]
        if "C" in at and "L" in at:
            if back:
                layout = "7.1" if len(back) == 4 else "5.1"
                # the surrounds only repeat the front: somebody made it from stereo. From mono, when the front has one sound and the surrounds have another one in common
                like = lambda x, y: abs(r[at[x], at[y]]) > ALIKE     # noqa: E731
                spread = all(like(b, "L") or like(b, "R") for b in back) or flat and all(like(b, back[0]) for b in back[1:])
            elif "C" not in empty:
                layout = "3.0" if not flat else "mono"
    return {"layout": layout, "spread": bool(spread), "empty": empty}


WORTH = {"mono": 0.0, "stereo": 1.0, "3.0": 1.1, "5.1": 2.0, "7.1": 2.1}


def score(q):
    """One number for choosing between copies of the same dub: the more, the better. Clean and high beats many channels."""
    if not q:
        return -1.0
    s = WORTH.get(q["layout"], 1.0) * (0.3 if q["spread"] else 1.0)
    s += 3.0 * min(1.0, max(0.0, (q["top_khz"] - 6) / 12))     # 6 kHz = nothing, 18 kHz = everything
    s += 2.0 * (1.0 if q["noise_db"] is None else min(1.0, max(0.0, (q["noise_db"] - 20) / 30)))
    s -= 1.0 if q["clipped"] > CLIPPED else 0.0
    return round(s, 2)


def grade(q):
    """"good" | "fair" | "poor" """
    if not q:
        return ""
    noise = 99 if q["noise_db"] is None else q["noise_db"]
    if q["top_khz"] < 9 or noise < 25:
        return "poor"
    return "good" if q["top_khz"] >= 14.5 and noise >= 35 and q["clipped"] <= CLIPPED else "fair"
