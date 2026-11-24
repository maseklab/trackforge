"""TrackForge – kontrola synchronizace dabingu v hotových MKV souborech.

Porovná každou českou zvukovou stopu s původní (anglickou nebo jinou) stopou v TÉMŽE souboru.
Porovnávají se ruchy a hudba (obálka zvuku), které má dabing obvykle stejné jako originál.
Soubory se jen čtou, nic se v nich nemění.

Použití (Windows i Linux):
  python check_dub_sync.py "Y:\\Video Done"
  python check_dub_sync.py "Y:\\Filmy" --since-days 60 --jobs 3
  python check_dub_sync.py "Y:\\Video Done" --ffmpeg C:\\ffmpeg\\bin\\ffmpeg.exe --ffprobe C:\\ffmpeg\\bin\\ffprobe.exe

Výstup (do složky, odkud se skript spouští, nebo do --out):
  dub_sync_report.md   přehled: podezřelé nahoře, s časem, kde poslouchat
  dub_sync_points.csv  všechna měření (film, stopa, místo, odchylka, kvalita)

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
POINTS = 8             # počet míst ve filmu (5–95 %)
MAX_LAG = 10.0         # hledaný rozsah posunu ±10 s
MIN_QUALITY = 1.5      # pod touto kvalitou je místo "neměřitelné"
OK_TOL = 0.080         # ±80 ms = sedí

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CZ_CODES = {"cze", "ces", "cs", "cz"}
SK_CODES = {"slo", "slk", "sk"}


def find_tool(name, explicit):
    if explicit:
        return explicit
    found = shutil.which(name)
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
    for cand in (rf"C:\ffmpeg\bin\{name}.exe",):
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
        tracks.append({
            "idx": s["index"], "lang": lang, "title": title, "codec": s.get("codec_name", ""),
            "channels": int(s.get("channels", 2) or 2), "default": disp.get("default", 0) == 1,
            "skip": bool(is_comment or is_ad),
        })
    return tracks


def pick_reference(tracks):
    cands = [t for t in tracks if not t["skip"] and t["lang"] not in CZ_CODES | SK_CODES]
    if not cands:
        return None
    # původní stopa: přednost výchozí, pak víc kanálů, pak pořadí v souboru
    return sorted(cands, key=lambda t: (not t["default"], -t["channels"], t["idx"]))[0]


def extract(ffmpeg, path, start, stream_indices, tmpdir):
    """Jedním čtením souboru vytáhne úsek ze všech zadaných stop (šetří čtení přes síť)."""
    outs = []
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{WIN:.3f}", "-i", path]
    for i in stream_indices:
        o = os.path.join(tmpdir, f"s{i}.raw")
        cmd += ["-map", f"0:{i}", "-ac", "1", "-ar", str(SR), "-f", "s16le", o]
        outs.append(o)
    r = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    data = []
    for o in outs:
        if r.returncode == 0 and os.path.exists(o) and os.path.getsize(o) > SR * 2:
            data.append(np.fromfile(o, dtype=np.int16).astype(np.float32))
        else:
            data.append(None)
        try:
            os.remove(o)
        except OSError:
            pass
    return data


def onset_envelope(x):
    n = (len(x) // STEP) * STEP
    env = np.sqrt(np.mean(x[:n].reshape(-1, STEP) ** 2, axis=1))
    sig = np.maximum(0, np.diff(env, prepend=env[0]))
    return sig - np.mean(sig)


def xcorr(ref, other):
    """Vrací (posun_s, kvalita). Kladný posun = dabing je oproti originálu POZDĚ."""
    if ref is None or other is None:
        return None, 0.0
    a, b = onset_envelope(ref), onset_envelope(other)
    if len(a) < 200 or len(b) < 200 or not np.any(a) or not np.any(b):
        return None, 0.0
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    rate = SR / STEP
    max_lag = int(MAX_LAG * rate)
    lags = np.concatenate([np.arange(0, max_lag + 1), np.arange(-max_lag, 0)])
    vals = np.concatenate([c[:max_lag + 1], c[-max_lag:]])
    k = int(np.argmax(vals))
    peak = float(vals[k])
    if peak <= 0:
        return None, 0.0
    masked = vals.copy()
    near = np.abs(lags - lags[k]) <= 5
    masked[near] = -np.inf
    second = float(np.max(masked))
    q = peak / second if second > 0 else 99.0
    return lags[k] / rate, q


def classify(points, duration):
    meas = [(p, o, q) for p, o, q in points if o is not None and q >= MIN_QUALITY]
    if len(meas) < 4:
        return "NELZE OVĚŘIT", f"měřitelná jen {len(meas)} z {len(points)} míst (dabing má asi jinou hudbu a ruchy)", None
    offs = np.array([o for _, o, _ in meas])
    ts = np.array([p * duration for p, _, _ in meas])
    bad = [(p, o) for p, o, _ in meas if abs(o) > OK_TOL]
    worst_p, worst_o = max(((p, o) for p, o, _ in meas), key=lambda x: abs(x[1]))
    listen = fmt_tc(worst_p * duration + WIN / 2)
    if not bad:
        return "SEDÍ", f"{len(meas)}/{len(points)} míst, max odchylka {abs(worst_o)*1000:.0f} ms", None
    if len(bad) == 1 and len(meas) >= 6:
        return "SPÍŠ SEDÍ", f"jen 1 místo mimo ({worst_o*1000:+.0f} ms v {listen}), může jít o šum", listen
    spread = float(offs.max() - offs.min())
    slope, icpt = np.polyfit(ts, offs, 1)
    rms_line = float(np.sqrt(np.mean((offs - (slope * ts + icpt)) ** 2)))
    if spread <= 0.06:
        return "PODEZŘELÉ", f"stálý posun {np.median(offs)*1000:+.0f} ms v celém filmu", listen
    if rms_line <= 0.04:
        start_o, end_o = slope * ts.min() + icpt, slope * ts.max() + icpt
        return "PODEZŘELÉ", f"rozjíždí se: {start_o*1000:+.0f} ms → {end_o*1000:+.0f} ms ({slope*3600*1000:+.0f} ms/h)", listen
    return "PODEZŘELÉ", "nestejný posun (skok / jiný sestřih?): " + ", ".join(f"{int(p*100)}% {o*1000:+.0f}ms" for p, o, _ in meas), listen


def check_file(path, ffmpeg, ffprobe):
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
    if duration < 120:
        return {"file": path, "status": "CHYBA", "detail": "příliš krátký soubor", "tracks": []}

    indices = [ref["idx"]] + [t["idx"] for t in cz]
    per_track = {t["idx"]: [] for t in cz}
    with tempfile.TemporaryDirectory() as tmp:
        for p in np.linspace(0.05, 0.95, POINTS):
            start = min(float(p) * duration, duration - WIN - 1)
            data = extract(ffmpeg, path, start, indices, tmp)
            for t, d in zip(cz, data[1:]):
                o, q = xcorr(data[0], d)
                per_track[t["idx"]].append((float(p), o, q))

    results = []
    for t in cz:
        status, detail, listen = classify(per_track[t["idx"]], duration)
        results.append({"cz": t, "status": status, "detail": detail, "listen": listen, "points": per_track[t["idx"]]})
    order = ["PODEZŘELÉ", "NELZE OVĚŘIT", "SPÍŠ SEDÍ", "SEDÍ"]
    overall = min((r["status"] for r in results), key=order.index)
    return {"file": path, "status": overall, "ref": ref, "duration": duration, "tracks": results, "detail": ""}


def track_label(t):
    return f"[{t['idx']}] {t['lang'].upper()} {t['codec']} {t['channels']}ch" + (f" „{t['title']}“" if t["title"] else "")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Kontrola synchronizace CZ dabingu v hotových MKV.")
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--since-days", type=float, default=None, help="jen soubory změněné za posledních N dní")
    ap.add_argument("--jobs", type=int, default=2, help="kolik souborů číst najednou (výchozí 2)")
    ap.add_argument("--out", default=".", help="složka pro výstupní soubory")
    ap.add_argument("--ffmpeg")
    ap.add_argument("--ffprobe")
    args = ap.parse_args()

    ffmpeg = find_tool("ffmpeg", args.ffmpeg)
    ffprobe = find_tool("ffprobe", args.ffprobe)

    files = []
    limit = time.time() - args.since_days * 86400 if args.since_days else None
    for folder in args.folders:
        for root, _, names in os.walk(folder):
            for n in names:
                if n.lower().endswith(".mkv"):
                    fp = os.path.join(root, n)
                    if limit is None or os.path.getmtime(fp) >= limit:
                        files.append(fp)
    files.sort()
    print(f"Kontroluji {len(files)} souborů…", flush=True)

    results, t0 = [], time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = {ex.submit(check_file, f, ffmpeg, ffprobe): f for f in files}
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            try:
                r = fut.result()
            except Exception as e:
                r = {"file": futs[fut], "status": "CHYBA", "detail": str(e)[:200], "tracks": []}
            results.append(r)
            print(f"[{i}/{len(files)}] {r['status']:12s} {os.path.basename(r['file'])}", flush=True)

    os.makedirs(args.out, exist_ok=True)
    csv_path = os.path.join(args.out, "dub_sync_points.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["soubor", "stav", "cz_stopa", "referenční_stopa", "místo_%", "čas", "odchylka_ms", "kvalita"])
        for r in results:
            for tr in r.get("tracks", []):
                for p, o, q in tr["points"]:
                    w.writerow([r["file"], tr["status"], track_label(tr["cz"]), track_label(r["ref"]), int(p * 100),
                                fmt_tc(p * r["duration"]), "" if o is None else f"{o*1000:.0f}", f"{q:.2f}"])

    order = ["PODEZŘELÉ", "NELZE OVĚŘIT", "CHYBA", "SPÍŠ SEDÍ", "SEDÍ", "BEZ CZ"]
    results.sort(key=lambda r: (order.index(r["status"]) if r["status"] in order else 99, r["file"].lower()))
    counts = {s: sum(1 for r in results if r["status"] == s) for s in order}
    md_path = os.path.join(args.out, "dub_sync_report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Kontrola synchronizace CZ dabingu\n\n")
        f.write(f"Složky: {', '.join(args.folders)}  \nSouborů: {len(results)}  \nTrvalo: {fmt_tc(time.time() - t0)}\n\n")
        f.write(" · ".join(f"**{s}**: {c}" for s, c in counts.items() if c) + "\n\n")
        f.write(f"Tolerance ±{OK_TOL*1000:.0f} ms. Kladná odchylka = dabing je pozdě, záporná = dabing je dřív.\n\n")
        current = None
        for r in results:
            if r["status"] != current:
                current = r["status"]
                f.write(f"\n## {current}\n\n")
            f.write(f"- **{os.path.basename(r['file'])}**")
            if r.get("detail"):
                f.write(f": {r['detail']}")
            f.write("\n")
            for tr in r.get("tracks", []):
                where = f" · poslechnout kolem **{tr['listen']}**" if tr.get("listen") else ""
                f.write(f"  - {track_label(tr['cz'])} proti {track_label(r['ref'])}: {tr['status']}: {tr['detail']}{where}\n")
    print(f"\nHotovo. Přehled: {md_path}\nVšechna měření: {csv_path}")
    print(" · ".join(f"{s}: {c}" for s, c in counts.items() if c))


if __name__ == "__main__":
    main()
