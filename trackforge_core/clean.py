"""Cleaning of a finished MKV: junk in the header (title, tags, attachments, cover pictures that became video tracks), the
owner's conventions (order of the audio, names of the tracks, the Default flag) and the integrity check.

Every function works on one file. What needs a new file (removing or reordering tracks) is written next to it by mkvmerge
and moved into place when complete; the rest changes only the header (mkvpropedit). Nothing here re-encodes. out: the film stays
as it is and the result goes there, but only when there is something to do. A film with another name on the disk (a hard link) gets
a copy of its own before its header is changed.
Results come back as data (Cleaned, Styled, Checked); the caller makes texts from them.
"""
import os
import re
import shutil
from dataclasses import dataclass, field

from . import tags as mkvtags
from .context import ToolError, part_path
from .fallback import is_lossless
from .mux import MIN_OUTPUT, MuxError, late_tracks, own_file, replace_file, temp_folder
from .probe import get_duration, is_picture_video_track, mkvmerge_info, normalize_lang, probe_tracks
from .roles import label_role

FONT_EXT = (".ttf", ".otf", ".ttc", ".woff")
NAMES_KEEP, NAMES_DROP, NAMES_DISTINCT = "keep", "drop", "distinct"
DURATION_TOL = 2.5            # seconds between the result and its source before a warning

# Words that only describe the language or the format in the name of a track (such a name distinguishes nothing)
TECH_NAME_WORDS = set("""
english anglicky eng en czech cesky česky čeština cestina cze ces cz cs slovak slovensky slo sk german ger french fre
original originál orig dabing dub dubbing audio zvuk titulky subtitles subs sub forced full sdh cc hi signs songs
dolby digital dd ddp dd+ plus ac ac3 eac eac3 e dts hd ma x es truehd atmos joc flac pcm lpcm aac opus mp mp3 lossless
surround stereo mono ch channel channels kbps kb s bit kbit compatibility compat core
""".split())


def is_technical_name(name):
    """True when the name holds only the language / format ("English 5.1", "CZ DTS-HD MA 1536 kbps")."""
    return all(w in TECH_NAME_WORDS for w in re.findall(r"[^\W\d_]+", str(name).lower()))


# ---------------------------------------------------------------------------------------------------
# Remux without some tracks / in another order
# ---------------------------------------------------------------------------------------------------
def _remux(ctx, path, options, out, tag):
    """mkvmerge with options for the whole file, written next to out and moved into place. An error leaves path alone."""
    tmp = part_path(os.path.dirname(os.path.abspath(out)), tag)
    try:
        ctx.run([ctx.tools.mkvmerge, "-o", tmp] + options + [path], tick=ctx.watch_output(tmp, os.path.getsize(path)))
        if not os.path.exists(tmp) or os.path.getsize(tmp) < MIN_OUTPUT:
            raise MuxError("no_output", out)
        replace_file(tmp, out)
        return out
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def drop_tracks(ctx, path, video=(), audio=(), subs=(), out=None, tag="remux"):
    """Removes tracks (mkvmerge IDs) without re-encoding; attachments, chapters and flags stay. Never through FFmpeg: it
    turns picture attachments into V_MJPEG video tracks. Returns the path of the result, None = nothing to remove."""
    options = []
    for opt, ids in (("--video-tracks", video), ("--audio-tracks", audio), ("--subtitle-tracks", subs)):
        if ids:
            options += [opt, "!" + ",".join(str(i) for i in sorted(set(ids)))]
    return _remux(ctx, path, options, out or path, tag) if options else None


def picture_tracks(info):
    """(cover pictures stored as video tracks, is there also a real video?)"""
    videos = [t for t in info.get("tracks", []) if t.get("type") == "video"]
    pics = [t for t in videos if is_picture_video_track(t)]
    return pics, len(pics) < len(videos)


