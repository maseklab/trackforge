#!/usr/bin/env python3
"""Zapíše do jádra, která sada nástrojů patří k této verzi TrackForge (trackforge_core/toolset.json).

  python scripts/pin_tools.py tools-2026.12.25     převezme zveřejněnou sadu (její tools.json) z GitHubu
  python scripts/pin_tools.py --check              zapsaná sada se shoduje se zveřejněnou (nic nezapisuje)

Novou sadu zapisovat až po projití testů – od té chvíle si ji stáhne každý s touto verzí. Jen standardní knihovna.
"""
import argparse
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN = os.path.join(ROOT, "trackforge_core", "toolset.json")
RELEASE = "https://github.com/maseklab/trackforge/releases/download/{set}"


def published(name):
    req = urllib.request.Request(RELEASE.format(set=name) + "/tools.json", headers={"User-Agent": "TrackForge"})
    with urllib.request.urlopen(req, timeout=60) as r:
        d = json.load(r)
    if d.get("schema") != 1 or d.get("set") != name:
        raise SystemExit(f"[x] tools.json není popis sady {name}")
    keep = ("name", "sha256", "size")
    return {
        "schema": 1, "set": name, "url": RELEASE.format(set=name), "versions": d["versions"],
        "platforms": {p: {"archive": {k: x["archive"][k] for k in keep},
                          "files": {t: {k: f[k] for k in keep} for t, f in sorted(x["files"].items())}}
                      for p, x in sorted(d["platforms"].items())},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", nargs="?", help="název sady (vydání), např. tools-2026.12.25")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        with open(PIN, encoding="utf-8") as f:
            now = json.load(f)
        ok = published(now["set"]) == now
        print(f"[✓] {now['set']} se shoduje se zveřejněnou sadou." if ok else f"[x] {now['set']} se liší od zveřejněné sady.")
        return 0 if ok else 1
    if not a.set or not re.fullmatch(r"tools-\d{4}\.\d\d\.\d\d(-\d+)?", a.set):
        ap.error("zadejte název sady, např. tools-2026.12.25")
    d = published(a.set)
    with open(PIN, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.write("\n")
    v = d["versions"]
    print(f"[✓] {a.set}: FFmpeg {v['ffmpeg']}, MKVToolNix {v['mkvtoolnix']}, {len(d['platforms'])} systémy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
