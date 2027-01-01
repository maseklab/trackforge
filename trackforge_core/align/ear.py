"""Listening to a whole track once: when something begins to sound in 24 bands, how loud it is and when somebody speaks."""
import math
from dataclasses import dataclass

import numpy as np

from ..dsp import SR_MEASURE, next_fast_len
from ..measure import channel_mixes

STEP = 40                                    # samples: 5 ms
RATE = SR_MEASURE // STEP                    # values of the fine features per second
THIN = 4                                     # fine values in a coarse one
COARSE = RATE // THIN                        # 50 per second
BANDS, NFFT = 24, 256
LOW, HIGH = 90.0, 3800.0                     # Hz
FLOOR = 10 ** (-75 / 10)
UNIT = 0.25                                  # dB of one step of the stored onsets (uint8)
LOCAL, QUIET = 2 * COARSE, 0.3               # a busy stretch is turned down to the others; what counts as busy
POWER, SPREAD, PACE = 0.6, 0.03, 0.1
TALK = SR_MEASURE // COARSE                  # samples of one value of the speech: 20 ms, seen through a window twice as long


@dataclass
class Ear:
    """What is heard of a whole track, on the timeline of the container."""
    onsets: dict                             # mix → uint8 (BANDS, values), RATE per second
    level: np.ndarray                        # dB of every 5 ms (all channels together)
    speech: np.ndarray                       # dB of the voices (centre channel or everything), COARSE per second

    @property
    def seconds(self):
        return len(self.level) / RATE


def _band_matrix():
    f = np.fft.rfftfreq(NFFT, 1 / SR_MEASURE)
    edges = np.geomspace(LOW, HIGH, BANDS + 1)
    m = np.zeros((BANDS, len(f)))
    for k in range(BANDS):
        s = (f >= edges[k]) & (f < edges[k + 1])
        if not s.any():
            s[np.argmin(np.abs(f - math.sqrt(edges[k] * edges[k + 1])))] = True
        m[k, s] = 1.0
    return m


_MATRIX = _band_matrix()
_WINDOW = np.hanning(NFFT)

ALIVE = 0.02                                 # share of the moments with a sound: a signal with less (the sides of a mono film) says nothing


def onsets(x, n):
    """Onsets of a mono signal (±1) in bands: n values of 5 ms, in steps of UNIT dB. x begins NFFT / 2 before the first value."""
    out = np.empty((BANDS, n), np.float32)
    at = np.arange(NFFT)[None]
    for a in range(0, n, 12000):
        b = min(n, a + 12000)
        p = np.abs(np.fft.rfft(x[at + STEP * np.arange(a, b)[:, None]] * _WINDOW, axis=1)) ** 2 / (_WINDOW.sum() ** 2 / 4)
        out[:, a:b] = 10 * np.log10(p @ _MATRIX.T + FLOOR).T
    d = np.zeros_like(out)
    d[:, 2:] = np.maximum(0, out[:, 2:] - out[:, :-2])
    return np.minimum(255, d / UNIT + 0.5).astype(np.uint8)


_TALK_WINDOW = np.hanning(2 * TALK)
_VOICE = (lambda f: (f >= 300) & (f <= 3000))(np.fft.rfftfreq(2 * TALK, 1 / SR_MEASURE))


def _speech(x, n):
    """How loud (dB) 300–3000 Hz are in n steps of 20 ms; x begins TALK / 2 before the first one."""
    at = np.arange(2 * TALK)[None] + TALK * np.arange(n)[:, None]
    return 10 * np.log10((np.abs(np.fft.rfft(x[at] * _TALK_WINDOW, axis=1)) ** 2)[:, _VOICE].sum(1) + 1e-5)


def talk(ear, smooth=7, base=4 * COARSE):
    """When somebody speaks: the level of the voices against its surroundings of 4 s. Both languages speak at the same time, so in a
    scene with nothing but dialogue this is all there is to go by (to about 0.2 s)."""
    e = ear.speech
    if len(e) < 4 * base:
        return np.zeros((1, len(e)), np.float32)
    w = np.hanning(smooth + 2)[1:-1]
    e = np.convolve(e, w / w.sum(), "same")
    d = e - np.convolve(e, np.ones(base) / base, "same")
    v = np.convolve(d * d, np.ones(4 * base) / (4 * base), "same")
    return (d / np.sqrt(v + 4)).astype(np.float32)[None]


