#!/usr/bin/env python3
"""TrackForge – rozbor titulkových stop a vytažení forced titulků z PGS (bez Javy a BDSup2Sub).

Co umí:
  - forced: málo titulků proti délce filmu / plné stopě stejného jazyka, u PGS i podle značky forced v datech,
  - SDH: u textových titulků podle obsahu ([zvuky], (popisy), ♪, „JOHN:“), u PGS nepřímo (stejné časy
    jako plná stopa a výrazně víc titulků),
  - komentář: časy titulků se nekryjí s dialogy plné stopy stejného jazyka,
  - PGS stopa, která obsahuje i titulky se značkou forced → dají se vytáhnout jako samostatná forced stopa.

Použití:
  python sub_roles.py "Film.mkv" [další soubory…]            rozbor (jen čte)
  python sub_roles.py --forced-sup vstup.sup vystup.sup        vytáhne forced titulky z PGS souboru
"""
import argparse
import bisect
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

PGS_CODECS = ("hdmv_pgs_subtitle", "pgs", "s_hdmv/pgs")
TEXT_CODECS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "s_text/utf8", "s_text/ass", "s_text/ssa")
RE_SUB_COMMENT = re.compile(r"(?i)(commentary|koment[aá][rř])")
RE_SUB_SDH = re.compile(r"(?i)(\bsdh\b|\bcc\b|hearing|neslyš|\bhi\b)")
RE_SUB_FORCED = re.compile(r"(?i)(forced|vynucen)")
RE_SDH_CUE = re.compile(r"\[[^\]]{2,}\]|\([^)]{3,}\)|[♪♫]|^\s*-?\s*[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ0-9 .'\-]{1,25}:", re.M)
RE_TAGS = re.compile(r"\{[^}]*\}|<[^>]+>")
SUB_TEXT = {"forced": "forced", "sdh": "pro neslyšící (SDH)", "commentary": "komentář", "full": "plné titulky",
            "unknown": "nelze určit"}


def sub_group(codec):
    c = (codec or "").lower()
    if c in PGS_CODECS:
        return "pgs"
    if c in TEXT_CODECS:
        return "text"
    return "other"


# ---------------------------------------------------------------------------
# PGS (Blu-ray obrázkové titulky)
# ---------------------------------------------------------------------------
def _pcs_parse(p):
    w, h, fr, num, state, pal_upd, pal_id, nobj = struct.unpack_from(">HHBHBBBB", p, 0)
    objs, o = [], 11
    for _ in range(nobj):
        oid, win, flags, x, y = struct.unpack_from(">HBBHH", p, o)
        o += 8
        crop = bytes(p[o:o + 8]) if flags & 0x80 else b""
        o += len(crop)
        objs.append({"id": oid, "win": win, "flags": flags, "x": x, "y": y, "crop": crop})
    return {"w": w, "h": h, "fr": fr, "num": num, "state": state, "pal_upd": pal_upd, "pal_id": pal_id, "objs": objs}


def _pcs_build(pcs, objs, state):
    b = struct.pack(">HHBHBBBB", pcs["w"], pcs["h"], pcs["fr"], pcs["num"], state, 0, pcs["pal_id"], len(objs))
    for ob in objs:
        b += struct.pack(">HBBHH", ob["id"], ob["win"], ob["flags"], ob["x"], ob["y"]) + ob["crop"]
    return b


def _seg(typ, pts, dts, payload):
    return b"PG" + struct.pack(">IIBH", pts & 0xFFFFFFFF, dts & 0xFFFFFFFF, typ, len(payload)) + payload


def pgs_read(path):
    """Display sety PGS souboru: [{pts, pcs, segs: [(typ, pts, dts, payload)]}]."""
    with open(path, "rb") as f:
        data = f.read()
    pos, n, sets, cur = 0, len(data), [], None
    while pos + 13 <= n:
        if data[pos:pos + 2] != b"PG":
            raise ValueError(f"poškozený PGS (pozice {pos})")
        pts, dts, typ, size = struct.unpack_from(">IIBH", data, pos + 2)
        payload = data[pos + 13:pos + 13 + size]
        pos += 13 + size
        if typ == 0x16:
            cur = {"pts": pts, "pcs": _pcs_parse(payload), "segs": []}
            sets.append(cur)
        if cur is None:
            continue
        cur["segs"].append((typ, pts, dts, payload))
        if typ == 0x80:
            cur = None
    return sets


