"""Owner-only cloud UI on a private Unix socket and a *separate* Worker listener."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import os
import re
from contextlib import suppress
from time import monotonic

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from pivot_release_update.web import CONTROL_ROUTES
from .access import COOKIE, ENDPOINT, OwnerAccess
from .auth import Sessions, authority, grant, same_origin
from .peer import peer_uid
from .routes import browser_route, cloud_routes, workbench_route, worker_route

_STATIC = re.compile(r"/pivot2/(?:images|assets)/(?:[a-zA-Z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9._-]*")
_FORM_ROUTES = {"/login", "/devices/revoke", "/logout"}
_DRAFT_POSTS = frozenset(
    "/api/v1/user/capability-drafts/" + action for action in ("preview", "confirm", "list", "publish-skill")
)
# Gateway sees the public /pivot2 prefix around the exact /api/v1/user/feedback route.
_FEEDBACK_WRITE = "/pivot2/api/v1/user/feedback"
_FEEDBACK_BODY_LIMIT = 12 * 1024 * 1024 * 4 // 3 + 65536
_HEADERS = {
    "cache-control": "private, no-store",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "x-frame-options": "DENY",
    "strict-transport-security": "max-age=31536000",
}
_BASE = "base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; "
_FORMS = _BASE + "default-src 'none'; style-src 'unsafe-inline'"
_DATA = "default-src 'none'; frame-ancestors 'none'; sandbox"


def _index(directory, *, intranet=False, native_magpie=False):
    if native_magpie and not intranet:
        raise ValueError("原生 Magpie 入口只允许 intranet-http")
    page = (directory / "index.html").read_text(encoding="utf-8")
    if page.count("<head>") != 1:
        raise ValueError("Pivot Web build missing head")
    # Authorize the packaged first-paint script by hash, never all inline scripts.
    hashes = ["'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
              for body in re.findall("<script>(.*?)</script>", page, re.S)]
    frame_src = "'self'" if native_magpie else "'none'"
    policy = (_BASE + "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
              "font-src 'self' data:; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
              "frame-src " + frame_src + "; script-src 'self' " + " ".join(hashes))
    marker = '<head><meta name="pivot-cloud" content="1">'
    if intranet:
        marker += '<meta name="pivot-intranet-http" content="1">'
    if native_magpie:
        marker += '<meta name="pivot-native-magpie" content="/magpie/">'
    return page.replace("<head>", marker), policy.rstrip()


def _bounded(headers, maximum):
    lengths = headers.getlist("content-length")
    return (len(lengths) == 1 and re.fullmatch(r"[0-9]{1,9}", lengths[0])
            and int(lengths[0]) <= maximum and "transfer-encoding" not in headers)


def _canonical(scope):
    raw = scope.get("raw_path", b"")
    # All reviewed route parts and packaged asset names are plain ASCII.
    return (raw == scope["path"].encode()
            and not any(c in raw for c in (b"//", b"\\", b"/.", b"\x00")) and b"%" not in scope["path"].encode())


def _allow_write(request, business):
    headers, path = request.headers, request.url.path
    if path.endswith("/attachments"):
        return (headers.getlist("content-type") == ["application/octet-stream"]
                and len(headers.getlist("x-attachment-name")) == 1 and _bounded(headers, 8 << 20))
    types = headers.getlist("content-type")
    limit = (_FEEDBACK_BODY_LIMIT if not business and request.method == "POST"
             and path == _FEEDBACK_WRITE else 65536 if business else 1 << 20)
    return (len(types) == 1 and types[0].split(";")[0].strip().lower() == "application/json"
            and _bounded(headers, limit)
            and (not business or headers.getlist("x-pivot-intent") == ["cloud"]))


async def _stream(app, scope, receive, send, device):
    """Closing a session terminates active streams too, even while the bus is idle."""
    opened = False

    async def deliver(message):
        nonlocal opened
        if device.active:
            await send(message)
            opened = message["type"] == "http.response.start" or message.get("more_body", False)

    stream = asyncio.create_task(app(scope, receive, deliver))
    revoked = asyncio.create_task(device.revoked.wait())
    try:
        await asyncio.wait((stream, revoked), timeout=max(0, device.until - monotonic()),
                           return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (stream, revoked):
            task.cancel()
        await asyncio.gather(stream, revoked, return_exceptions=True)
    if not stream.cancelled():
        stream.result()
    if opened:
        with suppress(OSError):
            await send({"type": "http.response.body", "body": b""})


class Gateway:
    def __init__(self, app, config, derive, uds_path, business_routes, *, web_root=None, owner_state=None):
        self.app = app
        self.settings = app.state.settings
        self.origin = self.settings.cloud_origin
        self.ingress_uid = self.settings.intranet_ingress_uid
        self.scheme = "http" if self.ingress_uid is not None else "https"
        self.host = authority(self.origin, scheme=self.scheme)
        self.uds_path = uds_path
        self.release_control = getattr(app.state, "release_control", None)
        self.release_fence = getattr(app.state, "release_fence", None)
        self.release_profile = getattr(app.state, "release_profile", None)
        self.owner_workbench = bool(config.get("owner_workbench", False))
        self.business = cloud_routes(set(business_routes) | (CONTROL_ROUTES if self.release_control else set()))
        self.sessions = Sessions(config, derive) if self.ingress_uid is None else None
        contract = "pivot2-intranet-http-v1" if self.ingress_uid is not None else "pivot2-cloud-v1"
        self.identity = {"contract": contract, "version": config["version"], "instance": config["instance_id"]}
        # A stable, separate library for this one approved intranet owner. Never
        # expose the local owner cookie or reuse a local/ordinary HTTPS namespace.
        self.draft_libraries = None
        if self.ingress_uid is not None and re.fullmatch("[0-9a-f]{32}", config["instance_id"]):
            key = self.settings.terminal_cookie
            if len(key) >= 32:
                scope = f"pivot/intranet-drafts/v1/{config['instance_id']}/{self.ingress_uid}/{self.origin}"
                self.draft_libraries = tuple(
                    library + "_" + hmac.digest(key.encode(), f"{scope}/{library}".encode(), "sha256").hex()[:48]
                    for library in ("toolbox", "designs")
                )
        if self.release_profile is not None and (web_root is None
                or len({self.ingress_uid, self.release_profile.app_uid, self.release_profile.controller_uid}) != 3
                or self.ingress_uid is None):
            raise ValueError("managed release needs a selected Web slot and three separate identities")
        if (self.ingress_uid is not None) != (owner_state is not None):
            raise ValueError("内网实例需要独立的持久化访问目录")
        self.access = OwnerAccess(owner_state) if owner_state is not None else None
        self.web_root = self.settings.root_dir if web_root is None else web_root
        self.directory = self.web_root / "frontend" / "dist"
        self.static = StaticFiles(directory=self.directory)
        native_magpie = "native_magpie_path" in config
        if native_magpie and (self.ingress_uid is None or config["native_magpie_path"] != "/magpie/"):
            raise ValueError("原生 Magpie 入口只允许 intranet-http 的精确值 /magpie/")
        self.magpie = None
        if native_magpie:
            from deploy.preview_web import LocalCatalog
            self.magpie = LocalCatalog(self.settings)
        self.page, self.policy = _index(
            self.directory, intranet=self.ingress_uid is not None, native_magpie=native_magpie)
        if self.access:
            self.page = self.page.replace("<head>", '<head><meta name="pivot-owner-access" content="1">')
        self._checked = 0.0

    def _db_ready(self):
        with self.app.state.ledger.readonly() as db:
            db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()

    async def _health(self):
        # This is a component check, not an external TLS, Provider or Worker assertion.
        if monotonic() >= self._checked:
            try:
                await asyncio.wait_for(asyncio.to_thread(self._db_ready), timeout=2)
            except (SQLAlchemyError, TimeoutError, OSError):
                return JSONResponse({"ok": False}, 503)
            self._checked = monotonic() + 3
        return JSONResponse({"ok": True, **self.identity})

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await WebSocket(scope, receive, send).close(code=1008)
        headers = Headers(scope=scope)
        path, method = scope["path"], scope["method"]
        # These tuples come from the accepted sockets, never from the headers.
        if scope.get("server") == ("127.0.0.1", self.settings.port):
            if (scope.get("client") and scope["client"][0] == "127.0.0.1"
                    and headers.getlist("host") == [f"127.0.0.1:{self.settings.port}"]
                    and not {"origin", "cookie", "forwarded", "sec-fetch-site", "x-real-ip"}.intersection(headers)
                    and not any(k.startswith("x-forwarded-") for k in headers) and _canonical(scope)
                    and (worker_route(method, path) or (
                        self.access and method == "POST" and path == "/api/v1/worker/enroll"
                        and headers.getlist("content-type") == ["application/json"] and _bounded(headers, 4096)))):
                fence = self.release_fence
                if fence is not None and (not self.app.state.release_runtime_ready or not fence.writes_enabled or
                        path == "/api/v1/worker/claim" and not fence.claims_enabled):
                    return await Response(status_code=503, headers={"Retry-After": "2"})(scope, receive, send)
                if path == "/api/v1/worker/enroll":
                    scope = {**scope, "pivot.text_enrollment": True}
                return await self.app(scope, receive, send)  # existing Worker HMAC still required
            return await Response(status_code=404)(scope, receive, send)

        # The HTTPS terminator is trusted only over the named private socket.
        # Older supported Uvicorn reports both addresses as None on AF_UNIX;
        # TCP always carries its bound server and peer addresses.
        unix = (scope.get("server") == (self.uds_path, None) or
                (scope.get("server") is None and scope.get("client") is None))
        if not unix:
            return await Response(status_code=403)(scope, receive, send)
        return await self.owner_web(dict(scope, scheme=self.scheme), receive, send)

    async def owner_web(self, scope, receive, send):
        """Web policy after authenticated transport; no forwarded values are consumed."""
        headers = Headers(scope=scope)
        path, method = scope["path"], scope["method"]
        policy = _FORMS
        internal = False

        async def secure(message):
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out.update(_HEADERS)
                if intranet:
                    del out["strict-transport-security"]
                out["content-security-policy"] = policy
                if internal:
                    # No backend session, redirects or CORS grants cross this boundary.
                    for name in ("set-cookie", "location", "access-control-allow-origin",
                                 "access-control-allow-credentials"):
                        if name in out:
                            del out[name]
                    if out.get("content-type", "").startswith("text/event-stream"):
                        out["x-accel-buffering"] = "no"
            await send(message)

        intranet = self.ingress_uid is not None
        if (scope.get("scheme") != self.scheme or not _canonical(scope) or len(headers.getlist("cookie")) > 1
                or not same_origin(headers, method, self.origin, page=path in ("/", "/login", "/pivot2/"),
                                   scheme=self.scheme)):
            return await Response(status_code=403)(scope, receive, secure)
        if intranet:
            # The dedicated ingress and Pivot session are independent checks.
            # Only that connector can open private pages; the service user can probe local health.
            peer = peer_uid(scope)
            if ({"authorization", "proxy-authorization"}.intersection(headers)
                    or "cookie" in headers and (not self.access or peer != self.ingress_uid)):
                return await Response(status_code=403)(scope, receive, secure)
            if (self.release_profile is not None and self.release_fence is not None
                    and peer == self.release_profile.controller_uid and method == "GET"
                    and path == "/api/health" and scope.get("query_string", b"") in (b"", b"view=release-inventory")):
                from pivot_release_update.attestation import report
                try:
                    body = await asyncio.wait_for(asyncio.to_thread(
                        report, self.app, self.release_fence, self.release_profile, self.web_root,
                        scope.get("query_string") == b"view=release-inventory"), timeout=3)
                    response = JSONResponse(body)
                except Exception:
                    response = JSONResponse({"ok": False}, status_code=503)
                return await response(scope, receive, secure)
            if peer != self.ingress_uid:
                response = (await self._health() if peer == os.geteuid() and method == "GET" and path == "/api/health"
                            else Response(status_code=403))
                return await response(scope, receive, secure)
            if path in _FORM_ROUTES or path == "/devices":
                return await Response(status_code=404)(scope, receive, secure)
        request = Request(scope, receive)
        device = self.access.resolve(request) if intranet else self.sessions.resolve(request)
        if self.access:
            if path == ENDPOINT and not scope.get("query_string"):
                if method == "POST" and (not _bounded(headers, 4096)
                        or headers.getlist("content-type") != ["application/json"]):
                    return await Response(status_code=400)(scope, receive, secure)
                response = await self.access.handle(request)
                return await response(scope, receive, secure)
            if path == ENDPOINT + "/check" and method == "GET":
                return await Response(status_code=204 if device else 401)(scope, receive, secure)
            # Only the generic boot document and packaged assets are public.
            if not device and not (method == "GET" and (
                    path in ("/", "/pivot2/", "/pivot2/index.html") or _STATIC.fullmatch(path))):
                denied = 403 if request.cookies and COOKIE not in request.cookies else 401
                return await Response(status_code=denied)(scope, receive, secure)
        if self.magpie and device and path.startswith("/magpie/"):
            # Only this explicitly approved console can sit beside Pivot.
            # Its upstream login and cookies never enter the browser.
            import httpx
            from deploy.preview_web import console
            if method != "GET" and (method not in ("POST", "PUT", "PATCH", "DELETE")
                                    or not _bounded(headers, 2 << 20)):
                return await Response(status_code=403)(scope, receive, secure)
            if self.release_fence and (not self.release_fence.claims_enabled or not self.app.state.release_runtime_ready):
                return await Response(status_code=503)(scope, receive, secure)
            try:
                await asyncio.to_thread(self.magpie._open_session)
            except (httpx.HTTPError, ValueError, OSError):
                return await Response("无法连接 Magpie，请检查服务后重新打开。", 502)(scope, receive, secure)
            if not device.active:
                return await Response(status_code=401)(scope, receive, secure)
            response = await console(request, self.magpie)
            if not device.active:
                return await Response(status_code=401)(scope, receive, secure)
            return await response(scope, receive, send)
        if method == "POST" and path in _FORM_ROUTES and not _bounded(headers, 4096):
            response = Response(status_code=413)
        elif path == "/api/health" and method == "GET":
            response = await self._health()
        elif path == "/" and method == "GET":
            response = RedirectResponse("/pivot2/", 303)
        elif path == "/login" and method in ("GET", "POST"):
            response = await self.sessions.login(request)
        elif device is None and not self.access:
            response = (RedirectResponse("/login", 303) if path in ("/pivot2/", "/devices") and method == "GET"
                        else Response(status_code=401))
        elif (method, path) in {("GET", "/devices"), ("POST", "/devices/revoke"), ("POST", "/logout")}:
            response = await self.sessions.manage(request, device)
        elif path in ("/pivot2/", "/pivot2/index.html") and method == "GET":
            policy = self.policy
            response = HTMLResponse(self.page)
        elif method == "GET" and _STATIC.fullmatch(path) and not path.endswith(".map"):
            policy = self.policy
            try:
                response = await self.static.get_response(path[8:], scope)
            except HTTPException:
                response = Response(status_code=404)
        elif path.startswith("/pivot2/api/"):
            api = path[7:]
            draft = intranet and method == "POST" and api in _DRAFT_POSTS
            if draft and (not self.draft_libraries or scope.get("query_string")
                          or headers.getlist("content-type") != ["application/json"] or not _bounded(headers, 16384)):
                return await Response(status_code=403)(scope, receive, secure)
            business = (method, api) in self.business or draft
            # Status is a read-only projection, never a write/refresh/upgrade path.
            release_status = ((intranet or self.release_control is not None) and method == "GET"
                              and api == "/api/v1/user/release-status" and not scope.get("query_string"))
            allowed_ui = workbench_route(method, api) if self.owner_workbench else browser_route(method, api)
            if not business and not allowed_ui and not release_status:
                response = Response(status_code=404)
            elif ("peer_id" in request.query_params or request.query_params.getlist("channel") not in ([], ["web"])
                  or (method != "GET" and not _allow_write(request, business))):
                response = Response(status_code=403)
            elif (self.release_fence is not None and not release_status
                    and (not self.release_fence.claims_enabled or not self.app.state.release_runtime_ready)):
                response = JSONResponse({"detail": "更新期间工作台暂不可用。"}, 503,
                                        headers={"Retry-After": "2"})
            else:
                policy, internal = _DATA, True
                clean = [(k, v) for k, v in scope["headers"] if k.lower() not in (b"cookie", b"authorization")]
                child = grant(dict(scope, headers=clean, path=api, raw_path=scope["raw_path"][7:]), device)
                if draft:
                    child["pivot.intranet_drafts"] = self.draft_libraries
                if api.endswith("/stream"):
                    return await _stream(self.app, child, receive, secure, device)
                return await self.app(child, receive, secure)
        else:
            response = Response(status_code=404)
        return await response(scope, receive, secure)
