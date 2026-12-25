#!/usr/bin/env python3
# ==============================================================================
# TRACKFORGE - SADA NÁSTROJŮ: ZKOUŠKA (scripts/tools/test_toolset.py)
# ==============================================================================
"""
Převzato z HB Clusteru 2.17.0-dev.16 (scripts/tools, https://github.com/maseklab/hb-cluster) a zúženo na FFmpeg
a MKVToolNix. Sady obou programů jsou samostatné; opravy se přenášejí ručně oběma směry.

Vyzkouší sadu nástrojů jedné platformy stejnými úkony, jaké dělá TrackForge:
  - každý nástroj se spustí a nahlásí očekávanou verzi (FFmpeg navíc licenci LGPL a potřebné části),
  - FFmpeg vyrobí 10 s testovacího videa se dvěma zvuky (AC-3 5.1, FLAC) a titulky SRT,
  - čtení pro měření: PCM bez středového kanálu, natažení atempo, malé šedé snímky, časy prvního paketu (framecrc),
  - převod zvuku (AC-3, E-AC-3, FLAC), ASS -> SRT, framemd5, jádro DTS (bsf dca_core), dekódování AV1 (dav1d),
  - mkvmerge složí soubor s posunutým zvukem, jazyky a titulky PGS, mkvextract vytáhne titulky a tagy, mkvpropedit změní
    název stopy; posun se zkontroluje v časech výsledku.
Pracuje se ve složce s českým názvem – cesty k filmům mají diakritiku a mezery i na Windows.

  python3 test_toolset.py --dir SLOŽKA --platform linux|linux_arm64|windows [--versions JSON] [--work DIR]
  python3 test_toolset.py --fragment DIST/linux.json --platform linux      (archiv leží vedle popisu)

--fragment: popis platformy z package.py – ověří SHA-256 archivu i každého souboru a vezme z něj očekávané verze.
--exec-wrapper (ladění): program, přes který se nástroje spouštějí, např. "wine64" pro sadu Windows na Linuxu.
Jen standardní knihovna Pythonu. Návratový kód 0 = vše prošlo.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from package import TOOL_FILES, TOOL_PRODUCT  # noqa: E402

SUB_TEXT = "Příliš žluťoučký kůň úpěl ďábelské ódy"   # diakritika: titulky musí projít jako UTF-8
SRT = ("1\n00:00:01,000 --> 00:00:03,000\n" + SUB_TEXT + "\n\n"
       "2\n00:00:05,000 --> 00:00:07,500\nTrackForge test\n\n")
SHIFT_MS = 250            # posun zvuku ve zkoušce mkvmerge --sync
# AV1, 128x72, 10 bitů, 6 snímků – umělý obraz (testsrc2, SVT-AV1); sada sama kodér AV1 nemá
AV1_SAMPLE = base64.b64decode(
    "EgAKCgAAAAM3+ONXzgIyqwQUAKXwJN1tX8b+hhX/fx8CR1/ZuGiBS5xUr5+A5sGWMnZkqBmDnGtsPkwZRQdkI0rqNjuGEFBG9AsQyL3hyiyX6q"
    "4Vy6IWG9DrfsrKhCB5nmd1mfn3nPYMddQtU5dSl/7n3AwS7A3Ey2KL2ZdiYeZQkiD4xaR5n5V76tjjGE95NT0Ch+pabNlvG8JXo/oc+Dvsv9Bx"
    "RHPIrE1/OCvbG5kSmTtgtFSZ2pUNlww0icDZTv/P7MlJqfDxBebBjxIFRDPjv7UJZ4SHSaEntmaEIN+x4oFrXAjPKrinJ79vQGQLeca+HNMBla"
    "X+2l6s4YTE3tiXxZlf/o0PgcoidtFaxJ2t5+bN9ureo4PLV1tVMqPv6Bg392gt/FKin3T2e5TPLCHT4+KSKBt0+DxisYAKZ134LBUlHwNfsjd2"
    "KER8hD+t6h94wUu/NoACtKdo8Xbvs2vgDsaQrJhyr8f/q9f4jc5Wf67vQRoimPLt5TLOl+U7H/LVkIPMdCG1O0aKg1cb9L/9taFoEGek3BmfpX"
    "iblksBk00EB0h7UsWvOM1gGbvB9irXa+L5f2UTJdxWd4oAqS1dT536QR3yrm0ChBidLuzrCCfIAgfBI9hdFr4PHObAi89lU9s4S6SgmfvRgNJa"
    "O/91a4Ejrh50qoG/0R4YrBJzVoOTAfXpafjNI2U5ht1X8sWSV7RXxFU3OhrI/LeMux51hzx2//j0pcApjdI/nkmmVcwJ4SmaTcFPSCASADJXKQ"
    "IAEkkkip7Aj//74M+8AwAAgTZd/Z86wamO6nIbDtccguY7GPKL1zOXz1a6jtMRAi8HPigN9siM6l6O0tNW64wVk2cO/AF/SBBe3Iz3zA+Giy8V"
    "bmlVMh0oAgEEkgAVP4AAAMAAAYAAmCBuiXHnDkhE52ZvgDIYMAMACSTbKn+AAACAAAMAAJIB56qZE69QEgAaAbgSADIUMAYADbYAKn+AAAGAAA"
    "MAAJAvFvESABoBiBIAMhYwCgIAAAAqf4H///4YAAAAAHsGiJ8l")
AV1_FRAMES = 6


class Result:
    def __init__(self):
        self.items = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.items.append({"name": name, "ok": bool(ok), "detail": detail})
        print(("  [ok]   " if ok else "  [FAIL] ") + name + (f" – {detail}" if detail and not ok else ""), flush=True)
        return bool(ok)

    @property
    def failed(self):
        return [i for i in self.items if not i["ok"]]


EXEC_WRAPPER = []


def run(cmd, timeout=600, cwd=None):
    """(návratový kód, výstup stdout+stderr jako text). Výjimka (nespustitelný soubor, vypršení času) => kód -1."""
    t0 = time.time()
    try:
        p = subprocess.run(EXEC_WRAPPER + list(cmd), cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        out = p.stdout.decode("utf-8", "replace")
        rc = p.returncode
    except subprocess.TimeoutExpired:
        out, rc = f"timeout after {timeout} s", -1
    except OSError as e:
        out, rc = str(e), -1
    print(f"    $ {' '.join(os.path.basename(str(c)) if i == 0 else str(c) for i, c in enumerate(cmd))}"
          f"  -> {rc} ({time.time() - t0:.1f} s)", flush=True)
    return rc, out


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(ffprobe: str, path: str) -> dict:
    rc, out = run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], timeout=60)
    if rc != 0:
        return {}
    try:
        return json.loads(out)
    except ValueError:
        return {}


def streams(info: dict, kind: str) -> list:
    return [s for s in info.get("streams") or [] if s.get("codec_type") == kind]


def duration(info: dict) -> float:
    try:
        return float((info.get("format") or {}).get("duration") or 0)
    except ValueError:
        return 0.0


def tag(d: dict, key: str) -> str:
    for k, v in (d.get("tags") or {}).items():
        if k.lower() == key:
            return str(v)
    return ""


def prepare(a, res: Result) -> tuple:
    """Složka se sadou a očekávané verze nástrojů."""
    versions = json.loads(a.versions) if a.versions else {}
    frag = json.load(open(a.fragment, encoding="utf-8")) if a.fragment else {}
    files = frag.get("files") or {}
    for tool, fi in files.items():
        versions.setdefault(TOOL_PRODUCT.get(tool, tool), fi.get("version"))
    d = a.dir
    if frag and not a.archive and not a.dir:
        a.archive = os.path.join(os.path.dirname(os.path.abspath(a.fragment)), frag["archive"]["name"])
    if a.archive:
        if frag:
            res.check("archive SHA-256", sha256_file(a.archive) == frag["archive"]["sha256"], a.archive)
        d = os.path.join(a.work, "set")
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        if a.archive.endswith(".zip"):
            with zipfile.ZipFile(a.archive) as z:
                z.extractall(d)
        else:
            with tarfile.open(a.archive) as tf:
                tf.extractall(d, filter="data") if hasattr(tarfile, "data_filter") else tf.extractall(d)
    for tool, fn in TOOL_FILES[a.platform].items():
        p = os.path.join(d, fn)
        if not res.check(f"file {fn}", os.path.isfile(p) and os.path.getsize(p) > 10000):
            continue
        if tool in files:
            res.check(f"{fn} SHA-256", sha256_file(p) == files[tool]["sha256"])
        if a.platform != "windows":
            os.chmod(p, 0o755)
    return d, versions


def check_versions(res: Result, t: dict, versions: dict) -> None:
    print("versions:", flush=True)
    for tool in ("ffmpeg", "ffprobe"):
        rc, out = run([t[tool], "-hide_banner", "-version"] if tool == "ffmpeg" else [t[tool], "-version"], timeout=60)
        m = re.search(r"version\s+(\S+)", out)
        res.check(f"{tool} version", rc == 0 and bool(m) and (not versions.get("ffmpeg") or m.group(1) == versions["ffmpeg"]),
                  m.group(1) if m else out[-300:])
    rc, out = run([t["ffmpeg"], "-hide_banner", "-L"], timeout=60)
    res.check("ffmpeg license is LGPL", rc == 0 and "GNU Lesser General Public" in out and "GNU General Public License" not in out)
    for tool in ("mkvmerge", "mkvpropedit", "mkvextract"):
        rc, out = run([t[tool], "--version"], timeout=60)
        m = re.search(r"\bv(\d+\.\d+(?:\.\d+)?)", out)
        res.check(f"{tool} version", rc == 0 and bool(m) and (not versions.get("mkvtoolnix") or m.group(1) == versions["mkvtoolnix"]),
                  m.group(1) if m else out[-300:])


def check_ffmpeg_parts(res: Result, ff: str) -> None:
    print("ffmpeg parts used by TrackForge:", flush=True)
    need = {
        "-encoders": ["pcm_s16le", "pcm_s24le", "ac3", "eac3", "flac", "srt", "ass", "mpeg4", "rawvideo"],
        "-decoders": ["libdav1d", "h264", "hevc", "mpeg2video", "vc1", "vp9", "ac3", "eac3", "dca", "truehd", "flac", "aac", "opus",
                      "mp3", "vorbis", "pcm_bluray", "subrip", "ass", "hdmv_pgs_subtitle", "dvd_subtitle"],
        "-bsfs": ["dca_core", "filter_units"],
        "-filters": ["atempo", "pan", "aresample", "scale", "fps", "testsrc2", "sine"],
        "-muxers": ["matroska", "srt", "sup", "framemd5", "framecrc", "s16le", "rawvideo", "data", "ac3", "eac3", "flac"],
        "-demuxers": ["matroska", "mpegts", "mov", "avi", "srt", "sup", "ac3", "eac3", "dts", "dtshd", "truehd", "flac", "wav"],
        "-devices": ["lavfi"],
    }
    for opt, names in need.items():
        rc, out = run([ff, "-hide_banner", opt], timeout=60)
        words = set(re.findall(r"[\w.]+", out))
        miss = [n for n in names if n not in words]
        res.check(f"ffmpeg {opt}", rc == 0 and not miss, f"missing: {', '.join(miss)}" if miss else "")


def pgs_sample() -> bytes:
    """Titulek PGS (.sup): dva obrázky 8x2 body, zobrazit v 1 s a 5 s, smazat v 3 s a 7,5 s."""
    out = b""

    def seg(t, kind, data):
        return b"PG" + struct.pack(">IIBH", int(t * 90000), 0, kind, len(data)) + data
    for n, (on, off) in enumerate(((1.0, 3.0), (5.0, 7.5))):
        def pcs(num, objects):
            head = struct.pack(">HHBHBBBB", 1920, 1080, 0x10, num, 0x80 if objects else 0x00, 0, 0, len(objects))
            return head + b"".join(struct.pack(">HBBHH", 0, 0, 0, x, y) for x, y in objects)
        wds = struct.pack(">BBHHHH", 1, 0, 900, 1000, 8, 2)
        pds = bytes([0, 0, 1, 235, 128, 128, 255])
        rle = b"\x00\x88\x01\x00\x00" * 2                    # 2 řádky: 8x barva 1, konec řádku
        ods = struct.pack(">HBB", 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3, "big") + struct.pack(">HH", 8, 2) + rle
        out += seg(on, 0x16, pcs(2 * n, [(900, 1000)])) + seg(on, 0x17, wds) + seg(on, 0x14, pds) + seg(on, 0x15, ods) + seg(on, 0x80, b"")
        out += seg(off, 0x16, pcs(2 * n + 1, [])) + seg(off, 0x17, wds) + seg(off, 0x80, b"")
    return out


def data_lines(out: str) -> list:
    return [ln for ln in out.splitlines() if ln and not ln.startswith("#")]


def first_packet(ffprobe: str, path: str, idx: int) -> float:
    rc, out = run([ffprobe, "-v", "error", "-select_streams", str(idx), "-show_packets", "-read_intervals", "%+#1",
                   "-show_entries", "packet=pts_time", "-print_format", "json", path], timeout=60)
    try:
        return float(json.loads(out)["packets"][0]["pts_time"])
    except (ValueError, KeyError, IndexError):
        return -1.0


def check_media(res: Result, t: dict, w: str) -> None:
    ff, fp = t["ffmpeg"], t["ffprobe"]
    base = [ff, "-hide_banner", "-nostdin", "-v", "error", "-y"]
    srt, sup = os.path.join(w, "titulky.srt"), os.path.join(w, "titulky.sup")
    with open(srt, "w", encoding="utf-8", newline="\n") as f:
        f.write(SRT)
    with open(sup, "wb") as f:
        f.write(pgs_sample())

    print("test source (FFmpeg):", flush=True)
    src = os.path.join(w, "zdroj.mkv")
    rc, out = run(base + ["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=24:duration=10",
                          "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=10",
                          "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=10", "-i", srt,
                          "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
                          "-c:v", "mpeg4", "-q:v", "4", "-pix_fmt", "yuv420p",
                          "-c:a:0", "ac3", "-b:a:0", "448k", "-ac:a:0", "6", "-c:a:1", "flac", "-c:s", "srt",
                          "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=cze", "-metadata:s:s:0", "language=cze", src])
    info = probe(fp, src)
    ok = rc == 0 and [(s.get("codec_name"), s.get("channels")) for s in streams(info, "audio")] == [("ac3", 6), ("flac", 1)] \
        and [s.get("codec_name") for s in streams(info, "subtitle")] == ["subrip"] and 9.5 < duration(info) < 10.5
    if not res.check("ffmpeg: test source (MPEG-4 + AC-3 5.1 + FLAC + SRT, 10 s)", ok, out[-400:]):
        return

    print("reading for the measurement (FFmpeg):", flush=True)
    pcm = os.path.join(w, "okno.raw")
    for name, af, sec in (("PCM without the centre channel", "pan=mono|c0=0.5*c0+0.5*c1", 4.0),
                          ("atempo 0.95904", "atempo=0.95904000", 4.0 / 0.95904)):
        rc, out = run(base + ["-ss", "2", "-t", "4", "-i", src, "-map", "0:1", "-filter:a", af, "-ac", "1", "-ar", "8000", "-f", "s16le", pcm])
        got = os.path.getsize(pcm) / 16000.0 if os.path.isfile(pcm) else 0.0
        res.check(f"ffmpeg: {name}", rc == 0 and abs(got - sec) < 0.1, f"{got:.3f} s, expected {sec:.3f} s " + out[-300:])
    raw = os.path.join(w, "snimky.raw")
    rc, out = run(base + ["-ss", "1", "-t", "2", "-i", src, "-vf", "scale=64:36,fps=10", "-f", "rawvideo", "-pix_fmt", "gray", raw])
    n = os.path.getsize(raw) / (64 * 36) if os.path.isfile(raw) else 0
    res.check("ffmpeg: small grey frames", rc == 0 and 19 <= n <= 21, f"{n} frames " + out[-300:])
    rc, out = run([ff, "-hide_banner", "-nostdin", "-v", "error", "-copyts", "-i", src, "-map", "0:1", "-c", "copy", "-frames:a", "1",
                   "-f", "framecrc", "-"])
    res.check("ffmpeg: first packet (framecrc)", rc == 0 and len(data_lines(out)) == 1 and "#tb 0:" in out, out[-300:])

    print("conversion (FFmpeg):", flush=True)
    for codec, ext, extra in (("ac3", "ac3", ["-b:a", "448k"]), ("eac3", "eac3", ["-b:a", "640k"]), ("flac", "flac", [])):
        o = os.path.join(w, f"zvuk.{ext}")
        rc, out = run(base + ["-i", src, "-map", "0:1", "-filter:a", "aresample=async=1:first_pts=0,atempo=1.04270938", "-c:a", codec, *extra, o])
        s0 = (streams(probe(fp, o), "audio") or [{}])[0]
        res.check(f"ffmpeg: audio to {codec} 5.1", rc == 0 and (s0.get("codec_name"), s0.get("channels")) == (codec, 6), out[-300:])
    ass = os.path.join(w, "titulky.ass")
    rc, out = run(base + ["-i", src, "-map", "0:s:0", "-c:s", "ass", ass])
    rc2, out2 = run([ff, "-hide_banner", "-nostdin", "-v", "error", "-i", ass, "-map", "0:s:0", "-f", "srt", "-"])
    res.check("ffmpeg: ASS -> SRT (UTF-8)", rc == 0 and rc2 == 0 and SUB_TEXT in out2, (out + out2)[-400:])
    dts = os.path.join(w, "dts.mkv")
    rc, out = run(base + ["-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=2", "-ac", "2", "-c:a", "dca", "-strict", "-2", dts])
    rc2, out2 = run([ff, "-hide_banner", "-nostdin", "-v", "error", "-i", dts, "-map", "0:a", "-c:a", "copy", "-bsf:a", "dca_core",
                     "-f", "framemd5", "-"])
    res.check("ffmpeg: DTS core (bsf dca_core) + framemd5", rc == 0 and rc2 == 0 and len(data_lines(out2)) > 180, (out + out2)[-400:])
    av1 = os.path.join(w, "av1.obu")
    with open(av1, "wb") as f:
        f.write(AV1_SAMPLE)
    rc, out = run([ff, "-hide_banner", "-nostdin", "-v", "error", "-c:v", "libdav1d", "-i", av1, "-map", "0:v", "-f", "framemd5", "-"])
    res.check("ffmpeg: decode AV1 (dav1d)", rc == 0 and len(data_lines(out)) == AV1_FRAMES, out[-400:])

    print("MKVToolNix:", flush=True)
    mm = os.path.join(w, "výsledek filmu.mkv")
    rc, out = run([t["mkvmerge"], "-o", mm, "--audio-tracks", "1", src, "--language", "0:cze", "--track-name", "0:Čeština",
                   "--sync", f"0:{SHIFT_MS}", os.path.join(w, "zvuk.ac3"), "--language", "0:cze", "--forced-display-flag", "0:1", sup], timeout=300)
    info = probe(fp, mm)
    aud, subs = streams(info, "audio"), streams(info, "subtitle")
    ok = rc in (0, 1) and [s.get("codec_name") for s in aud] == ["ac3", "ac3"] and tag(aud[1], "title") == "Čeština" \
        and [s.get("codec_name") for s in subs] == ["subrip", "hdmv_pgs_subtitle"]
    if not res.check("mkvmerge: a track left out, audio, language, name and PGS subtitles added", ok, out[-400:]):
        return
    got = (first_packet(fp, mm, aud[1]["index"]) - first_packet(fp, mm, aud[0]["index"])) * 1000
    res.check(f"mkvmerge: audio shifted by {SHIFT_MS} ms", abs(got - SHIFT_MS) <= 6, f"{got:.1f} ms")
    rc, out = run([t["mkvmerge"], "-J", mm], timeout=60)
    try:
        ids = {(x["type"], x["codec"]): x["id"] for x in json.loads(out)["tracks"]}
    except (ValueError, KeyError):
        ids = {}
    res.check("mkvmerge -J", rc == 0 and len(ids) >= 4, out[-300:])
    o1, o2, xml = (os.path.join(w, x) for x in ("ven.srt", "ven.sup", "tagy.xml"))
    pgs_id = next((v for (typ, c), v in ids.items() if typ == "subtitles" and "PGS" in c), None)
    srt_id = next((v for (typ, c), v in ids.items() if typ == "subtitles" and "PGS" not in c), None)
    rc, out = run([t["mkvextract"], mm, "tracks", f"{srt_id}:{o1}", f"{pgs_id}:{o2}"], timeout=120)
    txt = open(o1, encoding="utf-8-sig").read() if os.path.isfile(o1) else ""
    n = len(data_lines(run([ff, "-hide_banner", "-nostdin", "-v", "error", "-i", o2, "-map", "0:s", "-c", "copy", "-f", "framemd5", "-"])[1])) if os.path.isfile(o2) else 0
    res.check("mkvextract: SRT (UTF-8) and PGS", rc in (0, 1) and SUB_TEXT in txt and n >= 4, f"PGS packets {n} " + out[-300:])
    rc, out = run([t["mkvextract"], mm, "tags", xml], timeout=60)
    res.check("mkvextract: tags", rc in (0, 1) and os.path.isfile(xml) and b"<Tags>" in open(xml, "rb").read(), out[-300:])
    sup2 = os.path.join(w, "ffmpeg.sup")
    rc, out = run(base + ["-i", mm, "-map", "0:s:1", "-c", "copy", "-f", "sup", sup2])
    res.check("ffmpeg: PGS to .sup", rc == 0 and os.path.isfile(sup2) and open(sup2, "rb").read(2) == b"PG", out[-300:])
    rc, out = run([t["mkvpropedit"], mm, "--edit", "track:a1", "--set", "name=Originál", "--set", "flag-default=1"], timeout=120)
    a0 = (streams(probe(fp, mm), "audio") or [{}])[0]
    res.check("mkvpropedit: track name and flag", rc == 0 and tag(a0, "title") == "Originál" and (a0.get("disposition") or {}).get("default") == 1,
              out[-400:])


def main() -> int:
    ap = argparse.ArgumentParser(description="Test one platform of a TrackForge tool set.")
    ap.add_argument("--platform", required=True, choices=sorted(TOOL_FILES))
    ap.add_argument("--dir", default="")
    ap.add_argument("--archive", default="")
    ap.add_argument("--fragment", default="")
    ap.add_argument("--versions", default="", help='JSON {"ffmpeg": …, "mkvtoolnix": …}')
    ap.add_argument("--work", default="")
    ap.add_argument("--report", default="", help="write results as JSON")
    ap.add_argument("--exec-wrapper", default="", help='run the tools through this program (debugging, e.g. "wine64")')
    a = ap.parse_args()
    if a.exec_wrapper:
        EXEC_WRAPPER[:] = a.exec_wrapper.split()
    if not (a.dir or a.archive or a.fragment):
        ap.error("--dir, --archive or --fragment is required")
    a.work = a.work or tempfile.mkdtemp(prefix="tft-test-")
    os.makedirs(a.work, exist_ok=True)
    res = Result()
    t0 = time.time()
    print(f"TrackForge tool set test: platform {a.platform}, work dir {a.work}", flush=True)
    d, versions = prepare(a, res)
    if not res.failed:
        t = {tool: os.path.join(d, fn) for tool, fn in TOOL_FILES[a.platform].items()}
        check_versions(res, t, versions)
        check_ffmpeg_parts(res, t["ffmpeg"])
        media = os.path.join(a.work, "Zkouška – žluťoučký film")
        shutil.rmtree(media, ignore_errors=True)
        os.makedirs(media)
        check_media(res, t, media)
    bad = res.failed
    print(f"\n{len(res.items) - len(bad)}/{len(res.items)} checks passed in {time.time() - t0:.0f} s", flush=True)
    for b in bad:
        print(("::error::" if os.environ.get("GITHUB_ACTIONS") == "true" else "[x] ") + b["name"], flush=True)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump({"platform": a.platform, "checks": res.items}, f, indent=2)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
