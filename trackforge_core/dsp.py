"""Signal processing with numpy only (no scipy): cross-correlation, polyphase resampling, onset envelope.

The functions reproduce what the desktop app computed with scipy.signal.correlate and scipy.signal.resample_poly
(Kaiser window, beta 5). The core computes in float64 regardless of the numpy version, so the results do not
depend on the machine; against scipy (float32) they differ only in rounding.
"""
from fractions import Fraction
from math import gcd

import numpy as np

SR_MEASURE = 8000          # measuring sample rate (Hz)
ENV_STEP = 80              # onset envelope: 80 samples = 10 ms → 100 values per second


def next_fast_len(n):
    """Smallest 5-smooth number (2^a 3^b 5^c) >= n – a fast FFT length."""
    if n <= 6:
        return max(1, n)
    best = 1 << (int(n - 1).bit_length())
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            q = -(-n // p35)                     # ceil(n / p35)
            p2 = 1 << (int(q - 1).bit_length())  # next power of two >= q
            cand = p2 * p35
            if cand >= n and cand < best:
                best = cand
            p35 *= 3
        p5 *= 5
    return best


def correlate_full(a, b):
    """Full cross-correlation like scipy.signal.correlate(a, b, mode='full', method='fft').
    Index k of the result corresponds to lag k - (len(b) - 1)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    n = len(a) + len(b) - 1
    nfft = next_fast_len(n)
    fa = np.fft.rfft(a, nfft)
    fb = np.fft.rfft(b[::-1], nfft)
    return np.fft.irfft(fa * fb, nfft)[:n]


def _firwin_lowpass(numtaps, cutoff, beta=5.0):
    """Windowed-sinc low-pass like scipy.signal.firwin(numtaps, cutoff, window=('kaiser', beta)), cutoff
    relative to Nyquist, gain 1 at DC."""
    alpha = 0.5 * (numtaps - 1)
    m = np.arange(numtaps, dtype=np.float64) - alpha
    h = cutoff * np.sinc(cutoff * m)
    h *= np.kaiser(numtaps, beta)
    h /= np.sum(h)
    return h


def _upfirdn_len(len_h, in_len, up, down):
    return (((in_len - 1) * up + len_h) - 1) // down + 1


def resample_poly(x, up, down, chunk=65536):
    """Polyphase resampling by up/down like scipy.signal.resample_poly(x, up, down) (Kaiser, beta 5,
    padtype 'constant'). Returns float64."""
    x = np.asarray(x, dtype=np.float64)
    up, down = int(up), int(down)
    if up < 1 or down < 1:
        raise ValueError("up and down must be >= 1")
    g = gcd(up, down)
    up //= g
    down //= g
    if up == down == 1:
        return x.copy()
    n_in = len(x)
    n_out = n_in * up
    n_out = n_out // down + bool(n_out % down)
    max_rate = max(up, down)
    f_c = 1.0 / max_rate
    half_len = 10 * max_rate
    h = _firwin_lowpass(2 * half_len + 1, f_c) * up
    n_pre_pad = (down - half_len % down)
    n_post_pad = 0
    n_pre_remove = (half_len + n_pre_pad) // down
    while _upfirdn_len(len(h) + n_pre_pad + n_post_pad, n_in, up, down) < n_out + n_pre_remove:
        n_post_pad += 1
    h = np.concatenate((np.zeros(n_pre_pad), h, np.zeros(n_post_pad)))
    L = len(h)
    # Polyphase matrix: H[p, m] = h[p + up*m]
    M = -(-L // up)
    hp = np.zeros(up * M)
    hp[:L] = h
    H = hp.reshape(M, up).T                      # shape (up, M)
    taps = np.arange(M)
    xp = np.concatenate((x, [0.0]))              # index n_in = zero (for out-of-range samples)
    y = np.empty(n_out, dtype=np.float64)
    for s in range(0, n_out, chunk):
        k = np.arange(s, min(n_out, s + chunk), dtype=np.int64) + n_pre_remove
        t = k * down
        p = t % up
        base = t // up
        idx = base[:, None] - taps[None, :]
        idx = np.where((idx >= 0) & (idx < n_in), idx, n_in)
        y[s:s + len(k)] = np.einsum("ij,ij->i", H[p], xp[idx])
    return y


def stretch_by_resample(samples, tempo):
    """Stretches the signal by 1/tempo with resampling (changes the pitch exactly like a PAL speed-up does)."""
    if abs(1.0 - tempo) < 1e-9:
        return samples
    fr = Fraction(1.0 / tempo).limit_denominator(5000)
    return resample_poly(samples, fr.numerator, fr.denominator).astype(np.float32)


def onset_envelope(x, step=ENV_STEP):
    """RMS envelope in 10 ms steps, positive differences only (onsets)."""
    n = (len(x) // step) * step
    env = np.sqrt(np.mean(x[:n].reshape(-1, step) ** 2, axis=1))
    return np.maximum(0, np.diff(env, prepend=env[0]))


def xcorr_offset(ag, ab, envelope=False, sr=SR_MEASURE):
    """Cross-correlation of two pieces. Returns (offset_s, quality); offset = how much later the content of ag is
    than in ab. Quality = main peak / strongest side peak (~1.0 = noise, > 1.5 = clear match).
    Same computation as the desktop app's xcorr_offset (verification and phase 0)."""
    if ag is None or ab is None or len(ag) < 100 or len(ab) < 100:
        return None, 0.0
    if envelope:
        sig_g = onset_envelope(ag)
        sig_b = onset_envelope(ab)
        rate = sr / ENV_STEP
        guard = 5
    else:
        sig_g, sig_b = ag, ab
        rate = float(sr)
        guard = int(0.05 * sr)
    sig_g = sig_g - np.mean(sig_g)
    sig_b = sig_b - np.mean(sig_b)
    if not np.any(sig_g) or not np.any(sig_b):
        return None, 0.0
    corr = correlate_full(sig_g, sig_b)
    k = int(np.argmax(corr))
    peak = float(corr[k])
    if peak <= 0:
        return None, 0.0
    masked = corr.copy()
    masked[max(0, k - guard):k + guard + 1] = -np.inf
    mx = np.max(masked)
    second = float(mx) if np.isfinite(mx) else 0.0
    quality = peak / second if second > 0 else 99.0
    return (k - (len(sig_b) - 1)) / rate, quality


def radar_offset(ag, ab, envelope=False, sr=SR_MEASURE):
    """Offset of one radar window (the desktop app's compute_audio_offset): classic = raw signal without removing
    the mean, envelope = onset envelope at 100 values per second. Returns seconds, or None for an empty piece."""
    ag = np.asarray(ag, dtype=np.float32)
    ab = np.asarray(ab, dtype=np.float32)
    if len(ag) == 0 or len(ab) == 0:
        return None
    if envelope:
        n_g = (len(ag) // ENV_STEP) * ENV_STEP
        n_b = (len(ab) // ENV_STEP) * ENV_STEP
        if n_g == 0 or n_b == 0:
            return None
        env_g = onset_envelope(ag)
        env_b = onset_envelope(ab)
        corr = correlate_full(env_g - np.mean(env_g), env_b - np.mean(env_b))
        return float((np.argmax(corr) - (len(env_b) - 1)) / 100.0)
    corr = correlate_full(ag, ab)
    return float((np.argmax(corr) - (len(ab) - 1)) / sr)
