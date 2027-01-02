"""What is done with a film after it was put together, and the same repairs for a film that is finished already: a fallback AC-3,
forced captions, ASS to SRT, empty and duplicate subtitles, cleaning, conventions, the check of the result. Everything works in
place on the given file, so the caller gives it an unfinished copy, never a source – or the name of a copy that does not exist yet
and the film it is to be made from: the first step that changes something makes it, so the film is not written twice."""
import os
from dataclasses import asdict, dataclass, field

from . import clean as cleaning
from . import fallback as fallbacks
from . import ocr, subs_fix, tags
from .mux import MIN_OUTPUT, MuxError
from .probe import mkvmerge_info, probe_tracks

FALLBACKS = {"ac3_640": ("ac3", "640k"), "eac3_480": ("eac3", "480k"), "ac3_448": ("ac3", "448k")}
STEPS = ("fallback", "forced", "text", "ass", "empty", "dedup", "mark", "clean", "style")
AC3_CHANNELS = 6                 # neither AC-3 nor E-AC-3 gets more here; what has more is mixed down
LAYOUTS = {1: "1.0", 2: "2.0", 3: "2.1", 4: "4.0", 5: "4.1", 6: "5.1"}


@dataclass
class Finish:
    """fallback: "" or a key of FALLBACKS. ac3: the same with all its choices, {"codec": ac3 | eac3, "rate" (more than two channels), "rate2" (stereo), "channels"
    (at most), "name" (None = by the format, "" = without one), "tracks": [FFprobe indexes] or None = languages without AC-3}; a track chosen by a person gets a new one
    whatever else its language has. mark: [{"idx", "role": comment | ad | main}], the labels of audio tracks put right. forced: language of the captions to take out
    of PGS, or a list of them, ["*"] = all ("" = no). text: languages whose picture subtitles are read and added as text, ["*"] = all it can read; texts: what was read
    before (files of ocr.save), text_to: folder where that is kept when it is read now. order, names, clear_default, clear_title: conventions (cleaning.Style);
    locked = the order, names and flags come from the plan and stay as they are."""
    fallback: str = ""
    fallback_name: str = ""          # "" = by the codec and bit rate
    ac3: dict = None
    mark: list = None
    forced: str = ""                 # or a list
    text: list = None
    texts: list = None
    text_to: str = ""
    ass: bool = False
    remove_fonts: bool = True
    empty: bool = False
    dedup: bool = False
    ads: bool = False                # separate subtitles without the adverts of the pages they come from
    clean: bool = False
    clean_tags: bool = True          # what the cleaning takes away besides the title (clear_title)
    clean_attachments: bool = True   # also pictures stored as video
    style: bool = False
    order: list = None
    names: str = cleaning.NAMES_KEEP
    clear_default: bool = False
    clear_title: bool = True
    locked: bool = False
    check: bool = True


@dataclass
class Finished:
    """done: [{"step", "status": changed | unchanged | nothing | failed, …numbers}]. problem: the check of the result refused it."""
    done: list = field(default_factory=list)
    problem: str = ""
    detail: str = ""
    warnings: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @property
    def changed(self):
        return any(d["status"] == "changed" for d in self.done)


def fallback_specs(tracks, info, mode, name=""):
    """What a fallback would be made of: [fallback.Spec], at most one per language and only where the language has no AC-3 yet."""
    codec, rate = FALLBACKS[mode]
    out = []
    for a in fallbacks.candidates(tracks.get("audio", []), info):
        ch = min(6, int(a.get("channels", 6) or 6))
        r = "256k" if ch <= 2 else rate
        out.append(fallbacks.Spec(a, codec, r, ch, name or f"Compatibility {'DD+' if codec == 'eac3' else 'DD'} {r[:-1]}kbps"))
    return out


def chosen_specs(tracks, info, way):
    """The same by Finish.ac3. A chosen track that is not there any more is an error: the numbers belong to another film."""
    audio, want = tracks.get("audio", []), way.get("tracks")
    if way.get("codec") not in fallbacks.EXT or want is not None and not set(want) <= {a["idx"] for a in audio}:
        raise MuxError("track_map", str(want))
    out = []
    for a in fallbacks.candidates(audio, info) if want is None else [a for a in audio if a["idx"] in want]:
        ch = max(1, min(int(a.get("channels") or 2), int(way.get("channels") or AC3_CHANNELS), AC3_CHANNELS))
        rate = way.get("rate2") or "256k" if ch <= 2 else way.get("rate") or "640k"
        name = way.get("name")
        if name is None:
            name = f"{'E-AC-3' if way['codec'] == 'eac3' else 'AC-3'} {LAYOUTS.get(ch, ch)} {rate.rstrip('k')} kb/s"
        out.append(fallbacks.Spec(a, way["codec"], rate, ch, name))
    return out


