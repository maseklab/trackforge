"""Putting the resulting movie together: tracks of the good file + tracks of the dub file (moved, or moved and
stretched) + separate files, in the given order, with the given names and flags. One place for the desktop app
(tab 1, batch, remux without a dub, manual Chirurg), the command line and HB Cluster.

The core asks nothing and decides nothing on behalf of a person: the caller chooses the tracks, the tempo and delay
(trackforge_core.sync) and whether the end is trimmed (overhang says what would be cut). The sources are only read; the
result is written into a temporary file next to the output and moved into place when mkvmerge succeeded.

Model as in sync: t_good = delay + t_dub / tempo.
"""
import errno
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field, replace

from .context import part_path

GOOD, DUB = 0, 1
MIN_OUTPUT = 10240            # a smaller file is not a movie
STRETCH_CODEC, STRETCH_BITRATE = "ac3", "640k"
LIMIT_MS = 500                # a gap at the start of an audio track up to here is an ordinary delay (gap.py)
TRIM_FROM = 2.0               # seconds the dub may reach past the picture without a word
TEXT_SUBS = (".srt", ".ass", ".ssa")
CHUNK = 8 * 1024 * 1024
REPLACE_TRIES, REPLACE_WAIT = 10, 0.5      # another program (Plex, antivirus) often lets go of the film in a moment

# The audio is decoded on the timeline of the MKV: silence is put in front of a track that starts later, what lies before
# zero is cut. Without -copyts FFmpeg subtracts the start of the file, without first_pts it drops the start of the track.
TIMELINE_INPUT = ("-copyts",)
TIMELINE_FILTER = "aresample=async=1:first_pts=0"


def from_start(path):
    """Options of FFmpeg for going through a whole file that is only compared with others: in the times of a Matroska file, anything else from its beginning – a
    recording may begin at any hour (trackforge_core.recording)."""
    return ["-copyts"] if path.lower().endswith((".mkv", ".mka", ".webm")) else ["-copyts", "-start_at_zero"]


class MuxError(Exception):
    """code: output_is_source, no_output, stretch_failed, no_video, audio_gap (a track still begins late), empty_track, gap_failed,
    replace_failed (ReplaceError)"""

    def __init__(self, code, detail=""):
        self.code, self.detail = code, detail
        super().__init__(f"{code}: {detail}" if detail else code)


class ReplaceError(MuxError, OSError):
    """code replace_failed: the finished file could not take its place; what was there before stays untouched."""

    def __init__(self, detail=""):
        super().__init__("replace_failed", detail)


@dataclass
class Flags:
    """What the output says about a track. None = the flag is not written (mkvmerge keeps the one of the source)."""
    default: bool = False
    forced: bool = None
    comment: bool = None
    vi: bool = None
    hi: bool = None
    name: str = None

    def options(self, tid):
        out = ["--default-track", f"{tid}:{_yn(self.default)}"]
        for opt, v in (("--forced-display-flag", self.forced), ("--commentary-flag", self.comment),
                       ("--visual-impaired-flag", self.vi), ("--hearing-impaired-flag", self.hi)):
            if v is not None:
                out += [opt, f"{tid}:{_yn(v)}"]
        if self.name is not None:
            out += ["--track-name", f"{tid}:{self.name}"]
        return out


@dataclass
class Item:
    """One track of the result. track: a dictionary of probe.probe_tracks (mkv_id, idx, lang_raw, codec).
    path: a separate file with this single track (external or extracted subtitles, external audio); delay_ms then says
    how to move it – None = like the tracks of its source (src=DUB: moved and stretched with the dub)."""
    src: int
    kind: str                     # "audio" | "subs"
    track: dict
    flags: Flags = field(default_factory=Flags)
    path: str = None
    delay_ms: int = None
    extra_ms: int = 0             # an audio track of the dub with a constant offset of its own: added to the delay of the job


