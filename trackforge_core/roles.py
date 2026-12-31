"""Commentary and audio description (AD) among the audio tracks of a file.

Two things are combined:
  1. the label of a track (Commentary / Visual impaired flag, track name),
  2. listening: every further track of a language is compared with the main track of that language:
     - same mix (other format, fallback, downmix) sounds practically the same,
     - audio description = the same film + extra speech in the pauses,
     - commentary = the film is turned down and somebody else talks over it.
When the label and the sound disagree, the track is reported (typically "Commentary" on a plain 5.1 copy).

The computation is the one of the desktop app since 0.1.0-dev.1 (roles_*), unchanged. The result is codes and
numbers; the sentences are in trackforge_core.texts.
"""
import os
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .context import Cancelled

SR = 8000
FRAME = 800          # 100 ms
WIN = 40.0           # length of one piece in seconds
POINTS = 8           # number of pieces 10–90 % of the film

RE_COMMENT = re.compile(r"(?i)(commentary|koment[aá][rř]|director|re[zž]is[eé]r|filmmaker|crew|\bcast\b)")
RE_SCORE = re.compile(r"(?i)(isolated\s*(score|music)|music\s*only|score\s*only|jen\s*hudba)")
RE_AD = re.compile(r"(?i)(audio\s*desc|descriptive|described|\bAD\b|nevidom|audio\s*popis|audiopopis|popis\s*(d[eě]je|obrazu)|visually\s*impaired)")

ROLES = ("main", "same", "commentary", "ad", "score", "other", "unknown")


