<h1 align="center">TrackForge</h1>

<p align="center">
  <b>Sync, merge & clean your MKV tracks.</b><br/>
  Add the dub and subtitles from another copy of the same movie to the best picture you have – lined up, checked and cleaned.
</p>

<p align="center">
  <a href="https://github.com/maseklab/trackforge/actions/workflows/tests.yml"><img src="https://github.com/maseklab/trackforge/actions/workflows/tests.yml/badge.svg?branch=main" alt="Tests"></a>
  <a href="https://github.com/maseklab/trackforge/releases/latest"><img src="docs/badges/release.svg" alt="Latest release"></a>
  <a href="#installation"><img src="docs/badges/platforms.svg" alt="Platforms: Windows, Linux"></a>
  <a href="THIRD-PARTY-NOTICES.md"><img src="docs/badges/tools.svg" alt="Tool versions"></a>
  <a href="LICENSE"><img src="docs/badges/license.svg" alt="MIT License"></a>
  <a href="https://ko-fi.com/maseklab"><img src="docs/badges/kofi.svg" alt="Ko-fi"></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.cs.md">Česky</a> ·
  <a href="#installation">Installation</a> ·
  <a href="docs/tags.md">MKV tags</a> ·
  <a href="docs/core.md">Core &amp; command line</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

---

> **Status:** the program is a desktop app for Windows ([`legacy/`](legacy/)) and a command line. The window is in **Czech
> only** for now; the command line speaks English and Czech. A new application in both languages
> comes with version 0.36.0, its development version can be tried now [in Docker](docs/web.md) and [in Windows](docs/windows.md).

## What is TrackForge?

You have a movie with the best picture you could get, and another copy of the same movie that has the audio or
subtitles you want (a dub in your language, forced subtitles, …). TrackForge takes those tracks from the second copy,
lines them up with the first one and adds them as new tracks. Neither the picture nor your original tracks are
re-encoded.

- **Automatic sync:** finds the delay by cross-correlating a shared audio track (or sound effects, or picture cuts).
- **Different frame rates:** detects PAL speed-up (25 fps) against 23.976 / 24 fps and stretches the added audio.
- **Checks its own result:** measures the finished sync across the whole movie and refuses results it cannot confirm.
- **Repairs a dub that drifts or jumps:** an AC-3 or E-AC-3 track is put right without re-encoding, by whole frames in quiet places.
- **Different cuts:** detects a jump in the delay (missing scene, different logo) instead of producing a wrong result.
- **Track roles:** tells commentary and audio description tracks apart by comparing their sound with the main track,
  recognises forced and SDH subtitles and extracts forced captions from Blu-ray (PGS) and DVD subtitles without Java.
- **Result preview:** the final track order, names and flags before the mux; external subtitles and audio can be added,
  and a single movie can be remuxed by the preview without a second copy.
- **Batch mode** for TV series and a manual "surgeon" for difficult cases.
- **Clean-up:** ASS → SRT, empty and duplicate subtitles, junk metadata (encoding details and the sync status are kept –
  see [MKV tags](docs/tags.md)), attachments and cover-art tracks, AC3 fallback track, stream check.
- **Duplicate DTS cores:** finds movies where the DTS core is stored a second time as a separate track next to DTS-HD
  (HandBrake does this), shows how much space it takes and removes the copy after a bit-exact proof. When the copy is
  shifted in time, it shows by how much and removes it only after your confirmation; DTS-HD is never moved.
- **Library check:** `tools/check_dub_sync.py` measures the dub sync of finished movies without changing them,
  `tools/fix_dub_sync.py` fixes it into a copy.
- **Core and command line:** the computing part is a Python package without a window
  (`python -m trackforge_core`, JSON output) – see [Core & command line](docs/core.md).

## How it started

TrackForge grew out of *MKV Master Suite*, my own tool for adding Czech dubs to movies. Its version 35 was reviewed,
fixed and renamed; the version numbers continue from it, so the first TrackForge release is **0.35.0**.

## Installation