@dataclass
class Job:
    good: str
    out: str
    items: list                   # in the order of the output, audio first
    video_ids: list               # mkvmerge IDs of the real video of the good file
    dub: str = None
    tempo: float = 1.0
    delay_ms: int = 0
    stretch: bool = False         # the dub is re-encoded with another tempo (otherwise only moved, lossless)
    chapters_good: bool = True
    chapters_dub: bool = False
    chapters_file: str = None     # chapters made by the caller (XML of mkvextract)
    trim_to: float = None         # seconds; the result ends here
    track_order: bool = True      # False = the order mkvmerge gives by itself (file by file)
    dub_always: bool = False      # the dub file is an input even when nothing is taken from it
    keep_gaps: bool = False       # tracks of the good film stay as they are, also when they begin late


def _yn(v):
    return "yes" if v else "no"


def timecode(seconds):
    h, m, s = int(seconds // 3600), int((seconds % 3600) // 60), seconds % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def overhang(dur_good, dur_dub, tempo, delay):
    """How many seconds the dub reaches past the end of the picture."""
    return delay + dur_dub / tempo - dur_good


def can_trim(tracks):
    """mkvmerge cannot split FLAC cleanly, so a result with FLAC is never trimmed."""
    return not any("flac" in str(t.get("codec", "")).lower() for t in tracks)


def charset_options(path):
    """Text subtitles that are not UTF-8 (typically older Czech SRT) are read as Windows-1250."""
    if not path.lower().endswith(TEXT_SUBS):
        return []
    try:
        with open(path, "rb") as fh:
            fh.read().decode("utf-8")
        return []
    except UnicodeDecodeError:
        return ["--sub-charset", "0:cp1250"]
    except OSError:
        return []


def same_file(a, b):
    if not a or not b:
        return False
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def check_output(out, *sources):
    """The result must never be written over a source (it can be a seeded torrent)."""
    for s in sources:
        if same_file(out, s):
            raise MuxError("output_is_source", s)


def replace_file(src, dst):
    """Moves a finished file into place, also between disks. The older file at dst is never deleted beforehand: it is replaced
    in one step, or it stays as it was and ReplaceError is raised (typically on Windows, when another program has it open)."""
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    copy = None
    try:
        try:
            _swap(src, dst)
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            copy = part_path(os.path.dirname(os.path.abspath(dst)), "move")      # another disk: first a copy next to dst
            shutil.copy2(src, copy)
            if os.path.getsize(copy) != os.path.getsize(src):
                raise OSError(errno.EIO, "incomplete copy", copy) from e
            _swap(copy, dst)
            copy = None
            _forget(src)
    except OSError as e:
        raise ReplaceError(str(e)) from e
    finally:
        if copy:
            _forget(copy)


def _swap(src, dst):
    """os.replace, tried again for a while when the access is denied."""
    size = os.path.getsize(src)
    for n in range(REPLACE_TRIES):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if n == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_WAIT)
        except FileNotFoundError:
            # a network disk may report an error although it has moved the file: the name of src is used only once
            if n and not os.path.exists(src) and os.path.exists(dst) and os.path.getsize(dst) == size:
                return None
            raise


def _forget(path):
    try:
        os.remove(path)
    except OSError:
        pass


def copy_file(ctx, src, dst):
    """A plain copy with progress; nothing is left behind when it is stopped."""
    if os.path.exists(dst) and os.path.samefile(src, dst):    # opening it for writing would empty the film
        raise OSError(f"a film cannot be copied over itself: {src}")
    size, done = os.path.getsize(src), 0
    ctx.emit("work.copy", path=src)
    try:
        with open(src, "rb") as a, open(dst, "wb") as b:
            while True:
                ctx.check()
                x = a.read(CHUNK)
                if not x:
                    break
                b.write(x)
                done += len(x)
                ctx.progress(min(0.99, done / max(1, size)))
    except BaseException:
        _forget(dst)
        raise


