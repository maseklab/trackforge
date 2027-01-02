"""Picture subtitles of a film as text: which tracks are worth it, what is written in them, and the text put into the film next to them.

The pictures stay; the text is another track for players that cannot show pictures (or would have to convert the whole film because of
them). What was read is kept as plain data (a Reading), so somebody can look at the doubtful captions and put them right before the text
goes into the film."""
import base64
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field, replace

from .. import retime, subs
from ..context import ToolError, part_path
from ..mux import temp_folder
from ..probe import get_duration, mkvmerge_info, probe_tracks
from ..subs_fix import Result, _merge, _remove
from . import read as reader

FULL, FORCED, SDH, COMMENT = "full", "forced", "sdh", "comment"
PICTURES = ("hdmv_pgs_subtitle", "dvd_subtitle")
STRANGE = 0.75                               # less than this share of letters it is sure of = it does not know this writing
SHOWN = 400                                  # pictures of doubtful captions that are kept
FORM = 1                                     # of the data of a Reading


@dataclass
class Reading:
    """What was read from one track. cues: [[start s, end s, text with tags, how sure 0 … 1, forced 0 / 1]]; doubt: numbers of the cues somebody
    should look at; pics: {number of the cue: PNG as base64}; uid: of the text track in the film once it is there. status: read | empty |
    strange (it cannot read this) | failed."""
    idx: int = 0
    mkv_id: int = 0
    lang: str = "und"
    role: str = FULL
    codec: str = ""
    title: str = ""
    status: str = "read"
    detail: str = ""
    captions: int = 0
    sure: float = 0.0
    cues: list = field(default_factory=list)
    doubt: list = field(default_factory=list)
    pics: dict = field(default_factory=dict)
    uid: int = 0
    form: int = FORM

    def to_dict(self):
        return asdict(self)

    def brief(self):
        """Without the text and the pictures."""
        d = {k: v for k, v in asdict(self).items() if k not in ("cues", "pics", "form")}
        return {**d, "cues": len(self.cues), "doubt": len(self.doubt)}


def role_of(t):
    """Role of a track by its flags. t: a track of probe_tracks."""
    return COMMENT if t["is_comm"] else FORCED if t["forced"] else SDH if t["is_sdh"] else FULL


def wanted(tracks, langs=None):
    """Picture tracks worth reading: for every language the full captions (those for the deaf where there are no others) and the forced
    ones, when the language does not have them as text. tracks: probe_tracks()["subs"]; langs None = all it can read."""
    out, rows = [], [(t, role_of(t)) for t in tracks]
    for lang in dict.fromkeys(t["lang_raw"] for t, _r in rows):
        if not reader.knows(lang) or langs is not None and lang not in langs:
            continue
        mine = [(t, r) for t, r in rows if t["lang_raw"] == lang]
        text = {r for t, r in mine if t["codec"] not in PICTURES}
        pics = {r: max((t for t, x in mine if x == r and t["codec"] in PICTURES), key=lambda t: t["frames"], default=None) for r in (FULL, SDH, FORCED)}
        if not text & {FULL, SDH}:
            out += [pics[FULL] or pics[SDH]]
        if FORCED not in text:
            out += [pics[FORCED]]
    return [t for t in out if t is not None]


