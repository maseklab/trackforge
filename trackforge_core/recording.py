"""Recordings (MPEG streams: .ts, .m2ts, .mpg, .vob) and other files with a clock of their own as Matroska files.

The clock of a recording does not begin at zero. It may begin at an hour and a second, FFmpeg keeps that and mkvmerge does not, so an offset measured by the one
would put the dub somewhere else when the other makes the film. They also list the tracks in another order. An MP4 that was cut without encoding hides what was cut off in
front of zero: FFmpeg leaves it out, mkvmerge begins with it. Therefore such a file is first written into a Matroska file: only the wrapping changes, no picture and no sound.
Everything else – measuring, making of the film, its check – works with that file."""
import os
import shutil

from .context import part_path
from .gap import first_packet
from .mux import replace_file
from .probe import ProbeError, ffprobe_json, mkvmerge_info, probe_tracks

KINDS = {"mpegts", "mpeg"}                   # names FFprobe has for them
SPARE = 256 * 2 ** 20                        # bytes that stay free on the disk
HIDDEN = 30                                  # ms before zero that do not matter: what an encoder of AAC puts in front of the sound (21 ms)


class RecordingError(RuntimeError):
    """code: no_space, unreadable"""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def _matroska(path):
    with open(path, "rb") as fh:
        return fh.read(4) == b"\x1a\x45\xdf\xa3"


def is_recording(ctx, path):
    """By what is in the file, not by its name."""
    try:
        if _matroska(path):
            return False
        kinds = (ffprobe_json(ctx, path).get("format") or {}).get("format_name") or ""
    except (OSError, ProbeError):
        return False
    return bool(KINDS & set(kinds.split(",")))


def needs_mkv(ctx, path):
    """Do FFmpeg and mkvmerge see different times in this file? In a recording always, in others when something lies before zero."""
    try:
        if _matroska(path):
            return False
        if is_recording(ctx, path):
            return True
        tracks = [s["index"] for s in ffprobe_json(ctx, path).get("streams", []) if s.get("codec_type") in ("audio", "video") and not (s.get("disposition") or {}).get("attached_pic")]
    except (OSError, ProbeError):
        return False
    return any((first_packet(ctx, path, n)[0] or 0) < -HIDDEN for n in tracks)


def place(path, folder):
    """Where the Matroska file of this recording is, or would be: another one when the recording changes."""
    st, name = os.stat(path), os.path.splitext(os.path.basename(path))[0]
    if len(name) > 120:                                    # Windows does not like long paths; the language is often at the end of the name
        name = name[:60] + "_" + name[-59:]
    return os.path.join(folder, f"{st.st_size:x}_{st.st_mtime_ns // 10 ** 6:x}", name + ".mkv")


def as_mkv(ctx, path, folder):
    """Path of a Matroska file with everything mkvmerge can read in the recording. One that is already in the folder is used again."""
    out = place(path, folder)
    if os.path.isfile(out):
        return out
    size = os.path.getsize(path)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if shutil.disk_usage(os.path.dirname(out)).free < size + SPARE:
        raise RecordingError("no_space", folder)
    probe_tracks(ctx, path, estimate=False)                # says which tracks will be missing
    ids = [t["id"] for t in mkvmerge_info(ctx, path).get("tracks", [])]
    if not ids:
        raise RecordingError("unreadable", os.path.basename(path))
    ctx.emit("recording.copy", path=path)
    part = part_path(os.path.dirname(out), "rec")
    try:
        ctx.run([ctx.tools.mkvmerge, "-o", part, "--track-order", ",".join(f"0:{i}" for i in ids), path], ok_codes=(0, 1), tick=ctx.watch_output(part, size))
        replace_file(part, out)
    finally:
        if os.path.exists(part):
            os.remove(part)
    ctx.progress(1.0)
    return out


__all__ = ["RecordingError", "as_mkv", "is_recording", "needs_mkv", "place"]
