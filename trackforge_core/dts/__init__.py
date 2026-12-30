"""DTS core as a separate track next to DTS-HD: analysis, proof and lossless removal ("merge").

DTS-HD MA / HRA carries the DTS core inside (core + extension, backward compatible). HandBrake and MakeMKV can
also write the core as a track of its own, so the core is in the file twice. Merging = removing that copy:
  1. analysis   – headers only (fast, in parallel): pairs, sizes, savings (exactly from mkvmerge statistics,
                  otherwise estimated from the core bit rate), agreement of frame counts;
  2. proof      – one full read: every frame of the separate core must be bit-identical to the core inside DTS-HD
                  (FFmpeg bitstream filter dca_core), in the same order and time (±3 ms – MKV keeps whole ms and
                  rounds every track on its own); the separate core may be shorter; only the edges may differ:
                  at most `edge_max` more frames at the very start, 6 at the very end, other bits in the very last one. A core with the same content at a constant other time
                  is reported with its shift (core_shifted), with a shift that changes along the film by parts
                  (core_segments – e.g. a missing frame), a different track as core_differs;
  2b. confirm   – core_shifted / core_segments: the separate core is removed only after a confirmation; DTS-HD is never
                  moved. Another track of the same language (the control track) is measured as information only;
  3. merge      – mkvmerge without the proven core track(s) – with several pairs only those that passed –, everything
                  else unchanged; Default moves to DTS-HD when the core was the default track;
  4. check      – the new file is read in full: every kept stream frame by frame equal to the original (video after
                  removing parameter sets mkvmerge may insert), chapters, attachments, global tags, names, flags;
  5. place      – a new file next to the original, or (in_place) the original is replaced only after a passed check.
Pairing is the rule of HB Cluster (find_redundant_dts_core_indices): same language, 5.1 core to 5.1 and 7.1
DTS-HD, a stereo DTS (commentary) never to 5.1 / 7.1, every DTS-HD at most one core.

Modules: model (data, limits), scan (analysis), proof, control (control track, confirmation), merge (merge + check),
report.
"""
from .model import (BENIGN_STDERR, CHECK_TOL_OTHER, CHECK_TOL_VIDEO, CORE_PROFILES, EDGE_MAX, END_MAX, IGNORED_FORMAT_TAGS, MEDIA_EXT,
                    PTS_TOL, SHIFT_MIN_SHARE, VIDEO_NORMALIZE, DtsError, DtsPair, DtsTrack, FileScan, MergeResult)
from .scan import channels_compatible, dts_kind, find_pairs, list_media, scan, scan_file, summarize
from .proof import compare_core, ffmpeg_has_bsf, find_shift, hash_streams, prove, shift_segments, verdict
from .control import SHIFTED, accepted, assess, choose_control, expected_at, find, measure_places, plays_first, proposal_of
from .merge import _same_packets, merge, merge_file, output_path
from .report import fmt_bytes, write_report

__all__ = ["BENIGN_STDERR", "CHECK_TOL_OTHER", "CHECK_TOL_VIDEO", "CORE_PROFILES", "EDGE_MAX", "END_MAX", "IGNORED_FORMAT_TAGS",
           "MEDIA_EXT", "PTS_TOL", "SHIFT_MIN_SHARE", "VIDEO_NORMALIZE", "DtsError", "DtsPair", "DtsTrack",
           "FileScan", "MergeResult", "channels_compatible", "dts_kind", "find_pairs", "list_media", "scan",
           "scan_file", "summarize", "compare_core", "ffmpeg_has_bsf", "find_shift", "hash_streams", "prove",
           "shift_segments", "verdict", "SHIFTED", "accepted", "assess", "choose_control", "expected_at", "find",
           "measure_places", "plays_first", "proposal_of", "_same_packets", "merge", "merge_file", "output_path", "fmt_bytes", "write_report"]
