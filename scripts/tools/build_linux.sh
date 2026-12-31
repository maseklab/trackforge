#!/usr/bin/env bash
# ==============================================================================
# TRACKFORGE - SADA NÁSTROJŮ PRO LINUX (scripts/tools/build_linux.sh)
# ==============================================================================
# Převzato z HB Clusteru 2.17.0-dev.16 (scripts/tools, https://github.com/maseklab/hb-cluster) a zúženo na FFmpeg
# a MKVToolNix. Sady obou programů jsou samostatné; opravy se přenášejí ručně oběma směry.
#
# Sestaví nástroje pro Linux jedné architektury (amd64 / arm64). Běží v kontejneru debian:<suite> (pins.sh) na nativním
# stroji dané architektury (GitHub ubuntu-24.04 / ubuntu-24.04-arm), bez emulace. Spouští ho workflow
# .github/workflows/tools.yml; jde spustit i ručně:
#   docker run --rm -v "$PWD:/src:ro" -v "$PWD/out:/out" -e FFMPEG_VERSION=9.1 -e MKVTOOLNIX_VERSION=104.0 \
#     -e OUT=/out debian:bookworm bash /src/scripts/tools/build_linux.sh
#
# Co vznikne v $OUT:
#   bin/ffmpeg, ffprobe – vlastní malé sestavení FFmpeg (LGPL; dav1d, zlib a bzip2 staticky, dynamicky jen glibc)
#   bin/mkvmerge, mkvpropedit, mkvextract – oficiální balíček MKVToolNix pro Debian (mkvtoolnix.download), zabalený
#                        staticx (nese si knihovny Debianu s sebou)
#   build-info.json    – verze, volby sestavení, knihovny přibalené staticx a jejich zdrojové balíčky Debianu
#
# Vstup (proměnné prostředí): FFMPEG_VERSION, MKVTOOLNIX_VERSION, OUT
# Volitelné: JOBS (počet souběžných úloh kompilace; výchozí počet jader), TFT_DL_CACHE (složka s předem staženými
#   soubory – ladění bez internetu), TFT_ONLY (např. "ffmpeg" – jen některé nástroje; ladění)
# Přesné verze a otisky všeho ostatního, co se stahuje, jsou v pins.sh.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${FFMPEG_VERSION:?}" "${MKVTOOLNIX_VERSION:?}" "${OUT:?}"
# shellcheck source-path=SCRIPTDIR source=pins.sh
. "$HERE/pins.sh"
JOBS="${JOBS:-$(nproc)}"
ONLY=",${TFT_ONLY:-ffmpeg,mkvtoolnix},"
WORK="${WORK:-/tmp/tft-work}"
DL="$WORK/dl"
DYN="$WORK/dyn"                   # dynamicky linkované binárky před zabalením staticx
BIN="$OUT/bin"
LOGS="$OUT/logs"
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
# Krátké výpadky zrcadel Debianu: apt zkusí každé stažení až 5x
echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-tft-retries

ARCH="$(dpkg --print-architecture)"
case "$ARCH" in
  amd64|arm64) ;;
  *) echo "::error::unsupported architecture $ARCH"; exit 1 ;;
esac
# shellcheck source=/dev/null
SUITE="$(. /etc/os-release && echo "${VERSION_CODENAME:-}")"
[ -n "$SUITE" ] || { echo "::error::cannot read VERSION_CODENAME from /etc/os-release"; exit 1; }

want() { [[ "$ONLY" == *",$1,"* ]]; }
group() { echo "::group::$*"; }
endgroup() { echo "::endgroup::"; }
fail() { echo "::error::$*"; exit 1; }
fetch() { python3 "$HERE/fetch.py" "$@"; }
apt_install() { apt-get install -y --no-install-recommends "$@"; }

# Spustí příkaz, výstup uloží do logu; při chybě vypíše konec logu (celý log je v artefaktu běhu).
run_logged() {
  local name="$1"; shift
  if ! "$@" > "$LOGS/$name.log" 2>&1; then
    tail -n 150 "$LOGS/$name.log"
    fail "$name failed (log: logs/$name.log)"
  fi
}

# Spustí příkaz a ověří, že jeho výstup obsahuje daný text. (Ne „příkaz | grep -q“: s pipefail by grep, který skončí
# dřív, shodil příkaz signálem SIGPIPE a kontrola by selhala i při správném výstupu.)
expect_output() {
  local what="$1" text="$2" out; shift 2
  out="$("$@" 2>&1 || true)"
  if ! grep -Fq -- "$text" <<< "$out"; then
    printf '%s\n' "$out" | head -n 20
    fail "$what: output does not contain '$text'"
  fi
}

# Verze jdou do názvů souborů, adres a příkazů – nic jiného než čísla a tečky
for v in "$FFMPEG_VERSION" "$MKVTOOLNIX_VERSION"; do
  [[ "$v" =~ ^[0-9]+(\.[0-9]+){1,2}$ ]] || fail "unexpected version '$v'"
done

