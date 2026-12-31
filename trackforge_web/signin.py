"""Sign-in to the pages: the same as in HB Cluster, by the same code. security.py is an unchanged copy of its security.py
(t25 watches that); only names that must differ are set here, and the routes have the same addresses and answers."""
import os
import threading
import time
import urllib.parse
from collections import OrderedDict
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from . import config, logs, settings, texts
from . import security as sec

# Cookies and passkeys belong to an address without its port: with the same names both applications on one server would sign
# each other out.
sec.SESSION_COOKIE = "tf_session"
sec._PK_USER_ID = b"trackforge-admin"
sec.PUBLIC_EXACT = {"/login", "/api/auth/login", "/api/auth/logout", "/api/auth/status", "/api/auth/passkey/options", "/api/auth/passkey/verify",
                    "/api/health", "/manifest.webmanifest", "/favicon.ico", "/favicon.svg"}
sec.PUBLIC_PREFIX = ("/static/vendor/", "/static/themes/", "/static/icons/")
sec.WORKER_PUBLIC_EXACT = set()              # TrackForge has no workers
sec.WORKER_PUBLIC_PREFIX = ()
sec._is_worker_policy_path = lambda p: False
sec.TR = texts.tr

SEC = None
router = APIRouter()
_stop = threading.Event()


def _log(msg):
    logs.add(msg, "warn" if "×" in msg else "info", "security")


def say(key, *a):
    logs.say(key, *a, src="security")


def start():
    global SEC
    SEC = sec.SecurityStore(os.path.join(config.DATA, "security.json"), os.path.join(config.DATA, "reset_admin_password"), log=_log)
    _stop.clear()
    threading.Thread(target=_reset_loop, name="reset-password", daemon=True).start()


def stop():
    _stop.set()


def _reset_loop():
    """The file /data/reset_admin_password (a forgotten password), looked for every 10 seconds."""
    while not _stop.wait(10):
        try:
            SEC.check_reset_flag()
        except Exception:
            pass


_xs_last = OrderedDict()
_xs_lock = threading.Lock()


def _note_foreign(why, method, path, ip):
    now = time.time()
    with _xs_lock:
        if now - _xs_last.get((ip, path), 0) < 60:
            return
        _xs_last[(ip, path)] = now
        while len(_xs_last) > 500:
            _xs_last.popitem(last=False)
    say("sec_log_csrf", why, method, path, ip)


async def middleware(request: Request, call_next):
    """Runs in the loop of the server, so it never touches the disk."""
    path = request.url.path or "/"
    why = sec.cross_site_refusal(request.method, path, request.headers)
    if why:
        _note_foreign(why, request.method, path, SEC.client_ip(request))
        return JSONResponse({"detail": "cross_site_blocked"}, status_code=403)
    open_stats = path == "/api/stats" and request.method == "GET" and SEC.data.get("public_stats", True)
    if SEC.enabled and not open_stats and not sec.is_public_path(path) and not SEC.is_authorized(request):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "auth_required"}, status_code=401)
        nxt = path + (("?" + request.url.query) if request.url.query else "")
        return RedirectResponse("/login?next=" + urllib.parse.quote(nxt, safe=""), status_code=302)
    return await call_next(request)


def _cookie(resp, request, token, remember):
    resp.set_cookie(sec.SESSION_COOKIE, token, max_age=sec.REMEMBER_SEC if remember else None, httponly=True, samesite="lax",
                    secure=sec.is_https(request, SEC), path="/")


def _locked(ip):
    wait = SEC.locked_for(ip)
    return JSONResponse({"detail": "too_many_attempts", "retry_after": wait}, status_code=429) if wait > 0 else None


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if not SEC.enabled or SEC.is_authorized(request):
        return RedirectResponse("/", status_code=302)
    html = (config.WEB / "login.html").read_text(encoding="utf-8-sig")
    return HTMLResponse(html.replace("__LANG__", texts.current).replace("__THEME__", settings.get("theme")).replace("__V__", config.VERSION), headers={"Cache-Control": "no-store"})


class LoginData(BaseModel):
    password: str = ""
    remember: bool = True


