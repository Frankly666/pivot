from __future__ import annotations
import hmac
import http.client
import json
import re
import socket
import ssl
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit
import httpx
from pydantic import BaseModel, ConfigDict, Field
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, schema as S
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
    try:
        url = urlsplit(raw)
    except ValueError:
        return None
    clean = ( url.scheme == "https" and bool(url.hostname) and url.hostname not in {"localhost", "127.0.0.1", "::1"}
        and not any((url.username, url.password, url.query, url.fragment)) and url.path in {"", "/"} )
    return urlunsplit((url.scheme, url.netloc, "", "", "")) if clean else None
def local_console_backend(raw: str, gateway_port: int = 3425) -> str | None:
    try:
        url = urlsplit(raw)
    except ValueError:
        return None
    clean = ( url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}
        and url.port != gateway_port and not any((url.username, url.password, url.query, url.fragment)) and url.path in {"", "/"} )
    return raw.rstrip("/") if clean else None
def _source_matches_host(raw: str, host: str, scheme: str) -> bool:
    try:
        url = urlsplit(raw)
        netloc = url.netloc.lower() if url.port is None else f"{url.hostname.lower()}:{url.port}"
    except (AttributeError, ValueError):
        return False
    return not any((url.username, url.password)) and url.scheme == scheme and bool(url.hostname) and netloc == host
def same_origin_request(headers: Any) -> bool:
    values = {str(k).lower(): str(v) for k, v in headers.items()}
    host = values.get("host", "").strip().lower()
    scheme = (values.get("x-forwarded-proto", "").split(",")[0].strip() or "http").lower()
    return bool( host and values.get("sec-fetch-site", "").strip().lower() in {"same-origin", "none"} and all(
            _source_matches_host(values[name].strip(), host, scheme) for name in ("origin", "referer") if values.get(name, "").strip() ) )
