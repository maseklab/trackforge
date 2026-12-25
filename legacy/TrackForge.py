import os
import sys
import re
import json
import uuid
import shutil
import hashlib
import tempfile
import threading
import subprocess
import unicodedata
import atexit
import copy
import datetime
import xml.etree.ElementTree as ET
import time
import bisect
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
from tkinter.scrolledtext import ScrolledText

if os.name == 'nt':
    CREATE_NO_WINDOW = 0x08000000
else:
    CREATE_NO_WINDOW = 0

# Společné jádro TrackForge (trackforge_core, bez okna) leží v kořeni repozitáře vedle složky legacy – stejně jako
# soubor VERSION. Měření, rozhodnutí a rozbor stop počítá jen jádro; bez něj program nespustíme (žádná záloha na staré
# výpočty, výsledky aplikace, příkazové řádky a HB Clusteru se nesmí rozjet).
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
for _core_dir in (_APP_DIR, os.path.dirname(_APP_DIR)):
    if os.path.isfile(os.path.join(_core_dir, "trackforge_core", "__init__.py")):
        if _core_dir not in sys.path:
            sys.path.insert(0, _core_dir)
        break
try:
    from trackforge_core import __version__ as CORE_VERSION
    from trackforge_core import dts as tfc_dts
    from trackforge_core import measure as tfc_measure
    from trackforge_core import probe as tfc_probe
    from trackforge_core import roles as tfc_roles
    from trackforge_core import sync as tfc_sync
    from trackforge_core import texts as tfc_texts
    from trackforge_core import toolset as tfc_toolset
    from trackforge_core.context import Cancelled as CoreCancelled
    from trackforge_core.context import Ctx as CoreCtx
    from trackforge_core.context import Tools as CoreTools
except ImportError as _core_err:
    _core_msg = ("Chybí společné jádro trackforge_core. Má ležet v kořeni repozitáře TrackForge vedle složky legacy "
                 f"(stáhněte celé repo).\n\n{_core_err}")
    try:
        _r = tk.Tk()
        _r.withdraw()
        messagebox.showerror("TrackForge", _core_msg)
        _r.destroy()
    except Exception:
        pass
    raise ImportError(_core_msg) from _core_err

APP_NAME = "TrackForge"
# Verze: jediný zdroj pravdy je soubor VERSION v kořeni repozitáře (jako u HB Clusteru, povyšuje scripts/bump_version.py).
FALLBACK_VERSION = "0.35.0-dev.5"  # záloha, když soubor VERSION chybí – udržuje scripts/bump_version.py, ručně neměnit


def _load_app_version():
    """Verze ze souboru VERSION: složka programu → nadřazená složka (kořen repozitáře)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (here, os.path.dirname(here)):
        try:
            with open(os.path.join(folder, "VERSION"), encoding="utf-8-sig") as f:
                ver = f.read().strip()
        except OSError:
            continue
        if ver:
            return ver
    return FALLBACK_VERSION


APP_VERSION = _load_app_version()

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trackforge_config.json")
# Nastavení z MKV Master Suite se při prvním spuštění převezme, pokud nové ještě neexistuje
LEGACY_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mkv_master_config.json")
SKIP_SLOT_LABEL = "--- PŘESKOČIT (PRÁZDNÝ SLOT) ---"
RADAR_POINTS_OPTIONS = ["5 bodů (Rychlá)", "10 bodů (Důkladná - Doporučeno)", "15 bodů (Extrémní)", "25 bodů (Paranoidní chirurg)"]
RADAR_MODE_OPTIONS = ["Klasický + Doostření (Nejvyšší přesnost)", "Obálkový radar ruchů (Pro odlišné jazyky EN vs CZ)",
                      "Optický radar střihů obrazu (Podle kamery - bez zvuku)"]
STYLE_NAMES_OPTIONS = ["Ponechat názvy stop", "Smazat všechny názvy stop", "Smazat, kromě jazyků s více stopami (např. jména dabérů)"]

# Slova, která v názvu stopy jen popisují jazyk nebo formát (takový název nic nerozlišuje)
TECH_NAME_WORDS = set("""
english anglicky eng en czech cesky česky čeština cestina cze ces cz cs slovak slovensky slo sk german ger french fre
original originál orig dabing dub dubbing audio zvuk titulky subtitles subs sub forced full sdh cc hi signs songs
dolby digital dd ddp dd+ plus ac ac3 eac eac3 e dts hd ma x es truehd atmos joc flac pcm lpcm aac opus mp mp3 lossless
surround stereo mono ch channel channels kbps kb s bit kbit compatibility compat core
""".split())


def is_technical_name(name):
    """True, když název stopy obsahuje jen jazyk / formát (např. 'English 5.1', 'CZ DTS-HD MA 1536 kbps')."""
    words = [w for w in re.findall(r"[^\W\d_]+", str(name).lower())]
    return all(w in TECH_NAME_WORDS for w in words)

# Přesné hodnoty snímkování a standardní převody jsou ve společném jádře (trackforge_core.sync); tady jen české názvy
FPS_23976 = tfc_sync.FPS_23976
STANDARD_TEMPOS = [(tfc_texts.tempo_name(code, "cs"), tempo) for code, tempo in tfc_sync.STANDARD_TEMPOS]

# Kodeky, které v MKV představují obrázek (obal/cover), ne skutečné video
PICTURE_CODEC_MARKERS = ["MJPEG", "JPEG", "PNG", "BMP", "GIF", "WEBP", "TIFF"]


def is_picture_video_track(mkv_track):
    """True, pokud je video stopa z mkvmerge -J ve skutečnosti obrázek (typicky cover art,
    který vznikl z přílohy při remuxu přes FFmpeg a usadil se jako stopa V_MJPEG)."""
    if mkv_track.get("type") != "video":
        return False
    props = mkv_track.get("properties", {})
    codec_txt = (str(mkv_track.get("codec", "")) + " " + str(props.get("codec_id", ""))).upper()
    return any(m in codec_txt for m in PICTURE_CODEC_MARKERS)

# =========================================================================
# ROZPOZNÁNÍ KOMENTÁŘŮ A STOP PRO NEVIDOMÉ (AD) – výpočet je ve společném jádře (trackforge_core.roles),
# tady jen české texty výsledků (stejné věty jako dřív).
# =========================================================================
ROLES_TEXT = tfc_texts.ROLE_TEXT["cs"]
roles_label_role = tfc_roles.label_role


def roles_result_cs(r):
    """Výsledek jádra → slovník aplikace: jistota a důvod česky (role, příznaky a čísla beze změny)."""
    out = dict(r)
    out["confidence"] = tfc_texts.confidence_text(r["confidence"], "cs")
    out["reason"] = tfc_texts.reason_text(r, "cs")
    return out


def audio_track_label(t):
    """Popisek zvukové stopy v seznamech (jako dřív v get_tracks)."""
    flags = (" [DEFAULT]" if t.get("is_default") else "") + (" [AD-Popis]" if t.get("is_ad") else "") + \
            (" [KOMENTÁŘ]" if t.get("is_comm") else "")
    br, est = int(t.get("bit_rate") or 0), int(t.get("bit_rate_est") or 0)
    kbps = f"{br//1000}kbps" if br > 0 else (f"≈{est//1000}kbps VBR" if est else "VBR")
    return f"[{t['idx']}] {t['lang_raw'].upper()}{flags} | {t.get('channels')}ch {t.get('codec', '')} ({kbps}) | {t.get('title_raw', '')}"


def subs_track_label(t):
    """Popisek titulkové stopy v seznamech (jako dřív v get_tracks)."""
    flags = (" [FORCED]" if t.get("forced") else "") + (" [DEFAULT]" if t.get("is_default") else "") + \
            (" [SDH]" if t.get("is_sdh") else "")
    return f"[{t['idx']}] {t['lang_raw'].upper()}{flags} | {t.get('codec', '')} | {t.get('title_raw', '')}"


# =========================================================================
# ROZBOR TITULKŮ (forced / SDH / komentář) A VYTAŽENÍ FORCED Z PGS BEZ JAVY
# Stejné jádro jako tools/sub_roles.py (při změně upravit obojí).
# =========================================================================
SUBS_PGS_CODECS = ("hdmv_pgs_subtitle", "pgs", "s_hdmv/pgs")
SUBS_VOBSUB_CODECS = ("dvd_subtitle", "vobsub", "s_vobsub")
SUBS_TEXT_CODECS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "s_text/utf8", "s_text/ass", "s_text/ssa")
SUBS_RE_COMMENT = re.compile(r"(?i)(commentary|koment[aá][rř])")
SUBS_RE_SDH = re.compile(r"(?i)(\bsdh\b|\bcc\b|hearing|neslyš|\bhi\b)")
SUBS_RE_FORCED = re.compile(r"(?i)(forced|vynucen)")
SUBS_RE_SDH_CUE = re.compile(r"\[[^\]]{2,}\]|\([^)]{3,}\)|[♪♫]|^\s*-?\s*[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ0-9 .'\-]{1,25}:", re.M)
SUBS_RE_TAGS = re.compile(r"\{[^}]*\}|<[^>]+>")
SUBS_TEXT = {"forced": "forced", "sdh": "pro neslyšící (SDH)", "commentary": "komentář", "full": "plné titulky",
            "unknown": "nelze určit"}


def subs_group(codec):
    c = (codec or "").lower()
    if c in SUBS_PGS_CODECS:
        return "pgs"
    if c in SUBS_VOBSUB_CODECS:
        return "vobsub"
    if c in SUBS_TEXT_CODECS:
        return "text"
    return "other"


# ---------------------------------------------------------------------------
# PGS (Blu-ray obrázkové titulky)
# ---------------------------------------------------------------------------
def _subs_pcs_parse(p):
    w, h, fr, num, state, pal_upd, pal_id, nobj = struct.unpack_from(">HHBHBBBB", p, 0)
    objs, o = [], 11
    for _ in range(nobj):
        oid, win, flags, x, y = struct.unpack_from(">HBBHH", p, o)
        o += 8
        crop = bytes(p[o:o + 8]) if flags & 0x80 else b""
        o += len(crop)
        objs.append({"id": oid, "win": win, "flags": flags, "x": x, "y": y, "crop": crop})
    return {"w": w, "h": h, "fr": fr, "num": num, "state": state, "pal_upd": pal_upd, "pal_id": pal_id, "objs": objs}


def _subs_pcs_build(pcs, objs, state):
    b = struct.pack(">HHBHBBBB", pcs["w"], pcs["h"], pcs["fr"], pcs["num"], state, 0, pcs["pal_id"], len(objs))
    for ob in objs:
        b += struct.pack(">HBBHH", ob["id"], ob["win"], ob["flags"], ob["x"], ob["y"]) + ob["crop"]
    return b


def _subs_seg(typ, pts, dts, payload):
    return b"PG" + struct.pack(">IIBH", pts & 0xFFFFFFFF, dts & 0xFFFFFFFF, typ, len(payload)) + payload


def subs_pgs_read(path):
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
            cur = {"pts": pts, "pcs": _subs_pcs_parse(payload), "segs": []}
            sets.append(cur)
        if cur is None:
            continue
        cur["segs"].append((typ, pts, dts, payload))
        if typ == 0x80:
            cur = None
    return sets


def subs_pgs_events(sets):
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


def subs_pgs_filter_forced(src, dst):
    """Do dst zapíše jen titulky se značkou forced. Každý ponechaný display set je soběstačný (začátek epochy
    s oknem, paletou a obrázkem), po něm následuje zhasnutí. Vrací počet forced titulků (0 = soubor se nezapsal)."""
    sets = subs_pgs_read(src)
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
            out += _subs_seg(0x16, pts, 0, _subs_pcs_build(pcs, forced_objs, 0x80))
            out += _subs_seg(0x17, pts, 0, wds)
            pal = pds.get(pcs["pal_id"])
            if pal:
                out += _subs_seg(0x14, pts, 0, pal)
            for oid in dict.fromkeys(o["id"] for o in forced_objs):
                for p in ods[oid]:
                    out += _subs_seg(0x15, pts, 0, p)
            out += _subs_seg(0x80, pts, 0, b"")
            key = tuple(sorted(o["id"] for o in forced_objs))
            if not showing or (key != shown_key and not pcs["pal_upd"]):
                count += 1
            showing, shown_key = True, key
        elif showing and not (pcs["pal_upd"] and not pcs["objs"]):
            out += _subs_seg(0x16, pts, 0, _subs_pcs_build(pcs, [], 0x00))
            out += _subs_seg(0x17, pts, 0, wds)
            out += _subs_seg(0x80, pts, 0, b"")
            showing, shown_key = False, None
    if count:
        with open(dst, "wb") as f:
            f.write(out)
    return count


# ---------------------------------------------------------------------------
# VobSub (DVD obrázkové titulky, .idx + .sub z mkvextract)
# ---------------------------------------------------------------------------
def _subs_vobsub_index(idx_path):
    """(řádky hlavičky .idx, [(čas s, pozice v .sub, původní řádek)])."""
    head, ents = [], []
    with open(idx_path, encoding="latin-1") as f:
        for line in f:
            m = re.match(r"\s*timestamp:\s*(-?)(\d+):(\d+):(\d+):(\d+),\s*filepos:\s*([0-9a-fA-F]+)", line)
            if m:
                t = int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)) + int(m.group(5)) / 1000
                ents.append(((-t if m.group(1) else t), int(m.group(6), 16), line))
            else:
                head.append(line)
    return head, ents


def _subs_vobsub_spu(chunk):
    """Z bloku MPEG-PS (pack + PES private stream 1) složí jeden titulek SPU."""
    spu, pos, n = bytearray(), 0, len(chunk)
    while pos + 4 <= n:
        if chunk[pos:pos + 3] != b"\x00\x00\x01":
            pos += 1
            continue
        sid = chunk[pos + 3]
        if sid == 0xBA:  # pack header (MPEG-2)
            if pos + 14 > n:
                break
            pos += 14 + (chunk[pos + 13] & 0x07)
        elif sid == 0xBD and pos + 9 <= n:  # private stream 1 = titulky
            ln = struct.unpack_from(">H", chunk, pos + 4)[0]
            hdr = chunk[pos + 8]
            data = chunk[pos + 9 + hdr:pos + 6 + ln]
            spu += data[1:]  # první bajt = číslo titulkového proudu
            pos += 6 + ln
        elif pos + 6 <= n:
            pos += 6 + struct.unpack_from(">H", chunk, pos + 4)[0]
        else:
            break
    if len(spu) >= 4:
        size = struct.unpack_from(">H", spu, 0)[0]
        return bytes(spu[:size]) if size else bytes(spu)
    return b""


def _subs_spu_info(spu):
    """(forced, trvání s) z řídicích sekvencí SPU. Příkaz 0x00 = vynucené zobrazení (forced)."""
    if len(spu) < 4:
        return False, None
    forced, dur = False, None
    off = struct.unpack_from(">H", spu, 2)[0]
    seen = set()
    while off + 4 <= len(spu) and off not in seen:
        seen.add(off)
        delay = struct.unpack_from(">H", spu, off)[0] * 1024 / 90000.0
        nxt = struct.unpack_from(">H", spu, off + 2)[0]
        p = off + 4
        while p < len(spu):
            c = spu[p]
            p += 1
            if c == 0x00:
                forced = True
            elif c == 0x02:
                dur = delay
            elif c == 0x03 or c == 0x04:
                p += 2
            elif c == 0x05:
                p += 6
            elif c == 0x06:
                p += 4
            elif c == 0x07 and p + 2 <= len(spu):
                p += struct.unpack_from(">H", spu, p)[0]
            elif c == 0xFF:
                break
        if nxt == off:
            break
        off = nxt
    return forced, dur


def subs_vobsub_events(idx_path):
    """[(začátek, konec, forced, None)] z dvojice .idx/.sub."""
    head, ents = _subs_vobsub_index(idx_path)
    sub_path = os.path.splitext(idx_path)[0] + ".sub"
    with open(sub_path, "rb") as f:
        data = f.read()
    ev = []
    for k, (t, pos, _l) in enumerate(ents):
        end_pos = ents[k + 1][1] if k + 1 < len(ents) else len(data)
        forced, dur = _subs_spu_info(_subs_vobsub_spu(data[pos:end_pos]))
        nxt = ents[k + 1][0] if k + 1 < len(ents) else t + 4.0
        ev.append((t, t + dur if dur else min(nxt, t + 4.0), forced, None))
    return ev


def subs_vobsub_filter_forced(idx_path, out_idx):
    """Zapíše .idx/.sub jen s titulky, které mají příkaz forced. Každý titulek VobSub je soběstačný
    (vlastní obrázek i čas zhasnutí), stačí tedy zkopírovat jeho data. Vrací počet (0 = nic se nezapsalo)."""
    head, ents = _subs_vobsub_index(idx_path)
    with open(os.path.splitext(idx_path)[0] + ".sub", "rb") as f:
        data = f.read()
    out, lines = bytearray(), []
    for k, (t, pos, line) in enumerate(ents):
        end_pos = ents[k + 1][1] if k + 1 < len(ents) else len(data)
        chunk = data[pos:end_pos]
        forced, _d = _subs_spu_info(_subs_vobsub_spu(chunk))
        if forced:
            lines.append(re.sub(r"filepos:\s*[0-9a-fA-F]+", f"filepos: {len(out):09x}", line))
            out += chunk
    if not lines:
        return 0
    with open(os.path.splitext(out_idx)[0] + ".sub", "wb") as f:
        f.write(out)
    with open(out_idx, "w", encoding="latin-1", newline="") as f:
        f.write("".join(head).rstrip("\r\n") + "\n" + "".join(lines))
    return len(lines)


def subs_filter_forced(src, dst):
    """Vytažení forced titulků z PGS (.sup) nebo VobSub (.idx) – podle přípony zdroje."""
    if src.lower().endswith(".idx"):
        return subs_vobsub_filter_forced(src, dst)
    return subs_pgs_filter_forced(src, dst)


# ---------------------------------------------------------------------------
# Textové titulky
# ---------------------------------------------------------------------------
def _subs_ts(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac) / (10 ** len(frac))


def subs_text_events(path):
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
                    st = _subs_ts(*re.match(r"(\d+):(\d+):(\d+)[.:](\d+)", d["start"].strip()).groups())
                    en = _subs_ts(*re.match(r"(\d+):(\d+):(\d+)[.:](\d+)", d["end"].strip()).groups())
                except (AttributeError, KeyError):
                    continue
                t = SUBS_RE_TAGS.sub("", d.get("text", "")).replace("\\N", "\n").replace("\\n", "\n").strip()
                if t:
                    ev.append((st, en, False, t))
    else:
        for m in re.finditer(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)[^\n]*\n(.*?)(?:\n\s*\n|\Z)", txt, re.S):
            g = m.groups()
            t = SUBS_RE_TAGS.sub("", g[8]).strip()
            if t:
                ev.append((_subs_ts(*g[0:4]), _subs_ts(*g[4:8]), False, t))
    ev.sort(key=lambda e: e[0])
    return ev


# ---------------------------------------------------------------------------
# Rozbor
# ---------------------------------------------------------------------------
def subs_overlap(a, b, tol=0.5):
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


def _subs_run_progress(cmd, parse, progress=None, cancel=None, creationflags=0):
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


def subs_extract(path, tracks, tmp, ffmpeg="ffmpeg", mkvextract=None, creationflags=0, progress=None, cancel=None, duration=None):
    """Jedním čtením souboru vytáhne všechny zadané titulkové stopy. Vrací {idx: soubor}.
    S mkvextract (Windows aplikace) podle mkv_id, jinak FFmpegem podle idx. progress(podíl) hlásí postup čtení."""
    outs = {}
    if mkvextract:
        args = []
        for t in tracks:
            g = subs_group(t["codec"])
            ext = ".sup" if g == "pgs" else ".idx" if g == "vobsub" else (".ass" if "ass" in t["codec"].lower() or "ssa" in t["codec"].lower() else ".srt")
            o = os.path.join(tmp, f"s{t['idx']}{ext}")
            args.append(f"{t['mkv_id']}:{o}")
            outs[t["idx"]] = o

        def _p(line):
            m = re.search(r"(\d+)\s*%", line)
            return int(m.group(1)) / 100 if m else None
        _subs_run_progress([mkvextract, "--gui-mode", path, "tracks"] + args, _p, progress, cancel, creationflags)
    else:
        cmd = [ffmpeg, "-v", "error", "-nostats", "-progress", "pipe:1", "-y", "-i", path]
        for t in tracks:
            if subs_group(t["codec"]) == "vobsub":
                continue  # DVD titulky umí vytáhnout jen mkvextract (aplikace ho má vždy)
            if subs_group(t["codec"]) == "pgs":
                o = os.path.join(tmp, f"s{t['idx']}.sup")
                cmd += ["-map", f"0:{t['idx']}", "-c", "copy", "-f", "sup", o]
            else:
                o = os.path.join(tmp, f"s{t['idx']}.srt")
                cmd += ["-map", f"0:{t['idx']}", "-c:s", "srt", "-f", "srt", o]
            outs[t["idx"]] = o

        def _p(line):
            m = re.match(r"out_time_(?:ms|us)=(\d+)", line)
            return int(m.group(1)) / 1e6 / duration if m and duration else None
        _subs_run_progress(cmd, _p, progress, cancel, creationflags)
    return {i: o for i, o in outs.items() if os.path.exists(o) and os.path.getsize(o) > 0}


def subs_label_role(t):
    title = t.get("title") or ""
    if t.get("comment") or SUBS_RE_COMMENT.search(title):
        return "commentary"
    if t.get("forced") or SUBS_RE_FORCED.search(title):
        return "forced"
    if t.get("sdh") or SUBS_RE_SDH.search(title):
        return "sdh"
    return None


def subs_analyze(path, tracks, duration, ffmpeg="ffmpeg", mkvextract=None, keep_dir=None, creationflags=0, workers=None,
                 progress=None, cancel=None, pre_files=None):
    """tracks: dicty idx, mkv_id, lang, codec, title, forced, sdh, comment.
    pre_files: {idx: soubor} pro stopy, které už jsou venku (externí titulky) – ty se z MKV nevytahují.
    Vrací {idx: výsledek} (role, label, confidence, reason, mismatch, n, n_forced, extractable, sup)."""
    pre_files = dict(pre_files or {})
    usable = [t for t in tracks if subs_group(t["codec"]) in ("pgs", "vobsub", "text") and t["idx"] not in pre_files]
    if not mkvextract:
        usable = [t for t in usable if subs_group(t["codec"]) != "vobsub"]
    tmp = keep_dir or tempfile.mkdtemp(prefix="tf_subs_")
    files = subs_extract(path, usable, tmp, ffmpeg, mkvextract, creationflags, progress, cancel, duration) if usable else {}
    files.update(pre_files)
    if cancel and cancel():
        raise KeyboardInterrupt

    def _parse(item):
        idx, f = item
        try:
            fl = f.lower()
            return idx, (subs_pgs_events(subs_pgs_read(f)) if fl.endswith(".sup") else subs_vobsub_events(f) if fl.endswith(".idx") else subs_text_events(f))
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
        plain = [t for t in full if subs_label_role(t) not in ("commentary", "sdh")] or \
            [t for t in full if subs_label_role(t) == "sdh"] or full
        ref = min(plain, key=lambda t: (subs_group(t["codec"]) != "text", len(meas[t["idx"]]))) if plain else None
        for t in ts:
            i = t["idx"]
            lr = subs_label_role(t)
            ev = meas.get(i)
            graphic = subs_group(t["codec"]) in ("pgs", "vobsub")
            r = {"label": lr, "n": len(ev) if ev else 0, "n_forced": 0, "extractable": False, "sup": None, "mismatch": False,
                 "forced_info": "forced: neověřeno" if graphic else ""}
            if not ev:
                if subs_group(t["codec"]) == "vobsub" and not mkvextract:
                    why = "DVD titulky jdou rozebrat jen s mkvextract"
                elif subs_group(t["codec"]) != "other":
                    why = "titulky se nepodařilo přečíst"
                else:
                    why = "tento formát titulků se nerozebírá"
                r.update(role=lr or "unknown", confidence="podle názvu" if lr else "-", reason=why)
                out[i] = r
                continue
            n = len(ev)
            nf = sum(1 for e in ev if e[2])
            r["n_forced"] = nf
            rate = n / minutes
            grp = subs_group(t["codec"])
            if graphic:
                r["sup"] = files.get(i)
                r["forced_info"] = ("forced: žádné" if nf == 0 else f"celá forced ({nf})" if nf >= 0.8 * n
                                    else f"forced: {nf} z {n} → lze vytáhnout")
            # obsah
            if graphic and nf >= 0.8 * n:
                cr, cc, cw = "forced", "jistá", f"všech {n} titulků má značku forced"
            elif rate < 1.0 and (n_max == n or n < 0.3 * n_max):
                cr, cc, cw = "forced", ("vysoká" if rate < 0.6 else "střední"), f"jen {n} titulků ({rate:.1f} za minutu)"
            else:
                ov = subs_overlap(ev, meas[ref["idx"]]) if ref and ref["idx"] != i else 1.0
                sdh = sum(1 for e in ev if e[3] and SUBS_RE_SDH_CUE.search(e[3])) / n if grp == "text" else None
                nr = len(meas[ref["idx"]]) if ref else n
                if ref and ref["idx"] != i and ov < 0.35:
                    cr, cc, cw = "commentary", "střední", f"jen {ov * 100:.0f} % titulků časově sedí na dialogy plné stopy"
                elif sdh is not None and sdh >= 0.08:
                    cr, cc, cw = "sdh", ("vysoká" if sdh >= 0.15 else "střední"), f"{sdh * 100:.0f} % titulků obsahuje popisy zvuků / jména mluvčích"
                elif graphic and ref and ref["idx"] != i and n >= 1.12 * nr and ov >= 0.75:
                    cr, cc, cw = "sdh", "střední", f"stejné časy jako plná stopa a o {(n / nr - 1) * 100:.0f} % titulků víc"
                else:
                    cr, cc, cw = "full", "vysoká" if sdh is not None else "střední", f"{n} titulků ({rate:.1f} za minutu)"
            if graphic and 0 < nf < 0.8 * n:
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
                r.update(role=cr, confidence=cc, mismatch=True, reason=f"označeno jako {SUBS_TEXT[lr]}, obsahem spíš {SUBS_TEXT[cr]}; {cw}")
            out[i] = r
    if not keep_dir:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# =========================================================================
# TAGY MKV: zachovat ENCODING_* / AUDIO_SYNC_* / SUB_SYNC_* a statistiky stop, zbytek při čištění vyhodit
# Stejné jádro jako tools/mkv_tags.py (při změně upravit obojí). Pravidla viz docs/tags.md.
# =========================================================================
MKVTAGS_KEEP_GLOBAL_PREFIXES = ("ENCODING_", "AUDIO_SYNC_", "SUB_SYNC_")
MKVTAGS_TRACK_STATISTICS = ("BPS", "DURATION", "NUMBER_OF_FRAMES", "NUMBER_OF_BYTES",
                            "_STATISTICS_WRITING_APP", "_STATISTICS_WRITING_DATE_UTC", "_STATISTICS_TAGS")
MKVTAGS_SYNC_VERIFIED, MKVTAGS_SYNC_MANUAL = "verified", "manual"
_MKVTAGS_UID_TARGETS = ("TrackUID", "EditionUID", "ChapterUID", "AttachmentUID")


def mkvtags_parse(xml_text):
    """XML z mkvextract → seznam prvků <Tag>."""
    xml_text = (xml_text or "").lstrip("\ufeff").strip()
    if not xml_text:
        return []
    return list(ET.fromstring(xml_text).findall("Tag"))


def _mkvtags_targets(tag):
    out = {}
    tg = tag.find("Targets")
    if tg is not None:
        for c in tg:
            out.setdefault(c.tag, []).append((c.text or "").strip())
    return out


def _mkvtags_name(simple):
    return (simple.findtext("Name") or "").strip()


def mkvtags_is_global(tag):
    """Globální tag = nemíří na žádnou stopu, edici, kapitolu ani přílohu."""
    t = _mkvtags_targets(tag)
    return not any(k in t for k in _MKVTAGS_UID_TARGETS)


def mkvtags_global(tags, keep_prefixes=MKVTAGS_KEEP_GLOBAL_PREFIXES):
    """Kopie globálních <Tag> jen s povolenými položkami (keep_prefixes=None = všechny).
    Cíl tagu (Targets) zůstává, prázdné tagy vypadnou."""
    out = []
    for tag in tags or []:
        if not mkvtags_is_global(tag):
            continue
        new = ET.Element("Tag")
        tg = tag.find("Targets")
        new.append(copy.deepcopy(tg) if tg is not None else ET.Element("Targets"))
        for s in tag.findall("Simple"):
            if keep_prefixes is None or _mkvtags_name(s).upper().startswith(tuple(keep_prefixes)):
                new.append(copy.deepcopy(s))
        if new.find("Simple") is not None:
            out.append(new)
    return out


def mkvtags_set(global_tags, reset_prefix=None, values=None):
    """Smaže položky s předponou reset_prefix (a ty, které se přepisují) a zapíše values (jméno → text)."""
    values = dict(values or {})
    names = {k.upper() for k in values}
    for tag in global_tags:
        for s in list(tag.findall("Simple")):
            n = _mkvtags_name(s).upper()
            if (reset_prefix and n.startswith(reset_prefix)) or n in names:
                tag.remove(s)
    global_tags = [t for t in global_tags if t.find("Simple") is not None]
    if values:
        target = global_tags[0] if global_tags else None
        if target is None:
            target = ET.Element("Tag")
            ET.SubElement(target, "Targets")
            global_tags.append(target)
        for k, v in values.items():
            s = ET.SubElement(target, "Simple")
            ET.SubElement(s, "Name").text = k
            ET.SubElement(s, "String").text = str(v)
    return global_tags


def mkvtags_now_utc():
    """Čas ve tvaru jako ENCODING_DATE z HB Clusteru: 2026-12-08T12:20:00Z."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mkvtags_sync_values(kind, status, when=None):
    """kind 'AUDIO' / 'SUB' → (předpona k vymazání, nové hodnoty). status None = jen smazat neplatné údaje."""
    prefix = f"{kind}_SYNC_"
    if not status:
        return prefix, {}
    return prefix, {f"{prefix}CHECK": status, f"{prefix}DATE": when or mkvtags_now_utc()}


def mkvtags_track_stats(tags):
    """{TrackUID: [kopie položek se statistikami stopy]}."""
    out = {}
    for tag in tags or []:
        t = _mkvtags_targets(tag)
        if "TrackUID" not in t or any(k in t for k in ("EditionUID", "ChapterUID", "AttachmentUID")):
            continue
        keep = [copy.deepcopy(s) for s in tag.findall("Simple") if _mkvtags_name(s).upper() in MKVTAGS_TRACK_STATISTICS]
        for uid in t["TrackUID"]:
            out.setdefault(uid, []).extend(copy.deepcopy(x) for x in keep)
    return out


def mkvtags_flat(tags_list):
    """[(JMÉNO, hodnota)] z globálních tagů – pro porovnání a výpis."""
    return [(_mkvtags_name(s).upper(), (s.findtext("String") or "").strip()) for t in tags_list or [] for s in t.findall("Simple")]


def mkvtags_needs_cleaning(tags, wanted_global):
    """Je potřeba něco měnit? (globální tagy jiné než požadované, nebo tagy stop mimo statistiky, nebo tagy
    kapitol / edic / příloh)."""
    if sorted(mkvtags_flat([t for t in tags or [] if mkvtags_is_global(t)])) != sorted(mkvtags_flat(wanted_global)):
        return True
    for tag in tags or []:
        if mkvtags_is_global(tag):
            continue
        t = _mkvtags_targets(tag)
        if "TrackUID" not in t or any(k in t for k in ("EditionUID", "ChapterUID", "AttachmentUID")):
            return True
        if any(_mkvtags_name(s).upper() not in MKVTAGS_TRACK_STATISTICS for s in tag.findall("Simple")):
            return True
    return False


def mkvtags_to_xml(tag_elems):
    root = ET.Element("Tags")
    for t in tag_elems:
        root.append(copy.deepcopy(t))
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def mkvtags_read(mkvextract, path, creationflags=0):
    """Tagy souboru: seznam <Tag>; [] = soubor žádné tagy nemá; None = nejde přečíst (pak se nic nemění)."""
    if not mkvextract:
        return None
    tmp = tempfile.mkdtemp(prefix="tf_tags_")
    try:
        out = os.path.join(tmp, "tags.xml")
        r = subprocess.run([mkvextract, path, "tags", out], capture_output=True, creationflags=creationflags, timeout=300)
        if r.returncode not in (0, 1):
            return None
        if not os.path.exists(out) or os.path.getsize(out) == 0:
            return []
        with open(out, encoding="utf-8-sig", errors="replace") as f:
            return mkvtags_parse(f.read())
    except (OSError, ET.ParseError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def mkvtags_write_args(tmp, global_tags, track_stats=None, track_numbers=None, clear_all=False):
    """Argumenty pro mkvpropedit. Soubory XML se zapíšou do tmp a předávají se bez cesty –
    mkvpropedit se musí spustit se složkou tmp jako pracovní (cesta s „C:“ by se v parametru rozpadla).
    clear_all: nejdřív smazat všechny tagy (i kapitol a příloh), pak zapsat globální a statistiky stop."""
    args = ["--tags", "all:"] if clear_all else []
    if global_tags:
        with open(os.path.join(tmp, "global.xml"), "w", encoding="utf-8") as f:
            f.write(mkvtags_to_xml(global_tags))
        args += ["--tags", "global:global.xml"]
    elif not clear_all:
        args += ["--tags", "global:"]
    if clear_all:
        for uid, simples in (track_stats or {}).items():
            num = (track_numbers or {}).get(str(uid))
            if num is None or not simples:
                continue
            tag = ET.Element("Tag")
            ET.SubElement(tag, "Targets")
            for s in simples:
                tag.append(s)
            name = f"track{num}.xml"
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(mkvtags_to_xml([tag]))
            args += ["--tags", f"track:@{num}:{name}"]
    return args


def mkvtags_write_global(mkvpropedit, path, global_tags, creationflags=0):
    """Nahradí globální tagy souboru (jen hlavička, bez remuxu). Vrací True při úspěchu."""
    tmp = tempfile.mkdtemp(prefix="tf_tagw_")
    try:
        args = mkvtags_write_args(tmp, global_tags)
        r = subprocess.run([mkvpropedit, os.path.abspath(path)] + args, cwd=tmp, capture_output=True,
                           creationflags=creationflags)
        return r.returncode in (0, 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def mkvtags_describe(global_tags):
    """Krátký popis pro log: „ENCODING_ 5×, AUDIO_SYNC_CHECK=verified, AUDIO_SYNC_DATE=…“."""
    flat = mkvtags_flat(global_tags)
    enc = sum(1 for n, _v in flat if n.startswith("ENCODING_"))
    parts = [f"ENCODING_* {enc}×"] if enc else []
    parts += [f"{n}={v}" for n, v in flat if not n.startswith("ENCODING_")]
    return ", ".join(parts) if parts else "žádné"


# =========================================================================
# NÁHLED VÝSLEDNÉHO MKV (pořadí stop přetažením, zařazení, název, příznaky)
# =========================================================================
class MuxPlanView(tk.LabelFrame):
    """Položka plánu (dict): key, src (0 kvalitní / 1 dabing), kind (audio / subs), t (stopa z get_tracks), include,
    src_text, desc, name, default, forced, comment, vi, hi, role, role_warn, role_tip."""
    FLAG_COLS = (("default", "D", "Default"), ("forced", "F", "Forced"), ("comment", "K", "Komentář"),
                 ("vi", "AD", "Pro nevidomé"), ("hi", "SDH", "Pro neslyšící"))
    HINT = "Tažením myší = pořadí · ☐/☑ = do výstupu · klik do D F K AD SDH = příznak · dvojklik na název = upravit"

    def __init__(self, parent, title, on_include=None, on_reset=None, on_listen=None, extra_buttons=(), height=7):
        super().__init__(parent, text=title, font=("Arial", 10, "bold"), padx=6, pady=3)
        self.on_include, self.on_reset, self.on_listen = on_include, on_reset, on_listen
        self.on_external_edit = None  # dvojklik na zdroj / stopu externího souboru
        self.entries = {}
        self.modified = False
        self._drag = None
        self._editor = None
        bar = tk.Frame(self)
        bar.pack(fill="x")
        for text, cmd in extra_buttons:
            tk.Button(bar, text=text, command=cmd, font=("Arial", 8, "bold"), bg="#d9edf7").pack(side="left", padx=2)
        tk.Button(bar, text="↺ Vrátit podle zvyklostí", command=self._reset, font=("Arial", 8, "bold")).pack(side="left", padx=2)
        tk.Button(bar, text="⬆", width=3, command=lambda: self.move_selected(-1)).pack(side="left", padx=1)
        tk.Button(bar, text="⬇", width=3, command=lambda: self.move_selected(1)).pack(side="left", padx=1)
        self.btn_listen = tk.Button(bar, text="🔎 Analyzovat stopy (zvuk + titulky)", command=self._listen, bg="#e6ccff",
                                    font=("Arial", 8, "bold"))
        self.btn_listen.pack(side="left", padx=6)
        self.lbl_info = tk.Label(bar, text=self.HINT, fg="#555555", font=("Arial", 8), anchor="w", justify="left")
        self.lbl_info.pack(side="left", padx=4, fill="x", expand=True)

        body = tk.Frame(self)
        body.pack(fill="both", expand=True)
        self.cols = ("src", "track", "name") + tuple(c for c, _, _ in self.FLAG_COLS) + ("role",)
        self.tv = ttk.Treeview(body, columns=self.cols, show="tree headings", height=height, selectmode="browse")
        self.tv.heading("#0", text="Výstup")
        self.tv.column("#0", width=60, stretch=False, anchor="center")
        for c, t, w in (("src", "Zdroj", 105), ("track", "Stopa", 270), ("name", "Název stopy (dvojklik)", 220)):
            self.tv.heading(c, text=t, anchor="w")
            self.tv.column(c, width=w, stretch=False, anchor="w")
        for c, short, _long in self.FLAG_COLS:
            self.tv.heading(c, text=short)
            self.tv.column(c, width=40, stretch=False, anchor="center")
        self.tv.heading("role", text="Rozpoznáno", anchor="w")
        self.tv.column("role", width=220, stretch=True, anchor="w")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        self.tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tv.tag_configure("off", foreground="#9a9a9a")
        self.tv.tag_configure("video", foreground="#555555")
        self.tv.tag_configure("warn", background="#f8d7da")
        self.tv.bind("<ButtonPress-1>", self._press)
        self.tv.bind("<B1-Motion>", self._motion)
        self.tv.bind("<ButtonRelease-1>", self._release)
        self.tv.bind("<Double-1>", self._dbl)
        self.tv.bind("<<TreeviewSelect>>", self._selected)

    # --- data ---
    def set_entries(self, entries, video_rows=()):
        self._close_editor(False)
        self.tv.delete(*self.tv.get_children())
        self.entries = {}
        self.tv.yview_moveto(0)
        for n, text in enumerate(video_rows):
            self.tv.insert("", "end", iid=f"_video{n}", text="🎞", values=("Kvalitní", text, "", "", "", "", "", "", ""),
                           tags=("video",))
        for e in entries:
            iid = self.tv.insert("", "end", text="")
            self.entries[iid] = e
            self._refresh(iid)
        self.modified = False

    def get_entries(self):
        return [self.entries[i] for i in self.tv.get_children() if i in self.entries]

    def remove_entry(self, e):
        for iid, x in list(self.entries.items()):
            if x is e:
                self.tv.delete(iid)
                del self.entries[iid]

    def add_entry(self, e, after=None):
        """Vloží položku (např. vytažené forced titulky) hned za položku after."""
        pos = "end"
        for iid, x in self.entries.items():
            if x is after:
                pos = self.tv.index(iid) + 1
        iid = self.tv.insert("", pos, text="")
        self.entries[iid] = e
        self._refresh(iid)

    def set_include(self, e, value):
        for iid, x in self.entries.items():
            if x is e and x["include"] != value:
                x["include"] = value
                self._refresh(iid)

    def refresh_all(self):
        for iid in self.entries:
            self._refresh(iid)

    def _refresh(self, iid):
        e = self.entries[iid]
        flags = ["✔" if e.get(c) else "" for c, _, _ in self.FLAG_COLS]
        if e["kind"] != "subs":
            flags[1] = "·" if not e.get("forced") else "✔"
        src_text = e["src_text"]
        if e.get("external") and e["external"].get("delay_ms"):
            src_text += f" {e['external']['delay_ms']:+d} ms"
        self.tv.item(iid, text="☑" if e["include"] else "☐",
                     values=(src_text, e["desc"], e["name"], *flags, e.get("role", "")),
                     tags=tuple(t for t, on in (("off", not e["include"]), ("warn", e.get("role_warn"))) if on))

    # --- myš ---
    def _col(self, x):
        c = self.tv.identify_column(x)
        if c == "#0":
            return "#0"
        try:
            return self.cols[int(c[1:]) - 1]
        except (ValueError, IndexError):
            return None

    def _press(self, event):
        self._close_editor(True)
        self._drag = None
        iid = self.tv.identify_row(event.y)
        e = self.entries.get(iid)
        if not e:
            return
        col = self._col(event.x)
        if col == "#0":
            e["include"] = not e["include"]
            self.modified = True
            self._refresh(iid)
            if self.on_include:
                self.on_include(e)
            return "break"
        if col in [c for c, _, _ in self.FLAG_COLS]:
            if col == "forced" and e["kind"] != "subs":
                return "break"
            e[col] = not e.get(col)
            self.modified = True
            self._refresh(iid)
            return "break"
        self._drag = iid

    def _motion(self, event):
        if not self._drag:
            return
        tgt = self.tv.identify_row(event.y)
        if tgt and tgt != self._drag and tgt in self.entries and self.entries[tgt]["kind"] == self.entries[self._drag]["kind"]:
            self.tv.move(self._drag, "", self.tv.index(tgt))
            self.modified = True
            self.tv.configure(cursor="fleur")

    def _release(self, _event):
        self._drag = None
        self.tv.configure(cursor="")

    def move_selected(self, d):
        iid = self.tv.focus()
        if iid not in self.entries:
            return
        kids = list(self.tv.get_children())
        j = kids.index(iid) + d
        if 0 <= j < len(kids) and kids[j] in self.entries and self.entries[kids[j]]["kind"] == self.entries[iid]["kind"]:
            self.tv.move(iid, "", j)
            self.modified = True

    def _selected(self, _event):
        if str(self.btn_listen.cget("state")) == "disabled":
            return  # během analýzy řádek ukazuje průběh
        e = self.entries.get(self.tv.focus())
        self.lbl_info.config(text=(e.get("role_tip") or self.HINT) if e else self.HINT, fg="#555555")

    # --- úprava názvu ---
    def _dbl(self, event):
        iid = self.tv.identify_row(event.y)
        if iid in self.entries and self.entries[iid].get("external") and self._col(event.x) in ("src", "track") \
                and self.on_external_edit:
            self.on_external_edit(self.entries[iid])
            return "break"
        if iid not in self.entries or self._col(event.x) != "name":
            return
        box = self.tv.bbox(iid, "name")
        if not box:
            return
        x, y, w, h = box
        ed = tk.Entry(self.tv)
        ed.insert(0, self.entries[iid]["name"])
        ed.select_range(0, "end")
        ed.place(x=x, y=y, width=max(w, 160), height=h)
        ed.focus_set()
        ed.bind("<Return>", lambda _e: self._close_editor(True))
        ed.bind("<Escape>", lambda _e: self._close_editor(False))
        ed.bind("<FocusOut>", lambda _e: self._close_editor(True))
        self._editor = (ed, iid)
        return "break"

    def _close_editor(self, save):
        if not self._editor:
            return
        ed, iid = self._editor
        self._editor = None
        if save and iid in self.entries:
            val = ed.get().strip()
            if val != self.entries[iid]["name"]:
                self.entries[iid]["name"] = val
                self.modified = True
                self._refresh(iid)
        ed.destroy()

    def _reset(self):
        self._close_editor(False)
        if self.on_reset:
            self.on_reset()

    def _listen(self):
        if self.on_listen:
            self.on_listen()


class CancelException(Exception):
    pass

def safe_float(val, default=0.0):
    try:
        if val is None:
            return default
        return float(str(val).replace('N/A', str(default)).strip().replace(',', '.'))
    except (ValueError, TypeError):
        return default

def safe_replace_file(src, dst):
    """
    Bezpečně nahradí cílový soubor zdrojovým i mezi různými disky (zabraňuje WinError 17).
    """
    if not os.path.exists(src):
        raise FileNotFoundError(f"Dočasný výstupní soubor nebyl nalezen: {src}")
    try:
        os.replace(src, dst)
    except OSError:
        if os.path.exists(dst):
            os.remove(dst)
        shutil.move(src, dst)

def parse_timecode_to_sec(tc_str):
    s = str(tc_str).strip().replace(',', '.')
    if not s:
        return None
    parts = s.split(':')
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        elif len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        else:
            return float(parts[0])
    except ValueError:
        return None

def normalize_lang(lang_str):
    l = str(lang_str).lower().strip()
    mapping = {
        "czech": "cze", "cesky": "cze", "ces": "cze", "cs": "cze", "cz": "cze", "cs-cz": "cze",
        "english": "eng", "en": "eng", "en-us": "eng", "en-gb": "eng",
        "slovak": "slo", "slovensky": "slo", "slk": "slo", "sk": "slo",
        "french": "fre", "fra": "fre", "fr": "fre",
        "german": "ger", "deu": "ger", "de": "ger",
        "spanish": "spa", "es": "spa",
        "italian": "ita", "it": "ita",
        "russian": "rus", "ru": "rus",
        "polish": "pol", "pl": "pol",
        "hungarian": "hun", "hu": "hun",
        "japanese": "jpn", "ja": "jpn"
    }
    if l in mapping:
        return mapping[l]
    if len(l) <= 3 and l:
        return l
    return "und"

def strip_diacritics(text):
    nfkd = unicodedata.normalize('NFKD', str(text))
    return "".join([c for c in nfkd if not unicodedata.combining(c)]).lower()

def is_duplicate_filename(filename):
    name = strip_diacritics(os.path.splitext(os.path.basename(filename))[0])
    if re.search(r'\b(duplikat|duplicate|kopie|copy)\b', name):
        return True
    if re.search(r'\(\s*\d+\s*\)$', name):
        return True
    return False

def extract_episode_key(filename):
    name = os.path.basename(filename)
    m = re.search(r'(?i)[sS](\d{1,2})\s*[._\-xX]?\s*[eE](\d{1,3})', name)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m2 = re.search(r'(?i)(\d{1,2})[xX](\d{1,3})', name)
    if m2:
        return (int(m2.group(1)), int(m2.group(2)))
    m3 = re.search(r'(?i)(?:ep|episode|dil|díl|part|e)\s*[._\-]?\s*(\d{1,3})\b', name)
    if m3:
        return (1, int(m3.group(1)))
    return None

def extract_clean_episode_title(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    stem = re.sub(r'(?i)\(\s*(?:duplik[aá]t|duplicate|kopie|copy|chyb[ií]|\d+)\s*\)', '', stem)
    m = re.search(r'(?i)[sS]\d{1,2}\s*[._\-xX]?\s*[eE]\d{1,3}\s*[\-_.:\s]*(.*)$', stem)
    raw_title = m.group(1).strip() if (m and m.group(1).strip()) else stem
    clean = strip_diacritics(raw_title)
    clean = re.sub(r'[^a-z0-9]+', ' ', clean).strip()
    return clean if len(clean) >= 3 else ""

def score_audio_track(t):
    score = int(t.get('channels', 2)) * 1000000
    c = t.get('codec', '').lower()
    if 'truehd' in c or 'mlp' in c: score += 90000
    elif 'dts' in c: score += 70000
    elif 'flac' in c or 'pcm' in c: score += 65000
    elif 'eac3' in c: score += 50000
    elif 'ac3' in c: score += 40000
    elif 'aac' in c: score += 30000
    score += (int(t.get('bit_rate', 0)) // 1000)
    if t.get('is_default', 0):
        score += 500
    # Komentář a popis pro nevidomé nikdy nesmí vyhrát (ani jako referenční stopa), bez ohledu na počet kanálů
    if t.get('is_ad', 0) or t.get('is_comm', 0):
        score -= 50000000
    return score

def sort_audio_tracks(tracks):
    for t in tracks:
        t['score'] = score_audio_track(t)
    return sorted(tracks, key=lambda x: x['score'], reverse=True)

def sort_subs_tuple(tracks_tuple):
    for src, t in tracks_tuple:
        score = 0
        l = t['lang_raw'].lower()
        if l in ['cze', 'ces', 'cs']: score += 10000
        elif l in ['slo', 'slk', 'sk']: score += 8000
        elif l in ['eng', 'en']: score += 5000
        if t.get('forced', 0): score += 500
        t['score'] = score
    return sorted(tracks_tuple, key=lambda x: x[1]['score'], reverse=True)

def auto_pick_reference_pair(good_audios, bad_audios):
    if not good_audios or not bad_audios:
        return 0, 0
    for t in good_audios: t['score'] = score_audio_track(t)
    for t in bad_audios: t['score'] = score_audio_track(t)

    good_by_lang, bad_by_lang = {}, {}
    for idx, t in enumerate(good_audios):
        good_by_lang.setdefault(t['lang_raw'], []).append((t['score'], idx, t))
    for idx, t in enumerate(bad_audios):
        bad_by_lang.setdefault(t['lang_raw'], []).append((t['score'], idx, t))

    common_langs = set(good_by_lang.keys()).intersection(set(bad_by_lang.keys()))
    valid_common = [l for l in common_langs if l != 'und']
    priority_order = ['eng', 'cze', 'slo', 'ger', 'fre', 'spa', 'ita', 'rus', 'jpn']

    chosen_lang = None
    if valid_common:
        for p_lang in priority_order:
            if p_lang in valid_common:
                chosen_lang = p_lang
                break
        if not chosen_lang:
            chosen_lang = max(valid_common, key=lambda l: max(x[0] for x in good_by_lang[l]) + max(x[0] for x in bad_by_lang[l]))
    elif 'und' in common_langs:
        chosen_lang = 'und'

    if chosen_lang:
        best_g_idx = max(good_by_lang[chosen_lang], key=lambda x: x[0])[1]
        best_b_idx = max(bad_by_lang[chosen_lang], key=lambda x: x[0])[1]
        return best_g_idx, best_b_idx

    best_g_idx = max(enumerate(good_audios), key=lambda x: x[1]['score'])[0]
    best_b_idx = max(enumerate(bad_audios), key=lambda x: x[1]['score'])[0]
    return best_g_idx, best_b_idx

def make_track_signature(src_label, track_type, t):
    lang = t.get('lang_raw', 'und').upper()
    codec = t.get('codec', 'unknown').lower()
    title = t.get('title_raw', '').strip()
    def_str = " [DEFAULT]" if t.get('is_default', 0) else ""
    ad_str = " [AD-Popis]" if t.get('is_ad', 0) else ""
    if track_type == 'audio':
        ch = f"{t.get('channels', 2)}ch"
        return f"[{src_label} - ZVUK] {lang}{def_str}{ad_str} | {ch} {codec}" + (f" | {title}" if title else "")
    else:
        forced_str = " [FORCED]" if t.get('forced', 0) else ""
        return f"[{src_label} - TITULKY] {lang}{forced_str}{def_str} | {codec}" + (f" | {title}" if title else "")


class TrackForgeApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"🎬 {APP_NAME} {APP_VERSION} (Sync, Dávka, Forced PGS, ASS->SRT, Čistič Bordelu, AC3 Fallback & Integrita)")
        self.root.geometry("1200x970")
        self.root.minsize(1050, 840)

        self.cancel_flag = False
        self.current_proc = None
        self.last_radar_debug = None

        # --- Cesty k nástrojům, které se právě používají (sada TrackForge, nebo vlastní – viz tools_apply) ---
        self.ffmpeg_var = tk.StringVar()
        self.ffprobe_var = tk.StringVar()
        self.mkvmerge_var = tk.StringVar()
        self.mkvextract_var = tk.StringVar()
        self.mkvpropedit_var = tk.StringVar()
        # Vlastní nástroje uživatele (Nastavení, uložené v konfiguraci) a volba, co se má používat
        self.own_tool_vars = {name: tk.StringVar() for name in tfc_toolset.NAMES}
        self.tools_mode = tk.StringVar(value="set")       # set = sada TrackForge, own = vlastní cesty
        self.tools_auto = tk.BooleanVar(value=True)       # chybějící sadu stáhnout bez ptaní
        self.tools_root = tfc_toolset.default_root()
        self.tools_status = None                          # poslední stav sady (toolset.Status)
        self.tools_source = "own"                         # odkud jsou právě používané cesty (set / own)
        self.tools_installing = False
        self.tools_stop = False
        self.bdsup2sub_var = tk.StringVar(value=r"D:\BDSup2Sub.jar")
        self.temp_dir_var = tk.StringVar(value=os.path.join(tempfile.gettempdir(), "MKV_SUITE_TEMP"))

        # --- Společné Post-Processing a Default Flag volby ---
        self.default_flag_mode = tk.StringVar(value="Vypnout u všech stop (vše NE)")
        self.post_forced_pgs = tk.BooleanVar(value=False)
        self.post_ass_to_srt = tk.BooleanVar(value=False)
        self.post_dedup_subs = tk.BooleanVar(value=True)
        self.post_clean_empty = tk.BooleanVar(value=False)
        self.post_clean_junk = tk.BooleanVar(value=True)
        self.post_ac3_fallback = tk.BooleanVar(value=False)
        self.ac3_fallback_mode = tk.StringVar(value="640k (AC3)")
        self.post_verify_integrity = tk.BooleanVar(value=True)
        self.ass_remove_fonts = tk.BooleanVar(value=True)

        # --- Samostatné předvolby pro Záložku 6 (Čistič bordelu) ---
        self.junk_clear_title = tk.BooleanVar(value=True)
        self.junk_clear_tags = tk.BooleanVar(value=True)
        self.junk_clear_attachments = tk.BooleanVar(value=True)
        self.junk_clear_default_flags = tk.BooleanVar(value=True)

        # Moje zvyklosti pro výsledné MKV (pořadí stop, názvy, příznak Default)
        self.style_enabled = tk.BooleanVar(value=True)
        self.style_clear_default = tk.BooleanVar(value=True)
        self.style_order = tk.BooleanVar(value=True)
        self.style_order_langs = tk.StringVar(value="orig, cze, slo")
        self.style_names = tk.StringVar(value=STYLE_NAMES_OPTIONS[2])
        self.style_clear_title = tk.BooleanVar(value=True)

        # --- Dávkové předvolby ---
        self.batch_keep_g_aud = tk.BooleanVar(value=True)
        self.batch_keep_g_sub = tk.BooleanVar(value=True)
        self.batch_keep_g_chap = tk.BooleanVar(value=True)
        self.batch_bad_aud_langs = tk.StringVar(value="cze, slo")
        self.batch_bad_sub_langs = tk.StringVar(value="cze, slo")
        self.batch_auto_stretch = tk.BooleanVar(value=False)
        self.batch_auto_trim = tk.BooleanVar(value=True)
        # --- Motor analýzy: společný pro záložku 1 i dávku (dřív ho dávka brala potichu ze záložky 1) ---
        self.radar_points_var = tk.StringVar(value=RADAR_POINTS_OPTIONS[1])
        self.radar_mode_var = tk.StringVar(value=RADAR_MODE_OPTIONS[0])
        self.batch_split = 0  # výška seznamu dílů v dávce (poloha lišty), 0 = výchozí

        self.auto_detect_tools()
        self.load_config()
        self.tools_apply()
        for name, var in self.own_tool_vars.items():
            var.trace_add("write", lambda *_a, n=name: self.tools_own_changed(n))

        self.build_ui()
        self.root.after(300, self.tools_startup)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # =========================================================================
    # KONFIGURACE A NÁSTROJE
    # =========================================================================
    def auto_detect_tools(self):
        """Vlastní nástroje, dokud si je uživatel nenastaví: z PATH, MKVToolNix i z obvyklé složky."""
        default_mkv_dir = r"C:\Program Files\MKVToolNix"
        own = self.own_tool_vars
        for name in ("ffmpeg", "ffprobe", "mkvmerge"):
            own[name].set(shutil.which(name) or "")
        if not own["mkvmerge"].get() and os.path.exists(os.path.join(default_mkv_dir, "mkvmerge.exe")):
            own["mkvmerge"].set(os.path.join(default_mkv_dir, "mkvmerge.exe"))
        mkv_base = os.path.dirname(own["mkvmerge"].get()) if own["mkvmerge"].get() else default_mkv_dir
        for name in ("mkvextract", "mkvpropedit"):
            near = os.path.join(mkv_base, name + ".exe")
            own[name].set(shutil.which(name) or (near if os.path.exists(near) else ""))

    # --- Sada nástrojů TrackForge (trackforge_core.toolset): každá verze programu má svou přesně danou sadu ---
    def tools_active_vars(self):
        return {"ffmpeg": self.ffmpeg_var, "ffprobe": self.ffprobe_var, "mkvmerge": self.mkvmerge_var,
                "mkvextract": self.mkvextract_var, "mkvpropedit": self.mkvpropedit_var}

    def tools_apply(self):
        """Nastaví cesty, které se budou používat: sada TrackForge (i starší, když ta správná ještě není), jinak
        vlastní nástroje. Volá se jen mimo běžící úlohu – jedna úloha má celá proběhnout na stejných nástrojích."""
        try:
            self.tools_status = tfc_toolset.status(self.tools_root)
        except Exception as e:
            self.tools_status = None
            if hasattr(self, "console"):
                self.log(f"⚠️ Sadu nástrojů nejde přečíst: {e}")
        st = self.tools_status
        if self.tools_mode.get() == "set" and st is not None and st.usable:
            self.tools_source = "set"
            paths = st.tools.to_dict()
        else:
            self.tools_source = "own"
            paths = {n: v.get().strip() for n, v in self.own_tool_vars.items()}
        for name, var in self.tools_active_vars().items():
            var.set(paths[name])
        if hasattr(self, "lbl_tools"):
            self.lbl_tools.config(text=self.tools_text())

    def tools_own_changed(self, name):
        if self.tools_source == "own":
            self.tools_active_vars()[name].set(self.own_tool_vars[name].get().strip())

    def tools_text(self, versions=None):
        """Jedna věta o právě používaných nástrojích (do logu a do Nastavení)."""
        st = self.tools_status
        if self.tools_source == "set":
            v = f"{st.set} (FFmpeg {st.versions.get('ffmpeg')}, MKVToolNix {st.versions.get('mkvtoolnix')})"
            if st.state == "ready":
                return f"✅ Nástroje: sada {v} – ověřená, patří k této verzi TrackForge."
            return (f"⚠️ Nástroje: starší sada {v}. K této verzi patří {st.wanted}, výsledky se můžou nepatrně lišit.")
        missing = [n for n, v in self.own_tool_vars.items() if not (os.path.isfile(v.get().strip()) or shutil.which(v.get().strip() or n))]
        if missing:
            return f"❌ Nástroje: chybí {', '.join(missing)}. Stáhněte sadu TrackForge, nebo zadejte vlastní cesty v Nastavení."
        ver = f" (FFmpeg {versions.get('ffmpeg') or '?'}, MKVToolNix {versions.get('mkvmerge') or '?'})" if versions else ""
        why = "" if self.tools_mode.get() == "own" else " Sada TrackForge zatím není stažená."
        return f"⚠️ Nástroje: vaše vlastní{ver} – neověřené, výsledky se můžou nepatrně lišit.{why}"

    def tools_log_state(self):
        """Zapíše do logu, na čem se počítá. Verze vlastních nástrojů se zjišťují spuštěním, proto ve vlákně."""
        if self.tools_source == "set":
            self.log(self.tools_text())
            return
        cur = CoreTools(**{n: v.get() or n for n, v in self.tools_active_vars().items()})

        def _ask():
            vers = tfc_toolset.describe(cur)["versions"]

            def _show():
                text = self.tools_text(vers)
                self.lbl_tools.config(text=text)
                self.log(text)
            if self.tools_source == "own":
                self.root.after(0, _show)
        threading.Thread(target=_ask, name="tf-tools-version", daemon=True).start()

    def tools_startup(self):
        self.tools_log_state()
        if self.tools_mode.get() == "set" and self.tools_auto.get():
            self.tools_install()

    @staticmethod
    def tools_job_running():
        """Běží nějaká úloha? Každá běží ve vlastním vlákně; vlákna nástrojů se nepočítají."""
        return any(t is not threading.main_thread() and t.is_alive() and not t.name.startswith("tf-tools")
                   for t in threading.enumerate())

    def tools_switch_when_idle(self, told=False):
        """Přepnutí cest až po doběhnutí úlohy."""
        if self.tools_job_running():
            if not told:
                self.log("🧰 Na nové nástroje přepnu, až doběhne právě běžící úloha.")
            self.root.after(1000, lambda: self.tools_switch_when_idle(True))
            return
        self.tools_apply()
        self.tools_log_state()

    def tools_install(self, archive=None, asked=False):
        """Stáhne (nebo ze souboru načte) sadu této verze, ověří ji, zkusí spustit a přepne na ni. Při chybě zůstanou
        dosavadní nástroje. asked = uživatel si o to řekl tlačítkem (odpověď i když není co dělat)."""
        if self.tools_installing:
            return
        st = self.tools_status
        if st is not None and st.state == "ready":
            if asked:
                self.log(f"✅ Sada {st.set} už je stažená a v pořádku.")
            return
        if st is not None and st.state == "unsupported":
            if asked:
                self.log(f"⚠️ {tfc_texts.toolset_error('platform')}.")
            return
        self.tools_installing, self.tools_stop = True, False
        self.tools_show_progress("připravuji…")
        self.log("🧰 " + (f"Načítám sadu nástrojů ze souboru {os.path.basename(archive)}." if archive else
                         f"Stahuji sadu nástrojů {st.wanted if st else ''} (FFmpeg, MKVToolNix) z GitHubu. Zatím se používají "
                         "dosavadní nástroje, pracovat můžete dál."))
        last = [-1]

        def _progress(x):
            pct = int(x * 100)
            if pct != last[0]:
                last[0] = pct
                self.root.after(0, lambda: self.tools_show_progress(f"stahuji {pct} %"))

        def _worker():
            err = None
            try:
                tfc_toolset.install(self.tools_root, archive=archive, cancel=lambda: self.tools_stop, progress=_progress,
                                    on_step=lambda c: self.root.after(0, lambda: self.tools_show_progress(tfc_texts.toolset_step(c) + "…")))
            except tfc_toolset.ToolsetError as e:
                err = tfc_texts.toolset_error(e.code, e.detail)
            except CoreCancelled:
                err = "zrušeno"
            except Exception as e:
                err = f"{type(e).__name__}: {e}"

            def _done():
                self.tools_installing = False
                self.tools_show_progress(None)
                if err:
                    self.log(f"⚠️ Sada nástrojů: {err}. Zůstávají dosavadní nástroje, znovu to jde zkusit v záložce "
                             "Cesty a Nastavení.")
                else:
                    self.tools_switch_when_idle()
            self.root.after(0, _done)
        threading.Thread(target=_worker, name="tf-tools-install", daemon=True).start()

    def tools_show_progress(self, text):
        """Průběh stahování: řádek pod lištou (vidět v každé záložce) a tlačítka v Nastavení."""
        if text:
            self.lbl_tools_progress.config(text=f"🧰 Sada nástrojů: {text}")
            self.lbl_tools_progress.pack(anchor="w", before=self.console)
        else:
            self.lbl_tools_progress.pack_forget()
        self.btn_tools_get.config(state="disabled" if text else "normal")
        self.btn_tools_file.config(state="disabled" if text else "normal")
        self.btn_tools_stop.config(state="normal" if text else "disabled")

    def tools_mode_changed(self):
        self.save_config()
        self.tools_switch_when_idle()
        if self.tools_mode.get() == "set" and self.tools_auto.get():
            self.tools_install()

    def tools_from_file(self):
        p = filedialog.askopenfilename(title="Archiv sady nástrojů (tf-tools-…)", parent=self.root,
                                       filetypes=[("Sada nástrojů TrackForge", "*.zip *.xz"), ("Všechny soubory", "*.*")])
        if p:
            self.tools_install(archive=p, asked=True)

    def load_config(self):
        cfg_path = CONFIG_FILE if os.path.exists(CONFIG_FILE) else LEGACY_CONFIG_FILE
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for name, var in self.own_tool_vars.items():
                    if data.get(name) and os.path.exists(data[name]):
                        var.set(data[name])
                if data.get("tools_mode") in ("set", "own"):
                    self.tools_mode.set(data["tools_mode"])
                self.tools_auto.set(bool(data.get("tools_auto", True)))
                if data.get("bdsup2sub"): self.bdsup2sub_var.set(data["bdsup2sub"])
                if data.get("temp_dir"): self.temp_dir_var.set(data["temp_dir"])

                self.default_flag_mode.set(data.get("default_flag_mode", "Vypnout u všech stop (vše NE)"))
                self.post_forced_pgs.set(data.get("post_forced_pgs", False))
                self.post_ass_to_srt.set(data.get("post_ass_to_srt", False))
                self.post_dedup_subs.set(data.get("post_dedup_subs", True))
                self.post_clean_empty.set(data.get("post_clean_empty", False))
                self.post_clean_junk.set(data.get("post_clean_junk", True))
                self.post_ac3_fallback.set(data.get("post_ac3_fallback", False))
                self.ac3_fallback_mode.set(data.get("ac3_fallback_mode", "640k (AC3)"))
                self.post_verify_integrity.set(data.get("post_verify_integrity", True))
                self.ass_remove_fonts.set(data.get("ass_remove_fonts", True))

                self.junk_clear_title.set(data.get("junk_clear_title", True))
                self.junk_clear_tags.set(data.get("junk_clear_tags", True))
                self.junk_clear_attachments.set(data.get("junk_clear_attachments", True))
                self.junk_clear_default_flags.set(data.get("junk_clear_default_flags", True))

                self.batch_keep_g_aud.set(data.get("batch_keep_g_aud", True))
                self.batch_keep_g_sub.set(data.get("batch_keep_g_sub", True))
                self.batch_keep_g_chap.set(data.get("batch_keep_g_chap", True))
                self.batch_bad_aud_langs.set(data.get("batch_bad_aud_langs", "cze, slo"))
                self.batch_bad_sub_langs.set(data.get("batch_bad_sub_langs", "cze, slo"))
                self.batch_auto_stretch.set(data.get("batch_auto_stretch", False))
                self.batch_auto_trim.set(data.get("batch_auto_trim", True))
                self.style_enabled.set(data.get("style_enabled", True))
                self.style_clear_default.set(data.get("style_clear_default", True))
                self.style_order.set(data.get("style_order", True))
                self.style_order_langs.set(data.get("style_order_langs", "orig, cze, slo"))
                if data.get("style_names") in STYLE_NAMES_OPTIONS:
                    self.style_names.set(data["style_names"])
                self.style_clear_title.set(data.get("style_clear_title", True))
                if data.get("radar_points") in RADAR_POINTS_OPTIONS:
                    self.radar_points_var.set(data["radar_points"])
                if data.get("radar_mode") in RADAR_MODE_OPTIONS:
                    self.radar_mode_var.set(data["radar_mode"])
                self.batch_split = int(data.get("batch_split", 0) or 0)
            except Exception:
                pass

    def save_config(self, *args):
        data = {
            **{name: var.get().strip() for name, var in self.own_tool_vars.items()},
            "tools_mode": self.tools_mode.get(),
            "tools_auto": self.tools_auto.get(),
            "bdsup2sub": self.bdsup2sub_var.get().strip(),
            "temp_dir": self.temp_dir_var.get().strip(),
            "default_flag_mode": self.default_flag_mode.get(),
            "post_forced_pgs": self.post_forced_pgs.get(),
            "post_ass_to_srt": self.post_ass_to_srt.get(),
            "post_dedup_subs": self.post_dedup_subs.get(),
            "post_clean_empty": self.post_clean_empty.get(),
            "post_clean_junk": self.post_clean_junk.get(),
            "post_ac3_fallback": self.post_ac3_fallback.get(),
            "ac3_fallback_mode": self.ac3_fallback_mode.get(),
            "post_verify_integrity": self.post_verify_integrity.get(),
            "ass_remove_fonts": self.ass_remove_fonts.get(),
            "junk_clear_title": self.junk_clear_title.get(),
            "junk_clear_tags": self.junk_clear_tags.get(),
            "junk_clear_attachments": self.junk_clear_attachments.get(),
            "junk_clear_default_flags": self.junk_clear_default_flags.get(),
            "batch_keep_g_aud": self.batch_keep_g_aud.get(),
            "batch_keep_g_sub": self.batch_keep_g_sub.get(),
            "batch_keep_g_chap": self.batch_keep_g_chap.get(),
            "batch_bad_aud_langs": self.batch_bad_aud_langs.get(),
            "batch_bad_sub_langs": self.batch_bad_sub_langs.get(),
            "batch_auto_stretch": self.batch_auto_stretch.get(),
            "batch_auto_trim": self.batch_auto_trim.get(),
            "style_enabled": self.style_enabled.get(),
            "style_clear_default": self.style_clear_default.get(),
            "style_order": self.style_order.get(),
            "style_order_langs": self.style_order_langs.get(),
            "style_names": self.style_names.get(),
            "style_clear_title": self.style_clear_title.get(),
            "radar_points": self.radar_points_var.get(),
            "radar_mode": self.radar_mode_var.get(),
            "batch_split": int(getattr(self, "batch_split", 0) or 0)
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def on_close(self):
        self.save_config()
        self.tools_stop = True
        self.cancel_sync()
        self.root.destroy()

    def log(self, text):
        def _append():
            self.console.config(state=tk.NORMAL)
            self.console.insert(tk.END, text + "\n")
            self.console.see(tk.END)
            self.console.config(state=tk.DISABLED)
        self.root.after(0, _append)

    def run_cancellable(self, cmd):
        if self.cancel_flag:
            raise CancelException()
        self.current_proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW
        )
        while True:
            if self.cancel_flag:
                self.current_proc.kill()
                raise CancelException()
            try:
                out, err = self.current_proc.communicate(timeout=0.4)
                break
            except subprocess.TimeoutExpired:
                pass
        # MKVToolNix vrací 1 = varování (výsledek je v pořádku). FFmpeg a ostatní vrací 1 = CHYBA.
        exe_name = os.path.basename(str(cmd[0])).lower()
        ok_codes = (0, 1) if exe_name.startswith("mkv") else (0,)
        if self.current_proc.returncode not in ok_codes and not self.cancel_flag:
            error_msg = err.strip() if err.strip() else out.strip()
            raise Exception(f"Proces selhal s kódem {self.current_proc.returncode}:\n{error_msg[-500:]}")
        return out

    def cancel_sync(self):
        self.cancel_flag = True
        if self.current_proc:
            try:
                self.current_proc.kill()
            except Exception:
                pass
        self.btn_global_cancel.config(state="disabled")

    # =========================================================================
    # METADATA & MKV/FFPROBE ANALÝZA (DETEKCE [DEFAULT] A [AD-POPIS])
    # =========================================================================
    def get_mkvmerge_info(self, filepath):
        return tfc_probe.mkvmerge_info(self.core_ctx(), filepath)

    def estimate_audio_bitrates(self, filepath, idxs, duration, windows=4, length=30.0):
        """Odhad průměrného datového toku zvuků bez uvedeného toku (výpočet v jádře, mezipaměť v aplikaci)."""
        return tfc_probe.estimate_audio_bitrates(self.core_ctx(), filepath, idxs, duration,
                                                 cache=self.__dict__.setdefault("_br_cache", {}), windows=windows, length=length)

    def get_tracks(self, filepath):
        """Stopy souboru (jádro: ffprobe + mkvmerge -J) a k nim popisky pro seznamy."""
        try:
            res = tfc_probe.probe_tracks(self.core_ctx(), filepath, br_cache=self.__dict__.setdefault("_br_cache", {}))
        except CoreCancelled:
            raise CancelException()
        for a in res["audio"]:
            a["label"] = audio_track_label(a)
        for t in res["subs"]:
            t["label"] = subs_track_label(t)
        return res

    def get_duration(self, filepath):
        try:
            return tfc_probe.get_duration(self.core_ctx(), filepath)
        except CoreCancelled:
            raise CancelException()
        except Exception as e:
            # Dříve se tiše vracelo 300 s, což rozhodilo celé měření. Teď je to jasná chyba.
            raise RuntimeError(f"Nelze zjistit délku souboru '{os.path.basename(filepath)}' (ffprobe): {e}")

    def get_video_fps(self, filepath):
        return tfc_probe.get_video_fps(self.core_ctx(), filepath)

    # =========================================================================
    # SPOLEČNÝ PANEL POST-PROCESSINGU A PŘÍZNAKU DEFAULT
    # =========================================================================
    def create_postprocess_bar(self, parent_widget):
        f_pp = tk.LabelFrame(parent_widget, text="🔧 Nastavení příznaku Default a Automatický Post-Processing výsledného MKV", font=("Arial", 9, "bold"), padx=8, pady=4)
        f_pp.pack(fill="x", padx=12, pady=3)

        row_top = tk.Frame(f_pp)
        row_top.pack(fill="x", pady=1)

        tk.Label(row_top, text="Příznak Default ve výstupu:").pack(side="left", padx=(2, 4))
        cb_def = ttk.Combobox(row_top, textvariable=self.default_flag_mode, values=[
            "Vypnout u všech stop (vše NE)",
            "Ponechat původní ze zdroje",
            "Automaticky (1. zvuk ANO, titulky NE)"
        ], width=30, state="readonly")
        cb_def.pack(side="left", padx=(0, 10))
        cb_def.bind("<<ComboboxSelected>>", self.save_config)

        tk.Checkbutton(row_top, text="🔊 Generovat AC3/EAC3 fallback:", variable=self.post_ac3_fallback, command=self.save_config).pack(side="left", padx=2)
        cb_ac3 = ttk.Combobox(row_top, textvariable=self.ac3_fallback_mode, values=[
            "640k (AC3)",
            "480k (EAC3)",
            "448k (AC3)"
        ], width=12, state="readonly")
        cb_ac3.pack(side="left", padx=(0, 8))
        cb_ac3.bind("<<ComboboxSelected>>", self.save_config)

        tk.Checkbutton(row_top, text="🧼 Vyčistit metadata/přílohy", variable=self.post_clean_junk, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_top, text="✅ Kontrola integrity", variable=self.post_verify_integrity, command=self.save_config).pack(side="left", padx=4)

        row_bot = tk.Frame(f_pp)
        row_bot.pack(fill="x", pady=2)
        tk.Checkbutton(row_bot, text="🔎 Vyhledat a vytáhnout CZ Forced PGS (bez Javy)", variable=self.post_forced_pgs, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_bot, text="📝 Převést ASS/SSA titulky na čisté SRT", variable=self.post_ass_to_srt, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_bot, text="🛡️ Odstranit duplicitní titulky (podle obsahu)", variable=self.post_dedup_subs, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_bot, text="🧹 Vyčistit prázdné titulky", variable=self.post_clean_empty, command=self.save_config).pack(side="left", padx=4)
        return f_pp

    def resolve_default_flag(self, is_audio, src_idx, track_dict, default_a, default_s):
        mode = self.default_flag_mode.get()
        if "Vypnout" in mode:
            return "no"
        elif "Ponechat" in mode:
            return "yes" if track_dict.get('is_default', 0) else "no"
        else:
            if is_audio:
                return "yes" if (default_a and default_a[0] == src_idx and default_a[1]['idx'] == track_dict['idx']) else "no"
            else:
                return "no"

    # =========================================================================
    # TAGY MKV: převzetí ze zdroje, stav synchronizace, zápis
    # =========================================================================
    def find_mkvpropedit(self):
        p = self.mkvpropedit_var.get()
        if p and os.path.exists(p):
            return p
        cand = os.path.join(os.path.dirname(self.mkvmerge_var.get()), "mkvpropedit.exe")
        if os.path.exists(cand):
            self.mkvpropedit_var.set(cand)
            return cand
        return shutil.which("mkvpropedit")

    def mkv_read_tags(self, mkv_file):
        """Všechny tagy souboru; [] = žádné, None = nejde přečíst (pak se tagy nemění)."""
        return mkvtags_read(self.find_mkvextract(), mkv_file, CREATE_NO_WINDOW)

    @staticmethod
    def tags_plan_for_mux(src_tags, plan=None, bad_audio=(), bad_subs=(), status=None):
        """Plán globálních tagů výsledku: tagy KVALITNÍHO zdroje (horší soubor nikdy nic nepřidá) + nový stav
        synchronizace. Když do výsledku jde zvuk / titulky odjinud, dosavadní AUDIO_SYNC_* / SUB_SYNC_* neplatí:
        nahradí je nový stav, nebo zmizí, když stav nejde určit (dávka v optickém režimu bez kontrolního měření).
        status: 'verified' (potvrdilo kontrolní měření), 'manual' (rozhodl člověk), None (neověřeno)."""
        plan = plan or []
        ext_audio = any(e.get("external") and e["kind"] == "audio" for e in plan)
        ext_subs = any(e["kind"] == "subs" and (e.get("external") or (e.get("virtual") or {}).get("ext_path")) for e in plan)
        virt_bad = any(e.get("virtual") and e["src"] == 1 and not e["virtual"].get("ext_path") for e in plan)
        subs_bad = bool(bad_subs) or virt_bad
        return {
            "tags": src_tags,
            "AUDIO": {"changed": bool(bad_audio) or ext_audio,
                      "status": MKVTAGS_SYNC_MANUAL if ext_audio else (status if bad_audio else None)},
            "SUB": {"changed": subs_bad or ext_subs,
                    "status": MKVTAGS_SYNC_MANUAL if ext_subs else (status if subs_bad else None)},
        }

    def tags_final_global(self, tag_plan, filtered):
        """Výsledné globální tagy podle plánu; None = zdroj nejde přečíst (tagy se pak nemění)."""
        tags = (tag_plan or {}).get("tags")
        if tags is None:
            return None
        g = mkvtags_global(tags, MKVTAGS_KEEP_GLOBAL_PREFIXES if filtered else None)
        for kind in ("AUDIO", "SUB"):
            st = tag_plan.get(kind) or {}
            if st.get("changed"):
                prefix, vals = mkvtags_sync_values(kind, st.get("status"))
                g = mkvtags_set(g, prefix, vals)
        return g

    def write_global_tags(self, mkv_file, global_tags):
        """Nahradí globální tagy (jen hlavička, bez remuxu)."""
        pe = self.find_mkvpropedit()
        if not pe:
            self.log("   ⚠️ mkvpropedit nenalezen – globální tagy nezapsány.")
            return False
        ok = mkvtags_write_global(pe, mkv_file, global_tags, CREATE_NO_WINDOW)
        if not ok:
            self.log("   ⚠️ Globální tagy se nepodařilo zapsat (mkvpropedit).")
        return ok

    def run_postprocessing_pipeline(self, mkv_file, expected_dur=None, plan_locked=False, tag_plan=None):
        if not os.path.exists(mkv_file):
            return
        if self.post_ac3_fallback.get():
            self.generate_ac3_fallback_in_mkv(mkv_file)
        if self.post_forced_pgs.get():
            self.process_forced_pgs_on_single_file(mkv_file)
        if self.post_ass_to_srt.get():
            self.convert_ass_to_srt_in_mkv(mkv_file, remove_fonts=self.ass_remove_fonts.get())
        if self.post_clean_empty.get():
            self.clean_single_mkv_subtitles(mkv_file)
        if self.post_dedup_subs.get():
            self.deduplicate_subtitles_in_mkv(mkv_file)
        final_global = self.tags_final_global(tag_plan, self.post_clean_junk.get()) if tag_plan else None
        if tag_plan and final_global is None:
            self.log("   ⚠️ Tagy zdrojového souboru nejde přečíst (mkvextract) – tagy výsledku se nemění.")
        if self.post_clean_junk.get():
            self.clean_junk_in_mkv(
                mkv_file,
                clear_title=True,
                clear_tags=True,
                clear_attachments=True,
                clear_default_flags=("Vypnout" in self.default_flag_mode.get()) and not plan_locked,
                global_tags=final_global
            )
        elif final_global is not None:
            # Čistič vypnutý: tagy kvalitního zdroje beze změny + stav synchronizace, nic z horšího souboru
            self.write_global_tags(mkv_file, final_global)
        if final_global is not None:
            self.log(f"   🏷️ Globální tagy výsledku: {mkvtags_describe(final_global)}")
        if self.style_enabled.get():
            self.apply_house_style(mkv_file, order=not plan_locked, names=not plan_locked, defaults=not plan_locked)
        if self.post_verify_integrity.get():
            self.verify_mkv_integrity(mkv_file, expected_dur=expected_dur)

    # =========================================================================
    # BLESKOVÝ ČISTIČ BORDELU (METADATA, TAGY, PŘÍLOHY, DEFAULT) + INTEGRITA
    # =========================================================================
    def remux_without_tracks(self, mkv_file, drop_video_ids=None, drop_sub_ids=None, tag="remux"):
        """Bezztrátově odstraní vybrané stopy přes mkvmerge (zachová přílohy, kapitoly, příznaky).
        Nahrazuje dřívější remux přes FFmpeg, který z obrázkových příloh dělal video stopy V_MJPEG."""
        drop_video_ids = sorted(set(drop_video_ids or []))
        drop_sub_ids = sorted(set(drop_sub_ids or []))
        if not drop_video_ids and not drop_sub_ids:
            return False
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_{tag}_tmp_{uuid.uuid4().hex[:6]}.mkv")
        cmd = [self.mkvmerge_var.get(), "-o", local_temp_mkv]
        if drop_video_ids:
            cmd.extend(["--video-tracks", "!" + ",".join(str(i) for i in drop_video_ids)])
        if drop_sub_ids:
            cmd.extend(["--subtitle-tracks", "!" + ",".join(str(i) for i in drop_sub_ids)])
        cmd.append(mkv_file)
        try:
            self.run_cancellable(cmd)
            if os.path.exists(local_temp_mkv) and os.path.getsize(local_temp_mkv) > 10240:
                safe_replace_file(local_temp_mkv, mkv_file)
                return True
            self.log("   ⚠️ mkvmerge nevytvořil výstupní soubor, původní soubor ponechán beze změny.")
            return False
        finally:
            if os.path.exists(local_temp_mkv):
                try: os.remove(local_temp_mkv)
                except Exception: pass

    def ffprobe_sub_index_to_mkv_id(self, mkv_file):
        """Převod indexu titulkové stopy z ffprobe na ID stopy v mkvmerge (podle pořadí v rámci titulků)."""
        res = subprocess.run([self.ffprobe_var.get(), '-v', 'quiet', '-print_format', 'json', '-show_streams', mkv_file],
                             capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        try:
            streams = json.loads(res.stdout).get('streams', [])
        except Exception:
            streams = []
        ff_subs = [s['index'] for s in streams if s.get('codec_type') == 'subtitle']
        mkv_subs = [t['id'] for t in self.get_mkvmerge_info(mkv_file).get('tracks', []) if t.get('type') == 'subtitles']
        if len(ff_subs) != len(mkv_subs):
            return None
        return dict(zip(ff_subs, mkv_subs))

    def remove_picture_tracks_in_mkv(self, mkv_file, mkv_info=None):
        """Odstraní obrázkové video stopy (cover art jako V_MJPEG/PNG), pokud v souboru zůstane skutečné video."""
        mkv_info = mkv_info or self.get_mkvmerge_info(mkv_file)
        videos = [t for t in mkv_info.get("tracks", []) if t.get("type") == "video"]
        pics = [t for t in videos if is_picture_video_track(t)]
        if not pics:
            return False
        if len(pics) == len(videos):
            self.log("   ⚠️ Soubor obsahuje jen obrázkovou video stopu, nechávám ji být.")
            return False
        desc = ", ".join(f"ID {t['id']} ({t.get('properties', {}).get('codec_id', t.get('codec', '?'))})" for t in pics)
        self.log(f"   🖼️ Nalezena obrázková video stopa (cover art): {desc} -> odstraňuji přes mkvmerge...")
        if self.remux_without_tracks(mkv_file, drop_video_ids=[t['id'] for t in pics], tag="nopic"):
            self.log(f"   ✨ Odstraněno {len(pics)} obrázkových video stop.")
            return True
        return False

    def house_style_sort(self, tracks):
        """Seřadí zvukové stopy podle zvyklostí: originál → jazyky z nastavení → ostatní; uvnitř jazyka
        komentáře a AD na konec, jinak bezztrátové a pak podle datového toku. Při shodě rozhoduje pořadí v seznamu."""
        if not tracks:
            return []
        wanted = [normalize_lang(x.strip()) if x.strip().lower() != "orig" else "orig"
                  for x in self.style_order_langs.get().split(",") if x.strip()]
        listed = {w for w in wanted if w != "orig"}
        orig = next((a["lang_raw"] for a in tracks if a["lang_raw"] not in listed and a["lang_raw"] != "und"), tracks[0]["lang_raw"])
        rank_of = {}
        for i, w in enumerate(wanted):
            rank_of.setdefault(orig if w == "orig" else w, i)

        first_seen = {}
        for a in tracks:
            first_seen.setdefault(a["lang_raw"], len(first_seen))

        def key(p):
            pos, a = p
            group = rank_of.get(a["lang_raw"], len(wanted) + first_seen[a["lang_raw"]])
            extra = 1 if (a.get("is_ad") or a.get("is_comm") or roles_label_role(
                {"title": a.get("title_raw", "")})) else 0
            lossless = 1 if self.is_lossless_or_hd_audio(a) and int(a.get("bit_rate", 0) or 0) == 0 else 0
            return (group, extra, -lossless, -int(a.get("bit_rate", 0) or 0), -int(a.get("channels", 0) or 0), pos)

        return [a for _, a in sorted(enumerate(tracks), key=key)]

    def house_style_audio_order(self, mkv_file):
        """Vrátí mkvmerge ID zvukových stop v pořadí podle zvyklostí (nebo None, když není co měnit)."""
        tracks = self.get_tracks(mkv_file).get("audio", [])
        if len(tracks) < 2:
            return None
        new = [a["mkv_id"] for a in self.house_style_sort(tracks)]
        return None if new == [a["mkv_id"] for a in tracks] else new

    def apply_house_style(self, mkv_file, order=True, names=True, defaults=True):
        """Moje zvyklosti: pořadí zvuku (originál, čeština, … podle datového toku), názvy stop, Default vypnutý.
        Po muxu podle náhledu výsledného MKV se pořadí, názvy a Default nemění (order/names/defaults=False)."""
        self.log(f"\n🎨 Zvyklosti: {os.path.basename(mkv_file)}" + ("" if order else " (pořadí, názvy a příznaky podle náhledu)"))
        if order and self.style_order.get():
            order = self.house_style_audio_order(mkv_file)
            if order:
                info = self.get_mkvmerge_info(mkv_file)
                aud_iter = iter(order)
                full = [f"0:{next(aud_iter)}" if tr["type"] == "audio" else f"0:{tr['id']}" for tr in info.get("tracks", [])]
                tmp = os.path.join(os.path.dirname(os.path.abspath(mkv_file)), f"_style_tmp_{uuid.uuid4().hex[:6]}.mkv")
                try:
                    self.run_cancellable([self.mkvmerge_var.get(), "-o", tmp, "--track-order", ",".join(full), mkv_file])
                    if os.path.exists(tmp) and os.path.getsize(tmp) > 10240:
                        safe_replace_file(tmp, mkv_file)
                        self.log("   -> Zvukové stopy přeřazeny (originál → čeština → …, uvnitř podle datového toku).")
                finally:
                    if os.path.exists(tmp):
                        try:
                            os.remove(tmp)
                        except Exception:
                            pass
            else:
                self.log("   -> Pořadí zvukových stop už odpovídá.")

        info = self.get_mkvmerge_info(mkv_file)
        if not info:
            self.log("   ❌ Nelze načíst hlavičku MKV.")
            return
        names_mode = self.style_names.get()
        counts = {}
        for tr in info.get("tracks", []):
            if tr["type"] in ("audio", "subtitles"):
                k = (tr["type"], normalize_lang(tr.get("properties", {}).get("language", "und")))
                counts[k] = counts.get(k, 0) + 1
        args, n_names, n_def = [], 0, 0
        if self.style_clear_title.get() and info.get("container", {}).get("properties", {}).get("title"):
            args += ["--edit", "info", "--delete", "title"]
        for tr in info.get("tracks", []):
            if tr["type"] not in ("audio", "subtitles"):
                continue
            props = tr.get("properties", {})
            num = props.get("number")
            if num is None:
                continue
            edits = []
            if defaults and self.style_clear_default.get() and props.get("default_track"):
                edits += ["--set", "flag-default=0"]
                n_def += 1
            lang = normalize_lang(props.get("language", "und"))
            # Režim 3: název zůstane jen tam, kde má stejný jazyk víc stop A název je něčím rozlišuje
            # (jména dabérů, „TV Nova“, „Commentary“). Čistě technické názvy („English 5.1“) se mažou.
            drop_name = names and (names_mode == STYLE_NAMES_OPTIONS[1] or (
                names_mode == STYLE_NAMES_OPTIONS[2] and (counts.get((tr["type"], lang), 0) < 2 or is_technical_name(props.get("track_name", "")))))
            # Komentář / popis pro nevidomé si název nechá, jinak by nebyl k poznání
            special = props.get("flag_commentary") or props.get("flag_visual_impaired") or \
                roles_label_role({"title": props.get("track_name", "")}) is not None
            if drop_name and props.get("track_name") and not special:
                edits += ["--delete", "name"]
                n_names += 1
            if edits:
                args += ["--edit", f"track:@{num}"] + edits
        if args:
            self.run_cancellable([self.mkvpropedit_var.get(), mkv_file] + args)
        self.log(f"   -> Smazáno názvů stop: {n_names}, vypnuto Default: {n_def}.")

    def clean_junk_in_mkv(self, mkv_file, clear_title=True, clear_tags=True, clear_attachments=True, clear_default_flags=False,
                          global_tags=None):
        """Úklid hlavičky. Tagy: globální zůstanou jen ENCODING_* / AUDIO_SYNC_* / SUB_SYNC_* (global_tags = přesná
        sada převzatá ze zdroje při muxu), u stop zůstanou statistiky; vše ostatní se vyhodí."""
        self.log(f"\n🧼 Čistič metadat a příloh kontroluje: {os.path.basename(mkv_file)}")
        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            self.log("   ❌ Nelze načíst hlavičku MKV.")
            return

        # Obrázkové video stopy (cover art) mkvpropedit odstranit neumí, musí se remuxovat.
        # Remux mění čísla stop, proto se hlavička po něm načítá znovu.
        if clear_attachments and self.remove_picture_tracks_in_mkv(mkv_file, mkv_info):
            mkv_info = self.get_mkvmerge_info(mkv_file)
            if not mkv_info:
                self.log("   ❌ Nelze načíst hlavičku MKV po odstranění obrázkové stopy.")
                return

        propedit = self.mkvpropedit_var.get()
        if not propedit or not os.path.exists(propedit):
            cand = os.path.join(os.path.dirname(self.mkvmerge_var.get()), "mkvpropedit.exe")
            if os.path.exists(cand):
                propedit = cand
                self.mkvpropedit_var.set(cand)

        tracks = mkv_info.get("tracks", [])
        attachments = mkv_info.get("attachments", [])
        has_ass_subs = any(
            t.get("type") == "subtitles" and any(x in (t.get("codec", "") + " " + t.get("properties", {}).get("codec_id", "")).upper() for x in ["ASS", "SSA"])
            for t in tracks
        )

        tag_tmp = None
        if propedit and os.path.exists(propedit):
            args = [propedit, os.path.abspath(mkv_file)]
            changes_desc = []

            if clear_title:
                container_title = mkv_info.get("container", {}).get("properties", {}).get("title", "")
                if container_title:
                    args.extend(["--edit", "info", "--delete", "title"])
                    changes_desc.append(f"smazán Title ('{container_title}')")

            if clear_tags:
                tags_now = self.mkv_read_tags(mkv_file)
                if tags_now is None:
                    self.log("   ⚠️ Tagy nejde přečíst (chybí mkvextract) – ponechány beze změny.")
                else:
                    keep_global = global_tags if global_tags is not None else mkvtags_global(tags_now)
                    if mkvtags_needs_cleaning(tags_now, keep_global):
                        tag_tmp = tempfile.mkdtemp(prefix="tf_tagw_")
                        nums = {str(t.get("properties", {}).get("uid")): t.get("properties", {}).get("number") for t in tracks}
                        args.extend(mkvtags_write_args(tag_tmp, keep_global, mkvtags_track_stats(tags_now), nums, clear_all=True))
                        n_junk = len(mkvtags_flat(mkvtags_global(tags_now, None))) - len(mkvtags_flat(mkvtags_global(tags_now)))
                        changes_desc.append(f"tagy vyčištěny (vyhozeno globálních: {max(0, n_junk)}, ponecháno: "
                                            f"{mkvtags_describe(keep_global)}, statistiky stop zachovány)")

            if clear_attachments and attachments:
                removed_att = 0
                kept_fonts = 0
                for att in attachments:
                    att_id = att.get("id")
                    att_name = att.get("file_name", "").lower()
                    att_mime = att.get("content_type", "").lower()
                    is_font = any(att_name.endswith(ext) for ext in [".ttf", ".otf", ".ttc", ".woff"]) or "font" in att_mime
                    if is_font and has_ass_subs:
                        kept_fonts += 1
                        continue
                    if att_id is not None:
                        args.extend(["--delete-attachment", str(att_id)])
                        removed_att += 1
                if removed_att > 0:
                    changes_desc.append(f"odstraněno {removed_att} příloh" + (f" (ponecháno {kept_fonts} fontů pro ASS)" if kept_fonts else ""))

            if clear_default_flags:
                def_cleared = 0
                for t in tracks:
                    if t.get("type") in ["audio", "subtitles"]:
                        if t.get("properties", {}).get("default_track") is True:
                            track_no = t.get("properties", {}).get("number")
                            if track_no is not None:
                                # '@' = číslo stopy. Dříve '=' (to je UID), mkvpropedit pak skončil chybou
                                # a neprovedl NIC z čištění (ani titulek, tagy, přílohy).
                                args.extend(["--edit", f"track:@{track_no}", "--set", "flag-default=0"])
                                def_cleared += 1
                if def_cleared > 0:
                    changes_desc.append(f"vypnut Default u {def_cleared} stop")

            if len(args) > 2:
                proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="ignore",
                                      creationflags=CREATE_NO_WINDOW, cwd=tag_tmp)
                if tag_tmp:
                    shutil.rmtree(tag_tmp, ignore_errors=True)
                if proc.returncode in (0, 1):
                    info_txt = ", ".join(changes_desc) if changes_desc else "vyčištěny tagy/hlavička"
                    self.log(f"   ✨ In-Place vyčištěno (mkvpropedit): {info_txt}.")
                else:
                    self.log(f"   ⚠️ Varování mkvpropedit: {(proc.stderr or proc.stdout).strip()[-200:]}")
            else:
                self.log("   ✅ Hlavička i přílohy jsou již čisté.")
        else:
            self.log("   ⚠️ mkvpropedit.exe nebyl nalezen – zkontrolujte záložku 10.")

    def verify_mkv_integrity(self, mkv_file, expected_dur=None):
        self.log(f"\n✅ Kontrola integrity (Stream Contract Verifier): {os.path.basename(mkv_file)}")
        if not os.path.exists(mkv_file) or os.path.getsize(mkv_file) < 10240:
            self.log("   ❌ KRITICKÁ CHYBA INTEGRITY: Výstupní soubor neexistuje nebo je prázdný!")
            return False

        tracks = self.get_tracks(mkv_file)
        try:
            dur_out = self.get_duration(mkv_file)
        except RuntimeError as e:
            self.log(f"   ❌ CHYBA INTEGRITY: {e}")
            return False
        v_ids = tracks.get("mkv_v", [])
        a_list = tracks.get("audio", [])
        s_list = tracks.get("subs", [])

        pic_tracks = [t for t in self.get_mkvmerge_info(mkv_file).get("tracks", []) if is_picture_video_track(t)]
        if pic_tracks:
            self.log(f"   ⚠️ VAROVÁNÍ INTEGRITY: Soubor obsahuje {len(pic_tracks)} obrázkovou video stopu (cover art). Odstraní ji Čistič bordelu.")

        if not v_ids:
            self.log("   ❌ CHYBA INTEGRITY: Výstupní soubor neobsahuje žádnou video stopu!")
            return False
        if not a_list:
            self.log("   ❌ CHYBA INTEGRITY: Výstupní soubor neobsahuje žádnou zvukovou stopu!")
            return False

        if expected_dur and expected_dur > 10:
            diff_dur = abs(dur_out - expected_dur)
            if diff_dur > 2.5:
                self.log(f"   ⚠️ VAROVÁNÍ INTEGRITY: Délka výstupu ({dur_out:.1f}s) se liší od zdroje ({expected_dur:.1f}s) o {diff_dur:.1f}s!")
            else:
                self.log(f"   ✨ Integrita OK: Video v pořádku, délka sedí ({dur_out:.1f}s, odchylka {diff_dur:.2f}s), Zvuků: {len(a_list)}, Titulků: {len(s_list)}.")
        else:
            self.log(f"   ✨ Integrita OK: Video v pořádku ({dur_out:.1f}s), Zvuků: {len(a_list)}, Titulků: {len(s_list)}.")
        return True

    # =========================================================================
    # GENERÁTOR AC3 / EAC3 FALLBACK STOPY Z BEZZTRÁTOVÉHO AUDIA (640k / 480k / 448k)
    # =========================================================================
    def is_lossless_or_hd_audio(self, track_dict, mkv_codec_id=""):
        c = (track_dict.get('codec', '') + " " + mkv_codec_id + " " + track_dict.get('title_raw', '')).lower()
        # Dříve stačil podřetězec 'ma' kdekoli v názvu stopy (např. 'Prima', 'Kinema') -> falešně bezztrátové
        if any(x in c for x in ['truehd', 'mlp', 'flac', 'pcm', 'dtshd', 'dts-hd']) or re.search(r'\bdts[\s\-:]*(hd)?[\s\-:]*ma\b', c):
            return True
        if 'dts' in c:
            # ffprobe dává DTS i DTS-HD jako 'dts' a ID kodeku v MKV je u obou A_DTS. Bez datového toku = DTS-HD (jako dřív);
            # s tokem z tagu BPS (statistiky mkvmerge) dřív DTS-HD MA vypadalo jako ztrátové DTS a fallback se nevytvořil.
            # Samotné jádro DTS má nejvýš 1509 kb/s.
            br = int(track_dict.get('bit_rate', 0) or 0)
            if br == 0 or br > tfc_roles.DTS_CORE_MAX_BPS:
                return True
        return False

    def ac3_fallback_candidates(self, aud_tracks, mkv_info):
        """Bezztrátové stopy, ke kterým vznikne AC3/EAC3 fallback: nejvýš jedna na jazyk a jen když jazyk nemá vlastní
        AC3/EAC3. Komentáře, zvukový popis (AD) a izolovaná hudba se nepočítají ani jako zdroj, ani jako „jazyk už AC3 má“
        (dřív anglický komentář v AC3 zablokoval fallback k anglickému DTS-HD)."""
        def extra(a):
            return a.get('is_ad', 0) or a.get('is_comm', 0) or roles_label_role({"title": a.get('title_raw', '')})

        langs_with_ac3 = set()
        for a in aud_tracks:
            if a.get('codec', '').lower() in ['ac3', 'eac3'] and not extra(a):
                langs_with_ac3.add(a['lang_raw'])

        # ID kodeku je u DTS i DTS-HD stejné (A_DTS); rozliší je až název kodeku od mkvmerge („DTS-HD Master Audio“)
        mkv_track_codecs = {t['id']: (t.get('properties', {}).get('codec_id', '') + " " + t.get('codec', '')).strip()
                            for t in (mkv_info or {}).get('tracks', [])}

        candidates = []
        for a in aud_tracks:
            if a['lang_raw'] in langs_with_ac3 or extra(a):
                continue
            if self.is_lossless_or_hd_audio(a, mkv_track_codecs.get(a['mkv_id'], '')):
                candidates.append(a)
                langs_with_ac3.add(a['lang_raw'])
        return candidates

    def generate_ac3_fallback_in_mkv(self, mkv_file):
        mode_str = self.ac3_fallback_mode.get()
        if "480" in mode_str:
            target_codec = "eac3"
            target_bitrate = "480k"
            title_suffix = "Compatibility DD+ 480kbps"
        elif "448" in mode_str:
            target_codec = "ac3"
            target_bitrate = "448k"
            title_suffix = "Compatibility DD 448kbps"
        else:
            target_codec = "ac3"
            target_bitrate = "640k"
            title_suffix = "Compatibility DD 640kbps"

        self.log(f"\n🔊 Kontrola bezztrátového audia pro generování {target_codec.upper()} ({target_bitrate}) fallbacku: {os.path.basename(mkv_file)}")
        mkv_info = self.get_mkvmerge_info(mkv_file)
        tracks_info = self.get_tracks(mkv_file)
        aud_tracks = tracks_info.get('audio', [])
        if not aud_tracks or not mkv_info:
            return

        candidates = self.ac3_fallback_candidates(aud_tracks, mkv_info)
        if not candidates:
            self.log("   -> Žádná bezztrátová stopa bez existujícího AC3/EAC3 ekvivalentu nebyla nalezena. Přeskakuji.")
            return

        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_ac3fb_tmp_{uuid.uuid4().hex[:6]}.mkv")
        try:
            generated_map = {}
            for a in candidates:
                if self.cancel_flag:
                    raise CancelException()
                out_ext = ".eac3" if target_codec == "eac3" else ".ac3"
                out_audio = os.path.join(temp_dir, f"fallback_{a['mkv_id']}{out_ext}")
                out_ch = min(6, int(a.get('channels', 6)))
                br_use = "256k" if out_ch <= 2 else target_bitrate
                self.log(f"   -> Generuji {target_codec.upper()} ({br_use}, {out_ch}ch) ze stopy [{a['idx']}] ({a['lang_raw'].upper()} {a['codec']})...")
                cmd_ff = [
                    self.ffmpeg_var.get(), "-y", "-v", "warning",
                    "-i", mkv_file, "-map", f"0:{a['idx']}",
                    "-c:a", target_codec, "-ac", str(out_ch), "-b:a", br_use,
                    out_audio
                ]
                self.run_cancellable(cmd_ff)
                if os.path.exists(out_audio):
                    generated_map[a['mkv_id']] = (out_audio, a)

            if not generated_map:
                return

            cmd = [self.mkvmerge_var.get(), "-o", local_temp_mkv]

            if "Vypnout" in self.default_flag_mode.get():
                for t in mkv_info.get("tracks", []):
                    cmd.extend(["--default-track", f"{t['id']}:no"])

            cmd.append(mkv_file)

            inp_map = {}
            curr_inp = 1
            for mkv_id, (aud_path, a_info) in generated_map.items():
                cmd.extend([
                    "--language", f"0:{a_info['lang_raw']}",
                    "--default-track", "0:no",
                    "--track-name", f"0:{title_suffix}",
                    aud_path
                ])
                inp_map[mkv_id] = curr_inp
                curr_inp += 1

            track_order = []
            for t in mkv_info.get("tracks", []):
                tid = t["id"]
                track_order.append(f"0:{tid}")
                if tid in inp_map:
                    track_order.append(f"{inp_map[tid]}:0")

            if track_order:
                cmd.extend(["--track-order", ",".join(track_order)])

            self.log("   -> Muxuji novou kompatibilní stopu do MKV...")
            self.run_cancellable(cmd)
            if os.path.exists(local_temp_mkv):
                safe_replace_file(local_temp_mkv, mkv_file)
                self.log(f"   ✅ HOTOVO: Vložena záložní {target_codec.upper()} ({target_bitrate}) stopa!")
        finally:
            if os.path.exists(local_temp_mkv):
                try: os.remove(local_temp_mkv)
                except Exception: pass
            shutil.rmtree(temp_dir, ignore_errors=True)

    # =========================================================================
    # STAVBA GRAFICKÉHO ROZHRANÍ (10 ZÁLOŽEK)
    # =========================================================================
    def build_ui(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=5)

        self.tab_single = ttk.Frame(self.notebook)
        self.tab_batch = ttk.Frame(self.notebook)
        self.tab_manual = ttk.Frame(self.notebook)
        self.tab_forced = ttk.Frame(self.notebook)
        self.tab_ass2srt = ttk.Frame(self.notebook)
        self.tab_junk = ttk.Frame(self.notebook)
        self.tab_roles = ttk.Frame(self.notebook)
        self.tab_fallback = ttk.Frame(self.notebook)
        self.tab_dts = ttk.Frame(self.notebook)
        self.tab_cleaner = ttk.Frame(self.notebook)
        self.tab_settings = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_single, text=" 🎬 1. Synchronizace 1:1 ")
        self.notebook.add(self.tab_batch, text=" 📦 2. Dávka Seriálů ")
        self.notebook.add(self.tab_manual, text=" 🛠️ 3. Manuální Chirurg ")
        self.notebook.add(self.tab_forced, text=" 🔎 4. Auto Forced PGS ")
        self.notebook.add(self.tab_ass2srt, text=" 📝 5. ASS na SRT & Deduplikace ")
        self.notebook.add(self.tab_junk, text=" 🧼 6. Čistič Bordelu, AC3 Fallback & Integrita ")
        self.notebook.add(self.tab_roles, text=" 🎙️ 7. Komentáře a AD ")
        self.notebook.add(self.tab_fallback, text=" 🔊 8. Fallback stopy ")
        self.notebook.add(self.tab_dts, text=" 💾 9. Jádra DTS ")
        self.notebook.add(self.tab_cleaner, text=" 🧹 10. Čistič Prázdných Titulků ")
        self.notebook.add(self.tab_settings, text=" ⚙️ 11. Cesty a Nastavení ")

        self.build_tab_single()
        self.build_tab_batch()
        self.build_tab_manual()
        self.build_tab_forced()
        self.build_tab_ass2srt()
        self.build_tab_junk()
        self.build_tab_roles()
        self.build_tab_fallback()
        self.build_tab_dts()
        self.build_tab_cleaner()
        self.build_tab_settings()

        bottom_frame = tk.Frame(self.root)
        bottom_frame.pack(fill="both", expand=False, padx=10, pady=4)

        ctrl_bar = tk.Frame(bottom_frame)
        ctrl_bar.pack(fill="x", pady=2)

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(ctrl_bar, variable=self.progress_var, maximum=100)
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.btn_global_cancel = tk.Button(ctrl_bar, text="🛑 STORNO PROBÍHAJÍCÍ OPERACE", command=self.cancel_sync, bg="#d9534f", fg="white", font=("Arial", 9, "bold"), state="disabled")
        self.btn_global_cancel.pack(side="right")

        tk.Button(ctrl_bar, text="📈 Zobrazit graf posledního skenu", command=self.show_radar_graph, bg="#e6ccff", font=("Arial", 8, "bold")).pack(side="right", padx=5)
        tk.Button(ctrl_bar, text="🗑️ Vyčistit log", command=self.clear_log, font=("Arial", 8)).pack(side="right", padx=5)

        self.lbl_tools_progress = tk.Label(bottom_frame, fg="#1f5f8b", font=("Arial", 9))
        self.console = ScrolledText(bottom_frame, height=10, bg="#121212", fg="#00ff66", font=("Consolas", 9), state=tk.DISABLED)
        self.console.pack(fill="both", expand=True, pady=2)

        self.log(f"✅ {APP_NAME} {APP_VERSION} připraven.")
        if CORE_VERSION != APP_VERSION:
            self.log(f"⚠️ Společné jádro trackforge_core má verzi {CORE_VERSION}, program {APP_VERSION} – aktualizujte celé repo.")

    def clear_log(self):
        self.console.config(state=tk.NORMAL)
        self.console.delete(1.0, tk.END)
        self.console.config(state=tk.DISABLED)

    def show_radar_graph(self):
        if not self.last_radar_debug:
            messagebox.showinfo("Graf skenu", "Zatím neproběhl žádný sken radaru.", parent=self.root)
            return

        dbg = self.last_radar_debug
        win = tk.Toplevel(self.root)
        win.title(f"📈 Graf akustického radaru: {dbg['title']}")
        win.geometry("760x480")

        tk.Label(
            win,
            text=f"Soubor: {dbg['title']}   |   Detekované tempo: {dbg['tempo']:.6f}   |   Počáteční posun: {dbg['delay_sec']:.3f} s ({int(dbg['delay_sec']*1000)} ms)",
            font=("Arial", 10, "bold"), pady=8
        ).pack()

        canvas = tk.Canvas(win, bg="#181818", width=720, height=360, highlightthickness=1, highlightbackground="#444")
        canvas.pack(padx=15, pady=5, fill="both", expand=True)

        all_pts = dbg['all_results']
        valid_pts = set(dbg['valid_results'])
        dur = dbg['dur']
        if not all_pts:
            return

        offsets = [o for _, o in all_pts]
        min_o, max_o = min(offsets), max(offsets)
        span_o = max(1.0, max_o - min_o)
        min_y, max_y = min_o - span_o * 0.15, max_o + span_o * 0.15
        pad_l, pad_r, pad_t, pad_b = 65, 30, 25, 40
        w_c, h_c = 720 - pad_l - pad_r, 360 - pad_t - pad_b

        def to_xy(p_val, o_val):
            x = pad_l + (p_val * w_c)
            y = pad_t + h_c - ((o_val - min_y) / (max_y - min_y)) * h_c
            return x, y

        for i in range(5):
            frac = i / 4.0
            y_val = min_y + frac * (max_y - min_y)
            _, y_px = to_xy(0, y_val)
            canvas.create_line(pad_l, y_px, pad_l + w_c, y_px, fill="#2e2e2e")
            canvas.create_text(pad_l - 8, y_px, text=f"{y_val:.1f}s", fill="#aaaaaa", anchor="e", font=("Consolas", 8))

        for pct in [0.1, 0.3, 0.5, 0.7, 0.9]:
            x_px, _ = to_xy(pct, min_y)
            canvas.create_line(x_px, pad_t, x_px, pad_t + h_c, fill="#2e2e2e")
            canvas.create_text(x_px, pad_t + h_c + 15, text=f"{int(pct*100)}% ({int(dur*pct//60)}m)", fill="#aaaaaa", font=("Consolas", 8))

        tempo = dbg['tempo']
        delay_sec = dbg['delay_sec']
        w_half = dbg.get('win_sec', 300.0) / 2.0
        t1, t2 = dur * 0.08 + w_half, dur * 0.92 + w_half
        o1 = t1 * (1.0 - tempo) + delay_sec * tempo
        o2 = t2 * (1.0 - tempo) + delay_sec * tempo
        x1, y1 = to_xy(0.08, o1)
        x2, y2 = to_xy(0.92, o2)
        canvas.create_line(x1, y1, x2, y2, fill="#00ccff", width=2, dash=(6, 3))

        for idx_pt, (p, o) in enumerate(all_pts, 1):
            x, y = to_xy(p, o)
            is_val = (p, o) in valid_pts
            color = "#00ff66" if is_val else "#ff4444"
            r = 5 if is_val else 4
            canvas.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="white")
            canvas.create_text(x, y - 10, text=f"#{idx_pt} ({o:.2f}s)", fill=color, font=("Consolas", 8))

        tk.Label(win, text="🟢 Zelené body = Stabilní shoda   |   🔴 Červené body = Ignorovaná odchylka   |   🔵 Modrá čára = Sklon FPS", fg="#333").pack(pady=4)

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 1: SYNCHRONIZACE 1:1 (FILMY)
    # -------------------------------------------------------------------------
    # =========================================================================
    # NÁHLED VÝSLEDNÉHO MKV (plán stop) – společné pro záložku 1 a 2
    # =========================================================================
    def mux_flag_opts(self, tid, src, kind, t, default_a, default_s, plan_map):
        """Volby mkvmerge pro jednu stopu: podle plánu (Default, Forced, Komentář, AD, SDH, název), jinak jako dřív."""
        e = plan_map.get((src, kind, t["idx"])) if plan_map else None
        if e is None:
            return ["--default-track", f"{tid}:{self.resolve_default_flag(kind == 'audio', src, t, default_a, default_s)}"]
        yn = lambda v: "yes" if v else "no"
        return ["--default-track", f"{tid}:{yn(e['default'])}", "--forced-display-flag", f"{tid}:{yn(e['forced'])}",
                "--commentary-flag", f"{tid}:{yn(e['comment'])}", "--visual-impaired-flag", f"{tid}:{yn(e['vi'])}",
                "--hearing-impaired-flag", f"{tid}:{yn(e['hi'])}", "--track-name", f"{tid}:{e['name']}"]

    @staticmethod
    def plan_track_desc(kind, t):
        lang = t.get("lang_raw", "und").upper()
        if kind == "audio":
            br = int(t.get("bit_rate") or 0)
            est = int(t.get("bit_rate_est") or 0)
            return f"🔊 [{t['idx']}] {lang} {t.get('codec', '')} {t.get('channels', '')}ch" + (
                f" {br // 1000} kb/s" if br else (f" ≈{est // 1000} kb/s (VBR)" if est else ""))
        return f"💬 [{t['idx']}] {lang} {t.get('codec', '')}"

    def plan_build_entries(self, good, bad, include_of, key_of=None, src_text=("Kvalitní", "Horší")):
        """Položky plánu v pořadí podle zvyklostí (bez zvyklostí: kvalitní, pak dabing). good / bad: výsledek get_tracks.
        include_of(src, kind, t) -> bool, key_of(src, kind, t) -> klíč položky."""
        key_of = key_of or (lambda src, kind, t: f"{src}:{kind}:{t['idx']}")
        g_aud, b_aud = list(good.get("audio", [])), list(bad.get("audio", []))
        if self.style_enabled.get() and self.style_order.get():
            src_of = {id(a): 0 for a in g_aud}
            src_of.update({id(a): 1 for a in b_aud})
            aud = [(src_of[id(a)], a) for a in self.house_style_sort(g_aud + b_aud)]
        else:
            aud = [(0, a) for a in sort_audio_tracks(g_aud)] + [(1, a) for a in sort_audio_tracks(b_aud)]
        subs = sort_subs_tuple([(0, x) for x in good.get("subs", [])] + [(1, x) for x in bad.get("subs", [])])
        entries = []
        for kind, lst in (("audio", aud), ("subs", subs)):
            for src, t in lst:
                e = {"key": key_of(src, kind, t), "src": src, "kind": kind, "t": t, "include": bool(include_of(src, kind, t)),
                     "src_text": src_text[src], "desc": self.plan_track_desc(kind, t), "name": t.get("title_raw", ""),
                     "default": False, "forced": bool(t.get("forced")) if kind == "subs" else False,
                     "comment": bool(t.get("is_comm")), "vi": bool(t.get("is_ad")) if kind == "audio" else False,
                     "hi": bool(t.get("is_sdh")), "role": "", "role_warn": False, "role_tip": ""}
                if kind == "audio":
                    lr = roles_label_role({"title": e["name"], "comment": e["comment"], "visual_impaired": e["vi"]})
                    if lr:
                        e["role"] = f"podle názvu: {ROLES_TEXT[lr]}"
                        e["role_warn"] = lr in ("commentary", "ad")
                        e["role_tip"] = "Rozpoznáno jen podle názvu nebo příznaku. Analýzou ověříte, jestli to sedí."
                else:
                    lr = subs_label_role({"title": e["name"], "comment": e["comment"], "forced": e["forced"], "sdh": e["hi"]})
                    if lr:
                        e["role"] = f"podle názvu: {SUBS_TEXT[lr]}"
                        e["role_warn"] = lr == "commentary"
                        e["role_tip"] = "Rozpoznáno jen podle názvu nebo příznaku. Analýzou ověříte, jestli to sedí."
                entries.append(e)
        self.plan_guess_forced(entries)
        self.plan_apply_defaults(entries)
        return entries

    def plan_guess_forced(self, entries):
        """Rychlý odhad bez čtení souboru: titulky s výrazně menším počtem titulků než plná stopa stejného
        jazyka a typu (podle hlavičky MKV) jsou nejspíš forced."""
        groups = {}
        for e in entries:
            if e["kind"] == "subs" and e["t"].get("frames"):
                groups.setdefault((e["t"].get("lang_raw"), subs_group(e["t"].get("codec", ""))), []).append(e)
        for es in groups.values():
            top = max(x["t"]["frames"] for x in es)
            for e in es:
                n = e["t"]["frames"]
                if top >= 200 and n < 0.25 * top and not e["forced"]:
                    e["forced"] = True
                    e["role"] = "forced? (podle počtu)"
                    e["role_warn"] = True
                    e["role_tip"] = f"Jen {n} záznamů proti {top} v plné stopě stejného jazyka – nejspíš forced. Analýzou ověříte."

    def plan_apply_defaults(self, entries):
        """Default a názvy podle zvyklostí a režimu Default (stejně jako by je nastavil post-processing)."""
        style = self.style_enabled.get()
        mode = self.default_flag_mode.get()
        inc = [e for e in entries if e["include"]]
        first_audio = next((e for e in inc if e["kind"] == "audio"), None)
        for e in entries:
            if (style and self.style_clear_default.get()) or "Vypnout" in mode:
                e["default"] = False
            elif "Ponechat" in mode:
                e["default"] = bool(e["t"].get("is_default"))
            else:
                e["default"] = e is first_audio
        counts = {}
        for e in inc:
            k = (e["kind"], e["t"].get("lang_raw"))
            counts[k] = counts.get(k, 0) + 1
        names_mode = self.style_names.get()
        for e in entries:
            title = e["t"].get("title_raw", "")
            special = e["comment"] or e["vi"] or roles_label_role({"title": title}) is not None
            drop = style and (names_mode == STYLE_NAMES_OPTIONS[1] or (
                names_mode == STYLE_NAMES_OPTIONS[2] and (counts.get((e["kind"], e["t"].get("lang_raw")), 0) < 2 or is_technical_name(title))))
            e["name"] = "" if (drop and not special) else title

    def plan_make_virtual(self, src_entry, n_forced, include):
        """Položka „vytažené forced titulky“ z PGS stopy src_entry (vytáhnou se při muxu)."""
        t = dict(src_entry["t"])
        t.update(idx=f"v{src_entry['t']['idx']}", forced=1, is_sdh=0, is_comm=0, title_raw="", is_default=0)
        virt = {"source": src_entry["t"], "n": n_forced}
        if src_entry.get("external"):
            virt.update(ext_path=src_entry["external"]["path"], delay_ms=src_entry["external"].get("delay_ms", 0))
        return {"key": f"forced:{src_entry['key']}", "src": src_entry["src"], "kind": "subs", "t": t,
                "virtual": virt, "include": include, "src_text": "Vytaženo",
                "desc": f"➕ {t.get('lang_raw', 'und').upper()} forced z [{src_entry['t']['idx']}] ({n_forced} titulků)",
                "name": "", "default": False, "forced": True, "comment": False, "vi": False, "hi": False,
                "role": "vytáhne se při muxu", "role_warn": False,
                "role_tip": f"Titulky se značkou forced se při muxu vytáhnou ze stopy [{src_entry['t']['idx']}] ({n_forced} titulků), bez Javy."}

    def plan_add_virtuals(self, view, vmap, include_of=None):
        """vmap: {klíč zdrojové položky: počet forced titulků}. Přidá chybějící vytažené stopy za jejich zdroj."""
        es = view.get_entries()
        have = {e["key"] for e in es}
        for e in es:
            n = vmap.get(e["key"])
            if not n or f"forced:{e['key']}" in have:
                continue
            lang = e["t"].get("lang_raw")
            has_forced = any(x["kind"] == "subs" and x["t"].get("lang_raw") == lang and x["forced"] and not x.get("virtual")
                             for x in es)
            inc = include_of(f"forced:{e['key']}", not has_forced) if include_of else not has_forced
            view.add_entry(self.plan_make_virtual(e, n, inc), after=e)

    def plan_apply_roles(self, view, found, on_include=None, quiet=False):
        """Výsledky analýzy do náhledu.
        Zvuk: komentář / AD se vyřadí z výstupu (dá se vrátit) a dostane příznak, chybně označená kopie hlavní stopy
        příznak i zavádějící název ztratí a vrátí se do výstupu.
        Titulky: forced → příznak F, SDH → příznak SDH, komentář → příznak K a vyřazení z výstupu."""
        n_off = n_on = 0
        for e in view.get_entries():
            r = found.get(e["key"])
            if not r or e.get("virtual"):
                continue
            conf = "" if r["confidence"] in ("-", "") else f" ({r['confidence']})"
            if e["kind"] == "subs":
                fi = r.get("forced_info") or ""
                e["role"] = ("⚠ " if r["mismatch"] else "") + SUBS_TEXT[r["role"]] + conf + (
                    f" · {'✨ ' if r.get('extractable') else ''}{fi}" if fi else "")
                e["role_tip"] = r["reason"]
                e["role_warn"] = bool(r["mismatch"] or r["role"] == "commentary")
                if r["role"] == "forced":
                    e["forced"] = True
                elif r["role"] == "sdh":
                    e["hi"] = True
                elif r["role"] == "commentary":
                    e["comment"] = True
                    if e["include"]:
                        e["include"] = False
                        n_off += 1
                        if on_include:
                            on_include(e)
                continue
            e["role"] = ("⚠ " if r["mismatch"] else "") + ROLES_TEXT[r["role"]] + conf
            e["role_tip"] = r["reason"]
            e["role_warn"] = bool(r["propose"] or r["mismatch"])
            if r["propose"]:
                e["comment"] = r["role"] == "commentary"
                e["vi"] = r["role"] == "ad"
                # i samotná stopa si to pamatuje (řazení, volba referenční stopy)
                e["t"]["is_comm"] = 1 if e["comment"] else e["t"].get("is_comm", 0)
                e["t"]["is_ad"] = 1 if e["vi"] else e["t"].get("is_ad", 0)
                if e["include"]:
                    e["include"] = False
                    n_off += 1
                    if on_include:
                        on_include(e)
            elif r["mismatch"] and r["role"] == "same":
                # Chybně označená kopie hlavní stopy: příznak a zavádějící název pryč, do výstupu zpět
                e["comment"] = e["vi"] = False
                e["t"]["is_comm"] = e["t"]["is_ad"] = 0
                if e["name"] and roles_label_role({"title": e["name"]}):
                    e["name"] = ""
                if not e["include"] and roles_label_role({"title": e["t"].get("title_raw", ""),
                                                          "comment": e["t"].get("is_comm"), "visual_impaired": e["t"].get("is_ad")}):
                    e["include"] = True
                    n_on += 1
                    if on_include:
                        on_include(e)
        view.modified = True
        view.refresh_all()
        if view is getattr(self, "s_plan", None) and self.s_t_good.get("audio") and self.s_t_bad.get("audio"):
            self.auto_select_single_refs()  # referenční stopa nesmí být komentář / AD
        if quiet:
            return
        if n_off:
            self.log(f"   -> Z výstupu vyřazeno {n_off} stop (komentáře / AD). Vrátíte je klikem na ☐ v náhledu.")
        if n_on:
            self.log(f"   -> Do výstupu vráceno {n_on} stop, které byly chybně označené jako komentář / AD.")

    def find_mkvextract(self):
        p = self.mkvextract_var.get()
        if p and os.path.exists(p):
            return p
        cand = os.path.join(os.path.dirname(self.mkvmerge_var.get()), "mkvextract.exe")
        if os.path.exists(cand):
            self.mkvextract_var.set(cand)
            return cand
        return shutil.which("mkvextract") or None

    def analysis_dir(self):
        """Složka pro titulky vytažené analýzou (použijí se znovu při muxu), smaže se při zavření aplikace."""
        if not getattr(self, "_analysis_dir", None):
            base = self.temp_dir_var.get() if os.path.isdir(self.temp_dir_var.get()) else None
            self._analysis_dir = tempfile.mkdtemp(prefix="trackforge_analyza_", dir=base)
            atexit.register(shutil.rmtree, self._analysis_dir, True)
            self.sub_cache = {}
        return self._analysis_dir

    def plan_listen(self, view, jobs, on_include=None, on_done=None):
        """Analýza stop na pozadí. jobs: [(soubor, výsledek get_tracks, funkce (druh, stopa) -> klíč položky)].
        Na každém souboru běží souběžně poslech zvuku (úseky paralelně na všech jádrech) a rozbor titulků
        (jedno čtení celého souboru); soubory se zpracovávají také souběžně."""
        jobs = [(tuple(j) + ([],))[:4] for j in jobs if j[0] and os.path.exists(j[0])]
        if not jobs:
            messagebox.showinfo("Analýza", "Nejdřív načtěte soubory.", parent=self.root)
            return
        self.cancel_flag = False
        view.btn_listen.config(state="disabled")
        self.btn_global_cancel.config(state="normal")
        cache_dir = self.analysis_dir()
        mkvextract = self.find_mkvextract()

        state = {f: {"audio": 0.0 if len(tt.get("audio", [])) >= 2 else 1.0,
                     "subs": 0.0 if tt.get("subs") else 1.0, "phase": "čeká"} for f, tt, _k, _x in jobs}
        t_start = time.time()
        running = [True]

        def _tick():
            if not running[0]:
                return
            parts, total = [], 0.0
            for f, st in state.items():
                total += (st["audio"] + st["subs"]) / 2
                parts.append(f"{os.path.basename(f)[:38]}: zvuk {st['audio'] * 100:.0f} %, titulky {st['subs'] * 100:.0f} %"
                             + (f" ({st['phase']})" if st["phase"] else ""))
            pct = total / max(1, len(state)) * 100
            el = int(time.time() - t_start)
            self.progress_var.set(pct)
            view.lbl_info.config(text=f"⏳ Analýza {pct:.0f} % · {el // 60}:{el % 60:02d} · " + " · ".join(parts), fg="#0055aa")
            self.root.after(500, _tick)

        def _audio(f, tt, key_fn):
            if len(tt.get("audio", [])) < 2:
                return {}

            def _p(x, f=f):
                state[f]["audio"] = x
            _, res = self.roles_analyze_file(f, True, progress=_p)
            state[f]["audio"] = 1.0
            found = {}
            for a in tt["audio"]:
                r = res.get(a["idx"])
                if r:
                    found[key_fn("audio", a)] = r
                    if r["propose"] or r["mismatch"]:
                        self.log(f"   {'🗑️' if r['propose'] else '⚠️'} {os.path.basename(f)[:40]} [{a['idx']}] {a['lang_raw']} "
                                 f"{a.get('codec', '')}: {ROLES_TEXT[r['role']]} – {r['reason']}")
            return found

        def _subs(f, tt, key_fn, ext=()):
            subs = tt.get("subs", [])
            ext_t = [e["t"] for e in ext]
            if not subs and not ext_t:
                return {}, {}
            d = os.path.join(cache_dir, uuid.uuid4().hex[:8])
            os.makedirs(d, exist_ok=True)
            conv = [{"idx": x["idx"], "mkv_id": x["mkv_id"], "lang": x["lang_raw"], "codec": x.get("codec", ""),
                     "title": x.get("title_raw", ""), "forced": bool(x.get("forced")), "sdh": bool(x.get("is_sdh")),
                     "comment": bool(x.get("is_comm"))} for x in subs + ext_t]
            pre = {e["t"]["idx"]: e["external"]["path"] for e in ext if e["external"]["path"].lower().endswith(self.EXT_SUBS)}
            state[f]["phase"] = "čtu celý soubor"

            def _p(x, f=f):
                state[f]["subs"] = x * 0.95
            try:
                res = subs_analyze(f, conv, self.get_duration(f), self.ffmpeg_var.get(), mkvextract, keep_dir=d,
                                   creationflags=CREATE_NO_WINDOW, progress=_p, cancel=lambda: self.cancel_flag, pre_files=pre)
            except KeyboardInterrupt:
                raise CancelException()
            state[f]["subs"], state[f]["phase"] = 1.0, ""
            found, virt = {}, {}
            ext_key = {e["t"]["idx"]: e["key"] for e in ext}
            for x in subs + ext_t:
                r = res.get(x["idx"])
                if not r:
                    continue
                k = ext_key.get(x["idx"]) or key_fn("subs", x)
                found[k] = r
                if r.get("sup") and x["idx"] not in ext_key:
                    self.sub_cache[(os.path.normcase(os.path.abspath(f)), x["idx"])] = r["sup"]
                if r.get("extractable"):
                    virt[k] = r["n_forced"]
                if r["mismatch"] or r.get("extractable"):
                    self.log(f"   {'⚠️' if r['mismatch'] else '✨'} {os.path.basename(f)[:40]} [{x['idx']}] {x['lang_raw']} "
                             f"{x.get('codec', '')}: {SUBS_TEXT[r['role']]} – {r['reason']}")
            return found, virt

        def _worker():
            found, virt = {}, {}
            try:
                self.log(f"\n🔎 Analýza stop ({len(jobs)} soubor(y), souběžně na {os.cpu_count() or 2} vláknech). "
                         "Titulky vyžadují přečíst celý soubor, průběh je vidět nad náhledem a v liště dole.")
                self.root.after(0, _tick)
                with ThreadPoolExecutor(max_workers=2 * len(jobs)) as ex:
                    futs = [(ex.submit(_audio, f, tt, k), ex.submit(_subs, f, tt, k, x)) for f, tt, k, x in jobs]
                    for fa, fs in futs:
                        found.update(fa.result())
                        fnd, vv = fs.result()
                        found.update(fnd)
                        virt.update(vv)
                if self.cancel_flag:
                    raise CancelException()

                gr = [(k, r) for k, r in found.items() if r.get("forced_info")]
                if gr:
                    names_ = {e["key"]: e for e in view.get_entries()}
                    hits = [f"{names_[k]['desc'].split(' ', 1)[-1] if k in names_ else k} – {r['forced_info']}" for k, r in gr
                            if r.get("n_forced") or "neověřeno" in r["forced_info"]]
                    self.log(f"   🔎 Obrázkové titulky: prohledáno {len(gr)} stop. "
                             + ("Forced části: " + "; ".join(hits) if hits else "Žádná nemá titulky se značkou forced."))

                def _apply():
                    self.plan_add_virtuals(view, virt, getattr(view, "virtual_include_of", None))
                    self.plan_apply_roles(view, found, on_include)
                    if on_done:
                        on_done(found, virt)
                self.root.after(0, _apply)
                self.log("✅ Analýza hotová.")
            except CancelException:
                self.log("🛑 Analýza přerušena.")
            except Exception as e:
                self.log(f"❌ Analýza selhala: {e}")
            finally:
                running[0] = False
                el = int(time.time() - t_start)
                self.root.after(0, lambda: view.btn_listen.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))
                self.root.after(0, lambda: view.lbl_info.config(text=f"Analýza skončila za {el // 60}:{el % 60:02d}. " + view.HINT, fg="#555555"))
                self.root.after(0, lambda: self.progress_var.set(100))

        threading.Thread(target=_worker, daemon=True).start()

    def plan_prepare_forced(self, e, path, temp_dir):
        """Pro vytaženou položku plánu připraví .sup jen s forced titulky. Vrací cestu, nebo None."""
        src_t = e["virtual"]["source"]
        if e["virtual"].get("ext_path"):
            path = e["virtual"]["ext_path"]
        sup = path if path.lower().endswith((".sup", ".idx")) else \
            getattr(self, "sub_cache", {}).get((os.path.normcase(os.path.abspath(path)), src_t["idx"]))
        if not sup or not os.path.exists(sup):
            mkvextract = self.find_mkvextract()
            if not mkvextract:
                self.log("   ⚠️ Forced titulky nelze vytáhnout: chybí mkvextract.")
                return None
            ext = ".idx" if subs_group(src_t.get("codec", "")) == "vobsub" else ".sup"
            sup = os.path.join(temp_dir, f"src_{src_t['mkv_id']}{ext}")
            self.log(f"   -> Vytahuji PGS stopu [{src_t['idx']}] z {os.path.basename(path)} (čte se celý soubor)…")
            self.run_cancellable([mkvextract, "tracks", path, f"{src_t['mkv_id']}:{sup}"])
        out = os.path.join(temp_dir, f"forced_{e['src']}_{src_t['mkv_id']}" + (".idx" if sup.lower().endswith(".idx") else ".sup"))
        try:
            n = subs_filter_forced(sup, out)
        except Exception as ex:
            self.log(f"   ⚠️ Forced titulky z [{src_t['idx']}] se nepodařilo vytáhnout: {ex}")
            return None
        if not n:
            self.log(f"   -> Stopa [{src_t['idx']}] v {os.path.basename(path)} nemá titulky se značkou forced, vytažená stopa se vynechá.")
            return None
        self.log(f"   -> ✨ Vytaženo {n} forced titulků ze stopy [{src_t['idx']}] ({src_t.get('lang_raw', '').upper()}).")
        return out

    @staticmethod
    def _sub_charset_opts(path):
        """Textové titulky, které nejsou v UTF-8 (typicky starší české SRT), načte mkvmerge jako Windows-1250."""
        if not path.lower().endswith((".srt", ".ass", ".ssa")):
            return []
        try:
            with open(path, "rb") as f:
                f.read().decode("utf-8")
            return []
        except UnicodeDecodeError:
            return ["--sub-charset", "0:cp1250"]
        except OSError:
            return []

    def plan_inject_virtual(self, cmd, track_order, plan, plan_map, n_in, delay_ms, scale, temp_dir, file_good, file_bad,
                            n_real_subs, n_real_audio=0):
        """Doplní do příkazu mkvmerge vytažené forced titulky a externí soubory a zařadí je v pořadí podle náhledu.
        track_order musí končit tokeny běžných stop: n_real_audio zvuků a za nimi n_real_subs titulků."""
        extra = [e for e in plan if e.get("virtual") or e.get("external")]
        if not extra:
            return track_order
        cut = len(track_order) - n_real_subs - n_real_audio
        head = track_order[:cut]
        aud_tok = iter(track_order[cut:cut + n_real_audio])
        sub_tok = iter(track_order[cut + n_real_audio:])
        order = []
        for kind, real in (("audio", aud_tok), ("subs", sub_tok)):
            for e in [x for x in plan if x["kind"] == kind]:
                if not e.get("virtual") and not e.get("external"):
                    order.append(next(real))
                    continue
                if e.get("virtual"):
                    path = self.plan_prepare_forced(e, file_good if e["src"] == 0 else file_bad, temp_dir)
                    sync = e["virtual"].get("delay_ms", 0) if e["virtual"].get("ext_path") else None
                else:
                    path = e["external"]["path"]
                    sync = e["external"].get("delay_ms", 0)
                    if not os.path.exists(path):
                        self.log(f"   ⚠️ Externí soubor nenalezen, vynechávám: {path}")
                        continue
                if not path:
                    continue
                cmd += self.mux_flag_opts("0", e["src"], kind, e["t"], None, None, plan_map) + ["--language", f"0:{e['t']['lang_raw']}"]
                if sync is None and e["src"] == 1:
                    cmd += ["--sync", f"0:{delay_ms}" + (f",{scale:.6f}" if abs(scale - 1.0) > 1e-9 else "")]
                elif sync:
                    cmd += ["--sync", f"0:{int(sync)}"]
                if kind == "subs" and e.get("external"):
                    cmd += self._sub_charset_opts(path)
                cmd.append(path)
                order.append(f"{n_in}:0")
                if e.get("external"):
                    self.log(f"   -> ➕ Přidávám externí soubor: {os.path.basename(path)} ({e['t']['lang_raw']}"
                             + (f", posun {int(sync):+d} ms" if sync else "") + ")")
                n_in += 1
        return head + order

    # --- externí soubory (záložka 1) ---
    EXT_SUBS = (".srt", ".ass", ".ssa", ".sup", ".idx")
    EXT_AUDIO = (".ac3", ".eac3", ".ec3", ".dts", ".dtshd", ".thd", ".truehd", ".flac", ".wav", ".mka", ".aac", ".m4a", ".mp3", ".opus")

    @staticmethod
    def guess_lang_from_name(name):
        """Jazyk z názvu souboru: Film.cze.srt, Film.cs.forced.srt, Film [Czech].ass … (jinak und)."""
        toks = [x for x in re.split(r"[._\-\s\[\]()]+", os.path.splitext(os.path.basename(name))[0].lower()) if x]
        for tok in reversed(toks):
            n = normalize_lang(tok) if len(tok) >= 2 else "und"
            if n != "und" and (len(tok) > 3 or tok in ("cs", "cz", "cze", "ces", "sk", "slo", "slk", "en", "eng", "de", "ger", "deu",
                                                         "fr", "fre", "fra", "es", "spa", "it", "ita", "ru", "rus", "pl", "pol",
                                                         "hu", "hun", "ja", "jpn")):
                return n
        return "und"

    def s_add_external(self):
        if not self.s_file_good:
            messagebox.showinfo("Přidat soubor", "Nejdřív načtěte kvalitní film.", parent=self.root)
            return
        paths = filedialog.askopenfilenames(title="Přidat externí titulky nebo zvuk", parent=self.root, filetypes=[
            ("Titulky a zvuk", " ".join("*" + x for x in self.EXT_SUBS + self.EXT_AUDIO)),
            ("Titulky", " ".join("*" + x for x in self.EXT_SUBS)), ("Zvuk", " ".join("*" + x for x in self.EXT_AUDIO)),
            ("Všechny soubory", "*.*")])
        for p in paths:
            try:
                e = self.make_external_entry(p)
            except Exception as ex:
                messagebox.showerror("Přidat soubor", f"{os.path.basename(p)}: {ex}", parent=self.root)
                continue
            self.s_externals.append(e)
            last = [x for x in self.s_plan.get_entries() if x["kind"] == e["kind"]]
            self.s_plan.add_entry(e, after=last[-1] if last else None)
            self.s_plan.modified = True
            self.log(f"➕ Externí soubor: {os.path.basename(p)} → {e['t']['lang_raw']} "
                     f"({'titulky' if e['kind'] == 'subs' else 'zvuk'}). Dvojklik na Zdroj/Stopa = jazyk, posun, odebrání.")

    def make_external_entry(self, path):
        ext = os.path.splitext(path)[1].lower()
        name = os.path.basename(path)
        low = name.lower()
        self._ext_n = getattr(self, "_ext_n", 0) + 1
        n = self._ext_n
        if ext in self.EXT_SUBS:
            kind = "subs"
            codec = {".srt": "subrip", ".ass": "ass", ".ssa": "ssa", ".sup": "hdmv_pgs_subtitle", ".idx": "dvd_subtitle"}[ext]
            ch, br = 0, 0
        else:
            info = self.ffprobe_json(path) if hasattr(self, "ffprobe_json") else None
            if info is None:
                r = subprocess.run([self.ffprobe_var.get(), "-v", "quiet", "-print_format", "json", "-show_streams", path],
                                   capture_output=True, text=True, encoding="utf-8", errors="ignore", creationflags=CREATE_NO_WINDOW)
                info = json.loads(r.stdout or "{}")
            st = next((x for x in info.get("streams", []) if x.get("codec_type") == "audio"), None)
            if not st:
                raise Exception("soubor neobsahuje zvukovou stopu")
            kind, codec = "audio", st.get("codec_name", ext.strip("."))
            ch, br = int(st.get("channels") or 0), int(safe_float(st.get("bit_rate"), 0))
        lang = self.guess_lang_from_name(name)
        forced = 1 if re.search(r"(?i)(forced|vynucen)", low) else 0
        sdh = 1 if re.search(r"(?i)(\bsdh\b|\bcc\b|\bhi\b|neslys)", strip_diacritics(low)) else 0
        t = {"idx": f"x{n}", "mkv_id": 0, "lang_raw": lang, "codec": codec, "channels": ch, "bit_rate": br, "title_raw": "",
             "forced": forced, "is_sdh": sdh, "is_comm": 0, "is_ad": 0, "is_default": 0, "frames": 0, "label": name}
        return {"key": f"2:{kind}:x{n}", "src": 2, "kind": kind, "t": t, "include": True, "src_text": "Externí",
                "external": {"path": path, "delay_ms": 0},
                "desc": f"{self.plan_track_desc(kind, t)}  ← {name}", "name": "", "default": False,
                "forced": bool(forced), "comment": False, "vi": False, "hi": bool(sdh),
                "role": "externí soubor" + (" · forced podle názvu" if forced else "") + (" · SDH podle názvu" if sdh else ""),
                "role_warn": False, "role_tip": f"{path} – dvojklik na Zdroj nebo Stopa: jazyk, posun, odebrání."}

    def s_edit_external(self, e):
        """Malé okno: jazyk, posun v ms, odebrání externího souboru."""
        win = tk.Toplevel(self.root)
        win.title("Externí soubor")
        win.transient(self.root)
        win.grab_set()
        tk.Label(win, text=os.path.basename(e["external"]["path"]), font=("Arial", 9, "bold")).grid(row=0, column=0, columnspan=3, padx=10, pady=6, sticky="w")
        tk.Label(win, text="Jazyk (např. cze, eng, slo):").grid(row=1, column=0, padx=10, sticky="w")
        v_lang = tk.StringVar(value=e["t"]["lang_raw"])
        tk.Entry(win, textvariable=v_lang, width=8).grid(row=1, column=1, sticky="w")
        tk.Label(win, text="Posun v ms (kladný = později):").grid(row=2, column=0, padx=10, sticky="w")
        v_delay = tk.StringVar(value=str(e["external"].get("delay_ms", 0)))
        tk.Entry(win, textvariable=v_delay, width=8).grid(row=2, column=1, sticky="w")

        def _ok():
            try:
                d = int(float(v_delay.get().replace(",", ".") or 0))
            except ValueError:
                messagebox.showerror("Posun", "Posun musí být číslo v milisekundách.", parent=win)
                return
            e["t"]["lang_raw"] = normalize_lang(v_lang.get()) if v_lang.get().strip() else "und"
            e["external"]["delay_ms"] = d
            e["desc"] = f"{self.plan_track_desc(e['kind'], e['t'])}  ← {os.path.basename(e['external']['path'])}"
            self.s_plan.modified = True
            self.s_plan.refresh_all()
            win.destroy()

        def _remove():
            self.s_plan.remove_entry(e)
            for v in [x for x in self.s_plan.get_entries() if x.get("virtual") and x["key"] == f"forced:{e['key']}"]:
                self.s_plan.remove_entry(v)
            if e in self.s_externals:
                self.s_externals.remove(e)
            win.destroy()

        bf = tk.Frame(win)
        bf.grid(row=3, column=0, columnspan=3, pady=8)
        tk.Button(bf, text="OK", width=10, command=_ok).pack(side="left", padx=4)
        tk.Button(bf, text="Odebrat soubor", width=14, command=_remove, bg="#f2dede").pack(side="left", padx=4)
        tk.Button(bf, text="Zrušit", width=10, command=win.destroy).pack(side="left", padx=4)

    def single_remux_plan(self, file_good, file_out, plan, keep_chapters):
        """Remux jednoho souboru bez synchronizace: výběr, pořadí, názvy a příznaky podle náhledu, externí soubory,
        vytažené forced titulky. Výsledek vždy do nového souboru, pak post-processing."""
        temp_dir = tempfile.mkdtemp(prefix="tf_remux_", dir=self.temp_dir_var.get() if os.path.isdir(self.temp_dir_var.get()) else None)
        try:
            src_tags = self.mkv_read_tags(file_good)
            real = [e for e in plan if e["src"] == 0 and not e.get("virtual") and not e.get("external")]
            a_ids = [e["t"]["mkv_id"] for e in real if e["kind"] == "audio"]
            s_ids = [e["t"]["mkv_id"] for e in real if e["kind"] == "subs"]
            v_ids = self.s_t_good.get("mkv_v", [0])
            plan_map = {(e["src"], e["kind"], e["t"]["idx"]): e for e in plan}
            cmd = [self.mkvmerge_var.get(), "-o", file_out, "--video-tracks", ",".join(str(v) for v in v_ids)]
            cmd += ["--audio-tracks", ",".join(str(i) for i in a_ids)] if a_ids else ["--no-audio"]
            cmd += ["--subtitle-tracks", ",".join(str(i) for i in s_ids)] if s_ids else ["--no-subtitles"]
            if not keep_chapters:
                cmd.append("--no-chapters")
            for e in real:
                tid = e["t"]["mkv_id"]
                cmd += self.mux_flag_opts(tid, 0, e["kind"], e["t"], None, None, plan_map) + ["--language", f"{tid}:{e['t']['lang_raw']}"]
            cmd.append(file_good)
            order = [f"0:{v}" for v in v_ids] + [f"0:{e['t']['mkv_id']}" for e in real if e["kind"] == "audio"] + \
                    [f"0:{e['t']['mkv_id']}" for e in real if e["kind"] == "subs"]
            order = self.plan_inject_virtual(cmd, order, plan, plan_map, 1, 0, 1.0, temp_dir, file_good, None,
                                             len(s_ids), len(a_ids))
            cmd += ["--track-order", ",".join(order)]
            self.log(f"\n📦 Remux bez synchronizace: {os.path.basename(file_good)} → {os.path.basename(file_out)}")
            self.run_cancellable(cmd)
            if not os.path.exists(file_out) or os.path.getsize(file_out) < 10240:
                raise Exception("mkvmerge nevytvořil výstupní soubor.")
            self.log(f"🎉 HOTOVO: Uloženo do {os.path.basename(file_out)}")
            self.run_postprocessing_pipeline(file_out, expected_dur=self.get_duration(file_good), plan_locked=True,
                                             tag_plan=self.tags_plan_for_mux(src_tags, plan))
            return True
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def s_update_mode(self):
        """Bez horšího souboru: motor analýzy zešedne a tlačítko spustí jen remux podle náhledu."""
        single = not self.s_file_bad

        def _walk(w):
            for c in w.winfo_children():
                try:
                    if isinstance(c, ttk.Combobox):
                        c.config(state="disabled" if single else "readonly")
                    elif not isinstance(c, (tk.Frame, tk.LabelFrame)):
                        c.config(state="disabled" if single else "normal")
                except tk.TclError:
                    pass
                _walk(c)
        _walk(self.s_motor_frame)
        self.btn_s_start.config(text="📦 REMUX BEZ SYNCHRONIZACE (jen kvalitní soubor + externí)" if single
                                else "🚀 SPUSTIT INTELIGENTNÍ REMUX (1:1)")
        self.btn_s_bad_clear.config(state="disabled" if single else "normal")

    def clear_single_bad(self):
        self.s_file_bad = ""
        self.s_t_bad = {"audio": [], "subs": [], "mkv_v": [0]}
        self.s_analysis, self.s_virtual = {}, {}
        self.btn_s_bad.config(text="2. Vybrat HORŠÍ film (Dabing) – nepovinné")
        self.lb_s_bad_aud.delete(0, tk.END)
        self.lb_s_bad_sub.delete(0, tk.END)
        self.cb_s_bad_ref.set("")
        self.cb_s_bad_ref["values"] = []
        self.s_plan_rebuild()
        self.s_update_mode()

    # --- záložka 1 ---
    def _s_lists(self):
        return {(0, "audio"): (self.lb_s_good_aud, self.s_t_good["audio"]), (0, "subs"): (self.lb_s_good_sub, self.s_t_good["subs"]),
                (1, "audio"): (self.lb_s_bad_aud, self.s_t_bad["audio"]), (1, "subs"): (self.lb_s_bad_sub, self.s_t_bad["subs"])}

    def _s_pos(self, src, kind, t):
        lb, lst = self._s_lists()[(src, kind)]
        return lb, next((i for i, x in enumerate(lst) if x is t), None)

    def s_plan_is_selected(self, src, kind, t):
        lb, i = self._s_pos(src, kind, t)
        return i is not None and i in lb.curselection()

    def s_plan_rebuild(self):
        """Výchozí náhled podle zvyklostí; výsledky dřívější analýzy (role, příznaky, vytažené forced) se použijí znovu."""
        entries = self.plan_build_entries(self.s_t_good, self.s_t_bad, self.s_plan_is_selected)
        video = [f"video z kvalitního souboru ({len(self.s_t_good.get('mkv_v', []))}×, beze změny)"] if self.s_file_good else []
        self.s_plan.set_entries(entries, video)
        for x in getattr(self, "s_externals", []):
            last = [y for y in self.s_plan.get_entries() if y["kind"] == x["kind"]]
            self.s_plan.add_entry(x, after=last[-1] if last else None)
        if getattr(self, "s_virtual", None):
            self.plan_add_virtuals(self.s_plan, self.s_virtual)
        if getattr(self, "s_analysis", None):
            self.plan_apply_roles(self.s_plan, self.s_analysis, self.s_plan_include_changed, quiet=True)
        self.s_plan.modified = False

    def s_plan_sync_from_lists(self, _event=None):
        for e in self.s_plan.get_entries():
            if e.get("virtual") or e.get("external"):
                continue
            self.s_plan.set_include(e, self.s_plan_is_selected(e["src"], e["kind"], e["t"]))

    def s_plan_include_changed(self, e):
        if e.get("virtual") or e.get("external"):
            return
        lb, i = self._s_pos(e["src"], e["kind"], e["t"])
        if i is None:
            return
        if e["include"]:
            lb.selection_set(i)
        else:
            lb.selection_clear(i)

    def s_plan_listen(self):
        def _done(found, virt):
            self.s_analysis, self.s_virtual = found, virt
        ext = [e for e in self.s_externals if e["kind"] == "subs"]
        self.plan_listen(self.s_plan, [
            (self.s_file_good, self.s_t_good, lambda kind, t: f"0:{kind}:{t['idx']}", ext),
            (self.s_file_bad, self.s_t_bad, lambda kind, t: f"1:{kind}:{t['idx']}", [])],
            on_include=self.s_plan_include_changed, on_done=_done)

    # --- záložka 2 ---
    BATCH_SRC_LABELS = ("KVALITNÍ", "DABING")

    def batch_plan_snapshot(self):
        es = self.batch_plan.get_entries()
        if not es:
            return dict(self.batch_plan_state or {})
        return {"order": [e["key"] for e in es],
                "opts": {e["key"]: {k: e[k] for k in ("name", "default", "forced", "comment", "vi", "hi")} for e in es},
                "modified": bool(self.batch_plan.modified or (self.batch_plan_state or {}).get("modified"))}

    def batch_plan_reset(self):
        self.batch_plan_state = {}
        self.refresh_summary_tree(keep_custom=False)

    def batch_plan_include_changed(self, e):
        self.batch_track_summary_state[e["key"]] = e["include"]

    def batch_plan_listen(self):
        """Analýza na prvním páru dílů; výsledky se podle podpisu stop použijí na celou dávku."""
        g = next((f for f in self.batch_good_list if f and os.path.exists(f)), "")
        b = next((f for f in self.batch_bad_list if f and f != SKIP_SLOT_LABEL and os.path.exists(f)), "")
        lab = self.BATCH_SRC_LABELS

        def _done(found, virt):
            self.batch_analysis, self.batch_virtual = found, virt

        self.batch_plan.virtual_include_of = self.batch_virtual_include
        self.plan_listen(self.batch_plan, [
            (g, self.get_tracks(g) if g else {}, lambda kind, t: make_track_signature(lab[0], kind, t)),
            (b, self.get_tracks(b) if b else {}, lambda kind, t: make_track_signature(lab[1], kind, t))],
            on_include=self.batch_plan_include_changed, on_done=_done)

    def batch_virtual_include(self, key, default):
        inc = self.batch_track_summary_state.setdefault(key, default)
        return inc

    def batch_episode_plan(self, snap, t_good, t_bad, sel_good_aud, sel_bad_aud, all_subs):
        """Plán pro jeden díl: stopy se spárují s náhledem podle podpisu stopy (jazyk, kodek, kanály, název).
        Stopy, které v náhledu nejsou, dostanou výchozí nastavení a zařadí se na konec svého typu."""
        inc = {(0, "audio", id(a)) for a in sel_good_aud} | {(1, "audio", id(a)) for a in sel_bad_aud} | \
              {(src, "subs", id(t)) for src, t in all_subs}
        lab = self.BATCH_SRC_LABELS
        entries = self.plan_build_entries(t_good, t_bad, lambda src, kind, t: (src, kind, id(t)) in inc,
                                          key_of=lambda src, kind, t: make_track_signature(lab[src], kind, t))
        # vytažené forced titulky podle náhledu (zdroj se najde podle podpisu stopy, i když sám do výstupu nejde)
        by_key = {e["key"]: e for e in entries}
        for k in snap.get("order", []):
            if k.startswith("forced:") and k[7:] in by_key and self.batch_track_summary_state.get(k, False):
                v = self.plan_make_virtual(by_key[k[7:]], (self.batch_virtual or {}).get(k[7:], 0), True)
                entries.append(v)
        entries = [e for e in entries if e["include"]]
        pos = {k: i for i, k in enumerate(snap.get("order", []))}
        base = len(pos)
        ranked = sorted(enumerate(entries), key=lambda p: (0 if p[1]["kind"] == "audio" else 1, pos.get(p[1]["key"], base + p[0])))
        entries = [e for _, e in ranked]
        for e in entries:
            e.update(snap.get("opts", {}).get(e["key"], {}))
        return entries

    def build_tab_single(self):
        self.s_file_good, self.s_file_bad = "", ""
        self.s_t_good = {"audio": [], "subs": [], "mkv_v": [0]}
        self.s_t_bad = {"audio": [], "subs": [], "mkv_v": [0]}

        frame_files = tk.Frame(self.tab_single)
        frame_files.pack(fill="x", padx=10, pady=4)

        fg = tk.LabelFrame(frame_files, text="KVALITNÍ ZDROJ (Základ obrazu - vidíte [DEFAULT] a [AD-Popis])", font=("Arial", 10, "bold"), padx=10, pady=4)
        fg.pack(side="left", fill="both", expand=True, padx=5)

        self.btn_s_good = tk.Button(fg, text="1. Vybrat KVALITNÍ film", command=self.load_single_good, bg="#d9edf7", font=("Arial", 9, "bold"))
        self.btn_s_good.pack(fill="x", pady=2)

        self.var_s_chap_good = tk.BooleanVar(value=True)
        tk.Checkbutton(fg, text="Ponechat KAPITOLY z tohoto souboru", variable=self.var_s_chap_good).pack(anchor="w")

        tk.Label(fg, text="Zvukové stopy k ponechání (Ctrl pro více):").pack(anchor="w")
        self.lb_s_good_aud = tk.Listbox(fg, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_good_aud.pack(fill="x")

        tk.Label(fg, text="Titulky k ponechání:").pack(anchor="w")
        self.lb_s_good_sub = tk.Listbox(fg, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_good_sub.pack(fill="x")

        fb = tk.LabelFrame(frame_files, text="HORŠÍ ZDROJ (Zdroj dabingu / titulků)", font=("Arial", 10, "bold"), padx=10, pady=4)
        fb.pack(side="right", fill="both", expand=True, padx=5)

        fb_row = tk.Frame(fb)
        fb_row.pack(fill="x", pady=2)
        self.btn_s_bad_clear = tk.Button(fb_row, text="✖", width=3, command=self.clear_single_bad, state="disabled")
        self.btn_s_bad_clear.pack(side="right", padx=(3, 0))
        self.btn_s_bad = tk.Button(fb_row, text="2. Vybrat HORŠÍ film (Dabing) – nepovinné", command=self.load_single_bad, bg="#f2dede", font=("Arial", 9, "bold"))
        self.btn_s_bad.pack(side="left", fill="x", expand=True)

        self.var_s_chap_bad = tk.BooleanVar(value=False)
        tk.Checkbutton(fb, text="Ponechat KAPITOLY z tohoto souboru", variable=self.var_s_chap_bad).pack(anchor="w")

        tk.Label(fb, text="Zvuky k převodu a synchronizaci:").pack(anchor="w")
        self.lb_s_bad_aud = tk.Listbox(fb, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_bad_aud.pack(fill="x")

        tk.Label(fb, text="Titulky k převodu a synchronizaci:").pack(anchor="w")
        self.lb_s_bad_sub = tk.Listbox(fb, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_bad_sub.pack(fill="x")

        for lb in (self.lb_s_good_aud, self.lb_s_good_sub, self.lb_s_bad_aud, self.lb_s_bad_sub):
            lb.bind("<<ListboxSelect>>", self.s_plan_sync_from_lists)

        self.s_externals = []
        self.s_plan = MuxPlanView(self.tab_single, "🧩 VÝSLEDNÝ MKV (náhled: pořadí, názvy a příznaky stop)",
                                  on_include=self.s_plan_include_changed, on_reset=self.s_plan_rebuild, on_listen=self.s_plan_listen,
                                  extra_buttons=(("➕ Přidat soubor", self.s_add_external),), height=9)
        self.s_plan.on_external_edit = self.s_edit_external
        self.s_plan.pack(fill="both", expand=True, padx=15, pady=2)

        fs = tk.LabelFrame(self.tab_single, text="MOTOR ANALÝZY (Automatický výběr nejlepší společné stopy bez AD)", font=("Arial", 10, "bold"), padx=10, pady=6)
        fs.pack(fill="x", padx=15, pady=4)
        self.s_motor_frame = fs

        grid_f = tk.Frame(fs)
        grid_f.pack(fill="x")

        tk.Label(grid_f, text="Referenční zvuk KVALITNÍHO filmu:").grid(row=0, column=0, sticky="e", padx=5, pady=2)
        self.cb_s_good_ref = ttk.Combobox(grid_f, width=85, state="readonly")
        self.cb_s_good_ref.grid(row=0, column=1, sticky="w", pady=2)

        tk.Label(grid_f, text="Referenční zvuk HORŠÍHO filmu:").grid(row=1, column=0, sticky="e", padx=5, pady=2)
        self.cb_s_bad_ref = ttk.Combobox(grid_f, width=85, state="readonly")
        self.cb_s_bad_ref.grid(row=1, column=1, sticky="w", pady=2)

        tk.Label(grid_f, text="Počet bodů a režim radaru:").grid(row=2, column=0, sticky="e", padx=5, pady=4)
        sub_opts = tk.Frame(grid_f)
        sub_opts.grid(row=2, column=1, sticky="w", pady=4)

        self.cb_s_points = ttk.Combobox(sub_opts, values=RADAR_POINTS_OPTIONS, textvariable=self.radar_points_var,
                                        width=32, state="readonly")
        self.cb_s_points.pack(side="left", padx=(0, 10))
        self.cb_s_points.bind("<<ComboboxSelected>>", self.save_config)

        self.cb_s_mode = ttk.Combobox(sub_opts, values=RADAR_MODE_OPTIONS, textvariable=self.radar_mode_var, width=50, state="readonly")
        self.cb_s_mode.pack(side="left")
        self.cb_s_mode.bind("<<ComboboxSelected>>", self.save_config)
        tk.Label(sub_opts, text="(platí i pro dávku)", fg="#555555", font=("Arial", 8)).pack(side="left", padx=6)

        self.create_postprocess_bar(self.tab_single)

        self.btn_s_start = tk.Button(self.tab_single, text="🚀 SPUSTIT INTELIGENTNÍ REMUX (1:1)", command=self.start_single_sync, bg="green", fg="white", font=("Arial", 11, "bold"), cursor="hand2", height=2)
        self.btn_s_start.pack(pady=6, ipadx=20)
        self.s_update_mode()

    def load_single_good(self):
        path = filedialog.askopenfilename(title="Vyberte KVALITNÍ film", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.s_file_good = path
            self.s_analysis, self.s_virtual = {}, {}
            self.s_externals = []
            self.btn_s_good.config(text=f"Kvalitní: {os.path.basename(path)}")
            self.s_t_good = self.get_tracks(path)
            self.lb_s_good_aud.delete(0, tk.END)
            self.cb_s_good_ref['values'] = [t['label'] for t in self.s_t_good['audio']]
            for i, t in enumerate(self.s_t_good['audio']):
                self.lb_s_good_aud.insert(tk.END, t['label'])
                if not t.get('is_ad', 0) and not t.get('is_comm', 0):
                    self.lb_s_good_aud.select_set(i)
            self.lb_s_good_sub.delete(0, tk.END)
            for i, t in enumerate(self.s_t_good['subs']):
                self.lb_s_good_sub.insert(tk.END, t['label'])
                if not t.get('is_comm', 0):
                    self.lb_s_good_sub.select_set(i)
            self.auto_select_single_refs()
            self.s_plan_rebuild()

    def load_single_bad(self):
        path = filedialog.askopenfilename(title="Vyberte HORŠÍ film (Dabing)", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.s_file_bad = path
            self.s_analysis, self.s_virtual = {}, {}
            self.btn_s_bad.config(text=f"Horší: {os.path.basename(path)}")
            self.s_t_bad = self.get_tracks(path)
            self.lb_s_bad_aud.delete(0, tk.END)
            self.cb_s_bad_ref['values'] = [t['label'] for t in self.s_t_bad['audio']]
            for i, t in enumerate(self.s_t_bad['audio']):
                self.lb_s_bad_aud.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo'] and not t.get('is_ad', 0) and not t.get('is_comm', 0):
                    self.lb_s_bad_aud.select_set(i)
            self.lb_s_bad_sub.delete(0, tk.END)
            for i, t in enumerate(self.s_t_bad['subs']):
                self.lb_s_bad_sub.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo'] and not t.get('is_comm', 0):
                    self.lb_s_bad_sub.select_set(i)
            self.auto_select_single_refs()
            self.s_plan_rebuild()
            self.s_update_mode()

    def auto_select_single_refs(self):
        g_aud = self.s_t_good.get('audio', [])
        b_aud = self.s_t_bad.get('audio', [])
        if g_aud and not b_aud:
            self.cb_s_good_ref.current(0)
        elif b_aud and not g_aud:
            self.cb_s_bad_ref.current(0)
        elif g_aud and b_aud:
            gi, bi = auto_pick_reference_pair(g_aud, b_aud)
            self.cb_s_good_ref.current(gi)
            self.cb_s_bad_ref.current(bi)
            g_lang = g_aud[gi]['lang_raw'].upper()
            b_lang = b_aud[bi]['lang_raw'].upper()
            if g_lang == b_lang:
                self.log(f"🎯 Auto-Výběr stop: Nalezen společný jazyk [{g_lang}] (upřednostněna hlavní [DEFAULT] stopa s nejvyšším bitratem).")
            else:
                self.log(f"⚠️ Auto-Výběr stop: Soubory nemají společný jazyk ({g_lang} vs {b_lang}). Doporučuji Obálkový nebo Optický radar.")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 2: DÁVKOVÁ SYNCHRONIZACE (SERIÁLY + ZAŠKRTÁVACÍ SOUHRN STOP)
    # -------------------------------------------------------------------------
    def build_tab_batch(self):
        self.batch_good_list = []
        self.batch_bad_list = []
        self.batch_status_map = {}
        self.batch_track_summary_state = {}
        self.batch_plan_state = {}
        self._summary_rep = {}
        self.batch_analysis, self.batch_virtual = {}, {}

        top_bar = tk.Frame(self.tab_batch)
        top_bar.pack(fill="x", padx=10, pady=3)

        f_left_btns = tk.LabelFrame(top_bar, text="1. Kvalitní díly (Obraz)", padx=5, pady=3)
        f_left_btns.pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(f_left_btns, text="➕ Soubory", command=self.batch_add_good_files, bg="#d9edf7").pack(side="left", padx=2)
        tk.Button(f_left_btns, text="📂 Složka", command=self.batch_add_good_folder, bg="#d9edf7").pack(side="left", padx=2)
        tk.Button(f_left_btns, text="🗑️ Vyčistit", command=self.batch_clear_good).pack(side="right", padx=2)

        f_mid_btns = tk.Frame(top_bar)
        f_mid_btns.pack(side="left", padx=3)
        tk.Button(f_mid_btns, text="🤖 Přepárovat\nSxxExx + Název", command=lambda: self.batch_auto_pair_sxxexx(silent=False), bg="#fcf8e3", font=("Arial", 8, "bold")).pack(pady=1)

        f_right_btns = tk.LabelFrame(top_bar, text="2. Dabované díly (Automatické párování + Prázdné sloty)", padx=5, pady=3)
        f_right_btns.pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(f_right_btns, text="➕ Soubory", command=self.batch_add_bad_files, bg="#f2dede").pack(side="left", padx=2)
        tk.Button(f_right_btns, text="📂 Složka", command=self.batch_add_bad_folder, bg="#f2dede").pack(side="left", padx=2)
        tk.Button(f_right_btns, text="⏸️ Vložit PRÁZDNÝ SLOT", command=self.batch_insert_skip_slot, bg="#ffe699", font=("Arial", 8, "bold")).pack(side="left", padx=3)
        tk.Button(f_right_btns, text="⬆️", command=lambda: self.batch_move_bad(-1), width=3).pack(side="left", padx=1)
        tk.Button(f_right_btns, text="⬇️", command=lambda: self.batch_move_bad(1), width=3).pack(side="left", padx=1)
        tk.Button(f_right_btns, text="❌ Odebrat", command=self.batch_remove_selected_row).pack(side="left", padx=2)
        tk.Button(f_right_btns, text="🗑️ Vyčistit", command=self.batch_clear_bad).pack(side="right", padx=2)

        # Seznam dílů a náhled výsledku jsou nad sebou s lištou mezi nimi: tažením se mění výška, poloha se pamatuje
        self.batch_vpane = tk.PanedWindow(self.tab_batch, orient=tk.VERTICAL, sashrelief=tk.RAISED, sashwidth=8,
                                          opaqueresize=True, cursor="sb_v_double_arrow")
        self.batch_vpane.pack(fill="both", expand=True, padx=10, pady=3)

        tree_frame = tk.LabelFrame(self.batch_vpane, text="Spárované epizody v dávce  (výšku změníte tažením lišty pod seznamem)",
                                   font=("Arial", 9, "bold"), padx=4, pady=4)
        cols = ("idx", "good", "bad", "status")
        self.batch_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=5, selectmode="browse")
        self.batch_tree.heading("idx", text="#")
        self.batch_tree.heading("good", text="Kvalitní díl (Základ obrazu)")
        self.batch_tree.heading("bad", text="Přiřazený dabovaný díl")
        self.batch_tree.heading("status", text="Stav")

        self.batch_tree.column("idx", width=35, anchor="center")
        self.batch_tree.column("good", width=260, anchor="w")
        self.batch_tree.column("bad", width=260, anchor="w")
        self.batch_tree.column("status", width=130, anchor="center")

        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.batch_tree.yview)
        self.batch_tree.configure(yscrollcommand=sb.set)
        self.batch_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.batch_vpane.add(tree_frame, minsize=90, stretch="always")

        self.batch_plan = MuxPlanView(
            self.batch_vpane, "🧩 VÝSLEDNÝ MKV pro všechny díly (stopy ze všech dílů; pořadí, názvy a příznaky se použijí na každý díl)",
            on_include=self.batch_plan_include_changed, on_reset=self.batch_plan_reset, on_listen=self.batch_plan_listen,
            extra_buttons=(("🔍 Načíst stopy ze všech dílů", self.scan_batch_tracks_summary),
                           ("☑ Vše", lambda: self.toggle_all_summary_tracks(True)),
                           ("☐ Nic", lambda: self.toggle_all_summary_tracks(False))), height=6)
        self.batch_vpane.add(self.batch_plan, minsize=140, stretch="always")
        self.batch_vpane.bind("<ButtonRelease-1>", self.batch_split_moved)
        # Poloha lišty se obnoví, až je záložka poprvé vidět (dřív ji Tk při rozvržení přepíše)
        self.batch_vpane.bind("<Map>", lambda _e: self.root.after(60, self.batch_split_restore), add="+")

        rules_frame = tk.LabelFrame(self.tab_batch, text="⚙️ Pravidla výběru stop a motor analýzy", font=("Arial", 9, "bold"), padx=8, pady=4)
        rules_frame.pack(fill="x", padx=12, pady=2)

        r_eng = tk.Frame(rules_frame)
        r_eng.pack(fill="x", pady=(1, 3))
        tk.Label(r_eng, text="Motor analýzy:", font=("Arial", 9, "bold")).pack(side="left", padx=(4, 2))
        cb_bp = ttk.Combobox(r_eng, values=RADAR_POINTS_OPTIONS, textvariable=self.radar_points_var, width=30, state="readonly")
        cb_bp.pack(side="left", padx=2)
        cb_bm = ttk.Combobox(r_eng, values=RADAR_MODE_OPTIONS, textvariable=self.radar_mode_var, width=48, state="readonly")
        cb_bm.pack(side="left", padx=2)
        for cb in (cb_bp, cb_bm):
            cb.bind("<<ComboboxSelected>>", self.save_config)
        tk.Label(r_eng, text="společné se záložkou 1 · referenční stopy se vybírají u každého dílu automaticky "
                             "(společný jazyk, nejlepší stopa, nikdy komentář ani AD)", fg="#555555", font=("Arial", 8)).pack(side="left", padx=6)

        r_row1 = tk.Frame(rules_frame)
        r_row1.pack(fill="x", pady=1)
        tk.Checkbutton(r_row1, text="Z kvalitního ponechat ZVUKY", variable=self.batch_keep_g_aud).pack(side="left", padx=4)
        tk.Checkbutton(r_row1, text="Z kvalitního ponechat TITULKY", variable=self.batch_keep_g_sub).pack(side="left", padx=4)
        tk.Checkbutton(r_row1, text="Ponechat KAPITOLY", variable=self.batch_keep_g_chap).pack(side="left", padx=4)

        tk.Label(r_row1, text=" | Z dabingu zvuky:").pack(side="left", padx=2)
        tk.Entry(r_row1, textvariable=self.batch_bad_aud_langs, width=9).pack(side="left", padx=2)

        tk.Label(r_row1, text=" Titulky z dabingu:").pack(side="left", padx=2)
        tk.Entry(r_row1, textvariable=self.batch_bad_sub_langs, width=9).pack(side="left", padx=2)

        tk.Checkbutton(r_row1, text="Povolit FFmpeg změnu tempa", variable=self.batch_auto_stretch).pack(side="left", padx=6)
        tk.Checkbutton(r_row1, text="Auto-ořez přesahu (>2s)", variable=self.batch_auto_trim).pack(side="left", padx=4)

        self.create_postprocess_bar(self.tab_batch)

        r_row3 = tk.Frame(self.tab_batch)
        r_row3.pack(fill="x", padx=12, pady=3)
        tk.Label(r_row3, text="Výstupní složka:").pack(side="left", padx=4)
        self.batch_out_dir_var = tk.StringVar()
        tk.Entry(r_row3, textvariable=self.batch_out_dir_var, width=42).pack(side="left", padx=4)
        tk.Button(r_row3, text="Vybrat...", command=lambda: self.browse_dir_into(self.batch_out_dir_var)).pack(side="left", padx=2)

        tk.Button(r_row3, text="💾 Uložit frontu", command=self.batch_save_project, bg="#e6e6e6").pack(side="left", padx=(10, 2))
        tk.Button(r_row3, text="📂 Načíst frontu", command=self.batch_load_project, bg="#e6e6e6").pack(side="left", padx=2)

        self.btn_batch_start = tk.Button(r_row3, text="🚀 SPUSTIT DÁVKOVOU SYNCHRONIZACI", command=self.start_batch_sync, bg="green", fg="white", font=("Arial", 10, "bold"), cursor="hand2")
        self.btn_batch_start.pack(side="right", padx=6, ipadx=10, ipady=2)

    def batch_split_moved(self, _event=None):
        """Lišta mezi seznamem dílů a náhledem: zapamatovat výšku seznamu."""
        try:
            y = int(self.batch_vpane.sash_coord(0)[1])
        except (tk.TclError, IndexError):
            return
        if y > 0 and y != self.batch_split:
            self.batch_split = y
            self.save_config()

    def batch_split_restore(self):
        if not self.batch_split:
            return
        try:
            self.batch_vpane.sash_place(0, 1, int(self.batch_split))
        except tk.TclError:
            pass

    def scan_batch_tracks_summary(self):
        if not self.batch_good_list and not self.batch_bad_list:
            return

        def _scan():
            self.log("🔍 Skenuji stopy napříč díly v dávce pro vytvoření souhrnného přehledu...")
            counts = {}
            order_sigs = []

            aud_langs = [normalize_lang(x) for x in self.batch_bad_aud_langs.get().split(",") if x.strip()]
            sub_langs = [normalize_lang(x) for x in self.batch_bad_sub_langs.get().split(",") if x.strip()]

            n_total = max(len(self.batch_good_list), len(self.batch_bad_list))
            indices = list(range(n_total)) if n_total <= 25 else [int(x) for x in np.linspace(0, n_total - 1, 25)]

            for i in indices:
                if i < len(self.batch_good_list) and os.path.exists(self.batch_good_list[i]):
                    tg = self.get_tracks(self.batch_good_list[i])
                    for a in tg['audio']:
                        sig = make_track_signature("KVALITNÍ", "audio", a)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            self._summary_rep[sig] = (0, "audio", a)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = (self.batch_keep_g_aud.get() and not a.get('is_ad', 0) and not a.get('is_comm', 0))
                        counts[sig] += 1
                    for s in tg['subs']:
                        sig = make_track_signature("KVALITNÍ", "subs", s)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            self._summary_rep[sig] = (0, "subs", s)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = self.batch_keep_g_sub.get()
                        counts[sig] += 1

                if i < len(self.batch_bad_list) and self.batch_bad_list[i] != SKIP_SLOT_LABEL and os.path.exists(self.batch_bad_list[i]):
                    tb = self.get_tracks(self.batch_bad_list[i])
                    for a in tb['audio']:
                        sig = make_track_signature("DABING", "audio", a)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            self._summary_rep[sig] = (1, "audio", a)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = ((a['lang_raw'] in aud_langs or "*" in self.batch_bad_aud_langs.get()) and not a.get('is_ad', 0) and not a.get('is_comm', 0))
                        counts[sig] += 1
                    for s in tb['subs']:
                        sig = make_track_signature("DABING", "subs", s)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            self._summary_rep[sig] = (1, "subs", s)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = (s['lang_raw'] in sub_langs or "*" in self.batch_bad_sub_langs.get())
                        counts[sig] += 1

            self._SummaryCounts = (order_sigs, counts, len(indices))
            self.root.after(0, self.refresh_summary_tree)
            self.log(f"✅ Souhrn stop načten ({len(order_sigs)} typů stop).")

        threading.Thread(target=_scan, daemon=True).start()

    def refresh_summary_tree(self, keep_custom=True):
        """Souhrn stop ze všech dílů jako náhled výsledného MKV (zachová ruční pořadí, názvy a příznaky)."""
        if not hasattr(self, "_SummaryCounts"):
            return
        if keep_custom and self.batch_plan.get_entries():
            self.batch_plan_state = self.batch_plan_snapshot()
        order_sigs, counts, sampled = self._SummaryCounts
        rep_ = {sig: self._summary_rep[sig] for sig in order_sigs if sig in self._summary_rep}
        sig_of = {id(t): sig for sig, (_src, _kind, t) in rep_.items()}
        good = {"audio": [t for src, kind, t in rep_.values() if src == 0 and kind == "audio"],
                "subs": [t for src, kind, t in rep_.values() if src == 0 and kind == "subs"]}
        bad = {"audio": [t for src, kind, t in rep_.values() if src == 1 and kind == "audio"],
               "subs": [t for src, kind, t in rep_.values() if src == 1 and kind == "subs"]}
        entries = self.plan_build_entries(good, bad, lambda src, kind, t: self.batch_track_summary_state.get(sig_of[id(t)], True),
                                          key_of=lambda src, kind, t: sig_of[id(t)])
        snap = self.batch_plan_state or {}
        if snap.get("order"):
            pos = {k: i for i, k in enumerate(snap["order"])}
            ranked = sorted(enumerate(entries), key=lambda p: (0 if p[1]["kind"] == "audio" else 1, pos.get(p[1]["key"], len(pos) + p[0])))
            entries = [e for _, e in ranked]
        for e in entries:
            e.update(snap.get("opts", {}).get(e["key"], {}))
            e["src_text"] += f" {counts.get(e['key'], 0)}/{sampled}"
        self.batch_plan.set_entries(entries, ["video z kvalitních dílů (beze změny)"])
        if self.batch_virtual:
            self.plan_add_virtuals(self.batch_plan, self.batch_virtual, self.batch_virtual_include)
            if snap.get("order"):  # ruční pořadí včetně vytažených stop
                pos = {k: i for i, k in enumerate(snap["order"])}
                kids = list(self.batch_plan.tv.get_children())
                rows = [i for i in kids if i in self.batch_plan.entries]
                ranked = sorted(rows, key=lambda i: (0 if self.batch_plan.entries[i]["kind"] == "audio" else 1,
                                                     pos.get(self.batch_plan.entries[i]["key"], len(pos) + rows.index(i))))
                for n, i in enumerate(ranked):
                    self.batch_plan.tv.move(i, "", len(kids) - len(rows) + n)
            for e in self.batch_plan.get_entries():
                if e.get("virtual"):
                    e.update(snap.get("opts", {}).get(e["key"], {}))
            self.batch_plan.refresh_all()
        if self.batch_analysis:
            self.plan_apply_roles(self.batch_plan, self.batch_analysis, self.batch_plan_include_changed, quiet=True)
        self.batch_plan.modified = bool(snap.get("modified"))

    def toggle_all_summary_tracks(self, state):
        for k in list(self.batch_track_summary_state.keys()):
            self.batch_track_summary_state[k] = state
        for e in self.batch_plan.get_entries():
            self.batch_track_summary_state[e["key"]] = state
            self.batch_plan.set_include(e, state)

    def refresh_batch_tree(self, sel_idx=None):
        self.batch_tree.delete(*self.batch_tree.get_children())
        max_len = max(len(self.batch_good_list), len(self.batch_bad_list))
        for i in range(max_len):
            g_path = self.batch_good_list[i] if i < len(self.batch_good_list) else ""
            b_path = self.batch_bad_list[i] if i < len(self.batch_bad_list) else SKIP_SLOT_LABEL

            g_name = os.path.basename(g_path) if g_path else "--- CHYBÍ KVALITNÍ ZDROJ ---"
            b_name = os.path.basename(b_path) if (b_path and b_path != SKIP_SLOT_LABEL) else SKIP_SLOT_LABEL

            if i in self.batch_status_map:
                status = self.batch_status_map[i]
            elif not g_path or b_path == SKIP_SLOT_LABEL:
                status = "⏭️ Duplikát (Přeskočí se)" if (g_path and is_duplicate_filename(g_name)) else "⏭️ Přeskočí se"
            else:
                eg, eb = extract_episode_key(g_name), extract_episode_key(b_name)
                tg, tb = extract_clean_episode_title(g_name), extract_clean_episode_title(b_name)
                if eg and eb and eg == eb:
                    status = f"✅ S{eg[0]:02d}E{eg[1]:02d} sedí"
                elif tg and tb and (tg == tb or tg in tb or tb in tg):
                    status = "✅ Název dílu sedí"
                elif eg and eb and eg != eb:
                    status = f"⚠️ Pozor: S{eg[0]:02d}E{eg[1]:02d} vs S{eb[0]:02d}E{eb[1]:02d}"
                else:
                    status = "Připraveno"

            item_id = self.batch_tree.insert("", tk.END, values=(i + 1, g_name, b_name, status))
            if sel_idx is not None and i == sel_idx:
                self.batch_tree.selection_set(item_id)
                self.batch_tree.see(item_id)

    def batch_add_good_files(self):
        files = filedialog.askopenfilenames(title="Vyberte KVALITNÍ díly", filetypes=[("MKV Video", "*.mkv")])
        if files:
            self.batch_good_list.extend(sorted(files))
            if not self.batch_out_dir_var.get():
                self.batch_out_dir_var.set(os.path.join(os.path.dirname(files[0]), "SYNC_OUT"))
            if self.batch_bad_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_add_good_folder(self):
        folder = filedialog.askdirectory(title="Vyberte složku s KVALITNÍMI díly")
        if folder:
            files = sorted([str(p) for p in Path(folder).rglob("*.mkv")])
            self.batch_good_list.extend(files)
            if not self.batch_out_dir_var.get():
                self.batch_out_dir_var.set(os.path.join(folder, "SYNC_OUT"))
            if self.batch_bad_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_add_bad_files(self):
        files = filedialog.askopenfilenames(title="Vyberte DABOVANÉ díly", filetypes=[("MKV Video", "*.mkv")])
        if files:
            self.batch_bad_list.extend(sorted(files))
            if self.batch_good_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_add_bad_folder(self):
        folder = filedialog.askdirectory(title="Vyberte složku s DABOVANÝMI díly")
        if folder:
            files = sorted([str(p) for p in Path(folder).rglob("*.mkv")])
            self.batch_bad_list.extend(files)
            if self.batch_good_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_clear_good(self):
        self.batch_good_list.clear()
        self.batch_status_map.clear()
        self.refresh_batch_tree()

    def batch_clear_bad(self):
        self.batch_bad_list.clear()
        self.batch_status_map.clear()
        self.refresh_batch_tree()

    def get_selected_batch_index(self):
        sel = self.batch_tree.selection()
        if not sel:
            return None
        vals = self.batch_tree.item(sel[0], "values")
        return int(vals[0]) - 1

    def batch_insert_skip_slot(self):
        idx = self.get_selected_batch_index()
        self.batch_status_map.clear()
        if idx is None:
            self.batch_bad_list.append(SKIP_SLOT_LABEL)
            idx = len(self.batch_bad_list) - 1
        else:
            while len(self.batch_bad_list) < idx:
                self.batch_bad_list.append(SKIP_SLOT_LABEL)
            self.batch_bad_list.insert(idx, SKIP_SLOT_LABEL)
        self.refresh_batch_tree(idx)

    def batch_move_bad(self, direction):
        idx = self.get_selected_batch_index()
        if idx is None or idx >= len(self.batch_bad_list):
            return
        new_idx = idx + direction
        if 0 <= new_idx < len(self.batch_bad_list):
            self.batch_status_map.clear()
            self.batch_bad_list[idx], self.batch_bad_list[new_idx] = self.batch_bad_list[new_idx], self.batch_bad_list[idx]
            self.refresh_batch_tree(new_idx)

    def batch_remove_selected_row(self):
        idx = self.get_selected_batch_index()
        if idx is None:
            return
        self.batch_status_map.clear()
        if idx < len(self.batch_bad_list):
            self.batch_bad_list.pop(idx)
        self.refresh_batch_tree(min(idx, len(self.batch_bad_list) - 1) if self.batch_bad_list else None)

    def batch_auto_pair_sxxexx(self, silent=False):
        if not self.batch_good_list or not self.batch_bad_list:
            if not silent:
                messagebox.showinfo("Info", "Nejprve načtěte soubory do obou sloupců.", parent=self.root)
            return

        self.batch_status_map.clear()
        real_bad_files = [f for f in self.batch_bad_list if f != SKIP_SLOT_LABEL]
        bad_by_key, bad_by_title = {}, {}
        available_bad = set(real_bad_files)

        sorted_bad = sorted(real_bad_files, key=lambda x: (is_duplicate_filename(x), x))
        for f in sorted_bad:
            k = extract_episode_key(f)
            if k and k not in bad_by_key:
                bad_by_key[k] = f
            t = extract_clean_episode_title(f)
            if t and t not in bad_by_title:
                bad_by_title[t] = f

        new_bad_list = [SKIP_SLOT_LABEL] * len(self.batch_good_list)
        matched_count, dup_skipped = 0, 0

        for i, g_file in enumerate(self.batch_good_list):
            if is_duplicate_filename(g_file):
                dup_skipped += 1
                continue
            g_key = extract_episode_key(g_file)
            g_title = extract_clean_episode_title(g_file)

            if g_title and g_title in bad_by_title and bad_by_title[g_title] in available_bad:
                chosen = bad_by_title[g_title]
                new_bad_list[i] = chosen
                available_bad.remove(chosen)
                matched_count += 1
            elif g_key and g_key in bad_by_key and bad_by_key[g_key] in available_bad:
                chosen = bad_by_key[g_key]
                new_bad_list[i] = chosen
                available_bad.remove(chosen)
                matched_count += 1

        for i, g_file in enumerate(self.batch_good_list):
            if new_bad_list[i] != SKIP_SLOT_LABEL or is_duplicate_filename(g_file):
                continue
            g_title = extract_clean_episode_title(g_file)
            if not g_title:
                continue
            for b_f in list(available_bad):
                b_title = extract_clean_episode_title(b_f)
                if b_title and (g_title == b_title or (len(g_title) > 5 and g_title in b_title) or (len(b_title) > 5 and b_title in g_title)):
                    new_bad_list[i] = b_f
                    available_bad.remove(b_f)
                    matched_count += 1
                    break

        for leftover in sorted(available_bad):
            new_bad_list.append(leftover)

        self.batch_bad_list = new_bad_list
        self.refresh_batch_tree()
        self.scan_batch_tracks_summary()
        self.log(f"🤖 Automatické spárování: Spárováno {matched_count} z {len(self.batch_good_list)} dílů (přeskočeno duplikátů: {dup_skipped}).")

    def batch_save_project(self):
        if not self.batch_good_list and not self.batch_bad_list:
            return
        path = filedialog.asksaveasfilename(title="Uložit rozpracovanou dávku", defaultextension=".json", filetypes=[("JSON Projekt", "*.json")], parent=self.root)
        if path:
            data = {
                "good_list": self.batch_good_list,
                "bad_list": self.batch_bad_list,
                "status_map": {str(k): v for k, v in self.batch_status_map.items()},
                "track_summary_state": self.batch_track_summary_state,
                "plan_state": self.batch_plan_snapshot(),
                "out_dir": self.batch_out_dir_var.get()
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            self.log(f"💾 Fronta dávky uložena do: {os.path.basename(path)}")

    def batch_load_project(self):
        path = filedialog.askopenfilename(title="Načíst rozpracovanou dávku", filetypes=[("JSON Projekt", "*.json")], parent=self.root)
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.batch_good_list = data.get("good_list", [])
            self.batch_bad_list = data.get("bad_list", [])
            self.batch_status_map = {int(k): v for k, v in data.get("status_map", {}).items()}
            self.batch_track_summary_state = data.get("track_summary_state", {})
            self.batch_plan_state = data.get("plan_state", {}) or {}
            if data.get("out_dir"):
                self.batch_out_dir_var.set(data["out_dir"])
            self.refresh_batch_tree()
            self.scan_batch_tracks_summary()
            self.log(f"📂 Fronta dávky načtena ze souboru: {os.path.basename(path)}")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 3: MANUÁLNÍ CHIRURG + KALKULAČKA ZE STŘIHŮ
    # -------------------------------------------------------------------------
    def build_tab_manual(self):
        self.m_file_good, self.m_file_bad = "", ""
        self.m_t_good = {"audio": [], "subs": [], "mkv_v": [0]}
        self.m_t_bad = {"audio": [], "subs": [], "mkv_v": [0]}

        frame_files = tk.Frame(self.tab_manual)
        frame_files.pack(fill="x", padx=10, pady=3)

        fg = tk.LabelFrame(frame_files, text="KVALITNÍ ZDROJ (Základ obrazu - vidíte [DEFAULT])", font=("Arial", 9, "bold"), padx=8, pady=3)
        fg.pack(side="left", fill="both", expand=True, padx=4)
        self.btn_m_good = tk.Button(fg, text="1. Vybrat KVALITNÍ film", command=self.load_manual_good, bg="#d9edf7")
        self.btn_m_good.pack(fill="x", pady=2)
        self.var_m_chap_good = tk.BooleanVar(value=True)
        tk.Checkbutton(fg, text="Ponechat KAPITOLY", variable=self.var_m_chap_good).pack(anchor="w")
        self.lb_m_good_aud = tk.Listbox(fg, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_good_aud.pack(fill="x", pady=1)
        self.lb_m_good_sub = tk.Listbox(fg, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_good_sub.pack(fill="x", pady=1)

        fb = tk.LabelFrame(frame_files, text="ZDROJ DABINGU (Zpožďovaný soubor)", font=("Arial", 9, "bold"), padx=8, pady=3)
        fb.pack(side="right", fill="both", expand=True, padx=4)
        self.btn_m_bad = tk.Button(fb, text="2. Vybrat HORŠÍ film (Dabing)", command=self.load_manual_bad, bg="#f2dede")
        self.btn_m_bad.pack(fill="x", pady=2)
        self.var_m_chap_bad = tk.BooleanVar(value=False)
        tk.Checkbutton(fb, text="Ponechat KAPITOLY", variable=self.var_m_chap_bad).pack(anchor="w")
        self.lb_m_bad_aud = tk.Listbox(fb, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_bad_aud.pack(fill="x", pady=1)
        self.lb_m_bad_sub = tk.Listbox(fb, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_bad_sub.pack(fill="x", pady=1)

        f_calc = tk.LabelFrame(self.tab_manual, text="🧮 KALKULAČKA ZE STŘIHU OBRAZU (Časy stejného momentu z přehrávače - HH:MM:SS.mmm nebo sekundy)", font=("Arial", 9, "bold"), padx=10, pady=4)
        f_calc.pack(fill="x", padx=14, pady=3)

        tk.Label(f_calc, text="Bod 1 (začátek filmu) -> Čas v KVALITNÍM:").grid(row=0, column=0, sticky="e", padx=4, pady=2)
        self.ent_c_g1 = tk.Entry(f_calc, width=15)
        self.ent_c_g1.insert(0, "00:05:00.000")
        self.ent_c_g1.grid(row=0, column=1, padx=4, pady=2)

        tk.Label(f_calc, text="Čas v DABINGU:").grid(row=0, column=2, sticky="e", padx=4, pady=2)
        self.ent_c_b1 = tk.Entry(f_calc, width=15)
        self.ent_c_b1.insert(0, "00:05:00.000")
        self.ent_c_b1.grid(row=0, column=3, padx=4, pady=2)

        tk.Button(f_calc, text="⚡ Spočítat posun z 1 bodu", command=self.calc_from_one_point, bg="#d9edf7").grid(row=0, column=4, padx=8, pady=2)

        tk.Label(f_calc, text="Bod 2 (konec filmu pro tempo) -> KVALITNÍ:").grid(row=1, column=0, sticky="e", padx=4, pady=2)
        self.ent_c_g2 = tk.Entry(f_calc, width=15)
        self.ent_c_g2.grid(row=1, column=1, padx=4, pady=2)

        tk.Label(f_calc, text="Čas v DABINGU:").grid(row=1, column=2, sticky="e", padx=4, pady=2)
        self.ent_c_b2 = tk.Entry(f_calc, width=15)
        self.ent_c_b2.grid(row=1, column=3, padx=4, pady=2)

        tk.Button(f_calc, text="🔥 Spočítat POSUN i TEMPO ze 2 bodů", command=self.calc_from_two_points, bg="#fcf8e3").grid(row=1, column=4, padx=8, pady=2)

        f_man = tk.LabelFrame(self.tab_manual, text="MANUÁLNÍ PARAMETRY CHIRURGA", font=("Arial", 9, "bold"), padx=10, pady=4)
        f_man.pack(fill="x", padx=14, pady=3)

        tk.Label(f_man, text="Posun zvuku v milisekundách (1 s = 1000 ms):").grid(row=0, column=0, sticky="e", pady=2)
        self.ent_m_delay = tk.Entry(f_man, width=15, font=("Arial", 10, "bold"))
        self.ent_m_delay.insert(0, "0")
        self.ent_m_delay.grid(row=0, column=1, sticky="w", padx=8)
        tk.Label(f_man, text="(Kladné = zpozdit dabing, Záporné = posunout dabing dopředu)").grid(row=0, column=2, sticky="w")

        tk.Label(f_man, text="Původní FPS (Snímkování dabingu):").grid(row=1, column=0, sticky="e", pady=2)
        self.ent_m_fps_src = tk.Entry(f_man, width=15, font=("Arial", 10))
        self.ent_m_fps_src.insert(0, "25.000")
        self.ent_m_fps_src.grid(row=1, column=1, sticky="w", padx=8)

        tk.Label(f_man, text="Cílové FPS (Snímkování kvalitního obrazu):").grid(row=2, column=0, sticky="e", pady=2)
        self.ent_m_fps_tgt = tk.Entry(f_man, width=15, font=("Arial", 10))
        self.ent_m_fps_tgt.insert(0, "23.976")
        self.ent_m_fps_tgt.grid(row=2, column=1, sticky="w", padx=8)

        tk.Button(f_man, text="👁️ Zkusit najít posun Optickým radarem střihů v obraze", command=self.run_optical_helper_for_manual, bg="#e6ccff").grid(row=1, column=2, rowspan=2, padx=10, sticky="w")

        self.create_postprocess_bar(self.tab_manual)

        self.btn_m_start = tk.Button(self.tab_manual, text="🚀 SPUSTIT MANUÁLNÍHO CHIRURGA", command=self.start_manual_sync, bg="green", fg="white", font=("Arial", 11, "bold"), cursor="hand2")
        self.btn_m_start.pack(pady=4, ipadx=15, ipady=2)

    def load_manual_good(self):
        path = filedialog.askopenfilename(title="Vyberte KVALITNÍ film", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.m_file_good = path
            self.btn_m_good.config(text=f"Kvalitní: {os.path.basename(path)}")
            self.m_t_good = self.get_tracks(path)
            self.lb_m_good_aud.delete(0, tk.END)
            for i, t in enumerate(self.m_t_good['audio']):
                self.lb_m_good_aud.insert(tk.END, t['label'])
                if not t.get('is_ad', 0):
                    self.lb_m_good_aud.select_set(i)
            self.lb_m_good_sub.delete(0, tk.END)
            for i, t in enumerate(self.m_t_good['subs']):
                self.lb_m_good_sub.insert(tk.END, t['label'])
                self.lb_m_good_sub.select_set(i)
            fps = self.get_video_fps(path)
            if fps:
                self.ent_m_fps_tgt.delete(0, tk.END)
                self.ent_m_fps_tgt.insert(0, f"{fps:.3f}")
                self.log(f"🎬 Chirurg: Detekováno cílové FPS (Kvalitní zdroj): {fps:.3f}")

    def load_manual_bad(self):
        path = filedialog.askopenfilename(title="Vyberte ZDROJ DABINGU", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.m_file_bad = path
            self.btn_m_bad.config(text=f"Dabing: {os.path.basename(path)}")
            self.m_t_bad = self.get_tracks(path)
            self.lb_m_bad_aud.delete(0, tk.END)
            for i, t in enumerate(self.m_t_bad['audio']):
                self.lb_m_bad_aud.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo'] and not t.get('is_ad', 0):
                    self.lb_m_bad_aud.select_set(i)
            self.lb_m_bad_sub.delete(0, tk.END)
            for i, t in enumerate(self.m_t_bad['subs']):
                self.lb_m_bad_sub.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo']:
                    self.lb_m_bad_sub.select_set(i)
            fps = self.get_video_fps(path)
            if fps:
                self.ent_m_fps_src.delete(0, tk.END)
                self.ent_m_fps_src.insert(0, f"{fps:.3f}")
                self.log(f"📼 Chirurg: Detekováno původní FPS (Zdroj dabingu): {fps:.3f}")

    def calc_from_one_point(self):
        tg1 = parse_timecode_to_sec(self.ent_c_g1.get())
        tb1 = parse_timecode_to_sec(self.ent_c_b1.get())
        fps_src = safe_float(self.ent_m_fps_src.get(), 25.0)
        fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)
        if tg1 is None or tb1 is None or fps_src <= 0 or fps_tgt <= 0:
            messagebox.showerror("Chyba", "Zadejte platné časy Bodu 1 a platná FPS.", parent=self.root)
            return
        tempo = fps_tgt / fps_src
        delay_sec = tg1 - (tb1 / tempo)
        delay_ms = int(round(delay_sec * 1000))
        self.ent_m_delay.delete(0, tk.END)
        self.ent_m_delay.insert(0, str(delay_ms))
        self.log(f"🧮 Kalkulačka (1 bod): Vypočítán přesný počáteční posun: {delay_ms} ms.")

    def calc_from_two_points(self):
        tg1 = parse_timecode_to_sec(self.ent_c_g1.get())
        tb1 = parse_timecode_to_sec(self.ent_c_b1.get())
        tg2 = parse_timecode_to_sec(self.ent_c_g2.get())
        tb2 = parse_timecode_to_sec(self.ent_c_b2.get())
        if None in (tg1, tb1, tg2, tb2) or abs(tg2 - tg1) < 10 or abs(tb2 - tb1) < 10:
            messagebox.showerror("Chyba", "Zadejte platné časy pro Bod 1 i Bod 2 (s rozestupem alespoň 10 s).", parent=self.root)
            return
        tempo = (tb2 - tb1) / (tg2 - tg1)
        delay_sec = tg1 - (tb1 / tempo)
        delay_ms = int(round(delay_sec * 1000))
        fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)
        fps_src = fps_tgt / tempo

        self.ent_m_fps_src.delete(0, tk.END)
        self.ent_m_fps_src.insert(0, f"{fps_src:.4f}")
        self.ent_m_delay.delete(0, tk.END)
        self.ent_m_delay.insert(0, str(delay_ms))
        self.log(f"🔥 Kalkulačka (2 body): Vypočítáno tempo={tempo:.6f} a počáteční posun: {delay_ms} ms.")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 4: AUTO FORCED PGS MUXER (BDSup2Sub)
    # -------------------------------------------------------------------------
    def build_tab_forced(self):
        f_info = tk.LabelFrame(self.tab_forced, text="🔎 Automatická extrakce a muxování CZ PGS Forced titulků (Multi-Track Scan)", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_info.pack(fill="x", padx=15, pady=15)

        tk.Label(f_info, text="Prohledá všechny české PGS titulkové stopy v MKV souboru a vytáhne titulky se značkou forced (vlastní filtr, Java ani BDSup2Sub nejsou potřeba).\nPřed extrakcí provede kontrolu duplicity (zda už v souboru CZ Forced stopa není) a vypíše kompletní průběh do konzole.", justify="left").pack(anchor="w", pady=5)

        btn_row = tk.Frame(f_info)
        btn_row.pack(fill="x", pady=10)
        tk.Button(btn_row, text="📄 Zpracovat JEDEN SOUBOR (.mkv)", command=self.forced_process_single, bg="#d9edf7", font=("Arial", 10, "bold"), width=35, height=2).pack(side="left", padx=10)
        tk.Button(btn_row, text="📂 Zpracovat celou SLOŽKU (Dávka)", command=self.forced_process_folder, bg="#fcf8e3", font=("Arial", 10, "bold"), width=35, height=2).pack(side="left", padx=10)

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 5: PŘEVOD ASS/SSA NA SRT & DEDUPLIKACE
    # -------------------------------------------------------------------------
    def build_tab_ass2srt(self):
        f_ass = tk.LabelFrame(self.tab_ass2srt, text="📝 Samostatný převod ASS/SSA titulků na čisté SRT a obsahová deduplikace", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_ass.pack(fill="x", padx=15, pady=15)

        tk.Label(
            f_ass,
            text="1. Najde v MKV všechny titulkové stopy formátu ASS/SSA a převede je na čisté SRT (odstraní vektorové kreslení {\\p1} i tagy {\\...}).\n"
                 "2. Před vložením zkontroluje obsahový otisk všech titulků – pokud už v souboru identické SRT existuje, duplikát nevytvoří.\n"
                 "3. Volitelně odstraní přibalené fonty (--no-attachments) a vyčistí duplicitní titulky se shodným obsahem.",
            justify="left"
        ).pack(anchor="w", pady=5)

        t_row = tk.Frame(f_ass)
        t_row.pack(fill="x", pady=8)
        tk.Label(t_row, text="Cíl (Soubor nebo složka):").pack(side="left", padx=5)
        self.ass_target_var = tk.StringVar()
        tk.Entry(t_row, textvariable=self.ass_target_var, width=65).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(t_row, text="Vybrat Soubor", command=lambda: self.cleaner_browse_into(self.ass_target_var, True)).pack(side="left", padx=3)
        tk.Button(t_row, text="Vybrat Složku", command=lambda: self.cleaner_browse_into(self.ass_target_var, False)).pack(side="left", padx=3)

        opt_row = tk.Frame(f_ass)
        opt_row.pack(fill="x", pady=4)
        tk.Checkbutton(opt_row, text="Při převodu ASS na SRT odstranit z MKV přibalené fonty (--no-attachments)", variable=self.ass_remove_fonts, command=self.save_config).pack(side="left", padx=5)

        btn_row = tk.Frame(f_ass)
        btn_row.pack(fill="x", pady=10)
        self.btn_ass_start = tk.Button(btn_row, text="📝 PŘEVÉST ASS/SSA NA SRT (+ DEDUPLIKACE)", command=lambda: self.start_ass_or_dedup_pipeline(do_ass=True, do_dedup=True), bg="green", fg="white", font=("Arial", 10, "bold"), height=2)
        self.btn_ass_start.pack(side="left", padx=8, expand=True, fill="x")

        self.btn_dedup_only = tk.Button(btn_row, text="🛡️ POUZE ZKONTROLOVAT A ODSTRANIT DUPLICITNÍ TITULKY", command=lambda: self.start_ass_or_dedup_pipeline(do_ass=False, do_dedup=True), bg="#d9edf7", font=("Arial", 10, "bold"), height=2)
        self.btn_dedup_only.pack(side="left", padx=8, expand=True, fill="x")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 6: 🧼 ČISTIČ BORDELU (METADATA, PŘÍLOHY, DEFAULT), AC3 FALLBACK & INTEGRITA
    # -------------------------------------------------------------------------
    def build_tab_junk(self):
        f_junk = tk.LabelFrame(self.tab_junk, text="🧼 Hromadný Čistič Bordelu (In-Place mkvpropedit), Generátor AC3/EAC3 Fallbacku & Kontrola Integrity", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_junk.pack(fill="x", padx=15, pady=15)

        tk.Label(
            f_junk,
            text="• Bleskový In-Place čistič (mkvpropedit - 0,1s na soubor bez přepisování dat): Smaže globální Title v hlavičce (reklamy), vymaže XML tagy,\n"
                 "  odstraní přibalené obrázky (cover.jpg, .png), NFO a nepotřebné fonty (pokud soubor neobsahuje ASS/SSA) a volitelně vypne Default příznaky.\n"
                 "• Generátor AC3/EAC3 Fallbacku: Vytvoří kompatibilní 5.1 stopu (640k AC3 / 480k EAC3 / 448k AC3) z bezztrátového audia (TrueHD, DTS-HD MA, FLAC, PCM).\n"
                 "• Kontrola integrity (Stream Contract Verifier): Ověří čitelnost videa, počet zvukových stop a délku souborů v celé složce.",
            justify="left"
        ).pack(anchor="w", pady=5)

        t_row = tk.Frame(f_junk)
        t_row.pack(fill="x", pady=8)
        tk.Label(t_row, text="Cíl (Soubor nebo celá složka filmů/seriálů):").pack(side="left", padx=5)
        self.junk_target_var = tk.StringVar()
        tk.Entry(t_row, textvariable=self.junk_target_var, width=60).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(t_row, text="Vybrat Soubor", command=lambda: self.cleaner_browse_into(self.junk_target_var, True)).pack(side="left", padx=3)
        tk.Button(t_row, text="Vybrat Složku", command=lambda: self.cleaner_browse_into(self.junk_target_var, False)).pack(side="left", padx=3)

        chk_row = tk.LabelFrame(f_junk, text="Volby pro Bleskový čistič hlaviček a příloh (mkvpropedit)", padx=10, pady=6)
        chk_row.pack(fill="x", pady=6)
        tk.Checkbutton(chk_row, text="Smazat globální Title v hlavičce MKV", variable=self.junk_clear_title, command=self.save_config).pack(side="left", padx=6)
        tk.Checkbutton(chk_row, text="Vyčistit tagy (ponechá ENCODING_*, AUDIO_SYNC_*, SUB_SYNC_* a statistiky stop)", variable=self.junk_clear_tags, command=self.save_config).pack(side="left", padx=6)
        tk.Checkbutton(chk_row, text="Smazat přílohy (obrázky, covery, nepotřebné fonty)", variable=self.junk_clear_attachments, command=self.save_config).pack(side="left", padx=6)
        tk.Checkbutton(chk_row, text="Vypnout příznak Default u všech zvuků a titulků", variable=self.junk_clear_default_flags, command=self.save_config).pack(side="left", padx=6)

        ac3_row = tk.Frame(f_junk)
        ac3_row.pack(fill="x", pady=4)
        tk.Label(ac3_row, text="Kvalita a formát pro generování AC3/EAC3 fallback stopy z bezztrátového audia:").pack(side="left", padx=5)
        cb_fb = ttk.Combobox(ac3_row, textvariable=self.ac3_fallback_mode, values=["640k (AC3)", "480k (EAC3)", "448k (AC3)"], width=15, state="readonly")
        cb_fb.pack(side="left", padx=5)
        cb_fb.bind("<<ComboboxSelected>>", self.save_config)

        btn_row = tk.Frame(f_junk)
        btn_row.pack(fill="x", pady=10)
        self.btn_junk_clean = tk.Button(btn_row, text="🧼 SPUSTIT BLESKOVÝ ČISTIČ BORDELU (IN-PLACE)", command=lambda: self.start_junk_pipeline(do_clean=True, do_ac3=False, do_verify=False), bg="green", fg="white", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_clean.pack(side="left", padx=5, expand=True, fill="x")

        self.btn_junk_ac3 = tk.Button(btn_row, text="🔊 VYGENEROVAT AC3/EAC3 FALLBACK STOPY", command=lambda: self.start_junk_pipeline(do_clean=False, do_ac3=True, do_verify=True), bg="#fcf8e3", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_ac3.pack(side="left", padx=5, expand=True, fill="x")

        self.btn_junk_verify = tk.Button(btn_row, text="✅ ZKONTROLOVAT INTEGRITU SOUBORŮ", command=lambda: self.start_junk_pipeline(do_clean=False, do_ac3=False, do_verify=True), bg="#d9edf7", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_verify.pack(side="left", padx=5, expand=True, fill="x")

        self.btn_junk_style = tk.Button(f_junk, text="🎨 POUŽÍT MOJE ZVYKLOSTI (pořadí zvuku, názvy stop, Default vypnutý; nastavení v záložce 10)", command=lambda: self.start_junk_pipeline(do_clean=False, do_ac3=False, do_verify=False, do_style=True), bg="#e6ccff", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_style.pack(fill="x", padx=5, pady=(0, 6))

    def start_junk_pipeline(self, do_clean=True, do_ac3=False, do_verify=False, do_style=False):
        target = self.junk_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Zvolte platný soubor nebo složku!", parent=self.root)
            return
        self.save_config()
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_junk_clean.config(state="disabled")
        self.btn_junk_ac3.config(state="disabled")
        self.btn_junk_verify.config(state="disabled")
        self.btn_junk_style.config(state="disabled")

        def _worker():
            try:
                files = [target] if (os.path.isfile(target) and target.lower().endswith('.mkv')) else sorted([str(p) for p in Path(target).rglob("*.mkv")])
                total = len(files)
                for i, f in enumerate(files, 1):
                    if self.cancel_flag:
                        raise CancelException()
                    self.progress_var.set(((i - 1) / max(1, total)) * 100)
                    if do_clean:
                        self.clean_junk_in_mkv(
                            f,
                            clear_title=self.junk_clear_title.get(),
                            clear_tags=self.junk_clear_tags.get(),
                            clear_attachments=self.junk_clear_attachments.get(),
                            clear_default_flags=self.junk_clear_default_flags.get()
                        )
                    if do_ac3:
                        self.generate_ac3_fallback_in_mkv(f)
                    if do_style or (do_clean and self.style_enabled.get()):
                        self.apply_house_style(f)
                    if do_verify:
                        self.verify_mkv_integrity(f)
                self.progress_var.set(100)
                self.log("\n🏁 Hromadná operace dokončena.")
            except CancelException:
                self.log("🛑 Operace přerušena.")
            finally:
                self.root.after(0, lambda: self.btn_junk_clean.config(state="normal"))
                self.root.after(0, lambda: self.btn_junk_ac3.config(state="normal"))
                self.root.after(0, lambda: self.btn_junk_verify.config(state="normal"))
                self.root.after(0, lambda: self.btn_junk_style.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    def cleaner_browse_into(self, var, is_file):
        p = filedialog.askopenfilename(title="Vyberte MKV soubor", filetypes=[("MKV Video", "*.mkv")]) if is_file else filedialog.askdirectory(title="Vyberte složku s MKV soubory")
        if p:
            var.set(os.path.normpath(p))

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 7: KOMENTÁŘE A POPIS PRO NEVIDOMÉ (AD)
    # -------------------------------------------------------------------------
    def build_tab_roles(self):
        self.roles_items = {}
        f_top = tk.LabelFrame(self.tab_roles, text="🎙️ Komentáře a popis pro nevidomé (AD): rozpoznání, kontrola označení, odstranění",
                              font=("Arial", 10, "bold"), padx=12, pady=6)
        f_top.pack(fill="x", padx=12, pady=6)
        tk.Label(f_top, justify="left", text=(
            "Každá další zvuková stopa stejného jazyka se poslechem porovná s hlavní stopou (8 úseků po 40 s):\n"
            "   • stejný mix = jiný formát, fallback nebo downmix\n"
            "   • popis pro nevidomé = stejný film + řeč navíc v pauzách\n"
            "   • komentář = film potlačený a přes něj mluví někdo jiný\n"
            "Upozorní i na stopy, kde název nebo příznak nesouhlasí se zvukem. Nic se nemaže samo: návrhy jsou předem zaškrtnuté\n"
            "(klik na ☐ / ☑ nebo mezerník) a smažou se až tlačítkem dole po potvrzení.")).pack(anchor="w")
        row = tk.Frame(f_top)
        row.pack(fill="x", pady=4)
        tk.Label(row, text="Cíl (soubor nebo složka):").pack(side="left")
        self.roles_target_var = tk.StringVar()
        tk.Entry(row, textvariable=self.roles_target_var, width=60).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(row, text="Vybrat soubor", command=lambda: self.cleaner_browse_into(self.roles_target_var, True)).pack(side="left", padx=3)
        tk.Button(row, text="Vybrat složku", command=lambda: self.cleaner_browse_into(self.roles_target_var, False)).pack(side="left", padx=3)
        r2 = tk.Frame(f_top)
        r2.pack(fill="x")
        self.roles_audio_var = tk.BooleanVar(value=True)
        self.roles_only_issues_var = tk.BooleanVar(value=False)
        tk.Checkbutton(r2, variable=self.roles_audio_var,
                       text="Ověřit poslechem (zhruba 1 minuta na film; bez toho jen podle názvů a příznaků)").pack(side="left")
        tk.Checkbutton(r2, variable=self.roles_only_issues_var, text="Vypsat jen filmy s nálezem").pack(side="left", padx=12)
        self.btn_roles_scan = tk.Button(r2, text="🔍 ANALYZOVAT", command=self.start_roles_scan, bg="green", fg="white",
                                        font=("Arial", 10, "bold"), cursor="hand2")
        self.btn_roles_scan.pack(side="right", ipadx=10)

        f_list = tk.Frame(self.tab_roles)
        f_list.pack(fill="both", expand=True, padx=12, pady=2)
        cols = ("track", "fmt", "title", "verdict", "conf", "why")
        self.tv_roles = ttk.Treeview(f_list, columns=cols, show="tree headings", height=11, selectmode="browse")
        self.tv_roles.heading("#0", text="Soubor / smazat")
        self.tv_roles.column("#0", width=230, stretch=False)
        for c, t, w in (("track", "Stopa", 70), ("fmt", "Formát", 120), ("title", "Název stopy", 170),
                        ("verdict", "Výsledek", 200), ("conf", "Jistota", 80), ("why", "Proč", 520)):
            self.tv_roles.heading(c, text=t, anchor="w")
            self.tv_roles.column(c, width=w, stretch=(c == "why"), anchor="w")
        ysb = ttk.Scrollbar(f_list, orient="vertical", command=self.tv_roles.yview)
        xsb = ttk.Scrollbar(f_list, orient="horizontal", command=self.tv_roles.xview)
        self.tv_roles.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.tv_roles.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        f_list.rowconfigure(0, weight=1)
        f_list.columnconfigure(0, weight=1)
        self.tv_roles.tag_configure("file", font=("Arial", 9, "bold"))
        self.tv_roles.tag_configure("propose", background="#f8d7da")
        self.tv_roles.tag_configure("mismatch", background="#fff3cd")
        self.tv_roles.tag_configure("main", background="#d4edda")
        self.tv_roles.tag_configure("same", foreground="#666666")
        self.tv_roles.bind("<Button-1>", self.roles_on_click)
        self.tv_roles.bind("<space>", self.roles_on_space)

        f_act = tk.Frame(self.tab_roles)
        f_act.pack(fill="x", padx=12, pady=4)
        tk.Label(f_act, justify="left", fg="#555555", text=(
            "Červeně = návrh ke smazání (komentář / AD) · žlutě = nesoulad názvu a zvuku · zeleně = hlavní stopa jazyka · šedě = stejný mix.")).pack(anchor="w")
        self.roles_inplace_var = tk.BooleanVar(value=False)
        tk.Checkbutton(f_act, variable=self.roles_inplace_var,
                       text="Při odstranění přepsat původní soubor (jinak se vedle něj uloží kopie s koncovkou .bez_komentaru.mkv)").pack(anchor="w")
        btns = tk.Frame(f_act)
        btns.pack(fill="x", pady=3)
        tk.Button(btns, text="☑ Zaškrtnout návrhy", command=lambda: self.roles_set_checks(True)).pack(side="left", padx=2)
        tk.Button(btns, text="☐ Odškrtnout vše", command=lambda: self.roles_set_checks(False)).pack(side="left", padx=2)
        self.btn_roles_delete = tk.Button(btns, text="🗑️ ODSTRANIT ZAŠKRTNUTÉ STOPY", command=self.start_roles_delete,
                                          bg="#d9534f", fg="white", font=("Arial", 10, "bold"), cursor="hand2")
        self.btn_roles_delete.pack(side="right", padx=4, ipadx=8)
        self.btn_roles_flag = tk.Button(btns, text="🏷️ JEN OPRAVIT OZNAČENÍ ZAŠKRTNUTÝCH", command=self.start_roles_flag,
                                        bg="#5bc0de", font=("Arial", 9, "bold"), cursor="hand2")
        self.btn_roles_flag.pack(side="right", padx=4, ipadx=8)

    def roles_on_click(self, event):
        iid = self.tv_roles.identify_row(event.y)
        if iid in self.roles_items and self.tv_roles.identify_column(event.x) == "#0":
            self.roles_toggle(iid)
            return "break"

    def roles_on_space(self, _event):
        iid = self.tv_roles.focus()
        if iid in self.roles_items:
            self.roles_toggle(iid)
        return "break"

    def roles_toggle(self, iid, value=None):
        it = self.roles_items[iid]
        it["checked"] = (not it["checked"]) if value is None else value
        self.tv_roles.item(iid, text=("☑" if it["checked"] else "☐"))

    def roles_set_checks(self, proposals):
        for iid, it in self.roles_items.items():
            self.roles_toggle(iid, it["propose"] if proposals else False)

    def roles_analyze_file(self, mkv_file, use_audio=True, progress=None):
        """Vrátí (zvukové stopy z get_tracks, výsledky podle ffprobe indexu). Výpočet je v jádře (trackforge_core.roles)."""
        tracks = self.get_tracks(mkv_file).get("audio", [])
        if len(tracks) < 2:
            return tracks, {}
        dur = self.get_duration(mkv_file) if use_audio else 0
        try:
            res = tfc_roles.analyze_roles(self.core_ctx(progress=progress), mkv_file, tfc_roles.tracks_from_probe(tracks), dur,
                                          use_audio=use_audio)
        except CoreCancelled:
            raise CancelException()
        return tracks, {i: roles_result_cs(r) for i, r in res.items()}

    def roles_set_busy(self, busy):
        st = "disabled" if busy else "normal"
        for b in (self.btn_roles_scan, self.btn_roles_delete, self.btn_roles_flag):
            b.config(state=st)
        self.btn_global_cancel.config(state="normal" if busy else "disabled")

    def start_roles_scan(self):
        target = self.roles_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Vyberte existující MKV soubor nebo složku.", parent=self.root)
            return
        if os.path.isfile(target):
            files = [target]
        else:
            files = []
            for root_dir, _, names in os.walk(target):
                files += [os.path.join(root_dir, n) for n in sorted(names)
                          if n.lower().endswith(".mkv") and not n.lower().endswith(".bez_komentaru.mkv")]
        if not files:
            messagebox.showerror("Chyba", "Ve složce není žádný MKV soubor.", parent=self.root)
            return
        self.tv_roles.delete(*self.tv_roles.get_children())
        self.roles_items = {}
        use_audio, only_issues = self.roles_audio_var.get(), self.roles_only_issues_var.get()
        self.cancel_flag = False
        self.roles_set_busy(True)

        def _worker():
            found = 0
            try:
                self.log(f"\n🎙️ Komentáře a AD: {len(files)} soubor(ů), {'s poslechem' if use_audio else 'jen podle označení'}")
                for n, f in enumerate(files, 1):
                    if self.cancel_flag:
                        raise CancelException()
                    self.log(f"   [{n}/{len(files)}] {os.path.basename(f)}")
                    try:
                        tracks, res = self.roles_analyze_file(
                            f, use_audio, progress=lambda p, n=n: self.progress_var.set((n - 1 + p) / len(files) * 100))
                    except CancelException:
                        raise
                    except Exception as e:
                        self.log(f"      ❌ {e}")
                        continue
                    hits = [i for i, r in res.items() if r["propose"] or r["mismatch"]]
                    found += 1 if hits else 0
                    for a in tracks:
                        r = res.get(a["idx"])
                        if r and (r["propose"] or r["mismatch"]):
                            self.log(f"      {'🗑️' if r['propose'] else '⚠️'} [{a['idx']}] {a['lang_raw']} {a.get('codec', '')} "
                                     f"{a.get('channels')}ch: {ROLES_TEXT[r['role']]} – {r['reason']}")
                    self.root.after(0, self.roles_add_file, f, tracks, res, only_issues)
                    self.progress_var.set(n / len(files) * 100)
                self.log(f"✅ Hotovo: nález v {found} z {len(files)} souborů.")
            except CancelException:
                self.log("🛑 Analýza přerušena.")
            finally:
                self.root.after(0, lambda: self.roles_set_busy(False))

        threading.Thread(target=_worker, daemon=True).start()

    def roles_add_file(self, mkv_file, tracks, res, only_issues=False):
        hits = [r for r in res.values() if r["propose"] or r["mismatch"]]
        if only_issues and not hits:
            return
        if not res:
            summary = "méně než 2 zvukové stopy"
        elif hits:
            n_del = sum(1 for r in hits if r["propose"])
            n_warn = sum(1 for r in hits if r["mismatch"] and not r["propose"])
            summary = ", ".join(x for x in (f"{n_del}× ke smazání" if n_del else "", f"{n_warn}× nesoulad" if n_warn else "") if x)
        else:
            summary = "bez komentářů a AD"
        pid = self.tv_roles.insert("", "end", text=os.path.basename(mkv_file), values=("", "", "", summary, "", ""),
                                   open=bool(hits), tags=("file",))
        for a in tracks:
            r = res.get(a["idx"])
            if not r:
                continue
            verdict = ROLES_TEXT[r["role"]].upper() if r["propose"] else ROLES_TEXT[r["role"]]
            if r["mismatch"]:
                verdict = "⚠ " + verdict
            tag = "propose" if r["propose"] else "mismatch" if r["mismatch"] else r["role"] if r["role"] in ("main", "same") else ""
            br = int(a.get("bit_rate") or 0)
            fmt = f"{a.get('codec', '')} {a.get('channels')}ch" + (f" {br // 1000}k" if br else "")
            iid = self.tv_roles.insert(pid, "end", text=("☑" if r["propose"] else "☐"),
                                       values=(f"[{a['idx']}] {a['lang_raw']}", fmt, a.get("title_raw", ""), verdict,
                                               r["confidence"], r["reason"]), tags=(tag,) if tag else ())
            self.roles_items[iid] = {"file": mkv_file, "pid": pid, "mkv_id": a["mkv_id"], "idx": a["idx"], "lang": a["lang_raw"],
                                     "role": r["role"], "label": r["label"], "propose": r["propose"], "mismatch": r["mismatch"],
                                     "checked": r["propose"], "desc": f"[{a['idx']}] {a['lang_raw']} {fmt} – {ROLES_TEXT[r['role']]}"}

    def roles_checked_by_file(self):
        by = {}
        for iid, it in self.roles_items.items():
            if it["checked"]:
                by.setdefault(it["file"], []).append(it)
        return by

    def roles_drop_file_rows(self, mkv_file):
        for iid in [i for i, it in self.roles_items.items() if it["file"] == mkv_file]:
            pid = self.roles_items.pop(iid)["pid"]
            if self.tv_roles.exists(pid):
                self.tv_roles.delete(pid)

    def roles_remove_tracks(self, mkv_file, audio_ids, in_place):
        """Bezztrátově odstraní zvukové stopy (mkvmerge ID). Vrací cestu k výsledku."""
        info = self.get_mkvmerge_info(mkv_file)
        if not info:
            raise Exception("Nelze načíst hlavičku MKV (mkvmerge).")
        all_audio = [t["id"] for t in info.get("tracks", []) if t["type"] == "audio"]
        if not set(all_audio) - set(audio_ids):
            raise Exception("Nelze odstranit všechny zvukové stopy souboru.")
        out_final = mkv_file if in_place else os.path.splitext(mkv_file)[0] + ".bez_komentaru.mkv"
        tmp = os.path.join(os.path.dirname(os.path.abspath(mkv_file)), f"_roles_tmp_{uuid.uuid4().hex[:6]}.mkv")
        try:
            self.run_cancellable([self.mkvmerge_var.get(), "-o", tmp, "--audio-tracks",
                                  "!" + ",".join(str(i) for i in sorted(set(audio_ids))), mkv_file])
            if not os.path.exists(tmp) or os.path.getsize(tmp) < 10240:
                raise Exception("mkvmerge nevytvořil výstupní soubor.")
            safe_replace_file(tmp, out_final)
            return out_final
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass

    def start_roles_delete(self):
        by = self.roles_checked_by_file()
        if not by:
            messagebox.showinfo("Nic k odstranění", "Není zaškrtnutá žádná stopa.", parent=self.root)
            return
        in_place = self.roles_inplace_var.get()
        lines = []
        for f, items in by.items():
            lines.append(os.path.basename(f))
            lines += [f"    – {it['desc']}" + ("   ⚠ HLAVNÍ STOPA!" if it["role"] == "main" else "") for it in items]
        text = "\n".join(lines[:30]) + ("\n…" if len(lines) > 30 else "")
        where = "PŘEPÍŠE původní soubory." if in_place else "Výsledek se uloží jako kopie .bez_komentaru.mkv, originál zůstane."
        if not messagebox.askyesno("Odstranit stopy?", f"Odstraní se tyto zvukové stopy:\n\n{text}\n\n{where}\nPokračovat?", parent=self.root):
            return
        self.cancel_flag = False
        self.roles_set_busy(True)

        def _worker():
            try:
                for n, (f, items) in enumerate(by.items(), 1):
                    if self.cancel_flag:
                        raise CancelException()
                    self.log(f"\n🗑️ [{n}/{len(by)}] {os.path.basename(f)}: odstraňuji {len(items)} stop(u)")
                    try:
                        out = self.roles_remove_tracks(f, [it["mkv_id"] for it in items], in_place)
                        if self.style_enabled.get():
                            self.apply_house_style(out)
                        self.log(f"   ✅ {out}")
                        self.root.after(0, self.roles_drop_file_rows, f)
                    except CancelException:
                        raise
                    except Exception as e:
                        self.log(f"   ❌ {e}")
                    self.progress_var.set(n / len(by) * 100)
            except CancelException:
                self.log("🛑 Operace přerušena.")
            finally:
                self.root.after(0, lambda: self.roles_set_busy(False))

        threading.Thread(target=_worker, daemon=True).start()

    def roles_flag_edits(self, it):
        """Úpravy hlavičky pro jednu stopu: komentář / AD dostane příznak, chybně označená stopa ho ztratí."""
        if it["role"] == "commentary":
            return ["--set", "flag-commentary=1", "--set", "flag-visual-impaired=0"], "příznak Komentář"
        if it["role"] == "ad":
            return ["--set", "flag-visual-impaired=1", "--set", "flag-commentary=0"], "příznak Pro nevidomé"
        if it["role"] == "same" and it["label"]:
            return ["--set", "flag-commentary=0", "--set", "flag-visual-impaired=0", "--delete", "name"], "chybné označení odstraněno"
        return None, None

    def start_roles_flag(self):
        by = self.roles_checked_by_file()
        plan = {f: [(it, *self.roles_flag_edits(it)) for it in items] for f, items in by.items()}
        plan = {f: [p for p in ps if p[1]] for f, ps in plan.items()}
        plan = {f: ps for f, ps in plan.items() if ps}
        if not plan:
            messagebox.showinfo("Nic k označení", "Zaškrtněte komentář, popis pro nevidomé nebo chybně označenou stopu.", parent=self.root)
            return
        lines = []
        for f, ps in plan.items():
            lines.append(os.path.basename(f))
            lines += [f"    – {it['desc']} → {what}" for it, _, what in ps]
        text = "\n".join(lines[:30]) + ("\n…" if len(lines) > 30 else "")
        if not messagebox.askyesno("Opravit označení?", f"{text}\n\nZmění se jen hlavička souborů na místě (mkvpropedit, bez remuxu, "
                                                        "stopy zůstanou). Pokračovat?", parent=self.root):
            return
        self.cancel_flag = False
        self.roles_set_busy(True)

        def _worker():
            try:
                for f, ps in plan.items():
                    info = self.get_mkvmerge_info(f)
                    num_of = {t["id"]: t.get("properties", {}).get("number") for t in info.get("tracks", [])}
                    args = []
                    for it, edits, what in ps:
                        num = num_of.get(it["mkv_id"])
                        if num is None:
                            self.log(f"   ⚠️ {os.path.basename(f)}: stopa {it['desc']} nenalezena")
                            continue
                        args += ["--edit", f"track:@{num}"] + edits
                    if args:
                        self.run_cancellable([self.mkvpropedit_var.get(), f] + args)
                        self.log(f"🏷️ {os.path.basename(f)}: " + "; ".join(f"[{it['idx']}] {what}" for it, _, what in ps))
                        for it, _, what in ps:
                            for iid, x in self.roles_items.items():
                                if x is it:
                                    self.root.after(0, lambda iid=iid: self.tv_roles.set(iid, "conf", "✔ označeno"))
            except CancelException:
                self.log("🛑 Operace přerušena.")
            except Exception as e:
                self.log(f"❌ Chyba: {e}")
            finally:
                self.root.after(0, lambda: self.roles_set_busy(False))

        threading.Thread(target=_worker, daemon=True).start()

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 8: FALLBACK STOPY (ruční výběr stop, AC3 / E-AC3, volba datového toku)
    # -------------------------------------------------------------------------
    FB_BITRATES = {"AC3": ["640k", "448k", "384k", "256k", "192k"],
                   "E-AC3": ["1024k", "768k", "640k", "448k", "384k", "256k"]}
    FB_LOSSY_OK = ("ac3", "eac3")

    def build_tab_fallback(self):
        self.fb_file = ""
        self.fb_tracks = []
        f_top = tk.LabelFrame(self.tab_fallback, text="🔊 Záložní (fallback) zvukové stopy: převod vybraných stop do AC3 / E-AC3",
                              font=("Arial", 10, "bold"), padx=12, pady=8)
        f_top.pack(fill="x", padx=12, pady=8)
        tk.Label(f_top, justify="left", text=(
            "Pro přehrávače a zařízení, která neumí DTS, DTS-HD MA, TrueHD, FLAC nebo PCM. Původní stopy zůstanou beze změny,\n"
            "každá nová stopa se vloží hned za svůj zdroj (stejný jazyk, příznak Default vypnutý). AC3 i E-AC3 mají nejvýš 5.1 kanálů,\n"
            "zdroje 6.1 a 7.1 se proto smíchají do 5.1.")).pack(anchor="w")

        row = tk.Frame(f_top)
        row.pack(fill="x", pady=6)
        tk.Button(row, text="📄 Vybrat MKV soubor", command=self.fb_load_file, bg="#d9edf7").pack(side="left")
        self.lbl_fb_file = tk.Label(row, text="(žádný soubor)", anchor="w")
        self.lbl_fb_file.pack(side="left", padx=8, fill="x", expand=True)

        tk.Label(f_top, text="Zvukové stopy (vyberte jednu nebo více, Ctrl / Shift + klik):").pack(anchor="w")
        self.lb_fb = tk.Listbox(f_top, height=8, selectmode=tk.EXTENDED, exportselection=False, font=("Consolas", 9))
        self.lb_fb.pack(fill="x", pady=3)
        sel_row = tk.Frame(f_top)
        sel_row.pack(fill="x")
        tk.Button(sel_row, text="Vybrat automaticky: DTS / bezztrátové stopy jazyků, které ještě nemají AC3",
                  command=self.fb_select_auto).pack(side="left", padx=2)
        tk.Button(sel_row, text="Zrušit výběr", command=lambda: self.lb_fb.selection_clear(0, tk.END)).pack(side="left", padx=2)

        f_opt = tk.LabelFrame(self.tab_fallback, text="Nastavení převodu", padx=12, pady=8)
        f_opt.pack(fill="x", padx=12, pady=4)
        self.fb_codec_var = tk.StringVar(value="AC3")
        self.fb_br_var = tk.StringVar(value="640k")
        self.fb_br2_var = tk.StringVar(value="256k")
        self.fb_layout_var = tk.StringVar(value="Zachovat (max 5.1)")
        self.fb_title_var = tk.StringVar(value="")
        self.fb_inplace_var = tk.BooleanVar(value=False)

        r1 = tk.Frame(f_opt)
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="Formát:").pack(side="left")
        cb_c = ttk.Combobox(r1, textvariable=self.fb_codec_var, values=list(self.FB_BITRATES), width=8, state="readonly")
        cb_c.pack(side="left", padx=5)
        cb_c.bind("<<ComboboxSelected>>", self.fb_codec_changed)
        tk.Label(r1, text="Datový tok 5.1:").pack(side="left", padx=(15, 0))
        self.cb_fb_br = ttk.Combobox(r1, textvariable=self.fb_br_var, values=self.FB_BITRATES["AC3"], width=8, state="readonly")
        self.cb_fb_br.pack(side="left", padx=5)
        tk.Label(r1, text="Datový tok stereo:").pack(side="left", padx=(15, 0))
        ttk.Combobox(r1, textvariable=self.fb_br2_var, values=["384k", "256k", "224k", "192k"], width=8, state="readonly").pack(side="left", padx=5)
        tk.Label(r1, text="Kanály:").pack(side="left", padx=(15, 0))
        ttk.Combobox(r1, textvariable=self.fb_layout_var, values=["Zachovat (max 5.1)", "Stereo 2.0 (downmix)"],
                     width=20, state="readonly").pack(side="left", padx=5)

        r2 = tk.Frame(f_opt)
        r2.pack(fill="x", pady=4)
        tk.Label(r2, text="Název nové stopy (prázdné = bez názvu, nebo automaticky podle Nastavení → Moje zvyklosti):").pack(side="left")
        tk.Entry(r2, textvariable=self.fb_title_var, width=40).pack(side="left", padx=5)

        tk.Checkbutton(f_opt, variable=self.fb_inplace_var,
                       text="Přepsat původní soubor (jinak se vedle něj uloží kopie s koncovkou .fallback.mkv)").pack(anchor="w", pady=2)

        self.btn_fb_start = tk.Button(self.tab_fallback, text="🔊 VYTVOŘIT FALLBACK STOPY", command=self.start_fallback,
                                      bg="green", fg="white", font=("Arial", 11, "bold"), cursor="hand2")
        self.btn_fb_start.pack(pady=6, ipadx=15, ipady=2)

    def fb_codec_changed(self, *_):
        vals = self.FB_BITRATES[self.fb_codec_var.get()]
        self.cb_fb_br.config(values=vals)
        if self.fb_br_var.get() not in vals:
            self.fb_br_var.set("640k")

    def fb_load_file(self):
        p = filedialog.askopenfilename(title="Vyberte MKV soubor", filetypes=[("MKV Video", "*.mkv")])
        if not p:
            return
        self.fb_file = os.path.normpath(p)
        self.fb_tracks = self.get_tracks(self.fb_file).get("audio", [])
        self.lbl_fb_file.config(text=os.path.basename(self.fb_file))
        self.lb_fb.delete(0, tk.END)
        for a in self.fb_tracks:
            self.lb_fb.insert(tk.END, a["label"])
        self.log(f"\n🔊 Fallback: načteno {len(self.fb_tracks)} zvukových stop z {os.path.basename(self.fb_file)}")

    def fb_is_candidate(self, a):
        c = a.get("codec", "").lower()
        return c.startswith("dts") or self.is_lossless_or_hd_audio(a)

    def fb_select_auto(self):
        self.lb_fb.selection_clear(0, tk.END)
        have = {a["lang_raw"] for a in self.fb_tracks if a.get("codec", "").lower() in self.FB_LOSSY_OK and not a.get("is_ad")}
        for i, a in enumerate(self.fb_tracks):
            if a.get("is_ad") or a["lang_raw"] in have:
                continue
            if self.fb_is_candidate(a):
                self.lb_fb.selection_set(i)
                have.add(a["lang_raw"])  # jedna záložní stopa na jazyk

    def create_fallback_tracks(self, mkv_file, tracks, codec_label, br_multi, br_stereo, force_stereo, title_tpl, in_place):
        """Převede vybrané stopy do AC3 / E-AC3 a vloží je hned za zdroj. Vrací cestu k výsledku."""
        codec = "eac3" if codec_label == "E-AC3" else "ac3"
        ext = ".eac3" if codec == "eac3" else ".ac3"
        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            raise Exception("Nelze načíst hlavičku MKV (mkvmerge).")
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        out_final = mkv_file if in_place else os.path.splitext(mkv_file)[0] + ".fallback.mkv"
        tmp_mkv = os.path.join(target_dir, f"_fallback_tmp_{uuid.uuid4().hex[:6]}.mkv")
        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        try:
            generated = []
            for n, a in enumerate(tracks, 1):
                if self.cancel_flag:
                    raise CancelException()
                src_ch = int(a.get("channels", 2) or 2)
                out_ch = 2 if (force_stereo or src_ch <= 2) else min(6, src_ch)
                br = br_stereo if out_ch <= 2 else br_multi
                layout = "2.0" if out_ch == 2 else ("1.0" if out_ch == 1 else f"{out_ch - 1}.1")
                auto_name = self.style_names.get() == STYLE_NAMES_OPTIONS[0]
                title = title_tpl.strip() or (f"{codec_label} {layout} {br.rstrip('k')} kb/s" if auto_name else "")
                out_audio = os.path.join(temp_dir, f"fb_{a['mkv_id']}{ext}")
                note = " (downmix)" if out_ch < src_ch else ""
                self.log(f"   -> [{n}/{len(tracks)}] Stopa [{a['idx']}] {a['lang_raw'].upper()} {a['codec']} {src_ch}ch -> {codec_label} {layout} {br}{note}…")
                self.run_cancellable([self.ffmpeg_var.get(), "-y", "-v", "error", "-i", mkv_file, "-map", f"0:{a['idx']}",
                                      "-c:a", codec, "-ac", str(out_ch), "-b:a", br, out_audio])
                if not os.path.exists(out_audio) or os.path.getsize(out_audio) < 1024:
                    raise Exception(f"FFmpeg nevytvořil stopu z [{a['idx']}].")
                generated.append((a, out_audio, title))
                self.progress_var.set(n / max(1, len(tracks)) * 80)

            cmd = [self.mkvmerge_var.get(), "-o", tmp_mkv, mkv_file]
            inp_of = {}
            for k, (a, path, title) in enumerate(generated, 1):
                cmd += ["--language", f"0:{a['lang_raw']}", "--default-track", "0:no"]
                if title:
                    cmd += ["--track-name", f"0:{title}"]
                cmd.append(path)
                inp_of.setdefault(a["mkv_id"], []).append(k)
            order = []
            for tr in mkv_info.get("tracks", []):
                order.append(f"0:{tr['id']}")
                for k in inp_of.get(tr["id"], []):
                    order.append(f"{k}:0")
            cmd += ["--track-order", ",".join(order)]
            self.log("   -> Skládám MKV (mkvmerge, ostatní stopy beze změny)…")
            self.run_cancellable(cmd)
            if not os.path.exists(tmp_mkv) or os.path.getsize(tmp_mkv) < 10240:
                raise Exception("mkvmerge nevytvořil výstupní soubor.")
            safe_replace_file(tmp_mkv, out_final)
            self.progress_var.set(100)
            return out_final
        finally:
            if os.path.exists(tmp_mkv):
                try:
                    os.remove(tmp_mkv)
                except Exception:
                    pass
            shutil.rmtree(temp_dir, ignore_errors=True)

    def start_fallback(self):
        sel = [self.fb_tracks[i] for i in self.lb_fb.curselection()]
        if not self.fb_file or not os.path.exists(self.fb_file):
            messagebox.showerror("Chyba", "Nejdřív vyberte MKV soubor.", parent=self.root)
            return
        if not sel:
            messagebox.showerror("Chyba", "Vyberte aspoň jednu zvukovou stopu.", parent=self.root)
            return
        if self.fb_inplace_var.get() and not messagebox.askyesno(
                "Přepsat originál?", "Původní soubor bude nahrazen verzí se záložními stopami.\nPokračovat?", parent=self.root):
            return
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_fb_start.config(state="disabled")
        args = (self.fb_file, sel, self.fb_codec_var.get(), self.fb_br_var.get(), self.fb_br2_var.get(),
                self.fb_layout_var.get().startswith("Stereo"), self.fb_title_var.get(), self.fb_inplace_var.get())

        def _worker():
            try:
                self.log(f"\n🔊 Vytvářím {len(sel)} fallback stop(u) v {os.path.basename(self.fb_file)}")
                out = self.create_fallback_tracks(*args)
                if self.style_enabled.get():
                    self.apply_house_style(out)
                self.log(f"✅ HOTOVO: {out}")
                self.verify_mkv_integrity(out, expected_dur=None)
            except CancelException:
                self.log("🛑 Operace přerušena.")
            except Exception as e:
                self.log(f"❌ Chyba: {e}")
            finally:
                self.root.after(0, lambda: self.btn_fb_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 9: ČISTIČ PRÁZDNÝCH TITULKŮ
    # -------------------------------------------------------------------------
    # -------------------------------------------------------------------------
    # ZÁLOŽKA 9: JÁDRA DTS – samostatná stopa jádra vedle DTS-HD: analýza a bezztrátové sloučení (trackforge_core.dts)
    # -------------------------------------------------------------------------
    def build_tab_dts(self):
        self.dts_items = {}
        self.dts_report = None
        f_top = tk.LabelFrame(self.tab_dts, text="💾 Jádra DTS: samostatná stopa jádra vedle DTS-HD – analýza a bezztrátové sloučení",
                              font=("Arial", 10, "bold"), padx=12, pady=6)
        f_top.pack(fill="x", padx=12, pady=6)
        tk.Label(f_top, justify="left", text=(
            "DTS-HD MA / HRA v sobě jádro DTS nese. HandBrake nebo MakeMKV z něj umí udělat ještě samostatnou stopu jen s jádrem,\n"
            "takže je jádro v souboru dvakrát. Sloučení tu kopii bezztrátově odstraní – přehrávač, který umí jen DTS, přehraje jádro z DTS-HD.\n"
            "   • Analýza čte jen hlavičky (rychlá): kolik souborů vyhovuje, kolik zabírají a kolik místa se uvolní.\n"
            "   • Před sloučením se soubor celý přečte: samostatné jádro musí být bit po bitu stejné jako jádro uvnitř DTS-HD.\n"
            "     Když se ověří jen některá jádra souboru, odeberou se jen ta. Jádro se stejným zvukem, ale posunuté v čase,\n"
            "     se odebere až po vašem potvrzení. DTS-HD se nikdy neposouvá; kontrolní stopa (jiná stopa téhož jazyka) se jen ukáže pro informaci.\n"
            "   • Výsledek se celý přečte a porovná s originálem (obraz, zvuky, titulky, kapitoly, přílohy, tagy). Nic jiného se nemění.\n"
            "Párování jako v HB Clusteru: stejný jazyk, jádro 5.1 k DTS-HD 5.1 i 7.1, stereo DTS (komentář) se k 5.1 / 7.1 nepáruje.")).pack(anchor="w")
        row = tk.Frame(f_top)
        row.pack(fill="x", pady=4)
        tk.Label(row, text="Cíl (soubor nebo složka):").pack(side="left")
        self.dts_target_var = tk.StringVar()
        tk.Entry(row, textvariable=self.dts_target_var, width=60).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(row, text="Vybrat soubor", command=lambda: self.cleaner_browse_into(self.dts_target_var, True)).pack(side="left", padx=3)
        tk.Button(row, text="Vybrat složku", command=lambda: self.cleaner_browse_into(self.dts_target_var, False)).pack(side="left", padx=3)
        r2 = tk.Frame(f_top)
        r2.pack(fill="x")
        self.dts_recursive_var = tk.BooleanVar(value=True)
        tk.Checkbutton(r2, variable=self.dts_recursive_var, text="Včetně podsložek").pack(side="left")
        self.btn_dts_scan = tk.Button(r2, text="🔍 ANALYZOVAT", command=self.start_dts_scan, bg="green", fg="white",
                                      font=("Arial", 10, "bold"), cursor="hand2")
        self.btn_dts_scan.pack(side="right", ipadx=10)
        self.lbl_dts_summary = tk.Label(f_top, text="Zatím neanalyzováno.", justify="left", fg="#0055aa", font=("Arial", 9, "bold"))
        self.lbl_dts_summary.pack(anchor="w", pady=(4, 0))

        f_list = tk.Frame(self.tab_dts)
        f_list.pack(fill="both", expand=True, padx=12, pady=2)
        cols = ("pairs", "size", "saving", "frames", "state")
        self.tv_dts = ttk.Treeview(f_list, columns=cols, show="tree headings", height=12, selectmode="browse")
        self.tv_dts.heading("#0", text="Soubor / sloučit")
        self.tv_dts.column("#0", width=380, stretch=True)
        for c, t, w in (("pairs", "DTS-HD ← samostatné jádro", 300), ("size", "Velikost", 90), ("saving", "Uvolní se", 90),
                        ("frames", "Rámce", 110), ("state", "Stav", 260)):
            self.tv_dts.heading(c, text=t, anchor="w")
            self.tv_dts.column(c, width=w, stretch=(c == "state"), anchor="w")
        ysb = ttk.Scrollbar(f_list, orient="vertical", command=self.tv_dts.yview)
        xsb = ttk.Scrollbar(f_list, orient="horizontal", command=self.tv_dts.xview)
        self.tv_dts.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.tv_dts.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        f_list.rowconfigure(0, weight=1)
        f_list.columnconfigure(0, weight=1)
        self.tv_dts.tag_configure("done", background="#d4edda")
        self.tv_dts.tag_configure("refused", background="#fff3cd")
        self.tv_dts.tag_configure("error", background="#f8d7da")
        self.tv_dts.tag_configure("waiting", background="#d6e9f8")
        self.tv_dts.tag_configure("warn", foreground="#a05a00")
        self.tv_dts.bind("<Button-1>", self.dts_on_click)
        self.tv_dts.bind("<space>", self.dts_on_space)

        f_act = tk.Frame(self.tab_dts)
        f_act.pack(fill="x", padx=12, pady=4)
        tk.Label(f_act, justify="left", fg="#555555", text=(
            "Rámce: „sedí“ = jádro a DTS-HD mají podle statistik mkvmerge stejný počet rámců; jiný údaj ukáže rozdíl. Rozhodne až důkaz při slučování.\n"
            "Zeleně = sloučeno · žlutě = nesloučeno (důkaz nebo kontrola nepotvrdily přesnou kopii) · červeně = chyba · "
            "modře = posunuté jádro, čeká na potvrzení (vyberte soubor a potvrďte).")).pack(anchor="w")
        self.dts_inplace_var = tk.BooleanVar(value=False)
        tk.Checkbutton(f_act, variable=self.dts_inplace_var,
                       text="Přepsat původní soubory až po úspěšné kontrole (jinak se vedle uloží kopie s koncovkou .dts_slouceno.mkv; "
                            "zdroje a torrenty nepřepisujte)").pack(anchor="w")
        btns = tk.Frame(f_act)
        btns.pack(fill="x", pady=3)
        tk.Button(btns, text="☑ Zaškrtnout vše", command=lambda: self.dts_set_checks(True)).pack(side="left", padx=2)
        tk.Button(btns, text="☐ Odškrtnout vše", command=lambda: self.dts_set_checks(False)).pack(side="left", padx=2)
        tk.Button(btns, text="📄 Uložit protokol analýzy", command=self.dts_save_report).pack(side="left", padx=8)
        self.btn_dts_merge = tk.Button(btns, text="💾 SLOUČIT ZAŠKRTNUTÉ", command=self.start_dts_merge,
                                       bg="#d9534f", fg="white", font=("Arial", 10, "bold"), cursor="hand2")
        self.btn_dts_merge.pack(side="right", padx=4, ipadx=8)
        self.btn_dts_confirm = tk.Button(btns, text="✔ ODEBRAT POSUNUTÉ JÁDRO (vybraný soubor)", command=self.dts_confirm_selected,
                                         bg="#0275d8", fg="white", font=("Arial", 9, "bold"), cursor="hand2")
        self.btn_dts_confirm.pack(side="right", padx=4, ipadx=4)

    def dts_on_click(self, event):
        iid = self.tv_dts.identify_row(event.y)
        if iid in self.dts_items and self.tv_dts.identify_column(event.x) == "#0":
            self.dts_toggle(iid)
            return "break"

    def dts_on_space(self, _event):
        sel = self.tv_dts.selection()
        if sel and sel[0] in self.dts_items:
            self.dts_toggle(sel[0])
        return "break"

    def dts_toggle(self, iid, value=None):
        it = self.dts_items[iid]
        if it.get("done"):
            return
        it["checked"] = (not it["checked"]) if value is None else value
        self.tv_dts.item(iid, text=("☑ " if it["checked"] else "☐ ") + it["name"])

    def dts_set_checks(self, value):
        for iid in self.dts_items:
            self.dts_toggle(iid, value)

    def dts_set_busy(self, busy):
        st = "disabled" if busy else "normal"
        for b in (self.btn_dts_scan, self.btn_dts_merge, self.btn_dts_confirm):
            b.config(state=st)
        self.btn_global_cancel.config(state="normal" if busy else "disabled")

    @staticmethod
    def dts_frames_text(p):
        if p.frames_equal is None:
            return "?"
        if p.frames_equal:
            return "sedí"
        return f"jádro {p.frames_diff:+d}"

    def dts_summary_text(self, tot, seconds):
        fb = tfc_dts.fmt_bytes
        pct = 100.0 * tot["saving"] / tot["bytes_with_pairs"] if tot["bytes_with_pairs"] else 0.0
        pct_txt = f"{pct:.1f}".replace(".", ",")
        txt = (f"Prohledáno {tot['files']} souborů ({fb(tot['bytes'])}) za {seconds:.0f} s · se samostatným jádrem DTS: "
               f"{tot['files_with_pairs']} souborů ({fb(tot['bytes_with_pairs'])}) · uvolní se {fb(tot['saving'])} "
               f"({pct_txt} % jejich velikosti)")
        extra = []
        if tot["frames_mismatch_pairs"]:
            extra.append(f"počet rámců nesedí u {tot['frames_mismatch_pairs']} dvojic")
        if tot["saving_estimated_files"]:
            extra.append(f"u {tot['saving_estimated_files']} souborů odhad z datového toku")
        if tot["truehd_ac3_files"]:
            extra.append(f"jen pro přehled: TrueHD + AC3 v {tot['truehd_ac3_files']} souborech (AC3 {fb(tot['truehd_ac3_bytes'])}, sloučit nejde)")
        if tot["errors"]:
            extra.append(f"nečitelné soubory: {tot['errors']}")
        return txt + ("\n" + " · ".join(extra) if extra else "")

    def start_dts_scan(self):
        target = self.dts_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showwarning("Jádra DTS", "Vyberte soubor nebo složku.", parent=self.root)
            return
        recursive = self.dts_recursive_var.get()
        self.cancel_flag = False
        self.dts_set_busy(True)
        self.tv_dts.delete(*self.tv_dts.get_children())
        self.dts_items = {}
        self.lbl_dts_summary.config(text="⏳ Hledám soubory…")

        def _ev(ev):
            if ev.get("code") == "dts.scan.file" and (ev["i"] % 20 == 0 or ev["i"] == ev["n"]):
                self.root.after(0, lambda i=ev["i"], n=ev["n"]: self.lbl_dts_summary.config(text=f"⏳ Analýza {i} / {n} souborů…"))
            elif ev.get("code") == "dts.scan.file" and ev.get("error"):
                self.log(f"   ⚠️ {os.path.basename(ev['path'])}: nejde přečíst ({ev['error'][:120]})")

        def _worker():
            try:
                self.log(f"\n💾 Jádra DTS – analýza: {target}")
                ctx = self.core_ctx(progress=lambda x: self.progress_var.set(x * 100), on_event=_ev)
                rep = tfc_dts.scan(ctx, [target], recursive=recursive, workers=4)
                self.dts_report = (rep, [target] if os.path.isdir(target) else [])
                tot = rep["totals"]
                summary = self.dts_summary_text(tot, rep["seconds"])
                self.log("   " + summary.replace("\n", "\n   "))

                def _fill():
                    for fs in rep["files"]:
                        if not fs.pairs:
                            continue
                        name = os.path.relpath(fs.path, target) if os.path.isdir(target) else os.path.basename(fs.path)
                        pairs = ", ".join(f"[{p.hd.idx}] {p.hd.profile} {p.hd.channels}ch ← [{p.core.idx}] DTS {p.core.channels}ch {p.core.lang}"
                                          for p in fs.pairs)
                        frames = ", ".join(self.dts_frames_text(p) for p in fs.pairs)
                        saving = tfc_dts.fmt_bytes(fs.saving) + (" (odhad)" if any(p.saving_estimated for p in fs.pairs) else "")
                        warn = any(p.frames_equal is False for p in fs.pairs)
                        iid = self.tv_dts.insert("", "end", text="☑ " + name, values=(pairs, tfc_dts.fmt_bytes(fs.size), saving, frames, "čeká"),
                                                 tags=("warn",) if warn else ())
                        self.dts_items[iid] = {"scan": fs, "checked": True, "name": name, "done": False}
                    self.lbl_dts_summary.config(text=summary)
                self.root.after(0, _fill)
            except CoreCancelled:
                self.log("🛑 Analýza přerušena.")
                self.root.after(0, lambda: self.lbl_dts_summary.config(text="Analýza přerušena."))
            except Exception as e:
                self.log(f"❌ Analýza selhala: {e}")
            finally:
                self.root.after(0, lambda: self.dts_set_busy(False))
                self.root.after(0, lambda: self.progress_var.set(100))

        threading.Thread(target=_worker, daemon=True).start()

    def dts_save_report(self):
        if not self.dts_report:
            messagebox.showinfo("Jádra DTS", "Nejdřív spusťte analýzu.", parent=self.root)
            return
        folder = filedialog.askdirectory(title="Kam uložit protokol (dts_report.md / .csv / .json)?", parent=self.root)
        if not folder:
            return
        rep, roots = self.dts_report
        paths = tfc_dts.write_report(rep, folder, roots=roots)
        self.log(f"📄 Protokol analýzy: {paths['md']}")

    def start_dts_merge(self):
        todo = [(iid, it) for iid, it in self.dts_items.items() if it["checked"] and not it["done"] and not it.get("proposals")]
        if not todo:
            messagebox.showinfo("Jádra DTS", "Není zaškrtnutý žádný soubor ke sloučení (nejdřív spusťte analýzu; soubory, které "
                                "čekají na potvrzení, potvrďte tlačítkem u souboru).", parent=self.root)
            return
        in_place = self.dts_inplace_var.get()
        fb = tfc_dts.fmt_bytes
        total_size = sum(it["scan"].size for _, it in todo)
        total_saving = sum(it["scan"].saving for _, it in todo)
        where = ("PŘEPÍŠE původní soubory – až po úspěšné kontrole výsledku." if in_place else
                 "Výsledek se uloží jako kopie .dts_slouceno.mkv vedle originálu, originál zůstane (místo se uvolní až po jeho smazání).")
        msg = (f"Sloučí se {len(todo)} souborů ({fb(total_size)}), uvolní se přibližně {fb(total_saving)}.\n\n"
               f"Každý soubor se před sloučením i po něm celý přečte a zkontroluje (zhruba 3× čtení a 1× zápis jeho velikosti).\n"
               f"Soubory s posunutým jádrem počkají na potvrzení – nic se v nich nezmění.\n\n"
               f"{where}\nPokračovat?")
        if not messagebox.askyesno("Sloučit jádra DTS?", msg, parent=self.root):
            return
        self._dts_start_worker(todo, in_place, accept=None)

    def dts_confirm_selected(self):
        """Confirmation of the removal of a shifted core for the selected file: the file is read and proven again and the
        core is removed only when the new measurement gives exactly what the user saw."""
        sel = self.tv_dts.selection()
        it = self.dts_items.get(sel[0]) if sel else None
        if not it or not it.get("proposals") or it.get("done"):
            messagebox.showinfo("Jádra DTS", "Vyberte v seznamu soubor ve stavu „čeká na potvrzení“ (modře).", parent=self.root)
            return
        in_place = self.dts_inplace_var.get()
        props = "\n".join("• " + tfc_texts.dts_proposal_text(p, "cs")
                          + "".join(f"\n     {'⚠️' if warn else 'ℹ️'} {txt}" for warn, txt in tfc_texts.dts_proposal_notes(p, "cs"))
                          for p in it["proposals"])
        where = ("Původní soubor se PŘEPÍŠE – až po úspěšné kontrole výsledku." if in_place else
                 "Výsledek se uloží jako kopie .dts_slouceno.mkv vedle originálu, originál zůstane.")
        msg = (f"{it['name']}\n\n{props}\n\nDTS-HD zůstane beze změny; přehrávač, který umí jen DTS, použije jádro uvnitř DTS-HD.\n"
               f"Soubor se znovu celý přečte a ověří; jádro se odebere, jen když nové měření vyjde stejně. Ostatní ověřená jádra souboru se odeberou zároveň.\n\n{where}\nPokračovat?")
        if not messagebox.askyesno("Odebrat posunuté jádro?", msg, parent=self.root):
            return
        self._dts_start_worker([(sel[0], it)], in_place, accept=list(it["proposals"]))

    def _dts_log_result(self, fs, r):
        """Log of one file: the proof, the control track and what was done."""
        fb = tfc_dts.fmt_bytes
        for pr in r.proof:
            edge = (f", navíc na kraji {pr['lead_extra'] + pr['trail_extra']}" if pr["lead_extra"] + pr["trail_extra"] else "")
            line = (f"   🔎 Jádro [{pr['core']}]: {pr['matched']} z {pr['core_frames']} rámců bit po bitu stejných jako v DTS-HD [{pr['hd']}]"
                    f"{edge}{', jiných ' + str(pr['mismatched']) if pr['mismatched'] else ''}")
            if not pr["ok"]:
                if pr.get("verdict") == "core_shifted" and pr.get("shift_ms") is not None:
                    line += f" – stejný zvuk, ale {tfc_texts.dts_shift_text(pr['shift_ms'], 'cs')} než v DTS-HD"
                elif pr.get("verdict") == "core_segments":
                    line += (" – stejný zvuk, posun se mění po částech filmu (proti DTS-HD): "
                             + tfc_texts.dts_segments_text(pr.get("segments"), fs.duration, "cs"))
                elif pr.get("not_found") and pr.get("found_pct", 0) >= 50:
                    line += f" – {pr['not_found']} z jeho rámců v DTS-HD vůbec není"
                elif pr.get("found_pct", 0) >= 99:
                    line += " – stejné rámce, ale časy nesedí a posun není stálý"
                else:
                    line += f" – jiná stopa (v DTS-HD je jen {pr.get('found_pct', 0):.0f} % jeho rámců)"
            self.log(line)
        for w in r.control:
            vals = ""
            if w.get("hd_ms") is not None:
                vals = (f" (DTS-HD {w['hd_ms']:+.1f} ms, jádro {w['core_ms']:+.1f} ms proti ní, {w.get('agree', 0)} míst"
                        + (f", její vlastní posun {w['bias_ms']:+.1f} ms odečten" if w.get("bias_known") else "") + ")").replace(".", ",")
            txt = tfc_texts.dts_control_text(w, "cs")
            self.log(f"   {'⚠️' if w.get('finding') == 'agrees_core' else 'ℹ️'} {txt[0].upper() + txt[1:]}{vals}.")
        if r.default_moved:
            self.log(f"   🏷️ Výchozí stopou je teď DTS-HD [{', '.join(str(i) for i in r.default_moved)}] (předtím samostatné jádro).")
        for p in r.proposals + r.applied:
            for warn, txt in tfc_texts.dts_proposal_notes(p, "cs"):
                if warn and txt != tfc_texts.dts_control_text(p, "cs"):
                    self.log(f"   ⚠️ {txt[0].upper() + txt[1:]}.")
        for a in r.applied:
            self.log(f"   ✔ Po potvrzení odebráno posunuté jádro [{a['core']}] ({tfc_texts.dts_core_shift_text(a, 'cs')}).")
        if r.status == "merged" and r.skipped:
            for sk in r.skipped:
                self.log(f"   ⚠️ Jádro [{sk['core']}] ({sk['lang']}) zůstává: {tfc_texts.dts_reason_text(sk['reason'], 'cs')}"
                         + (f" ({tfc_texts.dts_shift_text(sk['shift_ms'], 'cs')})" if sk.get("shift_ms") is not None else "") + ".")
        if r.status == "merged":
            part = f" {len(r.proof) - len(r.skipped)} z {len(r.proof)} jader" if r.skipped else ""
            self.log(f"   ✅ Sloučeno{part}: {r.out_path} · uvolněno {fb(r.saved)} · {r.seconds:.0f} s")

    def _dts_start_worker(self, todo, in_place, accept=None):
        """Merge of the files in todo [(iid, item)]; accept = the removals the user confirmed (one file)."""
        self.cancel_flag = False
        self.dts_set_busy(True)
        fb = tfc_dts.fmt_bytes

        def _set_state(iid, text, tag=None):
            def _u():
                self.tv_dts.set(iid, "state", text)
                if tag:
                    self.tv_dts.item(iid, tags=(tag,))
            self.root.after(0, _u)

        def _ev(ev):
            if ev.get("code") == "dts.merge.phase":
                self.log(f"   ⏳ {tfc_texts.dts_phase_text(ev['phase'], 'cs')}…")

        def _worker():
            merged = refused = errors = waiting = 0
            saved = 0
            try:
                ctx = self.core_ctx(on_event=_ev)
                for n, (iid, it) in enumerate(todo, 1):
                    if self.cancel_flag:
                        raise CancelException()
                    fs = it["scan"]
                    self.log(f"\n💾 [{n}/{len(todo)}] {os.path.basename(fs.path)} – samostatná jádra: {len(fs.pairs)}, uvolní se ≈ {fb(fs.saving)}"
                             + (" – potvrzené odebrání posunutého jádra" if accept else ""))
                    _set_state(iid, "⏳ probíhá…")
                    try:
                        r = tfc_dts.merge_file(ctx, fs.path, in_place=in_place, pairs=fs.pairs, accept_shifted=accept or False)
                    except CoreCancelled:
                        raise CancelException()
                    self._dts_log_result(fs, r)
                    if r.status == "merged":
                        merged += 1
                        saved += r.saved
                        it["done"] = True
                        it["proposals"] = []
                        part = f" {len(r.proof) - len(r.skipped)} z {len(r.proof)} jader" if r.skipped else ""
                        _set_state(iid, f"✔ sloučeno{part}, −{fb(r.saved)}", "done")
                    elif r.status == "waiting":
                        waiting += 1
                        it["proposals"] = list(r.proposals)
                        txt = "; ".join(tfc_texts.dts_proposal_text(p, "cs") for p in r.proposals)
                        if accept:
                            self.log("   ⏸ Nové měření vyšlo jinak než to, které jste potvrdili – nic se nezměnilo, potvrďte znovu.")
                        else:
                            self.log(f"   ⏸ Čeká na potvrzení (vyberte soubor a „Odebrat posunuté jádro“): {txt}")
                        _set_state(iid, f"⏸ čeká na potvrzení: {txt}", "waiting")
                    elif r.status == "nothing":
                        it["done"] = True
                        self.log("   – Nic ke sloučení.")
                        _set_state(iid, "nic ke sloučení")
                    elif r.status == "refused":
                        refused += 1
                        why = tfc_texts.dts_reason_text(r.reason, "cs")
                        detail = "" if r.reason == "core_differs" else (f" ({r.detail[:200]})" if r.detail else "")
                        self.log(f"   ⛔ Nesloučeno: {why}{detail} – originál beze změny.")
                        _set_state(iid, f"nesloučeno: {why}", "refused")
                    else:
                        errors += 1
                        why = tfc_texts.dts_reason_text(r.reason, "cs")
                        self.log(f"   ❌ Chyba: {why}" + (f" ({r.detail[:200]})" if r.detail else "") + " – originál beze změny.")
                        _set_state(iid, f"chyba: {why}", "error")
                    self.progress_var.set(n / len(todo) * 100)
            except CancelException:
                self.log("🛑 Slučování přerušeno (rozpracovaný soubor zůstal beze změny).")
            finally:
                self.log(f"\n💾 Jádra DTS: sloučeno {merged} z {len(todo)} souborů, uvolněno {fb(saved)}"
                         + (f"; čeká na potvrzení {waiting}" if waiting else "")
                         + (f"; nesloučeno {refused}" if refused else "") + (f"; chyby {errors}" if errors else "") + ".")
                self.root.after(0, lambda: self.dts_set_busy(False))

        threading.Thread(target=_worker, daemon=True).start()

    def build_tab_cleaner(self):
        f_clean = tk.LabelFrame(self.tab_cleaner, text="🧹 Chytrý čistič prázdných MKV titulků (SRT / ASS / SSA / PGS / VobSub)", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_clean.pack(fill="x", padx=15, pady=15)

        tk.Label(f_clean, text="Analyzuje textové i bitmapové titulky v MKV souborech. Odhalí stopy s nulovou velikostí i stopy obsahující\npouze neviditelné znaky, prázdné HTML/ASS tagy nebo časové kódy bez textu a bezztrátově je odstraní.", justify="left").pack(anchor="w", pady=5)

        t_row = tk.Frame(f_clean)
        t_row.pack(fill="x", pady=10)
        tk.Label(t_row, text="Cíl (Soubor nebo složka):").pack(side="left", padx=5)
        self.cleaner_target_var = tk.StringVar()
        tk.Entry(t_row, textvariable=self.cleaner_target_var, width=65).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(t_row, text="Vybrat Soubor", command=lambda: self.cleaner_browse_into(self.cleaner_target_var, True)).pack(side="left", padx=3)
        tk.Button(t_row, text="Vybrat Složku", command=lambda: self.cleaner_browse_into(self.cleaner_target_var, False)).pack(side="left", padx=3)

        self.btn_cleaner_start = tk.Button(f_clean, text="▶ SPUSTIT ANALÝZU A ČIŠTĚNÍ PRÁZDNÝCH TITULKŮ", command=self.start_cleaner_pipeline, bg="green", fg="white", font=("Arial", 10, "bold"), height=2)
        self.btn_cleaner_start.pack(pady=10, ipadx=20)

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 10: CESTY A NASTAVENÍ
    # -------------------------------------------------------------------------
    def build_tab_settings(self):
        ft = tk.LabelFrame(self.tab_settings, text="🧰 Nástroje FFmpeg a MKVToolNix", font=("Arial", 10, "bold"), padx=15, pady=8)
        ft.pack(fill="x", padx=15, pady=(10, 5))
        tk.Radiobutton(ft, text="Sada TrackForge (doporučeno) – přesné verze vyzkoušené s touto verzí programu, všude stejné výsledky",
                       variable=self.tools_mode, value="set", command=self.tools_mode_changed).pack(anchor="w")
        tk.Radiobutton(ft, text="Moje vlastní nástroje podle cest níže (neověřené)",
                       variable=self.tools_mode, value="own", command=self.tools_mode_changed).pack(anchor="w")
        tk.Checkbutton(ft, text="Chybějící sadu stáhnout automaticky z GitHubu (jednou pro každou sadu, asi 50 MB)",
                       variable=self.tools_auto, command=self.save_config).pack(anchor="w")
        self.lbl_tools = tk.Label(ft, text=self.tools_text(), justify="left", anchor="w", wraplength=1000)
        self.lbl_tools.pack(anchor="w", pady=4)
        r_t = tk.Frame(ft)
        r_t.pack(anchor="w")
        self.btn_tools_get = tk.Button(r_t, text="Stáhnout sadu", command=lambda: self.tools_install(asked=True))
        self.btn_tools_get.pack(side="left", padx=(0, 5))
        self.btn_tools_file = tk.Button(r_t, text="Načíst ze souboru…", command=self.tools_from_file)
        self.btn_tools_file.pack(side="left", padx=5)
        self.btn_tools_stop = tk.Button(r_t, text="Zrušit stahování", state="disabled", command=lambda: setattr(self, "tools_stop", True))
        self.btn_tools_stop.pack(side="left", padx=5)

        fs = tk.LabelFrame(self.tab_settings, text="⚙️ Vlastní cesty (Automaticky ukládáno do trackforge_config.json)", font=("Arial", 10, "bold"), padx=15, pady=6)
        fs.pack(fill="x", padx=15, pady=5)

        items = [
            ("FFmpeg spustitelný soubor:", self.own_tool_vars["ffmpeg"], True),
            ("FFprobe spustitelný soubor:", self.own_tool_vars["ffprobe"], True),
            ("MKVMerge (MKVToolNix):", self.own_tool_vars["mkvmerge"], True),
            ("MKVExtract (MKVToolNix):", self.own_tool_vars["mkvextract"], True),
            ("MKVPropEdit (MKVToolNix - In-Place čistič):", self.own_tool_vars["mkvpropedit"], True),
            ("Cesta k BDSup2Sub.jar (jen záloha, nepovinné):", self.bdsup2sub_var, True),
            ("Lokální TEMP složka (rychlý disk):", self.temp_dir_var, False)
        ]

        for row_idx, (label_txt, var, is_file) in enumerate(items):
            tk.Label(fs, text=label_txt).grid(row=row_idx, column=0, sticky="e", padx=5, pady=2)
            tk.Entry(fs, textvariable=var, width=70).grid(row=row_idx, column=1, padx=5, pady=2, sticky="ew")
            if is_file:
                tk.Button(fs, text="Procházet...", command=lambda v=var: self.browse_file_into(v)).grid(row=row_idx, column=2, padx=5)
            else:
                tk.Button(fs, text="Vybrat složku...", command=lambda v=var: self.browse_dir_into(v)).grid(row=row_idx, column=2, padx=5)

        fs.columnconfigure(1, weight=1)
        tk.Button(fs, text="💾 Uložit nastavení nyní", command=self.save_config_with_feedback, bg="#d9edf7", font=("Arial", 10, "bold")).grid(row=len(items), column=1, pady=6)

        st = tk.LabelFrame(self.tab_settings, text="🎨 Moje zvyklosti pro výsledné MKV (pořadí stop, názvy, příznak Default)", font=("Arial", 10, "bold"), padx=15, pady=10)
        st.pack(fill="x", padx=15, pady=5)
        tk.Checkbutton(st, text="Použít automaticky po každém skládání, po vytvoření fallback stop a v Čističi bordelu",
                       variable=self.style_enabled, command=self.save_config).pack(anchor="w")
        tk.Checkbutton(st, text="Vypnout příznak Default u všech zvukových stop a titulků (preference se nastavují v přehrávači / Plexu)",
                       variable=self.style_clear_default, command=self.save_config).pack(anchor="w")
        tk.Checkbutton(st, text="Smazat globální název souboru (Title v hlavičce MKV)", variable=self.style_clear_title, command=self.save_config).pack(anchor="w")
        r_n = tk.Frame(st)
        r_n.pack(fill="x", pady=3)
        tk.Label(r_n, text="Názvy stop (zvuk i titulky):").pack(side="left")
        cb_n = ttk.Combobox(r_n, textvariable=self.style_names, values=STYLE_NAMES_OPTIONS, width=58, state="readonly")
        cb_n.pack(side="left", padx=5)
        cb_n.bind("<<ComboboxSelected>>", self.save_config)
        r_o = tk.Frame(st)
        r_o.pack(fill="x", pady=3)
        tk.Checkbutton(r_o, text="Seřadit zvukové stopy podle jazyků:", variable=self.style_order, command=self.save_config).pack(side="left")
        e_o = tk.Entry(r_o, textvariable=self.style_order_langs, width=24)
        e_o.pack(side="left", padx=5)
        e_o.bind("<FocusOut>", self.save_config)
        tk.Label(st, fg="#555", justify="left", text="„orig“ = původní jazyk filmu (první zvuková stopa v jiném jazyce, než jsou ostatní v seznamu). Uvnitř jazyka od nejvyššího\n"
                 "datového toku, bezztrátové stopy první, komentáře a stopy pro nevidomé na konec. Ostatní jazyky následují v původním pořadí.").pack(anchor="w", padx=22)
        tk.Label(st, fg="#555", justify="left", text="Příznaky Forced, Hearing impaired, Commentary a Visual impaired se nikdy nemění.").pack(anchor="w", pady=(4, 0))

    def browse_file_into(self, var):
        p = filedialog.askopenfilename()
        if p:
            var.set(os.path.normpath(p))
            self.save_config()

    def browse_dir_into(self, var):
        p = filedialog.askdirectory()
        if p:
            var.set(os.path.normpath(p))
            self.save_config()

    def save_config_with_feedback(self):
        self.save_config()
        self.log("💾 Nastavení a cesty byly úspěšně uloženy do trackforge_config.json.")

    # =========================================================================
    # OBSAHOVÁ DEDUPLIKACE TITULKŮ & PŘEVOD ASS/SSA NA SRT
    # =========================================================================
    def compute_subtitle_fingerprint(self, file_path, stream_idx, codec_name, lang_raw, forced_flag):
        c = codec_name.lower()
        if any(x in c for x in ['srt', 'subrip', 'ass', 'ssa', 'text', 'utf8']):
            cmd = [self.ffmpeg_var.get(), '-v', 'quiet', '-i', file_path, '-map', f'0:{stream_idx}', '-f', 'srt', '-']
            res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
            norm_lines = []
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line or re.match(r'^\d+$', line) or re.match(r'^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->', line):
                    continue
                if re.search(r'\{\\p[1-9]\d*\}', line):
                    continue
                line = re.sub(r'<[^>]+>', '', line)
                line = re.sub(r'\{[^}]*\}', '', line)
                line = re.sub(r'^\s*m\s+-?\d+(\.\d+)?\s+-?\d+(\.\d+)?\s+[lbspc]\s+.*$', '', line)
                line = re.sub(r'\s+', ' ', line).strip().lower()
                if line:
                    norm_lines.append(line)
            joined = "\n".join(norm_lines)
            if not joined:
                return f"EMPTY_TEXT_{stream_idx}"
            h = hashlib.md5(joined.encode('utf-8')).hexdigest()
            return f"TEXT|{lang_raw}|F:{int(bool(forced_flag))}|{h}"
        else:
            cmd = [
                self.ffprobe_var.get(), '-v', 'error', '-select_streams', f'{stream_idx}',
                '-show_entries', 'packet=size', '-of', 'default=noprint_wrappers=1:nokey=1', file_path
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
            sizes = [int(x.strip()) for x in res.stdout.splitlines() if x.strip().isdigit()]
            if not sizes:
                return f"EMPTY_BITMAP_{stream_idx}"
            return f"BITMAP|{lang_raw}|F:{int(bool(forced_flag))}|CNT:{len(sizes)}|SUM:{sum(sizes)}"

    def compute_srt_file_fingerprint(self, srt_path, lang_raw, forced_flag):
        norm_lines = []
        try:
            with open(srt_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line or re.match(r'^\d+$', line) or re.match(r'^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->', line):
                        continue
                    line = re.sub(r'<[^>]+>', '', line)
                    line = re.sub(r'\{[^}]*\}', '', line)
                    line = re.sub(r'\s+', ' ', line).strip().lower()
                    if line:
                        norm_lines.append(line)
        except Exception:
            pass
        joined = "\n".join(norm_lines)
        h = hashlib.md5(joined.encode('utf-8')).hexdigest() if joined else "EMPTY"
        return f"TEXT|{lang_raw}|F:{int(bool(forced_flag))}|{h}"

    def deduplicate_subtitles_in_mkv(self, file_path):
        self.log(f"\n🛡️ Kontrola duplicity titulků: {os.path.basename(file_path)}")
        cmd = [self.ffprobe_var.get(), '-v', 'quiet', '-print_format', 'json', '-show_streams', file_path]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        if res.returncode != 0:
            return
        streams = json.loads(res.stdout).get('streams', [])
        sub_streams = [s for s in streams if s.get('codec_type') == 'subtitle']
        if len(sub_streams) <= 1:
            self.log("   ╰─ Soubor obsahuje nejvýše 1 titulkovou stopu (žádné duplikáty).")
            return

        seen_fingerprints = {}
        to_remove = []

        sorted_subs = sorted(sub_streams, key=lambda s: (1 if s.get('codec_name', '').lower() in ['ass', 'ssa'] else 0, s['index']))

        for s in sorted_subs:
            if self.cancel_flag:
                raise CancelException()
            idx = s['index']
            codec = s.get('codec_name', '')
            tags = {k.lower(): v for k, v in s.get('tags', {}).items()}
            lang = normalize_lang(tags.get('language', 'und'))
            title = tags.get('title', '')
            forced = s.get('disposition', {}).get('forced', 0) or (1 if 'forced' in title.lower() else 0)

            fp = self.compute_subtitle_fingerprint(file_path, idx, codec, lang, forced)
            if fp.startswith("EMPTY_"):
                continue

            if fp in seen_fingerprints:
                kept_idx = seen_fingerprints[fp]
                self.log(f"   ❌ [DUPLIKÁT] Stopa {idx} ({lang.upper()} {codec}) má identický obsah jako stopa {kept_idx} -> Bude odstraněna.")
                to_remove.append(idx)
            else:
                seen_fingerprints[fp] = idx

        if to_remove:
            # Remux přes mkvmerge (dříve FFmpeg, který z obrázkových příloh vyráběl video stopy V_MJPEG)
            id_map = self.ffprobe_sub_index_to_mkv_id(file_path)
            if id_map is None or any(i not in id_map for i in to_remove):
                self.log("   ⚠️ Nelze spárovat titulkové stopy ffprobe a mkvmerge, deduplikaci přeskakuji (soubor beze změny).")
                return
            try:
                ok = self.remux_without_tracks(file_path, drop_sub_ids=[id_map[i] for i in to_remove], tag="dedup")
            except CancelException:
                raise
            except Exception as e:
                ok = False
                self.log(f"   ⚠️ Chyba mkvmerge: {e}")
            if ok:
                self.log(f"   ✨ Deduplikace dokončena: Odstraněno {len(to_remove)} duplicitních titulkových stop.")
            else:
                self.log("   ⚠️ Chyba při ukládání deduplikovaného MKV.")
        else:
            self.log("   ✅ Všechny titulkové stopy jsou unikátní.")

    def convert_ass_file_to_clean_srt(self, file_path, stream_idx, out_srt_path):
        raw_srt = out_srt_path + ".raw.srt"
        cmd = [self.ffmpeg_var.get(), '-y', '-v', 'error', '-i', file_path, '-map', f'0:{stream_idx}', '-c:s', 'srt', raw_srt]
        subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
        if not os.path.exists(raw_srt):
            return False

        with open(raw_srt, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        try:
            os.remove(raw_srt)
        except Exception:
            pass

        blocks = re.split(r'\n\s*\n', content.strip())
        cleaned_blocks = []
        new_idx = 1

        for block in blocks:
            lines = [l.strip() for l in block.splitlines() if l.strip()]
            if len(lines) < 2:
                continue
            tc_line = None
            text_lines = []
            for l in lines:
                if re.match(r'^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}', l):
                    tc_line = l
                elif tc_line is not None:
                    if re.search(r'\{\\p[1-9]\d*\}', l):
                        continue
                    l_clean = re.sub(r'\{[^}]*\}', '', l)
                    l_clean = re.sub(r'^\s*m\s+-?\d+(\.\d+)?\s+-?\d+(\.\d+)?\s+[lbspc]\s+.*$', '', l_clean)
                    l_clean = l_clean.replace('\u200B', '').replace('\uFEFF', '').strip()
                    if l_clean:
                        text_lines.append(l_clean)
            if tc_line and text_lines:
                cleaned_blocks.append(f"{new_idx}\n{tc_line}\n" + "\n".join(text_lines))
                new_idx += 1

        if not cleaned_blocks:
            return False

        with open(out_srt_path, "w", encoding="utf-8") as f:
            f.write("\n\n".join(cleaned_blocks) + "\n")
        return True

    def convert_ass_to_srt_in_mkv(self, mkv_file, remove_fonts=True):
        self.log(f"\n📝 Kontrola a převod ASS/SSA -> SRT: {os.path.basename(mkv_file)}")
        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            self.log("   ❌ Nelze načíst informace z MKV (mkvmerge -J).")
            return

        tracks_info = self.get_tracks(mkv_file)
        sub_tracks_ff = tracks_info.get('subs', [])

        ass_tracks = []
        existing_srt_fingerprints = set()

        for s in sub_tracks_ff:
            c = s.get('codec', '').lower()
            if c in ['ass', 'ssa']:
                ass_tracks.append(s)
            elif c in ['subrip', 'srt', 'text']:
                fp = self.compute_subtitle_fingerprint(mkv_file, s['idx'], c, s['lang_raw'], s.get('forced', 0))
                existing_srt_fingerprints.add(fp)

        if not ass_tracks:
            self.log("   -> Soubor neobsahuje žádné ASS/SSA titulky. Přeskakuji.")
            return

        self.log(f"   -> Nalezeno {len(ass_tracks)} ASS/SSA titulkových stop. Převádím na čisté SRT...")
        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_ass2srt_tmp_{uuid.uuid4().hex[:6]}.mkv")

        try:
            converted_srt_map = {}
            ass_mkv_ids_to_drop = set()

            for s in ass_tracks:
                if self.cancel_flag:
                    raise CancelException()
                mkv_id = s['mkv_id']
                ass_mkv_ids_to_drop.add(mkv_id)
                out_srt = os.path.join(temp_dir, f"conv_{mkv_id}.srt")
                ok = self.convert_ass_file_to_clean_srt(mkv_file, s['idx'], out_srt)
                if not ok:
                    self.log(f"   ⚠️ Stopa ID {mkv_id} ({s['lang_raw'].upper()}) je po vyčištění ASS značek prázdná -> Bude odstraněna.")
                    continue

                fp_new = self.compute_srt_file_fingerprint(out_srt, s['lang_raw'], s.get('forced', 0))
                if fp_new in existing_srt_fingerprints:
                    self.log(f"   🛡️ Stopa ID {mkv_id} ({s['lang_raw'].upper()}) už má v souboru identický SRT ekvivalent -> ASS stopa bude odstraněna bez vzniku duplikátu.")
                    continue

                existing_srt_fingerprints.add(fp_new)
                converted_srt_map[mkv_id] = (out_srt, s)
                self.log(f"   ✅ Stopa ID {mkv_id} ({s['lang_raw'].upper()}) úspěšně převedena na čisté SRT.")

            cmd = [self.mkvmerge_var.get(), "-o", local_temp_mkv]
            if remove_fonts:
                cmd.append("--no-attachments")

            kept_sub_mkv_ids = [str(s['mkv_id']) for s in sub_tracks_ff if s['mkv_id'] not in ass_mkv_ids_to_drop]
            if kept_sub_mkv_ids:
                cmd.extend(["--subtitle-tracks", ",".join(kept_sub_mkv_ids)])
            else:
                cmd.append("--no-subtitles")

            cmd.append(mkv_file)

            input_idx_map = {}
            curr_inp = 1
            for mkv_id, (srt_path, s_info) in converted_srt_map.items():
                forced_flag = "yes" if s_info.get('forced', 0) else "no"
                cmd.extend([
                    "--language", f"0:{s_info['lang_raw']}",
                    "--forced-track", f"0:{forced_flag}",
                    "--default-track", "0:no"
                ])
                if s_info.get('title_raw'):
                    cmd.extend(["--track-name", f"0:{s_info['title_raw']}"])
                cmd.append(srt_path)
                input_idx_map[mkv_id] = curr_inp
                curr_inp += 1

            track_order = []
            for t in mkv_info.get("tracks", []):
                tid = t["id"]
                if tid in ass_mkv_ids_to_drop:
                    if tid in input_idx_map:
                        track_order.append(f"{input_idx_map[tid]}:0")
                else:
                    track_order.append(f"0:{tid}")

            if track_order:
                cmd.extend(["--track-order", ",".join(track_order)])

            self.run_cancellable(cmd)
            if os.path.exists(local_temp_mkv):
                safe_replace_file(local_temp_mkv, mkv_file)
                self.log("   🎉 HOTOVO: ASS/SSA titulky nahrazeny čistými SRT stopami!")
        finally:
            if os.path.exists(local_temp_mkv):
                try: os.remove(local_temp_mkv)
                except Exception: pass
            shutil.rmtree(temp_dir, ignore_errors=True)

    def start_ass_or_dedup_pipeline(self, do_ass=True, do_dedup=True):
        target = self.ass_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Zvolte platný soubor nebo složku!", parent=self.root)
            return
        self.save_config()
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_ass_start.config(state="disabled")
        self.btn_dedup_only.config(state="disabled")

        def _worker():
            try:
                files = [target] if (os.path.isfile(target) and target.lower().endswith('.mkv')) else sorted([str(p) for p in Path(target).rglob("*.mkv")])
                total = len(files)
                for i, f in enumerate(files, 1):
                    if self.cancel_flag:
                        raise CancelException()
                    self.progress_var.set(((i - 1) / max(1, total)) * 100)
                    if do_ass:
                        self.convert_ass_to_srt_in_mkv(f, remove_fonts=self.ass_remove_fonts.get())
                    if do_dedup:
                        self.deduplicate_subtitles_in_mkv(f)
                self.progress_var.set(100)
                self.log("\n🏁 Zpracování ASS->SRT a deduplikace dokončeno.")
            except CancelException:
                self.log("🛑 Operace přerušena.")
            finally:
                self.root.after(0, lambda: self.btn_ass_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_dedup_only.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # MĚŘENÍ A ROZHODNUTÍ SYNCHRONIZACE – ve společném jádře (trackforge_core.sync).
    # Model: čas v kvalitním souboru  t_g = delay + t_b / tempo
    # Jádro hlásí události (kód + čísla), tady se z nich skládá stejný log jako dřív.
    # =========================================================================
    def core_ctx(self, progress=None, on_event=None):
        """Kontext jádra: cesty k nástrojům z Nastavení, Storno tlačítkem, události do logu."""
        tools = CoreTools(ffmpeg=self.ffmpeg_var.get() or "ffmpeg", ffprobe=self.ffprobe_var.get() or "ffprobe",
                          mkvmerge=self.mkvmerge_var.get() or "mkvmerge", mkvextract=self.mkvextract_var.get() or "mkvextract",
                          mkvpropedit=getattr(self, "mkvpropedit_var", None).get() if getattr(self, "mkvpropedit_var", None) else "mkvpropedit")
        return CoreCtx(tools=tools, cancel=lambda: self.cancel_flag, progress=progress,
                       on_event=on_event if on_event is not None else self.log_core_event, creationflags=CREATE_NO_WINDOW)

    @staticmethod
    def radar_mode_code(mode_str):
        if "Optický" in mode_str:
            return "optical"
        return "envelope" if "Obálkový" in mode_str else "classic"

    def log_verification(self, check, label=""):
        """Protokol kontrolního měření (check = slovník CheckResult z jádra). Pravidlo „legacy“ jako do 0.35.0-dev.2,
        kotvy (od 0.35.0-dev.3): jednoznačná místa s kvalitou PSR, měřený signál, medián, skoky a důvod."""
        tol = check["tol"]
        if not str(check.get("rule", "")).startswith("anchors"):
            self.log(f"   🔍 KONTROLNÍ MĚŘENÍ {label}(tolerance ±{tol*1000:.0f} ms):")
            for p in check["points"]:
                if p["offset"] is None:
                    self.log(f"      {int(p['pct']*100):3d} %  ...  nelze změřit")
                else:
                    mark = "✅" if abs(p["offset"]) <= tol else "❌"
                    self.log(f"      {int(p['pct']*100):3d} %  {mark} odchylka {p['offset']*1000:+7.0f} ms (kvalita {p['quality']:.2f}, {p['method']})")
            self.log(f"   -> Sedí {check['ok']} z {check['measured']} měřitelných bodů -> {'OVĚŘENO' if check['passed'] else 'NEOVĚŘENO'}")
            return
        lim = check.get("limits") or {}
        role = tfc_texts.check_role_text(check.get("role"), "cs")
        track = f" [{check['track']}]" if check.get("role") != "reference" and check.get("track") is not None else ""
        self.log(f"   🔍 KONTROLNÍ MĚŘENÍ {label}– {role}{track}: místa po {lim.get('window', 20):.0f} s, platí jen jednoznačná "
                 f"(PSR ≥ {lim.get('min_psr') or 8:.0f}), tolerance ±{tol*1000:.0f} ms kolem mediánu")
        med = check.get("median")
        why_none = {"read_error": "chyba čtení", "silence": "ticho", "before_start": "před začátkem stopy"}
        for p in check["points"]:
            pct = int(round(p["pct"] * 100))
            if p["offset"] is None:
                self.log(f"      {pct:3d} %  ...  nelze změřit ({why_none.get(p.get('note'), p.get('note') or '?')})")
            elif not p.get("counted", True):
                self.log(f"      {pct:3d} %   ·  nejednoznačné (PSR {p.get('psr') or 0:.1f})")
            else:
                mark = "✅" if med is not None and abs(p["offset"] - med) <= tol else "❌"
                self.log(f"      {pct:3d} %  {mark} {p['offset']*1000:+8.1f} ms (PSR {p.get('psr') or 0:.1f}, "
                         f"{tfc_texts.signal_name(p.get('method'), 'cs')})")
        if lim.get("long_window"):
            self.log(f"   -> Jednoznačných míst bylo málo, stejná místa změřena ještě po {lim['long_window']:.0f} s "
                     f"(odtud {lim.get('long_used', 0)} míst).")
        med_txt = f", medián {med*1000:+.1f} ms" if med is not None else ""
        self.log(f"   -> Sedí {check['ok']} z {check['measured']} jednoznačných míst (změřeno {check.get('total', 0)}){med_txt} "
                 f"-> {'OVĚŘENO' if check['passed'] else 'NEOVĚŘENO'}")
        for j in check.get("jumps") or []:
            if not j.get("consistent", True):
                continue            # rozházená místa, ne skok – důvod „neshodují se“ to řekne
            over = lim.get("max_jump") is not None and abs(j["size"]) > lim["max_jump"]
            self.log(f"   -> ⚠️ Skok v posunu {j['size']*1000:+.0f} ms kolem {j['pct']*100:.0f} % filmu "
                     f"({j['before']*1000:+.0f} -> {j['after']*1000:+.0f} ms)" + (" – nad mezí" if over else " – pod mezí, jen hlásím"))
        if not check["passed"]:
            self.log(f"   -> ❌ Důvod: {tfc_texts.verify_reason_text(check, 'cs')}")

    def log_core_event(self, ev):
        """Události jádra → řádky logu (stejné texty jako před přesunem do jádra) a lišta průběhu."""
        c = ev.get("code")
        name = lambda code: tfc_texts.tempo_name(code, "cs")  # noqa: E731
        if c == "prescan.start":
            self.log(f"   -> 🧪 0. FÁZE: Poměr délek {ev['ratio']:.4f} ukazuje na jiné snímkování. Testuji standardní převody s předem nataženým dabingem...")
        elif c == "prescan.candidate":
            self.log(f"   · {name(ev['candidate'])} [{ev['method']}]: posuny {', '.join(f'{o:.2f}' for o in ev['offsets'])} s | "
                     f"shoda {ev['agree']}/{ev['n']} | kvalita {ev['quality']:.2f}")
        elif c == "prescan.found":
            self.log(f"   -> 🎯 Nalezen převod [{name(ev['candidate'])}] (metoda {ev['method']}), předběžný posun {ev['delay']:.3f} s. Ověřuji po celé délce...")
        elif c == "verify.result":
            lbl = ev.get("label") or ""
            self.log_verification(ev["check"], "" if not lbl or lbl == "added" else f"[{name(lbl)}] ")
        elif c == "prescan.same_fps":
            self.log(f"   -> Obě videa mají stejné snímkování ({ev['fps']:.3f} FPS): poměr délek {ev['ratio']:.4f} neznamená převod, 0. fázi vynechávám.")
        elif c == "prescan.fallback":
            self.log(f"   -> ⚠️ Radar nic neověřil – jako návrh zůstává převod [{name(ev['candidate'])}] z 0. fáze.")
        elif c == "tempo.same_fps":
            self.log(f"   -> Obě videa mají stejné snímkování: zkouším jen tempo 1:1 (hrubé tempo {ev['raw_tempo']:.6f}).")
        elif c == "tempo.fallback_1to1":
            self.log("   -> Žádný kandidát se neověřil: jako návrh zůstává 1:1 (jiné tempo by dabing natáhlo).")
        elif c == "prescan.confirmed":
            self.log(f"   -> ✨ Převod potvrzen. Tempo {ev['tempo']:.6f}, posun {ev['delay']:.3f} s.")
        elif c == "prescan.rejected":
            self.log("   -> ⚠️ Kontrolní měření převod nepotvrdilo, zkouším ještě klasický radar.")
        elif c == "prescan.none":
            self.log("   -> Žádný standardní převod se nepotvrdil, pokračuji klasickým radarem.")
        elif c == "measure.error":
            self.log(f"   ⚠️ Měření úseku selhalo: {ev['message']}")
        elif c == "radar.point":
            i, n, p = ev["i"], ev["n"], ev["pct"]
            if ev["offset"] is None:
                self.log(f"   Bod [{i}/{n}] ({int(p*100)} %)... nelze změřit (ticho / chyba čtení) -> vynechávám")
            else:
                self.log(f"   Bod [{i}/{n}] ({int(p*100)} %)... Posun: {ev['offset']:.3f} s")
            base_prog, max_prog = (0, 25) if ev.get("scan_pass", 1) == 1 else (25, 45)
            self.progress_var.set(base_prog + ((i / n) * (max_prog - base_prog)))
        elif c == "radar.cut_suspect":
            self.log(f"   ⚠️ SKOK V POSUNU: {ev['offset_before']:.2f} s -> {ev['offset_after']:.2f} s "
                     f"kolem {int(ev['around_pct']*100)} % filmu (pravděpodobně rozdílný sestřih).")
        elif c == "radar.stable":
            kind = "Detekován lineární posun" if ev["kind"] == "drift" else "Fixní posun"
            self.log(f"   --- Stabilní body shody ({kind}): {ev['count']} z {ev['n']} ---")
        elif c == "radar.rescue":
            self.log(f"⚠️ POZOR: Data jsou roztříštěná! Spouštím záchranný sken ({ev['points']} bodů)...")
        elif c == "tempo.candidates":
            self.log(f"   -> 🎯 KVANTOVÁNÍ TEMPA: Hrubé tempo {ev['raw_tempo']:.6f} -> kandidáti: " + ", ".join(f"[{name(n)}]" for n in ev["candidates"]))
        elif c == "tempo.nonstandard":
            self.log(f"   -> ⚠️ Nestandardní tempo: {ev['raw_tempo']:.6f}")
        elif c == "candidate":
            self.log(f"   -> Kandidát [{name(ev['candidate'])}]: tempo {ev['tempo']:.6f}, posun {ev['delay']:.3f} s")
        elif c == "solve.chosen":
            self.log(f"   -> ✅ Zvoleno [{name(ev['candidate'])}]: tempo {ev['tempo']:.6f}, posun {ev['delay']:.3f} s.")
        elif c == "probe.mkvmerge_warning":
            self.log(f"⚠️ Varování mkvmerge -J: {ev['message']}")

    def compute_optical_offset(self, start_time, duration, file_good, file_bad):
        """Posun podle střihů obrazu (jádro) – pro pomocníka Chirurga."""
        try:
            return tfc_measure.optical_offset(self.core_ctx(), file_good, file_bad, start_time, duration)
        except CoreCancelled:
            raise CancelException()

    def analyze_and_mux_pair(self, file_good, file_bad, file_out, idx_g_ref, idx_b_ref, num_points, mode_str,
                             sel_good_aud, keep_g_chap, sel_bad_aud, keep_b_chap, all_subs, v_mkv_ids,
                             interactive=True, auto_stretch=True, auto_trim=True, plan=None):
        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        try:
            src_tags = self.mkv_read_tags(file_good)  # globální tagy kvalitního zdroje, čtené PŘED muxem
            dur_g = self.get_duration(file_good)
            dur_b = self.get_duration(file_bad)
            dur = min(dur_g, dur_b)

            self.log("\n==================================================")
            self.log(f" 🛠️ AKUSTICKÝ/OPTICKÝ RADAR BĚŽÍ ({num_points} bodů | {mode_str})...")
            self.log(f"   -> Kvalitní soubor: {os.path.basename(file_good)}")
            self.log(f"   -> Dabing soubor:   {os.path.basename(file_bad)}")
            self.log("==================================================")

            def fail(msg, title="Chyba analýzy"):
                self.log(f"❌ Chyba: {msg}")
                if interactive:
                    messagebox.showerror(title, msg, parent=self.root)
                return False

            # ---------------------------------------------------------------
            # Měření a rozhodnutí ve společném jádře: 0. fáze (standardní převody s nataženým dabingem),
            # původní radar s pojistkami (záchranný sken, skok v posunu), kandidáti tempa, kontrolní měření.
            # ---------------------------------------------------------------
            # Společná stopa s počtem kanálů a jazykem (kotvy měří bez středu a podle jazyka), stopy přidávané z dabingu
            # (každá se ověří proti kvalitnímu souboru – 8.5 bod 3) a snímkování obou videí (stejné = jen 1:1)
            try:
                tg_all = self.get_tracks(file_good)["audio"]
                tb_all = self.get_tracks(file_bad)["audio"]
                ga = next((t for t in tg_all if t["idx"] == idx_g_ref), {"idx": idx_g_ref})
                ba = next((t for t in tb_all if t["idx"] == idx_b_ref), {"idx": idx_b_ref})
                good_t = tfc_sync.track_of(file_good, ga)
                bad_t = tfc_sync.track_of(file_bad, ba)
                added = tfc_sync.added_pairs(file_good, file_bad, sel_good_aud, sel_bad_aud)
                fps = (self.get_video_fps(file_good), self.get_video_fps(file_bad))
                sol = tfc_sync.solve_sync(self.core_ctx(), good_t, bad_t, dur_g, dur_b,
                                          tfc_sync.SolveOptions(points=num_points, mode=self.radar_mode_code(mode_str)),
                                          fps=fps, added=added)
            except CoreCancelled:
                raise CancelException()
            rd = sol.radar
            if sol.source != "prescan":
                self.last_radar_debug = {"title": os.path.basename(file_good), "all_results": rd["all"], "valid_results": rd["valid"],
                                         "tempo": 1.0, "delay_sec": 0.0, "dur": dur, "win_sec": rd["win_sec"]}

            if sol.status == tfc_sync.STATUS_REFUSED_CUT:
                cs = sol.message
                return fail(f"RADAR DETEKOVAL ROZDÍLNÝ SESTŘIH u '{os.path.basename(file_good)}': posun se mění skokem "
                            f"z {cs['offset_before']:.2f} s na {cs['offset_after']:.2f} s kolem {int(cs['around_pct']*100)} % filmu. "
                            f"Jedním posunem to srovnat nejde, použijte Chirurga po částech.", "Chyba analýzy - Různé sestřihy")
            if sol.status == tfc_sync.STATUS_REFUSED_PARTS:
                return fail(f"RADAR DETEKOVAL RŮZNÉ DÍLY NEBO SESTŘIHY u '{os.path.basename(file_good)}' "
                            f"(shoda jen {sol.message['valid']}/{sol.message['points']} bodů).", "Chyba analýzy - Různé sestřihy")

            # ---------------------------------------------------------------
            # Výsledek kontrolního měření rozhoduje, zda se smí pokračovat
            # ---------------------------------------------------------------
            verification = sol.verification
            if verification is None:
                self.log("   ⚠️ Optický režim: výsledek nebyl ověřen zvukem. Zkontrolujte poslechem!")
            elif not verification.passed:
                ref = verification.reference
                if (sol.message or {}).get("reason") == "added":
                    parts = []
                    for chk in verification.checks:
                        if chk.role == "reference" or chk.passed:
                            continue
                        t = next((x for x in sel_bad_aud if x["idx"] == chk.track), {})
                        parts.append(f"stopa [{chk.track}] {t.get('lang_raw', 'und').upper()} "
                                     f"({tfc_texts.check_role_text(chk.role, 'cs')}): {tfc_texts.verify_reason_text(chk.to_dict(), 'cs')}")
                    msg = ("Společná stopa sedí, ale přidávaná stopa z dabingu NESEDÍ – " + "; ".join(parts) +
                           ". Výsledek by pravděpodobně nebyl synchronní.")
                elif str(ref.rule).startswith("anchors"):
                    msg = (f"Kontrolní měření NEPOTVRDILO synchronizaci: {tfc_texts.verify_reason_text(ref.to_dict(), 'cs')}. "
                           f"Výsledek by pravděpodobně nebyl synchronní.")
                    if (sol.message or {}).get("refined"):
                        msg += (f" Navržený posun {sol.delay * 1000:+.0f} ms je upřesněný podle {ref.measured} jednoznačných "
                                f"míst, která se shodují – před použitím ho zkontrolujte poslechem.")
                else:
                    msg = (f"Kontrolní měření NEPOTVRDILO synchronizaci (sedí {ref.ok} z {ref.measured} bodů). "
                           f"Výsledek by pravděpodobně nebyl synchronní.")
                self.log(f"❌ {msg}")
                if not interactive:
                    return False
                if not messagebox.askyesno("Neověřená synchronizace", msg + "\n\nChcete přesto pokračovat?", parent=self.root):
                    return False

            # Stav pro tagy AUDIO_SYNC_* / SUB_SYNC_*: potvrzeno měřením, nebo rozhodl člověk
            if verification is not None and verification.passed:
                sync_status = MKVTAGS_SYNC_VERIFIED
            else:
                sync_status = MKVTAGS_SYNC_MANUAL if interactive else None

            # Tempo bez driftu je 1.0 a posun pod 15 ms je 0 – zaokrouhlilo už jádro
            tempo, delay_sec, drift = sol.tempo, sol.delay, sol.drift

            self.last_radar_debug = {
                "title": os.path.basename(file_good),
                "all_results": rd["all"],
                "valid_results": rd["valid"],
                "tempo": tempo,
                "delay_sec": delay_sec,
                "dur": dur,
                "win_sec": rd["win_sec"]
            }

            self.progress_var.set(50)

            plan_map = {}
            if plan:
                # Pořadí, názvy a příznaky z náhledu výsledného MKV
                all_audios = [(e["src"], e["t"]) for e in plan if e["kind"] == "audio" and not e.get("external")]
                all_subs = [(e["src"], e["t"]) for e in plan if e["kind"] == "subs" and not e.get("virtual") and not e.get("external")]
                plan_map = {(e["src"], e["kind"], e["t"]["idx"]): e for e in plan}
            else:
                all_audios = [(0, t) for t in sel_good_aud] + [(1, t) for t in sel_bad_aud]
            default_a = all_audios[0] if all_audios else None
            default_s = all_subs[0] if all_subs else None

            final_audio_end = delay_sec + (dur_b / tempo)
            overhang = final_audio_end - dur_g
            do_trim = False
            trim_tc = ""

            if overhang > 2.0:
                h = int(dur_g // 3600)
                m = int((dur_g % 3600) // 60)
                s = dur_g % 60
                trim_tc = f"{h:02d}:{m:02d}:{s:06.3f}"

                if not interactive:
                    do_trim = auto_trim
                elif overhang > 60.0:
                    self.log(f"   -> 💡 AUTO-OŘEZ: Zvuk přesahuje o {overhang:.1f} s. Bude automaticky oříznut.")
                    do_trim = True
                else:
                    ask_msg = f"Dabing po synchronizaci přesahuje obraz o {overhang:.1f} vteřin.\nMám tento přesahující konec odříznout podle obrazu?"
                    if messagebox.askyesno("Přesah na konci", ask_msg, parent=self.root):
                        do_trim = True

            has_flac = any('flac' in t.get('codec', '').lower() for t in sel_good_aud + sel_bad_aud)
            if do_trim and has_flac:
                self.log("   -> ⚠️ FLAC OCHRANA: Detekována FLAC stopa. Automatický ořez (--split) byl zakázán.")
                do_trim = False

            os.makedirs(os.path.dirname(os.path.abspath(file_out)), exist_ok=True)
            out_dir = os.path.dirname(os.path.abspath(file_out))
            base_out, ext_out = os.path.splitext(file_out)
            unique_id = uuid.uuid4().hex[:8]
            temp_base_name = f"_sync_temp_{unique_id}"
            temp_out_mkv = os.path.join(out_dir, temp_base_name + ext_out)

            delay_ms = int(round(delay_sec * 1000))

            if drift < 0.2:
                self.log(f"✅ Aplikuji čistý posun {delay_ms} ms přes MKVMerge (Režim Default: {self.default_flag_mode.get()}).")
                self.progress_var.set(75)

                cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                if do_trim:
                    cmd.extend(["--split", f"parts:-{trim_tc}"])
                if not keep_g_chap:
                    cmd.append("--no-chapters")

                if sel_good_aud:
                    cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                    for t in sel_good_aud:
                        cmd.extend(self.mux_flag_opts(t['mkv_id'], 0, "audio", t, default_a, default_s, plan_map) + ["--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-audio")

                g_subs_sel = [t for src, t in all_subs if src == 0]
                if g_subs_sel:
                    cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                    for t in g_subs_sel:
                        cmd.extend(self.mux_flag_opts(t['mkv_id'], 0, "subs", t, default_a, default_s, plan_map) + ["--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-subtitles")

                cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                cmd.append(file_good)

                if sel_bad_aud or any(src == 1 for src, _ in all_subs) or keep_b_chap:
                    cmd.append("--no-video")
                    if not keep_b_chap:
                        cmd.append("--no-chapters")

                    if sel_bad_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_bad_aud)])
                        for t in sel_bad_aud:
                            cmd.extend(self.mux_flag_opts(t['mkv_id'], 1, "audio", t, default_a, default_s, plan_map) + ["--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                            if t.get('title_raw') and not plan_map:
                                cmd.extend(["--track-name", f"{t['mkv_id']}:{t['title_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    b_subs_sel = [t for src, t in all_subs if src == 1]
                    if b_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            cmd.extend(self.mux_flag_opts(t['mkv_id'], 1, "subs", t, default_a, default_s, plan_map) + ["--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")

                    cmd.append(file_bad)

                track_order = [f"0:{vid}" for vid in v_mkv_ids]
                for src, t in all_audios:
                    track_order.append(f"{src}:{t['mkv_id']}")
                for src, t in all_subs:
                    track_order.append(f"{src}:{t['mkv_id']}")
                if plan:
                    track_order = self.plan_inject_virtual(cmd, track_order, plan, plan_map, 1 + (1 if file_bad in cmd else 0),
                                                           delay_ms, 1.0, temp_dir, file_good, file_bad, len(all_subs), len(all_audios))
                if track_order:
                    cmd.extend(["--track-order", ",".join(track_order)])

                self.run_cancellable(cmd)

            else:
                self.log(f"⚠️ Detekován FPS Drift ({drift:.2f} s). Tempo: {tempo:.6f}, Posun: {delay_ms} ms.")
                if interactive:
                    if not messagebox.askyesno("Natažení zvuku", f"FPS Drift vyžaduje úpravu tempa ({tempo:.6f}).\nChcete pokračovat?", parent=self.root):
                        return False
                elif not auto_stretch:
                    self.log("⏭️ Dávka: Změna tempa není povolena, přeskakuji tento díl.")
                    return False

                temp_audio_files = []
                for i, t in enumerate(sel_bad_aud):
                    if self.cancel_flag:
                        raise CancelException()
                    out_ac3 = os.path.join(temp_dir, f"cz_fixed_{i}.ac3")
                    cmd_audio = [
                        self.ffmpeg_var.get(), "-y", "-v", "warning",
                        "-i", file_bad, "-map", f"0:{t['idx']}",
                        "-filter:a", f"aresample=async=1:first_pts=0,atempo={tempo:.6f}",
                        "-c:a", "ac3", "-b:a", "640k", out_ac3
                    ]
                    self.log(f"   -> FFmpeg: Převádím zvukovou stopu {i+1}/{len(sel_bad_aud)} (atempo={tempo:.6f})...")
                    self.run_cancellable(cmd_audio)
                    temp_audio_files.append((out_ac3, t))
                    self.progress_var.set(50 + ((i + 1) / max(1, len(sel_bad_aud))) * 30)

                cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                if do_trim:
                    cmd.extend(["--split", f"parts:-{trim_tc}"])
                if not keep_g_chap:
                    cmd.append("--no-chapters")

                if sel_good_aud:
                    cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                    for t in sel_good_aud:
                        cmd.extend(self.mux_flag_opts(t['mkv_id'], 0, "audio", t, default_a, default_s, plan_map) + ["--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-audio")

                g_subs_sel = [t for src, t in all_subs if src == 0]
                if g_subs_sel:
                    cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                    for t in g_subs_sel:
                        cmd.extend(self.mux_flag_opts(t['mkv_id'], 0, "subs", t, default_a, default_s, plan_map) + ["--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-subtitles")

                cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                cmd.append(file_good)

                sync_scale = 1.0 / tempo
                fixed_audio_input_ids = []
                current_input_idx = 1

                for ac3_path, orig_t in temp_audio_files:
                    cmd.extend(self.mux_flag_opts("0", 1, "audio", orig_t, default_a, default_s, plan_map) + ["--sync", f"0:{delay_ms}", "--language", f"0:{orig_t['lang_raw']}"])
                    if orig_t.get('title_raw') and not plan_map:
                        cmd.extend(["--track-name", f"0:{orig_t['title_raw']}"])
                    cmd.append(ac3_path)
                    fixed_audio_input_ids.append(current_input_idx)
                    current_input_idx += 1

                b_subs_sel = [t for src, t in all_subs if src == 1]
                bad_input_idx = None
                if b_subs_sel or keep_b_chap:
                    bad_input_idx = current_input_idx
                    cmd.append("--no-video")
                    cmd.append("--no-audio")
                    if not keep_b_chap:
                        cmd.append("--no-chapters")
                    if b_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            cmd.extend(self.mux_flag_opts(t['mkv_id'], 1, "subs", t, default_a, default_s, plan_map) + ["--sync", f"{t['mkv_id']}:{delay_ms},{sync_scale:.6f}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.append(file_bad)

                track_order = [f"0:{vid}" for vid in v_mkv_ids]
                for src, t in all_audios:
                    if src == 0:
                        track_order.append(f"0:{t['mkv_id']}")
                    elif src == 1:
                        fixed_idx = fixed_audio_input_ids[sel_bad_aud.index(t)]
                        track_order.append(f"{fixed_idx}:0")
                for src, t in all_subs:
                    if src == 0:
                        track_order.append(f"0:{t['mkv_id']}")
                    elif src == 1 and bad_input_idx is not None:
                        track_order.append(f"{bad_input_idx}:{t['mkv_id']}")
                if plan:
                    n_in = (bad_input_idx + 1) if bad_input_idx is not None else current_input_idx
                    track_order = self.plan_inject_virtual(cmd, track_order, plan, plan_map, n_in, delay_ms, sync_scale,
                                                           temp_dir, file_good, file_bad, len(all_subs), len(all_audios))

                if track_order:
                    cmd.extend(["--track-order", ",".join(track_order)])

                self.log("   -> MKVMerge: Skládám finální soubor...")
                self.run_cancellable(cmd)

            actual_created_files = [f for f in os.listdir(out_dir) if f.startswith(temp_base_name) and f.endswith(".mkv")]
            if actual_created_files:
                actual_created_files.sort()
                first_file_path = os.path.join(out_dir, actual_created_files[0])
                safe_replace_file(first_file_path, file_out)
                for f in actual_created_files[1:]:
                    try:
                        os.remove(os.path.join(out_dir, f))
                    except Exception:
                        pass

            self.log(f"🎉 HOTOVO: Uloženo do {os.path.basename(file_out)}")
            tag_plan = self.tags_plan_for_mux(src_tags, plan, sel_bad_aud, [t for src, t in all_subs if src == 1], sync_status)
            self.run_postprocessing_pipeline(file_out, expected_dur=dur_g, plan_locked=bool(plan), tag_plan=tag_plan)
            self.progress_var.set(100)
            return True
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    # =========================================================================
    # SPOUŠTĚČE PRO ZÁLOŽKU 1 (1:1), ZÁLOŽKU 2 (DÁVKA) A ZÁLOŽKU 3 (CHIRURG)
    # =========================================================================
    def start_single_remux(self):
        """Režim bez horšího souboru: remux podle náhledu + externí soubory + post-processing."""
        plan = [e for e in self.s_plan.get_entries() if e["include"]]
        base, _ext = os.path.splitext(os.path.basename(self.s_file_good))
        file_out = filedialog.asksaveasfilename(title="Kam uložit výsledek?", defaultextension=".mkv",
                                                initialdir=os.path.dirname(self.s_file_good), initialfile=f"{base}.trackforge.mkv", parent=self.root)
        if not file_out:
            return
        if os.path.normcase(os.path.abspath(file_out)) == os.path.normcase(os.path.abspath(self.s_file_good)):
            messagebox.showerror("Chyba", "Výsledek nejde uložit přes zdrojový soubor. Zvolte jiný název.", parent=self.root)
            return
        self.save_config()
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_s_start.config(state="disabled")

        def _worker():
            try:
                if self.single_remux_plan(self.s_file_good, file_out, plan, self.var_s_chap_good.get()):
                    messagebox.showinfo("Hotovo", "Remux a post-processing úspěšně dokončeny!", parent=self.root)
            except CancelException:
                self.log("🛑 Proces byl přerušen uživatelem.")
            except Exception as e:
                self.log(f"❌ Chyba: {e}")
                messagebox.showerror("Chyba", str(e), parent=self.root)
            finally:
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))
                self.root.after(0, lambda: self.btn_s_start.config(state="normal"))

        threading.Thread(target=_worker, daemon=True).start()

    def start_single_sync(self):
        if not self.s_file_good:
            messagebox.showwarning("Chyba", "Nejprve vyberte kvalitní film!", parent=self.root)
            return
        if not self.s_file_bad:
            self.start_single_remux()
            return
        file_out = filedialog.asksaveasfilename(title="Kam uložit výsledek?", defaultextension=".mkv", initialfile=os.path.basename(self.s_file_good), parent=self.root)
        if not file_out:
            return

        self.save_config()
        g_ref_label = self.cb_s_good_ref.get()
        b_ref_label = self.cb_s_bad_ref.get()
        g_track = next((t for t in self.s_t_good['audio'] if t['label'] == g_ref_label), self.s_t_good['audio'][0])
        b_track = next((t for t in self.s_t_bad['audio'] if t['label'] == b_ref_label), self.s_t_bad['audio'][0])

        # Výběr, pořadí, názvy a příznaky podle náhledu výsledného MKV
        plan = [e for e in self.s_plan.get_entries() if e["include"]]
        sel_good_aud = [e["t"] for e in plan if e["src"] == 0 and e["kind"] == "audio"]
        sel_bad_aud = [e["t"] for e in plan if e["src"] == 1 and e["kind"] == "audio"]
        all_subs = [(e["src"], e["t"]) for e in plan if e["kind"] == "subs"]
        num_points = int(safe_float(self.cb_s_points.get().split()[0], 10))
        mode_str = self.cb_s_mode.get()

        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_s_start.config(state="disabled")

        def _worker():
            try:
                ok = self.analyze_and_mux_pair(
                    self.s_file_good, self.s_file_bad, file_out,
                    g_track['idx'], b_track['idx'], num_points, mode_str,
                    sel_good_aud, self.var_s_chap_good.get(),
                    sel_bad_aud, self.var_s_chap_bad.get(),
                    all_subs, self.s_t_good.get('mkv_v', [0]),
                    interactive=True, plan=plan
                )
                if ok:
                    messagebox.showinfo("Hotovo", "Remux a post-processing úspěšně dokončeny!", parent=self.root)
            except CancelException:
                self.log("🛑 Proces byl přerušen uživatelem.")
                self.progress_var.set(0)
            except Exception as e:
                self.log(f"❌ Kritická chyba: {e}")
                messagebox.showerror("Chyba", str(e), parent=self.root)
            finally:
                self.root.after(0, lambda: self.btn_s_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    def start_batch_sync(self):
        if not self.batch_good_list:
            messagebox.showwarning("Chyba", "Seznam kvalitních dílů je prázdný!", parent=self.root)
            return
        out_folder = self.batch_out_dir_var.get().strip()
        if not out_folder:
            messagebox.showwarning("Chyba", "Zvolte výstupní složku pro hotové díly!", parent=self.root)
            return

        self.save_config()
        plan_snap = self.batch_plan_snapshot() if self.batch_plan.get_entries() else None
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_batch_start.config(state="disabled")

        def _batch_worker():
            try:
                os.makedirs(out_folder, exist_ok=True)
                total = len(self.batch_good_list)
                ok_count, skip_count, err_count = 0, 0, 0

                aud_langs_raw = self.batch_bad_aud_langs.get().strip().lower()
                want_all_bad_aud = (aud_langs_raw == "*" or not aud_langs_raw)
                wanted_aud_langs = [normalize_lang(x) for x in aud_langs_raw.split(",") if x.strip()]

                sub_langs_raw = self.batch_bad_sub_langs.get().strip().lower()
                want_all_bad_sub = (sub_langs_raw == "*" or not sub_langs_raw)
                wanted_sub_langs = [normalize_lang(x) for x in sub_langs_raw.split(",") if x.strip()]

                num_points = int(safe_float(self.cb_s_points.get().split()[0], 10))
                mode_str = self.cb_s_mode.get()
                self.log(f"⚙️ Motor analýzy: {mode_str} · {num_points} bodů · referenční stopy u každého dílu automaticky")
                use_summary_filter = bool(self.batch_track_summary_state)

                for i, g_file in enumerate(self.batch_good_list):
                    if self.cancel_flag:
                        raise CancelException()

                    if self.batch_status_map.get(i) == "✅ Hotovo":
                        skip_count += 1
                        continue

                    b_file = self.batch_bad_list[i] if i < len(self.batch_bad_list) else SKIP_SLOT_LABEL
                    if not b_file or b_file == SKIP_SLOT_LABEL or not os.path.exists(b_file):
                        self.log(f"\n⏭️ [{i+1}/{total}] Přeskakuji '{os.path.basename(g_file)}' (Prázdný slot / Duplikát).")
                        skip_count += 1
                        self._update_batch_row_status(i, "⏭️ Přeskočeno")
                        continue

                    self._update_batch_row_status(i, "⚙️ Zpracovávám...")
                    t_good = self.get_tracks(g_file)
                    t_bad = self.get_tracks(b_file)

                    if not t_good['audio'] or not t_bad['audio']:
                        self.log(f"❌ [{i+1}/{total}] Chybí zvukové stopy, přeskakuji.")
                        err_count += 1
                        self._update_batch_row_status(i, "❌ Chybí zvuk")
                        continue

                    # Dávka chce dabing v daném jazyce: soubor bez takové stopy je chyba, ne „hotovo“ bez dabingu
                    # (Cavalier Years – zdroj měl jen ruštinu a angličtinu; CLAUDE.md 8.5 bod 8)
                    if not want_all_bad_aud and wanted_aud_langs and not any(t['lang_raw'] in wanted_aud_langs for t in t_bad['audio']):
                        langs_txt = ", ".join(x.upper() for x in wanted_aud_langs)
                        self.log(f"❌ [{i+1}/{total}] '{os.path.basename(b_file)}' nemá zvukovou stopu v jazyce {langs_txt} – "
                                 f"výstup by byl bez dabingu, přeskakuji.")
                        err_count += 1
                        self._update_batch_row_status(i, "❌ Chybí dabing")
                        continue

                    gi, bi = auto_pick_reference_pair(t_good['audio'], t_bad['audio'])
                    idx_g_ref = t_good['audio'][gi]['idx']
                    idx_b_ref = t_bad['audio'][bi]['idx']

                    if use_summary_filter:
                        sel_good_aud = sort_audio_tracks([
                            a for a in t_good['audio']
                            if self.batch_track_summary_state.get(make_track_signature("KVALITNÍ", "audio", a), self.batch_keep_g_aud.get())
                        ])
                        sel_bad_aud = sort_audio_tracks([
                            a for a in t_bad['audio']
                            if self.batch_track_summary_state.get(make_track_signature("DABING", "audio", a), (a['lang_raw'] in wanted_aud_langs or want_all_bad_aud))
                        ])
                        g_subs = [
                            (0, s) for s in t_good['subs']
                            if self.batch_track_summary_state.get(make_track_signature("KVALITNÍ", "subs", s), self.batch_keep_g_sub.get())
                        ]
                        b_subs = [
                            (1, s) for s in t_bad['subs']
                            if self.batch_track_summary_state.get(make_track_signature("DABING", "subs", s), (s['lang_raw'] in wanted_sub_langs or want_all_bad_sub))
                        ]
                    else:
                        sel_good_aud = sort_audio_tracks([a for a in t_good['audio'] if not a.get('is_ad', 0) and not a.get('is_comm', 0)]) if self.batch_keep_g_aud.get() else []
                        sel_bad_aud = sort_audio_tracks(list(t_bad['audio'])) if want_all_bad_aud else sort_audio_tracks([t for t in t_bad['audio'] if t['lang_raw'] in wanted_aud_langs and not t.get('is_ad', 0) and not t.get('is_comm', 0)])
                        g_subs = [(0, t) for t in t_good['subs']] if self.batch_keep_g_sub.get() else []
                        b_subs = [(1, t) for t in t_bad['subs']] if want_all_bad_sub else [(1, t) for t in t_bad['subs'] if t['lang_raw'] in wanted_sub_langs]

                    all_subs = sort_subs_tuple(g_subs + b_subs)
                    out_file = os.path.join(out_folder, os.path.basename(g_file))
                    ep_plan = self.batch_episode_plan(plan_snap, t_good, t_bad, sel_good_aud, sel_bad_aud, all_subs) if plan_snap else None

                    try:
                        success = self.analyze_and_mux_pair(
                            g_file, b_file, out_file,
                            idx_g_ref, idx_b_ref, num_points, mode_str,
                            sel_good_aud, self.batch_keep_g_chap.get(),
                            sel_bad_aud, False,
                            all_subs, t_good.get('mkv_v', [0]),
                            interactive=False,
                            auto_stretch=self.batch_auto_stretch.get(),
                            auto_trim=self.batch_auto_trim.get(),
                            plan=ep_plan
                        )
                        if success:
                            ok_count += 1
                            self._update_batch_row_status(i, "✅ Hotovo")
                        else:
                            err_count += 1
                            self._update_batch_row_status(i, "❌ Selhalo (Sestřih)")
                    except CancelException:
                        raise
                    except Exception as ep_err:
                        self.log(f"❌ Chyba u dílu {os.path.basename(g_file)}: {ep_err}")
                        err_count += 1
                        self._update_batch_row_status(i, "❌ Chyba")

                summary = f"Dávka dokončena!\n\n✅ Úspěšně: {ok_count}\n⏭️ Přeskočeno: {skip_count}\n❌ Chyby: {err_count}"
                self.log("\n" + "=" * 50 + f"\n🏁 {summary.replace(chr(10), ' | ')}\n" + "=" * 50)
                messagebox.showinfo("Dávka dokončena", summary, parent=self.root)
            except CancelException:
                self.log("🛑 Dávkové zpracování bylo přerušeno uživatelem.")
            finally:
                self.root.after(0, lambda: self.btn_batch_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_batch_worker, daemon=True).start()

    def _update_batch_row_status(self, row_idx, status_text):
        self.batch_status_map[row_idx] = status_text
        def _upd():
            children = self.batch_tree.get_children()
            if row_idx < len(children):
                item = children[row_idx]
                vals = list(self.batch_tree.item(item, "values"))
                vals[3] = status_text
                self.batch_tree.item(item, values=vals)
                self.batch_tree.see(item)
        self.root.after(0, _upd)

    def run_optical_helper_for_manual(self):
        if not self.m_file_good or not self.m_file_bad:
            messagebox.showwarning("Chyba", "Nejprve v Chirurgovi vyberte oba filmy!", parent=self.root)
            return
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")

        def _opt_worker():
            try:
                dur = min(self.get_duration(self.m_file_good), self.get_duration(self.m_file_bad))
                fps_src = safe_float(self.ent_m_fps_src.get(), 25.0)
                fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)
                tempo = fps_tgt / fps_src

                self.log("\n👁️ Spouštím Optický radar střihů obrazu (3 vzorky po 180 s)...")
                delays = []
                for idx_p, p in enumerate([0.20, 0.50, 0.80], 1):
                    t_g = dur * p
                    off = self.compute_optical_offset(t_g, 180, self.m_file_good, self.m_file_bad)
                    if off is None:
                        self.log(f"   Optický bod [{idx_p}/3] ({int(p*100)} %)... nelze změřit, vynechávám")
                        continue
                    t_center = t_g + 90.0
                    d_sec = t_center - ((t_center - off) / tempo)
                    delays.append(d_sec)
                    self.log(f"   Optický bod [{idx_p}/3] ({int(p*100)} %)... Odvozený počáteční posun: {d_sec*1000:.0f} ms")
                if not delays:
                    self.log("❌ Optický radar nenašel žádný měřitelný bod.")
                    return
                med_ms = int(round(float(np.median(delays)) * 1000))
                self.root.after(0, lambda: self._set_manual_delay(med_ms))
                self.log(f"✅ Optický radar doporučuje počáteční posun: {med_ms} ms.")
            except Exception as e:
                self.log(f"❌ Chyba optického radaru: {e}")
            finally:
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_opt_worker, daemon=True).start()

    def _set_manual_delay(self, val_ms):
        self.ent_m_delay.delete(0, tk.END)
        self.ent_m_delay.insert(0, str(val_ms))

    def start_manual_sync(self):
        if not self.m_file_good or not self.m_file_bad:
            messagebox.showwarning("Chyba", "Nejprve vyberte oba filmy!", parent=self.root)
            return
        file_out = filedialog.asksaveasfilename(title="Kam uložit výsledek?", defaultextension=".mkv", initialfile=os.path.basename(self.m_file_good), parent=self.root)
        if not file_out:
            return

        self.save_config()
        delay_ms = int(safe_float(self.ent_m_delay.get(), 0))
        fps_src = safe_float(self.ent_m_fps_src.get(), 25.0)
        fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)

        sel_good_aud = [self.m_t_good['audio'][i] for i in self.lb_m_good_aud.curselection()]
        sel_bad_aud = [self.m_t_bad['audio'][i] for i in self.lb_m_bad_aud.curselection()]
        all_subs = sort_subs_tuple(
            [(0, self.m_t_good['subs'][i]) for i in self.lb_m_good_sub.curselection()] +
            [(1, self.m_t_bad['subs'][i]) for i in self.lb_m_bad_sub.curselection()]
        )

        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_m_start.config(state="disabled")

        def _man_worker():
            temp_dir = tempfile.mkdtemp()
            try:
                src_tags = self.mkv_read_tags(self.m_file_good)
                dur_g = self.get_duration(self.m_file_good)
                v_mkv_ids = self.m_t_good.get('mkv_v', [0])
                tempo = fps_tgt / fps_src

                h = int(dur_g // 3600)
                m = int((dur_g % 3600) // 60)
                s = dur_g % 60
                split_tc = f"{h:02d}:{m:02d}:{s:06.3f}"

                has_flac = any('flac' in t.get('codec', '').lower() for t in sel_good_aud + sel_bad_aud)
                do_trim = not has_flac

                all_audios = [(0, t) for t in sel_good_aud] + [(1, t) for t in sel_bad_aud]
                default_a = all_audios[0] if all_audios else None
                default_s = all_subs[0] if all_subs else None

                out_dir = os.path.dirname(os.path.abspath(file_out))
                base_out, ext_out = os.path.splitext(file_out)
                unique_id = uuid.uuid4().hex[:8]
                temp_out_mkv = os.path.join(out_dir, f"_sync_temp_{unique_id}{ext_out}")

                if abs(1.0 - tempo) < 0.0005:
                    self.log(f"🛠️ Chirurg: Aplikuji čistý posun {delay_ms} ms bez změny FPS...")
                    cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                    if do_trim:
                        cmd.extend(["--split", f"parts:-{split_tc}"])
                    if not self.var_m_chap_good.get():
                        cmd.append("--no-chapters")
                    if sel_good_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                        for t in sel_good_aud:
                            flag = self.resolve_default_flag(True, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    g_subs_sel = [t for src, t in all_subs if src == 0]
                    if g_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                        for t in g_subs_sel:
                            flag = self.resolve_default_flag(False, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                    cmd.append(self.m_file_good)

                    cmd.append("--no-video")
                    if not self.var_m_chap_bad.get():
                        cmd.append("--no-chapters")
                    if sel_bad_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_bad_aud)])
                        for t in sel_bad_aud:
                            flag = self.resolve_default_flag(True, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                            if t.get('title_raw'):
                                cmd.extend(["--track-name", f"{t['mkv_id']}:{t['title_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    b_subs_sel = [t for src, t in all_subs if src == 1]
                    if b_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            flag = self.resolve_default_flag(False, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.append(self.m_file_bad)
                    self.run_cancellable(cmd)
                else:
                    self.log(f"🛠️ Chirurg: Natahuji zvuk pro FPS {fps_src} -> {fps_tgt} (tempo={tempo:.6f}) a posun {delay_ms} ms...")
                    temp_audio_files = []
                    for i, t in enumerate(sel_bad_aud):
                        out_ac3 = os.path.join(temp_dir, f"cz_fixed_{i}.ac3")
                        cmd_audio = [
                            self.ffmpeg_var.get(), "-y", "-v", "warning",
                            "-i", self.m_file_bad, "-map", f"0:{t['idx']}",
                            "-filter:a", f"aresample=async=1:first_pts=0,atempo={tempo:.6f}",
                            "-c:a", "ac3", "-b:a", "640k", out_ac3
                        ]
                        self.run_cancellable(cmd_audio)
                        temp_audio_files.append((out_ac3, t))

                    cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                    if do_trim:
                        cmd.extend(["--split", f"parts:-{split_tc}"])
                    if not self.var_m_chap_good.get():
                        cmd.append("--no-chapters")
                    if sel_good_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                        for t in sel_good_aud:
                            flag = self.resolve_default_flag(True, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    g_subs_sel = [t for src, t in all_subs if src == 0]
                    if g_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                        for t in g_subs_sel:
                            flag = self.resolve_default_flag(False, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                    cmd.append(self.m_file_good)

                    fixed_audio_input_ids = []
                    current_input_idx = 1
                    for ac3_path, orig_t in temp_audio_files:
                        flag = self.resolve_default_flag(True, 1, orig_t, default_a, default_s)
                        cmd.extend(["--default-track", f"0:{flag}", "--sync", f"0:{delay_ms}", "--language", f"0:{orig_t['lang_raw']}"])
                        if orig_t.get('title_raw'):
                            cmd.extend(["--track-name", f"0:{orig_t['title_raw']}"])
                        cmd.append(ac3_path)
                        fixed_audio_input_ids.append(current_input_idx)
                        current_input_idx += 1

                    bad_input_idx = current_input_idx
                    cmd.append("--no-video")
                    cmd.append("--no-audio")
                    if not self.var_m_chap_bad.get():
                        cmd.append("--no-chapters")

                    b_subs_sel = [t for src, t in all_subs if src == 1]
                    if b_subs_sel:
                        sync_scale = 1.0 / tempo
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            flag = self.resolve_default_flag(False, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms},{sync_scale:.6f}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.append(self.m_file_bad)

                    track_order = [f"0:{vid}" for vid in v_mkv_ids]
                    for t in sel_good_aud:
                        track_order.append(f"0:{t['mkv_id']}")
                    for idx_a, _ in enumerate(sel_bad_aud):
                        track_order.append(f"{fixed_audio_input_ids[idx_a]}:0")
                    for src, t in all_subs:
                        if src == 0:
                            track_order.append(f"0:{t['mkv_id']}")
                        else:
                            track_order.append(f"{bad_input_idx}:{t['mkv_id']}")
                    if track_order:
                        cmd.extend(["--track-order", ",".join(track_order)])
                    self.run_cancellable(cmd)

                actual_created_files = [f for f in os.listdir(out_dir) if f.startswith(f"_sync_temp_{unique_id}") and f.endswith(".mkv")]
                if actual_created_files:
                    actual_created_files.sort()
                    first_file_path = os.path.join(out_dir, actual_created_files[0])
                    safe_replace_file(first_file_path, file_out)
                    for f in actual_created_files[1:]:
                        try:
                            os.remove(os.path.join(out_dir, f))
                        except Exception:
                            pass

                self.log("🎉 Manuální Chirurg dokončil remux!")
                tag_plan = self.tags_plan_for_mux(src_tags, None, sel_bad_aud, [t for src, t in all_subs if src == 1],
                                                  MKVTAGS_SYNC_MANUAL)
                self.run_postprocessing_pipeline(file_out, expected_dur=dur_g, tag_plan=tag_plan)
                self.progress_var.set(100)
                messagebox.showinfo("Hotovo", "Manuální operace a post-processing úspěšně dokončeny!", parent=self.root)
            except CancelException:
                self.log("🛑 Chirurg přerušen.")
            except Exception as e:
                self.log(f"❌ Chyba Chirurga: {e}")
                messagebox.showerror("Chyba", str(e), parent=self.root)
            finally:
                shutil.rmtree(temp_dir, ignore_errors=True)
                self.root.after(0, lambda: self.btn_m_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_man_worker, daemon=True).start()

    # =========================================================================
    # LOGIKA ZÁLOŽKY 4: AUTO FORCED PGS MUXER
    # =========================================================================
    def forced_process_single(self):
        file = filedialog.askopenfilename(filetypes=[("MKV Video", "*.mkv")])
        if file:
            threading.Thread(target=self.run_forced_pipeline, args=([file],), daemon=True).start()

    def forced_process_folder(self):
        folder = filedialog.askdirectory()
        if folder:
            files = sorted([str(p) for p in Path(folder).rglob("*.mkv")])
            if not files:
                messagebox.showinfo("Info", "Ve vybrané složce nejsou žádné MKV soubory.")
                return
            threading.Thread(target=self.run_forced_pipeline, args=(files,), daemon=True).start()

    def process_forced_pgs_on_single_file(self, mkv_file):
        temp_dir = self.temp_dir_var.get()
        os.makedirs(temp_dir, exist_ok=True)
        mkvmerge = self.mkvmerge_var.get()
        mkvextract = self.mkvextract_var.get()
        if not mkvextract or not os.path.exists(mkvextract):
            cand = os.path.join(os.path.dirname(mkvmerge), "mkvextract.exe")
            if os.path.exists(cand):
                mkvextract = cand
                self.mkvextract_var.set(cand)

        bdsup2sub = self.bdsup2sub_var.get()

        if not os.path.exists(mkvmerge) or not os.path.exists(mkvextract):
            self.log(f"  ❌ CHYBA Forced PGS: MKVMerge nebo MKVExtract nenalezen ({mkvextract})!")
            return

        movie_name = Path(mkv_file).stem
        self.log(f"\n🔎 Auto Forced PGS kontrola: {movie_name}")

        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            self.log("  ❌ Nelze načíst info z MKV přes mkvmerge -J.")
            return

        already_processed = False
        cz_pgs_track_ids = []

        for track in mkv_info.get("tracks", []):
            if track.get("type") == "subtitles":
                props = track.get("properties", {})
                lang_raw = props.get("language", "") or props.get("language_ietf", "")
                lang = normalize_lang(lang_raw)
                codec = (props.get("codec_id", "") + " " + track.get("codec", "")).upper()
                name = props.get("track_name", "")
                is_forced = props.get("forced_track", False) or bool(re.search(r"(?i)forced", name))

                if "PGS" in codec and lang == "cze":
                    if is_forced:
                        already_processed = True
                        break
                    else:
                        cz_pgs_track_ids.append(track["id"])

        if already_processed:
            self.log("  -> 🛡️ Film už obsahuje CZ PGS Forced stopu (kontrola duplicity). Přeskakuji.")
            return

        if not cz_pgs_track_ids:
            self.log("  -> Film neobsahuje žádnou vhodnou CZ PGS stopu k extrakci. Přeskakuji.")
            return

        temp_sup = os.path.join(temp_dir, "temp.sup")
        temp_forced_sup = os.path.join(temp_dir, "temp_forced.sup")
        forced_found = False
        forced_count = 0

        self.log(f"  -> Nalezeno {len(cz_pgs_track_ids)} CZ PGS stop {cz_pgs_track_ids}. Zahajuji analýzu...")

        for track_id in cz_pgs_track_ids:
            if self.cancel_flag:
                raise CancelException()
            self.log(f"  -> Zkouším extrahovat a filtrovat stopu ID {track_id}...")
            if os.path.exists(temp_sup): os.remove(temp_sup)
            if os.path.exists(temp_forced_sup): os.remove(temp_forced_sup)

            subprocess.run([mkvextract, "tracks", mkv_file, f"{track_id}:{temp_sup}"], capture_output=True, creationflags=CREATE_NO_WINDOW)
            if not os.path.exists(temp_sup):
                self.log(f"  ❌ Extrakce stopy {track_id} selhala.")
                continue

            # Vlastní filtr PGS (bez Javy); BDSup2Sub jen jako záloha, kdyby soubor nešel přečíst
            try:
                count = subs_pgs_filter_forced(temp_sup, temp_forced_sup)
                match = True
            except Exception as ex_pgs:
                self.log(f"  ⚠️ Vlastní čtení PGS selhalo ({ex_pgs}), zkouším BDSup2Sub…")
                match, count = None, 0
                if os.path.exists(bdsup2sub):
                    cmd_bds = ["java", "-jar", bdsup2sub, temp_sup, "-o", temp_forced_sup, "--forced-only"]
                    proc_bds = subprocess.run(cmd_bds, capture_output=True, text=True, errors="ignore", creationflags=CREATE_NO_WINDOW)
                    combined_out = (proc_bds.stdout or "") + "\n" + (proc_bds.stderr or "")
                    match = re.search(r"Detected (\d+) forced captions", combined_out)
                    count = int(match.group(1)) if match else 0
            if match:
                if count > 0 and os.path.exists(temp_forced_sup):
                    forced_count = count
                    forced_found = True
                    self.log(f"  -> ✨ ÚSPĚCH: Nalezeno {forced_count} forced titulků ve stopě {track_id}!")
                    break

            self.log(f"  -> Stopa ID {track_id} neobsahuje forced záznamy. Uklízím a zkouším další...")
            if os.path.exists(temp_sup): os.remove(temp_sup)
            if os.path.exists(temp_forced_sup): os.remove(temp_forced_sup)

        if not forced_found:
            self.log("  -> Žádná z dostupných CZ PGS stop neobsahuje forced titulky. Přeskakuji.")
            return

        self.log("  -> Připravuji MUX nové CZ Forced PGS stopy...")
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_forced_tmp_{uuid.uuid4().hex[:6]}.mkv")
        merge_args = [mkvmerge, "-o", local_temp_mkv]
        pgs_cz_n, pgs_cz_f, pgs_en = [], [], []
        srt_cz_n, srt_cz_f, srt_en = [], [], []
        other_subs, videos, audios = [], [], []

        for track in mkv_info.get("tracks", []):
            t_id = track["id"]
            t_type = track["type"]
            props = track.get("properties", {})
            codec = (props.get("codec_id", "") + " " + track.get("codec", "")).upper()
            lang = normalize_lang(props.get("language", "") or props.get("language_ietf", ""))
            name = props.get("track_name", "")

            if t_type == "video": videos.append(f"0:{t_id}")
            if t_type == "audio":
                audios.append(f"0:{t_id}")
                if "Vypnout" in self.default_flag_mode.get():
                    merge_args.extend(["--default-track", f"{t_id}:no"])
            if t_type == "subtitles":
                is_forced = props.get("forced_track", False) or bool(re.search(r"(?i)forced", name))
                is_sdh = props.get("flag_hearing_impaired", False) or props.get("hearing_impaired_track", False) or bool(re.search(r"(?i)sdh", name))
                merge_args.extend(["--default-track", f"{t_id}:no"])
                if is_forced: merge_args.extend(["--forced-track", f"{t_id}:yes"])
                if is_sdh: merge_args.extend(["--hearing-impaired-flag", f"{t_id}:yes"])

                if name:
                    red_words = ["forced", "sdh", "czech", "cesky", "česky", "čeština", "cz", "english", "eng", "en"]
                    new_name = name
                    for word in red_words:
                        new_name = re.sub(rf"(?i)\b{word}\b", "", new_name)
                    new_name = re.sub(r"\(\s*\)|\[\s*\]", "", new_name).strip(" -_.,:;")
                    new_name = re.sub(r"\s+", " ", new_name).strip()
                    merge_args.extend(["--track-name", f"{t_id}:{new_name}"])

                t_ref = f"0:{t_id}"
                if "PGS" in codec:
                    if lang == "cze":
                        pgs_cz_f.append(t_ref) if is_forced else pgs_cz_n.append(t_ref)
                    elif lang == "eng": pgs_en.append(t_ref)
                    else: other_subs.append(t_ref)
                elif any(c in codec for c in ["TEXT", "SRT", "UTF8", "ASCII", "SUBRIP"]):
                    if lang == "cze":
                        srt_cz_f.append(t_ref) if is_forced else srt_cz_n.append(t_ref)
                    elif lang == "eng": srt_en.append(t_ref)
                    else: other_subs.append(t_ref)
                else:
                    other_subs.append(t_ref)

        merge_args.append(mkv_file)
        merge_args.extend(["--language", "0:cze", "--default-track", "0:no", "--forced-track", "0:yes", "--track-name", "0:", temp_forced_sup])
        track_order = videos + audios + pgs_cz_n + ["1:0"] + pgs_cz_f + pgs_en + srt_cz_n + srt_cz_f + srt_en + other_subs
        merge_args.extend(["--track-order", ",".join(track_order)])

        self.log("  -> Muxuji nový MKV...")
        proc_mux = subprocess.run(merge_args, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        if proc_mux.returncode in (0, 1) and os.path.exists(local_temp_mkv):
            safe_replace_file(local_temp_mkv, mkv_file)
            self.log("  ✅ HOTOVO: Forced PGS stopa úspěšně vložena a původní soubor aktualizován!")
        else:
            self.log(f"  ❌ Chyba muxování MKVMerge: {(proc_mux.stderr or proc_mux.stdout)[-300:]}")

        for p_tmp in (temp_sup, temp_forced_sup, local_temp_mkv):
            if os.path.exists(p_tmp):
                try: os.remove(p_tmp)
                except Exception: pass

    def run_forced_pipeline(self, files):
        self.save_config()
        self.cancel_flag = False
        self.root.after(0, lambda: self.btn_global_cancel.config(state="normal"))
        total = len(files)
        self.log(f"\n=== SPUŠTĚN AUTO FORCED PGS MUXER ({total} souborů) ===")

        try:
            for idx, mkv_file in enumerate(files, 1):
                if self.cancel_flag:
                    raise CancelException()
                self.progress_var.set((idx - 1) / max(1, total) * 100)
                self.process_forced_pgs_on_single_file(mkv_file)
            self.progress_var.set(100)
            self.log("\n=== AUTO FORCED PGS MUXER DOKONČEN ===")
        except CancelException:
            self.log("🛑 Forced PGS Muxer přerušen.")
        finally:
            self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

    # =========================================================================
    # LOGIKA ZÁLOŽKY 9: ČISTIČ PRÁZDNÝCH TITULKŮ
    # =========================================================================
    def is_text_sub_empty(self, file_path, stream_index):
        cmd = [self.ffmpeg_var.get(), '-v', 'quiet', '-i', file_path, '-map', f'0:{stream_index}', '-f', 'srt', '-']
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line or re.match(r'^\d+$', line) or re.match(r'^\d{2}:\d{2}:\d{2},\d{3}.*-->', line):
                continue
            line = re.sub(r'<[^>]+>', '', line)
            line = re.sub(r'{\\[^}]+}', '', line)
            line = line.replace('\u200B', '').replace('\uFEFF', '').strip()
            if line:
                return False
        return True

    def is_bitmap_sub_empty(self, file_path, stream_index):
        cmd = [self.ffmpeg_var.get(), '-v', 'warning', '-i', file_path, '-map', f'0:{stream_index}', '-c', 'copy', '-f', 'null', '-']
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        match = re.search(r'frame=\s*(\d+)', result.stderr)
        if match and int(match.group(1)) == 0:
            return True
        if "size=       0kB" in result.stderr or "size=       0KiB" in result.stderr:
            return True
        return False

    def clean_single_mkv_subtitles(self, file_path):
        self.log(f"\n🧹 Čistič titulků analyzuje: {os.path.basename(file_path)}")
        cmd = [self.ffprobe_var.get(), '-v', 'quiet', '-print_format', 'json', '-show_streams', '-select_streams', 's', file_path]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        streams = json.loads(res.stdout).get('streams', []) if res.returncode == 0 else []
        if not streams:
            self.log("   ╰─ Žádné titulkové stopy.")
            return

        to_remove = []
        for s in streams:
            if self.cancel_flag:
                raise CancelException()
            idx = s['index']
            codec = s.get('codec_name', '')
            if codec in ['srt', 'ass', 'ssa', 'subrip', 'text']:
                is_empty = self.is_text_sub_empty(file_path, idx)
            elif codec in ['hdmv_pgs_subtitle', 'dvd_subtitle']:
                is_empty = self.is_bitmap_sub_empty(file_path, idx)
            else:
                is_empty = False

            if is_empty:
                self.log(f"   ❌ [SMAZAT] Stopa {idx} ({codec}) je prázdná.")
                to_remove.append(idx)
            else:
                self.log(f"   ✅ [Ponechat] Stopa {idx} ({codec}) obsahuje data.")

        if to_remove:
            # Remux přes mkvmerge (dříve FFmpeg, který z obrázkových příloh vyráběl video stopy V_MJPEG)
            id_map = self.ffprobe_sub_index_to_mkv_id(file_path)
            if id_map is None or any(i not in id_map for i in to_remove):
                self.log("   ⚠️ Nelze spárovat titulkové stopy ffprobe a mkvmerge, čištění přeskakuji (soubor beze změny).")
                return
            try:
                ok = self.remux_without_tracks(file_path, drop_sub_ids=[id_map[i] for i in to_remove], tag="clean")
            except CancelException:
                raise
            except Exception as e:
                ok = False
                self.log(f"   ⚠️ Chyba mkvmerge: {e}")
            if ok:
                self.log(f"   ✨ Odstraněno {len(to_remove)} prázdných stop a uloženo.")
            else:
                self.log("   ⚠️ Chyba při remuxu čističe.")

    def start_cleaner_pipeline(self):
        target = self.cleaner_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Zvolte platný soubor nebo složku!", parent=self.root)
            return
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_cleaner_start.config(state="disabled")

        def _clean_worker():
            try:
                if os.path.isfile(target) and target.lower().endswith('.mkv'):
                    self.clean_single_mkv_subtitles(target)
                elif os.path.isdir(target):
                    files = sorted([str(p) for p in Path(target).rglob("*.mkv")])
                    for i, f in enumerate(files, 1):
                        if self.cancel_flag:
                            raise CancelException()
                        self.progress_var.set((i / max(1, len(files))) * 100)
                        self.clean_single_mkv_subtitles(f)
                self.progress_var.set(100)
                self.log("🏁 Čištění titulků dokončeno.")
            except CancelException:
                self.log("🛑 Čištění přerušeno.")
            finally:
                self.root.after(0, lambda: self.btn_cleaner_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_clean_worker, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    app = TrackForgeApp(root)
    root.mainloop()