"""The plan of a finished film: which tracks of the two films (and separate files) go into it, in what order, with what names and
flags. The entries are plain dictionaries, so an application can show them, let the user change them and keep them as JSON.

One entry: key, src (GOOD, DUB, EXTERNAL), kind ("audio" | "subs"), t (the track by probe.probe_tracks), include, name, default,
forced, comment, vi, hi, role (None or what is known about it, see apply_roles), and for some also
  external {"path", "delay_ms", "fit"}    a separate file with one track; fit: where its captions belong (captions.py)
  virtual  {"of", "n"}             captions with the forced flag, taken out of the picture subtitles of the entry `of`"""
import os
import re
import unicodedata
from dataclasses import dataclass, field

from . import captions, clean, roles, subs, tags
from .context import ToolError
from .mux import Flags, Item, MuxError
from .probe import ffprobe_json, normalize_lang, safe_float, score_audio_track, sort_audio_tracks

GOOD, DUB, EXTERNAL = 0, 1, 2
DEFAULT_NONE, DEFAULT_SOURCE, DEFAULT_FIRST = "none", "source", "first"
SUB_CODECS = {".srt": "subrip", ".ass": "ass", ".ssa": "ssa", ".sup": "hdmv_pgs_subtitle", ".idx": "dvd_subtitle", ".sub": "subrip", ".vtt": "subrip"}
EXT_AUDIO = (".ac3", ".eac3", ".ec3", ".dts", ".dtshd", ".thd", ".truehd", ".flac", ".wav", ".mka", ".aac", ".m4a", ".mp3", ".opus")
FLAGS = ("name", "default", "forced", "comment", "vi", "hi")
LANG_CODES = {"cs", "cz", "cze", "ces", "sk", "slo", "slk", "en", "eng", "de", "ger", "deu", "fr", "fre", "fra", "es", "spa", "it", "ita", "ru", "rus",
              "pl", "pol", "hu", "hun", "ja", "jpn"}
NO_WORDS = {"cze", "ces", "eng", "slk", "deu", "fra", "fre", "jpn"}        # codes no title has for a word
# what follows the language in names of separate files
NAME_MARKS = {"forced", "vynucene", "full", "plne", "sdh", "cc", "hi", "default", "normal", "signs", "songs", "dab", "dabing", "dub", "dubbed", "dubbing", "sub", "subs", "tit", "titulky", "audio", "zvuk",
              "stopa", "track", "ac3", "eac3", "ec3", "dts", "hd", "ma", "aac", "flac", "mp3", "truehd", "atmos", "stereo", "mono", "fixed", "opraveno", "sync", "synced"}


@dataclass
class Conventions:
    """How finished films look. order None = the good film first, then the dub, the best track first."""
    order: list = field(default_factory=lambda: ["orig", "cze", "slo"])
    names: str = clean.NAMES_DISTINCT
    default: str = DEFAULT_NONE


@dataclass
class Wanted:
    """Which tracks go into the film before the user changes it. "*" = every language. Commentary and audio description never do."""
    good_audio: bool = True
    good_subs: bool = True
    dub_audio: list = field(default_factory=lambda: ["cze", "slo"])
    dub_subs: list = field(default_factory=lambda: ["cze", "slo"])

    def __call__(self, src, kind, t):
        if t.get("is_comm") or kind == "audio" and t.get("is_ad"):
            return False
        if src == GOOD:
            return self.good_audio if kind == "audio" else self.good_subs
        langs = self.dub_audio if kind == "audio" else self.dub_subs
        return "*" in langs or t["lang_raw"] in langs


# ---------------------------------------------------------------------------------------------------
# Making the plan
# ---------------------------------------------------------------------------------------------------
def key_of(src, kind, t):
    return f"{src}:{kind}:{t['idx']}"


