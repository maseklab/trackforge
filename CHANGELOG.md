# Changelog
All notable changes to TrackForge are documented in this file. The format is based on Keep a Changelog and the
project uses Semantic Versioning.

## [0.35.0] - Unreleased

### Added
- Project skeleton: README (English and Czech), MIT license. Version numbers continue from MKV Master Suite v35,
  so the first TrackForge release is 0.35.0.
- `legacy/TrackForge.py`: the desktop app (Tkinter), built from MKV Master Suite v35.
- `tools/check_dub_sync.py`: checks the dub sync in finished MKV files (read only). Dialogue is left out of the measurement (centre channel / L−R), the result is a constant delay or a drift with a confidence level.
- `tools/check_dub_sync.py --deep` / `--recheck`: second pass for films that could not be verified: five measurements (no centre, L−R, full mix, bass, speech timing) over longer windows; a point counts only where methods agree. Long runs save progress and can `--resume`.
- `tools/fix_dub_sync.py`: fixes the delay (lossless) or drift (re-encoded with the same codec) into a copy, removes extra tracks and measures the copy again.
- `tests/synthetic`: generator of test media with a known correct answer and a headless runner for the legacy app.

- Desktop app: new tab "Fallback tracks": convert selected audio tracks (DTS, DTS-HD MA, TrueHD, FLAC, PCM…) to AC3 or E-AC3 with a chosen bitrate, optional stereo downmix and track name; each new track is placed right after its source, into a copy or in place.

- Desktop app: "My conventions" settings applied after every mux, after fallback tracks and in the junk cleaner (also as a separate button): Default flag off on all tracks, track names removed (optionally kept only where a language has several tracks and the name tells them apart, e.g. dubbing actors), audio order original → Czech → others, within a language from the highest bitrate. Forced / hearing impaired / commentary flags are never changed.

- Desktop app: new tab "Commentary and AD": finds commentary and audio description tracks among the audio tracks of a file or a whole folder. Besides the track name and flags, every other track of a language is compared by ear with the main track (same mix / audio description = same film plus extra speech in pauses / commentary = film turned down with someone talking over it). Tracks whose name does not match the sound are reported. Proposals are pre-checked; checked tracks can be removed losslessly (into a copy `.bez_komentaru.mkv` or in place) or only get the right flags.
- `tools/track_roles.py`: the same detection from the command line, read only, optional CSV report.

- Desktop app, tabs 1 and 2: new panel "Resulting MKV" – a preview of the output tracks in their final order. Order is changed by dragging, each track can be left out, renamed, and get the Default / Forced / Commentary / Visual impaired / Hearing impaired flags; "Back to my conventions" restores the default. The mux uses exactly what the preview shows. A "listen" button checks commentary and audio description tracks by ear and leaves them out of the output (can be put back). In the batch tab the preview replaces the track summary and is applied to every episode by track signature; it is saved with the queue.

- Desktop app, preview "Resulting MKV": one button "Analyse tracks (audio + subtitles)". Subtitles: forced (few captions, or the PGS forced flag), SDH (text: sound descriptions and speaker names; PGS: same timing as the plain track with clearly more captions) and commentary (by label). A PGS track that also contains forced-flagged captions offers an extracted forced track ("Extracted") that is placed in the mux where the preview says, for any language. Audio and subtitles of both files are analysed at the same time; audio windows run in parallel.
- Forced PGS extraction without Java: own PGS filter (`tools/sub_roles.py`, also used by the post-processing and the Auto Forced PGS tab); BDSup2Sub is only a fallback. Checked against official forced tracks (same captions and timing).
- Quick forced guess straight after loading, from the caption counts stored in the MKV header.

- Desktop app, tab 1: the second (dub) file is now optional. Without it the tab remuxes the good file by the preview (order, names, flags, analysis, extracted forced subtitles) and runs the usual post-processing. "Add file" in the preview adds external subtitles (SRT, ASS, SUP) or audio, in both modes: language guessed from the file name, manual delay in ms, non-UTF-8 subtitles read as Windows-1250; external subtitles are analysed together with the others (forced / SDH, forced extraction from SUP).
- Analysis shows progress (percent per file, elapsed time) and can be cancelled while a file is being read.

- Image subtitles (PGS and DVD VobSub) show after the analysis whether they contain forced captions: "forced: none", "forced: 12 of 830 → can be extracted" or "all forced", plus a summary line in the log. DVD subtitles are now analysed too (forced command in the SPU control sequence) and forced captions can be extracted from them like from PGS.
- Audio tracks without a stated bitrate (DTS-HD MA, TrueHD, FLAC without mkvmerge statistics) show an estimate (≈ kb/s) from four short windows copied without decoding.