def pgs_events(sets):
    """Zobrazené titulky: [(začátek s, konec s, forced, None)]. Plynulé navázání stejných objektů (obnova, prolínání) = jeden titulek."""
    ev = []
    real = [s for s in sets if not s["pcs"]["pal_upd"]]
    for i, s in enumerate(real):
        objs = s["pcs"]["objs"]
        if not objs:
            continue
        start = s["pts"] / 90000.0
        end = real[i + 1]["pts"] / 90000.0 if i + 1 < len(real) else start + 4.0
        forced = any(o["flags"] & 0x40 for o in objs)
        key = tuple(sorted(o["id"] for o in objs))
        if ev and abs(ev[-1][1] - start) < 0.001 and ev[-1][3] == key and ev[-1][2] == forced:
            ev[-1] = (ev[-1][0], end, forced, key)
        else:
            ev.append((start, end, forced, key))
    return [(a, b, f, None) for a, b, f, _ in ev]


def pgs_filter_forced(src, dst):
    """Do dst zapíše jen titulky se značkou forced. Každý ponechaný display set je soběstačný (začátek epochy
    s oknem, paletou a obrázkem), po něm následuje zhasnutí. Vrací počet forced titulků (0 = soubor se nezapsal)."""
    sets = pgs_read(src)
    wds, pds, ods = None, {}, {}
    out = bytearray()
    showing, shown_key, count = False, None, 0
    for s in sets:
        pcs = s["pcs"]
        if pcs["state"] & 0x80:  # začátek epochy: dřívější definice neplatí
            pds, ods = {}, {}
        frag = {}
        for typ, _pts, _dts, p in s["segs"]:
            if typ == 0x17:
                wds = bytes(p)
            elif typ == 0x14 and p:
                pds[p[0]] = bytes(p)
            elif typ == 0x15 and len(p) >= 4:
                oid, seq = struct.unpack_from(">H", p, 0)[0], p[3]
                if seq & 0x80 or oid not in frag:
                    frag[oid] = [bytes(p)]
                else:
                    frag[oid].append(bytes(p))
        ods.update(frag)
        pts = s["pts"]
        forced_objs = [o for o in pcs["objs"] if o["flags"] & 0x40]
        if forced_objs and wds and all(o["id"] in ods for o in forced_objs):
            out += _seg(0x16, pts, 0, _pcs_build(pcs, forced_objs, 0x80))
            out += _seg(0x17, pts, 0, wds)
            pal = pds.get(pcs["pal_id"])
            if pal:
                out += _seg(0x14, pts, 0, pal)
            for oid in dict.fromkeys(o["id"] for o in forced_objs):
                for p in ods[oid]:
                    out += _seg(0x15, pts, 0, p)
            out += _seg(0x80, pts, 0, b"")
            key = tuple(sorted(o["id"] for o in forced_objs))
            if not showing or (key != shown_key and not pcs["pal_upd"]):
                count += 1
            showing, shown_key = True, key
        elif showing and not (pcs["pal_upd"] and not pcs["objs"]):
            out += _seg(0x16, pts, 0, _pcs_build(pcs, [], 0x00))
            out += _seg(0x17, pts, 0, wds)
            out += _seg(0x80, pts, 0, b"")
            showing, shown_key = False, None
    if count:
        with open(dst, "wb") as f:
            f.write(out)
    return count


# ---------------------------------------------------------------------------
# Textové titulky
# ---------------------------------------------------------------------------
def _ts(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac) / (10 ** len(frac))