def signature(e):
    """The same track in another episode: source, kind, language, codec, channels, title and what the labels say."""
    t = e["t"]
    parts = [str(e["src"]), e["kind"], t.get("lang_raw", "und"), str(t.get("codec", "")).lower()]
    parts += [str(t.get("channels", 2)), "ad" if t.get("is_ad") else ""] if e["kind"] == "audio" else ["forced" if t.get("forced") else "", "sdh" if t.get("is_sdh") else ""]
    parts += ["comment" if t.get("is_comm") else "", (t.get("title_raw") or "").strip(), "virtual" if e.get("virtual") else ""]
    return "|".join(parts)


def _subs_order(p):
    t = p[1]
    lang = t["lang_raw"]
    return -({"cze": 10000, "slo": 8000, "eng": 5000}.get(lang, 0) + (500 if t.get("forced") else 0))


def build(good, dub=None, conv=None, wanted=None):
    """good, dub: probe.probe_tracks of the films (dub None = no second film). Returns the entries in the order of the result."""
    conv, wanted, dub = conv or Conventions(), wanted or Wanted(), dub or {}
    g, b = list(good.get("audio", [])), list(dub.get("audio", []))
    if conv.order:
        src_of = {**{id(a): GOOD for a in g}, **{id(a): DUB for a in b}}
        audio = [(src_of[id(a)], a) for a in clean.sort_audio(g + b, conv.order)]
    else:
        audio = [(GOOD, a) for a in sort_audio_tracks(g)] + [(DUB, a) for a in sort_audio_tracks(b)]
    texts = sorted([(GOOD, t) for t in good.get("subs", [])] + [(DUB, t) for t in dub.get("subs", [])], key=_subs_order)
    out = []
    for kind, rows in (("audio", audio), ("subs", texts)):
        for src, t in rows:
            e = {"key": key_of(src, kind, t), "src": src, "kind": kind, "t": t, "include": bool(wanted(src, kind, t)), "name": t.get("title_raw") or "",
                 "default": False, "forced": kind == "subs" and bool(t.get("forced")), "comment": bool(t.get("is_comm")),
                 "vi": kind == "audio" and bool(t.get("is_ad")), "hi": bool(t.get("is_sdh")), "role": None}
            label = roles.label_role({"title": e["name"], "comment": e["comment"], "visual_impaired": e["vi"]}) if kind == "audio" else \
                subs.label_role({"title": e["name"], "comment": e["comment"], "forced": e["forced"], "sdh": e["hi"]})
            if label:
                e["role"] = {"by": "label", "role": label, "warn": label in ("commentary", "ad")}
            out.append(e)
    guess_forced(out)
    apply_conventions(out, conv)
    return out


def guess_forced(entries):
    """Without reading the film: subtitles with far fewer captions than the full track of the same language and type."""
    groups = {}
    for e in entries:
        if e["kind"] == "subs" and e["t"].get("frames"):
            groups.setdefault((e["t"]["lang_raw"], subs.group(e["t"].get("codec", ""))), []).append(e)
    for es in groups.values():
        top = max(e["t"]["frames"] for e in es)
        for e in es:
            if top >= 200 and e["t"]["frames"] < 0.25 * top and not e["forced"]:
                e["forced"] = True
                e["role"] = {"by": "count", "role": "forced", "warn": True, "n": e["t"]["frames"], "of": top}


def apply_conventions(entries, conv):
    """Default flags and names; what the user wrote himself (entry["edited"]) stays."""
    inc = [e for e in entries if e["include"]]
    first = next((e for e in inc if e["kind"] == "audio"), None)
    counts = {}
    for e in inc:
        k = (e["kind"], e["t"]["lang_raw"])
        counts[k] = counts.get(k, 0) + 1
    for e in entries:
        own = e.get("edited") or []
        if "default" not in own:
            e["default"] = e is first if conv.default == DEFAULT_FIRST else bool(e["t"].get("is_default")) if conv.default == DEFAULT_SOURCE else False
        if "name" not in own and not e.get("virtual") and not e.get("external"):
            title = e["t"].get("title_raw") or ""
            e["name"] = "" if clean.drops_name(title, conv.names, counts.get((e["kind"], e["t"]["lang_raw"]), 0), e["comment"] or e["vi"]) else title
    return entries


