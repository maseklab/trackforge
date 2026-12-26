"""AC-3 / E-AC-3 tracks for players that cannot play DTS-HD, TrueHD, FLAC…: which tracks need one and adding them.

A new track is encoded on the timeline of the MKV (mux.timeline_audio), so it plays at the same time as its source even
when the source starts later or was moved by a delay.
"""
import os
import re
import shutil
import uuid
from dataclasses import dataclass

from .mux import MIN_OUTPUT, MuxError, replace_file, temp_folder, timeline_audio
from .probe import mkvmerge_info
from .roles import DTS_CORE_MAX_BPS, label_role

EXT = {"ac3": ".ac3", "eac3": ".eac3"}


@dataclass
class Spec:
    """One new track: made from track (a dictionary of probe.probe_tracks), placed right after it."""
    track: dict
    codec: str = "ac3"            # "ac3" | "eac3"
    bitrate: str = "640k"
    channels: int = 6
    name: str = ""


def is_lossless(track, codec_name=""):
    """Lossless or HD audio. codec_name: codec ID and name by mkvmerge – FFprobe calls both DTS and DTS-HD `dts`."""
    c = (track.get("codec", "") + " " + codec_name + " " + track.get("title_raw", "")).lower()
    if any(x in c for x in ("truehd", "mlp", "flac", "pcm", "dtshd", "dts-hd")) or re.search(r"\bdts[\s\-:]*(hd)?[\s\-:]*ma\b", c):
        return True
    if "dts" in c:
        br = int(track.get("bit_rate", 0) or 0)       # none = DTS-HD; the core alone has at most 1509 kbit/s
        return br == 0 or br > DTS_CORE_MAX_BPS
    return False


def candidates(audio, mkv_info=None):
    """Tracks that need a fallback: at most one per language, only when the language has no AC-3 / E-AC-3 yet.
    Commentary, audio description and isolated music neither get one nor count as "the language has AC-3"."""
    def extra(a):
        return a.get("is_ad", 0) or a.get("is_comm", 0) or label_role({"title": a.get("title_raw", "")})
    done = {a["lang_raw"] for a in audio if a.get("codec", "").lower() in EXT and not extra(a)}
    names = {t["id"]: (t.get("properties", {}).get("codec_id", "") + " " + t.get("codec", "")).strip()
             for t in (mkv_info or {}).get("tracks", [])}
    out = []
    for a in audio:
        if a["lang_raw"] not in done and not extra(a) and is_lossless(a, names.get(a["mkv_id"], "")):
            out.append(a)
            done.add(a["lang_raw"])
    return out


def add_tracks(ctx, path, specs, out, clear_default=False):
    """Encodes the tracks and writes the file with them to out (may be path itself: replaced when complete).
    clear_default: the Default flag of the other tracks is switched off. Returns out."""
    info = mkvmerge_info(ctx, path)
    if not info.get("tracks"):
        raise MuxError("no_video", path)
    tmp_mkv = os.path.join(os.path.dirname(os.path.abspath(out)), f"_fallback_tmp_{uuid.uuid4().hex[:6]}.mkv")
    tmp = temp_folder(ctx, "tf_fb_")
    try:
        cmd = [ctx.tools.mkvmerge, "-o", tmp_mkv]
        if clear_default:
            for t in info["tracks"]:
                cmd += ["--default-track", f"{t['id']}:no"]
        cmd.append(path)
        after = {}
        for k, s in enumerate(specs, 1):
            ctx.check()
            a = s.track
            ctx.emit("fallback.encode", i=k, n=len(specs), idx=a["idx"], lang=a["lang_raw"], source=a.get("codec", ""),
                     source_channels=int(a.get("channels", 0) or 0), codec=s.codec, bitrate=s.bitrate, channels=s.channels)
            f = os.path.join(tmp, f"fb_{k}{EXT[s.codec]}")
            timeline_audio(ctx, path, a["idx"], f, s.codec, s.bitrate, channels=s.channels)
            cmd += ["--language", f"0:{a['lang_raw']}", "--default-track", "0:no"]
            if a.get("is_comm"):
                cmd += ["--commentary-flag", "0:yes"]
            if a.get("is_ad"):
                cmd += ["--visual-impaired-flag", "0:yes"]
            if s.name:
                cmd += ["--track-name", f"0:{s.name}"]
            cmd.append(f)
            after.setdefault(a["mkv_id"], []).append(k)
            ctx.progress(0.8 * k / len(specs))
        order = []
        for t in info["tracks"]:
            order += [f"0:{t['id']}"] + [f"{k}:0" for k in after.get(t["id"], [])]
        ctx.emit("fallback.merge", out=out)
        ctx.run(cmd + ["--track-order", ",".join(order)])
        if not os.path.exists(tmp_mkv) or os.path.getsize(tmp_mkv) < MIN_OUTPUT:
            raise MuxError("no_output", out)
        replace_file(tmp_mkv, out)
        ctx.progress(1.0)
        return out
    finally:
        if os.path.exists(tmp_mkv):
            try:
                os.remove(tmp_mkv)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
