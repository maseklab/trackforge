# TrackForge

**Sync, merge & clean your MKV tracks.**

<p>
  <b>English</b> · <a href="README.cs.md">Česky</a>
</p>

> **Status:** early development (`0.1.0-dev`). Nothing is released yet. The working tool today is the legacy
> desktop app in [`legacy/`](legacy/); TrackForge is being built from it step by step.

## What is TrackForge?

You have a movie with the best picture you could get, and another copy of the same movie that has the audio or
subtitles you want (a dub in your language, forced subtitles, …). TrackForge takes those tracks from the second copy,
lines them up with the first one and adds them as new tracks. Neither the picture nor your original tracks are
re-encoded.

- **Automatic sync:** finds the delay by cross-correlating a shared audio track (or sound effects, or picture cuts).
- **Different frame rates:** detects PAL speed-up (25 fps) against 23.976 / 24 fps and stretches the added audio.
- **Checks its own result:** measures the finished sync across the whole movie and refuses results it cannot confirm.
- **Different cuts:** detects a jump in the delay (missing scene, different logo) instead of producing a wrong result.
- **Clean-up:** forced PGS subtitles, ASS → SRT, empty and duplicate subtitles, junk metadata, attachments and cover-art
  tracks, AC3 compatibility track, stream check.

## Planned

- One sync and clean-up engine with a command line and JSON output.
- One web interface in two forms: a Windows app (its own window) and a Docker container.
- Batch mode for TV series, a manual "surgeon" with side-by-side frame stepping, and syncing standalone subtitles.
- Optional connection to [HB Cluster](https://github.com/maseklab/hb-cluster) as a post-processing step.

See [docs/roadmap.md](docs/roadmap.md) (in Czech).

## Requirements (legacy app)

Python 3.10+, `numpy`, `scipy`, [FFmpeg](https://ffmpeg.org/), [MKVToolNix](https://mkvtoolnix.download/),
Java + BDSup2Sub (only for forced PGS subtitles).

## License

[MIT](LICENSE) © MasekLab