def virtual_forced(e, n, include):
    """The captions with the forced flag of a picture track as a track of their own (taken out when the film is made)."""
    t = dict(e["t"], idx=f"v{e['t']['idx']}", forced=1, is_sdh=0, is_comm=0, title_raw="", is_default=0)
    return {"key": "forced:" + e["key"], "src": e["src"], "kind": "subs", "t": t, "include": bool(include), "name": "", "default": False, "forced": True,
            "comment": False, "vi": False, "hi": False, "role": {"by": "taken", "role": "forced", "warn": False, "n": n},
            "virtual": {"of": e["key"], "n": n}}


def add_virtuals(entries, found):
    """found {key: number of forced captions}: adds the missing tracks right behind the ones they come from."""
    have = {e["key"] for e in entries}
    out = []
    for e in entries:
        out.append(e)
        n = found.get(e["key"])
        if n and "forced:" + e["key"] not in have:
            lang = e["t"]["lang_raw"]
            out.append(virtual_forced(e, n, not any(x["kind"] == "subs" and x["forced"] and x["include"] and not x.get("virtual") and x["t"]["lang_raw"] == lang
                                                    for x in entries)))
    return out


def analyze(ctx, path, tracks, duration, src=GOOD, audio=True, subtitles=True):
    """Listens to the audio tracks and reads the subtitles of one film. Returns {key: result} for apply_roles."""
    out = {}
    a, s = tracks.get("audio", []), tracks.get("subs", [])
    cut = 0.4 if audio and len(a) > 1 and subtitles and s else (1.0 if audio and len(a) > 1 else 0.0)
    if audio and len(a) > 1:
        with ctx.span(0.0, cut):
            res = roles.analyze_roles(ctx, path, roles.tracks_from_probe(a), duration)
        out.update({key_of(src, "audio", t): dict(res[t["idx"]], kind="audio") for t in a if t["idx"] in res})
    if subtitles and s:
        ask = [{"idx": t["idx"], "mkv_id": t["mkv_id"], "lang": t["lang_raw"], "codec": t["codec"], "title": t.get("title_raw", ""), "forced": bool(t.get("forced")),
                "sdh": bool(t.get("is_sdh")), "comment": bool(t.get("is_comm"))} for t in s]
        with ctx.span(cut, 1.0):
            res = subs.analyze(ctx, path, ask, duration)
        out.update({key_of(src, "subs", t): dict(res[t["idx"]], kind="subs", file=None) for t in s if t["idx"] in res})
    return out


def apply_roles(entries, found):
    """What the analysis found goes into the plan. A commentary or an audio description leaves the film (the user can take it back)
    and gets its flag; a wrongly labelled copy of the main track loses the label and returns; subtitles get their flags. Returns
    the new list (with forced captions that can be taken out)."""
    entries = add_virtuals(entries, {k: r["n_forced"] for k, r in found.items() if r.get("extractable")})
    for e in entries:
        r = found.get(e["key"])
        if not r or e.get("virtual"):
            continue
        t = e["t"]
        e["role"] = {"by": "content", "role": r["role"], "warn": bool(r["mismatch"] or r.get("propose") or r["role"] == "commentary"), "result": r}
        if e["kind"] == "subs":
            e["forced"] = e["forced"] or r["role"] == "forced"
            e["hi"] = e["hi"] or r["role"] == "sdh"
            if r["role"] == "commentary":
                e["comment"], e["include"] = True, False
        elif r["propose"]:
            e["comment"], e["vi"] = r["role"] == "commentary", r["role"] == "ad"
            t["is_comm"], t["is_ad"] = int(e["comment"] or t.get("is_comm") or 0), int(e["vi"] or t.get("is_ad") or 0)
            e["include"] = False
        elif r["mismatch"] and r["role"] == "same":
            if roles.label_role({"title": t.get("title_raw", ""), "comment": t.get("is_comm"), "visual_impaired": t.get("is_ad")}):
                e["include"] = True
            e["comment"] = e["vi"] = False
            t["is_comm"] = t["is_ad"] = 0
            if e["name"] and roles.label_role({"title": e["name"]}):
                e["name"] = ""
    return entries