# ---------------------------------------------------------------------------------------------------
# Junk in the header
# ---------------------------------------------------------------------------------------------------
@dataclass
class Cleaned:
    readable: bool = True         # False = mkvmerge cannot read the file, nothing was done
    pictures: list = field(default_factory=list)   # removed picture tracks (mkvmerge -J)
    only_pictures: bool = False   # all video tracks are pictures: left alone
    title: str = ""               # removed title
    tags_unreadable: bool = False     # the tags could not be read, they stay
    tags_cleaned: bool = False
    tags_dropped: int = 0         # how many global items went
    tags_kept: list = field(default_factory=list)
    attachments: int = 0          # removed attachments
    fonts_kept: int = 0           # fonts left for ASS subtitles
    defaults: int = 0             # tracks whose Default flag was switched off
    changed: bool = False         # the header was written
    error: str = ""               # mkvpropedit failed: the header is as it was


def _is_font(a):
    return a.get("file_name", "").lower().endswith(FONT_EXT) or "font" in a.get("content_type", "").lower()


def _has_ass(tracks):
    return any(t.get("type") == "subtitles" and any(x in (t.get("codec", "") + " " + t.get("properties", {}).get("codec_id", "")).upper()
                                                    for x in ("ASS", "SSA")) for t in tracks)


def clean(ctx, path, title=True, tags=True, attachments=True, default_flags=False, global_tags=None, out=None):
    """Cleans one file. tags: only ENCODING_* / AUDIO_SYNC_* / SUB_SYNC_* stay (global_tags = exactly these,
    from tags.result_tags) and the statistics of the tracks. attachments: also cover pictures stored as video; fonts stay
    when the file has ASS subtitles. default_flags: Default off for all audio and subtitles. Returns Cleaned."""
    r = Cleaned()
    info = mkvmerge_info(ctx, path)
    if attachments and info:
        pics, real = picture_tracks(info)
        if pics and not real:
            r.only_pictures = True
        elif pics:
            path = drop_tracks(ctx, path, video=[t["id"] for t in pics], out=out, tag="nopic")
            r.pictures, out = pics, None
            info = mkvmerge_info(ctx, path)       # the remux changes the numbers of the tracks
    if not info.get("tracks"):
        r.readable = False
        return r
    tracks = info.get("tracks", [])
    args = []
    tmp = temp_folder(ctx, "tf_tagw_")
    try:
        if title:
            r.title = info.get("container", {}).get("properties", {}).get("title", "") or ""
            if r.title:
                args += ["--edit", "info", "--delete", "title"]
        if tags:
            now = mkvtags.read(ctx, path)
            if now is None:
                r.tags_unreadable = True
            else:
                r.tags_kept = global_tags if global_tags is not None else mkvtags.keep_global(now)
                if mkvtags.needs_cleaning(now, r.tags_kept):
                    numbers = {str(t.get("properties", {}).get("uid")): t.get("properties", {}).get("number") for t in tracks}
                    args += mkvtags.write_args(tmp, r.tags_kept, mkvtags.track_stats(now), numbers, clear_all=True)
                    r.tags_cleaned = True
                    r.tags_dropped = max(0, len(mkvtags.flat(mkvtags.keep_global(now, None))) - len(mkvtags.flat(mkvtags.keep_global(now))))
        if attachments:
            keep_fonts = _has_ass(tracks)
            for a in info.get("attachments", []):
                if keep_fonts and _is_font(a):
                    r.fonts_kept += 1
                elif a.get("id") is not None:
                    args += ["--delete-attachment", str(a["id"])]
                    r.attachments += 1
        if default_flags:
            for t in tracks:
                p = t.get("properties", {})
                if t.get("type") in ("audio", "subtitles") and p.get("default_track") is True and p.get("number") is not None:
                    args += ["--edit", f"track:@{p['number']}", "--set", "flag-default=0"]     # @ = number of the track, = would be the UID
                    r.defaults += 1
        if args:
            try:
                ctx.run([ctx.tools.mkvpropedit, os.path.abspath(own_file(ctx, path, out))] + args, cwd=tmp)
                r.changed = True
            except ToolError as e:
                r.error = (e.stderr or e.stdout).strip() or str(e)
            except OSError as e:
                r.error = str(e)
        return r
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------
# Conventions of the owner
# ---------------------------------------------------------------------------------------------------
@dataclass
class Style:
    """order: languages of the audio in the wanted order ("orig" = the first language that is not listed), None = leave the
    order; names: NAMES_KEEP, NAMES_DROP, NAMES_DISTINCT = a name stays only where the language has several tracks and the
    name distinguishes them. Commentary and audio description always keep their name."""
    order: list = None
    names: str = NAMES_KEEP
    clear_title: bool = False
    clear_default: bool = False


