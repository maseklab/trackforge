"""Changes of the subtitles of a finished film: ASS → SRT, duplicate and empty tracks removed, a forced track taken out of Czech PGS.

Everything is a remux by mkvmerge next to the film; the film is replaced only when the new file has exactly the tracks it should
have. out: the film stays as it is and the result goes there, but only when there is something to do. A track that cannot be read
stays: a failed tool never means "empty" or "the same". Every function returns a Result and reports what it does as events (subs.*).
The rules are those of the desktop app up to 0.35.0-dev.9.
"""
import hashlib
import os
import re
import shutil
from dataclasses import asdict, dataclass, field

from . import clean, gap, subs
from .context import ToolError, part_path
from .mux import MuxError, ReplaceError, replace_file, temp_folder
from .probe import ProbeError, ffprobe_json, mkvmerge_info, normalize_lang, probe_tracks

TIMES = re.compile(r"^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->")
TIMES_FULL = re.compile(r"^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}")
DRAWING = re.compile(r"\{\\p[1-9]\d*\}")
SHAPE = re.compile(r"^\s*m(\s+-?\d+(\.\d+)?)+\s+[mnlbspc]\s+-?\d.*$")      # a drawing of ASS whose {\p1} FFmpeg has dropped
FORCED_NAME = re.compile(r"(?i)forced")
LABELS = ("forced", "sdh", "czech", "cesky", "česky", "čeština", "cz", "english", "eng", "en")


@dataclass
class Result:
    """status: nothing (no such tracks), unchanged, changed, failed (the film stays as it was). reason: why it failed or was left
    alone. removed / added: tracks (dicts)."""
    path: str
    action: str
    status: str = "nothing"
    reason: str = None
    detail: str = ""
    removed: list = field(default_factory=list)
    added: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def _streams(ctx, path):
    """Subtitle tracks: [{idx, mkv_id, codec, lang, title, forced}]. mkv_id None = FFprobe and mkvmerge do not agree on them."""
    found = [s for s in ffprobe_json(ctx, path).get("streams", []) if s.get("codec_type") == "subtitle"]
    ids = [t["id"] for t in mkvmerge_info(ctx, path).get("tracks", []) if t.get("type") == "subtitles"]
    out = []
    for n, s in enumerate(found):
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        title = tags.get("title", "")
        out.append({"idx": s["index"], "mkv_id": ids[n] if len(ids) == len(found) else None, "codec": s.get("codec_name", ""),
                    "lang": normalize_lang(tags.get("language", "und")), "title": title,
                    "forced": bool((s.get("disposition") or {}).get("forced", 0) or "forced" in title.lower())})
    return out