# ---------------------------------------------------------------------------------------------------
# Separate files
# ---------------------------------------------------------------------------------------------------
def guess_language(name):
    """Film.cze.srt, Film.cs.forced.srt, Film [Czech].ass … ("und" = the name does not say). A word counts behind the title, which ends with the year, the episode or the
    first technical word, and at the end of the name: The.IT.Crowd is not in Italian and The.English.Patient says nothing about its subtitles."""
    from .names import TAGS
    words = [x for x in re.split(r"[._\-\s\[\]()]+", plain(os.path.splitext(os.path.basename(name))[0])) if x]

    def lang(w):
        return normalize_lang(w) if w in LANG_CODES or len(w) > 3 else "und"
    title = next((n for n, w in enumerate(words) if n and (re.fullmatch(r"(?:19|20)\d\d|s\d{1,2}(?:e\d{1,3})*|\d{1,2}x\d{1,3}", w) or TAGS.match(w))), len(words))
    if title == len(words):                          # nothing says where the title ends: only the words at the end of the name
        while title and (words[title - 1] in NAME_MARKS or words[title - 1].isdigit() or lang(words[title - 1]) != "und"):
            title -= 1
    return next((lang(w) for n, w in reversed(list(enumerate(words))) if lang(w) != "und" and (n >= title or n and w in NO_WORDS)), "und")


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(c)).lower()


def is_external(path):
    ext = os.path.splitext(path)[1].lower()
    return ext in SUB_CODECS or ext in EXT_AUDIO


def is_subtitles(path):
    return os.path.splitext(path)[1].lower() in SUB_CODECS


def external(ctx, path, n):
    """The entry of a separate file with subtitles or one audio track; n makes its key unique. ToolError when it holds no sound (or no
    captions)."""
    pictures = os.path.splitext(path)[0] + ".idx"
    if path.lower().endswith(".sub") and os.path.exists(pictures):
        path = pictures                              # the two files of a VobSub
    ext, name = os.path.splitext(path)[1].lower(), os.path.basename(path)
    kind, codec, ch, rate = "subs", SUB_CODECS.get(ext), 0, 0
    if codec is None:
        s = next((x for x in ffprobe_json(ctx, path).get("streams", []) if x.get("codec_type") == "audio"), None)
        if s is None:
            raise ToolError(1, f"no audio in {name}")
        kind, codec, ch, rate = "audio", s.get("codec_name", ext[1:]), int(s.get("channels") or 0), int(safe_float(s.get("bit_rate"), 0))
    elif ext in (".sub", ".vtt") and not captions.texts_of(path):
        raise ToolError(1, f"no captions in {name}")
    low = plain(name)
    forced, sdh = bool(kind == "subs" and re.search(r"forced|vynucen", low)), bool(kind == "subs" and re.search(r"\bsdh\b|\bcc\b|\bhi\b|neslys", low))
    t = {"idx": f"x{n}", "mkv_id": 0, "lang_raw": guess_language(name), "codec": codec, "channels": ch, "bit_rate": rate, "title_raw": "", "forced": int(forced),
         "is_sdh": int(sdh), "is_comm": 0, "is_ad": 0, "is_default": 0, "frames": 0}
    return {"key": f"2:{kind}:x{n}", "src": EXTERNAL, "kind": kind, "t": t, "include": True, "name": "", "default": False, "forced": forced, "comment": False,
            "vi": False, "hi": sdh, "role": None, "external": {"path": path, "delay_ms": 0}}


# ---------------------------------------------------------------------------------------------------
# From the plan to the film
# ---------------------------------------------------------------------------------------------------
def take_forced(ctx, path, track, tmp, name):
    """Writes the captions with the forced flag of one picture track into a file of their own; None = there are none."""
    ext = ".idx" if subs.group(track.get("codec", "")) == "vobsub" else ".sup"
    src = path
    if not path.lower().endswith((".sup", ".idx")):
        src = os.path.join(tmp, f"src_{name}{ext}")
        ctx.emit("plan.take", idx=track["idx"], lang=track["lang_raw"])
        ctx.run([ctx.tools.mkvextract, "tracks", path, f"{track['mkv_id']}:{src}"])
    out = os.path.join(tmp, f"forced_{name}{ext}")
    return out if subs.filter_forced(src, out) else None


