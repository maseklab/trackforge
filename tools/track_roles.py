#!/usr/bin/env python3
"""TrackForge – rozpoznání komentářů a stop pro nevidomé (AD) mezi zvukovými stopami.

Kombinuje dvě věci:
  1. označení stopy (příznak Commentary / Visual impaired, název stopy),
  2. poslech: každá další stopa stejného jazyka se porovná s hlavní stopou.
     - stejný mix (jiný formát, fallback, downmix) zní prakticky stejně,
     - popis pro nevidomé = stejný film + řeč navíc v pauzách,
     - komentář = film potlačený a přes něj mluví někdo jiný.
Když označení a zvuk nesouhlasí, stopa se nahlásí (typicky „Commentary“ na obyčejné 5.1 kopii).

Výpočet je ve společném jádře (trackforge_core.roles) – stejný jako v aplikaci (záložka Komentáře a AD), stopy se
čtou stejně jako v aplikaci (ffprobe + mkvmerge -J). Výstup v JSON dává `python -m trackforge_core roles`.

Použití:
  python track_roles.py "D:\\Filmy\\Film.mkv" "D:\\Složka" [--no-audio] [--csv report.csv]
Nic nemaže ani nemění, jen vypisuje. Mazání a označování je v aplikaci (záložka Komentáře a AD).
"""
import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from trackforge_core.context import Cancelled, Ctx, Tools  # noqa: E402
from trackforge_core.dts import list_media  # noqa: E402
from trackforge_core.roles import analyze_file  # noqa: E402
from trackforge_core.texts import ROLE_TEXT, confidence_text, reason_text  # noqa: E402
from trackforge_core.toolset import find_tools  # noqa: E402

ROLE_TEXT_CS = ROLE_TEXT["cs"]


def _find(name):
    p = getattr(find_tools()[0], name)       # sada TrackForge, když je stažená, jinak PATH
    if os.path.isabs(p):
        return p
    for c in (rf"C:\Program Files\ffmpeg\bin\{name}.exe", rf"C:\ffmpeg\bin\{name}.exe", rf"C:\Program Files\MKVToolNix\{name}.exe"):
        if os.path.exists(c):
            return c
    return name


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--no-audio", action="store_true", help="jen podle označení, bez poslechu (rychlé)")
    ap.add_argument("--csv", help="uložit výsledky do CSV")
    a = ap.parse_args()
    ctx = Ctx(tools=Tools(ffmpeg=_find("ffmpeg"), ffprobe=_find("ffprobe"), mkvmerge=_find("mkvmerge"),
                          mkvextract=_find("mkvextract"), mkvpropedit=_find("mkvpropedit")))
    rows = []
    for f in list_media(a.paths, recursive=True):
        print(f"== {os.path.basename(f)}")
        try:
            tracks, res, _dur = analyze_file(ctx, f, use_audio=not a.no_audio)
        except (KeyboardInterrupt, Cancelled):
            print("Přerušeno.")
            break
        if len(tracks) < 2:
            print("   (méně než dvě zvukové stopy)")
            continue
        for t in tracks:
            r = res[t["idx"]]
            conf, why = confidence_text(r["confidence"]), reason_text(r)
            mark = "SMAZAT?" if r["propose"] else ("POZOR " if r["mismatch"] else "")
            title = t.get("title_raw", "")
            print(f"   [{t['idx']}] {t['lang_raw']} {t.get('codec', '')} {t.get('channels')}ch {title[:30]!r:32} -> "
                  f"{ROLE_TEXT_CS[r['role']]:20} {conf:12} {mark:8} {why}")
            rows.append([f, t["idx"], t["lang_raw"], t.get("codec", ""), t.get("channels"), title, ROLE_TEXT_CS[r["role"]],
                         conf, "ano" if r["propose"] else "", "ano" if r["mismatch"] else "", why])
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["soubor", "stopa", "jazyk", "formát", "kanály", "název", "výsledek", "jistota", "návrh smazat", "nesoulad", "důvod"])
            w.writerows(rows)
        print(f"CSV: {a.csv}")


if __name__ == "__main__":
    sys.exit(main())