1. Install **[Python](https://www.python.org/downloads/) 3.10 or newer** and tick *Add python.exe to PATH* in the installer.
2. Download **Source code (zip)** from the [latest release](https://github.com/maseklab/trackforge/releases/latest) and extract it.
3. Open a terminal in the extracted folder (right click → *Open in Terminal*) and run:

   ```
   python -m pip install -r requirements.txt
   python legacy/TrackForge.py
   ```

4. On the first start the app downloads its tools (FFmpeg and MKVToolNix, about 50 MB). Then pick the film with the good
   picture and the one with the dub in the first tab.

**Update:** extract the new release into a new folder and copy your settings, `legacy/trackforge_config.json`, into it.

On Linux install Tkinter as well (`sudo apt install python3-tk`); the window is made for Windows, the command line works
the same on both: `python -m trackforge_core --help`.

## Requirements

| Part | Notes |
|---|---|
| **Python 3.10+** | with Tkinter; library: `pip install -r requirements.txt` (numpy) |
| **[FFmpeg](https://ffmpeg.org/)** (`ffmpeg`, `ffprobe`) | audio analysis and conversion |
| **[MKVToolNix](https://mkvtoolnix.download/)** 57+ (`mkvmerge`, `mkvextract`, `mkvpropedit`) | mux, track extraction, flags and tags |
| Java + [BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) | optional, only a fallback for forced PGS subtitles |

You do not have to install FFmpeg and MKVToolNix: the desktop app downloads its own tested set on the first start (about
50 MB, once for every set; Windows x64, Linux x64 and ARM64). Every version of TrackForge uses one exact set, so the
results are the same everywhere. The download can be switched off, the set can be loaded from a file, and your own
FFmpeg and MKVToolNix can be used instead (Settings tab).

## Documentation

- **[MKV tags](docs/tags.md)** – the global tags TrackForge writes and keeps (shared with HB Cluster and a future library overview).
- **[Core & command line](docs/core.md)** – `trackforge_core`: commands, JSON fields, result codes.
- **[Web application (Docker)](docs/web.md)** – development version: dubs for films and series, tools for single jobs, check and repairs of your library.
- **[Application for Windows](docs/windows.md)** – the same directly in Windows, installed by one line.
- **[Programs and AI agents](docs/agent.md)** – a key for other programs, actions by HTTP and by MCP (alpha).
- **[Changelog](CHANGELOG.md)**

## Privacy

TrackForge has **no telemetry**. The only thing it downloads is its tool set (FFmpeg, MKVToolNix) from the releases of
this repository on GitHub; this can be switched off. The new application for Windows also downloads Python and its libraries
(python.org, PyPI) and its newer versions from GitHub, the container asks ghcr.io for a newer version of its image; automatic updates
can be switched off. It works only with the files you choose; a sync never modifies the
source movies – the result is always a new file.

## Roadmap

- **One engine** – sync, track roles, merging of DTS cores, the mux, clean-up and subtitles run in the shared core
  (`trackforge_core`). [HB Cluster](https://github.com/maseklab/hb-cluster) will use the same
  engine for some of its checks.
- **Web interface** – the same technology and look as HB Cluster, as a Docker image and as a Windows app.
- **Side-by-side surgeon** with frame stepping, **subtitle sync** by speech.
- **Library overview** connected to Radarr: movies without a verified dub, old encoding presets (read from the MKV tags).
- **OCR** of image subtitles and conversion to SRT.

## Support

If TrackForge saves you time, you can buy me a coffee (or an evening beer):

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/maseklab)

Security problems please report privately – see [SECURITY.md](SECURITY.md).

## License & third-party tools

**TrackForge** is released under the **[MIT License](LICENSE)** – © 2026 MasekLab / Petr Mašek.

The software is provided **"as is"**, without warranty of any kind. Use it at your own risk; always check the results
before deleting the originals. The author is not liable for data loss or damaged files.

The TrackForge program does not include any third-party tools. It calls FFmpeg and MKVToolNix – the tested set for
Windows and Linux that this repository publishes (pre-releases `tools-YYYY.MM.DD`, together with the source code and
licenses) and the app downloads, or your own installation. The tools remain the property of their authors and are
covered by their own licenses:

- [FFmpeg / FFprobe](https://ffmpeg.org/) – LGPL-2.1+ or GPL-2.0+ (depends on the build)
- [MKVToolNix](https://mkvtoolnix.download/) (`mkvmerge`, `mkvextract`, `mkvpropedit`) – GPL-2.0
- [BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) (optional) – Apache-2.0
- Python and NumPy (SciPy only for the tests) – PSF / BSD-3-Clause

The full list with license names and links to the source code is in **[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)**.

TrackForge is not affiliated with, endorsed by or sponsored by the FFmpeg or MKVToolNix projects. All product names and
trademarks belong to their respective owners.

---

<sub>**How it's made:** TrackForge is a one-person hobby project. It is developed with heavy help from AI coding
assistants and tested on my own movie library. I review, test and maintain every release myself.</sub>
