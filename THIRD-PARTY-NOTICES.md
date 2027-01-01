# Third-party software

TrackForge is released under the [MIT License](LICENSE). The program itself does not include any third-party program: it
calls the tools below and uses the listed Python libraries. The tools are either the set that this repository publishes
separately and the app downloads (see [Tool sets](#tool-sets)), or your own installation. Each component remains the property of its authors and is
covered by its own license.

TrackForge is an independent project. It is **not affiliated with, endorsed by or sponsored by** the FFmpeg or
MKVToolNix projects. All product names and trademarks belong to their respective owners.

## Tools

| Tool | Used for | License | Source code |
|---|---|---|---|
| [FFmpeg / FFprobe](https://ffmpeg.org/) | audio analysis and conversion, reading tracks | LGPL-2.1+, or GPL-2.0+ for builds with GPL parts | [ffmpeg.org/download.html](https://ffmpeg.org/download.html) |
| [MKVToolNix](https://mkvtoolnix.download/) (`mkvmerge`, `mkvextract`, `mkvpropedit`) | mux, track extraction, flags and tags | GPL-2.0 | [mkvtoolnix.download/source.html](https://mkvtoolnix.download/source.html) |
| [BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) (optional, needs Java) | fallback for forced PGS subtitles | Apache-2.0 | [github.com/mjuhasz/BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) |

## Tool sets

The pre-releases `tools-YYYY.MM.DD` of this repository contain FFmpeg / FFprobe and MKVToolNix (`mkvmerge`,
`mkvpropedit`, `mkvextract`) for Windows x64, Linux amd64 and Linux arm64. They are built by the scripts in
[`scripts/tools`](scripts/tools). Every set has a `LICENSES.md` in each archive and a separate archive with the
source code (`tf-tools-…-sources.tar`).

| Part of the set | License | How it is made |
|---|---|---|
| `ffmpeg`, `ffprobe` | LGPL-2.1+ | built from the FFmpeg release source, without GPL parts |
| [dav1d](https://code.videolan.org/videolan/dav1d) (AV1 decoder, inside FFmpeg) | BSD-2-Clause | built from source |
| [zlib](https://zlib.net/), [bzip2](https://sourceware.org/bzip2/) (inside FFmpeg) | Zlib, bzip2 license | Windows: built from source; Linux: Debian packages |
| [GNU libiconv](https://www.gnu.org/software/libiconv/) (inside FFmpeg, Windows only) | LGPL-2.1+ | built from source |
| `mkvmerge`, `mkvpropedit`, `mkvextract` | GPL-2.0 | Windows: official portable release, unmodified; Linux: official Debian package packed into single files |
| [staticx](https://github.com/JonathonReinhart/staticx) (loader inside the packed Linux files) | GPL-2.0+ with an exception for the packed program | built from source |
| Debian libraries inside the packed Linux files | listed in `LICENSES.md` of each set | Debian packages |

## Python

| Library | License |
|---|---|
| [Python](https://www.python.org/) with Tkinter (Tcl/Tk) | PSF License; Tcl/Tk under its BSD-style license |
| [NumPy](https://numpy.org/) | BSD-3-Clause |
| [SciPy](https://scipy.org/) – only for the tests | BSD-3-Clause |

Their own dependencies are installed by `pip` from PyPI under their respective licenses.

## Reading of picture subtitles

`trackforge_core/ocr/letters.npz` was made for TrackForge by [`scripts/ocr`](scripts/ocr/README.md) from made-up lines: words from the lists
[FrequencyWords](https://github.com/hermitdave/FrequencyWords) (Hermit Dave, CC BY-SA 4.0), drawn with free fonts from the packages of Ubuntu.
Neither the lists nor the fonts are part of TrackForge.

## Docker image

The image `ghcr.io/maseklab/trackforge` is based on Debian (`python:3.12-slim-bookworm`) and contains the unmodified [tool set](#tool-sets)
of its version, including `LICENSES.md`; the source code is in the release of the same set. It also contains
[tini](https://github.com/krallin/tini) (MIT) from Debian and these libraries:

| Library | License |
|---|---|
| [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/), [SQLAlchemy](https://www.sqlalchemy.org/) | MIT |
| [Uvicorn](https://www.uvicorn.org/), [py_webauthn](https://github.com/duo-labs/py_webauthn) (passkeys) | BSD-3-Clause |
| [Vue.js](https://vuejs.org/), [SortableJS](https://sortablejs.github.io/Sortable/) | MIT |
| [Tailwind CSS](https://tailwindcss.com/) (build-time, generated CSS) | MIT |
| [Heroicons](https://heroicons.com/) and [Tabler Icons](https://tabler.io/icons) | MIT |
| [Inter](https://rsms.me/inter/), [JetBrains Mono](https://www.jetbrains.com/lp/mono/) (fonts; licenses in `web/vendor/fonts`) | SIL OFL 1.1 |