def _srt(ctx, path, idx):
    """A text track as SRT; ToolError when FFmpeg cannot read it."""
    rc, out, err = ctx.run_raw([ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", f"0:{idx}", "-f", "srt", "-"])
    if rc != 0:
        raise ToolError(rc, err.decode("utf-8", "ignore").strip()[-200:])
    return out.decode("utf-8", "ignore")


def plain_lines(text):
    """The words of an SRT, one line after another without times, numbers, markup and case – what two copies have in common."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or re.match(r"^\d+$", line) or TIMES.match(line) or DRAWING.search(line):
            continue
        line = SHAPE.sub("", re.sub(r"\{[^}]*\}", "", re.sub(r"<[^>]+>", "", line)))
        line = re.sub(r"\s+", " ", line).strip().lower()
        if line:
            out.append(line)
    return out


def is_text(codec):
    return any(x in codec.lower() for x in ("srt", "subrip", "ass", "ssa", "text", "utf8"))


def _text_print(lines, lang, forced):
    return f"TEXT|{lang}|F:{int(bool(forced))}|" + hashlib.md5("\n".join(lines).encode("utf-8")).hexdigest() if lines else None


def fingerprint(ctx, path, track):
    """What makes two tracks the same: language, forced and the words (text) or the number and the size of the packets (pictures).
    None = an empty track. ToolError when it cannot be read."""
    if is_text(track["codec"]):
        return _text_print(plain_lines(_srt(ctx, path, track["idx"])), track["lang"], track["forced"])
    rc, out, err = ctx.run_raw([ctx.tools.ffprobe, "-v", "error", "-select_streams", str(track["idx"]), "-show_entries", "packet=size",
                                "-of", "default=noprint_wrappers=1:nokey=1", path])
    if rc != 0:
        raise ToolError(rc, err.decode("utf-8", "ignore").strip()[-200:])
    sizes = [int(x) for x in out.decode("utf-8", "ignore").split() if x.isdigit()]
    return f"BITMAP|{track['lang']}|F:{int(bool(track['forced']))}|CNT:{len(sizes)}|SUM:{sum(sizes)}" if sizes else None


def _drop(ctx, res, tag, out=None):
    """Removes res.removed from the film."""
    if any(t["mkv_id"] is None for t in res.removed):
        res.status, res.reason = "failed", "track_map_failed"
        res.removed = []
        return res
    try:
        clean.drop_tracks(ctx, res.path, subs=[t["mkv_id"] for t in res.removed], out=out, tag=tag)
        res.status = "changed"
    except ReplaceError as e:
        res.status, res.reason, res.detail, res.removed = "failed", e.code, e.detail[-300:], []
    except (ToolError, MuxError, OSError) as e:
        res.status, res.reason, res.detail, res.removed = "failed", "mux_failed", str(e)[-300:], []
    return res


# ---------------------------------------------------------------------------------------------------
# Duplicate and empty tracks
# ---------------------------------------------------------------------------------------------------
def dedup(ctx, path, out=None):
    """Removes subtitle tracks with the same content as another one (ASS goes before SRT)."""
    res = Result(path, "dedup")
    try:
        tracks = _streams(ctx, path)
    except ProbeError:
        res.status, res.reason = "failed", "probe_failed"
        return res
    if len(tracks) <= 1:
        return res
    seen = {}
    for t in sorted(tracks, key=lambda t: (t["codec"].lower() in ("ass", "ssa"), t["idx"])):
        ctx.check()
        try:
            fp = fingerprint(ctx, path, t)
        except ToolError as e:
            ctx.emit("subs.unreadable", level="warning", idx=t["idx"], codec=t["codec"], lang=t["lang"], detail=e.stderr)
            continue
        if fp is None:
            continue
        if fp in seen:
            ctx.emit("subs.duplicate", idx=t["idx"], codec=t["codec"], lang=t["lang"], same_as=seen[fp])
            res.removed.append(dict(t, same_as=seen[fp]))
        else:
            seen[fp] = t["idx"]
    res.status = "unchanged"
    return _drop(ctx, res, "dedup", out) if res.removed else res


def is_empty(ctx, path, track):
    """Has the track no words (text) or no packets (pictures)? None = another kind of track. ToolError when it cannot be read."""
    if track["codec"] in ("srt", "ass", "ssa", "subrip", "text"):
        for line in _srt(ctx, path, track["idx"]).splitlines():
            line = line.strip()
            if not line or re.match(r"^\d+$", line) or TIMES.match(line):
                continue
            line = re.sub(r"{\\[^}]+}", "", re.sub(r"<[^>]+>", "", line))
            if line.replace("\u200B", "").replace("\uFEFF", "").strip():
                return False
        return True
    if track["codec"] in ("hdmv_pgs_subtitle", "dvd_subtitle"):
        return gap.first_packet(ctx, path, track["idx"])[0] is None
    return None


def drop_empty(ctx, path, out=None):
    """Removes subtitle tracks without any content."""
    res = Result(path, "empty")
    try:
        tracks = _streams(ctx, path)
    except ProbeError:
        res.status, res.reason = "failed", "probe_failed"
        return res
    if not tracks:
        return res
    for t in tracks:
        ctx.check()
        try:
            empty = bool(is_empty(ctx, path, t))
        except ToolError as e:
            ctx.emit("subs.unreadable", level="warning", idx=t["idx"], codec=t["codec"], lang=t["lang"], detail=e.stderr)
            continue
        ctx.emit("subs.empty" if empty else "subs.full", idx=t["idx"], codec=t["codec"], lang=t["lang"])
        if empty:
            res.removed.append(t)
    res.status = "unchanged"
    return _drop(ctx, res, "clean", out) if res.removed else res


# ---------------------------------------------------------------------------------------------------
# ASS → SRT
# ---------------------------------------------------------------------------------------------------
def clean_srt(text):
    """SRT made by FFmpeg from ASS without drawings, positions and styles. Empty = nothing is left."""
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        times, words = None, []
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        if len(lines) < 2:
            continue
        for ln in lines:
            if TIMES_FULL.match(ln):
                times = ln
            elif times is not None and not DRAWING.search(ln):
                ln = re.sub(r"\{[^}]*\}", "", ln).replace("\u200B", "").replace("\uFEFF", "").strip()
                if ln and not SHAPE.match(re.sub(r"<[^>]+>", "", ln)):
                    words.append(ln)
        if times and words:
            out.append(f"{len(out) + 1}\n{times}\n" + "\n".join(words))
    return "\n\n".join(out) + "\n" if out else ""


def ass_to_srt(ctx, path, remove_fonts=True, out=None):
    """Replaces ASS / SSA tracks by clean SRT in the same place. A track whose SRT the film has already is only removed. The fonts go
    away when no ASS track is left."""
    res, info = Result(path, "ass"), mkvmerge_info(ctx, path)
    if not info:
        res.status, res.reason = "failed", "probe_failed"
        return res
    tracks = probe_tracks(ctx, path)["subs"]
    todo = [t for t in tracks if t["codec"].lower() in ("ass", "ssa")]
    if not todo:
        return res
    ctx.emit("subs.ass_found", count=len(todo))
    known = set()
    for t in tracks:
        if t["codec"].lower() in ("subrip", "srt", "text"):
            try:
                known.add(_text_print(plain_lines(_srt(ctx, path, t["idx"])), t["lang_raw"], t["forced"]))
            except ToolError:
                pass                                       # then the ASS track is converted, a duplicate is not lost data
    tmp = temp_folder(ctx, "tf_ass_")
    new = part_path(os.path.dirname(os.path.abspath(out or path)), "ass2srt")
    try:
        gone, made = set(), {}
        for t in todo:
            ctx.check()
            say = {"mkv_id": t["mkv_id"], "idx": t["idx"], "lang": t["lang_raw"]}
            srt = os.path.join(tmp, f"conv_{t['mkv_id']}.srt")
            rc, _out, err = ctx.run_raw([ctx.tools.ffmpeg, "-y", "-v", "error", "-nostdin", "-i", path, "-map", f"0:{t['idx']}", "-c:s", "srt", srt])
            if rc != 0 or not os.path.exists(srt):
                ctx.emit("subs.ass_failed", level="warning", detail=f"FFmpeg {rc}: " + err.decode("utf-8", "ignore").strip()[-200:], **say)
                continue
            with open(srt, encoding="utf-8", errors="ignore") as fh:
                text = clean_srt(fh.read())
            gone.add(t["mkv_id"])
            res.removed.append(dict(say, codec=t["codec"]))
            if not text:
                ctx.emit("subs.ass_empty", level="warning", **say)
                continue
            fp = _text_print(plain_lines(text), t["lang_raw"], t["forced"])
            if fp in known:
                ctx.emit("subs.ass_known", **say)
                continue
            known.add(fp)
            with open(srt, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            made[t["mkv_id"]] = (srt, t)
            res.added.append(dict(say, codec="subrip"))
            ctx.emit("subs.ass_converted", **say)
        if not gone:
            res.status, res.reason = "unchanged", "not_converted"
            return res
        cmd = [ctx.tools.mkvmerge, "-o", new]
        if remove_fonts and len(gone) == len(todo):         # a track that stayed ASS needs its fonts; a cover is not theirs
            files = info.get("attachments", [])
            stay = [str(a["id"]) for a in files if not clean._is_font(a)]
            cmd += ["--attachments", ",".join(stay)] if stay else ["--no-attachments"] if files else []
        kept = [str(t["mkv_id"]) for t in tracks if t["mkv_id"] not in gone]
        cmd += (["--subtitle-tracks", ",".join(kept)] if kept else ["--no-subtitles"]) + [path]
        for srt, t in made.values():
            cmd += ["--language", f"0:{t['lang_raw']}", "--forced-track", "0:" + ("yes" if t["forced"] else "no"), "--default-track", "0:no"]
            cmd += ["--hearing-impaired-flag", "0:yes"] if t["is_sdh"] else []
            cmd += ["--commentary-flag", "0:yes"] if t["is_comm"] else []
            cmd += ["--track-name", f"0:{t['title_raw']}"] if t["title_raw"] else []
            cmd.append(srt)
        place = {mkv_id: n for n, mkv_id in enumerate(made, 1)}
        order = [f"0:{t['id']}" if t["id"] not in gone else f"{place[t['id']]}:0" for t in info.get("tracks", []) if t["id"] not in gone or t["id"] in place]
        return _merge(ctx, res, cmd + ["--track-order", ",".join(order)], new, info, len(kept) + len(made), out)
    finally:
        _remove(new)
        shutil.rmtree(tmp, ignore_errors=True)


def _merge(ctx, res, cmd, new, info, n_subs, out=None):
    """Runs mkvmerge and puts the new file in the place of the film (or to out) when it has the tracks it should have."""
    def count(i):
        kinds = [t.get("type") for t in i.get("tracks", [])]
        return [kinds.count(k) for k in ("video", "audio", "subtitles")]
    try:
        ctx.run(cmd, tick=ctx.watch_output(new, os.path.getsize(res.path)))
        got, want = count(mkvmerge_info(ctx, new)), count(info)[:2] + [n_subs]
        if got != want:
            res.status, res.reason, res.detail = "failed", "check_streams", f"{got} × {want}"
        else:
            replace_file(new, out or res.path)
            res.status = "changed"
    except ReplaceError as e:
        res.status, res.reason, res.detail = "failed", e.code, e.detail[-300:]
    except (ToolError, OSError) as e:
        res.status, res.reason, res.detail = "failed", "mux_failed", str(e)[-300:]
    if res.status == "failed":
        res.removed, res.added = [], []
    return res


def _remove(path):
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


# ---------------------------------------------------------------------------------------------------
# A forced track from the Czech PGS
# ---------------------------------------------------------------------------------------------------
def _name_without_labels(name):
    for word in LABELS:
        name = re.sub(rf"(?i)\b{word}\b", "", name)
    name = re.sub(r"\(\s*\)|\[\s*\]", "", name).strip(" -_.,:;")
    return re.sub(r"\s+", " ", name).strip()


def add_forced(ctx, path, lang="cze", clear_default=False, reader=None, out=None):
    """Takes the captions with the forced flag out of the first PGS track of the language that has some and adds them as a track of
    their own. clear_default: the other tracks lose the Default flag. reader(sup, captions): another way to read a PGS that cannot be
    read here (the desktop app: BDSup2Sub); returns the number of captions."""
    res, info = Result(path, "forced"), mkvmerge_info(ctx, path)
    if not info:
        res.status, res.reason = "failed", "probe_failed"
        return res
    tracks = []
    for t in info.get("tracks", []):
        p = t.get("properties", {})
        name = p.get("track_name", "")
        tracks.append({"id": t["id"], "type": t["type"], "codec": (p.get("codec_id", "") + " " + t.get("codec", "")).upper(), "name": name,
                       "lang": normalize_lang(p.get("language", "") or p.get("language_ietf", "")),
                       "forced": bool(p.get("forced_track", False) or FORCED_NAME.search(name)),
                       "sdh": bool(p.get("flag_hearing_impaired", False) or p.get("hearing_impaired_track", False) or re.search(r"(?i)sdh", name))})
    mine = [t for t in tracks if t["type"] == "subtitles" and "PGS" in t["codec"] and t["lang"] == lang]
    if any(t["forced"] for t in mine):
        res.status, res.reason = "unchanged", "has_forced"
        return res
    if not mine:
        return res
    ctx.emit("subs.forced_found", tracks=[t["id"] for t in mine])
    tmp = temp_folder(ctx, "tf_forced_")
    new = part_path(os.path.dirname(os.path.abspath(out or path)), "forced")
    try:
        picked, count, source = os.path.join(tmp, "forced.sup"), 0, None
        for t in mine:
            ctx.check()
            ctx.emit("subs.forced_try", mkv_id=t["id"])
            sup = os.path.join(tmp, f"t{t['id']}.sup")
            ctx.run_raw([ctx.tools.mkvextract, "tracks", path, f"{t['id']}:{sup}"])
            if not os.path.exists(sup):
                ctx.emit("subs.forced_unread", level="warning", mkv_id=t["id"])
                continue
            try:
                count = subs.pgs_filter_forced(sup, picked)
            except Exception as e:
                ctx.emit("subs.forced_reader", level="warning", mkv_id=t["id"], detail=str(e)[:200])
                count = (reader(sup, picked) or 0) if reader else 0
            os.remove(sup)
            if count and os.path.exists(picked):
                source = t["id"]
                ctx.emit("subs.forced_count", mkv_id=t["id"], count=count)
                break
            count = 0
            _remove(picked)
            ctx.emit("subs.forced_none", mkv_id=t["id"])
        if not count:
            res.status, res.reason = "unchanged", "no_forced"
            return res
        cmd, order = [ctx.tools.mkvmerge, "-o", new], {}
        for t in tracks:
            ref, kind = f"0:{t['id']}", t["type"]
            if t["type"] in ("audio", "subtitles") and clear_default:
                cmd += ["--default-track", f"{t['id']}:no"]
            if t["type"] == "subtitles":
                cmd += ["--forced-track", f"{t['id']}:yes"] if t["forced"] else []
                cmd += ["--hearing-impaired-flag", f"{t['id']}:yes"] if t["sdh"] else []
                cmd += ["--track-name", f"{t['id']}:{_name_without_labels(t['name'])}"] if t["name"] else []
                fmt = "pgs" if "PGS" in t["codec"] else "srt" if any(x in t["codec"] for x in ("TEXT", "SRT", "UTF8", "ASCII", "SUBRIP")) else None
                kind = "other"
                if fmt and t["lang"] in (lang, "eng"):
                    kind = f"{fmt}_{'own' + ('_forced' if t['forced'] else '') if t['lang'] == lang else 'eng'}"
            order.setdefault(kind, []).append(ref)
        order["new"] = ["1:0"]
        cmd += [path, "--language", f"0:{lang}", "--default-track", "0:no", "--forced-track", "0:yes", "--track-name", "0:", picked]
        keys = ("video", "audio", "pgs_own", "new", "pgs_own_forced", "pgs_eng", "srt_own", "srt_own_forced", "srt_eng", "other")
        cmd += ["--track-order", ",".join(x for k in keys for x in order.get(k, []))]
        res.added.append({"lang": lang, "codec": "hdmv_pgs_subtitle", "forced": True, "count": count, "source": source})
        return _merge(ctx, res, cmd, new, info, sum(1 for t in tracks if t["type"] == "subtitles") + 1, out)
    finally:
        _remove(new)
        shutil.rmtree(tmp, ignore_errors=True)
