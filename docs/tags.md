# MKV tags – shared by HB Cluster, TrackForge and a library overview

[← README](../README.md) · [Česky](cs/tags.md)

Global tags (they apply to the whole movie) hold neutral technical information: no names of people, computers or
programs, apart from the version of the encoding software. `ffprobe` shows them as format tags:

```
ffprobe -v error -show_entries format_tags -of default=nw=1 movie.mkv
```

## What is written

| Tag | Written by | Value |
|---|---|---|
| `ENCODING_PRESET` | HB Cluster | preset name (with "(Modified)" for an edited job) |
| `ENCODING_PRESET_VER` | HB Cluster | preset generation (only for presets with a version) |
| `ENCODING_PARAMS` | HB Cluster | allowed encoding options, e.g. `encoder=x265_10bit; rf=19; preset=slow; …` |
| `ENCODING_SOFTWARE` | HB Cluster | e.g. `HandBrake 1.11.2` |
| `ENCODING_DATE` | HB Cluster | end of the encode, UTC, ISO 8601: `2026-12-08T12:20:00Z` |
| `AUDIO_SYNC_CHECK` | TrackForge | `verified` or `manual` |
| `AUDIO_SYNC_DATE` | TrackForge | when the dub was synced, same format as `ENCODING_DATE` |
| `AUDIO_SYNC_METHOD` | TrackForge | only when the verified dub was not simply measured against the good film (since 0.35.0-dev.9), see below |
| `SUB_SYNC_CHECK` | TrackForge | `verified` or `manual` |
| `SUB_SYNC_DATE` | TrackForge | when the subtitles were synced, same format as `ENCODING_DATE` |

- `verified` = the sync was confirmed by the control measurement across the whole movie (tab 1 and the batch; with
  the fix tool `tools/fix_dub_sync.py`, the check of the copy in which all Czech tracks came out in sync).
- `manual` = a person set the delay or accepted an unconfirmed result: the manual surgeon, an external file added in
  the preview, "continue anyway" after an unconfirmed measurement, the optical mode in tab 1, a manual fix without
  a check.
- `AUDIO_SYNC_METHOD` is one or more of these words, separated by commas: `dub_file` = checked over the original of the dub's own
  file, because the good film has another mix; `offset` = the dub got an offset of its own; `picture` = the picture said how the
  two files fit together; `repaired` = frames were put in or left out so that the dub no longer drifts or jumps; `parts` = the dub
  is from another cut and was put together from parts (since 0.36.0-dev.3). Without the tag the dub was measured directly.
- Subtitles from the second (dub) file get the same status as the audio (they are shifted by the same delay and
  tempo). External subtitles are `manual`; since 0.36.0-dev.3 they are `verified` when they were fitted to the film by themselves and
  confirmed.
- When a dub or subtitles come from somewhere else, the earlier `AUDIO_SYNC_*` / `SUB_SYNC_*` no longer apply: the new
  status replaces them, and when it cannot be determined (batch in optical mode without a measurement), they are
  removed.

## What TrackForge keeps and what it drops

- The global tags of the result come **only from the good source** and are read before the mux. Nothing is taken
  from the second file (the dub source), not even its `AUDIO_SYNC_*`.
- The cleaner (post-processing and tab 6) keeps global tags starting with `ENCODING_`, `AUDIO_SYNC_` and `SUB_SYNC_`.
  Other global tags (ads, rip names, `ENCODER`, `TITLE` …) and tags of chapters, editions and attachments are dropped.
- Tracks keep only their statistics (`BPS`, `DURATION`, `NUMBER_OF_FRAMES`, `NUMBER_OF_BYTES`, `_STATISTICS_*`);
  MediaInfo shows the bitrate from them. The cleaner drops all other track tags.
- With the cleaner off, all global tags of the good source stay unchanged; only the sync status is added.
- Tags are written with `mkvpropedit` (header only, no remux). When they cannot be read (`mkvextract` missing),
  TrackForge leaves the tags alone instead of deleting them blindly.
- `python tools\mkv_tags.py "Movie.mkv"` shows what cleaning would keep and drop in a file, without changing it.

## For a library overview (Radarr)

- Names and values are stable: names in upper case, status values as lower-case English words.
- All dates are UTC in the form `YYYY-MM-DDTHH:MM:SSZ`, so they can be sorted and compared as text.
- The tags survive a remux with `mkvmerge` and with `ffmpeg -c copy` (tested; `ffmpeg` only adds its own `ENCODER`).
