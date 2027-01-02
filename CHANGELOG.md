# Changelog
All notable changes to TrackForge are documented in this file. The format is based on Keep a Changelog and the
project uses Semantic Versioning.

## [0.36.0] - Unreleased

### Added
- **Web application in Docker** (English and Czech, amd64 and arm64), see [docs/web.md](docs/web.md).
- **Dubbing on the web:** a film or a whole series gets audio and subtitles from another copy. It is measured by itself, with a graph of the measured places, samples to listen to anywhere in the film and a setting by hand frame by frame; the finished films are made in a queue. Measuring an ordinary dub reads only a small part of both files, and the finished film is written once. A beginning or an end that was cut in another way is not overlooked.
- **Dub of another cut (alpha):** when single places do not confirm the dub, both films are compared from the beginning to the end and every scene is looked for. The dub is put together from its parts, without encoding where possible; missing scenes get the original sound with forced captions, and the finished film is measured again. Worn recordings from television and unusual speeds are recognised too.
- **Dub with nothing in common but the picture (alpha):** when music and effects of the two files differ completely, the pictures are compared from the beginning to the end, also when one of them is cut to 4:3, goes after what happens, or comes from a noisy recording. The sound is then found along the picture, because in recordings it may be earlier or later.
- **Separate subtitles fitted to the film (alpha):** subtitles made for another version are moved into place by themselves – by the subtitles in the film, or by the voices –, of several files the best one is used and adverts are left out. What could not be confirmed is set by hand with the film playing.
- **Tools on the web:** every job of the desktop window has a card of its own – subtitles, forced captions, the clean-up, order and names, commentaries, fallback AC-3, DTS cores, the start of the audio. You choose one film, a folder or the whole library, set what is to be done, see what would change, and send it to the queue as a new file or over the original.
- **Check of files:** is a film whole? A quick check finds films that were not copied or downloaded to their end, in about a second each. Reading a film from the beginning to the end finds missing pieces, files that end too early and broken sound, and says in which minute; decoding of the picture can be added. Also as `python -m trackforge_core health`.
- **Library on the web:** one check finds a late start of the audio, a spare DTS core, a missing AC-3 fallback, commentary and audio description, subtitles to be put in order and junk in the file; all repairs of a film are one job. The result is a new file, or it replaces the film when you say so.
- **Dubs of finished films (alpha):** the library can also be measured for dubs that are not in their place – each is compared with the original in the same file. A dub that is shifted, drifts or jumps is mended, AC-3 and E-AC-3 without encoding; an uncertain result waits for your ears.
- **Dubs are looked for (alpha):** films of the library without a dub are compared with the files in the folders you choose, by name, year, episode and length, and where the names differ, by sound. Episodes whose names say nothing find their files by sound as well, and of two files with a dub the better sounding one is marked.
- **Picture subtitles read as text (alpha):** subtitles of Blu-rays and DVDs are pictures that many players cannot show and Plex converts the whole film for. TrackForge reads them by itself – 22 languages in Latin letters, without Java and without the internet –, adds them to the film as text next to the pictures, and shows you the captions it is not sure of with their picture, to be put right.
- **Programs and AI agents (alpha):** with a key made in Settings another program can look at films and jobs, add and measure dubs, have films made and repairs done – by HTTP, or as an MCP server with a ready extension for the Claude app. A key has one of three levels, only the highest may replace a film, and what could not be verified still waits for a person. See [docs/agent.md](docs/agent.md).
- **Pages without a password open only under their own names:** by IP address or a name from your network; a domain has to be allowed once. A foreign website can no longer pretend to be TrackForge in your browser.
- **Queue and look as in HB Cluster:** films can be dragged, or sent *Right now* (what is running waits and goes on afterwards), *Next* and *Last*; five color themes – dark, light, OLED black, graphite and high contrast, also different in every browser.
- **The container updates itself** when it may use Docker: a newer version is downloaded, tried out and exchanged when nothing is running; one that does not answer is replaced by the previous one. It can be switched off.
- **New application for Windows:** the same pages directly in Windows, installed by one line. It finds or installs Python, downloads its libraries and tools, keeps running next to the clock and updates itself; a version that does not start is replaced by the previous one. Any single film on the computer can be worked on right away, without adding its folder, also from the menu of Explorer. See [docs/windows.md](docs/windows.md).

### Fixed
- **A torrent that is still being seeded stays as it was.** When a film has another name on the disk (a hard link), the clean-up of its header and its conventions changed the file under both names. Such a film now gets a copy of its own first.
- **Another episode of the same series is no longer confirmed by mistake.** In short episodes the same theme, jingles and end music at the same time were enough for the check; now far more places have to fit, in every part of the film.
- **A dub that plays beside its picture is no longer confirmed by the original in its own file.** When the sound of the two films could not be compared, the picture decided how they fit together, and a dub that fitted the original next to it passed – also when both of them were 0.3 s off. The original now has to be where the picture says.
- **Recordings (`.ts`, `.m2ts`, `.mpg`) as the file with the dub.** Their clock does not begin at zero and their tracks come in another order, so the dub ended up half a second off, or was refused. The web application works with a lossless MKV copy of the recording (also of an MP4 that was cut without encoding); the desktop window asks for one.
- **Chapters taken from the file with the dub are moved with it.** They kept their own times, so with a dub at another speed (PAL) they were minutes off at the end of the film.
- DTS-HD and Atmos tracks that begin more than 5 seconds into the film are recognised, so their spare DTS core is found too.
- Removing the fonts of ASS subtitles keeps the cover, an added AC-3 track leaves the default flag of the picture alone, languages written like `cs-CZ` are understood, and a film whose name begins with `@` can be processed.

