"""Command line of the core. Output is always JSON (also on error).

  python -m trackforge_core probe FILE...
  python -m trackforge_core roles PATH... [--no-audio] [--no-recursive]
  python -m trackforge_core subs PATH... [--no-recursive]
  python -m trackforge_core ocr PATH... [--langs cze,eng] [--srt DIR] [--no-recursive]
  python -m trackforge_core solve GOOD BAD [--ref-good IDX --ref-bad IDX] [--points 10] [--mode classic|envelope|optical]
                                 [--rule anchors|legacy] [--add IDX ...] [--keep-good IDX ...] [--no-fps]
  python -m trackforge_core verify GOOD BAD --tempo T --delay D [--ref-good IDX --ref-bad IDX] [--mode classic|envelope]
                                 [--rule anchors|legacy] [--add IDX ...] [--keep-good IDX ...]
  python -m trackforge_core map GOOD BAD [--ref-good IDX --ref-bad IDX] [--add IDX ...] [--no-picture] [--no-fps]
  python -m trackforge_core own PATH... [--langs cze,slo] [--limit 120] [--quick] [--no-recursive]
  python -m trackforge_core pair FILM... --with FILE... [--langs cze,slo]
  python -m trackforge_core quality PATH... [--no-recursive]
  python -m trackforge_core health PATH... [--how quick|read|decode] [--no-recursive]
  python -m trackforge_core dts scan PATH... [--no-recursive] [--report DIR]
  python -m trackforge_core dts verify PATH... [--no-recursive]
  python -m trackforge_core dts merge PATH... [--in-place] [--no-recursive] [--suffix .dts_slouceno] [--accept-shifted]
  python -m trackforge_core tools status
  python -m trackforge_core tools install [--file ARCHIVE]

Only `dts merge` writes to films: a new file next to the original, or with --in-place the original is replaced after the
full check passed. `tools install` writes only into the folder of the tool set, `ocr --srt` only SRT files into the given folder. Everything else
only reads. When the separate core has the same sound as DTS-HD at another time, it
is removed only with --accept-shifted, otherwise the file waits (status "waiting", nothing is written). DTS-HD is never
moved. Another track of the same language (the control track) is measured against both as information.

Exit code 0 = the command ran (the result, including a refusal, is in the JSON), 1 = error (also a file or folder
that does not exist: code not_found), 2 = wrong arguments, 130 = cancelled. Tools: --ffmpeg, --ffprobe, --mkvmerge,
--mkvextract, --mkvpropedit, otherwise the tool set of this version when it is installed (`tools install`), otherwise PATH;
--tools set|path allows only one of them. The field "tools" of the JSON says which tools were used.
"""
import argparse
import json
import os
import signal as _signal
import sys
import threading

from . import SCHEMA, __version__
from . import toolset
from .context import Cancelled, Ctx, ToolError

_stop = threading.Event()


def _out(obj, args):
    text = json.dumps(obj, ensure_ascii=False, indent=1 if getattr(args, "pretty", False) else None, default=str)
    if getattr(args, "out", None):
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        try:
            sys.stdout.buffer.write((text + "\n").encode("utf-8"))
            sys.stdout.flush()
        except AttributeError:
            print(text)


def _progress_printer(enabled):
    if not enabled:
        return None
    last = [-1]

    def _p(x):
        pct = int(x * 100)
        if pct != last[0]:
            last[0] = pct
            sys.stderr.write(f"\r{pct:3d} %")
            sys.stderr.flush()
    return _p


def _step_printer(args):
    """With --progress also what is being done, a line for every step."""
    if not args.progress:
        return None
    from .texts import step_text

    def _s(ev):
        if ev.get("code") in ("dts.merge.start", "gap.start"):
            sys.stderr.write(f"\r{os.path.basename(ev['path'])}\n")
        elif step_text(ev, args.lang):
            sys.stderr.write(f"\r   {step_text(ev, args.lang)}\n")
        else:
            return
        sys.stderr.flush()
    return _s


