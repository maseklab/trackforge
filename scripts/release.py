#!/usr/bin/env python3
# ==============================================================================
# TRACKFORGE - VYDÁNÍ VERZE (scripts/release.py)
# ==============================================================================
"""
Připraví vydání LOKÁLNĚ. Nikdy nic nepushuje a nic nemaže na GitHubu – na konci vypíše příkazy `git push`, které
spustí autor. Bez --apply jen vypíše, co by udělal (nic nemění, z GitHubu jen čte). Postup je z HB Clusteru.

    python scripts/release.py 0.35.0                         # jen výpis
    python scripts/release.py 0.35.0 --date 2027-01-05 --apply

Kroky:
  1. kontrola: větev dev bez necommitnutých změn a stejná jako na GitHubu (ty testy prošly), lokální main existuje,
     sada nástrojů v trackforge_core/toolset.json se shoduje se zveřejněnou (--offline = bez GitHubu)
  2. git fetch origin --tags, posun lokální main na origin/main (jen dopředu – vlastní commity na main vydání zastaví)
  3. scripts/bump_version.py <verze>, odznaky (scripts/badges.py), CHANGELOG „Unreleased“ -> datum
  4. commit na dev „Release v<verze>“
  5. main <- squash dev („TrackForge v<verze>“), značka v<verze>, dev <- „merge -s ours main“ (obsah dev se nemění)
  6. výpis příkazů git push. Po push značky vytvoří GitHub vydání sám (.github/workflows/release.yml), až testy na main projdou.
"""
import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import badges  # noqa: E402

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def git(*args) -> str:
    # do historie jdou vždy LF; checkout a merge podle nastavení gitu, ať na Windows zůstanou v pracovní složce CRLF
    lf = ["-c", "core.autocrlf=input", "-c", "core.safecrlf=false"] if args[0] in ("status", "commit") else []
    r = subprocess.run(["git", *lf, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"[x] git {' '.join(args)} selhal: {((r.stderr or '') + (r.stdout or '')).strip()}")
    return (r.stdout or "").strip()


def git_ok(*args) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def changes() -> str:
    """Necommitnuté změny (samotné konce řádků se nepočítají)."""
    return git("status", "--porcelain", "--untracked-files=no")


def remote(ref: str) -> str:
    out = git("ls-remote", "origin", ref).split()
    return out[0] if out else ""


def check_state(tag: str, offline: bool) -> None:
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "dev":
        raise SystemExit(f"[x] Vydání se dělá z větve dev (teď: {branch}).")
    if changes():
        raise SystemExit("[x] Ve větvi dev jsou necommitnuté změny – nejdřív je commitni.")
    if not git("branch", "--list", "main"):
        raise SystemExit("[x] Chybí lokální větev main (git branch main origin/main).")
    if git("tag", "-l", tag) or remote(f"refs/tags/{tag}"):
        raise SystemExit(f"[x] Verze {tag} už je vydaná (značka existuje).")
    if git("rev-parse", "dev") != remote("refs/heads/dev"):
        raise SystemExit("[x] Lokální dev není stejná jako na GitHubu – nejdřív git push a počkej na testy.")
    if offline:
        print("[!] Sada nástrojů se neporovnala se zveřejněnou (--offline).")
    elif subprocess.run([sys.executable, str(ROOT / "scripts" / "pin_tools.py"), "--check"], cwd=ROOT).returncode:
        raise SystemExit("[x] Sada nástrojů se neshoduje se zveřejněnou.")


def sync_main(apply: bool) -> None:
    """Lokální main = main na GitHubu (jen posun dopředu)."""
    if not apply:
        print("[=] Lokální main odpovídá GitHubu." if git("rev-parse", "main") == remote("refs/heads/main")
              else "[plan] main se posune na stav GitHubu.")
        return
    git("fetch", "origin", "--tags")
    if git("rev-parse", "main") == git("rev-parse", "origin/main"):
        print("[=] Lokální main odpovídá GitHubu.")
    elif git_ok("merge-base", "--is-ancestor", "main", "origin/main"):
        git("branch", "-f", "main", "origin/main")
        print("[>] main posunuta na stav GitHubu.")
    else:
        raise SystemExit("[x] Lokální main má commity, které na GitHubu nejsou. Nejdřív to vyřeš, pak spusť vydání znovu.")
    if not git_ok("merge-base", "--is-ancestor", "main", "dev"):
        raise SystemExit("[x] Na main je commit, který dev nezná. Nejdřív ho přenes do dev (git merge main), pak spusť vydání znovu.")


def dated_changelog(ver: str, date_s: str):
    """Nový obsah CHANGELOG.md (bajty); chybějící sekce zastaví vydání dřív, než se cokoli změní."""
    raw = (ROOT / "CHANGELOG.md").read_bytes().decode("utf-8")
    new, n = re.subn(r"^(## \[" + re.escape(ver) + r"\] - )Unreleased(?=[ \t]*\r?$)", r"\g<1>" + date_s, raw, count=1, flags=re.M)
    if n != 1:
        raise SystemExit(f"[x] CHANGELOG.md nemá sekci '## [{ver}] - Unreleased'.")
    return new.encode("utf-8")


def main() -> int:
    try:
        sys.stdout.reconfigure(errors="replace", line_buffering=True)
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="verze vydání, např. 0.35.0 (bez -dev)")
    ap.add_argument("--date", default=datetime.date.today().isoformat(), help="datum vydání RRRR-MM-DD (výchozí dnes)")
    ap.add_argument("--offline", action="store_true", help="neporovnávat sadu nástrojů se zveřejněnou")
    ap.add_argument("--apply", action="store_true", help="opravdu provést (bez něj jen výpis kroků)")
    a = ap.parse_args()
    ver, tag = a.version.strip().lstrip("v"), "v" + a.version.strip().lstrip("v")
    if not SEMVER_RE.match(ver):
        raise SystemExit(f"[x] '{ver}' není verze vydání ve tvaru X.Y.Z")
    try:
        datetime.date.fromisoformat(a.date)
    except ValueError:
        raise SystemExit(f"[x] '{a.date}' není datum ve tvaru RRRR-MM-DD")
    now = (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip()
    if now.split("-")[0] != ver:
        raise SystemExit(f"[x] Ve VERSION je {now}, to nepatří k vydání {ver}.")
    name = f"TrackForge {tag}"
    print(f"{name} ({a.date})" + ("" if a.apply else " – jen výpis, nic se nemění (přidej --apply)"))
    check_state(tag, a.offline)
    changelog = dated_changelog(ver, a.date)
    sync_main(a.apply)

    def write():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "bump_version.py"), ver], cwd=ROOT, check=True)
        badges.write_all(ver)
        (ROOT / "CHANGELOG.md").write_bytes(changelog)
        # vrstva s balíčky Debianu se obnoví jen při vydání (opravy zranitelností); dev verze ji berou z mezipaměti
        image = ROOT / "Dockerfile"
        image.write_bytes(re.sub(rb"(ARG DEBIAN_REFRESH=)[0-9-]+", rb"\g<1>" + a.date.encode(), image.read_bytes()))
        subprocess.run([sys.executable, str(ROOT / "scripts" / "bump_version.py"), "--check"], cwd=ROOT, check=True)

    def commit():
        git("commit", "-a", "-m", f"Release {tag}")

    def squash():
        git("checkout", "main")
        try:
            git("merge", "--squash", "dev")
            git("commit", "-m", name)
            if git("rev-parse", "main^{tree}") != git("rev-parse", "dev^{tree}"):
                raise SystemExit("[x] main se po sloučení liší od dev – vydání není v pořádku, nic nepushuj.")
            git("tag", "-a", tag, "-m", name)
        finally:
            git("checkout", "dev")
        git("merge", "-s", "ours", "--no-edit", "-m", f"Sync dev with release {tag}", "main")

    for text, fn in ((f"verze {now} -> {ver}, odznaky, CHANGELOG s datem {a.date}", write), (f"commit na dev „Release {tag}“", commit),
                     (f"main <- squash dev („{name}“), značka {tag}, dev <- merge -s ours main", squash)):
        print(("[>] " if a.apply else "[plan] ") + text)
        if a.apply:
            fn()
    print("\n" + ("Hotovo lokálně." if a.apply else "Nic nezměněno (bez --apply).") + " Na GitHub pak pushuje autor (dva samostatné příkazy):")
    print("  git push origin main dev")
    print(f"  git push origin {tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
