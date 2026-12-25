#!/usr/bin/env python3
# ==============================================================================
# TRACKFORGE - SADA NÁSTROJŮ: ZABALENÍ (scripts/tools/package.py)
# ==============================================================================
"""
Převzato z HB Clusteru 2.17.0-dev.16 (scripts/tools, https://github.com/maseklab/hb-cluster) a zúženo na FFmpeg
a MKVToolNix. Sady obou programů jsou samostatné; opravy se přenášejí ručně oběma směry.

  python3 package.py platform --platform linux|linux_arm64|windows --bin DIR --build-info build-info.json \
      --tag tools-RRRR.MM.DD --versions JSON --recipe HASH --commit SHA --dist DIST
      Jeden archiv pro jednu platformu (DIST/tf-tools-…-linux-amd64.tar.xz / -linux-arm64.tar.xz / -windows-x64.zip)
      + popis DIST/<platforma>.json (soubory, SHA-256, velikosti). V archivu jsou nástroje,
      MANIFEST.json a LICENSES.md.

  python3 package.py set --tag … --versions … --recipe … --commit … --suite bookworm --fragments DIST/*.json \
      --sources DIR --dist OUT [--run-url URL]
      Celá sada: OUT/tools.json (popis pro TrackForge), OUT/SHA256SUMS, archiv zdrojů OUT/tf-tools-…-sources.tar,
      text a název vydání OUT/release-notes.md, OUT/release-title.txt; archivy platforem z DIST zkopíruje do OUT.

Archivy jsou stabilní: pevné pořadí souborů, čas = datum sady, vlastník root – stejné vstupy => stejné bajty.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import zipfile

SCHEMA = 1
# Klíče nástrojů a jména souborů
TOOLS = ("ffmpeg", "ffprobe", "mkvmerge", "mkvpropedit", "mkvextract")
TOOL_FILES = {"linux": {t: t for t in TOOLS}, "linux_arm64": {t: t for t in TOOLS}, "windows": {t: t + ".exe" for t in TOOLS}}
TOOL_PRODUCT = {t: "ffmpeg" if t.startswith("ff") else "mkvtoolnix" for t in TOOLS}
ARCHIVE_SUFFIX = {"linux": "linux-amd64.tar.xz", "linux_arm64": "linux-arm64.tar.xz", "windows": "windows-x64.zip"}
PLATFORM_LABEL = {"linux": "Linux x86-64 (amd64)", "linux_arm64": "Linux ARM64 (aarch64)", "windows": "Windows x64"}


def set_stem(tag: str) -> str:
    return "tf-tools-" + tag[len("tools-"):] if tag.startswith("tools-") else "tf-tools-" + tag


def archive_name(tag: str, platform: str) -> str:
    return f"{set_stem(tag)}-{ARCHIVE_SUFFIX[platform]}"


def set_epoch(tag: str) -> int:
    """Čas souborů v archivech = půlnoc UTC dne sady (z názvu tools-RRRR.MM.DD[-N])."""
    try:
        d = datetime.datetime.strptime(tag[len("tools-"):len("tools-") + 10], "%Y.%m.%d")
    except ValueError:
        d = datetime.datetime(2026, 1, 1)
    return int(d.replace(tzinfo=datetime.timezone.utc).timestamp())


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def licenses_md(platform: str, versions: dict, tag: str, build: dict) -> str:
    v = versions
    src = f"{set_stem(tag)}-sources.tar"
    lines = [
        f"# Licenses – TrackForge tool set {tag} ({PLATFORM_LABEL[platform]})", "",
        "TrackForge (MIT License) distributes these third-party tools. Each tool keeps its own license. TrackForge is not "
        "affiliated with the FFmpeg or MKVToolNix projects.", "",
        "| Tool | Version | License | How this file was made |", "|---|---|---|---|",
    ]
    if platform == "windows":
        lines += [
            f"| ffmpeg.exe, ffprobe.exe | {v['ffmpeg']} | LGPL-2.1-or-later | built from the FFmpeg release source with "
            "MinGW-w64, no external libraries except dav1d (AV1 decoder, BSD-2-Clause), zlib (Zlib license), bzip2 (bzip2 "
            "license) and GNU libiconv (LGPL-2.1-or-later), all built from source and linked statically |",
            f"| mkvmerge.exe, mkvpropedit.exe, mkvextract.exe | {v['mkvtoolnix']} | GPL-2.0 | official MKVToolNix portable "
            "release, unmodified |",
        ]
    else:
        lines += [
            f"| ffmpeg, ffprobe | {v['ffmpeg']} | LGPL-2.1-or-later | built from the FFmpeg release source, no external "
            "libraries except dav1d (AV1 decoder, BSD-2-Clause), zlib and bzip2 (linked statically); needs only glibc |",
            f"| mkvmerge, mkvpropedit, mkvextract | {v['mkvtoolnix']} | GPL-2.0 | official MKVToolNix package for Debian "
            f"{build.get('debian', '')} (mkvtoolnix.download), packed with staticx |",
            "",
            f"**staticx** {build.get('staticx', '')} (GPL-2.0) packs `mkvmerge`, `mkvpropedit` and `mkvextract` into "
            "self-contained files: its small bootloader and the Debian libraries listed below are inside them (each under "
            "its own license, see `/usr/share/doc/<package>/copyright` in Debian).",
        ]
        libs = ((build.get("debian_libs") or {}).get("libraries")) or []
        if libs:
            lines += ["", "| Bundled library | Debian package | Version | Source package |", "|---|---|---|---|"]
            for lb in libs:
                lines.append(f"| `{os.path.basename(lb['path'])}` | {lb['package']} | {lb['version']} | "
                             f"{lb['source']} {lb['source_version']} |")
    lines += [
        "", "## Source code", "",
        f"The complete corresponding source code is published next to this archive in the same GitHub release "
        f"(`{src}`): FFmpeg (with the libraries built into it), MKVToolNix, "
        "staticx and the Debian source packages of the bundled libraries. "
        "The build scripts are in the TrackForge repository, folder "
        "`scripts/tools/` (https://github.com/maseklab/trackforge).", "",
    ]
    return "\n".join(lines)


def cmd_platform(a) -> int:
    plat = a.platform
    versions = json.loads(a.versions)
    build = json.load(open(a.build_info, encoding="utf-8")) if a.build_info else {}
    files = {}
    blobs = []
    for tool, fn in TOOL_FILES[plat].items():
        p = os.path.join(a.bin, fn)
        if not os.path.isfile(p):
            raise RuntimeError(f"{plat}: {fn} is missing in {a.bin}")
        data = open(p, "rb").read()
        files[tool] = {"name": fn, "sha256": sha256_bytes(data), "size": len(data),
                       "version": versions[TOOL_PRODUCT[tool]]}
        blobs.append((fn, data, 0o755 if (plat != "windows" or fn.endswith(".exe")) else 0o644))
    manifest = {
        "schema": SCHEMA, "set": a.tag, "platform": plat, "versions": versions, "files": files,
        "recipe": a.recipe, "commit": a.commit,
        "build": {k: v for k, v in build.items() if k != "debian_libs"},
        "bundled_libraries": [{k: lb[k] for k in ("path", "package", "version", "source", "source_version", "used_by")}
                              for lb in ((build.get("debian_libs") or {}).get("libraries") or [])],
    }
    blobs.append(("MANIFEST.json", (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644))
    blobs.append(("LICENSES.md", licenses_md(plat, versions, a.tag, build).encode("utf-8"), 0o644))
    blobs.sort(key=lambda x: x[0])

    os.makedirs(a.dist, exist_ok=True)
    name = archive_name(a.tag, plat)
    out = os.path.join(a.dist, name)
    epoch = set_epoch(a.tag)
    if plat == "windows":
        dt = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).timetuple()[:6]
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for fn, data, mode in blobs:
                zi = zipfile.ZipInfo(fn, date_time=dt)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = (0o100000 | mode) << 16
                z.writestr(zi, data)
    else:
        with tarfile.open(out, "w:xz", format=tarfile.PAX_FORMAT, preset=6) as tf:
            for fn, data, mode in blobs:
                ti = tarfile.TarInfo(fn)
                ti.size, ti.mode, ti.mtime = len(data), mode, epoch
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = "root"
                tf.addfile(ti, io.BytesIO(data))
    frag = {"platform": plat, "archive": {"name": name, "sha256": sha256_file(out), "size": os.path.getsize(out)},
            "files": files, "build": manifest["build"]}
    with open(os.path.join(a.dist, f"{plat}.json"), "w", encoding="utf-8") as f:
        json.dump(frag, f, indent=2, sort_keys=True)
    print(f"{name}: {frag['archive']['size']} B sha256={frag['archive']['sha256']}")
    for t, fi in files.items():
        print(f"  {fi['name']:18s} {fi['size']:>10d} B  {fi['sha256']}")
    return 0


def tar_dir(src_dir: str, out: str, epoch: int) -> None:
    """Archiv složky (bez komprese – soubory uvnitř už komprimované jsou), pevné pořadí a časy."""
    base = os.path.basename(out)[:-len(".tar")]
    with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tf:
        for dp, dns, fns in os.walk(src_dir):
            dns.sort()
            for fn in sorted(fns):
                p = os.path.join(dp, fn)
                rel = os.path.relpath(p, src_dir).replace(os.sep, "/")
                ti = tf.gettarinfo(p, arcname=f"{base}/{rel}")
                ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = epoch, 0, 0, "root", "root"
                ti.mode = 0o644
                with open(p, "rb") as f:
                    tf.addfile(ti, f)


def cmd_set(a) -> int:
    versions = json.loads(a.versions)
    os.makedirs(a.dist, exist_ok=True)
    platforms = {}
    for fp in a.fragments:
        fr = json.load(open(fp, encoding="utf-8"))
        plat = fr.pop("platform")
        src = os.path.join(os.path.dirname(fp), fr["archive"]["name"])
        if sha256_file(src) != fr["archive"]["sha256"]:
            raise RuntimeError(f"{fr['archive']['name']}: SHA-256 does not match its description")
        if os.path.abspath(os.path.dirname(src)) != os.path.abspath(a.dist):
            shutil.copyfile(src, os.path.join(a.dist, fr["archive"]["name"]))
        platforms[plat] = fr
    missing = [p for p in TOOL_FILES if p not in platforms]
    if missing:
        raise RuntimeError(f"tool set is incomplete, missing platforms: {missing}")

    src_name = f"{set_stem(a.tag)}-sources.tar"
    src_out = os.path.join(a.dist, src_name)
    tar_dir(a.sources, src_out, set_epoch(a.tag))
    manifest = {
        "schema": SCHEMA, "set": a.tag,
        "created": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "commit": a.commit, "recipe": a.recipe, "debian": a.suite, "versions": versions,
        "platforms": {k: platforms[k] for k in sorted(platforms)},
        "sources": {"name": src_name, "sha256": sha256_file(src_out), "size": os.path.getsize(src_out)},
    }
    with open(os.path.join(a.dist, "tools.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    names = sorted([fr["archive"]["name"] for fr in platforms.values()] + [src_name, "tools.json"])
    with open(os.path.join(a.dist, "SHA256SUMS"), "w", encoding="utf-8", newline="\n") as f:
        for n in names:
            f.write(f"{sha256_file(os.path.join(a.dist, n))}  {n}\n")

    notes = [
        "Tool set for TrackForge, built and tested by GitHub Actions"
        + (f" ([run]({a.run_url}))" if a.run_url else "") + ". This is not a TrackForge release.", "",
        "| Tool | Version | Linux (amd64, arm64) | Windows (x64) |", "|---|---|---|---|",
        f"| FFmpeg, FFprobe | {versions['ffmpeg']} | own LGPL build | own LGPL build |",
        f"| MKVToolNix (mkvmerge, mkvpropedit, mkvextract) | {versions['mkvtoolnix']} | official Debian package | official portable release |",
        "",
        "Files: one archive per platform, `tools.json` (description with SHA-256 of every file), `SHA256SUMS` and "
        f"`{src_name}` with the complete source code. Licenses: `LICENSES.md` in each archive.",
    ]
    with open(os.path.join(a.dist, "release-notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(notes) + "\n")
    with open(os.path.join(a.dist, "release-title.txt"), "w", encoding="utf-8") as f:
        f.write(f"Tools {a.tag[len('tools-'):]} – FFmpeg {versions['ffmpeg']}, "
                f"MKVToolNix {versions['mkvtoolnix']}\n")
    print(json.dumps({k: v for k, v in manifest.items() if k != "platforms"}, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="TrackForge tool set: packaging.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("platform", "set"):
        p = sub.add_parser(name)
        p.add_argument("--tag", required=True)
        p.add_argument("--versions", required=True)
        p.add_argument("--recipe", default="")
        p.add_argument("--commit", default="")
        p.add_argument("--dist", required=True)
        if name == "platform":
            p.add_argument("--platform", required=True, choices=sorted(TOOL_FILES))
            p.add_argument("--bin", required=True)
            p.add_argument("--build-info", default="")
        else:
            p.add_argument("--suite", required=True)
            p.add_argument("--fragments", nargs="+", required=True)
            p.add_argument("--sources", required=True)
            p.add_argument("--run-url", default="")
    a = ap.parse_args()
    try:
        return cmd_platform(a) if a.cmd == "platform" else cmd_set(a)
    except Exception as e:
        print(f"::error::{e}" if os.environ.get("GITHUB_ACTIONS") == "true" else f"[x] {e}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