def _ctx(args, collect=True):
    tools, st = toolset.find_tools(args.tools_dir, mode=args.tools, ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
                                   mkvmerge=args.mkvmerge, mkvextract=args.mkvextract, mkvpropedit=args.mkvpropedit)
    args.used_tools = toolset.describe(tools, st)
    return Ctx(tools=tools, cancel=_stop.is_set, progress=_progress_printer(args.progress), collect=collect,
               on_event=_step_printer(args), temp_dir=args.temp, workers=args.workers)


def _base(command):
    return {"tool": "trackforge_core", "version": __version__, "schema": SCHEMA, "command": command, "ok": True}


def _paths(args):
    """Every file or folder given on the command line (they must exist – a missing one is an error, not an empty result)."""
    out = [p for k in ("files", "paths", "films") for p in getattr(args, k, None) or []]
    out += [v for v in (getattr(args, "good", None), getattr(args, "bad", None)) if v]
    return out


# ---------------------------------------------------------------------------------------------------
def cmd_tools(args):
    """The tool set of this version: state, or download / import + check + trial start + switch."""
    from .texts import toolset_step
    out = _base("tools " + args.tools_cmd)
    if args.tools_cmd == "status":
        out["toolset"] = toolset.status(args.tools_dir).to_dict()
        return out
    show = _progress_printer(args.progress)

    def step(code):
        if args.progress:
            sys.stderr.write(f"\r{toolset_step(code, args.lang)}\n")
    out["toolset"] = toolset.install(args.tools_dir, archive=args.file, cancel=_stop.is_set, progress=show,
                                     on_step=step).to_dict()
    return out


def cmd_probe(args, ctx):
    from .probe import get_duration, probe_tracks
    files = []
    for f in args.files:
        tt = probe_tracks(ctx, f)
        try:
            dur = get_duration(ctx, f)
        except Exception:
            dur = None
        files.append({"path": f, "duration": dur, **tt})
    res = _base("probe")
    res["files"] = files
    return res


def cmd_roles(args, ctx):
    from .dts import list_media
    from .roles import analyze_file
    from .texts import confidence_text, reason_text, role_text
    files = []
    for f in list_media(args.paths, recursive=not args.no_recursive):
        tracks, res, dur = analyze_file(ctx, f, use_audio=not args.no_audio)
        out_t = []
        for a in tracks:
            r = res.get(a["idx"])
            item = {"idx": a["idx"], "mkv_id": a["mkv_id"], "lang": a["lang_raw"], "codec": a.get("codec", ""),
                    "channels": a.get("channels"), "title": a.get("title_raw", "")}
            if r:
                item.update(role=r["role"], label_role=r["label"], audio_role=r["audio"], confidence=r["confidence"],
                            mismatch=r["mismatch"], propose_remove=r["propose"], reason=r["reason"],
                            audio_reason=r["audio_reason"], metrics=r["metrics"],
                            text=f"{role_text(r['role'], args.lang)} ({confidence_text(r['confidence'], args.lang)}): "
                                 f"{reason_text(r, args.lang)}")
            out_t.append(item)
        files.append({"path": f, "duration": dur, "tracks": out_t,
                      "note": None if len(tracks) >= 2 else "fewer_than_two_audio_tracks"})
    out = _base("roles")
    out["files"] = files
    return out


def cmd_subs(args, ctx):
    from .dts import list_media
    from .subs import scan_file
    from .texts import subs_confidence_text, subs_forced_text, subs_reason_text, subs_role_text
    out = _base("subs")
    out["files"] = []
    paths = list_media(args.paths, recursive=not args.no_recursive)
    for n, f in enumerate(paths):
        with ctx.span(n / len(paths), (n + 1) / len(paths)):
            tracks, res = scan_file(ctx, f)
        items = []
        for t in tracks:
            r = res[t["idx"]]
            r.pop("file")                                  # it was in a temporary folder
            text = f"{subs_role_text(r['role'], args.lang)} ({subs_confidence_text(r['confidence'], args.lang)}): {subs_reason_text(r, args.lang)}"
            items.append(dict(t, **r, text=text, forced_text=subs_forced_text(r, args.lang)))
        out["files"].append({"path": f, "tracks": items})
    return out