def items(ctx, entries, good, dub, tmp, duration=0.0, ads=False):
    """mux.Item of every included entry, audio first. duration: of the film (s), for separate subtitles that are moved; ads: without the
    adverts of the pages they come from. Returns (items, left out [key]): forced captions that cannot be taken out of their track are
    reported. A separate file that is gone or has nothing in it is an error, the film would be made without what the user chose."""
    out, left, by_key = [], [], {e["key"]: e for e in entries}
    for kind in ("audio", "subs"):
        for n, e in enumerate(x for x in entries if x["kind"] == kind and x["include"]):
            path = delay = None
            if e.get("virtual"):
                base = by_key.get(e["virtual"]["of"])
                ext = (base or {}).get("external")
                if ext and not os.path.exists(ext["path"]):
                    raise MuxError("file_gone", ext["path"])
                if base is not None:
                    try:
                        path = take_forced(ctx, ext["path"] if ext else dub if e["src"] == DUB else good, base["t"], tmp, f"{e['src']}_{n}")
                    except (ToolError, OSError, ValueError, IndexError) as err:
                        ctx.emit("plan.left", level="warning", key=e["key"], detail=str(err)[:200])
                if not path:
                    left.append(e["key"])
                    continue
                delay = int(ext.get("delay_ms") or 0) if ext else None
            elif e.get("external"):
                path, delay = e["external"]["path"], int(e["external"].get("delay_ms") or 0)
                if not os.path.exists(path):
                    raise MuxError("file_gone", path)
                if kind == "subs" and captions.needs_copy(path, e["external"].get("fit"), ads):
                    try:
                        path = captions.write(path, e["external"].get("fit"), duration or float("inf"), os.path.join(tmp, f"own_{n}"), ads)[0]
                    except ValueError:
                        raise MuxError("file_changed", path) from None
                    if not path:
                        raise MuxError("file_empty", e["external"]["path"])
            out.append(Item(e["src"], kind, e["t"], Flags(default=bool(e["default"]), forced=bool(e["forced"]), comment=bool(e["comment"]), vi=bool(e["vi"]),
                                                          hi=bool(e["hi"]), name=e["name"] or ""), path, delay))
    return out, left


def origins(entries, status, method=""):
    """For the tags of the result: where its sound and subtitles come from (tags.Origin). status: tags.VERIFIED, tags.MANUAL, None."""
    inc = [e for e in entries if e["include"]]
    out = []
    for kind in ("audio", "subs"):
        mine = [e for e in inc if e["kind"] == kind]
        own, dub = [e["external"] for e in mine if e.get("external")], any(e["src"] == DUB for e in mine)
        measured = all((x.get("fit") or {}).get("status") == tags.VERIFIED and not x.get("delay_ms") for x in own)
        o = tags.Origin(bool(own) or dub, tags.MANUAL if own and not measured else status if dub else tags.VERIFIED if own else None)
        if kind == "audio" and o.status == tags.VERIFIED:
            o.method = method
        out.append(o)
    return tuple(out)


# ---------------------------------------------------------------------------------------------------
# Series
# ---------------------------------------------------------------------------------------------------
def episode_key(name):
    """(season, episode) by the name of the file, or None."""
    name = os.path.basename(name)
    for rx in (r"(?i)s(\d{1,2})\s*[._\-x]?\s*e(\d{1,3})", r"(?i)(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)"):
        m = re.search(rx, name)
        if m:
            return int(m.group(1)), int(m.group(2))
    m = re.search(r"(?i)(?:\bep|\bepisode|\bdil|\bdíl|\bpart|\be)\s*[._\-]?\s*(\d{1,3})\b", name)
    return (1, int(m.group(1))) if m else None


