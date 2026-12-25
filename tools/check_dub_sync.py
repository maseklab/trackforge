"""TrackForge – kontrola synchronizace dabingu v hotových MKV souborech (verze 2).

Porovná každou českou zvukovou stopu s původní (anglickou nebo jinou) stopou v TÉMŽE souboru.
Měří se ruchy a hudba, které má dabing obvykle stejné jako originál. Řeč se z měření vyřazuje:
  - 5.1 / 7.1 proti 5.1 / 7.1: vynechá se středový kanál, kde jsou dialogy,
  - jinak: rozdíl levého a pravého kanálu (řeč uprostřed se odečte); u mono zvuku celý mix.
Soubory se jen čtou, nic se v nich nemění.

Použití:
  python check_dub_sync.py "D:\\Filmy" --out D:\\TrackForge\\reports
  python check_dub_sync.py "D:\\Filmy" --since-days 60 --jobs 3
  python check_dub_sync.py "D:\\Filmy" --only "Film A" "Film B" --points 16
  python check_dub_sync.py "D:\\Filmy" --out reports\\filmy --jobs 3 --resume   (dlouhý běh: navazuje po přerušení)
  python check_dub_sync.py --recheck reports\\filmy\\dub_sync_report.json --deep --out reports\\filmy_hloubkova
     (hloubková kontrola jen filmů NELZE OVĚŘIT / NEJISTÉ: basy, časování řeči, L−R, bez středu, plný mix)

Výstup (do --out):
  dub_sync_report.md    přehled: k opravě / nejisté / sedí, s časem, kde poslouchat
  dub_sync_report.json  totéž pro opravný nástroj fix_dub_sync.py (obsahuje navrženou opravu)
  dub_sync_points.csv   všechna jednotlivá měření

Potřebuje: Python 3.9+, numpy, FFmpeg (ffmpeg + ffprobe).
"""
import argparse
import concurrent.futures
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

SR = 8000              # měřicí vzorkovací frekvence
STEP = 80              # obálka 100 Hz (10 ms)
WIN = 30.0             # délka měřeného úseku v sekundách
POINTS = 10            # výchozí počet míst ve filmu (4–92 %)
SPAN = (0.04, 0.92)    # konec filmu se vynechává (titulky bývají v dabingu jinak)
MAX_LAG = 10.0         # hledaný rozsah posunu ±10 s
Q_MIN = 1.6            # kvalita, od které se místo vůbec bere
Q_STRONG = 2.5         # silné místo
FIT_TOL = 0.040        # bod sedí na model, když se liší max o 40 ms
OK_TOL = 0.060         # do ±60 ms = synchronní

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CZ_CODES = {"cze", "ces", "cs", "cz"}
SK_CODES = {"slo", "slk", "sk"}

VERDICT_ORDER = ["K OPRAVĚ", "NEJISTÉ", "NELZE OVĚŘIT", "CHYBA", "SEDÍ", "BEZ CZ"]