def cmd_ocr(args, ctx):
    """Picture subtitles as text: of films (the tracks worth reading), or of .sup and .idx files. Writes only the SRT files into --srt."""
    from . import ocr
    from .dts import list_media
    from .probe import probe_tracks
    langs = [x.strip() for x in args.langs.split(",") if x.strip()] or None
    single = [p for p in args.paths if p.lower().endswith((".sup", ".idx"))]
    films = [p for p in args.paths if p not in single]
    todo = [(p, None) for p in single] + [(p, True) for p in (list_media(films, recursive=not args.no_recursive) if films else [])]
    out = _base("ocr")
    out["files"] = []
    if args.srt:
        os.makedirs(args.srt, exist_ok=True)
    for n, (f, film) in enumerate(todo):
        ctx.check()
        row = {"path": f, "error": None, "tracks": []}
        try:
            with ctx.span(n / len(todo), (n + 1) / len(todo)):
                if film:
                    subs = probe_tracks(ctx, f, estimate=False)["subs"]
                    tracks = ocr.wanted(subs, langs)
                    got = ocr.read_tracks(ctx, f, tracks, others=subs) if tracks else []
                else:
                    got = [ocr.read_file(ctx, f, langs[0] if langs else "und")]
            for r in got:
                t = {**r.brief(), "doubtful": [{"start": r.cues[i][0], "text": r.cues[i][2], "sure": r.cues[i][3]} for i in r.doubt], "srt": None}
                if args.srt and r.cues:
                    name = os.path.splitext(os.path.basename(f))[0] + (f".{r.idx}.{r.lang}" + (f".{r.role}" if r.role != ocr.FULL else "") if film else "") + ".srt"
                    t["srt"] = os.path.join(args.srt, name)
                    ocr.write_srt(t["srt"], r)
                row["tracks"].append(t)
        except (ToolError, OSError, ValueError, RuntimeError) as e:
            row["error"] = str(e)[:300]
        out["files"].append(row)
    return out


def _pair(args, ctx):
    from .probe import auto_pick_reference_pair, get_duration, probe_tracks
    from .recording import is_recording
    from .sync import added_pairs, track_of
    if is_recording(ctx, args.good) or is_recording(ctx, args.bad):
        raise ValueError("recording")                      # its clock is not the one of mkvmerge: first an MKV has to be made of it
    tg, tb = probe_tracks(ctx, args.good), probe_tracks(ctx, args.bad)
    if not tg["audio"] or not tb["audio"]:
        raise ValueError("no_audio_tracks")
    if args.ref_good is None or args.ref_bad is None:
        gi, bi = auto_pick_reference_pair(tg["audio"], tb["audio"])
        ga, ba = tg["audio"][gi], tb["audio"][bi]
    else:
        ga = next((a for a in tg["audio"] if a["idx"] == args.ref_good), None)
        ba = next((a for a in tb["audio"] if a["idx"] == args.ref_bad), None)
        if ga is None or ba is None:
            raise ValueError("reference_track_not_found")
    good, bad = track_of(args.good, ga), track_of(args.bad, ba)
    # Tracks added from the dub file (checked after the sync was found) and tracks kept from the good file
    add = [a for a in tb["audio"] if a["idx"] in set(args.add or [])]
    if len(add) != len(set(args.add or [])):
        raise ValueError("added_track_not_found")
    keep = tg["audio"] if args.keep_good is None else [a for a in tg["audio"] if a["idx"] in set(args.keep_good)]
    added = added_pairs(args.good, args.bad, keep, add)
    return good, bad, get_duration(ctx, args.good), get_duration(ctx, args.bad), added


def _rule(args):
    from .verify import RULE_ANCHORS, RULE_LEGACY
    return RULE_LEGACY if args.rule == "legacy" else RULE_ANCHORS


def _added_json(added):
    return [{"idx": t.idx, "lang": t.lang, "same_lang_good": s.idx if s is not None else None} for t, s in added]


