#!/usr/bin/env python3
"""TrackForge – rozpoznání komentářů a stop pro nevidomé (AD) mezi zvukovými stopami.

Kombinuje dvě věci:
  1. označení stopy (příznak Commentary / Visual impaired, název stopy),
  2. poslech: každá další stopa stejného jazyka se porovná s hlavní stopou.
     - stejný mix (jiný formát, fallback, downmix) zní prakticky stejně,
     - popis pro nevidomé = stejný film + řeč navíc v pauzách,
     - komentář = film potlačený a přes něj mluví někdo jiný.
Když označení a zvuk nesouhlasí, stopa se nahlásí (typicky „Commentary“ na obyčejné 5.1 kopii).

Použití:
  python track_roles.py "D:\\Filmy\\Film.mkv" "D:\\Složka" [--no-audio] [--csv report.csv]
Nic nemaže ani nemění, jen vypisuje. Mazání a označování je v aplikaci (záložka Komentáře a AD).
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

SR = 8000
FRAME = 800          # 100 ms
WIN = 40.0           # délka jednoho úseku v sekundách
POINTS = 8           # počet úseků 10–90 % filmu

RE_COMMENT = re.compile(r"(?i)(commentary|koment[aá][rř]|director|re[zž]is[eé]r|filmmaker|crew|\bcast\b)")
RE_SCORE = re.compile(r"(?i)(isolated\s*(score|music)|music\s*only|score\s*only|jen\s*hudba)")
RE_AD = re.compile(r"(?i)(audio\s*desc|descriptive|described|\bAD\b|nevidom|audio\s*popis|audiopopis|popis\s*(d[eě]je|obrazu)|visually\s*impaired)")

ROLE_TEXT = {
    "main": "hlavní stopa",
    "same": "stejný mix",
    "commentary": "komentář",
    "ad": "popis pro nevidomé",
    "score": "jen hudba",
    "other": "jiný dabing / mix",
    "unknown": "nelze určit",
}


# ---------------------------------------------------------------------------
# Měření
# ---------------------------------------------------------------------------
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
    """Posun b proti a ve vzorcích (kladný = b je pozdě)."""
    oa, ob = _onset(a), _onset(b)
    n = 1 << int(np.ceil(np.log2(len(oa) + len(ob))))
    c = np.fft.irfft(np.fft.rfft(ob, n) * np.conj(np.fft.rfft(oa, n)), n)
    ml = int(max_lag * 100)
    lags = np.concatenate([np.arange(0, ml + 1), np.arange(-ml, 0)])
    v = np.concatenate([c[:ml + 1], c[-ml:]])
    return int(lags[int(np.argmax(v))] * 80)


def _extract(ffmpeg, path, start, idxs, tmp, creationflags=0):
    """Jedním průchodem FFmpegu vytáhne stejný úsek ze všech zadaných stop (mono, 8 kHz)."""
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{WIN:.3f}", "-i", path]
    outs = []
    for i in idxs:
        o = os.path.join(tmp, f"a{i}.raw")
        cmd += ["-map", f"0:{i}", "-ac", "1", "-ar", str(SR), "-f", "s16le", o]
        outs.append(o)
    subprocess.run(cmd, capture_output=True, creationflags=creationflags)
    res = []
    for o in outs:
        a = np.fromfile(o, dtype=np.int16).astype(np.float32) if os.path.exists(o) else None
        res.append(a if a is not None and len(a) > SR * 5 else None)
        if os.path.exists(o):
            os.remove(o)
    return res


def compare(main, other):
    """Srovná stejný úsek dvou stop. Vrací metriky, nebo None, když je úsek tichý / nepoužitelný.
    match = podíl úseků, kde stopa zní stejně jako hlavní (celé pásmo i pásmo řeči do 3 dB),
    extra = podíl úseků, kde je v pásmu řeči o 8 dB a víc hlasitější než hlavní stopa (řeč navíc)."""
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
    """Z průměrných metrik určí, jak stopa zní. Vrací (role, jistota, důvod)."""
    why = f"shoda s hlavní stopou {m['match'] * 100:.0f} %, řeč navíc {m['extra'] * 100:.0f} %"
    if m["match"] >= 0.80 and m["extra"] < 0.04:
        return "same", "vysoká", "zní stejně jako hlavní stopa (jiný formát, kopie, fallback); " + why
    if m["extra"] >= 0.04 and m["match"] >= 0.60:
        return "ad", ("vysoká" if m["extra"] >= 0.08 else "střední"), "stejný film + řeč navíc v pauzách; " + why
    if m["extra"] >= 0.04:
        return "commentary", ("vysoká" if m["extra"] >= 0.08 and m["match"] < 0.45 else "střední"), \
            "film je potlačený a přes něj mluví někdo jiný; " + why
    return "other", "střední", "jiný zvuk se stejnou stavbou (jiný dabing nebo jiný mix); " + why


def label_role(t):
    """Role podle označení stopy (příznak nebo název), nebo None."""
    title = t.get("title") or ""
    if t.get("comment") or RE_COMMENT.search(title):
        return "commentary"
    if t.get("visual_impaired") or RE_AD.search(title):
        return "ad"
    if RE_SCORE.search(title):
        return "score"
    return None


def _is_lossless(t):
    c = (t.get("codec") or "").lower()
    return 1 if c in ("truehd", "mlp", "flac") or c.startswith("pcm") or (c == "dts" and not t.get("bit_rate")) else 0


def analyze_tracks(ffmpeg, path, tracks, duration, use_audio=True, creationflags=0, cancel=None, progress=None):
    """tracks: seznam dictů idx, lang, codec, channels, bit_rate, title, comment, visual_impaired.
    Vrací {idx: výsledek}; výsledek obsahuje role, label, audio, confidence, reason, mismatch, propose."""
    lab = {t["idx"]: label_role(t) for t in tracks}
    aud = {t["idx"]: (None, "-", "") for t in tracks}
    by_lang = {}
    for t in tracks:
        by_lang.setdefault(t.get("lang") or "und", []).append(t)

    jobs = []
    for lang, ts in by_lang.items():
        plain = [t for t in ts if lab[t["idx"]] is None]
        if not plain:
            continue  # všechny stopy jazyka jsou označené, není s čím porovnat
        main = sorted(plain, key=lambda t: (-_is_lossless(t), -(t.get("bit_rate") or 0), -(t.get("channels") or 0), t["idx"]))[0]
        aud[main["idx"]] = ("main", "-", "hlavní stopa jazyka")
        others = [t for t in ts if t["idx"] != main["idx"]]
        if others and use_audio and duration and duration > 120:
            jobs.append((main, others))

    if jobs:
        tmp = tempfile.mkdtemp(prefix="tf_roles_")
        workers = max(1, min(POINTS, os.cpu_count() or 2))
        try:
            points = list(enumerate(np.linspace(0.10, 0.90, POINTS)))
            for jn, (main, others) in enumerate(jobs):
                idxs = [main["idx"]] + [t["idx"] for t in others]

                def _one(pn_p, jn=jn, idxs=idxs):
                    """Jeden úsek ve vlastním FFmpegu – úseky běží souběžně na všech jádrech."""
                    pn, p = pn_p
                    if cancel and cancel():
                        return None
                    d = os.path.join(tmp, f"j{jn}p{pn}")
                    os.makedirs(d, exist_ok=True)
                    return _extract(ffmpeg, path, p * duration, idxs, d, creationflags)

                acc = {t["idx"]: [] for t in others}
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    for pn, data in enumerate(ex.map(_one, points)):
                        if cancel and cancel():
                            raise KeyboardInterrupt
                        for t, d in zip(others, data[1:]):
                            r = compare(data[0], d)
                            if r:
                                acc[t["idx"]].append(r)
                        if progress:
                            progress((jn * POINTS + pn + 1) / (len(jobs) * POINTS))
                for t in others:
                    rs = acc[t["idx"]]
                    if len(rs) < 3:
                        aud[t["idx"]] = ("unknown", "-", "zvuk se nepodařilo změřit")
                    else:
                        m = {k: float(np.median([r[k] for r in rs])) for k in rs[0]}
                        aud[t["idx"]] = classify(m)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    out = {}
    for t in tracks:
        i = t["idx"]
        lr = lab[i]
        ar, conf, why = aud[i]
        r = {"label": lr, "audio": ar, "mismatch": False, "propose": False}
        if lr:
            ltxt = f"označeno jako {ROLE_TEXT[lr]}"
            if ar == lr:
                r.update(role=lr, confidence="jistá", reason=f"{ltxt} a zvuk to potvrzuje; {why}", propose=True)
            elif ar in ("commentary", "ad"):
                r.update(role=lr, confidence="vysoká", mismatch=True, propose=True,
                         reason=f"{ltxt}, ale zní spíš jako {ROLE_TEXT[ar]}; {why}")
            elif ar == "same":
                r.update(role="same", confidence="vysoká", mismatch=True,
                         reason=f"{ltxt}, ale zní stejně jako hlavní stopa – nejspíš chybný název; {why}")
            elif ar == "other":
                r.update(role=lr, confidence="střední", propose=(lr != "score"),
                         reason=f"{ltxt}; zvuk to jasně nepotvrdil (možná tichý komentář nebo jiný mix); {why}")
            else:
                r.update(role=lr, confidence="podle názvu", propose=(lr != "score"),
                         reason=f"{ltxt}; zvukem neověřeno ({why or 'není s čím porovnat'})")
        else:
            if ar in ("commentary", "ad"):
                r.update(role=ar, confidence=conf, mismatch=True, propose=True,
                         reason=f"NEOZNAČENO, podle zvuku {ROLE_TEXT[ar]}; {why}")
            elif ar:
                r.update(role=ar, confidence=conf, reason=why)
            else:
                r.update(role="unknown", confidence="-", reason="jediná stopa jazyka" if len(by_lang.get(t.get("lang") or "und", [])) == 1 else "neměřeno")
        out[i] = r
    return out


# ---------------------------------------------------------------------------
# Samostatné spuštění (výpis bez zásahu do souborů)
# ---------------------------------------------------------------------------
def _find(name):
    p = shutil.which(name)
    if p:
        return p
    for c in (rf"C:\Program Files\ffmpeg\bin\{name}.exe", rf"C:\ffmpeg\bin\{name}.exe"):
        if os.path.exists(c):
            return c
    return name


def probe_tracks(ffprobe, path):
    r = subprocess.run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", path],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    d = json.loads(r.stdout or "{}")
    dur = float(d.get("format", {}).get("duration", 0) or 0)
    tracks = []
    for s in d.get("streams", []):
        if s.get("codec_type") != "audio":
            continue
        tags = {k.lower(): v for k, v in s.get("tags", {}).items()}
        disp = s.get("disposition", {})
        br = int(float(s.get("bit_rate") or tags.get("bps") or 0))
        tracks.append({"idx": s["index"], "lang": (tags.get("language") or "und").lower(), "codec": s.get("codec_name", ""),
                       "channels": int(s.get("channels") or 0), "bit_rate": br, "title": tags.get("title", ""),
                       "comment": disp.get("comment", 0) == 1, "visual_impaired": disp.get("visual_impaired", 0) == 1})
    return tracks, dur


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--no-audio", action="store_true", help="jen podle označení, bez poslechu (rychlé)")
    ap.add_argument("--csv", help="uložit výsledky do CSV")
    a = ap.parse_args()
    ffmpeg, ffprobe = _find("ffmpeg"), _find("ffprobe")
    files = []
    for p in a.paths:
        if os.path.isdir(p):
            for root, _, fs in os.walk(p):
                files += [os.path.join(root, f) for f in sorted(fs) if f.lower().endswith(".mkv")]
        else:
            files.append(p)
    rows = []
    for f in files:
        tracks, dur = probe_tracks(ffprobe, f)
        print(f"== {os.path.basename(f)}")
        if len(tracks) < 2:
            print("   (méně než dvě zvukové stopy)")
            continue
        try:
            res = analyze_tracks(ffmpeg, f, tracks, dur, use_audio=not a.no_audio)
        except KeyboardInterrupt:
            print("Přerušeno.")
            break
        for t in tracks:
            r = res[t["idx"]]
            mark = "SMAZAT?" if r["propose"] else ("POZOR " if r["mismatch"] else "")
            print(f"   [{t['idx']}] {t['lang']} {t['codec']} {t['channels']}ch {t['title'][:30]!r:32} -> "
                  f"{ROLE_TEXT[r['role']]:20} {r['confidence']:12} {mark:8} {r['reason']}")
            rows.append([f, t["idx"], t["lang"], t["codec"], t["channels"], t["title"], ROLE_TEXT[r["role"]],
                         r["confidence"], "ano" if r["propose"] else "", "ano" if r["mismatch"] else "", r["reason"]])
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["soubor", "stopa", "jazyk", "formát", "kanály", "název", "výsledek", "jistota", "návrh smazat", "nesoulad", "důvod"])
            w.writerows(rows)
        print(f"CSV: {a.csv}")


if __name__ == "__main__":
    sys.exit(main())