@router.post("/api/auth/login")
def login(data: LoginData, request: Request):
    ip = SEC.client_ip(request)
    if not SEC.enabled:
        return {"ok": True, "enabled": False}
    no = _locked(ip)
    if no:
        return no
    if not SEC.check_password(data.password):
        step = SEC.register_fail(ip)
        if step:
            return JSONResponse({"detail": "too_many_attempts", "retry_after": step}, status_code=429)
        return JSONResponse({"detail": "bad_password"}, status_code=401)
    SEC.register_success(ip)
    tok = SEC.create_session(request, data.remember)
    say("sec_log_login_rem" if data.remember else "sec_log_login", ip)
    resp = JSONResponse({"ok": True})
    _cookie(resp, request, tok, data.remember)
    return resp


@router.post("/api/auth/logout")
def logout(request: Request):
    SEC.drop_session_token(request.cookies.get(sec.SESSION_COOKIE) or "")
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(sec.SESSION_COOKIE, path="/")
    return resp


@router.get("/api/auth/status")
def auth_status(request: Request):
    return {"passkeys": sec.passkey_count_for(SEC, request) if (SEC.enabled and sec.passkeys_usable(request, SEC)) else 0,
            "enabled": SEC.enabled, "authorized": SEC.is_authorized(request),
            "session": bool(SEC.session_for(request)) if SEC.enabled else False,
            "home": SEC.is_home_request(request) if SEC.enabled else False}


class PasskeyData(BaseModel):
    challenge_id: str = ""
    credential: dict = {}
    name: str = ""
    remember: bool = True


_pk_hits = {}
_pk_lock = threading.Lock()


@router.post("/api/auth/passkey/options")
def passkey_options(request: Request):
    if not (SEC.enabled and sec.passkeys_usable(request, SEC)):
        raise HTTPException(status_code=404, detail="passkeys_unavailable")
    ip = SEC.client_ip(request)
    no = _locked(ip)
    if no:
        return no
    now = time.time()
    with _pk_lock:
        if len(_pk_hits) > 1024:
            _pk_hits.clear()
        hits = [t for t in _pk_hits.get(ip, []) if now - t < 60.0]
        if len(hits) >= 20:
            return JSONResponse({"detail": "too_many_attempts", "retry_after": 60}, status_code=429)
        _pk_hits[ip] = hits + [now]
    try:
        return sec.passkey_auth_options(SEC, request)
    except ValueError:
        raise HTTPException(status_code=404, detail="no_passkeys")


@router.post("/api/auth/passkey/verify")
def passkey_verify(data: PasskeyData, request: Request):
    if not (SEC.enabled and sec.passkeys_usable(request, SEC)):
        raise HTTPException(status_code=404, detail="passkeys_unavailable")
    ip = SEC.client_ip(request)
    no = _locked(ip)
    if no:
        return no
    if not sec.passkey_auth_verify(SEC, request, data.challenge_id, data.credential):
        step = SEC.register_fail(ip)
        if step:
            return JSONResponse({"detail": "too_many_attempts", "retry_after": step}, status_code=429)
        return JSONResponse({"detail": "passkey_failed"}, status_code=401)
    SEC.register_success(ip)
    tok = SEC.create_session(request, data.remember)
    say("sec_log_login_pk", ip)
    resp = JSONResponse({"ok": True})
    _cookie(resp, request, tok, data.remember)
    return resp


@router.get("/api/v2/security/passkeys")
def passkeys(request: Request):
    rp, _ = sec.request_rp(request, SEC)
    return {"ok": True, "usable": bool(SEC.enabled and sec.passkeys_usable(request, SEC)), "https": sec.is_https(request, SEC),
            "lib": sec.passkeys_lib_ok(), "rp_id": rp, "items": sec.passkey_list(SEC, request)}


@router.post("/api/v2/security/passkeys/register/options")
def passkey_new_options(request: Request):
    if not (SEC.enabled and sec.passkeys_usable(request, SEC)):
        raise HTTPException(status_code=409, detail="passkeys_unavailable")
    d = sec.passkey_register_options(SEC, request)
    o = d.get("options") or {}
    if isinstance(o.get("rp"), dict):
        o["rp"]["name"] = "TrackForge"
    if isinstance(o.get("user"), dict):
        o["user"]["displayName"] = "TrackForge"
    return d