- MKV tags (see `docs/tags.md`): the result takes its global tags only from the good source, read before the mux (nothing from the dub source). The cleaner keeps global tags starting with `ENCODING_`, `AUDIO_SYNC_`, `SUB_SYNC_` and the track statistics (bitrate in MediaInfo), and drops the rest; with the cleaner off the good source's global tags stay unchanged. After a sync TrackForge writes `AUDIO_SYNC_CHECK` / `SUB_SYNC_CHECK` = `verified` (confirmed by the control measurement) or `manual` (set or accepted by a person) and `AUDIO_SYNC_DATE` / `SUB_SYNC_DATE` (UTC, same format as `ENCODING_DATE`). `tools/fix_dub_sync.py` writes the same tags into its corrected copies. `tools/mkv_tags.py` shows what cleaning would keep and drop.

- Batch tab: the analysis engine settings (number of points, radar mode) are now visible there; they are shared with tab 1 and saved in the configuration. The episode list and the result preview are separated by a bar that can be dragged to change their height; the position is remembered.

- `trackforge_core`: the sync measurement, track roles and reading of tracks as a Python package without a window. The desktop app and `tools/track_roles.py` now use it; their results are the same as before.
- Command line `python -m trackforge_core` (`probe`, `roles`, `solve`, `verify`, `dts`) with JSON output, result codes and Czech or English texts – see `docs/core.md`.
- Desktop app: new tab "DTS cores": finds movies where the DTS core is stored a second time as a separate track next to DTS-HD (HandBrake does this), shows how many files it is and how much space a merge saves, and saves the analysis as Markdown, CSV and JSON. The separate core is removed only after a bit-exact proof; the result is checked frame by frame against the original and goes into a new file or replaces the original.
- DTS cores: in a file with several cores only those that pass the proof are removed, and a core with the same sound but shifted in time is reported with the size of the shift and left in place.
- Sync: every audio track added from the dub file is checked too – against the good file and against a kept track of the same language. A track that does not fit (shifted or cut) stops the result instead of being muxed out of sync.
- DTS cores: when the separate core has the same sound as DTS-HD but at another time – shifted as a whole or only after a missing frame – TrackForge shows by how much and from where, and removes it only after a confirmation: a button at the file in the window, `--accept-shifted` on the command line; until then the file waits and nothing is written. DTS-HD is never moved. Another track of the same language (e.g. AC3) is compared with both as information, and a warning appears when the removal changes the timing you hear.
- Own tool set: the desktop app downloads FFmpeg and MKVToolNix itself (built and tested in this repository, checked by SHA-256, started for a trial before use). Every version of TrackForge uses one exact set, so the results are the same everywhere. The last working set stays when a download fails; the download can be switched off, the set can be loaded from a file, and own tools can be used instead (paths from older settings are kept).
- Command line: `tools status`, `tools install`, options `--tools` and `--tools-dir`; the JSON of every command says which tools and versions were used.

- Desktop app: new tab "Start of the audio (Plex)" and command line `gap scan` / `gap fix`: finds finished films where an audio track begins seconds after the picture (Plex cannot transcode them) and AC3 fallback tracks that lost the delay of their source, and repairs them into a copy or, after a full check, in place.
- Tabs "DTS cores" and "Start of the audio (Plex)": a click on a heading sorts the list, the second click turns the order round; files are processed in the order shown. New button that unchecks the films with a different number of frames.
- The repair of the start of the audio reads the film once for the check and all joined tracks (before: once more for every track). Progress is shown inside every film, on the command line (`--progress`) also the current step.
- `trackforge_core.clean` and `trackforge_core.tags`: the junk cleaner, "My conventions", the integrity check and the MKV tags are part of the core too; `tools/mkv_tags.py` and `tools/fix_dub_sync.py` use the same code. Results stay the same.
- `trackforge_core.mux` and `trackforge_core.fallback`: putting the resulting film together and the AC3 / E-AC3 tracks are part of the core. The desktop app (tab 1, batch, remux without a dub, Chirurg) uses it with the same results as before.
- Sync: a dub is verified also when the good film has another mix of the original – it is then checked against the original of its own file. When the sound of the two files does not agree at all, the picture is compared (also with different black bars or HDR against SDR). A dub that drifts or jumps never passes this way.
- Sync: a dub with the same offset in the whole film gets this offset added and is measured again, instead of being refused.
- Sync: an AC-3 or E-AC-3 dub that drifts or jumps is repaired without encoding: whole frames are left out or silent ones put in, in quiet places, and the finished track is measured again over the whole film. A jump over 1 s (another cut) is still refused.
- Subtitles run in the shared core too: recognition of forced, SDH and commentary tracks, forced captions from PGS and DVD subtitles, ASS → SRT, removal of duplicate and empty tracks. The results are the same as before; new is the command `python -m trackforge_core subs` (reads only).
- The log says plainly whether the dub drifts, jumps or only cannot be measured, and the tag `AUDIO_SYNC_METHOD` says how it was verified.