def is_copy(name):
    n = plain(os.path.splitext(os.path.basename(name))[0])
    return bool(re.search(r"\b(duplikat|duplicate|kopie|copy)\b", n) or re.search(r"\(\s*\d{1,2}\s*\)$", n))


def episode_title(name):
    stem = re.sub(r"(?i)\(\s*(?:duplik[aá]t|duplicate|kopie|copy|chyb[ií]|\d{1,2})\s*\)", "", os.path.splitext(os.path.basename(name))[0])
    m = re.search(r"(?i)s\d{1,2}\s*[._\-x]?\s*e\d{1,3}\s*[\-_.:\s]*(.*)$", stem)
    words = re.sub(r"[^a-z0-9]+", " ", plain(m.group(1) if m else stem)).strip()
    return words if len(words) >= 3 else ""


def pair_episodes(good, dub):
    """Which episode of the dub belongs to which one of the good series: by the title, then by SxxEyy, then by a part of the title.
    Returns ([(good, dub or None)], [dub files nobody wanted]). A copy of an episode gets no partner."""
    free = sorted(dub, key=lambda f: (is_copy(f), f))
    by_key, by_title = {}, {}
    for f in free:
        k, t = episode_key(f), episode_title(f)
        if k:
            by_key.setdefault(k, f)
        if t:
            by_title.setdefault(t, f)
    left, pairs = set(free), {}
    for g in good:
        if is_copy(g):
            continue
        k, t = episode_key(g), episode_title(g)
        b = by_title.get(t) if t else None
        # the title decides, but never against the number of the episode (two episodes may share a title)
        if b in left and (k is None or episode_key(b) in (None, k)):
            pairs[g] = b
        elif k and by_key.get(k) in left:
            pairs[g] = by_key[k]
        if g in pairs:
            left.discard(pairs[g])
    for g in good:
        t = episode_title(g)
        if g in pairs or is_copy(g) or not t:
            continue
        for f in sorted(left):
            o = episode_title(f)
            if o and episode_key(g) in (None, episode_key(f)) and (t == o or len(t) > 5 and t in o or len(o) > 5 and o in t):
                pairs[g] = f
                left.discard(f)
                break
    return [(g, pairs.get(g)) for g in good], sorted(left)


def _signed(entries):
    """{key: signature}. Tracks of a film that look all the same are told apart by their order in it."""
    out, seen = {}, {}
    for e in sorted(entries, key=lambda e: (e["src"], e["kind"], str(e["t"]["idx"]).rjust(6))):
        s = signature(e)
        seen[s] = seen.get(s, 0) + 1
        out[e["key"]] = s if seen[s] == 1 else f"{s}#{seen[s]}"
    return out


def follow(entries, sample):
    """Puts the order, choice, names and flags of another episode (sample_of) onto the entries of this one. Tracks the sample does not
    know keep their own and go behind the others."""
    pos, sig = {s: n for n, s in enumerate(sample.get("order", []))}, _signed(entries)
    for e in entries:
        own = sample.get("tracks", {}).get(sig[e["key"]])
        if own:
            e.update({k: own[k] for k in ("include", "edited") + FLAGS if k in own})
    rank = {id(e): (0 if e["kind"] == "audio" else 1, pos.get(sig[e["key"]], len(pos) + n)) for n, e in enumerate(entries)}
    return sorted(entries, key=lambda e: rank[id(e)])


def sample_of(entries):
    """What follow() needs from the episode the user set."""
    sig = _signed(entries)
    return {"order": [sig[e["key"]] for e in entries], "tracks": {sig[e["key"]]: {k: e[k] for k in ("include",) + FLAGS} | ({"edited": e["edited"]} if e.get("edited") else {}) for e in entries}}


__all__ = ["GOOD", "DUB", "EXTERNAL", "Conventions", "Wanted", "build", "apply_conventions", "apply_roles", "add_virtuals", "analyze", "external", "items",
           "origins", "pair_episodes", "follow", "sample_of", "signature", "score_audio_track"]