def cmd_solve(args, ctx):
    from .probe import get_video_fps
    from .sync import SolveOptions, solve_sync
    good, bad, dur_g, dur_b, added = _pair(args, ctx)
    fps = None if args.no_fps else (get_video_fps(ctx, args.good), get_video_fps(ctx, args.bad))
    sol = solve_sync(ctx, good, bad, dur_g, dur_b, SolveOptions(points=args.points, mode=args.mode, rule=_rule(args)),
                     fps=fps, added=added)
    if args.repair:
        from .repair import repair_added
        os.makedirs(args.repair, exist_ok=True)
        repair_added(ctx, sol, good, bad, added, dur_g, dur_b, args.repair)
    out = _base("solve")
    out["pair"] = {"good": good.idx, "bad": bad.idx, "lang": good.lang, "lang_bad": bad.lang}
    out["rule"] = _rule(args).name
    out["fps"] = {"good": fps[0], "bad": fps[1]} if fps else None
    out["added"] = _added_json(added)
    out.update(sol.to_dict())
    out["events"] = ctx.events
    return out


def cmd_verify(args, ctx):
    from .added import judge, replaced
    from .measure import Model
    from .verify import reference_check, verify
    good, bad, dur_g, dur_b, added = _pair(args, ctx)
    rule = _rule(args)
    model = Model(args.tempo, args.delay)
    ver = verify(ctx, model, [reference_check(good, bad, args.mode == "envelope", rule)], dur_g, dur_b)
    tracks = []
    for trk, same in added:
        if (trk.path, trk.idx) != (bad.path, bad.idx):
            res, checks = judge(ctx, good, bad, trk, same, model, dur_g, dur_b, own=ver.passed)
            replaced(checks, res)
            tracks.append(res.to_dict())
            ver.checks += checks
            ver.passed = ver.passed and res.ok and not res.extra       # the given delay itself is what is verified here
    out = _base("verify")
    out["pair"] = {"good": good.idx, "bad": bad.idx, "lang": good.lang, "lang_bad": bad.lang}
    out["rule"] = rule.name
    out["added"] = _added_json(added)
    out["model"] = {"tempo": args.tempo, "delay": args.delay}
    out.update(ver.to_dict())
    out["added_tracks"] = tracks
    out["events"] = ctx.events
    return out


def cmd_map(args, ctx):
    """Where every part of the good film is in the dub: both films are read from the beginning to the end, nothing is written."""
    from . import parts
    from .probe import get_video_fps
    from .texts import map_reason_text, map_text
    good, bad, _dur_g, _dur_b, added = _pair(args, ctx)
    fps = (None, None) if args.no_fps else (get_video_fps(ctx, args.good), get_video_fps(ctx, args.bad))
    found = parts.measure(ctx, good, bad, [t for t, _same in added] or [bad], fps, picture=not args.no_picture)
    out = _base("map")
    out["pair"] = {"good": good.idx, "bad": bad.idx, "lang": good.lang, "lang_bad": bad.lang}
    out["fps"] = {"good": fps[0], "bad": fps[1]} if fps[0] else None
    out["tracks"] = [{**x, "text": map_text(x["map"], args.lang, x["via"]), "reason_text": map_reason_text(x["message"], args.lang) if x["message"] else ""} for x in found]
    out["events"] = ctx.events
    return out


def cmd_pair(args, ctx):
    """Which file with a dub belongs to which film."""
    import tempfile

    from .alike import match_files
    out = _base("pair")
    with tempfile.TemporaryDirectory(prefix="tf_pair_", dir=ctx.temp_dir) as tmp:
        out.update(match_files(ctx, args.films, args.files, tmp, [x.strip() for x in args.langs.split(",") if x.strip()]))
    out["events"] = ctx.events
    return out


def cmd_quality(args, ctx):
    """What is heard in every audio track of the files."""
    from . import quality
    from .dts import list_media
    from .measure import Track
    from .probe import get_duration, probe_tracks
    from .texts import quality_text
    out = _base("quality")
    out["files"] = []
    for f in list_media(args.paths, recursive=not args.no_recursive):
        ctx.check()
        row = {"path": f, "error": None, "tracks": []}
        try:
            seconds = get_duration(ctx, f)
            for t in probe_tracks(ctx, f, estimate=False)["audio"]:
                q = quality.measure(ctx, Track(f, t["idx"], int(t["channels"] or 0), t["lang_raw"]), seconds)
                row["tracks"].append({"track": t["idx"], "lang": t["lang_raw"], "codec": t["codec"], **(q or {}), "grade": quality.grade(q), "score": quality.score(q), "text": quality_text(q, args.lang)})
        except (ToolError, OSError, ValueError, RuntimeError) as e:
            row["error"] = str(e)[:300]
        out["files"].append(row)
    return out