def text_events(path):
    """[(začátek, konec, False, text)] z .srt / .ass / .ssa."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        txt = f.read()
    ev = []
    if os.path.splitext(path)[1].lower() in (".ass", ".ssa"):
        fmt, in_ev = None, False
        for line in txt.splitlines():
            ls = line.strip()
            if ls.startswith("["):
                in_ev = ls.lower() == "[events]"
                continue
            if in_ev and ls.lower().startswith("format:"):
                fmt = [x.strip().lower() for x in ls[7:].split(",")]
            elif in_ev and fmt and ls.lower().startswith("dialogue:"):
                parts = ls[9:].split(",", len(fmt) - 1)
                if len(parts) < len(fmt):
                    continue
                d = dict(zip(fmt, parts))
                try:
                    st = _ts(*re.match(r"(\d+):(\d+):(\d+)[.:](\d+)", d["start"].strip()).groups())
                    en = _ts(*re.match(r"(\d+):(\d+):(\d+)[.:](\d+)", d["end"].strip()).groups())
                except (AttributeError, KeyError):
                    continue
                t = RE_TAGS.sub("", d.get("text", "")).replace("\\N", "\n").replace("\\n", "\n").strip()
                if t:
                    ev.append((st, en, False, t))
    else:
        for m in re.finditer(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)[^\n]*\n(.*?)(?:\n\s*\n|\Z)", txt, re.S):
            g = m.groups()
            t = RE_TAGS.sub("", g[8]).strip()
            if t:
                ev.append((_ts(*g[0:4]), _ts(*g[4:8]), False, t))
    ev.sort(key=lambda e: e[0])
    return ev


# ---------------------------------------------------------------------------
# Rozbor
# ---------------------------------------------------------------------------
def overlap(a, b, tol=0.5):
    """Podíl titulků z a, jejichž střed padne do některého titulku z b (± tol s)."""
    if not a or not b:
        return 0.0
    starts = [e[0] for e in b]
    hit = 0
    for e in a:
        mid = (e[0] + e[1]) / 2
        i = bisect.bisect_right(starts, mid + tol) - 1
        for j in range(i, max(-1, i - 6), -1):
            if b[j][1] >= mid - tol:
                hit += 1
                break
    return hit / len(a)


def _run_progress(cmd, parse, progress=None, cancel=None, creationflags=0):
    """Spustí nástroj a průběžně hlásí postup: parse(řádek) -> podíl 0..1 nebo None."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=creationflags)
    buf = b""
    while True:
        ch = p.stdout.read(1)
        if not ch:
            break
        if ch in (b"\r", b"\n"):
            frac = parse(buf.decode("utf-8", "ignore")) if buf else None
            if frac is not None and progress:
                progress(min(1.0, max(0.0, frac)))
            buf = b""
            if cancel and cancel():
                p.kill()
                break
        else:
            buf += ch
    p.wait()
    return p.returncode


def extract_subs(path, tracks, tmp, ffmpeg="ffmpeg", mkvextract=None, creationflags=0, progress=None, cancel=None, duration=None):
    """Jedním čtením souboru vytáhne všechny zadané titulkové stopy. Vrací {idx: soubor}.
    S mkvextract (Windows aplikace) podle mkv_id, jinak FFmpegem podle idx. progress(podíl) hlásí postup čtení."""
    outs = {}
    if mkvextract:
        args = []
        for t in tracks:
            g = sub_group(t["codec"])
            ext = ".sup" if g == "pgs" else (".ass" if "ass" in t["codec"].lower() or "ssa" in t["codec"].lower() else ".srt")
            o = os.path.join(tmp, f"s{t['idx']}{ext}")
            args.append(f"{t['mkv_id']}:{o}")
            outs[t["idx"]] = o

        def _p(line):
            m = re.search(r"(\d+)\s*%", line)
            return int(m.group(1)) / 100 if m else None
        _run_progress([mkvextract, "--gui-mode", path, "tracks"] + args, _p, progress, cancel, creationflags)
    else:
        cmd = [ffmpeg, "-v", "error", "-nostats", "-progress", "pipe:1", "-y", "-i", path]
        for t in tracks:
            if sub_group(t["codec"]) == "pgs":
                o = os.path.join(tmp, f"s{t['idx']}.sup")
                cmd += ["-map", f"0:{t['idx']}", "-c", "copy", "-f", "sup", o]
            else:
                o = os.path.join(tmp, f"s{t['idx']}.srt")
                cmd += ["-map", f"0:{t['idx']}", "-c:s", "srt", "-f", "srt", o]
            outs[t["idx"]] = o

        def _p(line):
            m = re.match(r"out_time_(?:ms|us)=(\d+)", line)
            return int(m.group(1)) / 1e6 / duration if m and duration else None
        _run_progress(cmd, _p, progress, cancel, creationflags)
    return {i: o for i, o in outs.items() if os.path.exists(o) and os.path.getsize(o) > 0}