def keep_rights(src, new):
    """The new file belongs to whom src belongs and has its rights. Where that is not allowed (a network drive, another user) the
    file stays as it was made."""
    st = os.stat(src)
    try:
        if hasattr(os, "chown") and (os.stat(new).st_uid, os.stat(new).st_gid) != (st.st_uid, st.st_gid):
            os.chown(new, st.st_uid, st.st_gid)
    except OSError:
        pass
    try:
        if (os.stat(new).st_mode ^ st.st_mode) & 0o777:   # not without a reason: on a Synology chmod drops the inherited ACL
            os.chmod(new, st.st_mode & 0o777)
    except OSError:
        pass


def own_file(ctx, path, out=None):
    """The file whose header may be changed. out: another file, the film is copied there first. Otherwise path itself – but when the
    same file has another name on the disk as well (a hard link, typically a torrent that is still being seeded), the change would
    go into both, so the film gets a copy of its own first and the other name keeps what it had."""
    if out and os.path.normcase(os.path.abspath(out)) != os.path.normcase(os.path.abspath(path)):
        copy_file(ctx, path, out)
        return out
    try:
        alone = os.stat(path).st_nlink < 2
    except OSError:
        alone = True
    if not alone:
        new = part_path(os.path.dirname(os.path.abspath(path)), "own")
        try:
            copy_file(ctx, path, new)
            keep_rights(path, new)
            replace_file(new, path)
        finally:
            _forget(new)
    return path


def late_tracks(ctx, path):
    from . import gap
    return gap.late(ctx, path)


def temp_folder(ctx, prefix):
    return tempfile.mkdtemp(prefix=prefix, dir=ctx.temp_dir if ctx.temp_dir and os.path.isdir(ctx.temp_dir) else None)


def timeline_audio(ctx, src, idx, out, codec, bitrate, channels=None, extra_filter=""):
    """Encodes one audio track so that its first sample is time 0 of the MKV: the new track fits without any delay."""
    timeline_tracks(ctx, src, [(idx, out, codec, bitrate, channels, extra_filter)])


def timeline_tracks(ctx, src, rows, duration=0.0):
    """The same for more tracks of one file, which is read only once. rows: [(idx, out, codec, bitrate, channels, extra_filter)];
    duration of the file (s): for the progress."""
    cmd, seen = [ctx.tools.ffmpeg, "-y", "-v", "error"], rows[0][1] + ".progress"
    if duration > 0:
        cmd += ["-progress", seen]
    cmd += [*TIMELINE_INPUT, "-i", src]
    for idx, out, codec, bitrate, channels, extra in rows:
        cmd += ["-map", f"0:{idx}", "-filter:a", TIMELINE_FILTER + (f",{extra}" if extra else ""), "-c:a", codec]
        cmd += (["-ac", str(channels)] if channels else []) + ["-b:a", bitrate, out]
    try:
        ctx.run(cmd, tick=ctx.watch_ffmpeg(seen, duration) if duration > 0 else None)
    finally:
        _forget(seen)
    for idx, out, _c, _b, _ch, extra in rows:
        if not os.path.exists(out) or os.path.getsize(out) < 1024:
            raise MuxError("stretch_failed" if extra else "no_output", f"track {idx}")


def _source_args(items, src, kind, sync):
    """Selection of the tracks of one kind from one file and their options."""
    chosen = [i for i in items if i.src == src and i.kind == kind and not i.path]
    if not chosen:
        return ["--no-audio" if kind == "audio" else "--no-subtitles"]
    args = ["--audio-tracks" if kind == "audio" else "--subtitle-tracks", ",".join(str(i.track["mkv_id"]) for i in chosen)]
    for i in chosen:
        tid = i.track["mkv_id"]
        args += i.flags.options(tid) + ([] if sync is None else ["--sync", f"{tid}:{sync + i.extra_ms if i.extra_ms else sync}"])
        args += ["--language", f"{tid}:{i.track['lang_raw']}"]
    return args


