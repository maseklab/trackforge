"""Command line of the core. Output is always JSON (also on error).

  python -m trackforge_core probe FILE...
  python -m trackforge_core roles PATH... [--no-audio] [--no-recursive]
  python -m trackforge_core solve GOOD BAD [--ref-good IDX --ref-bad IDX] [--points 10] [--mode classic|envelope|optical]
  python -m trackforge_core verify GOOD BAD --tempo T --delay D [--ref-good IDX --ref-bad IDX] [--mode classic|envelope]
  python -m trackforge_core dts scan PATH... [--no-recursive] [--report DIR]
  python -m trackforge_core dts verify PATH... [--no-recursive]
  python -m trackforge_core dts merge PATH... [--in-place] [--no-recursive] [--suffix .dts_slouceno]

Only `dts merge` writes: a new file next to the original, or with --in-place the original is replaced after the
full check passed. Everything else only reads.

Exit code 0 = the command ran (the result, including a refusal, is in the JSON), 1 = error (also a file or folder
that does not exist: code not_found), 2 = wrong arguments, 130 = cancelled. Tool paths: --ffmpeg, --ffprobe, --mkvmerge, --mkvextract, --mkvpropedit (otherwise PATH).
"""
import argparse
import json
import os
import signal as _signal
import sys
import threading

from . import SCHEMA, __version__
from .context import Cancelled, Ctx, ToolError, Tools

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


def _ctx(args, collect=True):
    tools = Tools.find(ffmpeg=args.ffmpeg, ffprobe=args.ffprobe, mkvmerge=args.mkvmerge, mkvextract=args.mkvextract,
                       mkvpropedit=args.mkvpropedit)
    return Ctx(tools=tools, cancel=_stop.is_set, progress=_progress_printer(args.progress), collect=collect,
               temp_dir=args.temp, workers=args.workers)


def _base(command):
    return {"tool": "trackforge_core", "version": __version__, "schema": SCHEMA, "command": command, "ok": True}


def _paths(args):
    """Every file or folder given on the command line (they must exist – a missing one is an error, not an empty result)."""
    out = list(getattr(args, "files", None) or []) + list(getattr(args, "paths", None) or [])
    out += [v for v in (getattr(args, "good", None), getattr(args, "bad", None)) if v]
    return out


# ---------------------------------------------------------------------------------------------------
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


def _pair(args, ctx):
    from .measure import Track
    from .probe import auto_pick_reference_pair, get_duration, probe_tracks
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
    good = Track(args.good, ga["idx"], int(ga.get("channels") or 0), ga["lang_raw"])
    bad = Track(args.bad, ba["idx"], int(ba.get("channels") or 0), ba["lang_raw"])
    return good, bad, get_duration(ctx, args.good), get_duration(ctx, args.bad)


def cmd_solve(args, ctx):
    from .sync import SolveOptions, solve_sync
    good, bad, dur_g, dur_b = _pair(args, ctx)
    sol = solve_sync(ctx, good, bad, dur_g, dur_b, SolveOptions(points=args.points, mode=args.mode))
    out = _base("solve")
    out["pair"] = {"good": good.idx, "bad": bad.idx, "lang": good.lang}
    out.update(sol.to_dict())
    out["events"] = ctx.events
    return out


def cmd_verify(args, ctx):
    from .measure import Model
    from .verify import reference_check, verify
    good, bad, dur_g, dur_b = _pair(args, ctx)
    ver = verify(ctx, Model(args.tempo, args.delay), [reference_check(good, bad, args.mode == "envelope")], dur_g, dur_b)
    out = _base("verify")
    out["pair"] = {"good": good.idx, "bad": bad.idx, "lang": good.lang}
    out["model"] = {"tempo": args.tempo, "delay": args.delay}
    out.update(ver.to_dict())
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
            item = {"path": f, "pairs": len(fs.pairs), "error": fs.error, "proof": [], "ok": None}
            if fs.pairs and not fs.error:
                try:
                    item["proof"], _h, _s = dts.prove(ctx, f, fs.pairs)
                    item["ok"] = all(p["ok"] for p in item["proof"])
                except dts.DtsError as e:
                    item.update(ok=False, error=e.code, detail=e.detail)
            files.append(item)
        out["files"] = files
        return out
    rep = dts.merge(ctx, args.paths, in_place=args.in_place, recursive=not args.no_recursive, suffix=args.suffix,
                    workers=args.workers or 4)
    out = _base("dts merge")
    out["scan_totals"] = rep["scan"]["totals"]
    out["totals"] = rep["totals"]
    out["results"] = [r.to_dict() for r in rep["results"]]
    return out


# ---------------------------------------------------------------------------------------------------
def build_parser():
    ap = argparse.ArgumentParser(prog="python -m trackforge_core", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"trackforge_core {__version__}")
    for t in ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract", "mkvpropedit"):
        ap.add_argument(f"--{t}", help=f"path to {t} (otherwise PATH)")
    ap.add_argument("--lang", choices=("cs", "en"), default="cs", help="language of the text fields (codes stay the same)")
    ap.add_argument("--progress", action="store_true", help="progress in percent on stderr")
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

    for name, hlp in (("solve", "tempo and delay of a dub + verification (writes nothing)"),
                      ("verify", "verification of a given tempo and delay over the whole film")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("good", help="file with the best picture")
        p.add_argument("bad", help="file with the dub")
        p.add_argument("--ref-good", type=int, help="ffprobe index of the reference track in GOOD (default: automatic)")
        p.add_argument("--ref-bad", type=int, help="ffprobe index of the reference track in BAD (default: automatic)")
        if name == "solve":
            p.add_argument("--points", type=int, default=10, choices=(5, 10, 15, 25))
            p.add_argument("--mode", choices=("classic", "envelope", "optical"), default="classic")
        else:
            p.add_argument("--tempo", type=float, required=True)
            p.add_argument("--delay", type=float, required=True, help="seconds, positive = delay the dub")
            p.add_argument("--mode", choices=("classic", "envelope"), default="classic")

    p = sub.add_parser("dts", help="DTS core as a separate track next to DTS-HD")
    dsub = p.add_subparsers(dest="dts_cmd", required=True)
    q = dsub.add_parser("scan", help="analysis: how many files, how big, how much space is saved (reads headers only)")
    q.add_argument("paths", nargs="+")
    q.add_argument("--no-recursive", action="store_true")
    q.add_argument("--report", help="folder for dts_report.md / .csv / .json")
    q.add_argument("--all", action="store_true", help="list also files without a pair")
    q = dsub.add_parser("verify", help="full proof only (reads whole files, writes nothing)")
    q.add_argument("paths", nargs="+")
    q.add_argument("--no-recursive", action="store_true")
    q = dsub.add_parser("merge", help="remove the separate core after a full proof; new file or --in-place")
    q.add_argument("paths", nargs="+")
    q.add_argument("--no-recursive", action="store_true")
    q.add_argument("--in-place", action="store_true", help="replace the original after the check passed")
    q.add_argument("--suffix", default=".dts_slouceno", help="suffix of the new file (without --in-place)")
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
    ctx = _ctx(args)
    handlers = {"probe": cmd_probe, "roles": cmd_roles, "solve": cmd_solve, "verify": cmd_verify, "dts": cmd_dts}
    try:
        res = handlers[args.cmd](args, ctx)
        _out(res, args)
        rc = 0
    except Cancelled:
        res = _base(args.cmd)
        res.update(ok=False, error={"code": "cancelled", "message": ""})
        _out(res, args)
        rc = 130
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
