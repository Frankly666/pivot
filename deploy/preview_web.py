"""Single unforwarded Web origin for this private preview, not a public proxy."""
import asyncio
import hmac
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs

import httpx
import uvicorn
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.websockets import WebSocket

from pivot_app.main import AppSettings, create_app
from pivot_app.model_catalog import ConsoleDto, ModelCatalog, local_console_backend, private_key_file
from pivot_app.api.coding_projects import private_web

FORM = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>登录 Pivot</title><style>
body{display:grid;place-items:center;height:95vh;background:#f5f6f8;color:#222;font:15px system-ui}
form{padding:32px;background:white;border-radius:18px;box-shadow:0 8px 32px #1425540b}
input,button{display:block;padding:10px;border:1px solid #dce0e9;border-radius:9px;margin-top:10px;font:inherit}
button{background:#455be1;color:white;width:100%}</style>
<form method="post" action="/login"><h2>Pivot</h2><label>本机登录密码
<input type="password" name="password" required autofocus autocomplete="current-password"></label>
<button>进入工作台</button></form></html>"""


class BrowserSession:
    # One owner, one boot. A successful sign-in replaces the previous ticket.
    def __init__(self):
        self.ticket = ""
        self.until = 0.0

    def issue(self):
        self.ticket = secrets.token_urlsafe(32)
        self.until = monotonic() + 12 * 60 * 60
        return self.ticket

    def accepts(self, candidate):
        return monotonic() < self.until and hmac.compare_digest(candidate.encode(), self.ticket.encode())


async def login(request, session, cfg, derive):
    headers = {"cache-control": "no-store", "content-security-policy":
               "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"}
    if request.method == "GET":
        return HTMLResponse(FORM, headers=headers)
    if (request.method != "POST" or request.headers.get("content-type") != "application/x-www-form-urlencoded"
            or not request.headers.get("content-length", "").isdigit()
            or int(request.headers["content-length"]) > 4096):
        return Response(status_code=403)
    password = parse_qs((await request.body()).decode("ascii", errors="replace")).get("password", [""])[0]
    hashed = await asyncio.to_thread(derive, password, bytes.fromhex(cfg["salt"]))
    if not hmac.compare_digest(hashed, cfg["hash"]):
        return HTMLResponse(FORM.replace("<h2>Pivot</h2>", "<h2>密码不正确</h2>"), 403, headers=headers)
    response = RedirectResponse("/pivot2/", status_code=303, headers=headers)
    response.set_cookie("pivot_preview", session.issue(), httponly=True, samesite="strict")
    return response


class LocalCatalog(ModelCatalog):
    """Private preview uses the official cookie only on the server, never as a browser session."""
    def __init__(self, settings):
        super().__init__(settings)
        self.backend = local_console_backend(settings.model_console_backend,
                                             httpx.URL(settings.model_gateway_url).port or 80)
        if not self.backend:
            raise ValueError("expected the official local console")
        self._timeout = settings.model_catalog_timeout
        self._console_key = private_key_file(settings.model_console_key_file).read_text().strip()
        if not self._console_key:
            raise ValueError("console key file is empty")
        self._gateway_key = settings.model_api_key
        self._lock = Lock()
        self._opening = Lock()
        self._cookies = {}

    def _console_get(self, url, **kwargs):
        with httpx.Client(trust_env=False) as client:
            return client.get(url, **kwargs)

    def _open_session(self):
        with self._opening:
            if self.session():
                return
            with httpx.Client(trust_env=False, timeout=self._timeout) as client:
                response = client.post(self.backend + "/_magpie/sign-in", data={"key": self._console_key})
                cookies = {c.name: c.value for c in response.cookies.jar if c.name.startswith("magpie_web_")}
                if response.status_code not in {302, 303} or not cookies or not all(cookies.values()):
                    raise ValueError("official console sign-in failed")
                client.cookies.clear()
                client.cookies.update(cookies)
                if client.get(self.backend + "/api/state").status_code != 200:
                    raise ValueError("official console session failed")
            with self._lock:
                self._cookies = cookies

    def console_response(self, headers, _browser_cookies):
        blocked = self.console_deployment(headers)
        if blocked:
            return blocked, []
        view = self.console_dto()
        if view.state != "ready":
            return view, []
        try:
            self._open_session()
        except (httpx.HTTPError, OSError, ValueError):
            return ConsoleDto(state="blocked", message="无法建立本机 Magpie 工作台会话。请稍后重新打开。"), []
        return view.model_copy(update={"message": "本机 Magpie 官方工作台；请在 Providers 配置供应商。"}), []

    def session(self):
        with self._lock:
            return self._cookies

    def invalidate(self, previous):
        with self._lock:
            if self._cookies is previous:
                self._cookies = {}

    def contains_private_key(self, body, cookies):
        return any(key and key.encode() in body for key in (self._console_key, self._gateway_key, *cookies.values()))


async def console(request, catalog):
    path = request.url.path.removeprefix("/magpie")
    if (not path.startswith("/") or path.startswith("//") or "\\" in path or
            any(part in {".", ".."} for part in path.split("/"))):
        return Response(status_code=400)
    if path.rstrip("/") == "/_magpie/sign-in":
        return Response(status_code=404)  # Only the server performs the official sign-in.
    cookies = catalog.session()
    if not cookies:
        return Response("请从 Pivot 工作台重新打开 Magpie。", status_code=401)
    headers = {k: request.headers[k] for k in ("accept", "content-type") if k in request.headers}
    url = httpx.URL(catalog.backend).copy_with(path=path, query=request.scope["query_string"])
    async with httpx.AsyncClient(trust_env=False, cookies=cookies, timeout=30) as client:
        try:
            upstream = await client.request(request.method, url, headers=headers, content=await request.body())
        except httpx.HTTPError:
            return Response(status_code=502)
    if upstream.status_code == 401:
        catalog.invalidate(cookies)
        return Response("Magpie 会话已失效。请从 Pivot 工作台重新打开。", status_code=401)
    media = upstream.headers.get("content-type", "application/octet-stream")
    location = upstream.headers.get("location", "")
    body = upstream.content
    if catalog.contains_private_key(body, cookies) or catalog.contains_private_key((media + location).encode(), cookies):
        return Response("本机管理凭据不会发到浏览器。", status_code=502)
    if "javascript" in media or "text/html" in media:
        for quote in (b'"', b"'", b"`"):
            body = body.replace(quote + b"/api/", quote + b"/magpie/api/")
    safe = {"content-type": media, "cache-control": "no-store", "referrer-policy": "same-origin",
            "content-security-policy": "frame-ancestors 'self'", "x-content-type-options": "nosniff"}
    if location.startswith("/") and not location.startswith("//") and "\\" not in location:
        safe["location"] = "/magpie" + location
    return Response(body, status_code=upstream.status_code, headers=safe)


def web(settings, cfg, derive):
    catalog = LocalCatalog(settings)
    app = create_app(settings, catalog=catalog)
    session = BrowserSession()
    static = StaticFiles(directory=settings.root_dir / "frontend/dist", html=True)
    host = f"127.0.0.1:{settings.port}"

    async def entry(scope, receive, send):
        if scope["type"] == "lifespan":
            return await app(scope, receive, send)
        websocket = scope["type"] == "websocket"
        headers, path = Headers(scope=scope), scope["path"]
        worker = path.startswith("/api/v1/worker/") and "origin" not in headers and not websocket
        mutating = websocket or scope.get("method") not in ("GET", "HEAD")
        origin_required = "origin" in headers or (mutating and not worker)
        bad = (headers.getlist("host") != [host] or "forwarded" in headers or
               any(k.startswith("x-forwarded-") for k in headers) or
               (origin_required and headers.getlist("origin") != [f"http://{host}"]))
        if path.startswith("/magpie/") and "sec-fetch-site" in headers:
            bad |= headers.getlist("sec-fetch-site") not in (["same-origin"], ["none"])
        if bad:
            response = Response(status_code=403)
        elif worker or path == "/api/health":
            return await app(scope, receive, send)
        elif path == "/" and not websocket:
            response = RedirectResponse("/pivot2/")
        elif path == "/login" and not websocket:
            response = await login(Request(scope, receive), session, cfg, derive)
        else:
            try:
                # Authenticate the browser with a per-boot ticket. Keep the stable owner
                # identity used by navigation HMACs entirely inside the control plane.
                candidate = HTTPConnection(scope).cookies.get("pivot_preview", "")
                if not session.accepts(candidate):
                    raise HTTPException(403)
                clean = [(k, v) for k, v in scope["headers"] if k.lower() != b"cookie"]
                clean.append((b"cookie", b"pivot_owner=" + settings.terminal_cookie.encode()))
                internal = dict(scope, headers=clean)
                private_web(HTTPConnection(internal), settings)
            except HTTPException:
                response = (RedirectResponse("/login") if path == "/pivot2/" and not mutating
                            else Response(status_code=403))
            else:
                if path.startswith("/pivot2/api/"):
                    return await app(dict(internal, path=path[7:], raw_path=scope["raw_path"][7:]), receive, send)
                if path.startswith("/pivot2/") and not websocket and not mutating:
                    try:
                        return await static(dict(scope, path=path[7:]), receive, send)
                    except HTTPException:
                        return await Response(status_code=404)(scope, receive, send)
                if path.startswith("/magpie/") and not websocket:
                    response = await console(Request(scope, receive), catalog)
                else:
                    response = Response(status_code=404)
        if websocket:
            return await WebSocket(scope, receive, send).close(code=1008)
        return await response(scope, receive, send)
    return entry


def serve(sock, port, database, gateway, backend, state, root, cfg, derive, *children):
    settings = AppSettings(root_dir=root, port=port, database_url=database, use_fake_router=False,
                           admin_token=secrets.token_urlsafe(32), router_model="", coding_projects={},
                           terminal_cookie=(state / "owner.key").read_text().strip(),
                           model_gateway_url=gateway, model_api_key=(state / "gateway.key").read_text().strip(),
                           model_console_mode="same-origin", model_console_backend=backend,
                           model_console_key_file=str(state / "console.key"),
                           artifacts_dir=state / "blobs", attachments_dir=state / "attachments")
    config = uvicorn.Config(web(settings, cfg, derive), host="127.0.0.1", port=port, proxy_headers=False,
                            log_level="warning", access_log=False, timeout_graceful_shutdown=10)
    server = uvicorn.Server(config)

    async def run():
        async def monitor():
            while not server.should_exit:
                if any(child.poll() is not None for child in children):
                    server.should_exit = True
                    raise RuntimeError("private service stopped")
                await asyncio.sleep(.25)
        watcher = asyncio.create_task(monitor())
        print(f"浏览器打开 http://127.0.0.1:{port}/pivot2/ · 按 Ctrl+C 停止", flush=True)
        await server.serve(sockets=[sock])
        await watcher
    asyncio.run(run())
