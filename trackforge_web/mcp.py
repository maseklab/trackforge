"""Model Context Protocol over HTTP: the way an AI agent uses another program. Only the protocol – what can be done says the application (agent.py).

Every request is answered by itself with one JSON, nothing is kept between them. Spoken are the revision of 2026-07-28, where each request carries
its version, and the older ones, which begin with "initialize". https://modelcontextprotocol.io/specification

Nothing here belongs to one application, HB Cluster can take the file as it is."""
import base64
import binascii
import json

NEW = ("2026-07-28",)
OLD = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META = "io.modelcontextprotocol/"
KEEP_MS = 300000                   # how long a client may keep the list of tools
LARGEST = 1_000_000                # bytes of a request

PARSE, INVALID, NO_METHOD, BAD_PARAMS, INTERNAL, MISMATCH, VERSION = -32700, -32600, -32601, -32602, -32603, -32020, -32022


class Refused(Exception):
    """args: HTTP status, code, message, data"""


def no_number(name):
    raise ValueError(name)


def plain(value):
    """A header value that had to be written in Base64 (=?base64?…?=)."""
    if value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return None
    return value


def _same(headers, name, value, encoded=False):
    had = headers.get(name)
    if had is None:
        raise Refused(400, MISMATCH, f"Header mismatch: {name} is missing")
    if (plain(had.strip()) if encoded else had.strip()) != value:
        raise Refused(400, MISMATCH, f"Header mismatch: {name} header value '{had[:100]}' does not match body value '{str(value)[:100]}'")


def _tool(t):
    return {k: v for k, v in t.items() if v is not None}


def _call(server, params):
    """A failed call is a result too: the agent reads why and can put it right. Only a tool that does not exist is an error of the protocol."""
    name, args = params.get("name"), params.get("arguments")
    if not isinstance(name, str) or not isinstance(args, (dict, type(None))):
        raise Refused(None, BAD_PARAMS, "Invalid params: name has to be a string, arguments an object")
    try:
        text, failed = server.call(name, args or {})
    except LookupError:
        raise Refused(None, BAD_PARAMS, f"Unknown tool: {name[:100]}") from None
    return {"content": [{"type": "text", "text": text}], "isError": bool(failed)}


def _about(server):
    return {"name": server.name, "title": server.title, "version": server.version}


def _new(headers, method, params, server):
    meta = params.get("_meta")
    version = meta.get(META + "protocolVersion") if isinstance(meta, dict) else None
    _same(headers, "MCP-Protocol-Version", version)
    if version not in NEW:
        raise Refused(400, VERSION, "Unsupported protocol version", {"supported": [*NEW, *OLD], "requested": version})
    _same(headers, "Mcp-Method", method)
    if method == "tools/call":
        _same(headers, "Mcp-Name", params.get("name"), True)
        r = _call(server, params)
    elif method == "tools/list":
        r = {"tools": [_tool(t) for t in server.tools()], "ttlMs": KEEP_MS, "cacheScope": "private"}
    elif method == "server/discover":
        r = {"supportedVersions": [*NEW, *OLD], "capabilities": {"tools": {}}, "instructions": server.instructions, "ttlMs": KEEP_MS, "cacheScope": "private",
             "_meta": {META + "serverInfo": _about(server)}}
    else:
        raise Refused(404, NO_METHOD, f"Method not found: {method[:100]}")
    return {"resultType": "complete", **r}


def _old(method, params, server):
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in OLD else OLD[0], "capabilities": {"tools": {}}, "serverInfo": _about(server), "instructions": server.instructions}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [_tool(t) for t in server.tools()]}
    if method == "tools/call":
        return _call(server, params)
    raise Refused(None, NO_METHOD, f"Method not found: {method[:100]}")


def _is_new(headers, params):
    """A request of the new kind says its version in its body; one that says it only in its header has forgotten something and is told so."""
    meta = params.get("_meta")
    return isinstance(meta, dict) and META + "protocolVersion" in meta or (headers.get("MCP-Protocol-Version") or OLD[0]).strip() not in OLD


def answer(headers, raw, server):
    """One POST. server: name, title, version, instructions, tools() → [{name, title, description, inputSchema, annotations}] and
    call(name, arguments) → (text, failed), LookupError = no such tool. Returns (HTTP status, answer or None)."""
    i = None
    try:
        if len(raw) > LARGEST:
            raise Refused(413, INVALID, "Request too large")
        try:
            m = json.loads(raw, parse_constant=no_number)
        except (ValueError, RecursionError):
            raise Refused(400, PARSE, "Parse error") from None
        if isinstance(m, dict) and "method" not in m and ("result" in m or "error" in m):
            return 202, None                                   # an older client answers something nobody has asked
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str):
            raise Refused(400, INVALID, "Invalid Request: one JSON-RPC 2.0 message is expected")
        if "id" not in m:
            return 202, None                                   # notifications: there is nothing to do about any of them
        i, params = m["id"], m.get("params")
        if isinstance(i, bool) or not isinstance(i, (str, int)):
            i = None
            raise Refused(400, INVALID, "Invalid Request: id has to be a string or a number")
        params = {} if params is None else params
        if not isinstance(params, dict):
            raise Refused(400, BAD_PARAMS, "Invalid params: an object is expected")
        r = _new(headers, m["method"], params, server) if m["method"] != "initialize" and _is_new(headers, params) else _old(m["method"], params, server)
        return 200, {"jsonrpc": "2.0", "id": i, "result": r}
    except Refused as e:
        status, code, text, *data = e.args
        return status or 200, {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": text, **({"data": data[0]} if data else {})}}
