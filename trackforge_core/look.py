"""What could be better in a finished film, by its headers only: a language without AC-3, tracks labelled as a commentary or audio
description, subtitles in ASS, empty ones and those stored twice, junk in the header, order and names of the tracks. Nothing here
decides; the repairs (finish.py) look at the content themselves."""
from . import clean, fallback, ocr, tags
from .probe import mkvmerge_info, probe_tracks
from .roles import label_role

LOSSLESS = ("truehd", "flac", "dts", "mlp")


def look(ctx, path):
    """Returns {kind: finding}; a kind without a finding is missing.
      ac3    {"tracks": [{idx, lang, codec, channels}]}
      roles  {"tracks": [{idx, mkv_id, lang, codec, channels, role}]}     only when another track stays
      subs   {"ass": [lang], "empty": [lang], "twice": [lang]}
      clean  {"title", "tags", "attachments", "pictures"}
      tracks {"audio": [...], "subs": [...]}     always: what the film has, also for text() and style()"""
    info = mkvmerge_info(ctx, path)
    t = probe_tracks(ctx, path, estimate=False)
    out, audio = {}, t["audio"]

    def brief(a, **more):
        return {"idx": a["idx"], "mkv_id": a["mkv_id"], "lang": a["lang_raw"], "codec": a["codec"], "channels": a["channels"], "title": a["title_raw"], **more}
    need = fallback.candidates(audio, info)
    if need:
        out["ac3"] = {"tracks": [brief(a) for a in need]}
    extra = [(a, "ad" if a["is_ad"] else "commentary" if a["is_comm"] else label_role({"title": a["title_raw"]})) for a in audio]
    extra = [(a, r) for a, r in extra if r in ("ad", "commentary")]
    if extra and len(extra) < len(audio):
        out["roles"] = {"tracks": [brief(a, role=r) for a, r in extra]}
    subs = _subs(t["subs"])
    if subs:
        out["subs"] = subs
    junk = _junk(ctx, path, info)
    if junk:
        out["clean"] = junk
    out["tracks"] = {"audio": [brief(a, default=a["is_default"], comment=a["is_comm"], vi=a["is_ad"], rate=a["bit_rate"]) for a in audio],
                     "subs": [{"idx": s["idx"], "lang": s["lang_raw"], "codec": s["codec"], "title": s["title_raw"], "forced": s["forced"], "sdh": s["is_sdh"],
                               "comment": s["is_comm"], "default": s["is_default"], "frames": s["frames"]} for s in t["subs"]]}
    return out


def _subs(subs):
    ass = [s["lang_raw"] for s in subs if s["codec"] in ("ass", "ssa")]
    known = any(s["frames"] for s in subs)               # without statistics nobody knows how many captions a track has
    empty = [s["lang_raw"] for s in subs if known and not s["frames"] and s["codec"] not in ("ass", "ssa")]
    seen, twice = set(), []
    for s in subs:
        key = (s["lang_raw"], s["codec"], s["frames"], bool(s["forced"]))
        if s["frames"] and key in seen:
            twice.append(s["lang_raw"])
        seen.add(key)
    out = {"ass": ass, "empty": empty, "twice": twice}
    return out if any(out.values()) else None


def _junk(ctx, path, info):
    pics, real = clean.picture_tracks(info)
    fonts = clean._has_ass(info.get("tracks", []))
    out = {"title": info.get("container", {}).get("properties", {}).get("title") or "", "tags": 0, "pictures": len(pics) if real else 0,
           "attachments": sum(1 for a in info.get("attachments", []) if not (fonts and clean._is_font(a)))}
    if info.get("global_tags"):
        now = tags.read(ctx, path)
        if now is not None and tags.needs_cleaning(now, tags.keep_global(now)):
            out["tags"] = max(1, len(tags.flat(tags.keep_global(now, None))) - len(tags.flat(tags.keep_global(now))))
    return out if any(out.values()) else None


def text(tracks, langs=None):
    """tracks: look()["tracks"]. Picture subtitles of languages that have none as text: [{idx, lang, codec, role, frames}]; langs None = all
    that can be read."""
    rows = [{"idx": s["idx"], "mkv_id": 0, "lang_raw": s["lang"], "codec": s["codec"], "forced": s["forced"], "is_sdh": s["sdh"], "is_comm": s["comment"], "frames": s["frames"]} for s in tracks.get("subs", [])]
    return [{"idx": s["idx"], "lang": s["lang_raw"], "codec": s["codec"], "role": ocr.role_of(s), "frames": s["frames"]} for s in ocr.wanted(rows, langs)]


def style(tracks, conv):
    """tracks: look()["tracks"], conv: plan.Conventions. What is not by the conventions: {"order": bool, "names": n, "defaults": n}, None = all is."""
    out, audio, subs = {"order": False, "names": 0, "defaults": 0}, tracks.get("audio", []), tracks.get("subs", [])
    if conv.order and len(audio) > 1:
        as_probe = [{"idx": a["idx"], "lang_raw": a["lang"], "bit_rate": a["rate"], "is_ad": a["vi"], "is_comm": a["comment"], "title_raw": a["title"], "channels": a["channels"],
                     "codec": a["codec"]} for a in audio]
        # without the bit rate nobody knows which track is the better one: only the order of languages counts then
        now = [a["idx"] for a in as_probe]
        new = clean.sort_audio(as_probe, conv.order)
        if all(a["rate"] or a["codec"] in LOSSLESS for a in audio):
            out["order"] = [a["idx"] for a in new] != now
        else:
            lang = {a["idx"]: a["lang"] for a in audio}
            out["order"] = [a["lang_raw"] for a in new if not a["is_ad"] and not a["is_comm"]] != [lang[i] for i, a in zip(now, as_probe) if not a["is_ad"] and not a["is_comm"]]
    counts = {}
    for kind, rows in (("audio", audio), ("subs", subs)):
        for t in rows:
            counts[kind, t["lang"]] = counts.get((kind, t["lang"]), 0) + 1
    for kind, rows in (("audio", audio), ("subs", subs)):
        for t in rows:
            if t["title"] and clean.drops_name(t["title"], conv.names, counts[kind, t["lang"]], t["comment"] or t.get("vi")):
                out["names"] += 1
            if conv.default == "none" and t["default"]:
                out["defaults"] += 1
    return out if any(out.values()) else None
