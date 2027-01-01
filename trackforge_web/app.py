"""The server: pages and their API. A request never waits for a film or a network drive; long work has its own threads and
processes (library.py, jobs.py)."""
import time
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import browse, config, db, dubs, jobs, library, listen, live, logs, settings, signin, storage, texts, tools

STARTED = time.time()


@asynccontextmanager
async def lifespan(_app):
    start()
    try:
        yield
    finally:
        stop()


def start():
    db.init()
    settings.load()
    logs.start()
    signin.start()
    logs.say("log_start", config.VERSION)
    storage.start()
    tools.start()
    jobs.QUEUE.start()
    dubs.WORK.start()


def stop():
    logs.say("log_stop")
    library.CHECK.stop()
    dubs.WORK.end()
    jobs.QUEUE.stop()
    storage.stop()
    signin.stop()
    logs.wait_written(2.0)
    db.close()


app = FastAPI(title="TrackForge", version=config.VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.middleware("http")(signin.middleware)
app.include_router(signin.router)
if config.DESKTOP:
    from . import desktop
    app.include_router(desktop.router)


@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    r.headers.setdefault("X-Content-Type-Options", "nosniff")
    r.headers.setdefault("Referrer-Policy", "same-origin")
    r.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    if request.url.path.startswith("/api/"):
        r.headers.setdefault("Cache-Control", "no-store")
    elif request.url.path.startswith("/static/"):
        r.headers.setdefault("Cache-Control", "no-cache")
    return r


# --- pages ------------------------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index():
    html = (config.WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace("__V__", config.VERSION).replace("__THEME__", settings.get("theme")).replace("__LANG__", texts.current)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({"name": "TrackForge", "short_name": "TrackForge", "start_url": "/", "display": "standalone", "background_color": "#090d16",
                         "theme_color": "#020617", "icons": [{"src": "/static/icons/trackforge.svg", "sizes": "any", "type": "image/svg+xml"}]},
                        media_type="application/manifest+json")


@app.get("/favicon.ico")
@app.get("/favicon.svg")
def favicon():
    return FileResponse(config.WEB / "icons" / "trackforge.svg", media_type="image/svg+xml")


app.mount("/static", StaticFiles(directory=config.WEB), name="static")


# --- state ------------------------------------------------------------------------------------------
_cache = {}


def _counts():
    """Counts change only with the library or the queue; the pages ask every other second."""
    r = live.revs()
    key = (r["library"], r["queue"], r["done"], r["dubs"])
    if _cache.get("key") != key:
        _cache.update(key=key, value={"library": library.counts(), "jobs": jobs.numbers(), "dubs": dubs.counts()})
    return _cache["value"]


@app.get("/api/health")
def health():
    return {"ok": True, "version": config.VERSION}


@app.get("/api/state")
def state(request: Request, hidden: int = 0):
    c = _counts()
    return {"version": config.VERSION, "now": time.time(), "started": STARTED, "revs": live.revs(), "settings": settings.all_values(),
            "library": c["library"], "jobs": c["jobs"], "dubs": c["dubs"], "check": library.CHECK.view, "tools": tools.describe(), "storage": storage.view(),
            "log_last": logs.last(), "security": signin.SEC.summary(request), "session": bool(signin.SEC.session_for(request)) if signin.SEC.enabled else False,
            "frozen": sum(1 for v in live.jobs.values() if v.get("paused")), "desktop": desktop.state(hidden) if config.DESKTOP else None}


@app.get("/api/stats")
def stats():
    c = _counts()
    j, st = c["jobs"], c["library"]["states"]
    return {"version": config.VERSION, "running": j["RUNNING"], "waiting": j["WAITING"], "completed": j["COMPLETED"], "errors": j["ERROR"],
            "to_fix": st["fix"], "to_check": st["check"], "films": st["all"], "dubs_ready": c["dubs"]["ready"], "dubs_to_check": c["dubs"]["check"]}


class SettingsData(BaseModel):
    values: dict = {}


@app.post("/api/settings")
def save_settings(data: SettingsData):
    done = settings.change(data.values)
    if done:
        live.bump("settings")
        if "lang" in done:
            live.bump("queue", "library", "done", "dubs")
        if library.STATE_KEYS & set(done):
            library.restate()
        if dubs.PLAN_KEYS & set(done):
            dubs.replan()
        if "intake" in done:
            logs.say("log_intake_on" if done["intake"] else "log_intake_off", src="job")
        jobs.QUEUE.wake()
        dubs.WORK.wake()
    return {"ok": True, "changed": done, "settings": settings.all_values()}


@app.post("/api/tools/retry")
def tools_retry():
    return {"ok": tools.retry()}


# --- library ----------------------------------------------------------------------------------------
@app.get("/api/library")
def library_page(state: str = "all", q: str = "", folder: str = "", find: str = "", sort: str = "name", desc: bool = False, offset: int = 0,
                 limit: int = 100):
    return library.page(state, q, folder, find, sort, desc, offset, limit)


@app.get("/api/library/ids")
def library_ids(state: str = "all", q: str = "", folder: str = "", find: str = ""):
    return {"ids": library.ids(state, q, folder, find)}


class CheckData(BaseModel):
    folders: Optional[List[str]] = None
    again: bool = False
    films: Optional[List[int]] = None
    listen: bool = False


@app.post("/api/library/check")
def library_check(data: CheckData):
    if not tools.ready.is_set():
        raise HTTPException(status_code=409, detail="tools_missing")
    if not library.CHECK.start(data.folders, data.again, data.films, data.listen and bool(data.films)):
        raise HTTPException(status_code=409, detail="check_running")
    return {"ok": True}


@app.post("/api/library/stop")
def library_stop():
    library.CHECK.stop()
    return {"ok": True}


class QueueData(BaseModel):
    films: List[int] = []
    in_place: Optional[bool] = None
    fixes: Optional[List[str]] = None
    confirm: bool = False
    drop: Optional[List[int]] = None


@app.post("/api/library/queue")
def library_queue(data: QueueData):
    added, skipped = jobs.add(data.films, data.in_place, data.fixes, data.confirm, data.drop)
    return {"ok": bool(added), "added": len(added), "jobs": added[:50], "skipped": skipped}


class FilmsData(BaseModel):
    films: List[int] = []


@app.post("/api/library/leave")
def library_leave(data: FilmsData):
    return {"ok": True, "changed": jobs.leave(data.films)}


@app.get("/api/library/{film_id}")
def library_film(film_id: int):
    d = library.detail(film_id)
    if d is None:
        raise HTTPException(status_code=404, detail="not_found")
    return d


# --- films with a dub --------------------------------------------------------------------------------
@app.get("/api/browse")
def browse_folder(path: str = "", kind: str = "video"):
    try:
        return browse.look(path, kind if kind in ("video", "track", "dir", "out") else "video")
    except OSError as e:
        raise HTTPException(status_code=409, detail="folder_unreadable") from e


@app.get("/api/dubs")
def dubs_page():
    return {"rev": live.revs()["dubs"], **dubs.page()}


class PairData(BaseModel):
    good: str
    dub: str = ""


def _allowed(fn, *args):
    try:
        return fn(*args)
    except dubs.NotAllowed as e:
        raise HTTPException(status_code=404 if e.args[0] == "not_found" else 409, detail=e.args[0]) from e


@app.post("/api/dubs")
def dubs_add(data: PairData):
    return {"ok": True, "id": _allowed(dubs.add, data.good, data.dub)}


@app.post("/api/dubs/series")
def dubs_series(data: PairData):
    group, n, of = _allowed(dubs.add_series, data.good, data.dub)
    return {"ok": True, "group": group, "paired": n, "films": of}


class DubsAction(BaseModel):
    ids: List[int] = []
    action: str = ""
    confirm: bool = False


@app.post("/api/dubs/action")
def dubs_action(data: DubsAction):
    if data.action == "queue":
        added, skipped = dubs.queue(data.ids, data.confirm)
        return {"ok": bool(added), "added": len(added), "skipped": skipped}
    if data.action == "delete":
        return {"ok": True, "changed": dubs.remove(data.ids)}
    if data.action not in ("measure", "whole", "listen", "verify", "read", "stop"):
        raise HTTPException(status_code=400, detail="unknown_action")
    return {"ok": True, "changed": dubs.ask(data.ids, data.action)}


@app.get("/api/dubs/{dub_id}")
def dubs_one(dub_id: int):
    d = dubs.detail(dub_id)
    if d is None:
        raise HTTPException(status_code=404, detail="not_found")
    return d


@app.post("/api/dubs/{dub_id}")
def dubs_change(dub_id: int, data: dict):
    _allowed(dubs.change, dub_id, data)
    return dubs.detail(dub_id)


class FileData(BaseModel):
    path: str


@app.post("/api/dubs/{dub_id}/file")
def dubs_file(dub_id: int, data: FileData):
    _allowed(dubs.add_file, dub_id, data.path)
    return dubs.detail(dub_id)


@app.post("/api/dubs/series/{group_id}/subtitles")
def dubs_series_subtitles(group_id: int, data: FileData):
    films, files = _allowed(dubs.add_subtitles, group_id, data.path)
    return {"ok": True, "films": films, "files": files}


@app.get("/api/dubs/{dub_id}/captions")
def dubs_captions(dub_id: int, key: str):
    return _allowed(dubs.captions, dub_id, key)


class CaptionsData(BaseModel):
    key: str
    by: str = "auto"
    pins: Optional[list] = None


@app.post("/api/dubs/{dub_id}/captions")
def dubs_fit_captions(dub_id: int, data: CaptionsData):
    _allowed(dubs.fit_captions, dub_id, data.key, data.by, data.pins)
    return dubs.detail(dub_id)


@app.post("/api/dubs/{dub_id}/series")
def dubs_to_series(dub_id: int):
    return {"ok": True, "changed": _allowed(dubs.apply_to_all, dub_id)}


def _sample(fn, *args):
    try:
        return fn(*args)
    except listen.NoSample as e:
        raise HTTPException(status_code=404 if e.args[0] == "not_found" else 409, detail=e.args[0]) from e


@app.get("/api/dubs/{dub_id}/frame")
def dubs_frame(dub_id: int, side: str = "good", t: float = 0.0, width: int = 640):
    return Response(_sample(listen.frame, dub_id, side, t, width), media_type="image/jpeg")


@app.get("/api/dubs/{dub_id}/pictures")
def dubs_pictures(dub_id: int, side: str = "good", t: float = 0.0, seconds: float = 6.0, fps: int = 10):
    return _sample(listen.pictures, dub_id, side, t, seconds, fps)


@app.get("/api/dubs/{dub_id}/sound")
def dubs_sound(dub_id: int, t: float = 0.0, seconds: float = 8.0, mode: str = "both", good: Optional[int] = None, dub: Optional[int] = None,
               tempo: Optional[float] = None, delay_ms: Optional[float] = None, map: str = ""):
    return Response(_sample(listen.sound, dub_id, t, seconds, mode, good, dub, tempo, delay_ms, map), media_type="audio/wav")


# --- jobs -------------------------------------------------------------------------------------------
@app.get("/api/queue")
def queue():
    return {"rev": live.revs()["queue"], "jobs": jobs.queue_view()}


@app.get("/api/done")
def done(q: str = "", sort: str = "finished", desc: bool = True, offset: int = 0, limit: int = 100):
    return jobs.done_view(q, sort, desc, offset, limit)


class ActionData(BaseModel):
    ids: List[int] = []
    action: str = ""


ACTIONS = ("cancel", "freeze", "unfreeze", "pause", "requeue", "delete", "now", "top", "up", "down", "bottom")


@app.post("/api/jobs/action")
def job_action(data: ActionData):
    if data.action not in ACTIONS:
        raise HTTPException(status_code=400, detail="unknown_action")
    return {"ok": True, "changed": jobs.act(data.ids, data.action)}


class OrderData(BaseModel):
    ids: List[int] = []


@app.post("/api/jobs/order")
def job_order(data: OrderData):
    return {"ok": True, "changed": jobs.reorder(data.ids)}


@app.get("/api/jobs/{job_id}")
def job(job_id: int):
    d = jobs.one(job_id)
    if d is None:
        raise HTTPException(status_code=404, detail="not_found")
    return d


class JobData(BaseModel):
    in_place: Optional[bool] = None
    fixes: Optional[List[str]] = None


@app.post("/api/jobs/{job_id}")
def job_change(job_id: int, data: JobData):
    if not jobs.change(job_id, data.in_place, data.fixes):
        raise HTTPException(status_code=409, detail="job_running")
    return {"ok": True, "job": jobs.one(job_id)}


@app.delete("/api/done")
def done_clear():
    from .db import Job, write
    with write() as s:
        n = s.query(Job).filter(Job.status == "COMPLETED").delete()
    live.bump("done")
    logs.say("log_done_cleared", n, src="job")
    return {"ok": True, "removed": n}


# --- log --------------------------------------------------------------------------------------------
@app.get("/api/logs")
def log_tail(after: int = 0):
    return {"last": logs.last(), "rows": logs.tail(after)}


@app.get("/api/logs/history")
def log_history(days: int = 1, job: int = 0):
    rows = logs.history(max(1, min(logs.KEEP_DAYS, days)), job)
    return {"rows": rows[-20000:]}


@app.get("/api/logs/download")
def log_download(days: int = 30):
    rows = logs.history(max(1, min(logs.KEEP_DAYS, days)))
    text = "\n".join(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['ts']))} [{r['level']}] {r['msg']}" for r in rows)
    return PlainTextResponse(text + "\n", headers={"Content-Disposition": 'attachment; filename="trackforge-log.txt"'})


@app.delete("/api/logs")
def log_clear():
    logs.clear()
    logs.say("log_cleared")
    return {"ok": True}