@dataclass
class Styled:
    readable: bool = True
    reordered: bool = None        # None = the order was not asked for, False = it was right already
    names: int = 0
    defaults: int = 0


def sort_audio(tracks, languages):
    """Audio tracks (probe.probe_tracks) by the conventions: language by the list, then commentary and audio description
    last, lossless first, higher bit rate first, more channels first."""
    if not tracks:
        return []
    wanted = ["orig" if x.strip().lower() == "orig" else normalize_lang(x.strip()) for x in languages if x.strip()]
    listed = {w for w in wanted if w != "orig"}
    orig = next((a["lang_raw"] for a in tracks if a["lang_raw"] not in listed and a["lang_raw"] != "und"), tracks[0]["lang_raw"])
    rank_of, first_seen = {}, {}
    for i, w in enumerate(wanted):
        rank_of.setdefault(orig if w == "orig" else w, i)
    for a in tracks:
        first_seen.setdefault(a["lang_raw"], len(first_seen))

    def key(p):
        pos, a = p
        rate = int(a.get("bit_rate", 0) or 0)
        extra = bool(a.get("is_ad") or a.get("is_comm") or label_role({"title": a.get("title_raw", "")}))
        return (rank_of.get(a["lang_raw"], len(wanted) + first_seen[a["lang_raw"]]), extra,
                -int(is_lossless(a) and rate == 0), -rate, -int(a.get("channels", 0) or 0), pos)
    return [a for _, a in sorted(enumerate(tracks), key=key)]


def drops_name(name, mode, tracks_of_language, special=False):
    """Does the name of a track go? special: the track is a commentary, audio description or music (keeps its name)."""
    if special or label_role({"title": name}) is not None:
        return False
    return mode == NAMES_DROP or (mode == NAMES_DISTINCT and (tracks_of_language < 2 or is_technical_name(name)))


def apply_style(ctx, path, style, out=None):
    """Applies the conventions to one file. Returns Styled; a failed tool raises ToolError."""
    r = Styled()
    if style.order is not None:
        audio = probe_tracks(ctx, path).get("audio", [])
        new = [a["mkv_id"] for a in sort_audio(audio, style.order)] if len(audio) > 1 else []
        r.reordered = bool(new) and new != [a["mkv_id"] for a in audio]
        if r.reordered:
            it = iter(new)
            full = [f"0:{next(it) if t['type'] == 'audio' else t['id']}" for t in mkvmerge_info(ctx, path).get("tracks", [])]
            path, out = _remux(ctx, path, ["--track-order", ",".join(full)], out or path, "style"), None
    info = mkvmerge_info(ctx, path)
    if not info.get("tracks"):
        r.readable = False
        return r
    tracks = [t for t in info.get("tracks", []) if t["type"] in ("audio", "subtitles")]
    counts = {}
    for t in tracks:
        k = (t["type"], normalize_lang(t.get("properties", {}).get("language", "und")))
        counts[k] = counts.get(k, 0) + 1
    args = []
    if style.clear_title and info.get("container", {}).get("properties", {}).get("title"):
        args += ["--edit", "info", "--delete", "title"]
    for t in tracks:
        p = t.get("properties", {})
        if p.get("number") is None:
            continue
        edits = []
        if style.clear_default and p.get("default_track"):
            edits += ["--set", "flag-default=0"]
            r.defaults += 1
        n = counts[(t["type"], normalize_lang(p.get("language", "und")))]
        if p.get("track_name") and drops_name(p["track_name"], style.names, n, p.get("flag_commentary") or p.get("flag_visual_impaired")):
            edits += ["--delete", "name"]
            r.names += 1
        if edits:
            args += ["--edit", f"track:@{p['number']}"] + edits
    if args:
        ctx.run([ctx.tools.mkvpropedit, own_file(ctx, path, out)] + args)
    return r


