# Changelog
All notable changes to TrackForge are documented in this file. The format is based on Keep a Changelog and the
project uses Semantic Versioning.

## [0.1.0] - Unreleased

### Added
- Project skeleton: README (English and Czech), roadmap, MIT license.
- `legacy/TrackForge.py`: the desktop app (Tkinter), built from MKV Master Suite v35. The original v35 is kept for comparison.
- `tools/check_dub_sync.py`: checks the dub sync in finished MKV files (read only) and lists suspicious ones.
- `tests/synthetic`: generator of test media with a known correct answer and a headless runner for the legacy app.

### Fixed (compared to MKV Master Suite v35)
- PAL dubs (25 fps against 23.976 / 24 fps): the dub is now stretched before it is compared, so the sync is found
  reliably instead of by chance.
- 25 → 24 and 25 → 23.976 are no longer confused; the closest conversions are checked by measurement.
- A jump in the delay (different cut) is detected and refused instead of being stretched or silently ignored.
- New check of the finished sync at 8 points across the whole movie; unconfirmed results are refused in batch mode.
- An FFmpeg error is no longer treated as success; unmeasurable windows no longer count as a 0.000 s delay.
- Removing duplicate or empty subtitles no longer turns a cover image attachment into a video track; such existing
  tracks are removed by the junk cleaner.
- The junk cleaner no longer fails completely when a track has the Default flag set.
- A track name containing "ma" is no longer taken as lossless audio.
