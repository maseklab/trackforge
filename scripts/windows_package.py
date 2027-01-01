"""Builds TrackForge-Windows.zip: the program, its pages and TrackForge.exe, and TrackForge-Windows.json for the automatic update.

  npm ci && npm run build
  python scripts/windows_package.py --out dist             needs MinGW-w64 (x86_64-w64-mingw32-gcc, -windres)
  python scripts/windows_package.py --out dist --no-exe    without it, only for tests on Linux

The package does not carry Python, libraries or tools: TrackForge.exe finds or installs Python, everything else is downloaded on the first
start (windows/run.pyw)."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "TrackForge-Windows"
# what belongs to the program (folder app); nothing else gets in
FILES = ["VERSION", "LICENSE", "THIRD-PARTY-NOTICES.md", "CHANGELOG.md", "requirements.txt", "requirements-web.txt"]
TREES = {"trackforge_core": (".py", ".json", ".npz"), "trackforge_web": (".py",), "web": (".html", ".js", ".css", ".svg", ".woff2", ".png", ".txt"), "windows": (".py", ".pyw", ".bat", ".ico", ".txt")}
CRLF = (".bat", ".txt")

RC = r'''#include <windows.h>
1 ICON "trackforge.ico"
1 24 "manifest.xml"
VS_VERSION_INFO VERSIONINFO
FILEVERSION @COMMA@
PRODUCTVERSION @COMMA@
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_APP
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904B0"
    BEGIN
      VALUE "CompanyName", "MasekLab\0"
      VALUE "FileDescription", "TrackForge\0"
      VALUE "FileVersion", "@DOT@\0"
      VALUE "InternalName", "TrackForge.exe\0"
      VALUE "LegalCopyright", "Copyright (C) 2026 Petr Masek (MasekLab)\0"
      VALUE "OriginalFilename", "TrackForge.exe\0"
      VALUE "ProductName", "TrackForge\0"
      VALUE "ProductVersion", "@DOT@\0"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x409, 1200
  END
END
'''
XML = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" processorArchitecture="*" name="MasekLab.TrackForge" type="win32"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application><supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/></application></compatibility>
</assembly>
'''
LAUNCHER = "1.0.0.0"          # version of the launcher itself; it changes only with launcher.c, so the file stays the same between versions


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8-sig") as fh:
        return fh.read()


def build_exe(out):
    with tempfile.TemporaryDirectory() as t:
        shutil.copy(os.path.join(ROOT, "windows", "trackforge.ico"), t)
        for n, text in (("manifest.xml", XML), ("tf.rc", RC.replace("@COMMA@", LAUNCHER.replace(".", ",")).replace("@DOT@", LAUNCHER)), ("tf.c", read("windows", "launcher.c"))):
            with open(os.path.join(t, n), "w", encoding="utf-8") as fh:
                fh.write(text)
        subprocess.run(["x86_64-w64-mingw32-windres", "tf.rc", "-O", "coff", "-o", "tf.o"], cwd=t, check=True)
        # without the time of the build: the same source gives the same file
        subprocess.run(["x86_64-w64-mingw32-gcc", "-municode", "-mwindows", "-O2", "-s", "-Wall", "-Wextra", "-Wl,--no-insert-timestamp", "tf.c", "tf.o", "-o", out, "-lshell32", "-ladvapi32", "-luser32"],
                       cwd=t, check=True)


def content(rel):
    """Bytes of a file for Windows: texts people open in Notepad and scripts of the command line get CRLF."""
    with open(os.path.join(ROOT, rel), "rb") as fh:
        b = fh.read()
    if rel.endswith((".py", ".pyw", ".js", ".css", ".html", ".json", ".md", ".svg")) or os.path.basename(rel) in ("VERSION", "LICENSE"):
        return b.replace(b"\r\n", b"\n")                    # the same package from a working copy with CRLF
    if rel.endswith(CRLF):
        return b.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return b


def collect():
    out = {}
    for n in FILES:
        out["app/" + n] = content(n)
    for tree, ext in TREES.items():
        for d, dirs, names in os.walk(os.path.join(ROOT, tree)):
            dirs[:] = sorted(x for x in dirs if x != "__pycache__")
            for n in sorted(names):
                rel = os.path.relpath(os.path.join(d, n), ROOT).replace(os.sep, "/")
                if n.endswith(ext):
                    out["app/" + rel] = content(rel)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-exe", action="store_true")
    a = ap.parse_args()
    version = read("VERSION").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[a-z]+\.\d+)?", version):
        sys.exit("wrong VERSION")
    if not os.path.exists(os.path.join(ROOT, "web", "vendor", "vue.js")):
        sys.exit("web/vendor is missing: npm ci && npm run build")
    os.makedirs(a.out, exist_ok=True)
    files = collect()
    if not a.no_exe:
        exe = os.path.join(os.path.abspath(a.out), "TrackForge.exe")
        build_exe(exe)
        with open(exe, "rb") as fh:
            files["app/windows/root/TrackForge.exe"] = fh.read()
        os.remove(exe)
    for n in ("LICENSE", "VERSION"):
        files["app/windows/root/" + n] = files["app/" + n].replace(b"\n", b"\r\n")
    for k in [k for k in files if k.startswith("app/windows/root/")]:
        files[k[len("app/windows/root/"):]] = files[k]        # the same files next to the folder app; an update renews them from there
    zp = os.path.join(a.out, NAME + ".zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for k in sorted(files):
            i = zipfile.ZipInfo("TrackForge/" + k, (2026, 1, 1, 0, 0, 0))
            i.compress_type, i.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(i, files[k])
    with open(zp, "rb") as fh:
        b = fh.read()
    with open(os.path.join(a.out, NAME + ".json"), "w", encoding="utf-8") as fh:
        json.dump({"version": version, "file": NAME + ".zip", "size": len(b), "sha256": hashlib.sha256(b).hexdigest()}, fh, indent=1)
    print(f"{zp}: {version}, {len(files)} files, {len(b) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