def cmd_health(args, ctx):
    """Are the files whole? Only reads."""
    from . import health
    from .dts import list_media
    from .texts import health_texts
    out = _base("health")
    out["files"] = []
    files = list_media(args.paths, recursive=not args.no_recursive)
    for n, f in enumerate(files):
        ctx.check()
        try:
            with ctx.span(n / len(files), (n + 1) / len(files)):
                r = health.examine(ctx, f, args.how).to_dict()
            out["files"].append({"path": f, "error": None, **r, "texts": health_texts(r, args.lang)})
        except (ToolError, OSError, ValueError, RuntimeError) as e:
            out["files"].append({"path": f, "error": str(e)[:300]})
    return out


def cmd_own(args, ctx):
    """Does the dub of finished films fit the original next to it? Only reads; a file that cannot be read is in the result."""
    from . import own
    from .dts import list_media
    from .texts import map_reason_text, own_text
    langs = [x.strip() for x in args.langs.split(",") if x.strip()] or [own.ALL]
    out = _base("own")
    out["files"] = []
    for f in list_media(args.paths, recursive=not args.no_recursive):
        ctx.check()
        row = {"path": f, "error": None}
        try:
            r = own.check(ctx, f, langs, args.limit / 1000, whole=not args.quick)
            row.update(ref=r["ref"], lang=r["lang"], tag=own.said_before(ctx, f), tracks=[
                {**t, "text": own_text(t, args.lang), "reason_text": map_reason_text(t["message"], args.lang) if t["message"] else ""} for t in r["tracks"]])
        except (ToolError, OSError, ValueError, RuntimeError) as e:
            row["error"] = str(e)[:300]
        out["files"].append(row)
    out["events"] = ctx.events
    return out


def cmd_dts(args, ctx):
    from . import dts
    if args.dts_cmd == "scan":
        rep = dts.scan(ctx, args.paths, recursive=not args.no_recursive, workers=args.workers or 4)
        out = _base("dts scan")
        out["totals"] = rep["totals"]
        out["seconds"] = rep["seconds"]
        out["files"] = [f.to_dict() for f in rep["files"] if f.pairs or f.error or (args.all and True)]
        if args.report:
            out["report"] = dts.write_report(rep, args.report, roots=[p for p in args.paths if os.path.isdir(p)])
        return out
    if args.dts_cmd == "verify":
        out = _base("dts verify")
        files = []
        for f in dts.list_media(args.paths, recursive=not args.no_recursive):
            fs = dts.scan_file(ctx, f)
            item = {"path": f, "pairs": len(fs.pairs), "error": fs.error, "proof": [], "control": [], "proposals": [], "ok": None}
            if fs.pairs and not fs.error:
                try:
                    item["proof"], _hashes, streams = dts.prove(ctx, f, fs.pairs)
                    item["ok"] = all(p["ok"] for p in item["proof"])
                    for pr, cm in zip(fs.pairs, item["proof"]):
                        if cm.get("verdict") in dts.SHIFTED:
                            ctrl = dts.assess(ctx, f, streams, fs.duration, pr, cm, pairs=fs.pairs)
                            item["control"].append(ctrl)
                            item["proposals"].append(dts.proposal_of(streams, pr, cm, ctrl))
                except dts.DtsError as e:
                    item.update(ok=False, error=e.code, detail=e.detail)
            files.append(item)
        out["files"] = files
        return out
    rep = dts.merge(ctx, args.paths, in_place=args.in_place, recursive=not args.no_recursive, suffix=args.suffix,
                    workers=args.workers or 4, accept_shifted=bool(args.accept_shifted))
    out = _base("dts merge")
    out["scan_totals"] = rep["scan"]["totals"]
    out["totals"] = rep["totals"]
    out["results"] = [r.to_dict() for r in rep["results"]]
    return out


