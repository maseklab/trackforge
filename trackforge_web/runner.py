"""One job in its own process: python -m trackforge_web.runner

The server writes the job as one line of JSON to the standard input and keeps it open. A line "cancel" or the end of the input
(the server is gone) stops the job. What happens goes to the standard output as lines of JSON:
  {"t": "progress", "v": 0..1}, {"t": "step", "code", "data"}, {"t": "part", "path"}, {"t": "place", …}, {"t": "result", …},
  {"t": "whole", "on"}: a header is being written inside of a finished film, now the process must not be killed

The repairs make a new file next to the film; only when everything was checked the new file gets its name, or takes the place of the
film when the user asked for it. Only then a repair that needs nothing but the header is written right into the film (and a film
with another name on the disk, a hard link, gets a copy of its own before that)."""
import json
import os
import shutil
import sys
import threading
import time

from trackforge_core import Cancelled, Ctx, ToolError, Tools, alike, captions, context, health, ocr, quality, recording
from trackforge_core import dub as core_dub
from trackforge_core import plan as core_plan
from trackforge_core import look as core_look
from trackforge_core import own as core_own
from trackforge_core import parts as core_parts
from trackforge_core import upkeep
from trackforge_core.context import part_path
from trackforge_core.dts import merge_file
from trackforge_core.gap import fix_file
from trackforge_core.finish import Finish
from trackforge_core.mux import MuxError, ReplaceError, keep_rights, replace_file
from trackforge_core.probe import ffprobe_json, get_duration, mkvmerge_info, probe_tracks

# the core refused the repair, but the film is not to blame: it changed meanwhile (still being copied) or could not be read.
# Such a job is tried again; "left as it is" would hide the film
NOT_THE_FILM = {"source_changed": "source_changed", "probe_failed": "", "read_error": "", "read_error_output": ""}

_out_lock = threading.Lock()