# NEEDED knihovny ELF souboru (jedna na řádek)
needed_libs() { readelf -d "$1" | sed -n 's/.*Shared library: \[\(.*\)\].*/\1/p'; }

mkdir -p "$DL" "$DYN" "$BIN" "$LOGS"
rm -rf "$WORK/src"; mkdir -p "$WORK/src"

# ------------------------------------------------------------------------------
group "Base packages ($SUITE, $ARCH)"
apt-get update
apt_install ca-certificates python3 python3-venv xz-utils bzip2 file binutils patchelf scons \
  build-essential pkg-config
if want mkvtoolnix; then      # hned na začátku: kdyby klíč neseděl, sestavení skončí teď, ne až po překladu
  install -d -m 755 /etc/apt/keyrings
  fetch "https://mkvtoolnix.download/gpg-pub-moritzbunkus.gpg" /etc/apt/keyrings/gpg-pub-moritzbunkus.gpg \
    --pgp-key "$MKVTOOLNIX_KEY_FPR"
  chmod 644 /etc/apt/keyrings/gpg-pub-moritzbunkus.gpg
fi
endgroup

# ------------------------------------------------------------------------------
FF_DEPS="[]"
if want ffmpeg; then
  group "dav1d $DAV1D_VERSION (AV1 decoder for FFmpeg)"
  apt_install meson nasm ninja-build
  DAV1D_TAR="dav1d-$DAV1D_VERSION.tar.bz2"
  fetch "$DAV1D_URL" "$DL/$DAV1D_TAR" --mirror "$DAV1D_MIRROR" --sha256 "$DAV1D_SHA256"
  mkdir -p "$WORK/src/dav1d"
  tar -xjf "$DL/$DAV1D_TAR" -C "$WORK/src/dav1d" --strip-components=1
  run_logged dav1d-setup meson setup "$WORK/src/dav1d/build" "$WORK/src/dav1d" --buildtype=release --prefix="$WORK/ffdeps" \
    --libdir=lib -Ddefault_library=static -Denable_tools=false -Denable_tests=false
  run_logged dav1d-build ninja -C "$WORK/src/dav1d/build" -j"$JOBS" install
  FF_DEPS="[{\"name\": \"$DAV1D_TAR\", \"sha256\": \"$DAV1D_SHA256\", \"url\": \"$DAV1D_URL\"}]"
  endgroup

  group "FFmpeg $FFMPEG_VERSION (LGPL)"
  apt_install nasm zlib1g-dev libbz2-dev
  FF_TAR="ffmpeg-$FFMPEG_VERSION.tar.xz"
  fetch "https://ffmpeg.org/releases/$FF_TAR" "$DL/$FF_TAR"
  mkdir -p "$WORK/src/ffmpeg" "$WORK/staticlibs"
  tar -xJf "$DL/$FF_TAR" -C "$WORK/src/ffmpeg" --strip-components=1
  # zlib a bzip2 staticky: ve složce jsou jen soubory .a, linker je tu najde dřív než systémové .so
  for l in libz.a libbz2.a; do
    p="$(gcc -print-file-name="$l")"
    [ -f "$p" ] || fail "$l not found"
    cp "$p" "$WORK/staticlibs/"
  done
  cd "$WORK/src/ffmpeg"
  # Vestavěné části FFmpeg (čtení a kopie stop, AC-3 / E-AC-3 / FLAC / PCM, filtry atempo, pan a aresample, ASS -> SRT,
  # framemd5, bsf dca_core, testovací zvuk a obraz přes lavfi) a dekodér AV1 (dav1d, licence BSD). Stejné volby jako HB
  # Cluster. Kodéry obrazu x264, x265 a SVT-AV1 tu nejsou – TrackForge obraz nepřevádí.
  # Bez --enable-gpl / --enable-nonfree => licence LGPL 2.1+.
  export PKG_CONFIG_PATH="$WORK/ffdeps/lib/pkgconfig"
  run_logged ffmpeg-configure ./configure --disable-autodetect --pkg-config-flags=--static --enable-libdav1d --enable-pthreads --enable-zlib --enable-bzlib \
    --enable-iconv --disable-doc --disable-ffplay --disable-network --disable-debug \
    --disable-indevs --enable-indev=lavfi --disable-outdevs \
    --extra-ldflags="-L$WORK/staticlibs"
  run_logged ffmpeg-make make -j"$JOBS"
  for t in ffmpeg ffprobe; do
    strip -o "$BIN/$t" "$t"
    chmod 755 "$BIN/$t"
    # Dynamicky smí zůstat jen glibc (je v každém Linuxu s glibc)
    bad="$(needed_libs "$BIN/$t" | grep -Ev '^(libc\.so\.6|libm\.so\.6|libpthread\.so\.0|libdl\.so\.2|librt\.so\.1|ld-linux.*)$' || true)"
    [ -z "$bad" ] || fail "$t links unexpected shared libraries: $bad"
    expect_output "$t -version" "$t version $FFMPEG_VERSION " "$BIN/$t" -version
  done
  expect_output "ffmpeg -L (license)" "GNU Lesser General Public" "$BIN/ffmpeg" -hide_banner -L
  expect_output "ffmpeg -decoders (AV1)" " libdav1d " "$BIN/ffmpeg" -hide_banner -decoders
  unset PKG_CONFIG_PATH
  cd /
  endgroup