def cmd_gap(args, ctx):
    from . import gap
    if args.gap_cmd == "scan":
        rep = gap.scan(ctx, args.paths, recursive=not args.no_recursive, min_ms=round(args.min * 1000))
        out = _base("gap scan")
        out["totals"], out["seconds"] = rep["totals"], rep["seconds"]
        out["files"] = [f.to_dict() for f in rep["files"] if args.all or f.gaps or f.lost or f.error]
        return out
    from .dts import list_media
    results = []
    files = list_media(args.paths, recursive=not args.no_recursive)
    for n, f in enumerate(files, 1):
        ctx.check()
        s = gap.scan_file(ctx, f, round(args.min * 1000))
        if s.gaps or s.lost:
            with ctx.span((n - 1) / len(files), n / len(files)):
                results.append(gap.fix_file(ctx, f, in_place=args.in_place, suffix=args.suffix))
        elif s.error:
            results.append(gap.FixResult(f, reason="tool_failed", detail=s.error))
        ctx.progress(n / len(files))
    out = _base("gap fix")
    out["totals"] = {k: sum(1 for r in results if r.status == k) for k in ("fixed", "nothing", "refused", "error")}
    out["results"] = [r.to_dict() for r in results]
    return out


# ---------------------------------------------------------------------------------------------------
def build_parser():
    ap = argparse.ArgumentParser(prog="python -m trackforge_core", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"trackforge_core {__version__}")
    for t in ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract", "mkvpropedit"):
        ap.add_argument(f"--{t}", help=f"path to {t} (otherwise the tool set, otherwise PATH)")
    ap.add_argument("--tools", choices=("auto", "set", "path"), default="auto",
                    help="auto = the tool set when it is installed, otherwise PATH; set = only the set; path = never the set")
    ap.add_argument("--tools-dir", help=f"folder of the tool sets (otherwise {toolset.ENV_ROOT} or the user's data folder)")
    ap.add_argument("--lang", choices=("cs", "en"), default="cs", help="language of the text fields (codes stay the same)")
    ap.add_argument("--progress", action="store_true", help="progress in percent and the steps on stderr")
    ap.add_argument("--pretty", action="store_true", help="indented JSON")
    ap.add_argument("--out", help="write the JSON into a file instead of stdout")
    ap.add_argument("--temp", help="folder for temporary files")
    ap.add_argument("--workers", type=int, help="upper limit of parallel jobs")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="tracks of files as the desktop app sees them")
    p.add_argument("files", nargs="+")

    p = sub.add_parser("roles", help="commentary and audio description among audio tracks")
    p.add_argument("paths", nargs="+")
    p.add_argument("--no-audio", action="store_true", help="by labels only, without listening (fast)")
    p.add_argument("--no-recursive", action="store_true")

    p = sub.add_parser("subs", help="forced, SDH and commentary among subtitle tracks, forced captions inside PGS (reads whole files)")
    p.add_argument("paths", nargs="+")
    p.add_argument("--no-recursive", action="store_true")

    p = sub.add_parser("ocr", help="picture subtitles (Blu-ray, DVD) read as text, with the captions it is not sure of (reads whole films)")
    p.add_argument("paths", nargs="+", help="films, folders, .sup or .idx files")
    p.add_argument("--langs", default="", help="languages of a film (cze,eng; default: all it can read), or the language of a .sup / .idx file")
    p.add_argument("--srt", help="folder for the text as SRT files")
    p.add_argument("--no-recursive", action="store_true")

    for name, hlp in (("solve", "tempo and delay of a dub + verification (writes nothing)"),
                      ("verify", "verification of a given tempo and delay over the whole film")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("good", help="file with the best picture")
        p.add_argument("bad", help="file with the dub")
        p.add_argument("--ref-good", type=int, help="ffprobe index of the reference track in GOOD (default: automatic)")
        p.add_argument("--ref-bad", type=int, help="ffprobe index of the reference track in BAD (default: automatic)")
        p.add_argument("--rule", choices=("anchors", "legacy"), default="anchors",
                       help="verification: anchors (default since 0.35.0-dev.3) or legacy (8 windows of 40 s as before)")
        p.add_argument("--add", type=int, nargs="+", metavar="IDX",
                       help="ffprobe indexes of tracks in BAD that will be added (each is checked against GOOD)")
        p.add_argument("--keep-good", type=int, nargs="*", metavar="IDX",
                       help="ffprobe indexes of tracks kept from GOOD (a track of the same language is the counterpart "
                            "of an added track; default: all audio tracks of GOOD)")
        if name == "solve":
            p.add_argument("--points", type=int, default=10, choices=(5, 10, 15, 25))
            p.add_argument("--mode", choices=("classic", "envelope", "optical"), default="classic")
            p.add_argument("--repair", metavar="FOLDER",
                           help="an added AC-3 / E-AC-3 track that drifts or jumps is repaired without a loss into this folder (.mka)")
            p.add_argument("--no-fps", action="store_true",
                           help="do not use the frame rates of the videos (same rate = only 1:1)")
        else:
            p.add_argument("--tempo", type=float, required=True)
            p.add_argument("--delay", type=float, required=True, help="seconds, positive = delay the dub")
            p.add_argument("--mode", choices=("classic", "envelope"), default="classic")

    p = sub.add_parser("map", help="where every part of the film is in the dub: another cut, another speed, small steps (reads both films, writes nothing)")
    p.add_argument("good", help="file with the best picture")
    p.add_argument("bad", help="file with the dub")
    p.add_argument("--ref-good", type=int, help="ffprobe index of the reference track in GOOD (default: automatic)")
    p.add_argument("--ref-bad", type=int, help="ffprobe index of the reference track in BAD (default: automatic)")
    p.add_argument("--add", type=int, nargs="+", metavar="IDX", help="ffprobe indexes of tracks in BAD to look at (default: the reference track)")
    p.add_argument("--no-picture", action="store_true", help="only by sound; the exact places of the cuts are not looked for in the picture")
    p.add_argument("--no-fps", action="store_true", help="do not use the frame rates of the videos")
    p.set_defaults(keep_good=None)

    p = sub.add_parser("own", help="does the dub of finished films fit the original next to it? (reads, writes nothing)")
    p.add_argument("paths", nargs="+")
    p.add_argument("--langs", default="", help="languages of the dubs, for example cze,slo (default: every language but the one of the original)")
    p.add_argument("--limit", type=float, default=120, help="a dub further than this many ms from its place is off (default 120)")
    p.add_argument("--quick", action="store_true", help="only single places; an unclear dub is not read from the beginning to the end")
    p.add_argument("--no-recursive", action="store_true")

    p = sub.add_parser("pair", help="which files belong together, by their sound: episodes whose names say nothing (reads, writes nothing)")
    p.add_argument("films", nargs="+")
    p.add_argument("--with", dest="files", nargs="+", required=True, metavar="FILE", help="files with a dub")
    p.add_argument("--langs", default="", help="languages of the dubs, for example cze,slo")

    p = sub.add_parser("quality", help="how good the audio tracks really are: how high they reach, what is in their channels, noise (reads, writes nothing)")
    p.add_argument("paths", nargs="+")
    p.add_argument("--no-recursive", action="store_true")

    p = sub.add_parser("health", help="are the files whole? their headers, or every packet and the sound, or the picture as well (reads, writes nothing)")
    p.add_argument("paths", nargs="+")
    p.add_argument("--how", choices=["quick", "read", "decode"], default="quick", help="quick = headers, read = every packet and the sound, decode = also the picture (long)")
    p.add_argument("--no-recursive", action="store_true")

    p = sub.add_parser("dts", help="DTS core as a separate track next to DTS-HD")
    dsub = p.add_subparsers(dest="dts_cmd", required=True)
    q = dsub.add_parser("scan", help="analysis: how many files, how big, how much space is saved (reads headers only)")
    q.add_argument("paths", nargs="+")
    q.add_argument("--no-recursive", action="store_true")
    q.add_argument("--report", help="folder for dts_report.md / .csv / .json")
    q.add_argument("--all", action="store_true", help="list also files without a pair")
    q = dsub.add_parser("verify", help="full proof only, with the control track for a shifted core (reads, writes nothing)")
    q.add_argument("paths", nargs="+")
    q.add_argument("--no-recursive", action="store_true")
    q = dsub.add_parser("merge", help="remove the separate core after a full proof; new file or --in-place")
    q.add_argument("paths", nargs="+")
    q.add_argument("--no-recursive", action="store_true")
    q.add_argument("--in-place", action="store_true", help="replace the original after the check passed")
    q.add_argument("--suffix", default=".dts_slouceno", help="suffix of the new file (without --in-place)")
    q.add_argument("--accept-shifted", action="store_true",
                   help="remove also a separate core that plays at another time than DTS-HD; else such files wait")

    p = sub.add_parser("gap", help="gap at the start of an audio track (Plex cannot transcode such a film)")
    gsub = p.add_subparsers(dest="gap_cmd", required=True)
    for name, hlp in (("scan", "files with such a track and fallback tracks that lost their delay (writes nothing)"),
                      ("fix", "fill the gaps with silence; new file or --in-place")):
        q = gsub.add_parser(name, help=hlp)
        q.add_argument("paths", nargs="+")
        q.add_argument("--no-recursive", action="store_true")
        q.add_argument("--min", type=float, default=2.0, help="files with a gap longer than this many seconds (default 2.0)")
        if name == "scan":
            q.add_argument("--all", action="store_true", help="list also files without a gap")
        else:
            q.add_argument("--in-place", action="store_true", help="replace the original after the check passed")
            q.add_argument("--suffix", default=".bez_mezery", help="suffix of the new file (without --in-place)")

    p = sub.add_parser("tools", help="the tool set (FFmpeg, MKVToolNix) that belongs to this version")
    tsub = p.add_subparsers(dest="tools_cmd", required=True)
    tsub.add_parser("status", help="is the set installed? (never connects anywhere)")
    q = tsub.add_parser("install", help="download the set, check it (SHA-256), start it for a trial and switch to it")
    q.add_argument("--file", help="take the set from this archive (tf-tools-…) instead of the internet")
    return ap


def main(argv=None):
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code not in (0, None) else 0
    try:
        _signal.signal(_signal.SIGINT, lambda *_: _stop.set())
    except Exception:
        pass
    missing = [p for p in _paths(args) if not os.path.exists(p)]
    if missing:
        res = _base(args.cmd)
        res.update(ok=False, error={"code": "not_found", "message": "; ".join(missing)})
        _out(res, args)
        return 1
    handlers = {"probe": cmd_probe, "roles": cmd_roles, "subs": cmd_subs, "ocr": cmd_ocr, "solve": cmd_solve, "verify": cmd_verify, "map": cmd_map, "own": cmd_own, "pair": cmd_pair,
                "quality": cmd_quality, "health": cmd_health, "dts": cmd_dts, "gap": cmd_gap}
    try:
        if args.cmd == "tools":
            res = cmd_tools(args)
        else:
            ctx = _ctx(args)
            res = handlers[args.cmd](args, ctx)
            res["tools"] = args.used_tools
        _out(res, args)
        rc = 0
    except Cancelled:
        res = _base(args.cmd)
        res.update(ok=False, error={"code": "cancelled", "message": ""})
        _out(res, args)
        rc = 130
    except toolset.ToolsetError as e:
        from .texts import toolset_error
        res = _base(args.cmd)
        res.update(ok=False, error={"code": f"toolset_{e.code}", "message": toolset_error(e.code, e.detail, args.lang)})
        _out(res, args)
        rc = 1
    except (ToolError, OSError, ValueError, RuntimeError) as e:
        res = _base(args.cmd)
        res.update(ok=False, error={"code": type(e).__name__, "message": str(e)})
        _out(res, args)
        rc = 1
    except Exception as e:  # unexpected – still JSON
        res = _base(args.cmd)
        res.update(ok=False, error={"code": "unexpected", "message": f"{type(e).__name__}: {e}"})
        _out(res, args)
        rc = 1
    if args.progress:
        sys.stderr.write("\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
