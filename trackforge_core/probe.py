"""What is in a file: tracks as the desktop app sees them (ffprobe + mkvmerge -J), duration, frame rate,
an estimate of the bit rate of lossless tracks and the choice of the reference pair for sync.

The track dictionaries keep the keys the desktop app has used since v35 (idx, mkv_id, lang_raw, title_raw, …),
so the app, the command line and HB Cluster see the same data. User-facing labels are built by the caller.
"""
import json
import os
import re
import shutil
import tempfile

from .context import Cancelled, ToolError


class ProbeError(RuntimeError):
    """The file cannot be read (missing, not a media file, ffprobe failed)."""


# Codecs that are a picture (cover) in MKV, not a real video
PICTURE_CODEC_MARKERS = ["MJPEG", "JPEG", "PNG", "BMP", "GIF", "WEBP", "TIFF"]

LANG_MAP = {
    "czech": "cze", "cesky": "cze", "česky": "cze", "cestina": "cze", "čeština": "cze", "ces": "cze", "cs": "cze", "cz": "cze", "cs-cz": "cze",
    "english": "eng", "en": "eng", "en-us": "eng", "en-gb": "eng",
    "slovak": "slo", "slovensky": "slo", "slovencina": "slo", "slovenčina": "slo", "slk": "slo", "sk": "slo",
    "french": "fre", "fra": "fre", "fr": "fre",
    "german": "ger", "deu": "ger", "de": "ger",
    "spanish": "spa", "es": "spa",
    "italian": "ita", "it": "ita",
    "russian": "rus", "ru": "rus",
    "polish": "pol", "pl": "pol",
    "hungarian": "hun", "hu": "hun",
    "japanese": "jpn", "ja": "jpn",
    # the codes of two letters (MKVToolNix writes languages also as pt-BR) and those MKV has another code of three letters for
    "pt": "por", "nl": "dut", "nld": "dut", "sv": "swe", "da": "dan", "fi": "fin", "no": "nor", "nb": "nob", "nn": "nno", "is": "ice", "isl": "ice", "uk": "ukr", "ro": "rum", "ron": "rum",
    "hr": "hrv", "sr": "srp", "sl": "slv", "bg": "bul", "mk": "mac", "mkd": "mac", "el": "gre", "ell": "gre", "tr": "tur", "he": "heb", "ar": "ara", "hi": "hin", "zh": "chi", "zho": "chi",
    "ko": "kor", "et": "est", "lv": "lav", "lt": "lit", "vi": "vie", "th": "tha", "id": "ind", "ms": "may", "msa": "may", "fa": "per", "fas": "per", "ka": "geo", "kat": "geo", "hy": "arm",
    "hye": "arm", "sq": "alb", "sqi": "alb", "ca": "cat", "eu": "baq", "eus": "baq", "gl": "glg", "cy": "wel", "cym": "wel", "ga": "gle", "lb": "ltz",
}

RE_AD_TITLE = re.compile(r'(?i)\b(ad|audio description|descriptive|nevidom)\b')
RE_COMM_TITLE = re.compile(r'(?i)\b(commentary|koment[aá][rř])\b')
RE_COMM_SUB_TITLE = re.compile(r'(?i)(commentary|koment[aá][rř])')


# FFprobe reads only the start of a file (5 MB or 5 s). A track that begins later comes back as plain "dts" or "eac3" without its
# profile, so DTS-HD MA or Atmos would not be recognised; such a file is read once more and further.
FAR = ("-probesize", "256M", "-analyzeduration", "90M")


def no_profile(stream):
    """Is the kind of a DTS track missing?"""
    return stream.get("codec_name") == "dts" and str(stream.get("profile") or "unknown").lower() == "unknown"


def safe_float(val, default=0.0):
    try:
        if val is None:
            return default
        return float(str(val).replace('N/A', str(default)).strip().replace(',', '.'))
    except (ValueError, TypeError):
        return default