def _specs(tracks, info, opt):
    return chosen_specs(tracks, info, opt.ac3) if opt.ac3 else fallback_specs(tracks, info, opt.fallback, opt.fallback_name)


def _brief(s):
    return {"lang": s.track["lang_raw"], "source": s.track.get("codec", ""), "codec": s.codec, "rate": s.bitrate}


def ahead(ctx, job, opt, tmp):
    """The new AC-3 tracks of a film that is still to be put together become tracks of its job (mux.Job), so the film is written once and
    not again for them. Tracks chosen by a person are left to run(), their numbers are those of a finished film. Returns what was added,
    for run(added=…)."""
    if not (opt.ac3 or opt.fallback) or (opt.ac3 or {}).get("tracks") is not None:
        return []
    return [_brief(s) for s in fallbacks.ahead(ctx, job, lambda tracks, info: _specs(tracks, info, opt), tmp)]


def _fallback(ctx, film, out, opt, added=()):
    """added: what the film got when it was put together (ahead). Whatever is missing is added now."""
    specs = _specs(probe_tracks(ctx, film), mkvmerge_info(ctx, film), opt)
    if specs:
        fallbacks.add_tracks(ctx, film, specs, out)
    new = [*added, *(_brief(s) for s in specs)]
    return {"status": "changed", "added": new} if new else {"status": "nothing"}


def _subs(r):
    return {"status": r.status, "reason": r.reason, "detail": r.detail, "removed": len(r.removed), "added": len(r.added)}


def _forced(ctx, film, out, opt):
    """Forced captions of one language, or of several one after another. "*": of every language that has no forced track of any kind."""
    first, langs = film, [opt.forced] if isinstance(opt.forced, str) else list(opt.forced)
    if "*" in langs:
        subs = probe_tracks(ctx, film, estimate=False)["subs"]
        own = {s["lang_raw"] for s in subs if s["forced"]}
        langs = list(dict.fromkeys(s["lang_raw"] for s in subs if s["codec"] == "hdmv_pgs_subtitle" and s["lang_raw"] not in own))
    got = []
    for n, lang in enumerate(langs):
        with ctx.span(n / len(langs), (n + 1) / len(langs)):
            got.append((lang, subs_fix.add_forced(ctx, film, lang, clear_default=opt.clear_default and not opt.locked, out=out)))
        film = out if got[-1][1].status == "changed" else film
    made = [(lang, r) for lang, r in got if r.status == "changed"]
    bad = next((r for _, r in got if r.status == "failed"), None)
    if bad:
        return _subs(bad)
    return {**_subs(made[0][1] if made else got[0][1] if got else subs_fix.Result(first, "forced")), "added": sum(len(r.added) for _, r in made), "langs": [lang for lang, _ in made]}


def _text(ctx, film, out, opt):
    """Picture subtitles read and added as text. Those nothing could be read from are said, they do not stop anything."""
    if opt.texts:
        got = [ocr.load(p) for p in opt.texts]
    else:
        subs = probe_tracks(ctx, film, estimate=False)["subs"]
        tracks = ocr.wanted(subs, None if "*" in opt.text else opt.text)
        if not tracks:
            return {"status": "nothing"}
        with ctx.span(0.0, 0.7):
            got = ocr.read_tracks(ctx, film, tracks, others=subs)
    r = ocr.add(ctx, film, got, out)
    if r.status == "changed" and opt.text_to:                 # so that it can be put right later
        ocr.save_all(opt.text_to, got)
    return {**_subs(r), "added": r.added, "unread": [{"lang": x.lang, "why": x.status} for x in got if x.status in ("strange", "failed")]}


def _clean(ctx, film, out, opt, global_tags):
    r = cleaning.clean(ctx, film, title=opt.clear_title, tags=opt.clean_tags, attachments=opt.clean_attachments, default_flags=opt.clear_default and not opt.locked,
                       global_tags=global_tags, out=out)
    if not r.readable:
        return {"status": "failed", "reason": "probe_failed"}
    if r.error:
        return {"status": "failed", "reason": "propedit", "detail": r.error[-200:]}
    return {"status": "changed" if r.changed or r.pictures else "unchanged", "title": r.title or "", "tags": r.tags_dropped if r.tags_cleaned else 0,
            "attachments": r.attachments, "pictures": len(r.pictures), "defaults": r.defaults}