## [0.35.1] - 2026-12-31

### Fixed
- **An overwritten film cannot be lost any more.** When a repair was allowed to overwrite the film and the finished file could not take its place, typically on Windows with the film open in another program, the original was deleted before the new file was there; when moving failed as well, both were gone. This concerned the start of the audio, the clean-up, fallback tracks and subtitles, not DTS cores. The original is now replaced in one step or stays as it was: the program tries for a few seconds and then says that another program probably has the film open.

## [0.35.0] - 2026-12-31

The first release. TrackForge grew out of MKV Master Suite, a private tool for adding Czech dubs to movies; the version numbers continue from its version 35. The window is in Czech only for now, the command line speaks English and Czech.

### Added
- **Sync of a dub:** takes audio and subtitles from another copy of the same movie, finds the delay and the difference in tempo (PAL 25 fps against 23.976 / 24 fps) and adds the tracks to the good film without touching its picture and its own tracks. Works for single films, for whole seasons in a batch, and by hand for difficult cases.
- **Checks its own result:** the finished sync is measured at many short places of the whole film, by music and effects, not by dialogue. A result that cannot be confirmed is refused, and the log says whether the dub drifts, jumps, or only cannot be measured.
- **Good film with another mix of the original:** the dub is then checked against the original in its own file; when the sound of the two files does not agree at all, the pictures are compared, also with other black bars or HDR against SDR.
- **Repair of a badly timed dub without encoding:** a constant offset is added; an AC-3 or E-AC-3 dub that drifts or jumps gets whole frames left out or silent ones put in, in quiet places, and is measured again. When the exact place of a jump cannot be found, the log says which part to listen to and the result is not marked as verified. Another cut of the film (a jump over 1 s) is refused.
- **Safe for Plex:** a dub delayed by more than 0.5 s gets silence in front instead of an empty start, which sends Plex transcoding into an endless restart. A new tab finds and repairs finished films with this problem.
- **Preview of the result:** order, names and flags of the tracks before the mux; tracks can be left out, external subtitles and audio added, and a film can be put in order without a second copy.
- **Commentary and audio description** are recognised by comparing their sound with the main track, not only by name, and can be removed or get the right flags.
- **Subtitles:** forced, SDH and commentary tracks are recognised by their content; forced captions are taken out of Blu-ray (PGS) and DVD subtitles without Java; ASS becomes clean SRT; duplicate and empty tracks are removed.
- **Duplicate DTS cores:** finds films with the DTS core stored a second time next to DTS-HD, shows how much space it takes and removes the copy only after a bit-exact proof.
- **Clean-up of finished films:** junk names, covers and attachments, own conventions for order, names and Default flags, AC3 / E-AC3 fallback tracks for DTS, TrueHD and FLAC, and a check of the finished file.
- **MKV tags:** encoding details (`ENCODING_*`, as HB Cluster writes them) and the statistics of the tracks stay; TrackForge adds how and when the sync was verified (`AUDIO_SYNC_*`, `SUB_SYNC_*`), see [docs/tags.md](docs/tags.md).
- **Own tools:** the app downloads one exact, tested set of FFmpeg and MKVToolNix for every version, so the results are the same everywhere. It can be switched off and your own tools used instead.
- **Command line and Python package:** `python -m trackforge_core` with JSON output for everything that measures and analyses, for repairs of the start of the audio and for DTS cores, see [docs/core.md](docs/core.md).
- **Library check:** `tools/check_dub_sync.py` measures the sync of finished films without changing them, `tools/fix_dub_sync.py` corrects them into a copy.

### Fixed (compared to MKV Master Suite v35)
- The source films are never changed or overwritten, a failed or cancelled job leaves no unfinished files behind, and *Storno* (cancel) waits until a header of a film is written, so it cannot damage it.
- 25 → 24 and 25 → 23.976 fps are no longer confused, and a missing scene is recognised instead of being stretched or ignored.
- An error of FFmpeg is no longer taken as success or as an empty track, and a result without video or sound is noticed.
- Removing subtitles no longer turns a cover image into a video track; existing ones are cleaned up.
- The clean-up no longer deletes all tags and statistics, so MediaInfo keeps showing the bitrate.
- Fallback AC3 tracks play in sync with their source, are made also for DTS-HD MA with statistics, and are not skipped because of a commentary in AC3.
- Commentary and audio description are never used as the reference track for the sync, and their flags are read correctly.