def normalize_lang(lang_str):
    s = str(lang_str).lower().strip()
    s = s if s in LANG_MAP else re.split(r"[-_]", s)[0]      # sk-SK, zh-Hans: the language is in front
    if s in LANG_MAP:
        return LANG_MAP[s]
    if len(s) <= 3 and s:
        return s
    return "und"


def is_picture_video_track(mkv_track):
    """True when a video track from mkvmerge -J is really a picture (cover art that became a V_MJPEG track
    after a remux through FFmpeg)."""
    if mkv_track.get("type") != "video":
        return False
    props = mkv_track.get("properties", {})
    codec_txt = (str(mkv_track.get("codec", "")) + " " + str(props.get("codec_id", ""))).upper()
    return any(m in codec_txt for m in PICTURE_CODEC_MARKERS)


# ---------------------------------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------------------------------
def ffprobe_json(ctx, path, extra=None):
    """ffprobe -show_streams -show_format as a dict. Raises ProbeError when ffprobe gives nothing."""
    cmd = [ctx.tools.ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format"] + (extra or []) + [path]
    rc, out, _err = ctx.run_raw(cmd)
    try:
        d = json.loads(out.decode("utf-8", "ignore") or "{}")
    except ValueError:
        d = {}
    if not d:
        raise ProbeError(f"ffprobe: {os.path.basename(path)}")
    return d


def mkvmerge_info(ctx, path):
    """mkvmerge -J as a dict, {} on failure (the reason goes out as event probe.mkvmerge_warning)."""
    try:
        _rc, raw, _err = ctx.run_raw([ctx.tools.mkvmerge, "-J", path])
        out = raw.decode("utf-8", "ignore")
        start = out.find('{')
        end = out.rfind('}') + 1
        if start != -1 and end != -1:
            return json.loads(out[start:end])
    except Cancelled:
        raise
    except Exception as e:
        ctx.emit("probe.mkvmerge_warning", level="warn", message=str(e))
    return {}


def get_duration(ctx, path):
    """Duration in seconds (ffprobe format=duration). Raises ProbeError."""
    cmd = [ctx.tools.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
           "default=noprint_wrappers=1:nokey=1", path]
    try:
        rc, out, err = ctx.run_raw(cmd)
        if rc != 0:
            raise ToolError(rc, err.decode("utf-8", "ignore"))
        return float(out.decode("utf-8", "ignore").strip())
    except Cancelled:
        raise
    except Exception as e:
        raise ProbeError(str(e))


def get_video_fps(ctx, path):
    cmd = [ctx.tools.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
           "-of", "default=noprint_wrappers=1:nokey=1", path]
    try:
        rc, out, _err = ctx.run_raw(cmd)
        if rc != 0:
            return None
        rate_str = out.decode("utf-8", "ignore").strip()
        if "/" in rate_str:
            num, den = rate_str.split("/")
            return float(num) / float(den)
        return float(rate_str)
    except Cancelled:
        raise
    except Exception:
        return None


def estimate_audio_bitrates(ctx, path, idxs, duration, cache=None, windows=4, length=30.0):
    """Average bit rate of audio tracks that do not state it (DTS-HD MA, TrueHD, FLAC without mkvmerge statistics).
    Copies 4 short pieces without decoding (fast jumps in the file) and adds up the data size.
    cache: a dict owned by the caller (key = file, its change time, tracks). Returns {idx: bit/s}."""
    if not idxs or not duration or duration < 120:
        return {}
    try:
        key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path), tuple(idxs))
    except OSError:
        return {}
    if cache is not None and key in cache:
        return cache[key]
    tmp = tempfile.mkdtemp(prefix="tf_br_", dir=ctx.temp_dir if ctx.temp_dir and os.path.isdir(ctx.temp_dir) else None)
    total = {i: 0 for i in idxs}
    span = 0.0
    try:
        for w in range(windows):
            start = duration * (0.12 + 0.76 * w / max(1, windows - 1))
            cmd = [ctx.tools.ffmpeg, "-v", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", path]
            outs = {}
            for i in idxs:
                outs[i] = os.path.join(tmp, f"w{w}_{i}.bin")
                cmd += ["-map", f"0:{i}", "-c", "copy", "-f", "data", outs[i]]
            rc, _o, _e = ctx.run_raw(cmd, timeout=60)
            if rc == -9:
                return {}
            for i, o in outs.items():
                if os.path.exists(o):
                    total[i] += os.path.getsize(o)
            span += length
    except Cancelled:
        raise
    except Exception:
        return {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res = {i: int(b * 8 / span) for i, b in total.items() if b > 0}
    if cache is not None:
        cache[key] = res
    return res


# ---------------------------------------------------------------------------------------------------
# Tracks of a file (the desktop app's get_tracks)
# ---------------------------------------------------------------------------------------------------
_KINDS = (("ac3", ("eac3", "ac3")), ("dts", ("dts", "dca")), ("truehd", ("truehd", "mlp")), ("aac", ("aac",)), ("mpeg", ("mp1", "mp2", "mp3", "mpeg")),
          ("pcm", ("pcm", "lpcm")), ("flac", ("flac",)), ("opus", ("opus",)), ("vorbis", ("vorbis",)), ("alac", ("alac",)))


def _kind(codec):
    """What both FFprobe ("pcm_bluray") and mkvmerge ("DTS-HD Master Audio") mean, "" = something else."""
    x = re.sub(r"[^a-z0-9]", "", (codec or "").lower())
    return next((k for k, names in _KINDS if x.startswith(names)), "")


def _numbers(t):
    """Numbers under which FFprobe may have a track of mkvmerge: the stream itself (in the files of a DVD with 0x100 more), or its part when several share one stream."""
    p = t.get("properties") or {}
    n, part = p.get("stream_id"), p.get("sub_stream_id")
    return {part} if part is not None else {n, 0x100 | n} if n is not None else {p.get("number")}


def same_tracks(streams, tracks):
    """{index of FFprobe: track of mkvmerge} of one kind (sound or subtitles); {} = it is not known which one, None = mkvmerge cannot read it. Both go through a Matroska
    file in the same order. Through a recording (MPEG) they do not – mkvmerge sorts some of the tracks and leaves out those it does not know –, there the number of the
    stream decides."""
    order = {s["index"]: tracks[n] if n < len(tracks) else {} for n, s in enumerate(streams)}
    out, left = {}, list(tracks)
    for s in streams:
        try:
            n, kind = int(str(s["id"]), 0), _kind(s.get("codec_name"))
        except (KeyError, ValueError):
            return order
        t = next((t for t in left if n in _numbers(t) and (not kind or _kind(t.get("codec")) in ("", kind))), None)
        if t is not None:
            left.remove(t)
        out[s["index"]] = t
    return out if any(out.values()) else order


def probe_tracks(ctx, path, br_cache=None, estimate=True):
    """Audio and subtitle tracks and real video tracks of a file, exactly as the desktop app reads them.
    estimate False: the bit rate of tracks without statistics stays 0 (nothing but headers is read).
    Returns {"audio": [...], "subs": [...], "mkv_v": [mkvmerge IDs of real video]}; on any error the same
    empty result as the app ({"audio": [], "subs": [], "mkv_v": [0]})."""
    try:
        probe = ffprobe_json(ctx, path)
        streams = probe.get('streams', [])
        no_br = []
        for s in streams:
            if s.get('codec_type') == 'audio':
                t_ = {k.lower(): v for k, v in s.get('tags', {}).items()}
                if int(safe_float(s.get('bit_rate', 0), 0)) == 0 and int(safe_float(t_.get('bps', 0), 0)) == 0:
                    no_br.append(s['index'])
        br_est = estimate_audio_bitrates(ctx, path, no_br, safe_float(probe.get('format', {}).get('duration', 0), 0),
                                         cache=br_cache) if no_br and estimate else {}

        mkv_info = mkvmerge_info(ctx, path)
        mkv_v_tracks = [t for t in mkv_info.get('tracks', []) if t['type'] == 'video']
        mkv_a_tracks = [t for t in mkv_info.get('tracks', []) if t['type'] == 'audio']
        mkv_s_tracks = [t for t in mkv_info.get('tracks', []) if t['type'] == 'subtitles']

        # Picture "video" tracks (cover art as V_MJPEG and the like) never go to the output
        mkv_v_real = [t['id'] for t in mkv_v_tracks if not is_picture_video_track(t)]
        mkv_v = mkv_v_real if mkv_v_real else [t['id'] for t in mkv_v_tracks]
        mates = {**same_tracks([s for s in streams if s.get('codec_type') == 'audio'], mkv_a_tracks),
                 **same_tracks([s for s in streams if s.get('codec_type') == 'subtitle'], mkv_s_tracks)}
        audio_tracks, sub_tracks = [], []
        v_ffprobe_id = None

        for s in streams:
            idx = s['index']
            c_type = s.get('codec_type', '')
            if c_type == 'video' and v_ffprobe_id is None and not s.get('disposition', {}).get('attached_pic', 0):
                v_ffprobe_id = idx

            tags = {k.lower(): v for k, v in s.get('tags', {}).items()}
            disp = s.get('disposition', {})
            lang = normalize_lang(tags.get('language', 'und'))
            title = tags.get('title', '')
            codec = s.get('codec_name', '')
            mkv_t = mates.get(idx, {})
            if mkv_t is None:                     # it could not get into the film
                ctx.emit("probe.unread", level="warn", path=path, idx=idx, codec=codec, lang=lang, kind=c_type)
                continue

            if c_type == 'audio':
                channels = s.get('channels', 2)
                bit_rate = int(safe_float(s.get('bit_rate', 0), 0))
                if bit_rate == 0 and 'bps' in tags:
                    bit_rate = int(safe_float(tags.get('bps', 0), 0))
                bit_rate_est = br_est.get(idx, 0) if bit_rate == 0 else 0

                mkv_id = mkv_t.get('id', idx)
                mkv_props = mkv_t.get('properties', {})

                is_default = 1 if (disp.get('default', 0) == 1 or mkv_props.get('default_track') is True) else 0
                is_ad = 1 if (disp.get('visual_impaired', 0) == 1 or (mkv_props.get('flag_visual_impaired') is True or mkv_props.get('visual_impaired_track') is True) or RE_AD_TITLE.search(title)) else 0
                is_comm = 1 if (disp.get('comment', 0) == 1 or mkv_props.get('flag_commentary') is True or RE_COMM_TITLE.search(title)) else 0

                audio_tracks.append({
                    "idx": idx, "mkv_id": mkv_id, "lang_raw": lang,
                    "title_raw": title, "channels": channels, "bit_rate": bit_rate, "codec": codec,
                    "bit_rate_est": bit_rate_est,
                    "is_default": is_default, "is_ad": is_ad, "is_comm": is_comm
                })

            elif c_type == 'subtitle':
                mkv_id = mkv_t.get('id', idx)
                mkv_props = mkv_t.get('properties', {})

                forced = 1 if (disp.get('forced', 0) == 1 or mkv_props.get('forced_track') is True or 'forced' in title.lower()) else 0
                is_default = 1 if (disp.get('default', 0) == 1 or mkv_props.get('default_track') is True) else 0
                is_comm_s = 1 if (disp.get('comment', 0) == 1 or mkv_props.get('flag_commentary') is True or RE_COMM_SUB_TITLE.search(title)) else 0
                frames = int(safe_float(next((v for k, v in tags.items() if k.startswith('number_of_frames')), 0), 0))
                is_sdh = 1 if (disp.get('hearing_impaired', 0) == 1 or (mkv_props.get('flag_hearing_impaired') is True or mkv_props.get('hearing_impaired_track') is True) or 'sdh' in title.lower()) else 0

                sub_tracks.append({
                    "idx": idx, "mkv_id": mkv_id, "lang_raw": lang,
                    "title_raw": title, "codec": codec, "forced": forced, "is_default": is_default, "is_sdh": is_sdh,
                    "is_comm": is_comm_s, "frames": frames
                })

        return {
            "audio": audio_tracks,
            "subs": sub_tracks,
            "mkv_v": mkv_v if mkv_v else [v_ffprobe_id if v_ffprobe_id is not None else 0]
        }
    except Cancelled:
        raise
    except Exception:
        return {"audio": [], "subs": [], "mkv_v": [0]}


# ---------------------------------------------------------------------------------------------------
# Choice of the reference pair for sync (same rules as the desktop app)
# ---------------------------------------------------------------------------------------------------
def score_audio_track(t):
    score = int(t.get('channels', 2)) * 1000000
    c = t.get('codec', '').lower()
    if 'truehd' in c or 'mlp' in c:
        score += 90000
    elif 'dts' in c:
        score += 70000
    elif 'flac' in c or 'pcm' in c:
        score += 65000
    elif 'eac3' in c:
        score += 50000
    elif 'ac3' in c:
        score += 40000
    elif 'aac' in c:
        score += 30000
    score += (int(t.get('bit_rate', 0)) // 1000)
    if t.get('is_default', 0):
        score += 500
    # Commentary and audio description must never win (not even as the reference track), whatever the channels
    if t.get('is_ad', 0) or t.get('is_comm', 0):
        score -= 50000000
    return score


def sort_audio_tracks(tracks):
    for t in tracks:
        t['score'] = score_audio_track(t)
    return sorted(tracks, key=lambda x: x['score'], reverse=True)


def auto_pick_reference_pair(good_audios, bad_audios):
    """Indexes (into the two lists) of the reference pair: common language by priority, best track of each."""
    if not good_audios or not bad_audios:
        return 0, 0
    for t in good_audios:
        t['score'] = score_audio_track(t)
    for t in bad_audios:
        t['score'] = score_audio_track(t)

    good_by_lang, bad_by_lang = {}, {}
    for idx, t in enumerate(good_audios):
        good_by_lang.setdefault(t['lang_raw'], []).append((t['score'], idx, t))
    for idx, t in enumerate(bad_audios):
        bad_by_lang.setdefault(t['lang_raw'], []).append((t['score'], idx, t))

    common_langs = set(good_by_lang.keys()).intersection(set(bad_by_lang.keys()))
    valid_common = [lang for lang in common_langs if lang != 'und']
    priority_order = ['eng', 'cze', 'slo', 'ger', 'fre', 'spa', 'ita', 'rus', 'jpn']

    chosen_lang = None
    if valid_common:
        for p_lang in priority_order:
            if p_lang in valid_common:
                chosen_lang = p_lang
                break
        if not chosen_lang:
            chosen_lang = max(valid_common, key=lambda lang: max(x[0] for x in good_by_lang[lang]) + max(x[0] for x in bad_by_lang[lang]))
    elif 'und' in common_langs:
        chosen_lang = 'und'

    if chosen_lang:
        best_g_idx = max(good_by_lang[chosen_lang], key=lambda x: x[0])[1]
        best_b_idx = max(bad_by_lang[chosen_lang], key=lambda x: x[0])[1]
        return best_g_idx, best_b_idx

    best_g_idx = max(enumerate(good_audios), key=lambda x: x[1]['score'])[0]
    best_b_idx = max(enumerate(bad_audios), key=lambda x: x[1]['score'])[0]
    return best_g_idx, best_b_idx
