"""DTS cores – data and limits shared by analysis, proof, merge and report."""
from dataclasses import asdict, dataclass, field

CORE_PROFILES = ("DTS", "DTS-ES", "DTS 96/24")
EDGE_MAX = 2                 # extra core frames tolerated at the very start (2 × 10.7 ms)
END_MAX = 6                  # … and at the very end (64 ms): the program that wrote the file ended the two tracks each on its own
PTS_TOL = 0.0035             # proof inside one file, 3 ms: MKV keeps whole ms and rounds every track on its own (seen up
                             # to 2 ms with FFmpeg 6.1, 3 ms with 9.1); a DTS frame lasts 10.67 ms, so 3 ms never reaches
                             # the neighbour frame. The half ms is for floats: 5.003 − 5.000 is more than 0.003
SHIFT_MIN_SHARE = 0.9        # a constant shift: at least 90 % of the unique core frames at the same offset (±1.5 ms)
SEG_TOL = 0.0025             # shift by segments: frames of one segment differ only by the rounding of MKV (≤ 2 ms)
SEG_MIN_FRAMES = 20          # a segment has at least 20 unique frames (0.2 s); shorter runs are noise of silence
SEG_MIN_COVER = 0.95         # the segments must explain 95 % of the unique core frames (else it is another track)
SHIFT_MAX_LOST = 2           # a shifted core: at most 2 of its frames (21 ms) may be missing in DTS-HD (else it differs)
CHECK_TOL_VIDEO = 0.0015     # check of the result: video keeps its timestamps
CHECK_TOL_OTHER = 0.0055     # audio / subtitles: mkvmerge re-times frames to whole ms (observed up to 2 ms)
MEDIA_EXT = (".mkv",)

# Parameter sets / access unit delimiters that mkvmerge may add or move (8.5 point 10). SEI stays compared.
VIDEO_NORMALIZE = {
    "hevc": "filter_units=remove_types=32|33|34|35",
    "h264": "filter_units=remove_types=7|8|9",
    "av1": "filter_units=remove_types=1|2",
}

# The control track: another track of the same language measured against both tracks of a pair (information only)
CONTROL_POINTS = 16          # places over the film (span 3–97 %)
CONTROL_WINDOW = 20.0        # seconds of one place
CONTROL_TOL = 0.002          # a place agrees: the measured shift between the core and DTS-HD = the proof's (±2 ms)
CONTROL_MIN_POINTS = 5       # places where both tracks are clear and agree with the proof
CONTROL_MIN_SHARE = 0.75     # … and they are 75 % of the places measured on both tracks
CONTROL_BIAS_MAX = 0.006     # own constant offset of a control track when it cannot be measured (AC-3 encoder: 5.3 ms)
CONTROL_GAP = 0.004          # the other track must be at least 4 ms further from the control track than the agreeing one

BENIGN_STDERR = ("non monotonically increasing dts", "Non-monotonous DTS", "non monotonically increasing pts")
IGNORED_FORMAT_TAGS = {"encoder", "creation_time", "duration", "_statistics_writing_app", "_statistics_writing_date_utc"}


class DtsError(Exception):
    """Merge of one file refused or failed; .code is the reason code, .detail more information."""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass
class DtsTrack:
    idx: int
    lang: str
    channels: int
    profile: str
    bit_rate: int = 0
    frames: int = None
    bytes: int = None
    default: bool = False
    title: str = ""


@dataclass
class DtsPair:
    hd: DtsTrack
    core: DtsTrack
    saving: int = 0
    saving_estimated: bool = False
    frames_equal: bool = None        # None = unknown (no mkvmerge statistics)
    frames_diff: int = None          # core frames − DTS-HD frames


@dataclass
class FileScan:
    path: str
    size: int = 0
    duration: float = 0.0
    pairs: list = field(default_factory=list)
    truehd_ac3: list = field(default_factory=list)   # info only: [(truehd idx, ac3 idx, ac3 bytes, estimated)]
    error: str = None

    @property
    def saving(self):
        return sum(p.saving for p in self.pairs)

    def to_dict(self):
        d = asdict(self)
        d["saving"] = self.saving
        return d


@dataclass
class MergeResult:
    path: str
    status: str = "new"              # merged (also when only some pairs passed, see skipped) | waiting (the removal of a
                                     # shifted core needs a confirmation) | nothing | refused | error | cancelled
    reason: str = None               # code
    detail: str = ""
    out_path: str = None
    in_place: bool = False
    size_before: int = 0
    size_after: int = 0
    saved: int = 0
    pairs: list = field(default_factory=list)
    proof: list = field(default_factory=list)
    default_moved: list = field(default_factory=list)
    skipped: list = field(default_factory=list)      # pairs left as they were: {hd, core, lang, reason, shift_ms}
    control: list = field(default_factory=list)      # measurement against the control track per pair with a shifted core
    proposals: list = field(default_factory=list)    # removals of a shifted core waiting for a confirmation (not applied)
    applied: list = field(default_factory=list)      # confirmed removals carried out
    seconds: float = 0.0

    def to_dict(self):
        return asdict(self)
