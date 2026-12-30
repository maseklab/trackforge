#!/usr/bin/env python3
"""Text vydání na GitHubu: sekce verze z CHANGELOG.md a odkaz na instalaci (volá .github/workflows/release.yml).

  python scripts/release_notes.py v0.35.0
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "https://github.com/maseklab/trackforge"


def notes(tag: str) -> str:
    ver = tag.lstrip("v")
    text = (ROOT / "CHANGELOG.md").read_bytes().decode("utf-8").replace("\r\n", "\n")
    m = re.search(r"^## \[" + re.escape(ver) + r"\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    if not m or not m.group(1).strip():
        raise SystemExit(f"[x] CHANGELOG.md nemá sekci verze {ver}")
    return (m.group(1).strip() + f"\n\n### Installation\nDownload **Source code (zip)** below and follow [Installation]({URL}/blob/v{ver}/README.md#installation) "
            f"([česky]({URL}/blob/v{ver}/README.cs.md#instalace)). FFmpeg and MKVToolNix are downloaded by the app itself.\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(notes(sys.argv[1]), end="")
