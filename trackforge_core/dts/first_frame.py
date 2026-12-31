"""The first picture of an H.265 track after mkvmerge (0.35.0-dev.15, HB-007).

HandBrake (x265) keeps the parameter sets and an SEI with the settings of the encoder only in the header of the track. mkvmerge
copies them into the first frame as well, so that frame gets other bytes although the picture is the same. The comparison of
packets leaves out parameter sets everywhere, never an SEI (HDR10+ is there). So the first frame alone is looked at once more:
what was put into it must be byte by byte in the header of the original track."""
import json

from ..context import ToolError

PARAMETER_SETS = (32, 33, 34, 35)          # VPS, SPS, PPS, access unit delimiter – as VIDEO_NORMALIZE["hevc"]


def header_units(extradata):
    """(NAL units in the header of a track (hvcC), bytes of a length in its frames)."""
    if len(extradata) < 23 or extradata[0] != 1:
        raise ValueError("no hvcC")
    units, at = [], 23
    for _ in range(extradata[22]):
        n = int.from_bytes(extradata[at + 1:at + 3], "big")
        at += 3
        for _ in range(n):
            size = int.from_bytes(extradata[at:at + 2], "big")
            units.append(bytes(extradata[at + 2:at + 2 + size]))
            at += 2 + size
    if at > len(extradata):
        raise ValueError("hvcC is cut")
    return units, (extradata[21] & 3) + 1


def frame_units(data, length):
    """NAL units of one frame as it is in MKV (a length before each)."""
    units, at = [], 0
    while at < len(data):
        size = int.from_bytes(data[at:at + length], "big")
        if size < 2 or at + length + size > len(data):
            raise ValueError("frame is cut")
        units.append(bytes(data[at + length:at + length + size]))
        at += length + size
    return units


def only_header_added(old, new, header):
    """Is the new frame the old one, in the same order, with nothing but units of the header put in? Lists of NAL units."""
    old, new = ([u for u in x if u[0] >> 1 & 63 not in PARAMETER_SETS] for x in (old, new))
    header, k = set(header), 0
    for u in new:
        if k < len(old) and u == old[k]:
            k += 1
        elif u not in header:
            return False
    return bool(old) and k == len(old)


def _read(ctx, path, idx):
    out = json.loads(ctx.run([ctx.tools.ffprobe, "-v", "error", "-select_streams", str(idx), "-show_data", "-show_entries",
                              "stream=codec_name,extradata", "-of", "json", path]))
    s = out["streams"][0]
    if s.get("codec_name") != "hevc":
        raise ValueError(s.get("codec_name"))
    # lines like "00000000: 0124 0800 0000 009f a800 0000 0078 f000  .$.........x.."
    extradata = bytes.fromhex("".join(x[10:50].replace(" ", "") for x in s.get("extradata", "").splitlines() if x.strip()))
    frame = ctx.run([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", f"0:{idx}", "-c", "copy", "-frames:v", "1", "-f", "data", "-"], text=False)
    units, length = header_units(extradata)
    return units, frame_units(frame, length)


def same_first_frame(ctx, old, old_idx, new, new_idx):
    """Did mkvmerge only copy the header of the H.265 track into its first frame? False also when it cannot be read."""
    try:
        header, a = _read(ctx, old, old_idx)
        return only_header_added(a, _read(ctx, new, new_idx)[1], header)
    except (ValueError, KeyError, IndexError, ToolError):
        return False
