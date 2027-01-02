"""AC-3 / E-AC-3 tracks for players that cannot play DTS-HD, TrueHD, FLAC…: which tracks need one and adding them.

A new track is encoded on the timeline of the MKV (mux.timeline_tracks), so it plays at the same time as its source even
when the source starts later or was moved by a delay. A film that is still to be put together gets them as tracks of the job
(ahead), a finished one is written anew with them (add_tracks).
"""
import os
import re
import shutil
from dataclasses import dataclass

from .context import part_path
from .mux import DUB, GOOD, MIN_OUTPUT, STRETCH_CODEC, Flags, Item, MuxError, replace_file, temp_folder, timeline_tracks
from .probe import RE_AD_TITLE, RE_COMM_TITLE, get_duration, mkvmerge_info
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
    c = (track.get("codec", "") + " " + codec_name).lower()
    if "dts" in c:                                        # only here the name may know more than the tools
        c += " " + track.get("title_raw", "").lower()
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


def encode(ctx, specs, sources, tmp):
    """Encodes the new tracks. sources: (file, FFprobe index) of each of them; a file with more of them is read only once. Returns their
    files in the order of specs."""
    files = [os.path.join(tmp, f"fb_{k}{EXT[s.codec]}") for k, s in enumerate(specs, 1)]
    for k, (s, (_path, idx)) in enumerate(zip(specs, sources), 1):
        ctx.emit("fallback.encode", i=k, n=len(specs), idx=idx, lang=s.track["lang_raw"], source=s.track.get("codec", ""),
                 source_channels=int(s.track.get("channels", 0) or 0), codec=s.codec, bitrate=s.bitrate, channels=s.channels)
    paths = list(dict.fromkeys(p for p, _ in sources))
    for n, path in enumerate(paths):
        ctx.check()
        rows = [(idx, f, s.codec, s.bitrate, s.channels, "") for s, (p, idx), f in zip(specs, sources, files) if p == path]
        with ctx.span(n / len(paths), (n + 1) / len(paths)):
            timeline_tracks(ctx, path, rows, get_duration(ctx, path))
    return files


def in_film(items, stretch=False):
    """What probe.probe_tracks will say about the audio of a film that is made of these items (mux.Item): [track], idx and mkv_id are
    positions among the audio items."""
    out = []
    for i in (x for x in items if x.kind == "audio"):
        name = i.track.get("title_raw", "") if i.flags.name is None else i.flags.name
        comm, ad = (i.track.get(k, 0) if said is None else said for k, said in (("is_comm", i.flags.comment), ("is_ad", i.flags.vi)))
        out.append(dict(i.track, idx=len(out), mkv_id=len(out), title_raw=name, is_comm=int(bool(comm or RE_COMM_TITLE.search(name))),
                        is_ad=int(bool(ad or RE_AD_TITLE.search(name))),
                        codec=STRETCH_CODEC if stretch and i.src == DUB and not i.path else i.track.get("codec", "")))
    return out


def source_names(ctx, job):
    """The same for mkvmerge_info: what the files of a job (mux.Job) say about the formats of its audio items."""
    known, out = {}, []
    for n, i in enumerate(x for x in job.items if x.kind == "audio"):
        path = i.path or (job.good if i.src == GOOD else job.dub)
        if path not in known:
            known[path] = {t["id"]: t for t in mkvmerge_info(ctx, path).get("tracks", [])}
        out.append(dict(known[path].get(0 if i.path else i.track["mkv_id"], {}), id=n))
    return {"tracks": out}


def ahead(ctx, job, choose, tmp):
    """Adds the new AC-3 tracks to a film that is still to be put together (mux.Job), each right after its source, so the film is written
    once. choose(tracks, info) → [Spec]. Returns the Specs of what was added."""
    sound = [i for i in job.items if i.kind == "audio"]
    specs = choose({"audio": in_film(job.items, job.stretch)}, source_names(ctx, job)) if sound else []
    if not specs:
        return []
    mine = [sound[s.track["idx"]] for s in specs]
    files = encode(ctx, specs, [(i.path, 0) if i.path else (job.good if i.src == GOOD else job.dub, i.track["idx"]) for i in mine], tmp)
    for s, i, f in zip(specs, mine, files):
        delay = i.delay_ms if i.path else 0 if i.src == GOOD else job.delay_ms + i.extra_ms      # it plays when its source plays
        t = dict(i.track, codec=s.codec, channels=s.channels, title_raw=s.name or "")
        t.pop("map", None)                               # the check of the dub measures the track it was made from
        flags = Flags(default=False, name=s.name or None, comment=True if s.track.get("is_comm") else None, vi=True if s.track.get("is_ad") else None)
        job.items.insert(next(n for n, x in enumerate(job.items) if x is i) + 1, Item(i.src, "audio", t, flags, f, delay))
    return specs


def add_tracks(ctx, path, specs, out, clear_default=False):
    """Encodes the tracks and writes the file with them to out (may be path itself: replaced when complete).
    clear_default: the Default flag of the other tracks is switched off. Returns out."""
    info = mkvmerge_info(ctx, path)
    if not info.get("tracks"):
        raise MuxError("no_video", path)
    tmp_mkv = part_path(os.path.dirname(os.path.abspath(out)), "fallback")
    tmp = temp_folder(ctx, "tf_fb_")
    try:
        cmd = [ctx.tools.mkvmerge, "-o", tmp_mkv]
        if clear_default:
            for t in info["tracks"]:
                if t.get("type") in ("audio", "subtitles"):
                    cmd += ["--default-track", f"{t['id']}:no"]
        cmd.append(path)
        after = {}
        with ctx.span(0.0, 0.5):
            files = encode(ctx, specs, [(path, s.track["idx"]) for s in specs], tmp)
        for k, (s, f) in enumerate(zip(specs, files), 1):
            a = s.track
            cmd += ["--language", f"0:{a['lang_raw']}", "--default-track", "0:no"]
            if a.get("is_comm"):
                cmd += ["--commentary-flag", "0:yes"]
            if a.get("is_ad"):
                cmd += ["--visual-impaired-flag", "0:yes"]
            if s.name:
                cmd += ["--track-name", f"0:{s.name}"]
            cmd.append(f)
            after.setdefault(a["mkv_id"], []).append(k)
        order = []
        for t in info["tracks"]:
            order += [f"0:{t['id']}"] + [f"{k}:0" for k in after.get(t["id"], [])]
        ctx.emit("fallback.merge", out=out)
        with ctx.span(0.5, 1.0):
            ctx.run(cmd + ["--track-order", ",".join(order)], tick=ctx.watch_output(tmp_mkv, os.path.getsize(path)))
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
