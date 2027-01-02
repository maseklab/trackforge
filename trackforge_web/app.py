"""The server: pages and their API. A request never waits for a film or a network drive; long work has its own threads and
processes (library.py, jobs.py)."""
import hashlib
import json
import os
import time
from contextlib import asynccontextmanager
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, bench, browse, config, container, db, dubs, finder, jobs, library, listen, live, logs, programs, settings, signin, storage, texts, tools

STARTED = time.time()


def _build():
    """What the pages are made of: when it changes, open pages load themselves again (a development version may be built twice)."""
    h = hashlib.sha256(config.VERSION.encode())
    for d, dirs, files in sorted(os.walk(config.WEB)):
        for f in sorted(files):
            if f.endswith((".js", ".css", ".html")):
                with open(os.path.join(d, f), "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()[:12]


BUILD = _build()


@asynccontextmanager
async def lifespan(_app):
    start()
    try:
        yield
    finally:
        stop()


def start():
    agent.STOP.clear()
    db.init()
    settings.load()
    logs.start()
    signin.start()
    logs.say("log_start", config.VERSION)
    storage.start()
    tools.start()
    jobs.QUEUE.start()
    dubs.WORK.start()
    library.begin()
    if container.ON:
        container.start(jobs.busy)


def stop():
    logs.say("log_stop")
    agent.STOP.set()
    library.CHECK.stop(leaving=True)
    finder.SEARCH.stop()
    dubs.WORK.end()
    jobs.QUEUE.stop()
    storage.stop()
    signin.stop()
    logs.wait_written(2.0)
    db.close()


def _no_number(name):
    raise ValueError(name)


class _Request(Request):
    async def json(self):
        if not hasattr(self, "_json"):
            self._json = json.loads(await self.body(), parse_constant=_no_number)
        return self._json


class _Route(APIRoute):
    """NaN and Infinity are no JSON, only Python reads them: what sends them has made a mistake, and nothing may be counted with it (400)."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def strict(request):
            return await handler(_Request(request.scope, request.receive))
        return strict


app = FastAPI(title="TrackForge", version=config.VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.router.route_class = _Route
app.middleware("http")(signin.middleware)
app.include_router(signin.router)
app.include_router(programs.router)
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
    return {"version": config.VERSION, "build": BUILD, "now": time.time(), "started": STARTED, "revs": live.revs(), "settings": settings.all_values(),
            "library": c["library"], "jobs": c["jobs"], "dubs": c["dubs"], "check": library.CHECK.view, "tools": tools.describe(), "storage": storage.view(),
            "log_last": logs.last(), "security": signin.summary(request), "session": bool(signin.SEC.session_for(request)) if signin.SEC.enabled else False,
            "frozen": sum(1 for v in live.jobs.values() if v.get("paused")), "desktop": desktop.state(request, hidden) if config.DESKTOP else None,
            "container": container.view(hidden) if container.ON else None}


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


class UpdateData(BaseModel):
    action: str = ""


@app.post("/api/update")
def update_container(data: UpdateData):
    """check | install: the container looks for a newer version, or exchanges itself for it"""
    if not container.ON:
        raise HTTPException(status_code=404)
    try:
        container.act(data.action)
    except container.Problem as e:
        raise HTTPException(status_code=409, detail=e.args[0])
    return {"ok": True}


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
    dubs: bool = False
    texts: bool = False


@app.post("/api/library/check")
def library_check(data: CheckData):
    if not tools.ready.is_set():
        raise HTTPException(status_code=409, detail="tools_missing")
    if not library.CHECK.start(data.folders, data.again, data.films, library.DUBS if data.dubs else library.TEXTS if data.texts and data.films else
                               library.ROLES if data.listen and data.films else ""):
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
    kind: str = "dts"


@app.post("/api/library/leave")
def library_leave(data: FilmsData):
    return {"ok": True, "changed": jobs.leave(data.films, data.kind)}


@app.post("/api/library/{film_id}/dub")
def library_open_dub(film_id: int):
    return {"ok": True, "id": _allowed(dubs.add_own, film_id)}


@app.get("/api/library/{film_id}")
def library_film(film_id: int):
    d = library.detail(film_id)
    if d is None:
        raise HTTPException(status_code=404, detail="not_found")
    return d


class TextsData(BaseModel):
    track: str = ""
    texts: Optional[dict] = None
    done: Optional[List[int]] = None
    add: bool = False
    in_place: Optional[bool] = None


@app.get("/api/library/{film_id}/texts")
def library_texts(film_id: int, track: str, which: str = "doubt", q: str = "", offset: int = 0):
    """Captions that were read from pictures"""
    r = library.texts_page(film_id, track, which, q, offset)
    if r is None:
        raise HTTPException(status_code=404, detail="not_found")
    return r


@app.post("/api/library/{film_id}/texts")
def library_texts_change(film_id: int, data: TextsData):
    """What a person has put right; add: the text goes into the film"""
    if (data.track or not data.add) and not library.texts_change(film_id, data.track, data.texts, data.done):
        raise HTTPException(status_code=404, detail="not_found")
    if data.add:
        job = jobs.add_text(film_id, data.in_place)
        if not job:
            raise HTTPException(status_code=409, detail="nothing")
        return {"ok": True, "job": job}
    return {"ok": True, **library.detail(film_id)}


# --- tools: one thing done with chosen films ------------------------------------------------------------
def _tool(name):
    if name not in bench.TOOLS:
        raise HTTPException(status_code=404, detail="not_found")
    return name


def _place(path):
    """A folder or a film of a library; "" = all of them."""
    p = config.inside(path) if path else ""
    if p is None:
        raise HTTPException(status_code=409, detail="not_a_folder")
    return p


@app.get("/api/bench")
def bench_counts(place: str = ""):
    library.tidy_quick()
    return bench.counts(_place(place))


@app.get("/api/bench/{tool}")
def bench_page(tool: str, place: str = "", state: str = "todo", q: str = "", offset: int = 0, limit: int = 100):
    library.tidy_quick()
    return bench.page(_tool(tool), _place(place), state if state in bench.STATES else "todo", q, offset, limit)


@app.post("/api/bench/{tool}/opts")
def bench_opts(tool: str, data: dict):
    return {"ok": True, "opts": bench.choose(_tool(tool), data)}


class BenchCheck(BaseModel):
    place: str = ""
    deep: bool = False            # read whole films for this tool, otherwise only the headers of new and changed ones
    again: bool = False
    films: Optional[List[int]] = None


@app.post("/api/bench/{tool}/check")
def bench_check(tool: str, data: BenchCheck):
    _tool(tool)
    if not tools.ready.is_set():
        raise HTTPException(status_code=409, detail="tools_missing")
    place, deep = _place(data.place), bench.DEEP.get(tool, "") if data.deep else ""
    if place and not os.path.exists(place):               # moved or deleted since it was chosen
        raise HTTPException(status_code=409, detail="film_gone")
    how = bench.choices(tool)["how"] if tool == "files" else "audio" if tool == "roles" else ""
    if not library.CHECK.start(None, data.again, data.films, deep, under=place, how=how):
        raise HTTPException(status_code=409, detail="check_running")
    return {"ok": True}


class BenchQueue(BaseModel):
    place: str = ""
    q: str = ""
    films: Optional[List[int]] = None       # None = all films the tool would do something about
    tracks: Optional[Dict[int, List[int]]] = None
    in_place: Optional[bool] = None
    confirm: bool = False


@app.post("/api/bench/{tool}/queue")
def bench_queue(tool: str, data: BenchQueue):
    if _tool(tool) == "files":
        raise HTTPException(status_code=400, detail="unknown")
    rows, skipped = bench.prepare(tool, _place(data.place), data.q, data.films, data.tracks, data.confirm)
    added, twice = jobs.add_rows(rows, bench.choices(tool)["over"] if data.in_place is None else data.in_place)
    return {"ok": bool(added), "added": len(added), "jobs": added[:50], "skipped": {**skipped, **({"queued": twice} if twice else {})}}


# --- films with a dub --------------------------------------------------------------------------------
@app.get("/api/browse")
def browse_folder(path: str = "", kind: str = "video"):
    try:
        return browse.look(path, kind if kind in ("video", "track", "dir", "out", "place") else "video")
    except OSError as e:
        raise HTTPException(status_code=409, detail="folder_unreadable") from e


@app.get("/api/dubs")
def dubs_page():
    return {"rev": live.revs()["dubs"], **dubs.page()}


class PairData(BaseModel):
    good: str
    dub: str = ""
    hand: bool = False


def _allowed(fn, *args):
    try:
        return fn(*args)
    except dubs.NotAllowed as e:
        raise HTTPException(status_code=404 if e.args[0] == "not_found" else 409, detail=e.args[0]) from e


@app.post("/api/dubs")
def dubs_add(data: PairData):
    return {"ok": True, "id": _allowed(dubs.add, data.good, data.dub, data.hand)}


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


class FindData(BaseModel):
    action: str = "start"
    folders: Optional[List[str]] = None
    ears: bool = True
    ids: List[int] = []


@app.get("/api/find")
def find_page():
    return finder.page()


@app.post("/api/find")
def find_action(data: FindData):
    """start (looks for dubs of films that have none) | stop | add (the chosen pairs to the page of dubs)"""
    if data.action == "stop":
        finder.SEARCH.stop()
    elif data.action == "add":
        return {"ok": True, "added": finder.add(data.ids)}
    elif data.action != "start":
        raise HTTPException(status_code=400, detail="unknown")
    elif not finder.wanted():
        raise HTTPException(status_code=409, detail="no_langs")
    elif not finder.SEARCH.start(data.folders, data.ears):
        raise HTTPException(status_code=409, detail="check_running")
    return {"ok": True}


class SeriesAction(BaseModel):
    action: str


@app.post("/api/dubs/series/{group_id}")
def dubs_series_action(group_id: int, data: SeriesAction):
    """pair (by sound) | stop"""
    if data.action not in ("pair", "stop"):
        raise HTTPException(status_code=400, detail="unknown")
    _allowed(dubs.pair_by_sound if data.action == "pair" else dubs.stop_pairing, group_id)
    return {"ok": True}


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
