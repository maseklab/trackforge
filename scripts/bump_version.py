#!/usr/bin/env python3
# ==============================================================================
# TRACKFORGE - POVÝŠENÍ / KONTROLA VERZE (scripts/bump_version.py)
# ==============================================================================
"""
Jediný zdroj pravdy je soubor VERSION v kořeni repozitáře (semver, např. 0.35.0-dev.1).

Použití:
    python scripts/bump_version.py 0.35.0-dev.2   # povýší verzi v celém projektu
    python scripts/bump_version.py --check        # jen kontrola, nic nezapisuje

Skript je idempotentní: opakované spuštění se stejnou verzí nic nezmění.
Synchronizuje pouze místa, kde verze zůstat musí:
  - VERSION
  - zálohu FALLBACK_VERSION v legacy/TrackForge.py (program čte verzi za běhu ze souboru VERSION,
    záloha platí, jen když soubor chybí)
  - __version__ v trackforge_core/__init__.py (jádro má verzi v sobě – HB Cluster ho kopíruje bez souboru VERSION
    a podle ní pozná, kterou kopii má)
  - popisek obrazu v Dockerfile (org.opencontainers.image.version)
Kontroluje navíc, že se do programu nevrátil pevný literál APP_VERSION = "…" a že CHANGELOG.md má sekci
verze X.Y.Z, ke které vývoj směřuje, a odznaky v docs/badges (scripts/badges.py). Zachovává konce řádků (CRLF / LF) i BOM.
Stejný postup jako scripts/bump_version.py v HB Clusteru.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?$")
ANY_VER = r'[0-9A-Za-z.\-]+'
BOM = "﻿"

# Soubory, které čtou verzi za běhu ze souboru VERSION a nesmí mít pevný literál
VERSION_READERS = ["legacy/TrackForge.py"]
_STALE_LITERAL_RE = re.compile(r'^APP_VERSION\s*=\s*"', re.M)


def _read(rel: str) -> str:
    return (ROOT / rel).read_bytes().decode("utf-8")


def _write_preserving_eol(rel: str, new_text_lf: str) -> bool:
    """Zapíše text se zachováním původních konců řádků (CRLF / LF) a BOM. Vrací True, pokud se soubor změnil."""
    p = ROOT / rel
    raw = p.read_bytes().decode("utf-8") if p.exists() else ""
    eol = "\r\n" if "\r\n" in raw else "\n"
    bom = BOM if raw.startswith(BOM) else ""
    out = bom + new_text_lf.lstrip(BOM).replace("\r\n", "\n").replace("\n", eol)
    if out == raw:
        return False
    p.write_bytes(out.encode("utf-8"))
    return True


def _rules(ver: str):
    """(soubor, vzor, náhrada, kolikrát se vzor musí najít)"""
    return [
        ("legacy/TrackForge.py", re.compile(r'^(FALLBACK_VERSION\s*=\s*")' + ANY_VER + r'(")', re.M), r'\g<1>' + ver + r'\g<2>', 1),
        ("trackforge_core/__init__.py", re.compile(r'^(__version__\s*=\s*")' + ANY_VER + r'(")', re.M), r'\g<1>' + ver + r'\g<2>', 1),
        ("Dockerfile", re.compile(r'(org\.opencontainers\.image\.version=")' + ANY_VER + r'(")'), r'\g<1>' + ver + r'\g<2>', 1),
    ]


def apply(ver: str, write: bool) -> tuple:
    problems, changed = [], []
    cur = (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip() if (ROOT / "VERSION").exists() else ""
    if cur != ver:
        if write:
            _write_preserving_eol("VERSION", ver + "\n")
            changed.append("VERSION")
        else:
            problems.append(f"VERSION: '{cur}' != '{ver}'")
    texts = {}
    for rel, pat, repl, expected in _rules(ver):
        txt = texts[rel] if rel in texts else _read(rel).replace("\r\n", "\n")
        found = len(pat.findall(txt))
        if found != expected:
            problems.append(f"{rel}: vzor {pat.pattern[:50]}… nalezen {found}x (čekáno {expected}x)")
            texts[rel] = txt
            continue
        new_txt = pat.sub(repl, txt)
        if new_txt != txt and not write:
            problems.append(f"{rel}: verze neodpovídá {ver} ({pat.pattern[:40]}…)")
        texts[rel] = new_txt
    if write:
        for rel, txt in texts.items():
            if _write_preserving_eol(rel, txt):
                changed.append(rel)
    return problems, changed


def check_no_literals() -> list:
    """Programy čtou verzi jen ze souboru VERSION; pevný literál by se po povýšení rozcházel."""
    out = []
    for rel in VERSION_READERS:
        if _STALE_LITERAL_RE.search(_read(rel)):
            out.append(f'{rel}: pevný literál APP_VERSION = "…" (verze se čte ze souboru VERSION)')
    return out


def check_changelog(ver: str) -> list:
    """CHANGELOG.md musí mít sekci verze, ke které vývoj směřuje (## [X.Y.Z] - Unreleased, po vydání s datem)."""
    base = ver.split("-", 1)[0]
    if not re.search(r"^## \[" + re.escape(base) + r"\]", _read("CHANGELOG.md"), re.M):
        return [f"CHANGELOG.md: chybí sekce '## [{base}] - Unreleased'"]
    return []


def main(argv: list) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")  # konzole Windows bez UTF-8 nespadne na znacích ✓ a …
    except Exception:
        pass
    if len(argv) != 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    check_only = argv[1] == "--check"
    ver = (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip() if check_only else argv[1].strip().lstrip("vV")
    if not SEMVER_RE.match(ver):
        print(f"[!] '{ver}' není platný semver (např. 0.35.0-dev.1 nebo 0.35.0).")
        return 1
    problems, changed = apply(ver, write=not check_only)
    if not check_only:
        for c in changed:
            print(f"  [✓] {c}")
        if not changed:
            print("  [-] Beze změny (verze už je všude nastavená).")
    problems += check_no_literals()
    problems += check_changelog(ver)
    if check_only:                      # při povýšení na vydání se odznak release mění až potom (scripts/release.py)
        sys.path.insert(0, str(ROOT / "scripts"))
        import badges
        problems += badges.check(ver)
    if problems:
        print("[!] Nalezené problémy:")
        for p in problems:
            print("   -", p)
        return 1
    print(f"[✓] Verze {ver} je konzistentní.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
