from __future__ import annotations
import asyncio, hashlib, hmac, html, re, secrets
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import parse_qsl, urlsplit
from fastapi import HTTPException
from starlette.responses import HTMLResponse, RedirectResponse, Response
COOKIE, LIFETIME = "__Host-pivot", 12 * 3600
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_GRANT = object()
def _raise(cond, exc):
    if cond: raise exc
def authority(origin: str, *, scheme: str = "https") -> str:
    url = urlsplit(origin)
    host, port = url.hostname or "", url.port
    valid = re.fullmatch(rf"(?:{_LABEL}\.)+[a-z][a-z0-9-]{{0,61}}[a-z0-9]", host)
    _raise(len(host) > 253 or not valid or host.endswith((".localhost", ".local", ".internal")) or port == 0, ValueError("需要规范的 HTTPS 域名"))
    _raise(scheme not in {"http", "https"}, ValueError("没有批准的入口协议"))
    expected = host if port in (None, 80 if scheme == "http" else 443) else f"{host}:{port}"
    _raise(origin != f"{scheme}://{expected}", ValueError("入口必须与批准协议和来源一致，不包含凭据、路径或尾斜杠"))
    return expected
def same_origin(headers, method, origin, *, page=False, scheme="https"):
    bad = headers.getlist("host") != [authority(origin, scheme=scheme)] or any(k in {"forwarded", "x-real-ip"} or k.startswith("x-forwarded-") for k in headers)
    if bad: return False
    sources, sites = headers.getlist("origin"), headers.getlist("sec-fetch-site")
    if method not in ("GET", "HEAD") or sources: return sources == [origin] and sites in ([], ["same-origin"])
    return (
        page
        and sites in (["same-site"], ["cross-site"])
        and headers.getlist("sec-fetch-mode") == ["navigate"]
        and headers.getlist("sec-fetch-dest") == ["document"]
    ) or sites in ([], ["none"], ["same-origin"])
def grant(scope, device):
    return dict(scope, **{"pivot.cloud_owner": (_GRANT, device)})
def require_cloud_owner(request, settings):
    origin = getattr(settings, "cloud_origin", "")
    principal = request.scope.get("pivot.cloud_owner")
    ingress = getattr(settings, "intranet_ingress_uid", None)
    scheme = "https" if ingress is None else "http"
    if ingress is not None:
        from .peer import peer_uid
        _raise(peer_uid(request.scope) != ingress, HTTPException(403, "仅允许受保护的内网入口"))
    valid = (
        origin and isinstance(principal, tuple) and len(principal) == 2
        and principal[0] is _GRANT and isinstance(principal[1], Device)
        and principal[1].active and request.scope.get("type") == "http"
        and request.scope.get("scheme") == scheme
        and same_origin(request.headers, request.scope["method"], origin, scheme=scheme)
    )
    _raise(not valid, HTTPException(403, "请通过已授权的云端主人会话进入"))
    return principal[1]
@dataclass
class Device:
    label: str
    issued: str
    until: float
    id: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    binding: str = field(default_factory=lambda: secrets.token_urlsafe(24), repr=False)
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(24), repr=False)
    revoked: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    @property
    def active(self):
        return not self.revoked.is_set() and monotonic() < self.until
