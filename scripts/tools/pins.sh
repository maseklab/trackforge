# shellcheck shell=bash
# shellcheck disable=SC2034  # proměnné čtou build_linux.sh a build_windows.sh
# ==============================================================================
# TRACKFORGE - SADA NÁSTROJŮ: PEVNĚ DANÉ VERZE (scripts/tools/pins.sh)
# ==============================================================================
# Převzato z HB Clusteru 2.17.0-dev.16 (scripts/tools, https://github.com/maseklab/hb-cluster) a zúženo na FFmpeg
# a MKVToolNix. Sady obou programů jsou samostatné; opravy se přenášejí ručně oběma směry.
#
# Co se při sestavení stahuje navíc k FFmpeg a MKVToolNix – vždy přesná verze a její SHA-256.
# Nová verze = změnit verzi i otisk (a tím vznikne nová sada nástrojů). Načítají build_linux.sh a build_windows.sh.

# --- Debian, ve kterém se nástroje staví (kontejner debian:<suite>) ---
# Čím starší, tím starší glibc nástroje potřebují, a tím víc systémů s Linuxem je spustí.
DEBIAN_SUITE="bookworm"

# --- staticx: zabalí program i s knihovnami Debianu do jednoho souboru (sestavuje se ze zdrojů) ---
STATICX_VERSION="0.14.2"
STATICX_URL="https://files.pythonhosted.org/packages/73/47/bd8f50b3aeae7ec294aeeb14607951f8971fb3196064dd547f2c513b31df/staticx-0.14.2.tar.gz"
STATICX_SHA256="bf7d5d35d5777a72b2d4c408eb25f9c61049b28b94a388a012122dba00fffa93"

# --- dav1d: dekodér AV1 pro FFmpeg (bez něj FFmpeg zdroj v AV1 na stroji bez grafiky nepřečte) ---
# Stejný archiv, jaký si při sestavení bere HandBrake (contrib/libdav1d/module.defs).
DAV1D_VERSION="1.5.3"
DAV1D_SHA256="e099f53253f6c247580c554d53a13f1040638f2066edc3c740e4c2f15174ce22"
DAV1D_URL="https://github.com/HandBrake/HandBrake-contribs/releases/download/contribs2/dav1d-1.5.3.tar.bz2"
DAV1D_MIRROR="https://code.videolan.org/videolan/dav1d/-/archive/1.5.3/dav1d-1.5.3.tar.bz2"

# --- Klíč, kterým jsou podepsané balíčky z mkvtoolnix.download (https://mkvtoolnix.download/authenticity.html) ---
MKVTOOLNIX_KEY_FPR="D9199745B0545F2E8197062B0F92290A445B9007"