def listen(read, total, check=None, piece=60):
    """Ear of a track. read(a, b) gives the samples a…b (SR_MEASURE, int16 or ±32768, samples × channels), zeros outside of it."""
    parts, level, speech = {}, [], []
    n, lead = piece * SR_MEASURE, SR_MEASURE
    done = 0
    for a in range(0, total, n):
        if check:
            check()
        b = min(total, a + n)
        x = np.asarray(read(a - lead, b + NFFT), dtype=np.float64) / 32768
        cells, skip = -(-(b - a) // STEP), lead // STEP
        for name, y in channel_mixes(x).items():
            y = np.concatenate([np.zeros(NFFT // 2), y, np.zeros(NFFT)])
            parts.setdefault(name, []).append((done, onsets(y, skip + cells)[:, skip:]))
        y = x[:, 2] if x.shape[1] >= 3 else x.mean(axis=1)
        speech.append(_speech(np.concatenate([y[lead - TALK // 2:], np.zeros(2 * TALK)]), -(-(b - a) // TALK)))
        own = x[lead:lead + cells * STEP]
        own = np.pad(own, ((0, cells * STEP - len(own)), (0, 0)))
        level.append(np.sqrt(np.mean(own.reshape(cells, -1) ** 2, axis=1)))
        done += cells
    out = {}
    for name, got in parts.items():
        out[name] = np.zeros((BANDS, done), np.uint8)
        for at, v in got:
            out[name][:, at:at + v.shape[1]] = v
    level, speech = (np.concatenate(v) if v else np.zeros(0) for v in (level, speech))
    return Ear({k: v for k, v in out.items() if v.shape[1] and np.mean(v.any(axis=0)) >= ALIVE}, 20 * np.log10(np.maximum(level, 1e-5)), speech)


def pairs_of(film, dub, same_lang=False):
    """Which signals are compared: [(mix of the film, mix of the dub)]."""
    out = [(k, k) for k in ("no_center", "side") if k in film.onsets and k in dub.onsets]
    if "no_center" in film.onsets and "no_center" not in dub.onsets and not same_lang:
        out.append(("no_center", "full"))
    if "no_center" in dub.onsets and "no_center" not in film.onsets and not same_lang:
        out.append(("full", "no_center"))
    return out + [("full", "full")]


def coarse(v):
    """50 values per second of every band, made so that a chance match is equally (un)likely everywhere in every film:
    a busy stretch (loud music, a crowd) is turned down; what all the bands do together (any bang) says no more than what one of them
    does by itself; and a rhythm, which fits with itself on every beat, does not weigh more than single sounds. On two versions of
    the same film the right place stands out three to seven times more than with the plain values."""
    n = v.shape[1] // THIN * THIN
    if n < 2 * COARSE * THIN:
        return np.zeros((BANDS, n // THIN), np.float32)
    x = (v[:, :n].reshape(BANDS, n // THIN, THIN).sum(2, dtype=np.float32) * UNIT) ** POWER
    x -= x.mean(1, keepdims=True)
    x /= x.std(1, keepdims=True) + 1e-9
    e = np.concatenate([[0.0], np.cumsum((x * x).mean(0), dtype=np.float64)])
    i = np.arange(x.shape[1])
    lo, hi = np.maximum(0, i - LOCAL // 2), np.minimum(x.shape[1], i + LOCAL // 2)
    x /= np.sqrt((e[hi] - e[lo]) / np.maximum(1, hi - lo) + QUIET).astype(np.float32)
    w, q = np.linalg.eigh(x @ x.T / x.shape[1])
    x = ((q / np.sqrt(np.maximum(w, 0) + SPREAD)) @ q.T).astype(np.float32) @ x
    size = next_fast_len(x.shape[1])
    f = np.fft.rfft(x, size, axis=1)
    p = (np.abs(f) ** 2).mean(0)
    k = max(1, len(p) // 400)
    c = np.concatenate([[0.0], np.cumsum(np.pad(p, k, "edge"))])
    p = (c[2 * k + 1:] - c[:-2 * k - 1]) / (2 * k + 1)
    f /= np.sqrt(p / (p.mean() + 1e-12) + PACE)
    x = np.fft.irfft(f, size, axis=1)[:, :x.shape[1]].astype(np.float32)
    return x / (math.sqrt(float((x * x).mean())) + 1e-9)
