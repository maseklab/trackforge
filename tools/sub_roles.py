#!/usr/bin/env python3
"""TrackForge – rozbor titulkových stop a vytažení forced titulků z PGS a VobSub (bez Javy a BDSup2Sub).

Výpočet je ve společném jádře (trackforge_core/subs.py), stejně ho používá okno. Co umí:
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
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from trackforge_core import subs, texts  # noqa: E402
from trackforge_core.context import Ctx  # noqa: E402
from trackforge_core.toolset import find_tools  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--forced-sup", nargs=2, metavar=("VSTUP", "VYSTUP"), help="vytáhne forced z .sup nebo .idx/.sub")
    a = ap.parse_args()
    if a.forced_sup:
        n = subs.filter_forced(*a.forced_sup)
        print(f"forced titulků: {n}" + ("" if n else " (nic se nezapsalo)"))
        return
    ctx = Ctx(tools=find_tools()[0])
    for p in a.paths:
        tracks, res = subs.scan_file(ctx, p)
        print(f"== {os.path.basename(p)}")
        for t in tracks:
            r = res[t["idx"]]
            print(f"   [{t['idx']}] {t['lang']} {t['codec'][:6]:6} {t['title'][:28]!r:30} -> {'⚠' if r['mismatch'] else ' '} {texts.subs_role_text(r['role']):20} "
                  f"{texts.subs_confidence_text(r['confidence']):11} {r['n']:5} tit. {texts.subs_forced_text(r):32} {texts.subs_reason_text(r)}")


if __name__ == "__main__":
    sys.exit(main())
