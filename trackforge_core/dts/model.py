"""DTS cores – data and limits shared by analysis, proof, merge and report."""
from dataclasses import asdict, dataclass, field

CORE_PROFILES = ("DTS", "DTS-ES", "DTS 96/24")
EDGE_MAX = 2                 # extra core frames tolerated at the very start / end (2 × 10.7 ms)
PTS_TOL = 0.003              # proof inside one file: MKV keeps whole ms and rounds every track on its own (seen up to
                             # 2 ms in real files); a DTS frame lasts 10.67 ms, so 3 ms never reaches the neighbour frame
SHIFT_MIN_SHARE = 0.9        # a constant shift: at least 90 % of the unique core frames at the same offset (±1.5 ms)
SEG_TOL = 0.0025             # shift by segments: frames of one segment differ only by the rounding of MKV (≤ 2 ms)
SEG_MIN_FRAMES = 20          # a segment has at least 20 unique frames (0.2 s); shorter runs are noise of silence
SEG_MIN_COVER = 0.95         # the segments must explain 95 % of the unique core frames (else it is another track)
CHECK_TOL_VIDEO = 0.0015     # check of the result: video keeps its timestamps
CHECK_TOL_OTHER = 0.0055     # audio / subtitles: mkvmerge re-times frames to whole ms (observed up to 2 ms)
MEDIA_EXT = (".mkv",)

# Parameter sets / access unit delimiters that mkvmerge may add or move (8.5 point 10). SEI stays compared.
VIDEO_NORMALIZE = {
    "hevc": "filter_units=remove_types=32|33|34|35",
    "h264": "filter_units=remove_types=7|8|9",
    "av1": "filter_units=remove_types=1|2",
}

# The witness (0.35.0-dev.3, CLAUDE.md 8.6): another track of the same language measured against both tracks of a pair
WITNESS_POINTS = 16          # places over the film (span 3–97 %)
WITNESS_WINDOW = 20.0        # seconds of one place
WITNESS_TOL = 0.002          # a place agrees: the measured shift between the core and DTS-HD = the proof's (±2 ms)
WITNESS_MIN_POINTS = 5       # places where both tracks are clear and agree with the proof
WITNESS_MIN_SHARE = 0.75     # … and they are 75 % of the places measured on both tracks
WITNESS_BIAS_MAX = 0.006     # own constant offset of a witness when it cannot be measured (AC-3 encoder: 5.3 ms)
WITNESS_GAP = 0.004          # the other track must be at least 4 ms further from the witness than the agreeing one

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
    status: str = "new"              # merged (also when only some pairs passed, see skipped) | waiting (a proposal of the
                                     # witness needs a confirmation) | nothing | refused | error | cancelled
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
    witness: list = field(default_factory=list)      # measurement against the witness per pair that did not pass the proof
    proposals: list = field(default_factory=list)    # proposals of the witness waiting for a confirmation (not applied)
    applied: list = field(default_factory=list)      # confirmed proposals carried out: {hd, core, action, sync_ms}
    seconds: float = 0.0

    def to_dict(self):
        return asdict(self)
