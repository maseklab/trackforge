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
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from trackforge_core import tags as _tags  # noqa: E402
from trackforge_core.context import Ctx, Tools  # noqa: E402

# Výpočet je ve společném jádře (trackforge_core.tags); tady zůstávají jen dosavadní jména pro ostatní nástroje
MKVTAGS_SYNC_VERIFIED, MKVTAGS_SYNC_MANUAL = _tags.VERIFIED, _tags.MANUAL
mkvtags_global, mkvtags_set, mkvtags_sync_values = _tags.keep_global, _tags.set_values, _tags.sync_values
mkvtags_flat, mkvtags_track_stats = _tags.flat, _tags.track_stats


def mkvtags_read(mkvextract, path, creationflags=None):
    """Tagy souboru: seznam <Tag>; [] = soubor žádné tagy nemá; None = nejde přečíst (pak se nic nemění)."""
    return _tags.read(Ctx(tools=Tools(mkvextract=mkvextract), creationflags=creationflags), path) if mkvextract else None


def mkvtags_write_global(mkvpropedit, path, global_tags, creationflags=None):
    """Nahradí globální tagy souboru (jen hlavička, bez remuxu). Vrací True při úspěchu."""
    return _tags.write_global(Ctx(tools=Tools(mkvpropedit=mkvpropedit), creationflags=creationflags), path, global_tags)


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