def label_role(t):
    title = t.get("title") or ""
    if t.get("comment") or RE_SUB_COMMENT.search(title):
        return "commentary"
    if t.get("forced") or RE_SUB_FORCED.search(title):
        return "forced"
    if t.get("sdh") or RE_SUB_SDH.search(title):
        return "sdh"
    return None


def analyze_subs(path, tracks, duration, ffmpeg="ffmpeg", mkvextract=None, keep_dir=None, creationflags=0, workers=None,
                 progress=None, cancel=None, pre_files=None):
    """tracks: dicty idx, mkv_id, lang, codec, title, forced, sdh, comment.
    pre_files: {idx: soubor} pro stopy, které už jsou venku (externí titulky) – ty se z MKV nevytahují.
    Vrací {idx: výsledek} (role, label, confidence, reason, mismatch, n, n_forced, extractable, sup)."""
    pre_files = dict(pre_files or {})
    usable = [t for t in tracks if sub_group(t["codec"]) in ("pgs", "text") and t["idx"] not in pre_files]
    tmp = keep_dir or tempfile.mkdtemp(prefix="tf_subs_")
    files = extract_subs(path, usable, tmp, ffmpeg, mkvextract, creationflags, progress, cancel, duration) if usable else {}
    files.update(pre_files)
    if cancel and cancel():
        raise KeyboardInterrupt

    def _parse(item):
        idx, f = item
        try:
            return idx, (pgs_events(pgs_read(f)) if f.lower().endswith(".sup") else text_events(f))
        except Exception:
            return idx, None

    with ThreadPoolExecutor(max_workers=workers or os.cpu_count() or 2) as ex:
        events = dict(ex.map(_parse, files.items()))
    minutes = max(1.0, (duration or 0) / 60.0)
    out = {}
    by_lang = {}
    for t in tracks:
        by_lang.setdefault(t.get("lang") or "und", []).append(t)
    for lang, ts in by_lang.items():
        meas = {t["idx"]: events[t["idx"]] for t in ts if events.get(t["idx"])}
        n_max = max((len(v) for v in meas.values()), default=0)
        full = [t for t in ts if t["idx"] in meas and len(meas[t["idx"]]) >= 0.5 * n_max and len(meas[t["idx"]]) / minutes >= 2.0]
        # Referenční (dialogová) stopa: neoznačená plná, jinak SDH; komentář nikdy, pokud je z čeho vybírat
        plain = [t for t in full if label_role(t) not in ("commentary", "sdh")] or \
            [t for t in full if label_role(t) == "sdh"] or full
        ref = min(plain, key=lambda t: (sub_group(t["codec"]) != "text", len(meas[t["idx"]]))) if plain else None
        for t in ts:
            i = t["idx"]
            lr = label_role(t)
            ev = meas.get(i)
            r = {"label": lr, "n": len(ev) if ev else 0, "n_forced": 0, "extractable": False, "sup": None, "mismatch": False}
            if not ev:
                why = "titulky se nepodařilo přečíst" if sub_group(t["codec"]) != "other" else "tento formát titulků se nerozebírá"
                r.update(role=lr or "unknown", confidence="podle názvu" if lr else "-", reason=why)
                out[i] = r
                continue
            n = len(ev)
            nf = sum(1 for e in ev if e[2])
            r["n_forced"] = nf
            rate = n / minutes
            grp = sub_group(t["codec"])
            if grp == "pgs":
                r["sup"] = files.get(i)
            # obsah
            if grp == "pgs" and nf >= 0.8 * n:
                cr, cc, cw = "forced", "jistá", f"všech {n} titulků má značku forced"
            elif rate < 1.0 and (n_max == n or n < 0.3 * n_max):
                cr, cc, cw = "forced", ("vysoká" if rate < 0.6 else "střední"), f"jen {n} titulků ({rate:.1f} za minutu)"
            else:
                ov = overlap(ev, meas[ref["idx"]]) if ref and ref["idx"] != i else 1.0
                sdh = sum(1 for e in ev if e[3] and RE_SDH_CUE.search(e[3])) / n if grp == "text" else None
                nr = len(meas[ref["idx"]]) if ref else n
                if ref and ref["idx"] != i and ov < 0.35:
                    cr, cc, cw = "commentary", "střední", f"jen {ov * 100:.0f} % titulků časově sedí na dialogy plné stopy"
                elif sdh is not None and sdh >= 0.08:
                    cr, cc, cw = "sdh", ("vysoká" if sdh >= 0.15 else "střední"), f"{sdh * 100:.0f} % titulků obsahuje popisy zvuků / jména mluvčích"
                elif grp == "pgs" and ref and ref["idx"] != i and n >= 1.12 * nr and ov >= 0.75:
                    cr, cc, cw = "sdh", "střední", f"stejné časy jako plná stopa a o {(n / nr - 1) * 100:.0f} % titulků víc"
                else:
                    cr, cc, cw = "full", "vysoká" if sdh is not None else "střední", f"{n} titulků ({rate:.1f} za minutu)"
            if grp == "pgs" and 0 < nf < 0.8 * n:
                r["extractable"] = True
                cw += f"; obsahuje {nf} titulků se značkou forced → lze vytáhnout"
            # označení × obsah
            if lr is None or lr == cr:
                r.update(role=cr, confidence=("jistá" if lr else cc), reason=cw)
                r["mismatch"] = lr is None and cr in ("forced", "sdh", "commentary")
            elif lr == "sdh" and cr == "full":
                r.update(role="sdh", confidence="podle názvu", reason=f"označeno jako SDH, obsahem nepotvrzeno; {cw}")
            elif lr == "commentary" and cr in ("full", "sdh"):
                # Titulky komentáře mají podobnou hustotu i časy jako dialogy, obsahem se spolehlivě ověřit nedají
                r.update(role="commentary", confidence="podle názvu", reason=f"označeno jako komentář (obsahem titulků to ověřit nejde); {cw}")
            else:
                r.update(role=cr, confidence=cc, mismatch=True, reason=f"označeno jako {SUB_TEXT[lr]}, obsahem spíš {SUB_TEXT[cr]}; {cw}")
            out[i] = r
    if not keep_dir:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ---------------------------------------------------------------------------