def tool_from_set(name):
    """Nástroj ze sady TrackForge této verze, když je stažená (aplikací nebo „python -m trackforge_core tools install“)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        from trackforge_core import toolset
        st = toolset.status()
        return getattr(st.tools, name) if st.state == "ready" else None
    except Exception:
        return None
    finally:
        sys.path.pop(0)


def find_tool(name, explicit=None):
    if explicit:
        return explicit
    found = tool_from_set(name) or shutil.which(name)
    if found:
        return found
    here = os.path.dirname(os.path.abspath(__file__))
    for cfg in ("trackforge_config.json", "mkv_master_config.json"):
        for d in (here, os.path.join(here, "..", "legacy"), os.path.join(here, "..")):
            p = os.path.join(d, cfg)
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8") as f:
                        v = json.load(f).get(name)
                    if v and os.path.exists(v):
                        return v
                except Exception:
                    pass
    for cand in (rf"C:\ffmpeg\bin\{name}.exe", rf"C:\Program Files\MKVToolNix\{name}.exe"):
        if os.path.exists(cand):
            return cand
    sys.exit(f"Nenalezen {name}. Zadejte cestu parametrem --{name}.")


def fmt_tc(sec):
    sec = max(0, int(round(sec)))
    return f"{sec // 3600}:{(sec % 3600) // 60:02d}:{sec % 60:02d}"


def probe(ffprobe, path):
    r = subprocess.run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", path],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore", creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def audio_tracks(info):
    tracks = []
    for s in info.get("streams", []):
        if s.get("codec_type") != "audio":
            continue
        tags = {k.lower(): v for k, v in s.get("tags", {}).items()}
        disp = s.get("disposition", {})
        title = tags.get("title", "")
        lang = str(tags.get("language", "und")).lower()
        is_comment = disp.get("comment", 0) == 1 or re.search(r"(?i)\b(commentary|koment[aá][rř])\b", title)
        is_ad = disp.get("visual_impaired", 0) == 1 or re.search(r"(?i)\b(audio description|descriptive|nevidom)\b", title)
        br = s.get("bit_rate") or tags.get("bps") or 0
        try:
            br = int(br)
        except (TypeError, ValueError):
            br = 0
        tracks.append({
            "idx": s["index"], "lang": lang, "title": title, "codec": s.get("codec_name", ""),
            "channels": int(s.get("channels", 2) or 2), "default": disp.get("default", 0) == 1,
            "sample_rate": int(s.get("sample_rate", 48000) or 48000), "bit_rate": br,
            "skip": bool(is_comment or is_ad),
        })
    return tracks


def pick_reference(tracks):
    cands = [t for t in tracks if not t["skip"] and t["lang"] not in CZ_CODES | SK_CODES]
    if not cands:
        return None
    return sorted(cands, key=lambda t: (not t["default"], -t["channels"], t["idx"]))[0]


def no_center_pan(channels):
    """Mono bez středového kanálu (c2 = FC v rozložení 5.1 i 7.1 podle FFmpegu)."""
    return "pan=mono|c0=" + "+".join(f"c{i}" for i in range(channels) if i != 2)


def extract(ffmpeg, path, start, tracks, mode, tmpdir, win=WIN):
    """Jedním čtením souboru vytáhne úsek ze všech zadaných stop. Vrací seznam polí (mono, nebo [L, R])."""
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{win:.3f}", "-i", path]
    outs = []
    for t in tracks:
        o = os.path.join(tmpdir, f"s{t['idx']}.raw")
        cmd += ["-map", f"0:{t['idx']}"]
        if mode == "bez středu":
            cmd += ["-af", no_center_pan(t["channels"]), "-ar", str(SR)]
        else:
            cmd += ["-ac", "2", "-ar", str(SR)]
        cmd += ["-f", "s16le", o]
        outs.append(o)
    r = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    data = []
    for o in outs:
        arr = None
        if r.returncode == 0 and os.path.exists(o) and os.path.getsize(o) > SR * 4:
            arr = np.fromfile(o, dtype=np.int16).astype(np.float32)
            if mode != "bez středu":
                arr = arr[: (len(arr) // 2) * 2].reshape(-1, 2)
        data.append(arr)
        try:
            os.remove(o)
        except OSError:
            pass
    return data


def to_signal(arr, mode):
    """Z vytaženého úseku udělá měřený signál. Pro stereo vrací (rozdíl L−R, plný mix)."""
    if arr is None:
        return None, None
    if mode == "bez středu":
        return arr, arr
    return arr[:, 0] - arr[:, 1], arr[:, 0] + arr[:, 1]


def onset_envelope(x):
    n = (len(x) // STEP) * STEP
    env = np.sqrt(np.mean(x[:n].reshape(-1, STEP) ** 2, axis=1))
    sig = np.maximum(0, np.diff(env, prepend=env[0]))
    return sig - np.mean(sig)


def xcorr(ref, other, max_lag=MAX_LAG):
    """Vrací (posun_s, kvalita). Kladný posun = dabing je oproti originálu POZDĚ."""
    if ref is None or other is None:
        return None, 0.0
    a, b = onset_envelope(ref), onset_envelope(other)
    if len(a) < 200 or len(b) < 200 or not np.any(a) or not np.any(b):
        return None, 0.0
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    rate = SR / STEP
    ml = int(max_lag * rate)
    lags = np.concatenate([np.arange(0, ml + 1), np.arange(-ml, 0)])
    vals = np.concatenate([c[:ml + 1], c[-ml:]])
    k = int(np.argmax(vals))
    peak = float(vals[k])
    if peak <= 0:
        return None, 0.0
    masked = vals.copy()
    masked[np.abs(lags - lags[k]) <= 5] = -np.inf
    second = float(np.max(masked))
    q = peak / second if second > 0 else 99.0
    return lags[k] / rate, q


def measure_point(ref_arr, cz_arr, mode):
    """Změří jedno místo. U sterea zkusí rozdíl L−R, a když je slabý (mono zvuk), plný mix."""
    r_side, r_full = to_signal(ref_arr, mode)
    c_side, c_full = to_signal(cz_arr, mode)
    if r_side is None or c_side is None:
        return None, 0.0, "-"
    if mode == "bez středu":
        o, q = xcorr(r_side, c_side)
        return o, q, "bez středu"
    best = (None, 0.0, "-")
    # rozdíl L−R jen tam, kde má smysl (stereo obsah), jinak plný mix
    side_ok = all(np.std(s) > 0.05 * max(1e-6, np.std(f)) for s, f in ((r_side, r_full), (c_side, c_full)))
    for sig_r, sig_c, label in (((r_side, c_side, "L−R") if side_ok else (None, None, None)), (r_full, c_full, "plný mix")):
        if sig_r is None:
            continue
        o, q = xcorr(sig_r, sig_c)
        if o is not None and q > best[1]:
            best = (o, q, label)
        if label == "L−R" and q >= Q_STRONG:
            break
    return best


DEEP_WIN = 45.0
DEEP_POINTS = 16
AGREE_TOL = 0.040


def extract_deep(ffmpeg, path, start, tracks, tmpdir, win=DEEP_WIN):
    """Pro každou stopu jedním čtením: stereo (-ac 2) a u 5.1+ i mono bez středového kanálu."""
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{win:.3f}", "-i", path]
    outs = []
    for t in tracks:
        o_st = os.path.join(tmpdir, f"st{t['idx']}.raw")
        cmd += ["-map", f"0:{t['idx']}", "-ac", "2", "-ar", str(SR), "-f", "s16le", o_st]
        o_nc = None
        if t["channels"] >= 6:
            o_nc = os.path.join(tmpdir, f"nc{t['idx']}.raw")
            cmd += ["-map", f"0:{t['idx']}", "-af", no_center_pan(t["channels"]), "-ar", str(SR), "-f", "s16le", o_nc]
        outs.append((o_st, o_nc))
    r = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    data = []
    for o_st, o_nc in outs:
        st = nc = None
        if r.returncode == 0 and os.path.exists(o_st) and os.path.getsize(o_st) > SR * 8:
            st = np.fromfile(o_st, dtype=np.int16).astype(np.float32)
            st = st[: (len(st) // 2) * 2].reshape(-1, 2)
        if o_nc and r.returncode == 0 and os.path.exists(o_nc) and os.path.getsize(o_nc) > SR * 4:
            nc = np.fromfile(o_nc, dtype=np.int16).astype(np.float32)
        for o in (o_st, o_nc):
            if o:
                try:
                    os.remove(o)
                except OSError:
                    pass
        data.append((st, nc))
    return data


def bandpass(x, lo, hi):
    X = np.fft.rfft(x)
    fr = np.fft.rfftfreq(len(x), 1.0 / SR)
    X[(fr < lo) | (fr > hi)] = 0
    return np.fft.irfft(X, len(x))


def speech_envelope(x):
    """Časování řeči: energie v pásmu 300–3400 Hz, logaritmicky, vyhlazená, náběhy."""
    y = bandpass(x, 300, 3400)
    n = (len(y) // STEP) * STEP
    e = np.sqrt(np.mean(y[:n].reshape(-1, STEP) ** 2, axis=1))
    e = np.convolve(np.log1p(e / (np.median(e) + 1e-6)), np.ones(5) / 5, mode="same")
    s = np.maximum(0, np.diff(e, prepend=e[0]))
    return s - np.mean(s)


def xcorr_env(a, b, max_lag=5.0, guard=10):
    if a is None or b is None or len(a) < 200 or len(b) < 200 or not np.any(a) or not np.any(b):
        return None, 0.0
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    rate = SR / STEP
    ml = int(max_lag * rate)
    lags = np.concatenate([np.arange(0, ml + 1), np.arange(-ml, 0)])
    vals = np.concatenate([c[:ml + 1], c[-ml:]])
    k = int(np.argmax(vals))
    if vals[k] <= 0:
        return None, 0.0
    masked = vals.copy()
    masked[np.abs(lags - lags[k]) <= guard] = -np.inf
    second = float(np.max(masked))
    return lags[k] / rate, (float(vals[k]) / second if second > 0 else 99.0)


def measure_point_deep(ref, cz):
    """Pět nezávislých pohledů na stejný úsek; výsledek jen tam, kde se aspoň dva shodnou."""
    (r_st, r_nc), (c_st, c_nc) = ref, cz
    if r_st is None or c_st is None:
        return None, 0.0, "-"
    r_full, c_full = r_st.sum(1), c_st.sum(1)
    cands = []
    if r_nc is not None and c_nc is not None:
        cands.append(("bez středu",) + xcorr_env(onset_envelope(r_nc), onset_envelope(c_nc)))
    r_side, c_side = r_st[:, 0] - r_st[:, 1], c_st[:, 0] - c_st[:, 1]
    if np.std(r_side) > 0.05 * np.std(r_full) and np.std(c_side) > 0.05 * np.std(c_full):
        cands.append(("L−R",) + xcorr_env(onset_envelope(r_side), onset_envelope(c_side)))
    cands.append(("plný mix",) + xcorr_env(onset_envelope(r_full), onset_envelope(c_full)))
    cands.append(("basy",) + xcorr_env(onset_envelope(bandpass(r_full, 20, 150)), onset_envelope(bandpass(c_full, 20, 150))))
    cands.append(("řeč",) + xcorr_env(speech_envelope(r_full), speech_envelope(c_full)))
    cands = [c for c in cands if c[1] is not None]
    best, best_key = None, None
    for _, o, _ in cands:
        agree = [c for c in cands if abs(c[1] - o) <= AGREE_TOL]
        key = (len(agree), sum(max(0.0, c[2] - 1.0) for c in agree))
        if best_key is None or key > best_key:
            best, best_key = agree, key
    if not best:
        return None, 0.0, "neshoda metod"
    q_max = max(c[2] for c in best)
    if len(best) == 1:
        # jediná metoda: bere se jen při silné shodě (jako u běžné kontroly)
        return (float(best[0][1]), q_max, best[0][0]) if q_max >= Q_STRONG else (None, 0.0, "neshoda metod")
    if len(best) == 2 and q_max < 1.5:
        return None, 0.0, "slabá shoda"
    o = float(np.median([c[1] for c in best]))
    # kvalita bodu: nejsilnější shoda, se 3+ shodnými metodami aspoň hranice použitelnosti
    q = max(q_max, Q_MIN if len(best) >= 3 else 0.0, Q_STRONG if len(best) >= 4 else 0.0)
    return o, q, "+".join(c[0] for c in best)


def theil_sen(ts, os_):
    slopes = [(os_[j] - os_[i]) / (ts[j] - ts[i]) for i in range(len(ts)) for j in range(i + 1, len(ts)) if ts[j] - ts[i] > 1]
    b = float(np.median(slopes)) if slopes else 0.0
    a = float(np.median([o - b * t for t, o in zip(ts, os_)]))
    return a, b


def decide(points, duration):
    """Z naměřených míst určí model (stálý posun / rozjíždění), jistotu a navrženou opravu."""
    used = [(p, o, q) for p, o, q, _ in points if o is not None and q >= Q_MIN]
    strong = [x for x in used if x[2] >= Q_STRONG]
    base = strong if len(strong) >= 4 else used
    if len(base) < 4:
        return {"verdict": "NELZE OVĚŘIT", "detail": f"dobře změřitelná jen {len(base)} z {len(points)} míst", "confidence": "-"}
    ts = np.array([p * duration for p, _, _ in base])
    offs = np.array([o for _, o, _ in base])

    m = float(np.median(offs))
    inl_c = [i for i in range(len(offs)) if abs(offs[i] - m) <= FIT_TOL]
    a, b = theil_sen(list(ts), list(offs))
    inl_l = [i for i in range(len(offs)) if abs(offs[i] - (a + b * ts[i])) <= FIT_TOL]

    use_linear = len(inl_l) > len(inl_c) + 1 and abs(b) * duration > 0.08
    inl = inl_l if use_linear else inl_c
    share = len(inl) / len(base)
    if len(inl) < 4 or share < 0.6:
        pts = ", ".join(f"{int(p*100)}% {o*1000:+.0f}" for p, o, _ in base)
        # Spolehlivé body = silná shoda, nebo shoda aspoň 3 metod (hloubková kontrola).
        # Když se spolehlivě ukáže víc míst mimo o víc než 150 ms, je to skutečná chyba, jen ne jedním posunem.
        reliable = [(p, o, q) for p, o, q, how in points if o is not None and (q >= Q_STRONG or str(how).count("+") >= 2)]
        bad = [(p, o, q) for p, o, q in reliable if abs(o) > 0.150]
        if len(bad) >= 2:
            worst = max(bad, key=lambda x: abs(x[1]))
            return {"verdict": "K OPRAVĚ", "detail": f"posun se mění po částech, jedním posunem nejde opravit ({pts} ms)",
                    "confidence": "vysoká" if len(bad) >= 3 else "střední", "model": {"type": "segments"},
                    "listen": fmt_tc(worst[0] * duration + WIN / 2)}
        return {"verdict": "NEJISTÉ", "detail": f"body nesedí na stálý posun ani na plynulé rozjíždění ({pts} ms)", "confidence": "nízká"}

    # zpřesnění modelu jen z bodů, které na něj sedí
    if use_linear:
        a, b = np.polyfit(ts[inl], offs[inl], 1)[::-1]
        a, b = float(a), float(b)
    else:
        m = float(np.median(offs[inl]))
    q_med = float(np.median([base[i][2] for i in inl]))
    conf = "vysoká" if (len(inl) >= 6 and q_med >= 3.0) else ("střední" if len(inl) >= 5 or q_med >= 3.0 else "nízká")

    if not use_linear:
        if abs(m) <= OK_TOL:
            return {"verdict": "SEDÍ", "detail": f"posun {m*1000:+.0f} ms ({len(inl)}/{len(base)} míst)", "confidence": conf,
                    "model": {"type": "offset", "offset_ms": round(m * 1000)}}
        return {"verdict": "K OPRAVĚ", "detail": f"stálý posun {m*1000:+.0f} ms ({len(inl)}/{len(base)} míst)", "confidence": conf,
                "model": {"type": "offset", "offset_ms": round(m * 1000)},
                "listen": fmt_tc(base[inl[len(inl) // 2]][0] * duration + WIN / 2)}
    start_o, end_o = a + b * SPAN[0] * duration, a + b * SPAN[1] * duration
    if max(abs(start_o), abs(end_o)) <= OK_TOL:
        return {"verdict": "SEDÍ", "detail": f"{start_o*1000:+.0f} → {end_o*1000:+.0f} ms ({len(inl)}/{len(base)} míst)", "confidence": conf,
                "model": {"type": "linear", "a_ms": round(a * 1000, 1), "b_ppm": round(b * 1e6, 2)}}
    worst_p = SPAN[1] if abs(end_o) > abs(start_o) else SPAN[0]
    return {"verdict": "K OPRAVĚ", "detail": f"rozjíždí se {start_o*1000:+.0f} → {end_o*1000:+.0f} ms ({b*3600*1000:+.0f} ms/h, {len(inl)}/{len(base)} míst)",
            "confidence": conf, "model": {"type": "linear", "a_ms": round(a * 1000, 1), "b_ppm": round(b * 1e6, 2)},
            "listen": fmt_tc(worst_p * duration)}


def check_file(path, ffmpeg, ffprobe, n_points=POINTS, deep=False):
    info = probe(ffprobe, path)
    if not info:
        return {"file": path, "status": "CHYBA", "detail": "ffprobe soubor nepřečetl", "tracks": []}
    try:
        duration = float(info.get("format", {}).get("duration", 0))
    except ValueError:
        duration = 0.0
    tracks = audio_tracks(info)
    cz = [t for t in tracks if t["lang"] in CZ_CODES and not t["skip"]]
    if not cz:
        return {"file": path, "status": "BEZ CZ", "detail": "žádná česká stopa", "tracks": []}
    ref = pick_reference(tracks)
    if not ref:
        return {"file": path, "status": "NELZE OVĚŘIT", "detail": "jen česká stopa, není s čím porovnat", "tracks": []}
    if duration < 300:
        return {"file": path, "status": "CHYBA", "detail": "příliš krátký soubor", "tracks": []}

    mode = "bez středu" if ref["channels"] >= 6 and all(t["channels"] >= 6 for t in cz) else "stereo"
    if deep:
        mode = "hloubková (5 metod)"
    per_track = {t["idx"]: [] for t in cz}
    with tempfile.TemporaryDirectory() as tmp:
        for p in np.linspace(SPAN[0], SPAN[1], n_points):
            if deep:
                start = min(float(p) * duration, duration - DEEP_WIN - 1)
                data = extract_deep(ffmpeg, path, start, [ref] + cz, tmp)
                for t, d in zip(cz, data[1:]):
                    o, q, how = measure_point_deep(data[0], d)
                    per_track[t["idx"]].append((float(p), o, q, how))
                continue
            start = min(float(p) * duration, duration - WIN - 1)
            data = extract(ffmpeg, path, start, [ref] + cz, mode, tmp)
            for t, d in zip(cz, data[1:]):
                o, q, how = measure_point(data[0], d, mode)
                per_track[t["idx"]].append((float(p), o, q, how))

    results = []
    for t in cz:
        res = decide(per_track[t["idx"]], duration)
        res.update({"cz": t, "points": per_track[t["idx"]]})
        results.append(res)
    overall = min((r["verdict"] for r in results), key=VERDICT_ORDER.index)
    return {"file": path, "status": overall, "ref": ref, "duration": duration, "mode": mode, "tracks": results, "detail": ""}


def track_label(t):
    return f"[{t['idx']}] {t['lang'].upper()} {t['codec']} {t['channels']}ch" + (f" „{t['title']}“" if t["title"] else "")


def write_reports(results, folders, out_dir, elapsed):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "dub_sync_points.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["soubor", "verdikt", "cz_stopa", "referenční_stopa", "místo_%", "čas", "odchylka_ms", "kvalita", "signál"])
        for r in results:
            for tr in r.get("tracks", []):
                for p, o, q, how in tr["points"]:
                    w.writerow([r["file"], tr["verdict"], track_label(tr["cz"]), track_label(r["ref"]), int(p * 100),
                                fmt_tc(p * r["duration"]), "" if o is None else f"{o*1000:.0f}", f"{q:.2f}", how])

    with open(os.path.join(out_dir, "dub_sync_report.json"), "w", encoding="utf-8") as f:
        json.dump({"created": time.strftime("%Y-%m-%d %H:%M"), "folders": folders, "results": results}, f, ensure_ascii=False, indent=1)

    results = sorted(results, key=lambda r: (VERDICT_ORDER.index(r["status"]) if r["status"] in VERDICT_ORDER else 99, r["file"].lower()))
    counts = {s: sum(1 for r in results if r["status"] == s) for s in VERDICT_ORDER}
    with open(os.path.join(out_dir, "dub_sync_report.md"), "w", encoding="utf-8") as f:
        f.write("# Kontrola synchronizace CZ dabingu (v2)\n\n")
        f.write(f"Složky: {', '.join(folders)}  \nSouborů: {len(results)}  \nTrvalo: {fmt_tc(elapsed)}\n\n")
        f.write(" · ".join(f"**{s}**: {c}" for s, c in counts.items() if c) + "\n\n")
        f.write(f"Synchronní = do ±{OK_TOL*1000:.0f} ms. Kladná odchylka = český hlas jde PO pohybu úst, záporná = PŘED ním.  \n")
        f.write("Jistota: vysoká = aspoň 6 míst přesně na modelu se silnou shodou.\n")
        current = None
        for r in results:
            if r["status"] != current:
                current = r["status"]
                f.write(f"\n## {current}\n\n")
            f.write(f"- **{os.path.basename(r['file'])}**")
            if r.get("detail"):
                f.write(f": {r['detail']}")
            if r.get("mode"):
                f.write(f" _(měřeno: {r['mode']})_")
            f.write("\n")
            for tr in r.get("tracks", []):
                where = f" · poslechnout kolem **{tr['listen']}**" if tr.get("listen") else ""
                conf = f" · jistota {tr['confidence']}" if tr.get("confidence", "-") != "-" else ""
                f.write(f"  - {track_label(tr['cz'])}: {tr['verdict']}: {tr['detail']}{conf}{where}\n")
    return counts


def collect_files(folders, since_days=None, only=None):
    files = []
    limit = time.time() - since_days * 86400 if since_days else None
    for folder in folders:
        if os.path.isfile(folder):
            files.append(folder)
            continue
        for root, _, names in os.walk(folder):
            for n in names:
                if not n.lower().endswith(".mkv"):
                    continue
                if only and not any(s.lower() in n.lower() for s in only):
                    continue
                fp = os.path.join(root, n)
                if limit is None or os.path.getmtime(fp) >= limit:
                    files.append(fp)
    return sorted(files)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Kontrola synchronizace CZ dabingu v hotových MKV.")
    ap.add_argument("folders", nargs="*", help="složky nebo jednotlivé soubory")
    ap.add_argument("--since-days", type=float, default=None, help="jen soubory změněné za posledních N dní")
    ap.add_argument("--only", nargs="+", default=None, help="jen soubory, jejichž název obsahuje některý z textů")
    ap.add_argument("--points", type=int, default=None, help=f"počet měřených míst (výchozí {POINTS}, hloubková {DEEP_POINTS})")
    ap.add_argument("--deep", action="store_true", help="hloubková kontrola: 5 metod měření, delší úseky (pomalejší)")
    ap.add_argument("--recheck", help="report .json z dřívějšího běhu: znovu jen filmy NELZE OVĚŘIT / NEJISTÉ (s --deep)")
    ap.add_argument("--jobs", type=int, default=2, help="kolik souborů číst najednou (výchozí 2)")
    ap.add_argument("--out", default=".", help="složka pro výstupní soubory")
    ap.add_argument("--resume", action="store_true", help="navázat na předchozí běh (přeskočí už zkontrolované soubory)")
    ap.add_argument("--ffmpeg")
    ap.add_argument("--ffprobe")
    args = ap.parse_args()

    ffmpeg = find_tool("ffmpeg", args.ffmpeg)
    ffprobe = find_tool("ffprobe", args.ffprobe)
    n_points = args.points or (DEEP_POINTS if args.deep else POINTS)
    if args.recheck:
        with open(args.recheck, encoding="utf-8") as f:
            prev_rep = json.load(f).get("results", [])
        want = ("NELZE OVĚŘIT", "NEJISTÉ")
        files = sorted({r["file"] for r in prev_rep
                        if (r.get("status") in want and "jen česká" not in r.get("detail", ""))
                        or any(tr.get("verdict") in want for tr in r.get("tracks", []))})
        if args.only:
            files = [f for f in files if any(s.lower() in os.path.basename(f).lower() for s in args.only)]
        args.folders = args.folders or [f"opakovaná kontrola: {args.recheck}"]
    else:
        if not args.folders:
            sys.exit("Zadejte složku, nebo --recheck s reportem.")
        files = collect_files(args.folders, args.since_days, args.only)

    results = []
    json_path = os.path.join(args.out, "dub_sync_report.json")
    if args.resume and os.path.exists(json_path):
        with open(json_path, encoding="utf-8") as f:
            prev = json.load(f).get("results", [])
        done = {(r["file"], r.get("size")) for r in prev if r.get("status") != "CHYBA"}
        results = [r for r in prev if (r["file"], r.get("size")) in done]
        before = len(files)
        files = [f for f in files if (f, os.path.getsize(f)) not in done]
        print(f"Navazuji: {before - len(files)} souborů už zkontrolováno, zbývá {len(files)}.", flush=True)
    print(f"Kontroluji {len(files)} souborů…", flush=True)

    t0 = time.time()
    total = len(files)
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs))
    try:
        futs = {ex.submit(check_file, f, ffmpeg, ffprobe, n_points, args.deep): f for f in files}
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            fpath = futs[fut]
            try:
                r = fut.result()
            except Exception as e:
                r = {"file": fpath, "status": "CHYBA", "detail": str(e)[:200], "tracks": []}
            try:
                r["size"] = os.path.getsize(fpath)
            except OSError:
                r["size"] = None
            results.append(r)
            eta = (time.time() - t0) / i * (total - i)
            print(f"[{i}/{total}] {r['status']:12s} {os.path.basename(r['file'])}   (zbývá ~{fmt_tc(eta)})", flush=True)
            if i % 25 == 0:
                write_reports(results, args.folders, args.out, time.time() - t0)  # průběžné uložení
    except KeyboardInterrupt:
        print("\nPřerušeno. Ukládám, co je hotové; příště spusťte se stejnými parametry a --resume.", flush=True)
        ex.shutdown(wait=False, cancel_futures=True)
        write_reports(results, args.folders, args.out, time.time() - t0)
        sys.exit(1)
    ex.shutdown(wait=True)

    counts = write_reports(results, args.folders, args.out, time.time() - t0)
    print(f"\nHotovo. Přehled: {os.path.join(args.out, 'dub_sync_report.md')}")
    print(" · ".join(f"{s}: {c}" for s, c in counts.items() if c))


if __name__ == "__main__":
    main()
