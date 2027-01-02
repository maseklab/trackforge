# TrackForge core (`trackforge_core`)

[← README](../README.md) · [Česky](cs/core.md)

The computing part of TrackForge as a Python package without any window. The desktop app, the command line and
[HB Cluster](https://github.com/maseklab/hb-cluster) use the same code, so their results cannot drift apart.

- **No window, no configuration:** the core never reads the settings of an application. Tool paths and options are
  passed in (`Ctx`, `Tools`).
- **Only numpy.** Cross-correlation and polyphase resampling are written in numpy (the desktop app used SciPy before;
  the results agree to the rounding of floating point numbers). Filling the start of the audio works even without numpy, see `gap fix`.
- **Relative imports only:** the package also works when copied under another name.
- **Version inside:** `trackforge_core.__version__` (same as the app), JSON format version `trackforge_core.SCHEMA`.

## Command line

```
python -m trackforge_core [options] <command> ...

  probe FILE...                         tracks of files as the desktop app reads them
  roles PATH... [--no-audio]            commentary and audio description among the audio tracks
  subs PATH...                          forced, SDH and commentary among the subtitles, forced captions inside PGS (reads whole files)
  ocr PATH... [--langs LANG,LANG] [--srt DIR]
                                        picture subtitles (Blu-ray, DVD) read as text, with the captions it is not sure of
                                        (films, .sup and .idx files; reads whole files)
  solve GOOD BAD [--points 5|10|15|25] [--mode classic|envelope|optical] [--rule anchors|legacy]
                [--add IDX...] [--keep-good IDX...] [--no-fps] [--repair DIR]
                                        tempo and delay of a dub + verification over the whole film
  verify GOOD BAD --tempo T --delay D [--mode classic|envelope] [--rule anchors|legacy]
                [--add IDX...] [--keep-good IDX...]
                                        verification of a given tempo and delay
  map GOOD BAD [--add IDX...] [--no-picture] [--no-fps]
                                        where every part of the film is in the dub: another cut, another speed, small steps
                                        (reads both files from the beginning to the end)
  own PATH... [--langs LANG,LANG] [--limit 120] [--quick]
                                        does the dub of finished films fit the original next to it? (reads parts of every film,
                                        the whole film only when they do not agree; never with --quick)
  pair FILM... --with FILE... [--langs LANG,LANG]
                                        which file belongs to which film, by their sound: episodes whose names say nothing
                                        (reads pieces of the films and the files with a dub from the beginning to the end)
  quality PATH...                       how good the audio tracks really are: how high they reach, what is in their channels, noise
  health PATH... [--how quick|read|decode]
                                        are the files whole? only the header, or every packet and the sound decoded, or the picture too
  dts scan PATH... [--report DIR] [--all]   DTS cores: how many files, how big, how much space is saved
  dts verify PATH...                    DTS cores: full proof and the control track for a shifted core (reads whole files)
  dts merge PATH... [--in-place] [--suffix .dts_slouceno] [--accept-shifted]
                                        DTS cores: remove the separate core after the proof and check
  gap scan PATH... [--min 2.0] [--all]  audio that begins late (Plex) and AC-3 fallbacks that lost their delay
  gap fix PATH... [--min 2.0] [--in-place] [--suffix .bez_mezery]
                                        fill the start with silence
  tools status                          is the tool set of this version on the disk? (never connects anywhere)
  tools install [--file ARCHIVE]        download the tool set (or take it from a file), check it and switch to it

solve / verify / map:  --ref-good IDX --ref-bad IDX   reference tracks (ffprobe index), otherwise chosen automatically
                 --rule                         anchors (default) or legacy (8 windows of 40 s as up to 0.35.0-dev.2)
                 --add IDX...                   tracks of BAD that will be added: each is checked against GOOD
                 --keep-good IDX...             tracks kept from GOOD (a track of the same language is checked
                                                against the added one); default all audio tracks of GOOD
                 --no-fps                       do not use the frame rates of the videos (solve)
                 --repair DIR                   an added AC-3 / E-AC-3 track that drifts or jumps is repaired without
                                                a loss into this folder (solve)
roles / subs / ocr / dts / own / quality / health: --no-recursive   folders are otherwise searched for .mkv recursively
Options:         --ffmpeg --ffprobe --mkvmerge --mkvextract --mkvpropedit   tool paths (otherwise the tool set,
                                                otherwise PATH)
                 --tools auto|set|path          which tools: the set when it is installed, only the set, never the set
                 --tools-dir DIR                folder of the tool sets
                 --lang cs|en (text fields), --progress (percent and steps on stderr), --pretty, --out FILE,
                 --temp DIR, --workers N
```

Only `dts merge` and `gap fix` write to films; `solve --repair` writes new tracks into its folder; `ocr --srt` writes SRT files into its folder; `tools install`
writes only into the folder of the tool sets; every other command only reads.

**The output is always one JSON object** on stdout (UTF-8), also after an error:

| Field | Meaning |
|---|---|
| `tool`, `version`, `schema`, `command` | `trackforge_core`, version of the core, version of this format (raised only by an incompatible change), command |
| `ok` | `true` = the command ran (a refusal such as `refused_cut` is a normal result); `false` = error |
| `error` | when `ok` is `false`: `code` (`not_found` = a given file or folder does not exist, `cancelled`, `unexpected` or the kind of the error: `ToolError`, `ProbeError`, `ValueError`, `OSError`…) and `message` |
| `tools` | which tools were used: `source` (`set`, `own`), `set`, `wanted` (the set of this version), `verified` (`true` only when all five programs are from the set of this version) and `versions` of the programs |
| `events` | `solve` and `verify`: the course of the measurement as codes and numbers (see below) |

**Exit code:** 0 = the command ran, 1 = error, 2 = wrong arguments, 130 = cancelled (Ctrl+C stops the running tool).

### `tools`

Every version of the core names one exact tool set (`trackforge_core/toolset.json`): FFmpeg, FFprobe, `mkvmerge`,
`mkvextract` and `mkvpropedit`, built and tested in this repository. `install` downloads the archive for the system,
checks its SHA-256 and that of every program, lets all five programs do a small job and only then switches to the set.
When anything fails, nothing changes and the last working set stays. The two newest sets are kept.

`toolset`: `state` (`ready` = the set of this version, `older` = only the last working set, `missing`, `unsupported` =
no set for this system), `wanted`, `set`, `dir`, `root`, `versions`, `tools` (paths). Error codes: `toolset_platform`,
`toolset_network`, `toolset_checksum`, `toolset_file` (the given file is not the set of this version), `toolset_archive`,
`toolset_trial` (the new programs did not start), `toolset_space`, `toolset_disk`, `toolset_missing` (`--tools set`
without a set).

Folder: `%LOCALAPPDATA%\TrackForge\tools`, on Linux `~/.local/share/trackforge/tools`; another one with `--tools-dir`
or the variable `TRACKFORGE_TOOLS_DIR`. Without internet, copy the archive `tf-tools-…` from the release and use
`tools install --file`.

### `probe`

`files[]`: `path`, `duration`, `audio[]` (`idx` = ffprobe index, `mkv_id`, `lang_raw` (normalised: cze, eng, slo…),
`title_raw`, `codec`, `channels`, `bit_rate`, `bit_rate_est` (estimate for lossless tracks without statistics),
`is_default`, `is_ad`, `is_comm`), `subs[]` (`idx`, `mkv_id`, `lang_raw`, `title_raw`, `codec`, `forced`,
`is_default`, `is_sdh`, `is_comm`, `frames`), `mkv_v` (mkvmerge IDs of real video tracks, without cover pictures).

**Recordings** (MPEG streams: `.ts`, `.m2ts`, `.mpg`). FFmpeg and mkvmerge list their tracks in another order, so they are paired by the
number of the stream; a track mkvmerge cannot read is left out. Their clock does not begin at zero: FFmpeg keeps it, mkvmerge does not, and
an offset measured by the one is wrong for the other. Therefore `solve`, `verify` and `map` refuse a recording with the message `recording`.
In Python, `recording.is_recording(ctx, path)` recognises one, `recording.needs_mkv(ctx, path)` also an MP4 that was cut without encoding (what
was cut off is hidden before zero), and `recording.as_mkv(ctx, path, folder)` writes such a file as an MKV without encoding and returns its path (the same recording only once; `RecordingError.code`: `no_space`, `unreadable`).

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

### `subs` (since 0.35.0-dev.10)

`files[]`: `path` and `tracks[]` with `idx`, `mkv_id`, `lang`, `codec`, `title`, the labels `forced`, `sdh`, `comment` and:

| Field | Values |
|---|---|
| `role` / `label` | `full`, `forced`, `sdh`, `commentary`, `unknown` / role by the label, or `null` |
| `confidence` | `certain`, `high`, `medium`, `label` (only by the label), `none` |
| `mismatch` | the label says something else, or a special track has no label |
| `n`, `n_forced` | captions, captions with the forced flag (PGS, VobSub) |
| `forced` | `none`, `some`, `all`, `unknown`, for text subtitles empty |
| `extractable` | only some captions are forced: they can be taken out into a track of their own |
| `why`, `note`, `text`, `forced_text` | the reason as a code with numbers, how the label fits, both as sentences in `--lang` |

### `solve` and `verify`

The sync model is `t_good = delay + t_dub / tempo` (seconds; a positive delay plays the dub later).

`solve` returns `status`:

| `status` | Meaning |
|---|---|
| `verified` | the verification over the whole film passed, and so did the check of every added track |
| `unverified` | the verification did not pass: refuse the result or let a person decide; `message.reason` says why (see below, `added` = an added track does not fit, with `track`, `lang`, `verdict`, `where` and its failed checks in `message.checks`); `message.refined` = `true` when the delay is the median of the few clear places that agree (a better suggestion than the radar) |
| `optical_unverified` | optical mode (picture cuts), not verified by sound |
| `refused_cut` | a jump in the delay (different cut); `message`: `offset_before`, `offset_after`, `around_pct` |
| `refused_parts` | too few consistent measurements; `message`: `valid`, `points` |

Further `tempo`, `delay`, `drift`, `source` (`start` = a few short pieces, `prescan` = a standard frame rate conversion, `radar`), `candidate`
(`1:1`, `25>23.976`, `24>23.976`, `25>24`, `23.976>25`, `24>25`, `23.976>24`, `nonstandard`), `method`,
`verification`, `radar` (`all`, `valid`, `win_sec`, `points`, `kind`, `cut_suspect`), `durations`, `pair` (`good`,
`bad`, `lang`, `lang_bad`), `rule`, `fps` (`good`, `bad` or `null`) and `added[]` (`idx`, `lang`, `same_lang_good`).

`relation` says how the two files were put together: `sound` or `picture` (see *An added dub*). `added_tracks[]` is what is known
about every added track:

| Field | Meaning |
|---|---|
| `track`, `lang`, `ok` | ffprobe index in the dub file, language, may it be used |
| `verdict` | `fits`, `offset`, `drifts`, `jumps`, `contradiction`, `unmeasurable` |
| `via` | `direct` = measured against the good film, `dub_file` = over the original of its own file |
| `extra` | seconds to add to `delay` for this track only |
| `where` | against what a drift or a jump was seen: `good` or `own` (the original of its own file) |
| `repaired`, `path`, `delay_ms` | the repaired track and its delay in the film (instead of `delay` and `extra`) |
| `inserted`, `dropped`, `edits[]`, `share` | silent frames put in, frames left out, the places (`t`, `frames`, `level` in dB), share of the places within 40 ms afterwards |
| `unsure[]` | stretches (`from`, `to` in s of the good film, `jump` in s) where the place of a jump is only a guess and has to be heard; then `ok` is `false`, the track is `repaired` and `status` stays `unverified` |
| `repair_error`, `repair_detail` | why it was not repaired: `format`, `tempo`, `few_places`, `hole`, `cut`, `too_many`, `read_error`, `frames`, `check`, `tool` |

`verification` (`verify` returns it at the top level): `passed` and `checks[]`:

| Field | Meaning |
|---|---|
| `role` | `reference` = the pair the sync was measured on; `added` = an added track against the reference track of the good file; `dub_vs_dub` = against a track of the same language kept from the good file; `added_vs_bad_ref` = against the original of its own file; `picture` = the pictures of both files |
| `rule` | `anchors`, `anchors_added`, `anchors_own`, `picture` or `legacy` |
| `passed`, `reason` | why it failed: `few_anchors`, `jump`, `inconsistent`, `drift`, `spread`, `offset` (see Measuring); the picture: `no_picture`, `few_places`, `picture_differs` |
| `replaced` | `true` = failed or unclear, but the track was verified another way |
| `ok`, `measured`, `total` | clear places that agree / clear places / places measured (`legacy`: points within the tolerance / measured points) |
| `median`, `tol` | median difference from the model of the places that agree (s), tolerance around it |
| `jumps[]` | `pct`, `t`, `before`, `after`, `size` (s), `n_before`, `n_after`, `consistent` (both parts agree inside) |
| `limits` | the limits of the rule, the measured `drift` (s) and `long_window` / `long_used` when the long windows were used |
| `track` | ffprobe index of the checked track of the dub file |
| `points[]` | `pct`, `t_good`, `window`, `offset` (difference from the model in seconds or `null`), `quality`, `psr`, `method` (measured signal: `no_center`, `side`, `full`, `noise`, `…+wave` = refined by the waveform), `counted`, `note` (`low_psr`, `read_error`, `silence`, `before_start`), `extra` (all signals of the place) |

### `map` (since 0.36.0-dev.3)

`pair`, `fps` as in `solve` and `tracks[]`, one for every added track: `track`, `lang`, `status` (`verified`, `unverified`,
`not_found`), `message` (`reason`: `little` = less than half of the film comes from the dub, `few_places`, `scatter` = the places of a
part do not agree, `hole` = a long stretch without a clear place (`from`, `to`), `unsure` = `places[]` to be heard by a person, also where several clear places in a row lie beside their part, `picture` =
placed by the picture only, `voices` says whether at least the voices of both languages speak at the same time), `via` (`direct`,
`dub_file`, `picture`), `text` and `reason_text` in `--lang` and `map`:

| Field | Meaning |
|---|---|
| `tempo` | as in `solve`, to about a millionth |
| `parts[]` | `a`, `b` = from, to in the good film (s), `delay` (`t_good = delay + t_dub / tempo` in this part), `clear` / `points` (clear places of the measured ones), `quality`, `curve[]` (place, difference from `delay` in s, quality), `gain` (short parts only: how much better it explains the sound than its neighbours would; under 45 the place is in `unsure`) |
| `joins[]` | between two parts: `a` → `b` in the good film (more than 0 = the dub does not have this stretch), `c` → `d` in the dub (this stretch is left out), `early`, `late` (the place lies between them), `loud` (s of sound in this range), `by` = `sound` or `picture` |
| `share`, `clear`, `speech` | share of the film found in the dub; how clear a second of its sound and of its voices is |
| `tried[]` | the speeds that were tried: tempo, share of the windows, score |

**The joins** are looked at in the picture (`trackforge_core.align.cuts`): it moves a join to the exact picture, adds a short scene the sound
missed, leaves out a part that only sounds alike but shows something else, and finds where the film really begins and ends in a recording
with adverts around it. Since 0.36.0-dev.9 it also sees an advert in the place of a missing scene, and something else before or after the dub
that has only the middle of the film. `gain` no longer matters for a part with both ends confirmed by the picture.

**By the picture** (since 0.36.0-dev.8). When the sound does not say enough (`not_found`, `little`, `few_places`, `scatter`, `hole`) or the
picture disagrees with it, the pictures of both files are compared from the beginning to the end (`align.sight`, `align.seen`): first the
key pictures of the good film with all of the dub – another film is recognised by that already –, then about ten pictures a second of the
good film give the delay of every part to a few milliseconds and the place of every cut to one picture. Of a film bigger than 1280 × 800
only about a quarter is read this second time: what is around the joins, and a few seconds every half a minute in between. 4:3 cut out of a
wide picture, a part that wanders over it, other bars, a logo, noise and HDR against SDR do not matter. Then the sound is measured along
the known parts (`align.along`): thousands of weak places added up show what no single one does, and where the sound is earlier or later
than its own picture. Only a dub confirmed by its sound in every stretch of the film is `verified`. `--no-picture` leaves all of it out.

**The quick start** (since 0.36.0-dev.9, only with `SolveOptions(start=True)`, so not in the command line): forty seconds of the film at up to ten places are
looked for in the dub within a minute and a half of their place, with all bands together (`trackforge_core.start`). When three places say the same, the result is
verified over the whole film like any other; when they do not, or it does not hold, the measurement goes on as without it. Most ordinary dubs are done after a
quarter of the reading. `radar=False`: the radar is not asked afterwards (the caller reads both films as a whole anyway).

**The beginning and the end** (since 0.36.0-dev.9, only with `SolveOptions(edges=True)`, so not in the command line): a place that says nothing is nothing
unusual, people talk there. But it says nothing also where the dub lies somewhere else, and the first and the last three per cent of the film are not
measured at all. So the beginning, the end and stretches of more than four minutes without a single clear place are listened to once more, in pieces of
half a minute that are looked for within a minute and a half of their place (`trackforge_core.stray`). When neighbouring pieces are clearly found somewhere
else, all by the same offset, the check does not pass: `reason` is `jump` and `limits.stray` says where: [{`from`, `to` (s of the film), `by` (s)}].

Events (`events[]`, field `code`): `start.look`, `start.found`, `start.none`, `start.rejected`, `stray.look`, `stray.found`, `prescan.start`, `prescan.candidate`, `prescan.found`, `prescan.confirmed`,
`prescan.rejected`, `prescan.none`, `prescan.same_fps`, `prescan.fallback`, `verify.result` (label `added` for
added tracks, `corrected` with the offset added, `repaired`), `added.result`, `picture.start`, `repair.start`, `repair.read`,
`repair.curve`, `repair.check`, `repair.result`, `radar.point`, `measure.error`, `radar.cut_suspect`, `radar.stable`, `radar.rescue`, `tempo.same_fps`,
`tempo.candidates`, `tempo.nonstandard`, `tempo.fallback_1to1`, `candidate`, `solve.chosen`. The desktop app writes
its log from exactly these events.

### `own` (since 0.36.0-dev.4)

`files[]`, one for every film: `path`, `error` (why it could not be read, otherwise `null`), `ref` and `lang` (the track the dubs are compared
with: the one labelled as the original, otherwise the best one of another language; `null` = there is nothing to compare them with), `tag` (what
`AUDIO_SYNC_CHECK` in the file says) and `tracks[]`:

| Field | Meaning |
|---|---|
| `track`, `lang`, `codec`, `channels`, `title` | the dub (`track` = ffprobe index) |
| `status` | `fits`; `moved` = all of it by one offset; `speed` = it drifts; `parts` = it jumps; `unknown` = nothing clear was heard |
| `sure` | `false` = a person should look at it first |
| `worst_ms` | how far from its place the dub is at most (a dub up to `--limit` counts as fitting) |
| `via` | `places` or `whole` (the film was read from the beginning to the end) |
| `map`, `message` | as in `map`; `null` when the dub fits |
| `places[]` | the clear places: s of the film, difference from the original in s, clearness |

### `pair` (since 0.36.0-dev.5)

`pairs[]`: `film`, `dub` (paths), `hits` of `of` (windows of the film that were found in the file, in the same order and at the same
distances; fewer than 4 = it was found by comparing the whole films), `tempo` and `sure` (`false` = another file is nearly as good). `errors` = files that
could not be read (path → why). A file with two episodes belongs to both films; films and files without a partner are left out. A pair only says
what belongs together – the offset is measured by `solve` or `map`.

### `quality` (since 0.36.0-dev.5)

`files[]`: `path`, `error` and `tracks[]`:

| Field | Meaning |
|---|---|
| `track`, `lang`, `codec` | the track (`track` = ffprobe index) |
| `top_khz` | how high the sound reaches: 20 and more = a disc, about 16 = MP3 and older television, under 10 = a tape |
| `layout`, `spread`, `empty[]` | what is really in the channels (`mono`, `stereo`, `3.0`, `5.1`, `7.1`), whether 5.1 was only spread out of stereo, and which channels are silent |
| `noise_db` | how far the hiss lies under the loud moments (25 = a tape, 40 = clean); `null` = there is none to be heard |
| `loud_db`, `clipped` | level of the loud moments, share of samples that are cut off |
| `grade`, `score`, `text` | `good`, `fair`, `poor`; one number for choosing between two copies of a dub; the same as a sentence in `--lang` |

### `health` (since 0.36.0-dev.7)

`files[]`: `path`, `error`, `state` (`ok`, `warn`, `bad`), `how` and:

| Field | Meaning |
|---|---|
| `problem`, `detail` | why a film is `bad`: `missing`, `incomplete` = the file was not copied or downloaded to its end, `duration`, `no_video`, `no_audio` (the header), `holes` = a piece of the film is missing, `ends_early` = the film ends more than 10 s before the header says, `unreadable` |
| `duration`, `ends` | length by the header, end of the last packet (s) |
| `short`, `size` | how many bytes are missing at the end of the file, and how many it should have |
| `thin[]` | audio tracks in which `s` seconds of sound are missing somewhere, by what mkvmerge counted; `read` says where |
| `holes[]` | places without a picture and without any sound: `a`, `b` (s) |
| `track_holes[]` | places where only one audio track is missing: `idx`, `lang`, `codec`, `a`, `b`; `end` = the track ends there although the film goes on |
| `early[]` | audio tracks that end before the closing titles do, which is usual: `idx`, `lang`, `codec`, `a` (where), `s` (seconds before the end) |
| `errors[]` | broken places: `what` (`sound`, `picture`, `file`), `codec`, `idx`, `lang`, `t` to `to` (s), `n` messages; 12 at most, `more_errors` = how many others |
| `late[]`, `pictures` | tracks that begin late (`gap fix` repairs them), covers stored as a video track |
| `texts[]` | the same as sentences in `--lang` |

`quick` (default) reads only the header and the size of the file (about a second), `read` the whole file once with the sound decoded, `decode` decodes the picture as well. Nothing is written or repaired.

### `ocr` (since 0.36.0-dev.6)

`files[]`: `path`, `error` and `tracks[]`. Of a film those tracks are read whose language has no subtitles as text; the forced captions of a
track come as a track of their own.

| Field | Meaning |
|---|---|
| `idx`, `mkv_id`, `lang`, `codec`, `title` | the track (`idx` = ffprobe index, `mkv_id` = number in mkvmerge) |
| `role` | `full`, `forced`, `sdh` (also recognised by what is written in it), `comment` |
| `status` | `read`; `empty` = no captions; `strange` = letters it does not know; `failed` (`detail` = why) |
| `captions`, `cues` | captions in the track, captions with text |
| `sure`, `doubt` | how sure it is on the whole (0 to 1), number of captions somebody should look at |
| `doubtful[]` | those captions: `start` (s), `text`, `sure` |
| `srt` | the file written with `--srt` |

It reads 22 languages in Latin letters, among them Czech, Slovak, Polish, Hungarian, German, French, Spanish and English. How the letters were
taught is in [`scripts/ocr`](../scripts/ocr/README.md).

### `dts scan`, `dts verify`, `dts merge`

DTS-HD MA and HRA carry the classic DTS core inside. HandBrake and some rippers can also write that core as a separate
track, so it is stored twice. Merging removes the separate copy; players that cannot play DTS-HD still find the core
inside it.

1. **Pairing** (the same rule as HB Cluster): same language; a 5.1 core goes with 5.1 or 7.1 DTS-HD, a stereo DTS
   (commentary) never with 5.1 / 7.1; every DTS-HD gets at most one core. With several options the neighbouring track
   and the same number of frames decide.
2. **Proof** (one full read): every frame of the separate core must be bit for bit the same as the core inside DTS-HD
   (FFmpeg bitstream filter `dca_core`), in the same order and at the same time (±3 ms: MKV keeps whole milliseconds
   and rounds every track on its own; a DTS frame lasts 10.67 ms). The core may be shorter. Only its edges may
   differ: at most 2 more frames at the very start, 6 at the very end (64 ms), and other bits in the very last frame (`last_differs`;
   since 0.35.0-dev.14) – the end of a track is often cut or padded by the program that wrote it. A core with the same sound at a constant other time is reported with its
   shift (`core_shifted`), with a shift that changes along the film by parts – e.g. a frame missing in one of the
   tracks – with the parts and their shifts (`core_segments`). Anything else, or a read error, refuses the core.
2b. **Shifted core** (`core_shifted`, `core_segments`): the only proposal is to **remove the separate core**. DTS-HD is
   never moved: it plays as before and a player without DTS-HD gets the core from inside DTS-HD, at the same time as
   DTS-HD. At most 2 frames of the core (21 ms) may be missing in DTS-HD, otherwise it is `core_differs`. The removal
   always needs a confirmation (`--accept-shifted`; the desktop app: a button at the file) – until then the file waits
   (`waiting`) and nothing is written. A warning appears when players start with the core now, because the timing you
   hear changes by the shift. The **control track** is information only: another track of the same language in the file
   (AC-3, E-AC-3, TrueHD…, not a commentary or description; 5.1 first), against which DTS-HD and the core are measured at
   16 places of 20 s (the anchors of the measurement below). Nobody knows what it was made from – an AC-3 encoded from
   the core or from DTS-HD only repeats the timing of its source –, so it decides nothing; when it plays with the core
   and not with DTS-HD, the app recommends to check the sync of the film. The places must repeat the shift known from
   the proof (±2 ms); its own constant offset (raw AC-3: +5.3 ms of the encoder) is measured and taken off where the
   core and DTS-HD agree, elsewhere up to 6 ms is tolerated.
3. **Merge** with mkvmerge, only the proven cores: in a file with several pairs where only some pass, the others stay
   (`skipped`). Everything else stays: picture, other audio, subtitles, chapters, attachments, global tags, track names
   and flags. If the core was the default track, DTS-HD gets the Default flag.
4. **Check** (one full read of the result): every kept track frame by frame the same as in the original (video after
   removing the parameter sets mkvmerge may add; into the first frame of H.265 also an SEI that is byte by byte in the header of the
   track, as HandBrake leaves it there, since 0.35.0-dev.15; audio and subtitle times may differ by rounding up to 5.5 ms, never by
   a shift of the whole track), chapters (their numbers may change only when HandBrake numbered them 1, 2, 3…), attachments, global tags, track names and flags.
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

`dts verify`: `files[]` with `path`, `pairs`, `ok`, `error`, `proof[]`, `control[]` and `proposals[]`. `proof[]`: `hd`,
`core`, `ok`, `verdict` (`ok`, `core_shifted`, `core_segments`, `core_differs`), `matched`, `mismatched`,
`core_frames`, `hd_frames`, `lead_extra`, `trail_extra`, `interior_missing`, `hd_extra`, `found_pct` (% of the core
frames whose content is anywhere in DTS-HD), `not_found` (number of the others), `shift_ms` (constant shift, core time −
DTS-HD time, positive = the separate core plays later; `null` = no shift or not the same sound), `segments` (`start`,
`end` in s of the core, `shift_ms`, `frames`) and `cover_pct`. `control[]` (for `core_shifted` / `core_segments`):
`hd`, `core`, `lang`, `track` (index or `null`), `codec`, `channels`, `finding` (`agrees_hd`, `agrees_core`,
`unclear`, `few_points`, `unreliable`, `no_track`), `bias_ms` / `bias_known` (own offset of the control track),
`hd_ms` / `core_ms` (how much later the track plays than the control track, the offset taken off), `measured`,
`agree`, `places[]`, `seconds`. `proposals[]`: `action` (`remove_core`), `hd`, `core`, `lang`, `shift_ms`,
`segments`, `not_found`, `plays_core` (players start with the core now), `track`, `finding`.

`dts merge`: `scan_totals`, `totals` (`files`, `merged`, `partial`, `waiting`, `refused`, `errors`, `saved`) and
`results[]`: `path`, `status` (`merged` – also when only some cores were removed –, `waiting` – the removal of a
shifted core waits for a confirmation, nothing written –, `nothing`, `refused`, `error`, `cancelled`), `reason`,
`detail`, `out_path`, `in_place`, `size_before`, `size_after`, `saved`, `pairs`, `proof`, `control`, `proposals`
(waiting), `applied` (carried out), `default_moved`, `skipped` (cores left in the file: `hd`, `core`, `lang`,
`reason`, `shift_ms`, `segments`), `seconds`. Reasons: `no_pairs`, `probe_failed`, `ffmpeg_without_dca_core`,
`output_exists`, `no_space`, `read_error`, `core_differs`, `needs_confirmation`, `track_map_failed`, `mux_failed`,
`read_error_output`, `check_streams`, `check_packets`, `check_meta`, `check_chapters`, `check_tags`,
`check_attachments`, `source_changed`, `tool_failed`, `os_error`. From Python: `dts.merge_file(ctx, path,
accept_shifted=…)` – `True` = every shifted core, a list = only these proposals (the new measurement must give exactly
the same).

## From Python

```python
from trackforge_core import Ctx, Tools
from trackforge_core import dts, roles, sync
from trackforge_core.measure import Track

ctx = Ctx(tools=Tools.find(ffmpeg=r"C:\ffmpeg\bin\ffmpeg.exe"), cancel=lambda: stop_requested,
          progress=lambda x: print(f"{x:.0%}"), on_event=print)
tracks, result, duration = roles.analyze_file(ctx, "movie.mkv")
good, dub = Track("good.mkv", 1, 6, "eng"), Track("dub.mkv", 1, 2, "cze")
sol = sync.solve_sync(ctx, good, dub, dur_good, dur_dub, sync.SolveOptions(mode="envelope"),
                      fps=(23.976, 25.0), added=[(Track("dub.mkv", 2, 2, "slo"), None)])
report = dts.scan(ctx, ["/movies"])
```

Cancelling raises `trackforge_core.Cancelled` and stops the running tool; a failed tool raises `ToolError`.

### Putting the film together (since 0.35.0-dev.6)

`trackforge_core.mux` makes the resulting MKV from a list of tracks in the order of the output: tracks of the good file,
tracks of the dub (moved losslessly, or stretched to another tempo and encoded to AC-3 640 kbit/s) and separate files
(external subtitles and audio). It asks nothing: whether the end is trimmed (`overhang`, `can_trim`) and whether a tempo
may change is decided by the caller. Not in the command line yet.

```python
from trackforge_core import fallback, finish, mux
job = mux.Job(good="good.mkv", dub="dub.mkv", out="film.mkv", video_ids=tracks_good["mkv_v"],
              tempo=sol.tempo, delay_ms=round(sol.delay * 1000), stretch=sol.drift >= 0.2,
              items=[mux.Item(mux.GOOD, "audio", tracks_good["audio"][0]),
                     mux.Item(mux.DUB, "audio", tracks_dub["audio"][0], mux.Flags(default=False, name="Czech")),
                     mux.Item(2, "subs", {"lang_raw": "cze"}, path="film.srt", delay_ms=0)])
sol.apply(job.items)      # own offsets and repaired tracks of the dub (since 0.35.0-dev.9; repair.repair_added makes them)
added = finish.ahead(ctx, job, finish.Finish(fallback="ac3_640"), tmp)      # new AC-3 tracks become tracks of the job (since 0.36.0-dev.9)
mux.run(ctx, job)
fallback.add_tracks(ctx, "other.mkv", [fallback.Spec(t, "ac3", "448k", 6)], "other.mkv")   # a finished film; t: from fallback.candidates
```

- The sources are only read. An output that is one of the inputs is refused (`output_is_source`).
- The result is written next to the output under a temporary name and moved into place when it is complete; after an error
  or a cancellation nothing is left behind and an older result stays.
- Encoded audio (stretched dub, fallback) starts at zero of the timeline of the MKV: a track that starts later gets
  silence, what lies before zero is cut. The new track therefore needs no delay of its own.
- Since 0.36.0-dev.9 a film is written once: `finish.ahead` encodes the new AC-3 tracks from the files the film is made of and gives them to the job, each
  right behind its source and with its delay. More of them from one file are encoded with one reading of it.
- A finished file takes its place in one step (`mux.replace_file`, since 0.35.1). The older file is never deleted beforehand; when it cannot be
  replaced (another program has it open), `mux.ReplaceError` (`code` `replace_failed`, a `MuxError` and an `OSError`) is raised after about 5 s
  and it stays as it was. `gap fix` and the changes of subtitles report it as `reason` `replace_failed`.
- Errors: `mux.MuxError` with `code` `output_is_source`, `no_output`, `stretch_failed`, `no_video`, `replace_failed`; of a separate file
  `file_gone`, `file_empty`, `file_changed` (since 0.36.0-dev.9: nothing is left out in silence); a failed tool raises
  `ToolError`. Events: `mux.stretch`, `mux.merge`, `fallback.encode`, `fallback.merge`.

### Two films into one (since 0.36.0-dev.2)

`trackforge_core.dub` does all of it: `Pair.read(ctx, good, dub)`, `measure(ctx, pair, ref, add, keep, folder, way="auto")` and
`make(ctx, pair, items, state, out, options)`. What `measure` returns is plain data (JSON), so the film can be made later or on
another day. `way`: `quick` = single places (`solve`), `whole` = the whole films (`map`), `auto` = the places first and the whole films
only when the places do not confirm the dub.

**A dub of another cut** (since 0.36.0-dev.3, `trackforge_core.compose`, `assemble`). The parts of the map are put one after another
where they belong; what the dub has on top is left out.

- **Missing scenes** get the original of the good film with the loudness of the dub (`fill="original"`), or silence. Their captions are
  taken from the full subtitles in the language of the dub as a forced track (`captions=True`).
- **Without encoding:** AC-3 and E-AC-3 up to 5.1 without Atmos at the speed of the film. Whole frames move (a frame is at most 16 ms from
  its place) and stay bit by bit as they were; the pieces of the original are encoded in the same format.
- **Encoded** as AC-3 640 kbit/s: everything else, and every dub with another speed. When the music of the dub has the pitch of the
  original, the pitch is kept; otherwise it is brought back by resampling.
- **Subtitles and chapters of the dub file** go along the map, PGS and VobSub too, without OCR.
- **The finished film is measured again** at 24 places against the original in it; a part over 60 ms off is an error and the film is not
  made. `state["tracks"]` and the log say what came from where.

### `gap scan`, `gap fix` and the start of the audio (since 0.35.0-dev.7)

A delay of the container leaves a gap: no packets before the first sound. Plex keeps only the last 5 segments while
transcoding (DASH), so with a gap of several seconds the first segment is gone before the audio begins and the transcoder
is restarted again and again. The start is the time of the **first packet**; FFprobe's `start_time` says 0 for such a track.

`mux.run` fills every gap over 0.5 s (`mux.LIMIT_MS`), `gap fix` repairs finished files:

| `method` | Tracks | What happens |
|---|---|---|
| `join` | AC-3, E-AC-3 without Atmos | silent frames of the same format in front of the untouched track, the rest under one frame is a delay; every packet is compared, otherwise `encode` |
| `encode` | FLAC, PCM (compared sample by sample), AAC; MP3 and the rest as AC-3 | encoded with silence in front |
| `keep` | DTS, DTS-HD, TrueHD, Atmos | the track stays with its gap, AC-3 640 kbit/s from zero is added unless the language has AC-3 |

`gap scan`: `totals` (`files`, `with_gap`, `with_lost`, `errors`), `files[]`: `path`, `size`, `error`, `gaps[]` (`idx`, `lang`,
`codec`, `profile`, `channels`, `title`, `first_ms`, `method`), `settled[]` (since 0.36.0: `idx` of late DTS, TrueHD and Atmos tracks
with an AC-3 of their language, nothing is left to do) and `lost[]` – AC-3 made up to 0.35.0-dev.5 from a track with a
gap: it plays `shift_ms` too early (`source` = the track it was made from, `places` = match when moved / as it is).
`gap fix`: `totals` and `results[]`: `path`, `status` (`fixed`, `nothing`, `refused`, `error`), `reason`, `detail`, `out_path`,
`in_place`, `fixed[]`, `kept[]`, `added`, `seconds`. The rest of the file is compared packet by packet before the result is
put in place.

From Python without numpy (since 0.35.0-dev.12): `gap.starts(ctx, path)` and `gap.fix_file(ctx, path, in_place=True, check_lost=False)`.
`check_lost=False` leaves out the search for AC-3 tracks that lost their delay, the only part that needs numpy; with the default
`True` and no numpy the file stays as it is (`status` `error`, `reason` `needs_numpy`). `extra_name="…"` (since 0.35.0-dev.14) names an added
AC-3 track; otherwise it is `Compatibility DD` with its real bit rate (640 kb/s, stereo and mono 256). FFmpeg, FFprobe and mkvmerge are enough.

Since 0.35.0-dev.8 the film is read once for the check and for all `join` tracks, once by mkvmerge and the result once
(`encode` and an added AC-3 read it again). While it is being written the result is called `_gap_tmp_….part`. Events: `gap.start`, `gap.read`, `gap.fill`,
`gap.merge`, `gap.check`, `gap.done`; `gap.join_failed` and `gap.copy_failed` are warnings.

### Subtitles (since 0.35.0-dev.10)

`trackforge_core.subs` finds out what the subtitle tracks are and takes forced captions out of PGS and VobSub
(`filter_forced`), without Java. `trackforge_core.subs_fix` changes a finished film; every function returns a `Result`
(`status` `nothing`, `unchanged`, `changed` or `failed`, `reason`, `removed`, `added`) and is not in the command line:

| Function | What |
|---|---|
| `ass_to_srt` | ASS / SSA → clean SRT in the same place of the film; an ASS whose SRT the film has already is only removed |
| `dedup` | removes tracks of one language with the same words (text), or the same number and size of packets (pictures) |
| `drop_empty` | removes tracks without words or packets |
| `add_forced` | adds a forced track taken out of the Czech PGS, unless the film has one |

The film is replaced only by a new file with exactly the tracks it should have (`check_streams`). A track that cannot be read stays.
Events: `subs.duplicate`, `subs.unreadable`, `subs.empty`, `subs.full`, `subs.ass_found`, `subs.ass_failed`, `subs.ass_empty`,
`subs.ass_known`, `subs.ass_converted`, `subs.forced_found`, `subs.forced_try`, `subs.forced_unread`, `subs.forced_reader`,
`subs.forced_count`, `subs.forced_none`.

### Separate subtitles fitted to a film (since 0.36.0-dev.3)

`trackforge_core.captions.fit_files(ctx, film, duration, tracks, files)` finds out how subtitles made for another version belong into
the film: a delay (up to 10 minutes), another speed, scenes that are missing or added. SRT, ASS, WebVTT, MicroDVD, MPL2, TMPlayer, PGS and
VobSub. The captions are compared

1. with the **subtitles in the film**, in any language. Only their times are needed and they are in the index of the file, so a film of
   80 GB takes a moment;
2. otherwise with the **voices in the sound** (the whole track is read once).

The result is `verified` only when the captions fit clearly better than the same ones in the opposite order, and when nearly every group of
them agrees with its place. `captions.quality` then says how good they are: captions that are too short to be read, places without a
translation, adverts; of several files in one language the best one is used. `captions.by_hand` puts them in place by captions a person
pointed at, `captions.write` makes the copy that goes into the film. The files themselves are never changed.

### Cleaning, conventions and tags (since 0.35.0-dev.6)

`trackforge_core.clean` works on one finished file and changes it in place; a remux (removing or reordering tracks) is
written next to it and moved into place when complete. Nothing is re-encoded. Not in the command line yet. With `out=` the file stays as it is and the
result goes there, but only when there is something to do (since 0.36.0-dev.9, the same for the functions of `subs_fix` and `ocr.add`).

**A film with another name on the disk** (a hard link, typically a torrent that is still being seeded) is one file: a change of its header would go into both names.
Since 0.36.0-dev.9 such a film gets a copy of its own before its header is changed (`mux.own_file`), and the other name keeps what it had.

| Function | What it does | Returns |
|---|---|---|
| `clean(ctx, path, title, tags, attachments, default_flags, global_tags)` | title, tags (see [MKV tags](tags.md)), attachments (fonts stay with ASS subtitles), cover pictures stored as video, Default flags | `Cleaned`; `error` = mkvpropedit failed, the header is as it was |
| `apply_style(ctx, path, Style(order, names, clear_title, clear_default))` | order of the audio by language and bit rate, names of tracks (`keep`, `drop`, `distinct`), Default flags | `Styled` |
| `check(ctx, path, expected_duration, expect_audio)` | can it be a finished film (headers only) | `Checked`: `ok`, `problem` = `missing`, `duration`, `no_video`, `no_audio` |
| `drop_tracks(ctx, path, video, audio, subs, out)` | removes tracks (mkvmerge IDs), into `out` or in place | path, `None` = nothing to remove |

**All repairs of one film** are done by `finish.run(ctx, path, Finish(…))` on an unfinished copy, or by `upkeep.run(ctx, film, copy, Finish(…), dropped)` for a
finished film – the first step that changes something makes the copy straight from the film (`finish.run(…, source=film)`; when there is nothing to do, nothing is
written), and it is compared with the film packet by packet before it is given back. What is to be done are the fields of `Finish`: `ac3` =
fallback tracks with all their choices (`codec`, `rate`, `rate2` for stereo, `channels` at most, `name`, `tracks` = chosen ones, or `None` = languages without
AC-3), `mark` = labels of audio tracks put right (`comment`, `ad`, `main`), `forced` = languages to take forced captions out of (`["*"]` = all), `text`, `ass`,
`empty`, `dedup`, `clean` with `clear_title`, `clean_tags`, `clean_attachments`, `clear_default`, and `style`.

`trackforge_core.tags`: `read`, `write_global`, `result_tags(source_tags, audio, subs, filtered)` – the global tags of a
result from those of the good source and the new sync status (`Origin(changed, status)`). Tags that cannot be read are
`None` and are then left alone.

## Measuring (since 0.35.0-dev.3)

**Exact reading.** Every measured piece is read on the timeline of the container, as `mkvmerge --sync` sees it:
FFmpeg seeks a few seconds earlier and the rest is cut off after decoding (its seek alone can land tens of ms off,
in an MKV without video even ~200 ms), the start of the file is taken into account (a track with CodecDelay moves it
by −5.333 ms) and a track that starts later gets silence in front (the first packet decides, not `start_time`). The
starts are read from ffprobe's JSON (its text output differs between FFmpeg versions); when it gives no packet,
ffmpeg copies the first packet with its original timestamp.

**Anchors.** The verification measures many short windows (20 s, one per 40 s of the film, 24 to 60) and only places
with a clear match count: PSR (peak minus median over the standard deviation of the correlation outside ±0.3 s) of 8
and more; noise is 3–5. Each place compares several signals at 200 values per second and the clearest one wins:

| Signal | What | When |
|---|---|---|
| `no_center` | all channels except the centre (dialogue) | 5.1 / 7.1 in both files |
| `side` | L − R | stereo with stereo content in both files |
| `full` | all channels | the same language, or nothing else is there |
| `noise` | energy 1.5–3.9 kHz × spectral flatness: laughter, applause | always |

Since 0.36.0-dev.3 there is one more signal, `bands`: onsets of the energy in 24 bands between 90 and 3800 Hz, each of them made even in
time and against the others. Music and effects stay visible in the bands the speech does not cover, so a worn mono recording from television
gives clear places too.

When the waveforms of the winning signal agree (the same recording, r ≥ 0.4, one clear peak), the place is refined
to a fraction of a millisecond (`…+wave`). When short windows find too few clear places (a mono sitcom with music only
at the start and the end), the same places are measured again with 60 s windows and the clearer result counts.

| Rule | Passes when |
|---|---|
| `anchors` (the reference pair) | at least 5 different clear places and more than the common music of two episodes can fill (see below), 75 % of them within ±40 ms of their median, in every third of the film, median within 0.5 s, no jump above 120 ms (from 45 ms it is reported), no drift above 40 ms along the film (a wrong tempo); the median refines the delay |
| `anchors_added` (an added track) | the same with at least 3 places in 2 thirds and the median within 80 ms (the sync is already known) |
| `legacy` | 8 windows of 40 s, 80 / 120 ms, at least 75 % of the measured points (as up to 0.35.0-dev.2) |

**A jump or a drift?** (since 0.36.0-dev.9) The places are explained by one step, by a stretch in the middle of the film that lies somewhere else, or by a
straight line, and what explains them best is said: a small step is no longer taken for a wrong tempo. With `AUTO` (`trackforge_core.dub`) a verified dub
whose offset changes by 60 ms or more anywhere is measured as a whole, so that the small step is put in order as well.

**Another episode of the same series** has the same theme, the same jingles and the same music at the end, often at the same time. Since
0.36.0-dev.4 such places are not enough for the reference pair: windows that hear the same moment count once, and there have to be more of
them than fit into 5 minutes (at most a quarter of the film). That is 9 of 36 in an episode of 24 minutes and 5 of 60 in a long film. When
the films are measured with `AUTO` (`trackforge_core.dub`), an episode where less than half of the places fit is compared as a whole.

**Decision.** The same frame rate of both videos means no conversion: phase 0 is skipped and only 1:1 is tried. When
no tempo candidate passes, 1:1 stays the suggestion – never another tempo. A frame rate conversion found by phase 0
but not confirmed stays the suggestion when the radar does not verify anything either. Every track added from the
dub file is checked after the reference pair passed; when one does not fit, the result is `unverified`.

### An added dub (since 0.35.0-dev.9)

A direct measurement of the added track against the good film always decides when it says anything clear. Only then come the
other ways:

1. **Another mix of the original.** When the good film has another mix, the added dub has hardly anything in common with it. The
   dub is then measured against the reference track of its own file (rule `anchors_own`: at least 6 clear places in all thirds of
   the film). The two files already fit together, so dub → original of its file → good film. A dub that drifts or jumps there
   does not pass, and neither does one where the few clear places against the good film agree on another offset.
2. **The same offset in the whole film.** When the clear places agree in all thirds of the film, the offset belongs to the delay of
   this one track (`extra`). The track is measured again with it. Subtitles and other tracks keep the common delay.
3. **The picture as the referee.** When the reference tracks of the two files do not agree, the pictures are compared at 8 places of
   6 s (8 more when it is not enough): black bars cut off, 32×18 grey pictures with equal brightness and contrast. At least 4
   clear places in both halves of the film must agree within a frame. The picture only says how the files fit together; the
   dub is always measured by sound too, and also a small offset it has against the good film (from 15 ms) is added then. The
   original in the file of the dub leads to the good film only when it is where the picture says: at least 3 clear places, 60 %
   of them within 150 ms (since 0.36.0-dev.9). A file whose sound is 0.3 s beside its own picture proves nothing.

**Repair without encoding.** A dub that drifts or jumps can be repaired when it is AC-3 or E-AC-3 without Atmos and its tempo does not
change. Both tracks are decoded once from the beginning to the end and the offset is measured in pieces of 16 s every 4 s. Whole frames
(32 ms) are then left out, or silent ones put in, in quiet places; a jump is changed where it happens. All other frames stay as
they were. The place of a jump is looked for by the sound waves without the centre channel. Where nothing but speech is heard and
more than 4 s of it may be on the wrong side, the stretch is in `unsure` and the result is not verified. The finished track is measured over the whole film again: at least 90 % of the places within 40 ms, otherwise it is
not used. A jump over 1 s is another cut: since 0.36.0-dev.3 the whole films are then compared.

### Whole films (since 0.36.0-dev.3)

`trackforge_core.align` listens to both tracks once from the beginning to the end and keeps 200 values per second of every band, so a film
of two hours takes about 1 GB of memory and a few minutes.

1. **Speed.** Windows of 41 s are looked for in the whole dub at the usual speeds, and at every speed between 0.90 and 1.11 when none of
   them fits.
2. **Parts.** The offsets that came up are put in order over the whole film: a change of the offset costs something, so a single chance
   match makes no part. Where the music and the effects say nothing (a scene with nothing but dialogue), it helps that both languages speak
   at the same time. Stretches that are still unclear are looked at again closely, so a scene of a few seconds is found too.
3. **Milliseconds.** The offset is measured every 4 s along every part; steps of 15 ms and more become parts of their own, a straight
   line corrects the speed.
4. **Cuts.** The place between two parts is found by sound, then by the picture of both films (frame exact), and moved into silence where
   there is some. When neither says enough, the place is in `unsure` and a person has to hear it.

Another film, or another episode of the same series, shares the music and the laughter at most: it is refused when less than 40 % of the film was
found and the voices do not agree either.