def say(t, **data):
    with _out_lock:
        sys.stdout.write(json.dumps({"t": t, **data}, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def _listen(stop):
    for line in sys.stdin:
        if line.strip() == "cancel":
            break
    stop.set()


def _progress():
    last = {"v": -1.0, "at": 0.0}

    def fn(v):
        now = time.time()
        if v - last["v"] >= 0.001 and now - last["at"] >= 0.4 or v >= 1:
            last.update(v=v, at=now)
            say("progress", v=round(v, 4))
    return fn


STEPS = {"dts.merge.phase", "gap.start", "gap.fill", "gap.merge", "gap.check", "start.look", "start.found", "stray.look", "prescan.start", "radar.point", "candidate", "verify.result", "picture.start", "repair.start",
         "repair.read", "repair.check", "mux.stretch", "mux.merge", "plan.take", "fallback.encode", "fallback.merge", "finish.step", "work.copy", "upkeep.check",
         "whole.listen", "whole.find", "whole.look", "whole.see", "compose.start", "compose.pitch", "retime.start", "make.check", "maps.check", "captions.index", "captions.read",
         "captions.listen", "captions.fit", "alike.film", "alike.dub", "alike.whole", "quality", "ocr.take", "ocr.read", "ocr.add", "probe.unread", "recording.copy"}


def _event(ev):
    code = ev.get("code")
    if code in STEPS:
        say("step", code=code, data={k: ev.get(k) for k in ("phase", "idx", "lang", "codec", "step", "n", "of") if k in ev})


def _slim_dts(r):
    d = r.to_dict()
    for p in d["proof"]:
        p.pop("segments", None)
    return {k: d[k] for k in ("status", "reason", "detail", "saved", "pairs", "skipped", "proposals", "applied", "default_moved", "seconds")}


def _stamp(path):
    """What a file is now, to see after an outage whether another one has taken its place."""
    try:
        st = os.stat(path)
        return [st.st_size, st.st_mtime_ns, st.st_ino]
    except OSError:
        return None


def _owner_of_folder(folder, new):
    """A new film belongs to whom its folder belongs, when the server is allowed to say so (it runs as root)."""
    try:
        st = os.stat(folder)
        if hasattr(os, "geteuid") and os.geteuid() == 0 and (os.stat(new).st_uid, os.stat(new).st_gid) != (st.st_uid, st.st_gid):
            os.chown(new, st.st_uid, st.st_gid)
    except OSError:
        pass


MORE = ("ac3", "subs", "text", "clean", "style")
WRITES = {"ac3": 1, "subs": 2, "text": 1, "clean": 1, "style": 1}      # how many times such a step may write the whole film


def work(job, ctx):
    """Repairs of one film of the library. Returns {"outcome", "reason", "detail", "dts", "sync", "gap", "more", "out_path", "size_before", "size_after"}.
    outcome: fixed | waiting (a shifted core needs a confirmation, nothing was written) | nothing | kept (a check refused the
    repair, the film stays as it is) | error."""
    film, fixes, in_place = job["path"], job["fixes"], bool(job["in_place"])
    st = os.stat(film)
    res = {"outcome": "nothing", "reason": "", "detail": "", "dts": None, "sync": None, "gap": None, "more": None, "out_path": "", "size_before": st.st_size, "size_after": 0}

    def error(reason, detail=""):
        return {**res, "outcome": "error", "reason": reason, "detail": detail}
    out = film if in_place else job["out"]
    if not in_place and os.path.exists(out):
        return error("output_exists", out)
    folder = os.path.dirname(film)
    if not os.access(folder, os.W_OK):                    # said at once, not after the whole film was read
        return error("read_only", folder)
    drop, more = list(job.get("drop") or []), [k for k in fixes if k in MORE]
    if (drop or "sync" in fixes or job.get("strict")) and job.get("seen") and job["seen"] != [st.st_size, st.st_mtime_ns]:
        return error("film_changed")                      # the numbers of the tracks may mean other tracks now
    opt = Finish(**(job.get("finish") or {}))
    if opt.mark:
        more.append("mark")
    # removed: tracks of the film that are not in the copy any more, gone: with those that are another sound there
    cur, mine, kept, gone, removed, subs_changed = film, part_path(folder, "tf"), [], set(), set(), 0
    parts = [k for k in ("dts", "sync", "gap") if k in fixes] + (["more"] if drop or more else [])

    def part_of(k):
        n = parts.index(k)
        return ctx.span(n / len(parts), (n + 1) / len(parts))
    try:
        if parts == ["more"] and in_place and not drop:
            found = core_look.look(ctx, film)
            found["style"] = core_look.style(found["tracks"], core_plan.Conventions(order=opt.order)) if "style" in more else None
            if not opt.clean_attachments and found.get("clean"):
                found["clean"]["pictures"] = 0            # they stay, so the film has not to be written anew
            if upkeep.header_only(more, found, mkvmerge_info(ctx, film)):
                if st.st_nlink > 1 and shutil.disk_usage(folder).free < st.st_size * 1.02:
                    return error("no_space", folder)      # it gets a copy of its own, mux.own_file
                r = upkeep.run(ctx, film, film, opt)      # only the header: no reason to write tens of gigabytes anew
                res["more"] = r.to_dict()
                if r.problem:
                    return error("check:" + r.problem, r.detail)
                return {**res, "outcome": "fixed" if r.changed else "nothing", "out_path": film if r.changed else "", "size_after": os.path.getsize(film)}
        if "more" in parts:
            twice = sum(WRITES.get(k, 0) for k in more) + bool(drop) + len(parts) > 2      # the second step that writes the copy anew needs the place once more
            if shutil.disk_usage(folder).free < st.st_size * (2.05 if twice else 1.05):
                return error("no_space", folder)
        elif "sync" in parts and shutil.disk_usage(folder).free < st.st_size * (2.05 if len(parts) > 1 else 1.05):
            return error("no_space", folder)
        if "dts" in fixes:
            with part_of("dts"):
                r = merge_file(ctx, film, out=mine, accept_shifted=job.get("accept") or False)
            res["dts"] = _slim_dts(r)
            if r.status == "merged":
                cur = mine
                left = {x["core"] for x in res["dts"]["skipped"]}
                removed |= {p["core"]["idx"] for p in res["dts"]["pairs"]} - left
                gone |= removed
                kept += sorted({"dts:" + x["reason"] for x in res["dts"]["skipped"]})     # another core of the film stays
            elif r.reason in NOT_THE_FILM:
                return error(NOT_THE_FILM[r.reason] or "dts:" + r.reason, r.detail)
            elif r.status == "waiting":
                return {**res, "outcome": "waiting", "reason": "needs_confirmation"}
            elif r.status == "refused":
                kept.append("dts:" + (r.reason or "core_differs"))
            elif r.status == "error":
                return error("dts:" + (r.reason or "os_error"), r.detail)
        drop = [i for i in drop if i not in gone]
        if drop:
            upkeep.drop_audio(ctx, film, mine, drop, started=cur != film, gone=gone)
            removed |= set(drop)
            cur = mine

        def numbers():
            """{index of an audio track in the copy: its index in the film}"""
            of_film = [a["idx"] for a in probe_tracks(ctx, film, estimate=False)["audio"] if a["idx"] not in removed]
            return dict(zip([a["idx"] for a in probe_tracks(ctx, cur, estimate=False)["audio"]], of_film))
        if "sync" in fixes:
            want, where = job.get("dubs") or {}, {v: k for k, v in numbers().items()}
            new = part_path(folder, "tf")
            try:
                with part_of("sync"):
                    r = core_own.repair(ctx, cur, new, [where[i] for i in want.get("tracks") or [] if i in where], where.get(want.get("ref")),
                                        fill=job.get("fill") or "original", captions=job.get("captions", True))
                res["sync"] = {k: r[k] for k in ("status", "reason", "detail", "fixed")} | {"made": {"captions": (r["made"] or {}).get("captions")}}
                if r["status"] == "fixed":
                    os.replace(new, mine)
                    cur = mine
                    gone |= {i for i, k in where.items() if k in r["tracks"]}
                    subs_changed = int(r["made"]["captions"]["status"] == "joined")
                elif r["status"] == "refused":
                    kept.append("sync:" + r["reason"])
            finally:
                if os.path.exists(new):
                    os.remove(new)
        if "gap" in fixes:
            now = numbers()
            with part_of("gap"):
                g = fix_file(ctx, film, out=mine) if cur == film else fix_file(ctx, cur, in_place=True)
            res["gap"] = g.to_dict()
            if g.status == "fixed":
                cur = mine
                gone |= {now.get(x["idx"], x["idx"]) for x in res["gap"]["fixed"]}
            elif g.reason in NOT_THE_FILM:
                return error(NOT_THE_FILM[g.reason] or "gap:" + g.reason, g.detail)
            elif g.status == "refused":
                kept.append("gap:" + (g.reason or "check_packets"))
            elif g.status == "error":
                return error("gap:" + (g.reason or "os_error"), g.detail)
        if "more" in parts:
            with part_of("more"):
                r = upkeep.run(ctx, film, mine, opt, dropped=drop, gone=gone, started=cur != film, changed_subs=subs_changed)
            res["more"] = r.to_dict()
            if r.problem:
                return error("check:" + r.problem, r.detail)
            if r.changed:
                cur = mine
        res["reason"] = " ".join(kept)
        if cur == film:
            res["outcome"] = "kept" if kept else "nothing"
            res["detail"] = "; ".join(x["detail"] for x in (res["dts"], res["sync"], res["gap"]) if x and x.get("detail"))
            return res
        now = os.stat(film)
        if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            return error("source_changed")
        if not in_place and os.path.exists(out):
            return error("output_exists", out)
        ctx.check()
        keep_rights(film, cur)
        size = os.path.getsize(cur)
        say("place", part=cur, out=out, size=size, was=_stamp(out))
        replace_file(cur, out)                            # in one step, or the film stays as it was
        res.update(outcome="fixed", out_path=out, size_after=size)
        return res
    except ReplaceError as e:
        return error(e.code, e.detail)
    except MuxError as e:
        return error("mux:" + e.code, e.detail)
    finally:
        if os.path.exists(mine):
            try:
                os.remove(mine)
            except OSError:
                pass


def hear(job, ctx):
    """Listens to the tracks of a film and reads its subtitles (only: audio | subs – one of them). Returns the column Film.heard, or its half."""
    tracks, dur, only = probe_tracks(ctx, job["path"]), get_duration(ctx, job["path"]), job.get("only") or ""
    found = core_plan.analyze(ctx, job["path"], tracks, dur, audio=only != "subs", subtitles=only != "audio")
    now = time.time()
    out = {} if only == "subs" else {"at": now, "audio": [], "main": []}
    for a in tracks["audio"] if only != "subs" else []:
        r = found.get(core_plan.key_of(core_plan.GOOD, "audio", a))
        if r and r.get("propose"):
            out["audio"].append({"idx": a["idx"], "mkv_id": a["mkv_id"], "lang": a["lang_raw"], "codec": a["codec"], "channels": a["channels"], "title": a["title_raw"], "role": r["role"]})
        elif r and r.get("mismatch") and r["role"] == "same":
            out["main"].append(a["idx"])
    if only == "audio":
        return out
    out.update(subs_at=now, forced=[])
    has = {t["lang_raw"] for t in tracks["subs"] if t["forced"]}
    for t in tracks["subs"]:
        r = found.get(core_plan.key_of(core_plan.GOOD, "subs", t))
        if r and r["role"] == "forced":
            has.add(t["lang_raw"])
    for t in tracks["subs"]:
        r = found.get(core_plan.key_of(core_plan.GOOD, "subs", t))
        if r and r.get("extractable") and t["codec"] == "hdmv_pgs_subtitle" and t["lang_raw"] not in has:
            has.add(t["lang_raw"])
            out["forced"].append({"idx": t["idx"], "lang": t["lang_raw"], "n": r["n_forced"]})
    return out


def texts(job, ctx):
    """Reads the picture subtitles of a film (ocr.wanted) into a folder."""
    subs = probe_tracks(ctx, job["path"], estimate=False)["subs"]
    tracks = ocr.wanted(subs, job["langs"] or None)
    got = ocr.read_tracks(ctx, job["path"], tracks, others=subs) if tracks else []
    ocr.save_all(job["folder"], got)
    return [r.brief() for r in got]


def own(job, ctx):
    """Measures the dubs of a finished film against the original next to them. Returns the column Film.dubs."""
    said = "" if job.get("again") else core_own.said_before(ctx, job["path"])
    if said == "verified":                                # TrackForge itself put it there and measured it
        return {"at": time.time(), "tag": said, "ref": None, "lang": "", "tracks": []}
    r = core_own.check(ctx, job["path"], job["langs"], job["limit"], whole=bool(job.get("whole", True)))
    return {"at": time.time(), "tag": said, **r}


def _ready(job, ctx):
    """The pair of a job. A recording is worked with as a Matroska file (recording.py), which is made again when it is gone."""
    for side, path in (job.get("recordings") or {}).items():
        if not os.path.isfile(job["pair"][side]):
            with ctx.span(0.0, 0.2):
                job["pair"][side] = recording.as_mkv(ctx, path, job["recordings_in"])
    return core_dub.Pair(**job["pair"])


def read(job, ctx):
    """Tracks, durations and frame rates of the two films. recordings: {"good" | "dub": the file itself}, when a Matroska file was made of it (recording.py)."""
    films = {"good": job["path"], "dub": job.get("dub") or None}
    of = {side: p for side, p in films.items() if p and recording.needs_mkv(ctx, p)}
    mine = {os.path.dirname(recording.place(p, job["recordings_in"])) for p in of.values()}
    for old in os.listdir(job["recordings_in"]) if os.path.isdir(job["recordings_in"]) else ():
        if os.path.join(job["recordings_in"], old) not in mine:         # of a file that was chosen before
            shutil.rmtree(os.path.join(job["recordings_in"], old), ignore_errors=True)
    for side, p in of.items():
        films[side] = recording.as_mkv(ctx, p, job["recordings_in"])
    p = core_dub.Pair.read(ctx, films["good"], films["dub"])
    for path, tracks in ((p.good, p.tracks_good), (p.dub, p.tracks_dub)):
        if not path:
            continue
        kind = {s["index"]: s.get("profile") or "" for s in ffprobe_json(ctx, path).get("streams", []) if s.get("codec_type") == "audio"}
        if not kind and not tracks["subs"]:
            raise ToolError(1, os.path.basename(path))
        for t in tracks["audio"]:
            t["profile"] = kind.get(t["idx"], "") if kind.get(t["idx"], "").lower() != "unknown" else ""
    d = p.to_dict()
    d["size"], d["size_dub"] = os.path.getsize(p.good), os.path.getsize(p.dub) if p.dub else 0
    return {**d, "recordings": of} if of else d


def worth(ctx, pair, tracks):
    """How good the added tracks are: {index: quality.measure}. Only for choosing between two files, so it never stops anything."""
    out = {}
    ctx.emit("quality")
    for n, i in enumerate(tracks):
        t = next((t for t in pair.tracks_dub["audio"] if t["idx"] == i), None)
        try:
            with ctx.span(n / len(tracks), (n + 1) / len(tracks)):
                out[str(i)] = quality.measure(ctx, core_parts.track(pair.dub, t), pair.duration_dub) if t else None
        except (ToolError, OSError, ValueError, RuntimeError):
            out[str(i)] = None
    return out


def study(job, ctx):
    """What was asked about a pair before the film is made."""
    kind = job["kind"]
    if kind == "read":
        return read(job, ctx)
    if kind == "hear":
        return hear(job, ctx)
    if kind == "health":
        return {"at": time.time(), **health.examine(ctx, job["path"], job["how"]).to_dict()}
    if kind == "own":
        return own(job, ctx)
    if kind == "texts":
        return texts(job, ctx)
    if kind == "pair":
        allowed = None if job.get("allowed") is None else {(a, b) for a, b in job["allowed"]}
        return alike.match_files(ctx, job["films"], job["dubs"], job["temp"], job["langs"], None if allowed is None else lambda a, b: (a, b) in allowed, job.get("whole", True))
    pair = _ready(job, ctx)
    if kind in ("measure", "whole"):
        shutil.rmtree(job["folder"], ignore_errors=True)
        with ctx.span(0.0, 0.95):
            out = core_dub.measure(ctx, pair, job["ref"], job["add"], job["keep"], folder=job["folder"], points=job.get("points") or 10,
                                   way=core_dub.WHOLE if kind == "whole" else job.get("way") or core_dub.AUTO)
        with ctx.span(0.95, 1.0):
            out["quality"] = worth(ctx, pair, job["add"])
        return out
    if kind == "fit":
        audio = next((t for t in pair.tracks_good["audio"] if t["idx"] == (job.get("ref") or [None])[0]), None) or next(iter(pair.tracks_good["audio"]), None)
        return captions.fit_files(ctx, pair.good, pair.duration_good, pair.tracks_good["subs"], job["files"], core_parts.track(pair.good, audio) if audio else None,
                                  captions.voices_file(job["folder"], audio["idx"]) if audio else None, job["by"])
    if kind == "verify" and job["sync"].get("parts"):
        return core_dub.verify_maps(ctx, pair, job["sync"])
    if kind == "verify":
        return core_dub.verify_manual(ctx, pair, job["ref"], job["add"], job["keep"], job["sync"]["tempo"], job["sync"]["delay_ms"])
    out, films = {}, [(core_plan.GOOD, pair.good, pair.tracks_good, pair.duration_good)]
    if pair.dub:
        films.append((core_plan.DUB, pair.dub, pair.tracks_dub, pair.duration_dub))
    for n, (src, path, tracks, dur) in enumerate(films):
        with ctx.span(n / len(films), (n + 1) / len(films)):
            out.update(core_plan.analyze(ctx, path, tracks, dur, src))
    return out


def _another(ctx, path, size, tracks, duration):
    """Is it still the film whose tracks were chosen? A file of the same size is; of another one the tracks are read again, because only its header may have changed."""
    if not size or os.path.getsize(path) == size:
        return False
    sign = lambda tr: [[t["idx"], t.get("codec"), t.get("channels")] for k in ("audio", "subs") for t in tr.get(k) or []]  # noqa: E731
    return sign(probe_tracks(ctx, path)) != sign(tracks) or abs(get_duration(ctx, path) - duration) > 0.5


def make(job, ctx):
    """One film from two (or from one, with other tracks)."""
    try:
        pair = _ready(job, ctx) if not job.get("gone") else None
    except recording.RecordingError as e:
        return {"outcome": "error", "reason": "no_space" if e.code == "no_space" else "recording_" + e.code, "detail": e.detail}
    res = {"outcome": "error", "reason": "", "detail": "", "dub": None, "out_path": "", "size_before": 0, "size_after": 0}
    if pair is None:
        return {**res, "reason": "pair_gone"}
    st = os.stat(pair.good)
    res["size_before"] = st.st_size
    out, in_place = job["out"], bool(job["in_place"])
    folder = os.path.dirname(out) if out else ""
    if not out:
        return {**res, "reason": "no_folder"}
    if not in_place and os.path.exists(out):
        return {**res, "reason": "output_exists", "detail": out}
    if not os.path.isdir(folder):
        return {**res, "reason": "no_folder", "detail": folder}
    if not os.access(folder, os.W_OK):
        return {**res, "reason": "read_only", "detail": folder}
    sizes = job.get("sizes") or [0, 0]
    for path, size, tracks, dur in ((pair.good, sizes[0], pair.tracks_good, pair.duration_good), (pair.dub, sizes[1], pair.tracks_dub, pair.duration_dub)):
        if path and os.path.exists(path) and _another(ctx, path, size, tracks, dur):
            return {**res, "reason": "pair_changed", "detail": path}
    need = int(st.st_size * 1.02)                         # every step that writes the film anew needs the place once more
    if shutil.disk_usage(folder).free < need:
        return {**res, "reason": "no_space", "detail": folder}
    mine = part_path(folder, "tf")
    try:
        r = core_dub.make(ctx, pair, mine, job["plan"], job.get("sync"), Finish(**job["finish"]), job["chapters_good"], job["chapters_dub"], job["trim"],
                          fill=job.get("fill") or "original", captions=job.get("captions", True), untouched=bool(job.get("untouched")))
        res["dub"] = r
        if r["finish"]["problem"]:
            return {**res, "reason": "check:" + r["finish"]["problem"], "detail": r["finish"]["detail"]}
        now = os.stat(pair.good)
        if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            return {**res, "reason": "source_changed"}
        if not in_place and os.path.exists(out):
            return {**res, "reason": "output_exists", "detail": out}
        ctx.check()
        if in_place:
            keep_rights(pair.good, mine)
        else:
            _owner_of_folder(folder, mine)
        size = os.path.getsize(mine)
        say("place", part=mine, out=out, size=size, was=_stamp(out))
        replace_file(mine, out)
        res.update(outcome="fixed", out_path=out, size_after=size)
        return res
    except ReplaceError as e:
        return {**res, "reason": e.code, "detail": e.detail}
    except MuxError as e:
        return {**res, "reason": "mux:" + e.code, "detail": e.detail}
    finally:
        if os.path.exists(mine):
            try:
                os.remove(mine)
            except OSError:
                pass


def main():
    # names of films can have any letters, whatever the system thinks its language is
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    job = json.loads(sys.stdin.readline())
    stop = threading.Event()
    threading.Thread(target=_listen, args=(stop,), daemon=True).start()
    os.makedirs(job["temp"], exist_ok=True)
    ctx = Ctx(tools=Tools(**job["tools"]), cancel=stop.is_set, progress=_progress(), on_event=_event, temp_dir=job["temp"])
    ctx.on_whole = lambda on: say("whole", on=on)
    context.part_hook = lambda path: say("part", path=path)
    kind = job.get("kind", "fix")
    try:
        res = work(job, ctx) if kind == "fix" else make(job, ctx) if kind == "dub" else {"outcome": "ok", "data": study(job, ctx)}
    except Cancelled:
        res = {"outcome": "cancelled"}
    except recording.RecordingError as e:
        res = {"outcome": "error", "reason": "recording_" + e.code, "detail": ""}
    except Exception as e:                                # the server needs an answer, not a traceback in the log of the container
        res = {"outcome": "error", "reason": "os_error", "detail": f"{type(e).__name__}: {e}"[:500]}
    finally:
        shutil.rmtree(job["temp"], ignore_errors=True)
    say("result", **res)


if __name__ == "__main__":
    main()