### Changed
- A film that is still being written next to its final place is called `….part`, not `.mkv`, so Plex and others do not take it into their library.
- DTS cores: files that a network drive did not deliver within 2 minutes are read once more at the end of the analysis; if it fails again, the reason is said in words.
- Silence in front of AC3 / E-AC3 has the same placement of channels as the film (3.0 is not 2.1), so the format does not change inside the track.
- The repair of the start of the audio no longer refuses films whose picture begins a few milliseconds later than the audio.
- A dub delayed by more than 0.5 s no longer leaves an empty start of the track, which sent Plex transcoding into an endless restart: silence is put in front. AC3 and E-AC3 stay untouched (lossless), FLAC and PCM stay lossless, other formats are encoded. DTS, DTS-HD, TrueHD and Atmos keep their track and get an AC3 track from the start next to it. The result is checked by its first audio packets.
- A result that does not pass the integrity check is reported as an error instead of "done" (the file stays for a look); in the batch the episode is marked as failed.
- The desktop app no longer needs SciPy: the core does the same computation with numpy. SciPy is only used by the tests (`tests/requirements.txt`).
- Sync verification by anchors: many short windows, and only places with a clear match count – music, effects and laughter; dialogue is left out (5.1 without the centre channel, stereo L−R). A correct dub in another language is no longer refused, the delay is refined to milliseconds, and jumps in the delay are reported from 60 ms (above 150 ms the result is refused). When only a few clear places agree, their delay is offered for a check by ear.
- Measured pieces are read exactly on the timeline of the MKV (codec delay of the track, a track that starts later, inexact FFmpeg seeking), so the measured delay matches what mkvmerge applies.
- When both videos have the same frame rate, only tempo 1:1 is tried, and when no tempo is confirmed, 1:1 stays the suggestion (another tempo would stretch the dub).
- Batch: a dub file without an audio track in the wanted language is reported as an error instead of giving an output without the dub.

### Fixed (compared to MKV Master Suite v35)
- Subtitles: an empty PGS or DVD track is found and removed (it never was), drawings in ASS are no longer left in the SRT as text like "m 0 0 l 100 0", and after a change of the subtitles the film is replaced only when the new file has all the tracks it should have.
- PAL dubs (25 fps against 23.976 / 24 fps): the dub is now stretched before it is compared, so the sync is found
  reliably instead of by chance.
- 25 → 24 and 25 → 23.976 are no longer confused; the closest conversions are checked by measurement.
- A jump in the delay (different cut) is detected and refused instead of being stretched or silently ignored.
- New check of the finished sync across the whole movie; unconfirmed results are refused in batch mode.
- An FFmpeg error is no longer treated as success; unmeasurable windows no longer count as a 0.000 s delay.
- Removing duplicate or empty subtitles no longer turns a cover image attachment into a video track; such existing
  tracks are removed by the junk cleaner.
- The junk cleaner no longer fails completely when a track has the Default flag set.
- A track name containing "ma" is no longer taken as lossless audio.
- The AC3/E-AC3 fallback is made again for DTS-HD MA whose bit rate is stored in the track statistics (it was taken as a lossy DTS core and skipped); a commentary or audio description in AC3 no longer stops the fallback for its language.
- The AC3/E-AC3 fallback plays with its source also when the source track starts later or was moved by a delay (the fallback used to lose the delay and played out of sync).
- A dub that is stretched to another tempo keeps its place when the whole dub file starts later than at zero.
- When FFmpeg cannot read a subtitle track, the ASS → SRT conversion and the cleaner of empty subtitles keep the track (it used to be taken as empty and removed). Converted subtitles keep the hearing impaired and commentary flags.
- The integrity check notices a result without video (it used to pass), and a failed clean-up of the header is reported as an error in the log.
- `tools/fix_dub_sync.py`: a re-encoded track keeps its place in a file that starts later than at zero.
- The result can no longer be written over one of the source files.
- A cancelled or failed mux leaves no temporary files next to the output.
- Commentary, visual impaired and hearing impaired flags are read from mkvmerge correctly (they were looked up under wrong keys).
- Commentary tracks are no longer pre-selected for the output and can never be chosen as the reference track for the sync (audio description had too small a penalty: a 6-channel AD track could still win).
- The batch used the radar settings from tab 1 without showing them anywhere.
- The cleaner no longer deletes all tags (`--tags all:`): it used to remove the encoding information and the track statistics too, so MediaInfo lost the bitrate after cleaning.
- "My conventions" keep the name of commentary and audio description tracks and put them after the other tracks of the language.
