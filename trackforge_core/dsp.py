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


# ---------------------------------------------------------------------------------------------------
# Anchors (0.35.0-dev.3, CLAUDE.md 8.5 points 1, 2, 15): a robust quality and millisecond resolution
# ---------------------------------------------------------------------------------------------------
ENV_STEP_FINE = 40         # onset envelope for anchors: 40 samples = 5 ms → 200 values per second


def noise_envelope(x, sr=SR_MEASURE, step=ENV_STEP_FINE, nfft=256, band=(1500.0, 3900.0)):
    """Laughter, applause and other noise: energy in 1.5–4 kHz × spectral flatness, as onsets (200 values per second).
    Speech is tonal (low flatness), so the feature follows what both language versions share. None = too short."""
    x = np.asarray(x, dtype=np.float64)
    n_frames = (len(x) - nfft) // step
    if n_frames < 20:
        return None
    idx = np.arange(nfft)[None, :] + step * np.arange(n_frames)[:, None]
    sp = np.abs(np.fft.rfft(x[idx] * np.hanning(nfft)[None, :], axis=1)) ** 2 + 1e-9
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    sel = (freqs >= band[0]) & (freqs <= band[1])
    b = sp[:, sel]
    flat = np.exp(np.mean(np.log(b), axis=1)) / np.mean(b, axis=1)
    f = np.mean(b, axis=1) * flat
    f = np.log1p(f / (np.median(f) + 1e-9))
    return np.maximum(0, np.diff(f, prepend=f[0]))


FEW = 4.0                     # moments that have to agree before a peak of the correlation means anything


def xcorr_peak(sig_g, sig_b, rate, max_lag=1.5, exclude=0.3):
    """Cross-correlation of two equally long features with a robust quality. Returns (offset_s, psr, r):
    offset = how much later the content of sig_g is than in sig_b (positive = the dub has to be delayed more),
    with parabolic interpolation of the peak (better than one step of the feature);
    psr = (peak − median) / standard deviation of the correlation outside ±exclude around the peak – noise is
    about 3–5, a reliable anchor 8 and more (whatever the length of the window or the kind of the signal). In near silence
    one click that meets another click says nothing, however high it stands: fewer than FEW moments behind a peak are noise;
    r = normalised correlation of the whole window. (None, 0.0, 0.0) = nothing to measure."""
    a = np.asarray(sig_g, dtype=np.float64)
    b = np.asarray(sig_b, dtype=np.float64)
    if len(a) < 20 or len(b) < 20:
        return None, 0.0, 0.0
    a = a - np.mean(a)
    b = b - np.mean(b)
    if not np.any(a) or not np.any(b):
        return None, 0.0, 0.0
    n = len(a) + len(b) - 1
    nfft = next_fast_len(n)
    c = np.fft.irfft(np.fft.rfft(a, nfft) * np.conj(np.fft.rfft(b, nfft)), nfft)
    ml = max(1, min(int(max_lag * rate), len(a) - 1, len(b) - 1))
    lags = np.concatenate([np.arange(0, ml + 1), np.arange(-ml, 0)])
    vals = np.concatenate([c[:ml + 1], c[nfft - ml:]])
    order = np.argsort(lags)
    lags, vals = lags[order], vals[order]
    k = int(np.argmax(vals))
    peak = float(vals[k])
    if peak <= 0:
        return None, 0.0, 0.0
    out = vals[np.abs(lags - lags[k]) > exclude * rate]
    if len(out) < 10:
        return None, 0.0, 0.0
    sd = float(np.std(out))
    psr = (peak - float(np.median(out))) / sd if sd > 0 else 99.0
    at = int(lags[k])
    x, y = (a[at:], b) if at >= 0 else (a, b[-at:])
    m = min(len(x), len(y))
    w = np.maximum(x[:m], 0.0) * np.maximum(y[:m], 0.0)    # what every moment gives to the peak
    if float(w.sum()) ** 2 < FEW * float((w * w).sum()):
        psr = min(psr, 5.0)
    d = 0.0
    if 0 < k < len(vals) - 1:
        y0, y1, y2 = float(vals[k - 1]), peak, float(vals[k + 1])
        den = y0 - 2.0 * y1 + y2
        if den < 0:
            d = max(-0.5, min(0.5, 0.5 * (y0 - y2) / den))
    r = peak / float(np.sqrt(np.sum(a * a) * np.sum(b * b)))
    return (float(lags[k]) + d) / rate, float(psr), float(r)


def wave_peak(sig_g, sig_b, sr, center, span=0.008, min_r=0.4):
    """Millisecond refinement of an anchor (8.5 point 15): correlation of the waveforms themselves near `center`
    (seconds, found from the envelope) with sub-sample interpolation. Only for two recordings of the same sound
    (the same language, the same music and effects): r = normalised correlation at the peak must be ≥ min_r and the
    peak must stand out (a periodic sound – a held note – gives several peaks a period apart: then None).
    Returns (offset_s, r); offset as in xcorr_peak. (None, r) = not refined."""
    a = np.asarray(sig_g, dtype=np.float64)
    b = np.asarray(sig_b, dtype=np.float64)
    n = min(len(a), len(b))
    if n < sr:
        return None, 0.0
    a = a[:n] - np.mean(a[:n])
    b = b[:n] - np.mean(b[:n])
    norm = float(np.sqrt(np.sum(a * a) * np.sum(b * b)))
    if norm <= 0:
        return None, 0.0
    nfft = next_fast_len(2 * n - 1)
    c = np.fft.irfft(np.fft.rfft(a, nfft) * np.conj(np.fft.rfft(b, nfft)), nfft)
    lo, hi = int(np.floor((center - span) * sr)), int(np.ceil((center + span) * sr))
    lags = np.arange(lo, hi + 1)
    vals = c[lags % nfft]
    k = int(np.argmax(vals))
    r = float(vals[k]) / norm
    if r < min_r or k == 0 or k == len(vals) - 1:
        return None, r
    # a clear peak: everything further than 1 ms from it is clearly lower
    far = vals[np.abs(lags - lags[k]) > 0.001 * sr]
    if len(far) and float(np.max(far)) > 0.8 * float(vals[k]):
        return None, r
    y0, y1, y2 = float(vals[k - 1]), float(vals[k]), float(vals[k + 1])
    den = y0 - 2.0 * y1 + y2
    d = max(-0.5, min(0.5, 0.5 * (y0 - y2) / den)) if den < 0 else 0.0
    return (float(lags[k]) + d) / sr, r