def read_tracks(ctx, path, tracks, duration=None, others=()):
    """[Reading] of picture tracks of a film (tracks of probe_tracks). The film is read once from the beginning to the end. others: all
    subtitle tracks of the film; a language without forced captions of their own gets them out of its full ones, where the disc marks them."""
    tmp, out = temp_folder(ctx, "tf_ocr_"), []
    try:
        ctx.emit("ocr.take", n=len(tracks))
        with ctx.span(0.0, 0.7):
            files = subs.extract(ctx, path, tracks, tmp, duration or get_duration(ctx, path))
        for n, t in enumerate(tracks):
            with ctx.span(0.7 + 0.3 * n / len(tracks), 0.7 + 0.3 * (n + 1) / len(tracks)):
                out.append(read_file(ctx, files.get(t["idx"]), t["lang_raw"], idx=t["idx"], mkv_id=t["mkv_id"], role=role_of(t), codec=t["codec"], title=t["title_raw"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    have = {t["lang_raw"] for t in [*tracks, *others] if role_of(t) == FORCED}
    for r in list(out):
        if r.role in (FULL, SDH) and r.lang not in have and (f := forced_of(r)):
            out.append(f)
            have.add(r.lang)
    return out


def forced_of(r):
    """The captions of a Reading the disc shows also to those who watch without subtitles; None = it marks none, or all of them."""
    keep = [n for n, c in enumerate(r.cues) if c[4]]
    if r.status != "read" or not 0 < len(keep) < 0.5 * len(r.cues):
        return None
    new = {n: k for k, n in enumerate(keep)}
    return replace(r, role=FORCED, captions=len(keep), cues=[list(r.cues[n]) for n in keep], doubt=[new[n] for n in r.doubt if n in new],
                   pics={str(new[int(n)]): p for n, p in r.pics.items() if int(n) in new})


def read_file(ctx, path, lang="und", **about):
    """Reading of a .sup or .idx file."""
    r = Reading(lang=lang, **about)
    ctx.emit("ocr.read", idx=r.idx, lang=lang)
    if not path:
        r.status, r.detail = "failed", "extract"
        return r
    shown = subs._events(path)
    if shown is None:
        r.status, r.detail = "failed", "damaged"
        return r
    try:
        total = max(1, len(shown))
        t = reader.read(path, lang, tick=lambda n: ctx.progress(min(0.99, n / total)), check=ctx.check)
    except (ValueError, IndexError, OSError) as e:
        r.status, r.detail = "failed", str(e)[:200]
        return r
    r.captions, r.sure = t.captions, t.sure
    if not t.cues:
        r.status = "empty"
        return r
    if t.sure < STRANGE:
        r.status = "strange"
        return r
    r.cues = [[round(c.start, 3), round(c.end, 3), c.text(), round(c.sure, 2), int(c.forced)] for c in t.cues]
    r.doubt = t.unsure()
    got = reader.strip(path, {t.cues[n].number for n in r.doubt[:SHOWN]})
    r.pics = {str(n): base64.b64encode(got[t.cues[n].number]).decode() for n in r.doubt[:SHOWN] if t.cues[n].number in got}
    if r.role == FULL and for_the_deaf([c[2] for c in r.cues]):
        r.role = SDH
    ctx.emit("ocr.done", idx=r.idx, lang=lang, cues=len(r.cues), doubt=len(r.doubt), sure=r.sure)
    return r


def for_the_deaf(texts):
    """Do the captions describe sounds and say who speaks?"""
    plain = [re.sub(r"<[^>]+>|\{[^}]+\}", "", t) for t in texts]
    n = sum(bool(re.search(r"^[-–\s]*[\[(][^\])]{2,}[\])]|^[-–\s]*[A-ZÀ-Ž][A-ZÀ-Ž .'0-9]{2,}:|^\s*[♪♫#*]", t, re.M)) for t in plain)
    return n >= 8 and n >= 0.04 * len(plain)


def load(path):
    """A Reading from a file of save()."""
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    return Reading(**{k: v for k, v in d.items() if k in Reading.__dataclass_fields__})


def save(path, r):
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(r.to_dict(), fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def save_all(folder, readings):
    """Keeps what was read from a film in a folder of its own; returns the files."""
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    files = [os.path.join(folder, f"{r.idx}{'.forced' if r.role == FORCED else ''}.json") for r in readings]
    for f, r in zip(files, readings):
        save(f, r)
    return files


def write_srt(path, r):
    """The text as SRT; captions whose text somebody has deleted are left out."""
    retime.write_srt(path, [(a, max(a + 0.04, b), "", t.split("\n")) for a, b, t, _s, _f in r.cues if t.strip()])


def add(ctx, path, readings, out=None):
    """Puts texts into a finished film, each in front of the pictures it was read from (players take the first track of a language), the
    forced ones first. A Reading whose uid is that of a text track in the film takes the place of that track; the uid of every new track is
    written into its Reading. out: the film stays as it is and the result goes there. Returns subs_fix.Result; nothing is written when
    anything is not right."""
    res, info, tracks = Result(path, "text"), mkvmerge_info(ctx, path), probe_tracks(ctx, path, estimate=False)["subs"]
    if not info:
        res.status, res.reason = "failed", "probe_failed"
        return res
    langs = list(dict.fromkeys(r.lang for r in readings))
    good = sorted((r for r in readings if r.status == "read" and any(c[2].strip() for c in r.cues)), key=lambda r: (langs.index(r.lang), (FORCED, FULL, SDH, COMMENT).index(r.role)))
    if not good:
        res.status, res.reason = "unchanged", "no_text"
        return res
    uids = {t.get("properties", {}).get("uid"): t["id"] for t in info.get("tracks", []) if t["type"] == "subtitles" and "TEXT" in t.get("properties", {}).get("codec_id", "")}
    tmp, new = temp_folder(ctx, "tf_text_"), part_path(os.path.dirname(os.path.abspath(out or path)), "text")
    try:
        before, instead, last, files = {}, {}, [], []
        for n, r in enumerate(good, 1):
            srt = os.path.join(tmp, f"{n}.srt")
            write_srt(srt, r)
            files += ["--language", f"0:{r.lang}", "--default-track", "0:no", "--forced-track", f"0:{'yes' if r.role == FORCED else 'no'}"]
            files += ["--hearing-impaired-flag", "0:yes"] if r.role == SDH else []
            files += ["--commentary-flag", "0:yes"] if r.role == COMMENT else []
            files += ["--sub-charset", "0:UTF-8", srt]
            same = [t for t in tracks if t["lang_raw"] == r.lang and t["codec"] in PICTURES]
            own = next((t for t in same if t["mkv_id"] == r.mkv_id and t["codec"] == r.codec), None)
            at = next((t for t in ([own] if own else []) + same if (role_of(t) == FORCED) == (r.role == FORCED)), own)
            if r.uid and r.uid in uids:
                instead[uids[r.uid]] = f"{n}:0"
                res.removed.append({"lang": r.lang, "codec": "subrip", "mkv_id": uids[r.uid]})
            else:
                (before.setdefault(at["mkv_id"], []) if at else last).append(f"{n}:0")
            res.added.append({"lang": r.lang, "codec": "subrip", "forced": r.role == FORCED, "sdh": r.role == SDH, "count": sum(1 for c in r.cues if c[2].strip()), "doubt": len(r.doubt), "source": r.mkv_id})
        order = []
        for t in info.get("tracks", []):
            order += before.get(t["id"], []) + [instead.get(t["id"], f"0:{t['id']}")]
        order += last
        drop = ["--subtitle-tracks", "!" + ",".join(str(i) for i in sorted(instead))] if instead else []
        ctx.emit("ocr.add", n=len(good))
        _merge(ctx, res, [ctx.tools.mkvmerge, "-o", new, *drop, path, *files, "--track-order", ",".join(order)], new, info, sum(1 for t in info.get("tracks", []) if t["type"] == "subtitles") + len(good) - len(instead), out)
        if res.status == "changed":
            now = mkvmerge_info(ctx, out or path).get("tracks", [])
            for n, r in enumerate(good, 1):
                r.uid = now[order.index(f"{n}:0")].get("properties", {}).get("uid", 0) if len(now) == len(order) else 0
        return res
    except (ToolError, OSError) as e:
        res.status, res.reason, res.detail, res.added, res.removed = "failed", "mux_failed", str(e)[-300:], [], []
        return res
    finally:
        _remove(new)
        shutil.rmtree(tmp, ignore_errors=True)
