"""What is done with a film after it was put together, and the same repairs for a film that is finished already: a fallback AC-3,
forced captions, ASS to SRT, empty and duplicate subtitles, cleaning, conventions, the check of the result. Everything works in
place on the given file, so the caller gives it an unfinished copy, never a source."""
import os
from dataclasses import asdict, dataclass, field

from . import clean as cleaning
from . import fallback as fallbacks
from . import ocr, subs_fix, tags
from .mux import MIN_OUTPUT, MuxError
from .probe import mkvmerge_info, probe_tracks

FALLBACKS = {"ac3_640": ("ac3", "640k"), "eac3_480": ("eac3", "480k"), "ac3_448": ("ac3", "448k")}
STEPS = ("fallback", "forced", "text", "ass", "empty", "dedup", "clean", "style")


@dataclass
class Finish:
    """fallback: "" or a key of FALLBACKS. forced: language of the captions to take out of PGS ("" = no). text: languages whose picture
    subtitles are read and added as text, ["*"] = all it can read; texts: what was read before (files of ocr.save), text_to: folder where
    that is kept when it is read now. order, names, clear_default, clear_title: conventions (cleaning.Style); locked = the order, names and
    flags come from the plan and stay as they are."""
    fallback: str = ""
    fallback_name: str = ""          # "" = by the codec and bit rate
    forced: str = ""
    text: list = None
    texts: list = None
    text_to: str = ""
    ass: bool = False
    remove_fonts: bool = True
    empty: bool = False
    dedup: bool = False
    ads: bool = False                # separate subtitles without the adverts of the pages they come from
    clean: bool = False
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


def _fallback(ctx, path, opt):
    tracks, info = probe_tracks(ctx, path), mkvmerge_info(ctx, path)
    specs = fallback_specs(tracks, info, opt.fallback, opt.fallback_name)
    if not specs:
        return {"status": "nothing"}
    fallbacks.add_tracks(ctx, path, specs, path, clear_default=opt.clear_default and not opt.locked)
    return {"status": "changed", "added": [{"lang": s.track["lang_raw"], "source": s.track.get("codec", ""), "codec": s.codec, "rate": s.bitrate} for s in specs]}


def _subs(r):
    return {"status": r.status, "reason": r.reason, "detail": r.detail, "removed": len(r.removed), "added": len(r.added)}


def _text(ctx, path, opt):
    """Picture subtitles read and added as text. Those nothing could be read from are said, they do not stop anything."""
    if opt.texts:
        got = [ocr.load(p) for p in opt.texts]
    else:
        subs = probe_tracks(ctx, path, estimate=False)["subs"]
        tracks = ocr.wanted(subs, None if "*" in opt.text else opt.text)
        if not tracks:
            return {"status": "nothing"}
        with ctx.span(0.0, 0.7):
            got = ocr.read_tracks(ctx, path, tracks, others=subs)
    r = ocr.add(ctx, path, got)
    if r.status == "changed" and opt.text_to:                 # so that it can be put right later
        ocr.save_all(opt.text_to, got)
    return {**_subs(r), "added": r.added, "unread": [{"lang": x.lang, "why": x.status} for x in got if x.status in ("strange", "failed")]}


def _clean(ctx, path, opt, global_tags):
    r = cleaning.clean(ctx, path, title=opt.clear_title, tags=True, attachments=True, default_flags=opt.clear_default and not opt.locked, global_tags=global_tags)
    if not r.readable:
        return {"status": "failed", "reason": "probe_failed"}
    if r.error:
        return {"status": "failed", "reason": "propedit", "detail": r.error[-200:]}
    return {"status": "changed" if r.changed or r.pictures else "unchanged", "title": r.title or "", "tags": r.tags_dropped if r.tags_cleaned else 0,
            "attachments": r.attachments, "pictures": len(r.pictures), "defaults": r.defaults}


def _style(ctx, path, opt):
    if opt.locked:
        s = cleaning.Style(clear_title=opt.clear_title)
    else:
        s = cleaning.Style(order=opt.order, names=opt.names, clear_title=opt.clear_title, clear_default=opt.clear_default)
    r = cleaning.apply_style(ctx, path, s)
    if not r.readable:
        return {"status": "failed", "reason": "probe_failed"}
    return {"status": "changed" if r.reordered or r.names or r.defaults else "unchanged", "reordered": bool(r.reordered), "names": r.names, "defaults": r.defaults}


def run(ctx, path, opt, expected_duration=None, expect_audio=True, source_tags=None, origins=None):
    """Runs the chosen steps in the order of the desktop app. source_tags (tags.read of the good film) and origins (tags.Origin of the
    sound and the subtitles): the global tags of the result are made from them; without origins the tags are only cleaned."""
    r = Finished()
    steps = [(k, fn) for k, on, fn in (
        ("fallback", bool(opt.fallback), lambda: _fallback(ctx, path, opt)),
        ("forced", bool(opt.forced), lambda: _subs(subs_fix.add_forced(ctx, path, opt.forced, clear_default=opt.clear_default and not opt.locked))),
        ("text", bool(opt.text or opt.texts), lambda: _text(ctx, path, opt)),
        ("ass", opt.ass, lambda: _subs(subs_fix.ass_to_srt(ctx, path, remove_fonts=opt.remove_fonts))),
        ("empty", opt.empty, lambda: _subs(subs_fix.drop_empty(ctx, path))),
        ("dedup", opt.dedup, lambda: _subs(subs_fix.dedup(ctx, path))),
    ) if on]
    wanted = tags.result_tags(source_tags, *origins, filtered=opt.clean) if origins else None
    if origins and wanted is None:
        r.warnings.append({"code": "tags_unreadable"})
    if opt.clean:
        steps.append(("clean", lambda: _clean(ctx, path, opt, wanted)))
    elif wanted is not None:
        steps.append(("tags", lambda: {"status": "changed" if tags.write_global(ctx, path, wanted) else "failed"}))
    if opt.style:
        steps.append(("style", lambda: _style(ctx, path, opt)))
    for n, (k, fn) in enumerate(steps):
        ctx.check()
        ctx.emit("finish.step", step=k)
        with ctx.span(n / len(steps), (n + 1) / len(steps)):
            r.done.append({"step": k, **fn()})
        ctx.progress((n + 1) / len(steps))
    if opt.check:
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