ROLE_FLAGS = {"comment": ("flag-commentary=1", "flag-visual-impaired=0"), "ad": ("flag-visual-impaired=1", "flag-commentary=0"),
              "main": ("flag-commentary=0", "flag-visual-impaired=0")}


def mark(ctx, path, rows, out=None):
    """The labels of audio tracks put right in the header. rows: [{"idx" (FFprobe), "role": comment | ad | main}]; main = labelled by mistake, its name
    goes as well. Returns how many tracks were changed."""
    tracks, info = {a["idx"]: a for a in probe_tracks(ctx, path, estimate=False).get("audio", [])}, mkvmerge_info(ctx, path)
    number = {t["id"]: t.get("properties", {}).get("number") for t in info.get("tracks", [])}
    args = []
    for r in rows:
        a = tracks.get(r["idx"])
        n = number.get(a["mkv_id"]) if a else None
        if n is None or r.get("role") not in ROLE_FLAGS:
            raise MuxError("track_map", str(r.get("idx")))
        args += ["--edit", f"track:@{n}"] + [x for f in ROLE_FLAGS[r["role"]] for x in ("--set", f)] + (["--delete", "name"] if r["role"] == "main" else [])
    if args:
        ctx.run([ctx.tools.mkvpropedit, own_file(ctx, path, out)] + args)
    return len(rows)


# ---------------------------------------------------------------------------------------------------
# Integrity
# ---------------------------------------------------------------------------------------------------
@dataclass
class Checked:
    """problem: "" = passed, missing (no file or an empty one), duration, no_video, no_audio."""
    problem: str = ""
    detail: str = ""
    duration: float = None
    difference: float = None      # seconds from the expected duration
    audio: int = 0
    subs: int = 0
    pictures: int = 0             # cover pictures stored as video tracks (a warning)
    late: list = field(default_factory=list)     # audio tracks with a gap at the start (gap.Start; a warning: Plex)

    @property
    def ok(self):
        return not self.problem

    @property
    def duration_differs(self):
        return self.difference is not None and self.difference > DURATION_TOL


def check(ctx, path, expected_duration=None, expect_audio=True):
    """Can the file be a finished film: it exists, has a duration, real video and audio. Reads only the headers."""
    if not os.path.exists(path) or os.path.getsize(path) < MIN_OUTPUT:
        return Checked("missing")
    t = probe_tracks(ctx, path)
    r = Checked(audio=len(t.get("audio", [])), subs=len(t.get("subs", [])))
    try:
        r.duration = get_duration(ctx, path)
    except RuntimeError as e:
        r.problem, r.detail = "duration", str(e)
        return r
    info = mkvmerge_info(ctx, path)
    r.pictures = len(picture_tracks(info)[0])
    if not any(x.get("type") == "video" for x in info.get("tracks", [])):
        r.problem = "no_video"
    elif not r.audio and expect_audio:
        r.problem = "no_audio"
    if r.audio and not r.problem:
        r.late = late_tracks(ctx, path)
    if expected_duration and expected_duration > 10:
        r.difference = abs(r.duration - expected_duration)
    return r