fi

# ------------------------------------------------------------------------------
if want mkvtoolnix; then
  group "MKVToolNix $MKVTOOLNIX_VERSION (official Debian package)"
  echo "deb [arch=$ARCH signed-by=/etc/apt/keyrings/gpg-pub-moritzbunkus.gpg] https://mkvtoolnix.download/debian/ $SUITE main" \
    > /etc/apt/sources.list.d/mkvtoolnix.download.list
  apt-get update
  # Přesná verze z repozitáře mkvtoolnix.download (Debian má vlastní, starší mkvtoolnix – ten nechceme)
  MKV_DEB="$(apt-cache madison mkvtoolnix | awk -F'|' -v want="$MKVTOOLNIX_VERSION-" \
    '{gsub(/ /, "", $2); v = $2; sub(/^[0-9]+:/, "", v); if (found == "" && index(v, want) == 1) found = $2} END {print found}')"
  [ -n "$MKV_DEB" ] || fail "mkvtoolnix $MKVTOOLNIX_VERSION is not in the mkvtoolnix.download repository for $SUITE/$ARCH"
  apt_install "mkvtoolnix=$MKV_DEB"
  for t in mkvmerge mkvpropedit mkvextract; do
    cp "/usr/bin/$t" "$DYN/$t"
    expect_output "$t --version" "$t v$MKVTOOLNIX_VERSION " "$DYN/$t" --version
  done
  endgroup
fi

# ------------------------------------------------------------------------------
DYN_BINS=()
for t in mkvmerge mkvpropedit mkvextract; do
  [ -f "$DYN/$t" ] && DYN_BINS+=("$DYN/$t")
done
if [ "${#DYN_BINS[@]}" -gt 0 ]; then
  group "staticx $STATICX_VERSION (from source)"
  SX_TAR="staticx-$STATICX_VERSION.tar.gz"
  fetch "$STATICX_URL" "$DL/$SX_TAR" --sha256 "$STATICX_SHA256"
  python3 -m venv "$WORK/sx"
  run_logged staticx-install "$WORK/sx/bin/pip" install --disable-pip-version-check "$DL/$SX_TAR"
  # --no-compress: zabalený program se při každém spuštění rozbaluje. S kompresí to trvá 1,5 s, bez ní 0,1 s – mkvmerge -J
  # se spouští pro každý soubor knihovny. Archiv sady (xz) je skoro stejně velký.
  for p in "${DYN_BINS[@]}"; do
    t="$(basename "$p")"
    run_logged "staticx-$t" "$WORK/sx/bin/staticx" --no-compress "$p" "$BIN/$t"
    chmod 755 "$BIN/$t"
  done
  # Zabalené binárky musí jít spustit a hlásit správnou verzi
  for t in mkvmerge mkvpropedit mkvextract; do
    if [ -f "$BIN/$t" ]; then expect_output "packed $t" "$t v$MKVTOOLNIX_VERSION " "$BIN/$t" --version; fi
  done
  endgroup

  group "Libraries bundled by staticx (Debian source packages)"
  python3 "$HERE/sources.py" debian-libs --out "$WORK/debian-libs.json" "${DYN_BINS[@]}"
  endgroup
else
  echo '{"libraries": [], "source_packages": []}' > "$WORK/debian-libs.json"
fi

# ------------------------------------------------------------------------------
group "build-info.json"
# Hodnoty jdou do Pythonu přes prostředí, ne do textu skriptu
BI_ARCH="$ARCH" BI_SUITE="$SUITE" BI_FF="$FFMPEG_VERSION" BI_MKV="$MKVTOOLNIX_VERSION" BI_STATICX="$STATICX_VERSION" \
BI_FF_DEPS="$FF_DEPS" \
python3 - "$OUT/build-info.json" "$WORK/debian-libs.json" <<'PY'
import json, os, subprocess, sys
env = os.environ
def first_line(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.splitlines()[0].strip()
    except Exception:
        return ""
info = {
    "platform": "linux" if env["BI_ARCH"] == "amd64" else "linux_arm64",
    "arch": env["BI_ARCH"],
    "debian": env["BI_SUITE"],
    "versions": {"ffmpeg": env["BI_FF"], "mkvtoolnix": env["BI_MKV"]},
    "staticx": env["BI_STATICX"],
    "compiler": first_line(["gcc", "--version"]),
    "ffmpeg_deps": json.loads(env["BI_FF_DEPS"]),
    "debian_libs": json.load(open(sys.argv[2], encoding="utf-8")),
}
json.dump(info, open(sys.argv[1], "w", encoding="utf-8"), indent=2, sort_keys=True)
print(json.dumps({k: v for k, v in info.items() if k != "debian_libs"}, indent=2))
PY
ls -la "$BIN"
endgroup