class Sessions:
    def __init__(self, config, derive):
        self._records, self._salt, self._hash, self._derive = {}, bytes.fromhex(config["salt"]), config["hash"], derive
        _raise(len(self._salt) != 16 or not re.fullmatch("[0-9a-f]{64}", self._hash), ValueError("请检查云端登录配置"))
        self._attempts, self._verifying = deque(), asyncio.Lock()
    def resolve(self, request):
        raw = request.cookies.get(COOKIE, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw): return None
        result = self._records.get(hashlib.sha256(raw.encode()).digest())
        return result if result and result.active else None
    def _revoke(self, device):
        if device: device.revoked.set()
        self._records = {key: item for key, item in self._records.items() if item.active}
    async def login(self, request):
        if request.method == "GET": return _login_form()
        fields, password = await _form(request), ""
        password = fields.get("password", "")
        if not 1 <= len(password) <= 256: return _login_form("请检查密码。")
        now = monotonic()
        while self._attempts and now - self._attempts[0] >= 60: self._attempts.popleft()
        if self._verifying.locked() or len(self._attempts) >= 8:
            return HTMLResponse(
                _page("稍后重试", '<a href="/login">请稍后再登录</a>'),
                429,
                headers={"Retry-After": "60"},
            )
        async with self._verifying:
            self._attempts.append(now)
            actual = await asyncio.to_thread(self._derive, password, self._salt)
            if not hmac.compare_digest(actual, self._hash): return _login_form("密码不正确，请重试。")
        self._attempts.clear()
        self._revoke(self.resolve(request))
        if len(self._records) >= 16: self._revoke(next(iter(self._records.values())))
        token = secrets.token_urlsafe(32)
        mobile = re.search(r"Mobile|Android|iPhone|iPad", request.headers.get("user-agent", ""), re.I)
        self._records[hashlib.sha256(token.encode()).digest()] = Device(
            "手机或平板" if mobile else "电脑或其他设备",
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            monotonic() + LIFETIME,
        )
        response = RedirectResponse("/pivot2/", 303)
        response.set_cookie(COOKIE, token, max_age=LIFETIME, path="/", secure=True, httponly=True, samesite="strict")
        return response
    async def manage(self, request, current):
        if request.method == "GET":
            rows = [
                f'<form method="post" action="{("/logout" if item is current else "/devices/revoke")}">'
                f'<strong>{item.label}</strong><p>{item.issued}</p>'
                f'<input type="hidden" name="csrf" value="{current.csrf}">'
                f'<input type="hidden" name="id" value="{item.id}">'
                f'<button type="submit">{("退出本机" if item is current else "移除")}</button></form>'
                for item in self._records.values() if item.active
            ]
            return HTMLResponse(_page("登录设备", "".join(rows) + '<a href="/pivot2/">返回工作台</a>'))
        fields = await _form(request)
        if not hmac.compare_digest(current.csrf.encode(), fields.get("csrf", "").encode()): return Response(status_code=403)
        if request.url.path == "/logout":
            self._revoke(current)
            response = RedirectResponse("/login", 303)
            response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
            return response
        target = next((item for item in self._records.values() if item.id == fields.get("id")), None)
        if not target or target is current: return Response(status_code=404)
        self._revoke(target)
        return RedirectResponse("/devices", 303)
async def _form(request):
    if request.headers.getlist("content-type") != ["application/x-www-form-urlencoded"]: return {}
    try: pairs = parse_qsl((await request.body()).decode("ascii"), strict_parsing=True, max_num_fields=3, errors="strict")
    except ValueError: return {}
    result = dict(pairs)
    return result if len(result) == len(pairs) else {}
def _page(title, content):
    return (
        f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">'''
        f'''<meta name="viewport" content="width=device-width,initial-scale=1">'''
        f'''<title>{title} · Pivot</title><style>'''
        f''':root{{color-scheme:light dark;font:16px system-ui}}body{{margin:0;'''
        f'''display:grid;place-items:center;min-height:100svh;background:Canvas}}'''
        f'''main{{box-sizing:border-box;width:min(360px,92vw);padding:28px 20px}}'''
        f'''h1{{font-size:24px;letter-spacing:-.5px}}p{{font-size:14px;'''
        f'''opacity:.76}}input,button{{box-sizing:border-box;display:block;'''
        f'''margin-top:10px;border-radius:12px;padding:12px;font:inherit;width:100%;'''
        f'''border:1px solid #adb5c5}}form{{border-top:1px solid #8b99b53a;'''
        f'''padding:20px 0}} a{{color:LinkText}}button{{background:#2459d7;'''
        f'''color:white;cursor:pointer;border:0}}button:hover{{background:#194ecb}}'''
        f'''button:active{{transform:translateY(1px)}}</style>'''
        f'''<main><h1>{title}</h1>{content}</main></html>'''
    )
def _login_form(error=""):
    content = (
        f'''<form method="post" action="/login"><label>主人密码'''
        f'''<input type="password" name="password" required maxlength="256"'''
        f''' autocomplete="current-password" autofocus></label><p role="alert">'''
        f'''{html.escape(error)}</p><button type="submit">进入工作台</button></form>'''
    )
    return HTMLResponse(_page("登录 Pivot", content), 403 if error else 200)
