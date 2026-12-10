"""DTS cores – data and limits shared by analysis, proof, merge and report."""
from dataclasses import asdict, dataclass, field

CORE_PROFILES = ("DTS", "DTS-ES", "DTS 96/24")
EDGE_MAX = 2                 # extra core frames tolerated at the very start / end (2 × 10.7 ms)
PTS_TOL = 0.003              # proof inside one file: MKV keeps whole ms and rounds every track on its own (seen up to
                             # 2 ms in real files); a DTS frame lasts 10.67 ms, so 3 ms never reaches the neighbour frame
SHIFT_MIN_SHARE = 0.9        # a constant shift: at least 90 % of the unique core frames at the same offset (±1.5 ms)
CHECK_TOL_VIDEO = 0.0015     # check of the result: video keeps its timestamps
CHECK_TOL_OTHER = 0.0055     # audio / subtitles: mkvmerge re-times frames to whole ms (observed up to 2 ms)
MEDIA_EXT = (".mkv",)

# Parameter sets / access unit delimiters that mkvmerge may add or move (8.5 point 10). SEI stays compared.
VIDEO_NORMALIZE = {
    "hevc": "filter_units=remove_types=32|33|34|35",
    "h264": "filter_units=remove_types=7|8|9",
    "av1": "filter_units=remove_types=1|2",
}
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
    status: str = "pending"          # merged (also when only some pairs passed, see skipped) | nothing | refused | error | cancelled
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
    seconds: float = 0.0

    def to_dict(self):
        return asdict(self)
