"""t23 – scripts of a release (0.35.0-dev.11): scripts/release.py in a throw-away copy of this tree with its own "GitHub" (a bare
repository on the disk), the text of the release, the badges. Nothing goes to the network."""
import os
import re
import shutil
import subprocess
import sys

from tfcheck import REPO, Checker, args

ENV = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com", GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com",
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, PYTHONIOENCODING="utf-8")
PARTS = ("Dockerfile", ".gitattributes", "CHANGELOG.md", "README.md", "README.cs.md", "VERSION", "docs", "legacy", "scripts", "trackforge_core")


def main():
    a = args(__doc__)
    c = Checker("t23_release")
    if not shutil.which("git"):
        c.skip("A", "git is not here")
        return c.done()
    work = os.path.join(a.work, "t23")
    if os.path.isdir(work):
        shutil.rmtree(work, onerror=lambda fn, p, _e: (os.chmod(p, 0o700), fn(p)))
    tree, hub = os.path.join(work, "tree"), os.path.join(work, "hub.git")
    os.makedirs(tree)

    def git(*cmd, cwd=tree):
        r = subprocess.run(["git", "-c", "init.defaultBranch=main", *cmd], cwd=cwd, env=ENV, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            raise RuntimeError(f"git {cmd}: {r.stderr}")
        return r.stdout.strip()

    def script(name, *x):
        r = subprocess.run([sys.executable, os.path.join(tree, "scripts", name), *x], cwd=tree, env=ENV, capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def text(name):
        with open(os.path.join(tree, name), encoding="utf-8-sig") as fh:
            return fh.read()
    version = open(os.path.join(REPO, "VERSION"), encoding="utf-8-sig").read().strip()
    ver = version.split("-")[0]
    if version == ver:
        c.skip("A", f"{version} is a release already")
        return c.done()
    git("init", "--bare", hub, cwd=work)
    git("init")
    # as on the author's Windows: CRLF in the folder, LF in the history – from the first commit, the tree itself may have CRLF
    git("config", "core.autocrlf", "true")
    with open(os.path.join(tree, "old.txt"), "w", encoding="utf-8") as fh:
        fh.write("the state before\n")
    git("add", ".")
    git("commit", "-m", "Old main")
    git("checkout", "-b", "dev")
    git("rm", "-q", "old.txt")
    for p in PARTS:
        src = os.path.join(REPO, p)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(tree, p), ignore=shutil.ignore_patterns("__pycache__", "*.json.bak"))
        else:
            shutil.copy(src, os.path.join(tree, p))
    with open(os.path.join(tree, ".gitignore"), "w", encoding="utf-8") as fh:
        fh.write("__pycache__/\n")
    git("add", ".")
    git("commit", "-m", "Development")
    git("remote", "add", "origin", hub)
    git("push", "-q", "origin", "main", "dev")
    for p in ("CHANGELOG.md", "Dockerfile", "VERSION", "legacy/TrackForge.py", "scripts/release.py", "trackforge_core/__init__.py"):
        os.remove(os.path.join(tree, p))
    git("checkout", "--", ".")
    start = git("rev-parse", "dev"), git("rev-parse", "main")
    date = "2027-01-05"

    rc, out = script("bump_version.py", "--check")
    c.check("A1 version, changelog and badges fit together", rc == 0, out)
    rc, out = script("release.py", ver, "--date", date, "--offline")
    c.check("A2 without --apply nothing changes", rc == 0 and "jen výpis" in out and (git("rev-parse", "dev"), git("rev-parse", "main")) == start
            and not git("status", "--porcelain"), out)
    for n, (what, given, said) in enumerate((("another version", ("9.9.9", "--offline", "--apply"), "nepatří"),
                                             ("a bad version", (version, "--offline", "--apply"), "není verze"),
                                             ("a bad date", (ver, "--date", "5. 1.", "--offline", "--apply"), "není datum")), 3):
        rc, out = script("release.py", *given)
        c.check(f"A{n} {what} is refused", rc != 0 and said in out and git("rev-parse", "dev") == start[0], out)
    with open(os.path.join(tree, "README.md"), "a", encoding="utf-8") as fh:
        fh.write("\n")
    rc, out = script("release.py", ver, "--offline", "--apply")
    c.check("A6 changes that are not committed stop it", rc != 0 and "necommitnuté" in out, out)
    git("commit", "-am", "Not pushed")
    rc, out = script("release.py", ver, "--offline", "--apply")
    c.check("A7 a dev that is not on GitHub stops it", rc != 0 and "není stejná jako na GitHubu" in out and git("rev-parse", "main") == start[1], out)
    git("push", "-q", "origin", "dev")

    rc, out = script("release.py", ver, "--date", date, "--offline", "--apply")
    c.check("B1 the release is made", rc == 0 and f"git push origin v{ver}" in out and git("rev-parse", "--abbrev-ref", "HEAD") == "dev", out)
    c.check("B2 main has one commit more with the whole content of dev", git("rev-list", "--count", "main") == "2" and git("log", "-1", "--format=%s", "main") == f"TrackForge v{ver}"
            and git("rev-parse", "main^{tree}") == git("rev-parse", "dev^{tree}") == git("rev-parse", f"v{ver}^{{tree}}") and "old.txt" not in git("ls-tree", "--name-only", "main"))
    c.check("B3 dev knows about main, nothing is left over", git("merge-base", "main", "dev") == git("rev-parse", "main") and not git("status", "--porcelain"))
    c.check("B3 the image: version in its label, packages of Debian as of this day", f'image.version="{ver}"' in text("Dockerfile") and f"ARG DEBIAN_REFRESH={date}" in text("Dockerfile"))
    c.check("B4 version, date and badge", text("VERSION").strip() == ver and f"## [{ver}] - {date}\n" in text("CHANGELOG.md") and "Unreleased" not in text("CHANGELOG.md")
            and f"release: v{ver}" in text("docs/badges/release.svg") and script("bump_version.py", "--check")[0] == 0)
    def ends(p):
        with open(os.path.join(tree, p), "rb") as fh:
            b = fh.read()
        return b.count(b"\r\n") == b.count(b"\n") > 0
    blob = subprocess.run(["git", "show", "main:CHANGELOG.md"], cwd=tree, env=ENV, capture_output=True).stdout
    c.check("B4 line ends: CRLF in the folder, LF in the history", all(map(ends, ("CHANGELOG.md", "VERSION", "legacy/TrackForge.py"))) and b"\r" not in blob)
    c.check("B5 nothing was pushed", git("ls-remote", "origin", "refs/heads/main").split()[0] == start[1] and not git("ls-remote", "--tags", "origin"))
    rc, out = script("release_notes.py", f"v{ver}")
    c.check(f"B6 text of the release ({len(out.split())} words)", rc == 0 and ("### Added" in out or "### Fixed" in out) and "### Installation" in out and "## [" not in out and len(out) < 100_000, out[-300:])
    c.check("B7 a version without a section has no text", script("release_notes.py", "v9.9.9")[0] != 0)
    rc, out = script("release.py", ver, "--offline", "--apply")
    c.check("B8 the same version cannot be released again", rc != 0 and "už je vydaná" in out, out)

    for name, other in (("README.md", "README.cs.md"), ("README.cs.md", "README.md")):
        with open(os.path.join(REPO, name), encoding="utf-8") as fh:
            t = fh.read()
        links = [x for x in re.findall(r'(?:\]\(|src="|href=")([^)"#]+)', t) if "://" not in x]
        gone = [x for x in links if not os.path.exists(os.path.join(REPO, x))]
        heads = {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^## (.+)$", t, re.M)}
        lost = [x for x in re.findall(r'(?:\]\(|href=")#([^)"]+)', t) if x not in heads]
        c.check(f"C {name}: {len(links)} links lead somewhere, the other language is linked", not gone and not lost and other in links, f"{gone} {lost}")
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