def build_command(mkvmerge, job, out, stretched=None):
    """The mkvmerge command of a job. stretched: {position in job.items: (file with the stretched dub
    track, its delay in ms)}."""
    stretched = stretched or {}
    items = job.items
    scale = f",{1.0 / job.tempo:.6f}" if job.stretch else ""
    cmd = [mkvmerge, "-o", out]
    if job.trim_to:
        cmd += ["--split", f"parts:-{timecode(job.trim_to)}"]

    # 0: the good file – only real video, no picture tracks
    if not job.chapters_good:
        cmd.append("--no-chapters")
    cmd += _source_args(items, GOOD, "audio", None) + _source_args(items, GOOD, "subs", None)
    cmd += ["--video-tracks", ",".join(str(v) for v in job.video_ids), job.good]
    token = {n: f"0:{i.track['mkv_id']}" for n, i in enumerate(items) if i.src == GOOD and not i.path}
    n_in = 1

    # stretched dub tracks, each in its own file
    for n, (path, sync) in stretched.items():
        i = items[n]
        cmd += i.flags.options("0") + ["--sync", f"0:{sync}", "--language", f"0:{i.track['lang_raw']}", path]
        token[n] = f"{n_in}:0"
        n_in += 1

    # the dub file
    direct = [(n, i) for n, i in enumerate(items) if i.src == DUB and not i.path and n not in stretched]
    if job.dub and (direct or job.chapters_dub or job.dub_always):
        cmd.append("--no-video")
        # the chapters go with the dub: moved and stretched like its subtitles
        cmd += ["--chapter-sync", f"{job.delay_ms}{scale}"] if job.chapters_dub else ["--no-chapters"]
        only = [i for _, i in direct]
        cmd += _source_args(only, DUB, "audio", job.delay_ms) + _source_args(only, DUB, "subs", f"{job.delay_ms}{scale}")
        cmd.append(job.dub)
        for n, i in direct:
            token[n] = f"{n_in}:{i.track['mkv_id']}"
        n_in += 1

    # separate files
    for n, i in enumerate(items):
        if not i.path:
            continue
        cmd += i.flags.options("0") + ["--language", f"0:{i.track['lang_raw']}"]
        if i.delay_ms is None and i.src == DUB:
            cmd += ["--sync", f"0:{job.delay_ms}{scale}"]
        elif i.delay_ms:
            cmd += ["--sync", f"0:{int(i.delay_ms)}"]
        if i.kind == "subs":
            cmd += charset_options(i.path)
        cmd.append(i.path)
        token[n] = f"{n_in}:0"
        n_in += 1

    if job.chapters_file:
        cmd += ["--chapters", job.chapters_file]
    if job.track_order:
        cmd += ["--track-order", ",".join([f"0:{v}" for v in job.video_ids] + [token[n] for n in range(len(items))])]
    return cmd


def _fill_gaps(ctx, job, stretched, tmp):
    """Audio tracks that would begin later than gap.LIMIT_MS get silence in front (gap.py). Returns (job, stretched, tracks
    that keep their gap: DTS-HD, TrueHD and Atmos stay untouched and an AC-3 track from zero comes next to them; with
    job.keep_gaps also those of the good film)."""
    from . import gap
    known, kept = {}, 0

    def start_of(path, idx):
        if path not in known:
            known[path] = {s.idx: s for s in gap.starts(ctx, path)}
        return known[path].get(idx)
    wanted = []
    for n, i in enumerate(job.items):
        if i.kind != "audio" or n in stretched:
            continue
        src = i.path or (job.good if i.src == GOOD else job.dub)
        s = start_of(src, 0 if i.path else i.track["idx"])
        move = 0 if i.src == GOOD and not i.path else job.delay_ms + i.extra_ms if i.delay_ms is None else int(i.delay_ms)
        if s is None or not gap.needs(s, move):
            continue
        if job.keep_gaps and i.src == GOOD and not i.path:
            kept += 1
            continue
        has = any(o is not i and o.kind == "audio" and o.track.get("lang_raw") == i.track.get("lang_raw")
                  and (m in stretched or str(o.track.get("codec", "")).lower() in ("ac3", "eac3"))
                  and bool(o.flags.comment or o.track.get("is_comm")) == bool(i.flags.comment or i.track.get("is_comm"))
                  for m, o in enumerate(job.items))
        wanted.append((n, s, move, not has))
    if not wanted:
        return job, stretched, kept
    try:
        done = gap.fill(ctx, wanted, tmp)
    except gap.GapError as e:
        raise MuxError("gap_failed", str(e)) from e
    items, moved = [], {}
    for n, i in enumerate(job.items):
        f = done.get(n)
        if f is not None and f.path:
            items.append(replace(i, path=f.path, delay_ms=f.sync_ms))
            continue
        if n in stretched:
            moved[len(items)] = stretched[n]
        items.append(i)
        if f is not None:
            kept += 1
            if f.extra:
                fl = replace(i.flags, default=False, name=f.extra_name, comment=i.flags.comment or bool(i.track.get("is_comm")) or None,
                             vi=i.flags.vi or bool(i.track.get("is_ad")) or None)
                items.append(Item(i.src, "audio", dict(i.track, codec="ac3"), fl, f.extra, 0))
    return replace(job, items=items, track_order=True), moved, kept


