# Third-party software

TrackForge is released under the [MIT License](LICENSE). It does not include or redistribute any third-party program:
it calls the tools below, installed on your computer, and uses the listed Python libraries. Each component remains the
property of its authors and is covered by its own license.

TrackForge is an independent project. It is **not affiliated with, endorsed by or sponsored by** the FFmpeg or
MKVToolNix projects. All product names and trademarks belong to their respective owners.

## Tools

| Tool | Used for | License | Source code |
|---|---|---|---|
| [FFmpeg / FFprobe](https://ffmpeg.org/) | audio analysis and conversion, reading tracks | LGPL-2.1+, or GPL-2.0+ for builds with GPL parts | [ffmpeg.org/download.html](https://ffmpeg.org/download.html) |
| [MKVToolNix](https://mkvtoolnix.download/) (`mkvmerge`, `mkvextract`, `mkvpropedit`) | mux, track extraction, flags and tags | GPL-2.0 | [mkvtoolnix.download/source.html](https://mkvtoolnix.download/source.html) |
| [BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) (optional, needs Java) | fallback for forced PGS subtitles | Apache-2.0 | [github.com/mjuhasz/BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) |

## Python

| Library | License |
|---|---|
| [Python](https://www.python.org/) with Tkinter (Tcl/Tk) | PSF License; Tcl/Tk under its BSD-style license |
| [NumPy](https://numpy.org/) | BSD-3-Clause |
| [SciPy](https://scipy.org/) – only for the tests | BSD-3-Clause |

Their own dependencies are installed by `pip` from PyPI under their respective licenses.
