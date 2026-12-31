"""One job in its own process: python -m trackforge_web.runner

The server writes the job as one line of JSON to the standard input and keeps it open. A line "cancel" or the end of the input
(the server is gone) stops the job. What happens goes to the standard output as lines of JSON:
  {"t": "progress", "v": 0..1}, {"t": "step", "code", "data"}, {"t": "part", "path"}, {"t": "place", …}, {"t": "result", …}

The film is never written into. The repairs make a new file next to it; only when everything was checked the new file gets its
name, or takes the place of the film when the user asked for it."""
import json
import os
import shutil
import sys
import threading
import time

from trackforge_core import Cancelled, Ctx, Tools
from trackforge_core.context import part_path
from trackforge_core.dts import merge_file
from trackforge_core.gap import fix_file
from trackforge_core.mux import ReplaceError, replace_file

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


def _event(ev):
    code = ev.get("code")
    if code == "file.part":
        say("part", path=ev["path"])
    elif code in ("dts.merge.phase", "gap.start", "gap.fill", "gap.merge", "gap.check"):
        say("step", code=code, data={k: ev.get(k) for k in ("phase", "idx", "lang", "codec") if k in ev})


def _slim_dts(r):
    d = r.to_dict()
    for p in d["proof"]:
        p.pop("segments", None)
    return {k: d[k] for k in ("status", "reason", "detail", "saved", "pairs", "skipped", "proposals", "applied", "default_moved", "seconds")}


def _same_owner(film, new):
    """The new file belongs to whom the film belongs and has its rights. Where that is not allowed (a network drive, another
    user) the file stays as it was made."""
    st = os.stat(film)
    try:
        if hasattr(os, "chown") and (os.stat(new).st_uid, os.stat(new).st_gid) != (st.st_uid, st.st_gid):
            os.chown(new, st.st_uid, st.st_gid)
    except OSError:
        pass
    try:
        if (os.stat(new).st_mode ^ st.st_mode) & 0o777:   # not without a reason: on a Synology chmod drops the inherited ACL
            os.chmod(new, st.st_mode & 0o777)
    except OSError:
        pass


def work(job, ctx):
    """Returns {"outcome", "reason", "detail", "dts", "gap", "out_path", "size_before", "size_after"}.
    outcome: fixed | waiting (a shifted core needs a confirmation, nothing was written) | nothing | kept (a check refused the
    repair, the film stays as it is) | error."""
    film, fixes, in_place = job["path"], job["fixes"], bool(job["in_place"])
    st = os.stat(film)
    res = {"outcome": "nothing", "reason": "", "detail": "", "dts": None, "gap": None, "out_path": "", "size_before": st.st_size, "size_after": 0}
    out = film if in_place else job["out"]
    if not in_place and os.path.exists(out):
        return {**res, "outcome": "error", "reason": "output_exists", "detail": out}
    folder = os.path.dirname(film)
    if not os.access(folder, os.W_OK):                    # said at once, not after the whole film was read
        return {**res, "outcome": "error", "reason": "read_only", "detail": folder}
    cur, mine, kept = film, None, []
    try:
        if "dts" in fixes:
            mine = part_path(folder, "tf")
            say("part", path=mine)
            with ctx.span(0.0, 0.5 if "gap" in fixes else 1.0):
                r = merge_file(ctx, film, out=mine, accept_shifted=job.get("accept") or False)
            res["dts"] = _slim_dts(r)
            if r.status == "merged":
                cur = mine
                kept += sorted({"dts:" + x["reason"] for x in res["dts"]["skipped"]})     # another core of the film stays
            elif r.reason in NOT_THE_FILM:
                return {**res, "outcome": "error", "reason": NOT_THE_FILM[r.reason] or "dts:" + r.reason, "detail": r.detail}
            elif r.status == "waiting":
                return {**res, "outcome": "waiting", "reason": "needs_confirmation"}
            elif r.status == "refused":
                kept.append("dts:" + (r.reason or "core_differs"))
            elif r.status == "error":
                return {**res, "outcome": "error", "reason": "dts:" + (r.reason or "os_error"), "detail": r.detail}
        if "gap" in fixes:
            with ctx.span(0.5 if "dts" in fixes else 0.0, 1.0):
                if cur == film:
                    mine = part_path(folder, "tf")
                    say("part", path=mine)
                    g = fix_file(ctx, film, out=mine)
                else:
                    g = fix_file(ctx, cur, in_place=True)
            res["gap"] = g.to_dict()
            if g.status == "fixed":
                cur = mine
            elif g.reason in NOT_THE_FILM:
                return {**res, "outcome": "error", "reason": NOT_THE_FILM[g.reason] or "gap:" + g.reason, "detail": g.detail}
            elif g.status == "refused":
                kept.append("gap:" + (g.reason or "check_packets"))
            elif g.status == "error":
                return {**res, "outcome": "error", "reason": "gap:" + (g.reason or "os_error"), "detail": g.detail}
        res["reason"] = " ".join(kept)
        if cur == film:
            res["outcome"] = "kept" if kept else "nothing"
            res["detail"] = "; ".join(x["detail"] for x in (res["dts"], res["gap"]) if x and x.get("detail"))
            return res
        now = os.stat(film)
        if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            return {**res, "outcome": "error", "reason": "source_changed"}
        if not in_place and os.path.exists(out):
            return {**res, "outcome": "error", "reason": "output_exists", "detail": out}
        ctx.check()
        _same_owner(film, cur)
        size = os.path.getsize(cur)
        say("place", part=cur, out=out, size=size)
        try:
            replace_file(cur, out)                        # in one step, or the film stays as it was
        except ReplaceError as e:
            return {**res, "outcome": "error", "reason": e.code, "detail": e.detail}
        res.update(outcome="fixed", out_path=out, size_after=size)
        return res
    finally:
        if mine and os.path.exists(mine):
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
    try:
        res = work(job, ctx)
    except Cancelled:
        res = {"outcome": "cancelled"}
    except Exception as e:                                # the server needs an answer, not a traceback in the log of the container
        res = {"outcome": "error", "reason": "os_error", "detail": f"{type(e).__name__}: {e}"[:500]}
    finally:
        shutil.rmtree(job["temp"], ignore_errors=True)
    say("result", **res)


if __name__ == "__main__":
    main()