def _mark(ctx, film, out, opt):
    n = cleaning.mark(ctx, film, opt.mark, out)
    return {"status": "changed" if n else "unchanged", "marked": n}


def _style(ctx, film, out, opt):
    if opt.locked:
        s = cleaning.Style(clear_title=opt.clear_title)
    else:
        s = cleaning.Style(order=opt.order, names=opt.names, clear_title=opt.clear_title, clear_default=opt.clear_default)
    r = cleaning.apply_style(ctx, film, s, out)
    if not r.readable:
        return {"status": "failed", "reason": "probe_failed"}
    return {"status": "changed" if r.reordered or r.names or r.defaults else "unchanged", "reordered": bool(r.reordered), "names": r.names, "defaults": r.defaults}


def run(ctx, path, opt, expected_duration=None, expect_audio=True, source_tags=None, origins=None, source=None, added=()):
    """Runs the chosen steps in the order of the desktop app. source_tags (tags.read of the good film) and origins (tags.Origin of the
    sound and the subtitles): the global tags of the result are made from them; without origins the tags are only cleaned.
    source: the film path is to be made from. The first step that changes something writes path; when none does, there is no path.
    added: the result of ahead()."""
    r = Finished()

    def film():
        return path if source is None or os.path.exists(path) else source
    steps = [(k, fn) for k, on, fn in (
        ("fallback", bool(opt.fallback or opt.ac3), lambda: _fallback(ctx, film(), path, opt, added)),
        ("forced", bool(opt.forced), lambda: _forced(ctx, film(), path, opt)),
        ("text", bool(opt.text or opt.texts), lambda: _text(ctx, film(), path, opt)),
        ("ass", opt.ass, lambda: _subs(subs_fix.ass_to_srt(ctx, film(), remove_fonts=opt.remove_fonts, out=path))),
        ("empty", opt.empty, lambda: _subs(subs_fix.drop_empty(ctx, film(), path))),
        ("dedup", opt.dedup, lambda: _subs(subs_fix.dedup(ctx, film(), path))),
        ("mark", bool(opt.mark), lambda: _mark(ctx, film(), path, opt)),
    ) if on]
    wanted = tags.result_tags(source_tags, *origins, filtered=opt.clean) if origins else None
    if origins and wanted is None:
        r.warnings.append({"code": "tags_unreadable"})
    if opt.clean:
        steps.append(("clean", lambda: _clean(ctx, film(), path, opt, wanted)))
    elif wanted is not None:
        steps.append(("tags", lambda: {"status": "changed" if tags.write_global(ctx, path, wanted) else "failed"}))
    if opt.style:
        steps.append(("style", lambda: _style(ctx, film(), path, opt)))
    for n, (k, fn) in enumerate(steps):
        ctx.check()
        ctx.emit("finish.step", step=k)
        with ctx.span(n / len(steps), (n + 1) / len(steps)):
            r.done.append({"step": k, **fn()})
        ctx.progress((n + 1) / len(steps))
    if opt.check and film() == path:
        c = cleaning.check(ctx, path, expected_duration=expected_duration, expect_audio=expect_audio)
        if not c.ok:
            r.problem, r.detail = c.problem, c.detail
        if c.pictures:
            r.warnings.append({"code": "picture_track", "n": c.pictures})
        if c.duration_differs:
            r.warnings.append({"code": "duration", "seconds": round(c.difference, 1)})
        r.warnings += [{"code": "late", "idx": t.idx, "lang": t.lang, "ms": t.first_ms} for t in c.late]
    return r


def make_copy(ctx, src, out, drop_audio=(), drop_subs=()):
    """A working copy next to the film: the same tracks without the ones that go away (mkvmerge, lossless)."""
    options = []
    for opt, ids in (("--audio-tracks", drop_audio), ("--subtitle-tracks", drop_subs)):
        if ids:
            options += [opt, "!" + ",".join(str(i) for i in sorted(set(ids)))]
    ctx.run([ctx.tools.mkvmerge, "-o", out] + options + [src], tick=ctx.watch_output(out, os.path.getsize(src)))
    if not os.path.exists(out) or os.path.getsize(out) < MIN_OUTPUT:
        raise MuxError("no_output", out)
    return out
