#!/usr/bin/env python3
"""TrackForge – tagy MKV: co se při čištění zachová a jak se zapisuje stav synchronizace.

Pravidla (společná pro HB Cluster, TrackForge a budoucí přehled knihovny):
  Globální tagy (platí pro celý film):
    ENCODING_*    údaje o převodu, zapisuje je HB Cluster (ENCODING_PRESET, ENCODING_PRESET_VER, ENCODING_PARAMS,
                  ENCODING_SOFTWARE, ENCODING_DATE); TrackForge je jen beze změny přenáší
    AUDIO_SYNC_*  stav synchronizace dabingu:  AUDIO_SYNC_CHECK = verified | manual,  AUDIO_SYNC_DATE
    SUB_SYNC_*    stav synchronizace titulků:  SUB_SYNC_CHECK   = verified | manual,  SUB_SYNC_DATE
    Datum je ve stejném tvaru jako ENCODING_DATE z HB Clusteru: UTC, ISO 8601, např. 2026-12-08T12:20:00Z.
    Všechno ostatní (reklamy, názvy ripů, ENCODER aplikací, tagy kapitol a příloh …) čištění vyhodí.
  Tagy stop: zůstávají jen statistiky (BPS, DURATION, NUMBER_OF_FRAMES, NUMBER_OF_BYTES, _STATISTICS_*),
    podle nich MediaInfo ukazuje datový tok. Ostatní tagy stop čištění vyhodí.

  verified = synchronizaci potvrdilo kontrolní měření po celé délce filmu
  manual   = posun nastavil nebo neověřený výsledek přijal člověk (ruční chirurg, externí soubor,
             „přesto pokračovat“ po nepotvrzeném měření, optický režim)
  Když se do filmu dává dabing / titulky odjinud, dřívější AUDIO_SYNC_* / SUB_SYNC_* neplatí a nahradí se
  (nebo zmizí, když nový stav nejde určit). Hodnoty jsou neutrální: žádná jména ani název programu.

Čtení pro jiné nástroje: ffprobe je ukazuje jako tagy formátu (format → tags), MediaInfo v sekci General.

Použití (jen výpis, soubor se nemění):
  python mkv_tags.py "Film.mkv" [další soubory…]
"""
import copy
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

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


# ---------------------------------------------------------------------------
# Samostatné spuštění
# ---------------------------------------------------------------------------
def main():
    paths = sys.argv[1:]
    if not paths:
        sys.exit(__doc__)
    mkvextract = shutil.which("mkvextract")
    if not mkvextract:
        for c in (r"C:\Program Files\MKVToolNix\mkvextract.exe", r"C:\Program Files (x86)\MKVToolNix\mkvextract.exe"):
            if os.path.exists(c):
                mkvextract = c
    for p in paths:
        print(f"== {os.path.basename(p)}")
        tags = mkvtags_read(mkvextract, p)
        if tags is None:
            print("   tagy nejde přečíst (chybí mkvextract?)")
            continue
        keep = mkvtags_global(tags)
        junk = [x for x in mkvtags_flat(mkvtags_global(tags, None)) if x not in mkvtags_flat(keep)]
        print("   zachová se:", "; ".join(f"{n}={v}" for n, v in mkvtags_flat(keep)) or "nic")
        print("   čištění vyhodí:", "; ".join(f"{n}={v[:40]}" for n, v in junk) or "nic")
        stats = mkvtags_track_stats(tags)
        print(f"   statistiky stop: {sum(1 for v in stats.values() if v)} stop")


if __name__ == "__main__":
    main()
