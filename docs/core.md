# TrackForge core (`trackforge_core`)

[← README](../README.md) · [Česky](cs/core.md)

The computing part of TrackForge as a Python package without any window. The desktop app, the command line and
[HB Cluster](https://github.com/maseklab/hb-cluster) use the same code, so their results cannot drift apart.

- **No window, no configuration:** the core never reads the settings of an application. Tool paths and options are
  passed in (`Ctx`, `Tools`).
- **Only numpy.** Cross-correlation and polyphase resampling are written in numpy (the desktop app used SciPy before;
  the results agree to the rounding of floating point numbers).
- **Relative imports only:** the package also works when copied under another name.
- **Version inside:** `trackforge_core.__version__` (same as the app), JSON format version `trackforge_core.SCHEMA`.

## Command line

```
python -m trackforge_core [options] <command> ...

  probe FILE...                         tracks of files as the desktop app reads them
  roles PATH... [--no-audio]            commentary and audio description among the audio tracks
  solve GOOD BAD [--points 5|10|15|25] [--mode classic|envelope|optical]
                                        tempo and delay of a dub + verification over the whole film
  verify GOOD BAD --tempo T --delay D [--mode classic|envelope]
                                        verification of a given tempo and delay
  dts scan PATH... [--report DIR] [--all]   DTS cores: how many files, how big, how much space is saved
  dts verify PATH...                    DTS cores: full proof (reads whole files)
  dts merge PATH... [--in-place] [--suffix .dts_slouceno]
                                        DTS cores: remove the separate core after the proof and check

solve / verify:  --ref-good IDX --ref-bad IDX   reference tracks (ffprobe index), otherwise chosen automatically
roles / dts:     --no-recursive                 folders are otherwise searched for .mkv recursively
Options:         --ffmpeg --ffprobe --mkvmerge --mkvextract --mkvpropedit   tool paths (otherwise PATH)
                 --lang cs|en (text fields), --progress (percent on stderr), --pretty, --out FILE,
                 --temp DIR, --workers N
```

Only `dts merge` writes files; every other command only reads.

**The output is always one JSON object** on stdout (UTF-8), also after an error:

| Field | Meaning |
|---|---|
| `tool`, `version`, `schema`, `command` | `trackforge_core`, version of the core, version of this format (raised only by an incompatible change), command |
| `ok` | `true` = the command ran (a refusal such as `refused_cut` is a normal result); `false` = error |
| `error` | when `ok` is `false`: `code` (`not_found` = a given file or folder does not exist, `cancelled`, `unexpected` or the kind of the error: `ToolError`, `ProbeError`, `ValueError`, `OSError`…) and `message` |
| `events` | `solve` and `verify`: the course of the measurement as codes and numbers (see below) |

**Exit code:** 0 = the command ran, 1 = error, 2 = wrong arguments, 130 = cancelled (Ctrl+C stops the running tool).

### `probe`

`files[]`: `path`, `duration`, `audio[]` (`idx` = ffprobe index, `mkv_id`, `lang_raw` (normalised: cze, eng, slo…),
`title_raw`, `codec`, `channels`, `bit_rate`, `bit_rate_est` (estimate for lossless tracks without statistics),
`is_default`, `is_ad`, `is_comm`), `subs[]` (`idx`, `mkv_id`, `lang_raw`, `title_raw`, `codec`, `forced`,
`is_default`, `is_sdh`, `is_comm`, `frames`), `mkv_v` (mkvmerge IDs of real video tracks, without cover pictures).

### `roles`

`files[]`: `path`, `duration`, `note` (`fewer_than_two_audio_tracks` or `null`) and `tracks[]` with `idx`, `mkv_id`,
`lang`, `codec`, `channels`, `title` and:

| Field | Values |
|---|---|
| `role` | `main`, `same` (same mix), `commentary`, `ad` (audio description), `score` (music only), `other` (another dub or mix), `unknown` |
| `label_role` / `audio_role` | role by the label (flag, name) / by the sound, or `null` |
| `confidence` | `certain`, `high`, `medium`, `by_label`, `none` |
| `mismatch` | the label and the sound disagree |
| `propose_remove` | proposed for removal (commentary, audio description) |
| `reason` | `label_confirmed`, `label_but_sounds_like`, `label_but_same`, `label_unclear`, `label_unverified`, `unlabeled_by_audio`, `audio`, `only_track_of_language`, `not_measured` |
| `audio_reason` | `main_of_language`, `audio_same`, `audio_ad`, `audio_commentary`, `audio_other`, `audio_failed` |
| `metrics` | `match` (% of 100 ms frames that sound like the main track), `extra` (% with extra speech), `lag_ms`, `points` |
| `text` | the same as one sentence in `--lang` |

### `solve` and `verify`

The sync model is `t_good = delay + t_dub / tempo` (seconds; a positive delay plays the dub later).

`solve` returns `status`:

| `status` | Meaning |
|---|---|
| `verified` | the verification over the whole film passed |
| `unverified` | the verification did not pass: refuse the result or let a person decide |
| `optical_unverified` | optical mode (picture cuts), not verified by sound |
| `refused_cut` | a jump in the delay (different cut); `message`: `offset_before`, `offset_after`, `around_pct` |
| `refused_parts` | too few consistent measurements; `message`: `valid`, `points` |

Further `tempo`, `delay`, `drift`, `source` (`prescan` = a standard frame rate conversion, `radar`), `candidate`
(`1:1`, `25>23.976`, `24>23.976`, `25>24`, `23.976>25`, `24>25`, `23.976>24`, `nonstandard`), `method`,
`verification`, `radar` (`all`, `valid`, `win_sec`, `points`, `kind`, `cut_suspect`), `durations`, `pair` (`good`,
`bad`, `lang`).

`verification` (`verify` returns it at the top level): `passed` and `checks[]` with `role` (`reference` = the pair the
sync was measured on), `rule` (`legacy`), `passed`, `tol`, `ok`, `measured`, `median`, `jumps` and `points[]`
(`pct`, `t_good`, `window`, `offset` = difference from the model in seconds or `null`, `quality`, `method`, `psr`,
`counted`, `note`).

Events (`events[]`, field `code`): `prescan.start`, `prescan.candidate`, `prescan.found`, `prescan.confirmed`,
`prescan.rejected`, `prescan.none`, `verify.result`, `radar.point`, `measure.error`, `radar.cut_suspect`,
`radar.stable`, `radar.rescue`, `tempo.candidates`, `tempo.nonstandard`, `candidate`, `solve.chosen`. The desktop app
writes its log from exactly these events.

### `dts scan`, `dts verify`, `dts merge`

DTS-HD MA and HRA carry the classic DTS core inside. HandBrake and some rippers can also write that core as a separate
track, so it is stored twice. Merging removes the separate copy; players that cannot play DTS-HD still find the core
inside it.

1. **Pairing** (the same rule as HB Cluster): same language; a 5.1 core goes with 5.1 or 7.1 DTS-HD, a stereo DTS
   (commentary) never with 5.1 / 7.1; every DTS-HD gets at most one core. With several options the neighbouring track
   and the same number of frames decide.
2. **Proof** (one full read): every frame of the separate core must be bit for bit the same as the core inside DTS-HD
   (FFmpeg bitstream filter `dca_core`), in the same order and at the same time (±3 ms: MKV keeps whole milliseconds
   and rounds every track on its own; a DTS frame lasts 10.67 ms). The core may be shorter; at most 2 extra frames are
   allowed, only at the very start or end. A core with the same sound at a constant other time is reported with its
   shift (`core_shifted`) – one of the two tracks is out of sync, so it is left as it is. Anything else, or a read
   error, refuses the core.
3. **Merge** with mkvmerge, only the proven cores: in a file with several pairs where only some pass, the others stay
   (`skipped`). Everything else stays: picture, other audio, subtitles, chapters, attachments, global tags, track names
   and flags. If the core was the default track, DTS-HD gets the Default flag.
4. **Check** (one full read of the result): every kept track frame by frame the same as in the original (video after
   removing the parameter sets mkvmerge may add; audio and subtitle times may differ by rounding up to 5.5 ms, never by
   a shift of the whole track), chapters, attachments, global tags, track names and flags.
5. **Result:** a new file `<name>.dts_slouceno.mkv` next to the original. With `--in-place` the original is replaced
   – only after a passed check, through a temporary file in the same folder and after checking the free space. Do not
   use `--in-place` for files you still share (torrents): their content changes.

`dts scan` reads only the file headers. `totals`: `files`, `bytes`, `files_with_pairs`, `pairs`,
`bytes_with_pairs`, `saving`, `saving_estimated_files`, `frames_mismatch_pairs`, `frames_unknown_pairs`, `errors`,
`groups` (subfolders), `truehd_ac3_files`, `truehd_ac3_bytes` (TrueHD + AC3 is only reported: TrueHD in MKV does not
carry the AC3 core, so there is nothing to merge). `files[]` (with pairs or errors, `--all` = all): `path`, `size`,
`duration`, `saving`, `error`, `truehd_ac3`, `pairs[]` (`hd`, `core` (track: `idx`, `lang`, `channels`, `profile`,
`bit_rate`, `frames`, `bytes`, `default`, `title`), `saving`, `saving_estimated`, `frames_equal`, `frames_diff`).
`--report DIR` writes `dts_report.md`, `dts_report.csv` and `dts_report.json`.

`dts verify`: `files[]` with `path`, `pairs`, `ok`, `error` and `proof[]`: `hd`, `core`, `ok`, `matched`,
`mismatched`, `core_frames`, `hd_frames`, `lead_extra`, `trail_extra`, `interior_missing`, `hd_extra`, `found_pct`
(% of the core frames whose content is anywhere in DTS-HD) and `shift_ms` (constant shift, core time − DTS-HD time,
positive = the separate core plays later; `null` = no shift or not the same sound).

`dts merge`: `scan_totals`, `totals` (`files`, `merged`, `partial`, `refused`, `errors`, `saved`) and `results[]`:
`path`, `status` (`merged` – also when only some cores were removed –, `nothing`, `refused`, `error`, `cancelled`),
`reason`, `detail`, `out_path`, `in_place`, `size_before`, `size_after`, `saved`, `pairs`, `proof`, `default_moved`,
`skipped` (cores left in the file: `hd`, `core`, `lang`, `reason`, `shift_ms`), `seconds`. Reasons: `no_pairs`,
`probe_failed`, `ffmpeg_without_dca_core`, `output_exists`, `no_space`, `read_error`, `core_differs`, `core_shifted`,
`track_map_failed`, `mux_failed`, `read_error_output`, `check_streams`, `check_packets`, `check_meta`,
`check_chapters`, `check_tags`, `check_attachments`, `source_changed`, `tool_failed`, `os_error`.

## From Python

```python
from trackforge_core import Ctx, Tools
from trackforge_core import dts, roles, sync
from trackforge_core.measure import Track

ctx = Ctx(tools=Tools.find(ffmpeg=r"C:\ffmpeg\bin\ffmpeg.exe"), cancel=lambda: stop_requested,
          progress=lambda x: print(f"{x:.0%}"), on_event=print)
tracks, result, duration = roles.analyze_file(ctx, "movie.mkv")
sol = sync.solve_sync(ctx, Track("good.mkv", 1), Track("dub.mkv", 1), dur_good, dur_dub,
                      sync.SolveOptions(mode="envelope"))
report = dts.scan(ctx, ["/movies"])
```

Cancelling raises `trackforge_core.Cancelled` and stops the running tool; a failed tool raises `ToolError`.

## Measuring: prepared for the next versions

The measurement is split into three parts, so that a later version changes one of them without changing the callers:

| Part | Now | Planned |
|---|---|---|
| `Signal` – what is measured | `mix="full"` (all channels mixed to mono), `feature="raw"` or `"onset"` | measuring without the centre channel (`no_center`, `side`, `auto`) |
| `Rule` – when a verification passes | `legacy`: 8 windows of 40 s, 80 / 120 ms, at least 75 % of the measured points | anchors with a robust quality (`psr`, `min_quality`); weak points do not count (`counted`, `note`) |
| `Check` – which pair of tracks is verified | `reference` | also the added track (`added`) and dub against dub (`dub_vs_dub`); jumps in `jumps` |
