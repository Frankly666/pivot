"""The authenticated cloud edge holds the only authority to grant an owner request.

Single owner, one process. Authentication survives neither expiry nor a restart;
identity in the ledger does. Raw session tokens never enter an application scope.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import re
import secrets
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import parse_qsl, urlsplit

from fastapi import HTTPException
from starlette.responses import HTMLResponse, RedirectResponse, Response

COOKIE = "__Host-pivot"
LIFETIME = 12 * 3600
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_GRANT = object()


def authority(origin: str, *, scheme: str = "https") -> str:
    """Use the installer-pinned HTTPS name, never a client or proxy-supplied URL."""
    url = urlsplit(origin)
    host, port = url.hostname or "", url.port
    if (len(host) > 253 or not re.fullmatch(rf"(?:{_LABEL}\.)+[a-z][a-z0-9-]{{0,61}}[a-z0-9]", host)
            or host.endswith((".localhost", ".local", ".internal")) or port == 0):
        raise ValueError("需要规范的 HTTPS 域名")
    if scheme not in {"http", "https"}:
        raise ValueError("没有批准的入口协议")
    expected = host if port in (None, 80 if scheme == "http" else 443) else f"{host}:{port}"
    if origin != f"{scheme}://{expected}":
        raise ValueError("入口必须与批准协议和来源一致，不包含凭据、路径或尾斜杠")
    return expected


def same_origin(headers, method, origin, *, page=False, scheme="https"):
    if (headers.getlist("host") != [authority(origin, scheme=scheme)]
            or any(k in {"forwarded", "x-real-ip"} or k.startswith("x-forwarded-") for k in headers)):
        return False
    sources = headers.getlist("origin")
    sites = headers.getlist("sec-fetch-site")
    if method not in ("GET", "HEAD") or sources:
        return sources == [origin] and sites in ([], ["same-origin"])
    # An external link may land on a top-level login/UI page, not a private API.
    if (page and sites in (["same-site"], ["cross-site"]) and headers.getlist("sec-fetch-mode") == ["navigate"]
            and headers.getlist("sec-fetch-dest") == ["document"]):
        return True
    return sites in ([], ["none"], ["same-origin"])


def grant(scope, device):
    """Only the owner gateway may attach this process-local capability."""
    return dict(scope, **{"pivot.cloud_owner": (_GRANT, device)})


def require_cloud_owner(request, settings):
    origin = getattr(settings, "cloud_origin", "")
    principal = request.scope.get("pivot.cloud_owner")
    ingress = getattr(settings, "intranet_ingress_uid", None)
    scheme = "https" if ingress is None else "http"
    if ingress is not None:
        from .peer import peer_uid
        if peer_uid(request.scope) != ingress:
            raise HTTPException(403, "仅允许受保护的内网入口")
    if (not origin or not isinstance(principal, tuple) or len(principal) != 2 or principal[0] is not _GRANT
            or not isinstance(principal[1], Device) or not principal[1].active
            or request.scope.get("type") != "http" or request.scope.get("scheme") != scheme
            or not same_origin(request.headers, request.scope["method"], origin, scheme=scheme)):
        raise HTTPException(403, "请通过已授权的云端主人会话进入")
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
    """Bounded memory-only registry. No database bearer strings or global ticket swaps."""
    def __init__(self, config, derive):
        self._records: dict[bytes, Device] = {}
        self._salt = bytes.fromhex(config["salt"])
        self._hash = config["hash"]
        if len(self._salt) != 16 or not re.fullmatch("[0-9a-f]{64}", self._hash):
            raise ValueError("请检查云端登录配置")
        self._derive = derive
        self._attempts: deque[float] = deque()
        self._verifying = asyncio.Lock()

    def resolve(self, request):
        raw = request.cookies.get(COOKIE, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw):
            return None
        result = self._records.get(hashlib.sha256(raw.encode()).digest())
        return result if result and result.active else None

    def _revoke(self, device):
        if device:
            device.revoked.set()
        self._records = {k: d for k, d in self._records.items() if d.active}

    async def login(self, request):
        if request.method == "GET":
            return _login_form()
        fields = await _form(request)
        password = fields.get("password", "")
        if not 1 <= len(password) <= 256:
            return _login_form("请检查密码。")
        now = monotonic()
        while self._attempts and now - self._attempts[0] >= 60:
            self._attempts.popleft()
        # One owner: rate limit before expensive password hashing; never trust a client IP header.
        if self._verifying.locked() or len(self._attempts) >= 8:
            return HTMLResponse(_page("稍后重试", '<a href="/login">请稍后再登录</a>'),
                                429, headers={"Retry-After": "60"})
        async with self._verifying:
            self._attempts.append(now)
            actual = await asyncio.to_thread(self._derive, password, self._salt)
            if not hmac.compare_digest(actual, self._hash):
                return _login_form("密码不正确，请重试。")
        self._attempts.clear()
        self._revoke(self.resolve(request))  # rotate this device only
        if len(self._records) >= 16:
            self._revoke(next(iter(self._records.values())))
        token = secrets.token_urlsafe(32)
        mobile = re.search(r"Mobile|Android|iPhone|iPad", request.headers.get("user-agent", ""), re.I)
        self._records[hashlib.sha256(token.encode()).digest()] = Device(
            "手机或平板" if mobile else "电脑或其他设备",
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), monotonic() + LIFETIME,
        )
        response = RedirectResponse("/pivot2/", 303)
        response.set_cookie(COOKIE, token, max_age=LIFETIME, path="/", secure=True,
                            httponly=True, samesite="strict")
        return response

    async def manage(self, request, current):
        if request.method == "GET":
            rows = []
            for item in self._records.values():
                if item.active:
                    action = "/logout" if item is current else "/devices/revoke"
                    label = "退出本机" if item is current else "移除"
                    rows.append(f'<form method="post" action="{action}"><strong>{item.label}</strong>'
                                f'<p>{item.issued}</p><input type="hidden" name="csrf" value="{current.csrf}">'
                                f'<input type="hidden" name="id" value="{item.id}">'
                                f'<button type="submit">{label}</button></form>')
            return HTMLResponse(_page("登录设备", "".join(rows) + '<a href="/pivot2/">返回工作台</a>'))
        fields = await _form(request)
        if not hmac.compare_digest(current.csrf.encode(), fields.get("csrf", "").encode()):
            return Response(status_code=403)
        if request.url.path == "/logout":
            self._revoke(current)
            response = RedirectResponse("/login", 303)
            response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
            return response
        target = next((d for d in self._records.values() if d.id == fields.get("id")), None)
        if not target or target is current:
            return Response(status_code=404)
        self._revoke(target)
        return RedirectResponse("/devices", 303)


async def _form(request):
    if request.headers.getlist("content-type") != ["application/x-www-form-urlencoded"]:
        return {}
    try:
        pairs = parse_qsl((await request.body()).decode("ascii"), strict_parsing=True,
                          max_num_fields=3, errors="strict")
    except ValueError:
        return {}
    return dict(pairs) if len(dict(pairs)) == len(pairs) else {}


def _page(title, content):
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · Pivot</title><style>
:root{{color-scheme:light dark;font:16px system-ui}}
body{{margin:0;display:grid;place-items:center;min-height:100svh;background:Canvas}}
main{{box-sizing:border-box;width:min(360px,92vw);padding:28px 20px}}
h1{{font-size:24px;letter-spacing:-.5px}} p{{font-size:14px;opacity:.76}}
input,button{{box-sizing:border-box;display:block;margin-top:10px;border-radius:12px;padding:12px;
font:inherit;width:100%;border:1px solid #adb5c5}}
form{{border-top:1px solid #8b99b53a;padding:20px 0}} a{{color:LinkText}}
button{{background:#2459d7;color:white;cursor:pointer;border:0}}button:hover{{background:#194ecb}}
button:active{{transform:translateY(1px)}}
</style><main><h1>{title}</h1>{content}</main></html>"""


def _login_form(error=""):
    return HTMLResponse(_page("登录 Pivot", f"""
<form method="post" action="/login">
<label>主人密码<input type="password" name="password" required maxlength="256"
 autocomplete="current-password" autofocus></label><p role="alert">{html.escape(error)}</p>
<button type="submit">进入工作台</button></form>"""), 403 if error else 200)
