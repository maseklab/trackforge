"""The door for other programs and AI agents, open only to those with a key (keys.py; signin.middleware lets nobody else so far).

/api/ext/v1            what the key may do (GET)
/api/ext/v1/<action>   one action of agent.py: POST with JSON, those that only look also GET with ?name=value
/mcp                   the same actions for an AI agent, by the Model Context Protocol (mcp.py)"""
import json
import threading
import time

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from . import agent, config, mcp, texts
from . import security as sec

MINUTE = 240                       # calls of one key in a minute at most
LARGEST = mcp.LARGEST

router = APIRouter()
_lock = threading.Lock()
_calls = {}                        # key → times of its last calls


def _too_many(key_id):
    now = time.monotonic()
    with _lock:
        rows = [t for t in _calls.get(key_id, []) if now - t < 60]
        full = len(rows) >= MINUTE
        _calls[key_id] = rows if full else [*rows, now]
        return full


async def _body(request):
    """None = it is larger than anything that could make sense."""
    out = bytearray()
    async for part in request.stream():
        out += part
        if len(out) > LARGEST:
            return None
    return bytes(out)


def _visit(request):
    """Links lead to the address the program came to, as a proxy on the way says."""
    h = request.headers
    host = (h.get("x-forwarded-host") or "").split(",")[0].strip() or h.get("host") or "localhost"
    return agent.Visit(request.state.key, f"{'https' if sec.is_https(request) else 'http'}://{host}")


def _wrong(code, text, status):
    return JSONResponse({"ok": False, "error": code, "text": text}, status_code=status)


def _act(name, args, visit):
    if name not in agent.ACTIONS:
        return _wrong("unknown_action", texts.tr("ag_unknown_action", ", ".join(a.name for a in agent.offered(visit.key))), 404)
    try:
        return JSONResponse({"ok": True, **agent.run(name, args, visit)})
    except agent.Problem as e:
        return _wrong(*e.args)


@router.get("/api/ext/v1")
def about(request: Request):
    key = request.state.key
    return {"ok": True, "application": "TrackForge", "version": config.VERSION, "key": key["name"], "level": key["level"], "actions": [
        {"name": a.name, "level": a.level, "title": a.title, "about": a.about, "arguments": a.schema()} for a in agent.offered(key)]}


@router.get("/api/ext/v1/{name}")
def look(name: str, request: Request):
    if _too_many(request.state.key["id"]):
        return _wrong("too_many_calls", texts.tr("ag_too_many_calls"), 429)
    if name in agent.ACTIONS and agent.ACTIONS[name].level != "look":
        return _wrong("post_expected", texts.tr("ag_post_expected"), 405)
    return _act(name, dict(request.query_params), _visit(request))


@router.post("/api/ext/v1/{name}")
async def act(name: str, request: Request):
    if _too_many(request.state.key["id"]):
        return _wrong("too_many_calls", texts.tr("ag_too_many_calls"), 429)
    raw = await _body(request)
    try:
        args = None if raw is None else json.loads(raw, parse_constant=mcp.no_number) if raw.strip() else {}
    except (ValueError, RecursionError):
        args = None
    if not isinstance(args, dict):
        return _wrong("bad_argument", texts.tr("ag_json_expected"), 400)
    return await run_in_threadpool(_act, name, args, _visit(request))


@router.post("/mcp")
async def talk(request: Request):
    if _too_many(request.state.key["id"]):
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": mcp.INVALID, "message": texts.tr("ag_too_many_calls")}}, status_code=429)
    raw = await _body(request)
    status, answer = await run_in_threadpool(mcp.answer, request.headers, b" " * (LARGEST + 1) if raw is None else raw, agent.Server(_visit(request)))
    return Response(status_code=status) if answer is None else JSONResponse(answer, status_code=status)


@router.api_route("/mcp", methods=["GET", "DELETE"])
def no_stream():
    return Response(status_code=405, headers={"Allow": "POST"})