# Samostatné spuštění
# ---------------------------------------------------------------------------
def probe(ffprobe, path):
    r = subprocess.run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", path],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    d = json.loads(r.stdout or "{}")
    tracks = []
    for s in d.get("streams", []):
        if s.get("codec_type") != "subtitle":
            continue
        tags = {k.lower(): v for k, v in s.get("tags", {}).items()}
        disp = s.get("disposition", {})
        tracks.append({"idx": s["index"], "mkv_id": s["index"], "lang": (tags.get("language") or "und").lower(),
                       "codec": s.get("codec_name", ""), "title": tags.get("title", ""), "forced": disp.get("forced") == 1,
                       "sdh": disp.get("hearing_impaired") == 1, "comment": disp.get("comment") == 1})
    return tracks, float(d.get("format", {}).get("duration", 0) or 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--forced-sup", nargs=2, metavar=("VSTUP", "VYSTUP"))
    a = ap.parse_args()
    if a.forced_sup:
        n = pgs_filter_forced(*a.forced_sup)
        print(f"forced titulků: {n}" + ("" if n else " (nic se nezapsalo)"))
        return
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    for p in a.paths:
        tracks, dur = probe(ffprobe, p)
        print(f"== {os.path.basename(p)}")
        res = analyze_subs(p, tracks, dur, ffmpeg)
        for t in tracks:
            r = res[t["idx"]]
            mark = "⚠" if r["mismatch"] else " "
            print(f"   [{t['idx']}] {t['lang']} {t['codec'][:6]:6} {t['title'][:28]!r:30} -> {mark} {SUB_TEXT[r['role']]:20} "
                  f"{r['confidence']:11} {r['n']:5} tit. {r['n_forced']:4} forced  {r['reason']}")


if __name__ == "__main__":
    sys.exit(main())