def private_key_file(raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    if any(probe.is_symlink() for probe in (path, *path.parents)):
        raise ValueError("console key file must be a private regular file")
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
def _frame_policy(response: httpx.Response) -> str:
    return next((part for part in response.headers.get("Content-Security-Policy", "").split(";") if part.strip().startswith("frame-ancestors ")), "")
def _model_response(settings: AppSettings, url: str, headers: dict[str, str]) -> httpx.Response:
    if not getattr(settings, "cloud_origin", ""):
        return httpx.get(url, headers=headers, timeout=settings.model_catalog_timeout)
    from pivot_app.local_worker import target_gateway
    target_gateway(settings.model_gateway_url)
    if not headers:
        raise ValueError("missing private gateway credential")
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        return client.get(url, headers=headers, timeout=settings.model_catalog_timeout)
_ROUTE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*/[a-zA-Z0-9][a-zA-Z0-9_.-]*")
CLOUD_CONTRACT = "magpie-messages-text-v1"
def cloud_route_id(value: object) -> bool:
    return isinstance(value, str) and len(value) <= 128 and ".." not in value and bool(_ROUTE.fullmatch(value)) and "auto" not in value.casefold().split("/")
class ModelCatalog:
    def __init__(self, settings: AppSettings) -> None:
        self._settings, self._last = settings, ModelCatalogDto()
        self.cloud_instance, self._console = "", ConsoleDto()
        ca_path = Path(settings.model_console_ca).expanduser() if settings.model_console_ca else None
        self._console_tls = str(ca_path) if ca_path else True
    def _console_get(self, url: str, **kwargs: Any) -> httpx.Response:
        local = urlsplit(url).hostname == "magpie.pivot2.test" and bool(self._settings.model_console_ca)
        transport = _PinnedLoopbackTransport(self._console_tls) if local else None
        with httpx.Client(verify=self._console_tls, transport=transport) as client:
            return client.get(url, **kwargs)
    def console_session(self) -> list[tuple[str, str, int]]:
        backend = local_console_backend(self._settings.model_console_backend, urlsplit(self._settings.model_gateway_url).port or 80)
        raw_path = self._settings.model_console_key_file
        if self._settings.model_console_mode != "same-origin" or not backend or not raw_path:
            return []
        key = private_key_file(raw_path).read_text().strip() or (_ for _ in ()).throw(ValueError("console key file is empty"))
        response = httpx.post(f"{backend}/_magpie/sign-in", data={"key": key}, follow_redirects=False, timeout=self._settings.model_catalog_timeout)
        if response.status_code not in {302, 303}:
            raise ValueError("official console login failed")
        result = [(c.name, c.value, 34560000) for c in httpx.Cookies(response.cookies).jar]
        if not result:
            raise ValueError("official console did not establish a session")
        if not all(name.startswith("magpie_web_") for name, _, _ in result):
            raise ValueError("unexpected official session cookie")
        return result
    def console_response(self, headers: Any, cookies: Any) -> tuple[ConsoleDto, list[tuple[str, str, int]]]:
        blocked, view = self.console_deployment(headers), self.console_dto()
        if blocked or view.state != "ready" or not self._settings.model_console_key_file:
            return (blocked or view), []
        backend = local_console_backend(self._settings.model_console_backend, urlsplit(self._settings.model_gateway_url).port or 80)
        try:
            if backend and httpx.get( f"{backend}/api/state", cookies=dict(cookies), timeout=self._settings.model_catalog_timeout, ).status_code == 200:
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
        image = caps.get("image_input", False)
        supported = image.get("supported") if isinstance(image, dict) else image
        limit = raw.get("max_input_tokens")
        return ModelItem(id=str(raw["id"]), image_input=supported is True, max_input_tokens=int(limit) if isinstance(limit, int) else None)
    def cloud_signature(self, model: str, verified_at: str) -> str | None:
        current, settings = self.current, self._settings
        valid = self.cloud_instance and getattr(settings, "cloud_origin", "") and settings.model_api_key and cloud_route_id(model)
        valid = valid and current.state == "verified" and any(m.id == model for m in current.models)
        if not valid:
            return None
        directory = sorted((m.id, m.image_input, m.max_input_tokens) for m in current.models)
        payload = [ CLOUD_CONTRACT, self.cloud_instance, settings.cloud_origin, settings.model_gateway_url, model, verified_at, directory, ]
        return hmac.digest( settings.model_api_key.encode(), json.dumps(payload).encode(), "sha256" ).hex()
    def cloud_selection(self, ledger: Ledger) -> tuple[str | None, str | None]:
        model = read_model_selection(ledger)
        if not cloud_route_id(model):
            return None, None
        with ledger.readonly() as db:
            value = (row.value if row and isinstance(row.value, dict) else {}) if (row := db.get(S.Setting, ("model", "router"))) else {}
        proof = value.get("cloud")
        valid = isinstance(proof, dict) and proof.get("contract") == CLOUD_CONTRACT and proof.get("instance") == self.cloud_instance
        valid &= isinstance(proof.get("verified_at"), str) and bool(re.fullmatch("[0-9a-f]{64}", str(proof.get("signature")))) if valid else False
        stamp = proof["verified_at"] if valid else ""
        expected = self.cloud_signature(model, stamp) if stamp else None
        return model, stamp if expected and hmac.compare_digest(expected, proof["signature"]) else None
    def refresh(self) -> ModelCatalogDto:
        url = f"{self._settings.model_gateway_url.rstrip('/')}/v1/models"
        headers = {"Authorization": f"Bearer {self._settings.model_api_key}"} if self._settings.model_api_key else {}
        try:
            cloud = bool(getattr(self._settings, "cloud_origin", ""))
            response = _model_response(self._settings, url, headers)
            response.raise_for_status()
            raw = response.json()
            items = raw.get("data", []) if isinstance(raw, dict) else []
            valid = isinstance(raw, dict) and isinstance(items, list) and all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in items)
            if cloud and not valid:
                raise ValueError("invalid model directory")
            models = [self._item(item) for item in items if isinstance(item, dict) and item.get("id")]
            if cloud and len({m.id for m in models}) != len(models):
                raise ValueError("ambiguous model directory")
            unique = list({item.id: item for item in models}.values())[: self._settings.model_catalog_limit]
            self._last = ( ModelCatalogDto(state="empty", message="网关返回空目录；请在官方工作台配置供应商后刷新。") if not unique else ModelCatalogDto(
                    state="verified", models=unique, checked_at=datetime.now().astimezone(), message=f"已从 Magpie 网关读取 {len(unique)} 个模型。", ) )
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
        return isinstance(model, str) and self.current.state == "verified" and model in {m.id for m in self.current.models}
    def allows_local_model(self, model: str | None) -> bool:
        normalized = is_gateway_model_id(model)
        return bool(normalized and (self.current.state != "verified" or normalized in {m.id for m in self.current.models}))
    def console_dto(self, origin: str | None = None) -> ConsoleDto:
        return self._same_origin_console() if self._settings.model_console_mode else self._isolated_console(origin)
    def console_deployment(self, headers: Any) -> ConsoleDto | None:
        if self._settings.model_console_mode != "same-origin":
            return None
        host = str(headers.get("host", ""))
        try:
            local = urlsplit(f"//{host}").hostname in {"127.0.0.1", "localhost", "::1"}
        except ValueError:
            local = False
        forwarded = str(headers.get("x-forwarded-proto", "")).split(",")[0].strip()
        return ( ConsoleDto(state="blocked", message="远程明文 HTTP 不开放 Magpie 管理登录；请使用受信 HTTPS 入口。")
            if (forwarded and forwarded != "https" and not local) or (not forwarded and not local) else None )
    def _same_origin_console(self) -> ConsoleDto:
        backend = local_console_backend(self._settings.model_console_backend, urlsplit(self._settings.model_gateway_url).port or 80)
        blocked = ConsoleDto(state="blocked", message="本机 Magpie 官方 Web 未就绪；请运行一体安装检查。不会开放远程明文管理登录。")
        if not backend:
            return blocked
        try:
            response = self._console_get(f"{backend}/", follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            directive = _frame_policy(response)
            management = self._console_get(f"{backend}/api/state", follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            valid = response.status_code in {200, 401} and (not directive or directive.strip().split()[1:] == ["'self'"])
            if not valid or response.headers.get("X-Frame-Options", "").upper() == "DENY" or management.status_code != 401:
                raise ValueError("official console validation failed")
            return ConsoleDto(embed_url="/magpie/", open_url="/magpie/", state="ready", message="本机 Magpie 官方工作台；请在下方官方页面自行登录。")
        except (httpx.HTTPError, OSError, ValueError, ssl.SSLError):
            return blocked
    def _isolated_console(self, origin: str | None = None) -> ConsoleDto:
        raw, trusted = self._settings.model_console_url.strip(), console_origin(self._settings.model_console_url.strip())
        if not raw or not trusted:
            return ConsoleDto()
        try:
            url, public = urlsplit(trusted), urlsplit(self._settings.public_origin) if self._settings.public_origin else None
            suffix = url.hostname and public and url.hostname.split(".")[-2:] == public.hostname.split(".")[-2:]
            valid = url.scheme == "https" and bool(url.hostname) and not any((url.username, url.password, url.query, url.fragment))
            valid &= bool( public and public.scheme == "https" and public.hostname and public.path in {"", "/"}
                and not any((public.query, public.fragment, public.username, public.password)) )
            valid &= bool( "." in url.hostname and suffix and url.netloc != public.netloc and url.hostname not in {"localhost", "127.0.0.1", "::1"}
            ) and (not origin or origin.rstrip("/") == self._settings.public_origin.rstrip("/"))
            if not valid:
                raise ValueError("invalid console URL")
            response = self._console_get(raw, headers={"Range": "bytes=0-0"}, follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            directive = _frame_policy(response)
            allowed = self._settings.public_origin.rstrip("/")
            management = self._console_get(f"{raw.rstrip('/')}/api/state", follow_redirects=False, timeout=self._settings.model_catalog_timeout)
            if response.status_code not in {200, 206, 401} or directive.strip().split()[1:] != [allowed] or management.status_code != 401:
                raise ValueError("console security validation failed")
            return ConsoleDto(embed_url=raw, open_url=raw, state="ready", message="官方工作台；请自行登录。关闭后返回刷新模型目录。")
        except (httpx.HTTPError, OSError, ValueError, ssl.SSLError):
            return ConsoleDto(open_url=raw, state="blocked", message="工作台未配置或安全嵌入校验失败；需受信 HTTPS 地址及精确的 frame-ancestors 白名单。")
def selected_model(ledger: Ledger, settings: AppSettings) -> str | None:
    return read_model_selection(ledger) if getattr(settings, "cloud_origin", "") else read_model_selection(ledger) or (settings.router_model or None)
def is_gateway_model_id(raw: Any) -> str | None:
    value = raw.strip() if isinstance(raw, str) else ""
    if not value or "/" not in value or any(ch.isspace() for ch in value):
        return None
    provider, name = value.split("/", 1)
    return value if provider and name else None