def run(ctx, job, made_of=None):
    """Puts the movie together. Returns the path of the result. No audio track begins later than gap.LIMIT_MS (Plex could
    not transcode it), except originals that cannot be filled without a loss. Nothing is left behind after an error or a
    cancellation, and an older file at the output stays until the new one is complete. made_of: a list that gets the items
    as they are in the film, in its order (with the tracks that were added to the job here)."""
    check_output(job.out, job.good, job.dub, *[i.path for i in job.items if i.path])
    if not job.video_ids:
        raise MuxError("no_video", job.good)
    folder = os.path.dirname(os.path.abspath(job.out))
    os.makedirs(folder, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(part_path(folder, "sync")))      # not .mkv: a library must not see it
    tmp = temp_folder(ctx, "tf_mux_")

    def pieces():
        return sorted(f for f in os.listdir(folder) if f.startswith(base))
    try:
        stretched = {}
        if job.stretch:
            todo = [(n, i) for n, i in enumerate(job.items) if i.src == DUB and i.kind == "audio" and not i.path]
            for k, (n, i) in enumerate(todo, 1):
                ctx.check()
                ctx.emit("mux.stretch", i=k, n=len(todo), idx=i.track["idx"], tempo=job.tempo)
                path = os.path.join(tmp, f"dub_{k}.{STRETCH_CODEC}")
                delay = job.delay_ms + i.extra_ms
                late = delay > LIMIT_MS             # silence comes with the encoding that is done anyway
                timeline_audio(ctx, job.dub, i.track["idx"], path, STRETCH_CODEC, STRETCH_BITRATE,
                               extra_filter=f"atempo={job.tempo:.6f}" + (f",adelay={delay}:all=1" if late else ""))
                stretched[n] = (path, 0 if late else delay)
                ctx.progress(0.7 * k / len(todo))
        job, stretched, kept = _fill_gaps(ctx, job, stretched, tmp)
        if made_of is not None:
            made_of[:] = job.items
        ctx.emit("mux.merge", out=job.out)
        ctx.run(build_command(ctx.tools.mkvmerge, job, os.path.join(folder, base + ext), stretched),
                tick=ctx.watch_output(os.path.join(folder, base + ("-001" if job.trim_to else "") + ext), os.path.getsize(job.good)))
        made = pieces()               # with --split mkvmerge numbers the files (…-001.mkv)
        if not made or os.path.getsize(os.path.join(folder, made[0])) < MIN_OUTPUT:
            raise MuxError("no_output", job.out)
        from .gap import GapError
        try:
            left = late_tracks(ctx, os.path.join(folder, made[0]))
        except GapError as e:                 # the tools do not see the same tracks: nothing came into one of them
            raise MuxError("empty_track", e.detail) from e
        if len(left) > kept:
            raise MuxError("audio_gap", ", ".join(f"[{s.idx}] {s.lang} {s.first_ms / 1000:.1f} s" for s in left))
        replace_file(os.path.join(folder, made[0]), job.out)
        ctx.progress(1.0)
        return job.out
    finally:
        for f in pieces():
            try:
                os.remove(os.path.join(folder, f))
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
