"""Trusted server-side model catalog and safe official-console DTO."""

from __future__ import annotations

import hmac
import http.client
import json
import re
import socket
import ssl
from datetime import datetime
from typing import Any, Literal
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from pivot_app.settings import AppSettings
from pivot_ledger import Ledger
from pivot_ledger import schema as S

CatalogState = Literal["unverified", "verified", "empty", "timeout", "unavailable"]


class ModelItem(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    image_input: bool = False
    max_input_tokens: int | None = Field(default=None, ge=1)


class ModelCatalogDto(BaseModel):
    state: CatalogState = "unverified"
    models: list[ModelItem] = []
    checked_at: datetime | None = None
    message: str = "尚未刷新模型目录；保存前请刷新。"


def console_origin(raw: str) -> str | None:
    """Only a named, root-mounted HTTPS console can enter a parent CSP."""
    url = urlsplit(raw)
    if url.scheme != "https" or not url.hostname or url.hostname in {"localhost", "127.0.0.1", "::1"} or url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
        return None
    return urlunsplit((url.scheme, url.netloc, "", "", ""))


def local_console_backend(raw: str, gateway_port: int = 3425) -> str | None:
    """Trusted deployment input: only the official loopback Web, never inference."""
    try:
        url = urlsplit(raw)
        valid = url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"} and url.port != gateway_port
    except ValueError:
        return None
    if not valid or url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
        return None
    return raw.rstrip("/")


def _source_matches_host(raw: str, host: str, scheme: str) -> bool:
    try:
        url = urlsplit(raw)
        netloc = url.netloc.lower() if url.port is None else f"{url.hostname.lower()}:{url.port}"
    except ValueError:
        return False
    return not url.username and not url.password and url.scheme == scheme and bool(url.hostname) and netloc == host


def same_origin_request(headers: Any) -> bool:
    """Only a deliberate same-origin navigation may trigger an automatic console sign-in."""
    headers = {str(key).lower(): str(value) for key, value in headers.items()}
    if headers.get("sec-fetch-site", "").strip().lower() not in {"same-origin", "none"}:
        return False
    host = headers.get("host", "").strip().lower()
    scheme = (headers.get("x-forwarded-proto", "").split(",")[0].strip() or "http").lower()
    if not host:
        return False
    return all(_source_matches_host(headers[name].strip(), host, scheme) for name in ("origin", "referer") if headers.get(name, "").strip())


def private_key_file(raw_path: str) -> Path:
    """The deployment Web Key must be a real 0600 regular file reached without any symlink."""
    path = Path(raw_path).expanduser()
    probe = path
    while probe != probe.parent:
        if probe.is_symlink():
            raise ValueError("console key file must be a private regular file")
        probe = probe.parent
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("console key file must be a private regular file")
    return path


class ConsoleDto(BaseModel):
    embed_url: str | None = None
    open_url: str | None = None
    state: Literal["unconfigured", "blocked", "ready"] = "unconfigured"
    message: str = "尚未配置同站 HTTPS 官方工作台；请联系部署管理员，不会自动暴露服务端回环地址。"


class SettingsView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = None
    model_catalog: ModelCatalogDto = Field(default_factory=ModelCatalogDto)
    model_console: ConsoleDto = Field(default_factory=ConsoleDto)


def read_model_selection(ledger: Ledger) -> str | None:
    with ledger.readonly() as db:
        row = db.get(S.Setting, ("model", "router"))
        return str((row.value or {}).get("id")) if row else None


class _PinnedLoopbackConnection(http.client.HTTPSConnection):
    """Named-host TLS verification over an explicitly loopback-only dev route."""
    def connect(self) -> None:
        raw = socket.create_connection(("127.0.0.1", self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


class _PinnedLoopbackTransport(httpx.BaseTransport):
    def __init__(self, tls: str | bool) -> None:
        self._context = ssl.create_default_context(cafile=tls if isinstance(tls, str) else None)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        connection = _PinnedLoopbackConnection(request.url.host, request.url.port or 443, timeout=3.0, context=self._context)
        try:
            connection.request(request.method, request.url.raw_path.decode("ascii"), request.content, dict(request.headers))
            raw = connection.getresponse()
            return httpx.Response(raw.status, headers=raw.headers.items(), content=raw.read(), request=request)
        finally:
            connection.close()


_ROUTE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*/[a-zA-Z0-9][a-zA-Z0-9_.-]*")
CLOUD_CONTRACT = "magpie-messages-text-v1"


def cloud_route_id(value: object) -> bool:
    """Explicit provider/model IDs only. Never pick a bare alias or a URL."""
    return (isinstance(value, str) and len(value) <= 128 and ".." not in value
            and bool(_ROUTE.fullmatch(value)) and "auto" not in value.casefold().split("/"))


class ModelCatalog:
    """Convert only model IDs from the configured gateway; retain last good DTO."""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._last = ModelCatalogDto()
        self.cloud_instance = ""
        self._console = ConsoleDto()
        # Explicit loopback-only local TLS trust; never disable TLS verification.
        ca_path = Path(settings.model_console_ca).expanduser() if settings.model_console_ca else None
        self._console_tls = str(ca_path) if ca_path else True

    def _console_get(self, url: str, **kwargs: Any) -> httpx.Response:
        local = urlsplit(url).hostname == "magpie.pivot2.test" and bool(self._settings.model_console_ca)
        transport = _PinnedLoopbackTransport(self._console_tls) if local else None
        with httpx.Client(verify=self._console_tls, transport=transport) as client:
            return client.get(url, **kwargs)

    def console_session(self) -> list[tuple[str, str, int]]:
        """Use the deployment Web Key at the official login endpoint only.

        Returns only official cookie metadata; the key and cookie values never
        enter DTOs/logs. Existing browser sessions are left untouched.
        """
        backend = local_console_backend(self._settings.model_console_backend, urlsplit(self._settings.model_gateway_url).port or 80)
        raw_path = self._settings.model_console_key_file
        if self._settings.model_console_mode != "same-origin" or not backend or not raw_path:
            return []
        path = private_key_file(raw_path)
        key = path.read_text().strip()
        if not key:
            raise ValueError("console key file is empty")
        response = httpx.post(f"{backend}/_magpie/sign-in", data={"key": key}, follow_redirects=False, timeout=self._settings.model_catalog_timeout)
        if response.status_code not in {302, 303}:
            raise ValueError("official console login failed")
        cookies = httpx.Cookies(response.cookies)
        result = []
        for cookie in cookies.jar:
            if not cookie.name.startswith("magpie_web_"):
                raise ValueError("unexpected official session cookie")
            result.append((cookie.name, cookie.value, 34560000))
        if not result:
            raise ValueError("official console did not establish a session")
        return result

    def console_response(self, headers: Any, cookies: Any) -> tuple[ConsoleDto, list[tuple[str, str, int]]]:
        blocked = self.console_deployment(headers)
        if blocked:
            return blocked, []
        view = self.console_dto()
        if view.state != "ready" or not self._settings.model_console_key_file:
            return view, []
        backend = local_console_backend(self._settings.model_console_backend, urlsplit(self._settings.model_gateway_url).port or 80)
        try:
            if backend and httpx.get(f"{backend}/api/state", cookies=dict(cookies), timeout=self._settings.model_catalog_timeout).status_code == 200:
                return view, []
            return view, self.console_session()
        except (httpx.HTTPError, OSError, ValueError):
            return ConsoleDto(state="blocked", message="本机 Magpie 官方会话建立失败；请检查服务端 Web Key 文件。"), []

    @property
    def current(self) -> ModelCatalogDto:
        return self._last

    def _failed(self, state: CatalogState, message: str) -> None:
        self._last = ModelCatalogDto(state=state, models=self._last.models, checked_at=self._last.checked_at, message=message)

    def capability(self, model: str | None) -> ModelItem | None:
        return next((item for item in self._last.models if item.id == model), None) if self._last.state == "verified" else None

    @staticmethod
    def _item(raw: dict[str, Any]) -> ModelItem:
        caps = raw.get("capabilities") if isinstance(raw.get("capabilities"), dict) else {}
        image = caps.get("image_input") if isinstance(caps, dict) else False
        supported = image.get("supported") if isinstance(image, dict) else image
        limit = raw.get("max_input_tokens")
        return ModelItem(id=str(raw["id"]), image_input=supported is True, max_input_tokens=int(limit) if isinstance(limit, int) else None)

    def cloud_signature(self, model: str, verified_at: str) -> str | None:
        """Bind a text-only proof to this installation, key and current directory.

        A cold start has no trusted catalog. A changed or unavailable route must
        not silently adopt a previously selected model or its credentials.
        """
        current, settings = self.current, self._settings
        if (not self.cloud_instance or not getattr(settings, "cloud_origin", "")
                or not settings.model_api_key or not cloud_route_id(model)
                or current.state != "verified" or not any(m.id == model for m in current.models)):
            return None
        directory = sorted((m.id, m.image_input, m.max_input_tokens) for m in current.models)
        payload = [CLOUD_CONTRACT, self.cloud_instance, settings.cloud_origin,
                   settings.model_gateway_url, model, verified_at, directory]
        return hmac.digest(settings.model_api_key.encode(), json.dumps(payload).encode(), "sha256").hex()

    def cloud_selection(self, ledger: Ledger) -> tuple[str | None, str | None]:
        """Return the saved choice and, only if still bound, its proof time."""
        with ledger.readonly() as db:
            row = db.get(S.Setting, ("model", "router"))
            value = row.value if row and isinstance(row.value, dict) else {}
        model = value.get("id")
        if not cloud_route_id(model):
            return None, None
        proof = value.get("cloud")
        if (not isinstance(proof, dict) or proof.get("contract") != CLOUD_CONTRACT
                or proof.get("instance") != self.cloud_instance
                or not isinstance(proof.get("verified_at"), str)
                or not re.fullmatch("[0-9a-f]{64}", str(proof.get("signature")))):
            return model, None
        timestamp = proof["verified_at"]
        expected = self.cloud_signature(model, timestamp)
        return model, timestamp if expected and hmac.compare_digest(expected, proof["signature"]) else None

    def refresh(self) -> ModelCatalogDto:
        url = f"{self._settings.model_gateway_url.rstrip('/')}/v1/models"
        headers = {"Authorization": f"Bearer {self._settings.model_api_key}"} if self._settings.model_api_key else {}
        try:
            cloud = bool(getattr(self._settings, "cloud_origin", ""))
            if cloud:
                from pivot_app.local_worker import target_gateway
                target_gateway(self._settings.model_gateway_url)
                if not headers:
                    raise ValueError("missing private gateway credential")
                with httpx.Client(trust_env=False, follow_redirects=False) as client:
                    response = client.get(url, headers=headers, timeout=self._settings.model_catalog_timeout)
            else:
                response = httpx.get(url, headers=headers, timeout=self._settings.model_catalog_timeout)
            response.raise_for_status()
            raw = response.json()
            items = raw.get("data", []) if isinstance(raw, dict) else []
            if cloud and (not isinstance(raw, dict) or not isinstance(raw.get("data"), list)
                          or any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in items)):
                raise ValueError("invalid model directory")
            models = [self._item(item) for item in items if isinstance(item, dict) and item.get("id")]
            if cloud and len({m.id for m in models}) != len(models):
                raise ValueError("ambiguous model directory")
            unique = list({item.id: item for item in models}.values())[: self._settings.model_catalog_limit]
            if not unique:
                self._last = ModelCatalogDto(state="empty", message="网关返回空目录；请在官方工作台配置供应商后刷新。")
            else:
                self._last = ModelCatalogDto(state="verified", models=unique, checked_at=datetime.now().astimezone(), message=f"已从 Magpie 网关读取 {len(unique)} 个模型。")
        except httpx.TimeoutException:
            self._failed("timeout", "模型目录请求超时；请稍后刷新，原选择保持不变。")
        except (httpx.HTTPError, ValueError, TypeError):
            self._failed("unavailable", "模型目录不可用；请检查网关与凭据，原选择保持不变。")
        self._console = self.console_dto()
        return self._last

    @property
    def console(self) -> ConsoleDto:
        return self._console

    def is_verified_model(self, model: str | None) -> bool:
        return (
            isinstance(model, str)
            and self.current.state == "verified"
            and model in {m.id for m in self.current.models}
        )

    def allows_local_model(self, model: str | None) -> bool:
        normalized = is_gateway_model_id(model)
        if normalized is None:
            return False
        if self.current.state == "verified":
            return normalized in {m.id for m in self.current.models}
        return True

    def console_dto(self, origin: str | None = None) -> ConsoleDto:
        if self._settings.model_console_mode:
            return self._same_origin_console()
        return self._isolated_console(origin)

    def console_deployment(self, headers: Any) -> ConsoleDto | None:
        if self._settings.model_console_mode != "same-origin":
            return None
        host = str(headers.get("host", ""))
        try:
            local = urlsplit(f"//{host}").hostname in {"127.0.0.1", "localhost", "::1"}
        except ValueError:
            local = False
        forwarded = str(headers.get("x-forwarded-proto", "")).split(",")[0].strip()
        if (forwarded and forwarded != "https" and not local) or (not forwarded and not local):
            return ConsoleDto(state="blocked", message="远程明文 HTTP 不开放 Magpie 管理登录；请使用受信 HTTPS 入口。")
        return None

    def _same_origin_console(self) -> ConsoleDto:
        backend = local_console_backend(self._settings.model_console_backend, urlsplit(self._settings.model_gateway_url).port or 80)
        blocked = ConsoleDto(state="blocked", message="本机 Magpie 官方 Web 未就绪；请运行一体安装检查。不会开放远程明文管理登录。")
        if self._settings.model_console_mode != "same-origin" or not backend:
            return blocked
        try:
            response = self._console_get(f"{backend}/", follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            if response.status_code not in {200, 401}:
                raise ValueError("official console document unavailable")
            policy = response.headers.get("Content-Security-Policy", "")
            directive = next((part for part in policy.split(";") if part.strip().startswith("frame-ancestors ")), "")
            if directive and directive.strip().split()[1:] != ["'self'"]:
                raise ValueError("same-origin frame-ancestors required")
            if response.headers.get("X-Frame-Options", "").upper() == "DENY":
                raise ValueError("official console denies embedding")
            management = self._console_get(f"{backend}/api/state", follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            if management.status_code != 401:
                raise ValueError("management authentication is not enforced")
            return ConsoleDto(embed_url="/magpie/", open_url="/magpie/", state="ready", message="本机 Magpie 官方工作台；请在下方官方页面自行登录。")
        except (httpx.HTTPError, OSError, ValueError, ssl.SSLError):
            return blocked

    def _isolated_console(self, origin: str | None = None) -> ConsoleDto:
        raw = self._settings.model_console_url.strip()
        trusted = console_origin(raw)
        if not raw or not trusted:
            return ConsoleDto()
        try:
            url = urlsplit(trusted)
            public = urlsplit(self._settings.public_origin) if self._settings.public_origin else None
            private_host = url.hostname in {"localhost", "127.0.0.1", "::1"}
            if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("invalid console URL")
            if private_host or not public or public.scheme != "https" or not public.hostname:
                raise ValueError("private named HTTPS hosts required")
            if public.path not in {"", "/"} or public.query or public.fragment or public.username or public.password:
                raise ValueError("public origin must be an origin")
            if "." not in url.hostname or url.hostname.split(".")[-2:] != public.hostname.split(".")[-2:]:
                raise ValueError("console must be same-site and use a distinct host")
            if url.netloc == public.netloc:
                raise ValueError("console must use a separate origin")
            allowed = self._settings.public_origin.rstrip("/")
            if origin and origin.rstrip("/") != allowed:
                raise ValueError("request origin differs from trusted deployment origin")
            response = self._console_get(raw, headers={"Range": "bytes=0-0"}, follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            if response.status_code not in {200, 206, 401}:
                raise ValueError("console document is unavailable")
            policy = response.headers.get("Content-Security-Policy", "")
            directive = next((part for part in policy.split(";") if part.strip().startswith("frame-ancestors ")), "")
            if directive.strip().split()[1:] != [allowed.rstrip("/")]:
                raise ValueError("frame-ancestors must exactly allow the configured Pivot2 origin")
            management = self._console_get(f"{raw.rstrip('/')}/api/state", follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            if management.status_code != 401:
                raise ValueError("management authentication is not enforced")
            return ConsoleDto(embed_url=raw, open_url=raw, state="ready", message="官方工作台；请自行登录。关闭后返回刷新模型目录。")
        except (httpx.HTTPError, OSError, ValueError, ssl.SSLError):
            return ConsoleDto(open_url=raw, state="blocked", message="工作台未配置或安全嵌入校验失败；需受信 HTTPS 地址及精确的 frame-ancestors 白名单。")


def selected_model(ledger: Ledger, settings: AppSettings) -> str | None:
    if getattr(settings, "cloud_origin", ""):
        return read_model_selection(ledger)
    return read_model_selection(ledger) or (settings.router_model or None)


def is_gateway_model_id(raw: Any) -> str | None:
    """Return normalized `provider/name` model id, or None if missing/malformed."""
    val = raw.strip() if isinstance(raw, str) else ""
    if not val or "/" not in val or any(ch.isspace() for ch in val):
        return None
    provider, name = val.split("/", 1)
    return val if provider and name else None