# ---------------------------------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------------------------------
def _band(x, lo, hi):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def _frames_db(x):
    n = (len(x) // FRAME) * FRAME
    e = np.mean(x[:n].reshape(-1, FRAME) ** 2, axis=1)
    return 10 * np.log10(e + 1e-3)


def _onset(x, step=80):
    n = (len(x) // step) * step
    e = np.sqrt(np.mean(x[:n].reshape(-1, step) ** 2, axis=1))
    s = np.maximum(0, np.diff(e, prepend=e[0]))
    return s - s.mean()


def _lag(a, b, max_lag=2.0):
    """Offset of b against a in samples (positive = b is late)."""
    oa, ob = _onset(a), _onset(b)
    n = 1 << int(np.ceil(np.log2(len(oa) + len(ob))))
    c = np.fft.irfft(np.fft.rfft(ob, n) * np.conj(np.fft.rfft(oa, n)), n)
    ml = int(max_lag * 100)
    lags = np.concatenate([np.arange(0, ml + 1), np.arange(-ml, 0)])
    v = np.concatenate([c[:ml + 1], c[-ml:]])
    return int(lags[int(np.argmax(v))] * 80)


def _extract(ctx, path, start, idxs, tmp):
    """One FFmpeg pass takes the same piece out of all given tracks (mono, 8 kHz)."""
    cmd = [ctx.tools.ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{WIN:.3f}", "-i", path]
    outs = []
    for i in idxs:
        o = os.path.join(tmp, f"a{i}.raw")
        cmd += ["-map", f"0:{i}", "-ac", "1", "-ar", str(SR), "-f", "s16le", o]
        outs.append(o)
    ctx.run_raw(cmd)
    res = []
    for o in outs:
        a = np.fromfile(o, dtype=np.int16).astype(np.float32) if os.path.exists(o) else None
        res.append(a if a is not None and len(a) > SR * 5 else None)
        if os.path.exists(o):
            os.remove(o)
    return res


def compare(main, other):
    """Compares the same piece of two tracks. Returns metrics, or None when the piece is silent / unusable.
    match = share of 100 ms frames where the track sounds like the main one (full band and speech band within 3 dB),
    extra = share of frames where the speech band is 8 dB or more louder than the main track (extra speech)."""
    if main is None or other is None:
        return None
    lag = _lag(main, other)
    if lag > 0:
        other = other[lag:]
    elif lag < 0:
        main = main[-lag:]
    n = min(len(main), len(other))
    main, other = main[:n], other[:n]
    mf, of = _frames_db(main), _frames_db(other)
    ms, os_ = _frames_db(_band(main, 300, 3400)), _frames_db(_band(other, 300, 3400))
    floor_m, floor_o = np.percentile(mf, 20), np.percentile(of, 20)
    active = (mf > floor_m + 6) | (of > floor_o + 6)
    if active.sum() < 20:
        return None
    both = (mf > floor_m + 6) & (of > floor_o + 6)
    gain = float(np.median((mf - of)[both])) if both.sum() > 10 else 0.0
    of, os_ = of + gain, os_ + gain
    d_full, d_sp = of - mf, os_ - ms
    match = float(np.mean((np.abs(d_full[active]) <= 3) & (np.abs(d_sp[active]) <= 3)))
    extra = float(np.mean(d_sp[active] >= 8))
    return {"match": match, "extra": extra, "lag_ms": lag / SR * 1000}


def classify(m):
    """From the median metrics decides how the track sounds. Returns (role, confidence code, audio reason code)."""
    if m["match"] >= 0.80 and m["extra"] < 0.04:
        return "same", "high", "audio_same"
    if m["extra"] >= 0.04 and m["match"] >= 0.60:
        return "ad", ("high" if m["extra"] >= 0.08 else "medium"), "audio_ad"
    if m["extra"] >= 0.04:
        return "commentary", ("high" if m["extra"] >= 0.08 and m["match"] < 0.45 else "medium"), "audio_commentary"
    return "other", "medium", "audio_other"


def label_role(t):
    """Role by the label of a track (flag or name), or None."""
    title = t.get("title") or ""
    if t.get("comment") or RE_COMMENT.search(title):
        return "commentary"
    if t.get("visual_impaired") or RE_AD.search(title):
        return "ad"
    if RE_SCORE.search(title):
        return "score"
    return None


DTS_CORE_MAX_BPS = 1_600_000   # the DTS core alone has at most 1509 kbit/s; a higher rate (e.g. from the BPS tag) is DTS-HD


def _is_lossless(t):
    c = (t.get("codec") or "").lower()
    br = int(t.get("bit_rate") or 0)
    return 1 if c in ("truehd", "mlp", "flac") or c.startswith("pcm") or (c == "dts" and (not br or br > DTS_CORE_MAX_BPS)) else 0


def tracks_from_probe(audio):
    """Audio tracks from trackforge_core.probe.probe_tracks → input of analyze_roles (as the desktop app converts them)."""
    return [{"idx": a["idx"], "lang": a["lang_raw"], "codec": a.get("codec", ""), "channels": int(a.get("channels") or 0),
             "bit_rate": int(a.get("bit_rate") or 0), "title": a.get("title_raw", ""),
             "comment": bool(a.get("is_comm")), "visual_impaired": bool(a.get("is_ad"))} for a in audio]


def analyze_roles(ctx, path, tracks, duration, use_audio=True):
    """tracks: list of dicts idx, lang, codec, channels, bit_rate, title, comment, visual_impaired.
    Returns {idx: result}. A result has:
      role, label (role by label or None), audio (role by sound or None), confidence (certain/high/medium/by_label/none),
      reason (code), audio_reason (code), metrics ({match, extra, lag_ms, points} or None), mismatch, propose.
    Raises Cancelled when ctx asks to stop."""
    lab = {t["idx"]: label_role(t) for t in tracks}
    aud = {t["idx"]: (None, "none", "", None) for t in tracks}
    by_lang = {}
    for t in tracks:
        by_lang.setdefault(t.get("lang") or "und", []).append(t)

    jobs = []
    for _lang, ts in by_lang.items():
        plain = [t for t in ts if lab[t["idx"]] is None]
        if not plain:
            continue  # all tracks of the language are labeled, nothing to compare with
        main = sorted(plain, key=lambda t: (-_is_lossless(t), -(t.get("bit_rate") or 0), -(t.get("channels") or 0), t["idx"]))[0]
        aud[main["idx"]] = ("main", "none", "main_of_language", None)
        others = [t for t in ts if t["idx"] != main["idx"]]
        if others and use_audio and duration and duration > 120:
            jobs.append((main, others))

    if jobs:
        tmp = tempfile.mkdtemp(prefix="tf_roles_", dir=ctx.temp_dir if ctx.temp_dir and os.path.isdir(ctx.temp_dir) else None)
        workers = max(1, min(POINTS, os.cpu_count() or 2))
        if ctx.workers:
            workers = max(1, min(workers, int(ctx.workers)))
        try:
            points = list(enumerate(np.linspace(0.10, 0.90, POINTS)))
            for jn, (main, others) in enumerate(jobs):
                idxs = [main["idx"]] + [t["idx"] for t in others]

                def _one(pn_p, jn=jn, idxs=idxs):
                    """One piece in its own FFmpeg – the pieces run in parallel on all cores."""
                    pn, p = pn_p
                    if ctx.cancelled():
                        return None
                    d = os.path.join(tmp, f"j{jn}p{pn}")
                    os.makedirs(d, exist_ok=True)
                    return _extract(ctx, path, p * duration, idxs, d)

                acc = {t["idx"]: [] for t in others}
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    for pn, data in enumerate(ex.map(_one, points)):
                        if ctx.cancelled():
                            raise Cancelled()
                        for t, d in zip(others, data[1:]):
                            r = compare(data[0], d)
                            if r:
                                acc[t["idx"]].append(r)
                        ctx.progress((jn * POINTS + pn + 1) / (len(jobs) * POINTS))
                for t in others:
                    rs = acc[t["idx"]]
                    if len(rs) < 3:
                        aud[t["idx"]] = ("unknown", "none", "audio_failed", None)
                    else:
                        m = {k: float(np.median([r[k] for r in rs])) for k in rs[0]}
                        m["points"] = len(rs)
                        role, conf, why = classify(m)
                        aud[t["idx"]] = (role, conf, why, m)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    out = {}
    for t in tracks:
        i = t["idx"]
        lr = lab[i]
        ar, conf, why, metrics = aud[i]
        r = {"idx": i, "label": lr, "audio": ar, "mismatch": False, "propose": False,
             "audio_reason": why, "metrics": metrics}
        if lr:
            if ar == lr:
                r.update(role=lr, confidence="certain", reason="label_confirmed", propose=True)
            elif ar in ("commentary", "ad"):
                r.update(role=lr, confidence="high", mismatch=True, propose=True, reason="label_but_sounds_like")
            elif ar == "same":
                r.update(role="same", confidence="high", mismatch=True, reason="label_but_same")
            elif ar == "other":
                r.update(role=lr, confidence="medium", propose=(lr != "score"), reason="label_unclear")
            else:
                r.update(role=lr, confidence="by_label", propose=(lr != "score"), reason="label_unverified")
        else:
            if ar in ("commentary", "ad"):
                r.update(role=ar, confidence=conf, mismatch=True, propose=True, reason="unlabeled_by_audio")
            elif ar:
                r.update(role=ar, confidence=conf, reason="audio")
            else:
                single = len(by_lang.get(t.get("lang") or "und", [])) == 1
                r.update(role="unknown", confidence="none", reason="only_track_of_language" if single else "not_measured")
        out[i] = r
    return out


def analyze_file(ctx, path, use_audio=True, br_cache=None):
    """Probe + roles of one file, as the desktop app's tab Commentary and AD does it.
    Returns (audio tracks from probe_tracks, {idx: result}, duration)."""
    from .probe import get_duration, probe_tracks
    tracks = probe_tracks(ctx, path, br_cache=br_cache).get("audio", [])
    if len(tracks) < 2:
        return tracks, {}, None
    dur = get_duration(ctx, path) if use_audio else 0
    res = analyze_roles(ctx, path, tracks_from_probe(tracks), dur, use_audio=use_audio)
    return tracks, res, dur