@router.post("/api/v2/security/passkeys/register/verify")
def passkey_new_verify(data: PasskeyData, request: Request):
    if not (SEC.enabled and sec.passkeys_usable(request, SEC)):
        raise HTTPException(status_code=409, detail="passkeys_unavailable")
    try:
        sec.passkey_register_verify(SEC, request, data.challenge_id, data.credential, data.name)
    except Exception as e:
        say("sec_log_pk_save_err", str(e)[:160])
        raise HTTPException(status_code=400, detail="passkey_register_failed")
    say("sec_log_pk_added", (data.name or "Passkey")[:60], SEC.client_ip(request))
    return {"ok": True, "items": sec.passkey_list(SEC, request)}


@router.delete("/api/v2/security/passkeys/{pid}")
def passkey_remove(pid: str, request: Request):
    return {"ok": sec.passkey_delete(SEC, pid), "items": sec.passkey_list(SEC, request)}


class EnableData(BaseModel):
    password: str = ""
    remember: bool = True


@router.post("/api/v2/security/enable")
def enable(data: EnableData, request: Request):
    if SEC.enabled:
        raise HTTPException(status_code=409, detail="already_enabled")
    if len(data.password or "") < sec.MIN_PASSWORD_LEN:
        raise HTTPException(status_code=400, detail="password_too_short")
    SEC.enable(data.password)
    tok = SEC.create_session(request, data.remember)       # who turns it on stays signed in
    say("sec_log_login_on", SEC.client_ip(request))
    resp = JSONResponse({"ok": True, "security": SEC.summary(request)})
    _cookie(resp, request, tok, data.remember)
    return resp


class DisableData(BaseModel):
    password: str = ""


@router.post("/api/v2/security/disable")
def disable(data: DisableData, request: Request):
    ip = SEC.client_ip(request)
    if SEC.enabled:
        no = _locked(ip)
        if no:
            return no
        if not SEC.check_password(data.password):
            step = SEC.register_fail(ip)
            if step:
                return JSONResponse({"detail": "too_many_attempts", "retry_after": step}, status_code=429)
            raise HTTPException(status_code=403, detail="bad_password")
        SEC.register_success(ip)
    SEC.disable()
    say("sec_log_login_off", ip)
    resp = JSONResponse({"ok": True, "security": SEC.summary(request)})
    resp.delete_cookie(sec.SESSION_COOKIE, path="/")
    return resp


class PasswordData(BaseModel):
    current: str = ""
    new: str = ""
    logout_others: bool = True


@router.post("/api/v2/security/password")
def password(data: PasswordData, request: Request):
    if not SEC.enabled:
        raise HTTPException(status_code=409, detail="not_enabled")
    ip = SEC.client_ip(request)
    no = _locked(ip)
    if no:
        return no
    if not SEC.check_password(data.current):
        SEC.register_fail(ip)
        raise HTTPException(status_code=403, detail="bad_password")
    if len(data.new or "") < sec.MIN_PASSWORD_LEN:
        raise HTTPException(status_code=400, detail="password_too_short")
    SEC.set_password(data.new, request, data.logout_others)
    say("sec_log_pw_changed_out" if data.logout_others else "sec_log_pw_changed", ip)
    return {"ok": True, "security": SEC.summary(request)}


class NetworkData(BaseModel):
    home_bypass: Optional[bool] = None
    home_networks: Optional[List[str]] = None
    behind_proxy: Optional[bool] = None
    trusted_proxies: Optional[List[str]] = None
    trust_cf_header: Optional[bool] = None
    public_stats: Optional[bool] = None


@router.post("/api/v2/security/network")
def network(data: NetworkData, request: Request):
    SEC.set_network_options(data.home_bypass, data.home_networks, data.behind_proxy, data.trusted_proxies, data.public_stats, data.trust_cf_header)
    return {"ok": True, "security": SEC.summary(request)}


@router.get("/api/v2/security/devices")
def devices(request: Request):
    return {"ok": True, "devices": SEC.devices(request)}


@router.delete("/api/v2/security/devices/{dev_id}")
def device_remove(dev_id: str):
    return {"ok": SEC.drop_device(dev_id)}


@router.post("/api/v2/security/devices/logout_others")
def logout_others(request: Request):
    return {"ok": True, "removed": SEC.drop_other_devices(request)}
