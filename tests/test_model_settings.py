"""M2: typed model catalog, persistent per-turn model pinning, honest failures."""

from __future__ import annotations

import dataclasses
import os
import ssl
import threading
from collections.abc import AsyncIterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from tests.test_app_router import _await_terminal


class CatalogHandler(BaseHTTPRequestHandler):
    payload: dict[str, Any] = {"data": [{"id": "isolated/model-a"}, {"id": "isolated/model-b"}]}
    delay = 0.0

    def do_GET(self):
        import time
        time.sleep(self.delay)
        body = __import__("json").dumps(self.payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@contextmanager
def catalog_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), CatalogHandler)
    CatalogHandler.delay = 0.0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        CatalogHandler.payload = {"data": [{"id": "isolated/model-a"}, {"id": "isolated/model-b"}]}
        CatalogHandler.delay = 0.0


def _settings(database: str, url: str, timeout: float = 1.0) -> AppSettings:
    return AppSettings(
        root_dir=Path(__file__).resolve().parents[1], database_url=database,
        admin_token="test-admin-token", model_gateway_url=url, model_api_key="isolated-test-token",
        router_model="", use_fake_router=False, model_catalog_timeout=timeout,
    )


def _client(app) -> TestClient:
    return TestClient(app, raise_server_exceptions=True)


def test_catalog_states_and_selection_validation(database: str):
    with catalog_server() as url:
        with _client(create_app(_settings(database, url))) as cli:
            initial = cli.get("/api/v1/user/settings").json()
            assert initial["model_catalog"]["state"] == "unverified"
            assert initial["model_console"]["embed_url"] is None
            assert "127.0.0.1" not in str(initial["model_catalog"])
            assert cli.put("/api/v1/user/settings", json={"model": "isolated/model-a"}).status_code == 422
            assert cli.get("/api/v1/user/snapshot").status_code == 200

            verified = cli.get("/api/v1/user/settings?refresh_models=true").json()
            assert verified["model_catalog"]["state"] == "verified"
            assert "尚未刷新" not in verified["model_catalog"]["message"] and "2 个模型" in verified["model_catalog"]["message"]
            assert [m["id"] for m in verified["model_catalog"]["models"]] == ["isolated/model-a", "isolated/model-b"]
            assert cli.put("/api/v1/user/settings", json={"model": "unknown/model"}).status_code == 422
            assert cli.put("/api/v1/user/settings", json={"model": "isolated/model-a"}).status_code == 200
            assert cli.get("/api/v1/user/settings").json()["model"] == "isolated/model-a"

            CatalogHandler.delay = 1.2
            timeout = cli.get("/api/v1/user/settings?refresh_models=true").json()
            assert timeout["model_catalog"]["state"] == "timeout"
            assert timeout["model"] == "isolated/model-a"
            assert [m["id"] for m in timeout["model_catalog"]["models"]] == ["isolated/model-a", "isolated/model-b"]
            assert cli.put("/api/v1/user/settings", json={"model": "isolated/model-b"}).status_code == 422
            assert cli.get("/api/v1/user/settings").json()["model"] == "isolated/model-a"
            CatalogHandler.delay = 0.0
            CatalogHandler.payload = {"data": []}
            assert cli.get("/api/v1/user/settings?refresh_models=true").json()["model_catalog"]["state"] == "empty"


def test_two_models_next_turn_restart_and_offline(database: str):
    calls: list[str] = []

    def stream_for_model(model: str):
        async def stream(_system: str, _messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
            calls.append(model)
            yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"真实流测试"}')
            yield StreamEvent(kind="message_end")
        return stream

    with catalog_server() as url:
        cfg = _settings(database, url)
        with _client(create_app(cfg, stream_for_model=stream_for_model)) as cli:
            cli.get("/api/v1/user/settings?refresh_models=true")
            assert cli.get("/api/v1/user/snapshot").status_code == 200
            assert cli.put("/api/v1/user/settings", json={"model": "isolated/model-a"}).status_code == 200
            cli.post("/api/v1/user/messages", json={"client_message_id": "model-a-1", "text": "first"})
            _await_terminal(cli, "model-a-1")
            assert calls == ["isolated/model-a"]
            frozen = next(m for m in cli.get("/api/v1/user/snapshot").json()["messages"] if m["client_message_id"] == "model-a-1")
            assert {"kind": "model", "id": "isolated/model-a"} in frozen["blocks"]
            assert cli.put("/api/v1/user/settings", json={"model": "isolated/model-b"}).status_code == 200
            cli.post("/api/v1/user/messages", json={"client_message_id": "model-b-1", "text": "second"})
            _await_terminal(cli, "model-b-1")
            assert calls == ["isolated/model-a", "isolated/model-b"]

    with _client(create_app(cfg, stream_for_model=stream_for_model)) as restarted:
        assert restarted.get("/api/v1/user/settings").json()["model"] == "isolated/model-b"
        restarted.post("/api/v1/user/messages", json={"client_message_id": "model-b-2", "text": "after restart"})
        _await_terminal(restarted, "model-b-2")
        assert calls[-1] == "isolated/model-b"
        snap = restarted.get("/api/v1/user/snapshot").json()
        assert any(m["client_message_id"] == "model-a-1" for m in snap["messages"])
        assert not snap["gates"]


class ConsoleHandler(BaseHTTPRequestHandler):
    paths: list[str] = []

    def do_GET(self):
        self.paths.append(self.path)
        self.send_response(401)
        if self.path == "/":
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(b"official anonymous login")

    def log_message(self, *_args):
        pass


def test_same_origin_console_uses_fixed_path_and_official_loopback():
    from pivot_app.model_catalog import ModelCatalog, local_console_backend
    server = ThreadingHTTPServer(("127.0.0.1", 0), ConsoleHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = _settings("unused", "http://127.0.0.1:1")
    backend = f"http://127.0.0.1:{server.server_port}"
    cfg = dataclasses.replace(base, model_console_mode="same-origin", model_console_backend=backend)
    try:
        result = ModelCatalog(cfg).console_dto()
        assert result.state == "ready" and result.embed_url == "/magpie/" and result.open_url == "/magpie/"
        assert ConsoleHandler.paths == ["/", "/api/state"]
        for backend in ("http://127.0.0.1:3425", "http://magpie.example.test", "http://127.0.0.1:3430/path", "http://user:pass@127.0.0.1:3430"):
            assert local_console_backend(backend) is None
            assert ModelCatalog(dataclasses.replace(cfg, model_console_backend=backend)).console_dto().embed_url is None
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class LoginHandler(BaseHTTPRequestHandler):
    """Isolated stand-in for the official sign-in; counts every automatic login."""
    valid_cookie = False
    sign_ins = 0

    def do_GET(self):
        if self.path == "/api/state" and self.valid_cookie and "magpie_web_test=valid" in self.headers.get("Cookie", ""):
            self.send_response(200)
        else:
            self.send_response(401)
        self.end_headers()

    def do_POST(self):
        type(self).sign_ins += 1
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.path != "/_magpie/sign-in" or not self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded") or b"synthetic-local-key" not in body:
            self.send_response(400)
        else:
            self.send_response(303)
            self.send_header("Set-Cookie", "magpie_web_test=synthetic-session; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Location", "/")
        self.end_headers()

    def log_message(self, *_args):
        pass


def _key_file(tmp_path: Path, name: str = "console.key") -> Path:
    path = tmp_path / name
    path.write_text("synthetic-local-key")
    path.chmod(0o600)
    return path


@contextmanager
def login_server(key_file: Path, database: str = "unused"):
    """An official-console stand-in wired into a same-origin deployment configuration."""
    LoginHandler.valid_cookie = False
    LoginHandler.sign_ins = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), LoginHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cfg = dataclasses.replace(_settings(database, "http://127.0.0.1:1"), model_console_mode="same-origin", model_console_backend=f"http://127.0.0.1:{server.server_port}", model_console_key_file=str(key_file))
    try:
        yield cfg
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


SAME_ORIGIN = {"host": "localhost", "sec-fetch-site": "same-origin", "origin": "http://localhost"}


def test_same_origin_console_establishes_official_http_only_session(database: str, tmp_path: Path):
    with login_server(_key_file(tmp_path), database) as cfg, _client(create_app(cfg)) as cli:
        response = cli.get("/api/v1/user/workbench", headers={"host": "localhost", "sec-fetch-site": "same-origin"})
        assert response.json()["embed_url"] == "/magpie/"
        assert response.headers["cache-control"] == "no-store"
        cookie = response.headers["set-cookie"]
        assert "magpie_web_test=synthetic-session" in cookie and "HttpOnly" in cookie and "Path=/magpie/" in cookie
        assert "synthetic-local-key" not in str(response.json())
        assert "synthetic-local-key" not in cookie
        assert "set-cookie" in cli.get("/api/v1/user/workbench", headers=SAME_ORIGIN, cookies={"magpie_web_test": "expired"}).headers
        LoginHandler.valid_cookie = True
        assert "set-cookie" not in cli.get("/api/v1/user/workbench", headers=SAME_ORIGIN, cookies={"magpie_web_test": "valid"}).headers


def test_workbench_refuses_cross_site_auto_login(database: str, tmp_path: Path):
    denied = (
        {"host": "localhost", "sec-fetch-site": "cross-site"},
        {"host": "localhost", "sec-fetch-site": "same-site"},
        {"host": "localhost"},
        {"host": "localhost", "sec-fetch-site": "same-origin", "origin": "https://evil.example"},
        {"host": "localhost", "sec-fetch-site": "same-origin", "referer": "https://evil.example/page"},
        {"host": "localhost", "sec-fetch-site": "none", "origin": "null"},
        {"host": "localhost:8441", "sec-fetch-site": "same-origin", "origin": "http://localhost:9999"},
        {"host": "localhost", "sec-fetch-site": "same-origin", "origin": "http://user:pass@localhost"},
    )
    with login_server(_key_file(tmp_path), database) as cfg, _client(create_app(cfg)) as cli:
        for headers in denied:
            response = cli.get("/api/v1/user/workbench", headers=headers)
            assert response.status_code == 403, headers
            assert "set-cookie" not in response.headers and response.headers["cache-control"] == "no-store", headers
            assert "synthetic-local-key" not in response.text
        # Remote plain HTTP stays blocked by the deployment check (200, no session).
        plain = cli.get("/api/v1/user/workbench", headers={"host": "pivot.example.test", "sec-fetch-site": "same-origin", "origin": "http://pivot.example.test"})
        assert plain.status_code == 200 and plain.json()["state"] == "blocked"
        assert "set-cookie" not in plain.headers and plain.headers["cache-control"] == "no-store"
        assert LoginHandler.sign_ins == 0

        allowed = (
            SAME_ORIGIN,
            {"host": "localhost", "sec-fetch-site": "none"},
            {"host": "127.0.0.1:8441", "sec-fetch-site": "same-origin", "referer": "http://127.0.0.1:8441/pivot2/"},
            {"host": "pivot.example.test", "sec-fetch-site": "same-origin", "origin": "https://pivot.example.test", "referer": "https://pivot.example.test/pivot2/", "x-forwarded-proto": "https"},
        )
        for headers in allowed:
            response = cli.get("/api/v1/user/workbench", headers=headers)
            assert response.status_code == 200 and response.json()["state"] == "ready", headers
            assert response.headers["cache-control"] == "no-store"
            assert "magpie_web_test=synthetic-session" in response.headers["set-cookie"], headers
            assert "synthetic-local-key" not in response.text and "synthetic-local-key" not in response.headers["set-cookie"]
        assert LoginHandler.sign_ins == len(allowed)


def test_same_origin_request_matrix():
    from pivot_app.model_catalog import same_origin_request
    base = {"host": "pivot.example.test", "x-forwarded-proto": "https"}
    assert same_origin_request(base | {"sec-fetch-site": "same-origin", "origin": "https://pivot.example.test"})
    assert same_origin_request(base | {"sec-fetch-site": "none"})
    assert same_origin_request({"host": "LOCALHOST", "sec-fetch-site": "same-origin", "origin": "http://localhost"})
    assert not same_origin_request(base | {"sec-fetch-site": "cross-site"})
    assert not same_origin_request(base | {"sec-fetch-site": "same-site", "origin": "https://pivot.example.test"})
    assert not same_origin_request(base | {"sec-fetch-site": ""})
    assert not same_origin_request({"sec-fetch-site": "same-origin"})
    assert not same_origin_request(base | {"sec-fetch-site": "same-origin", "origin": "https://other.example.test"})
    assert not same_origin_request(base | {"sec-fetch-site": "same-origin", "origin": "http://pivot.example.test"})
    assert not same_origin_request(base | {"sec-fetch-site": "same-origin", "referer": "https://pivot.example.test:8443/"})
    assert not same_origin_request(base | {"sec-fetch-site": "same-origin", "origin": "null"})
    assert not same_origin_request(base | {"sec-fetch-site": "same-origin", "origin": "https://pivot.example.test:notaport"})
    assert not same_origin_request({"host": "localhost", "sec-fetch-site": "same-origin", "origin": "file://localhost"})
    assert not same_origin_request({"host": "pivot.example.test", "sec-fetch-site": "same-origin", "origin": "https://pivot.example.test"})


def test_console_key_file_must_be_a_private_regular_file(database: str, tmp_path: Path):
    real = _key_file(tmp_path)
    link = tmp_path / "console-link.key"
    link.symlink_to(real)
    loose = _key_file(tmp_path, "loose.key")
    loose.chmod(0o644)
    fifo = tmp_path / "fifo.key"
    os.mkfifo(fifo)
    directory = tmp_path / "keys"
    directory.mkdir()
    _key_file(directory)
    linked_dir = tmp_path / "linked-keys"
    linked_dir.symlink_to(directory, target_is_directory=True)
    missing = tmp_path / "missing.key"
    for bad in (link, loose, fifo, linked_dir / "console.key", missing):
        with login_server(bad, database) as cfg, _client(create_app(cfg)) as cli:
            response = cli.get("/api/v1/user/workbench", headers=SAME_ORIGIN)
            assert response.status_code == 200 and response.json()["state"] == "blocked", bad.name
            assert "set-cookie" not in response.headers and LoginHandler.sign_ins == 0, bad.name
            assert "synthetic-local-key" not in response.text
    with login_server(real, database) as cfg, _client(create_app(cfg)) as cli:
        assert "magpie_web_test=synthetic-session" in cli.get("/api/v1/user/workbench", headers=SAME_ORIGIN).headers["set-cookie"]
        assert LoginHandler.sign_ins == 1


def test_same_origin_console_rejects_remote_plain_http_and_gateway_port():
    from pivot_app.model_catalog import ModelCatalog, local_console_backend
    cfg = dataclasses.replace(_settings("unused", "http://127.0.0.1:3525"), model_console_mode="same-origin", model_console_backend="http://127.0.0.1:3530")
    catalog = ModelCatalog(cfg)
    assert catalog.console_deployment({"host": "example.test", "x-forwarded-proto": "http"}).state == "blocked"
    assert catalog.console_deployment({"host": "example.test", "x-forwarded-proto": "https"}) is None
    assert catalog.console_deployment({"host": "localhost"}) is None
    assert local_console_backend("http://127.0.0.1:3525", 3525) is None


def test_same_origin_console_rejects_bad_auth_and_unavailable(database: str):
    from pivot_app.model_catalog import ModelCatalog
    base = dataclasses.replace(_settings(database, "http://127.0.0.1:1"), model_console_mode="same-origin", model_console_backend="http://127.0.0.1:1")
    with _client(create_app(base)) as cli:
        view = cli.get("/api/v1/user/workbench", headers=SAME_ORIGIN).json()
        assert view["state"] == "blocked" and view["embed_url"] is None
        assert cli.get("/api/v1/user/snapshot").status_code == 200


def test_console_config_rejects_unsafe_urls():
    from pivot_app.model_catalog import ModelCatalog, console_origin
    from dataclasses import replace
    base = _settings("unused", "http://127.0.0.1:1")
    for value in ("http://magpie.example.test/", "https://127.0.0.1/", "https://user:password@magpie.example.test/", "https://magpie.example.test/path", "https://magpie.example.test/?key=value"):
        assert console_origin(value) is None
        assert ModelCatalog(replace(base, model_console_url=value)).console_dto().state == "unconfigured"
    assert console_origin("https://magpie.example.test/") == "https://magpie.example.test"
    for console, public in (("https://other.example.test/", "https://pivot.example.test"), ("https://pivot.example.test/", "https://pivot.example.test"), ("https://magpie.other.test/", "https://pivot.example.test")):
        result = ModelCatalog(replace(base, model_console_url=console, public_origin=public)).console_dto()
        assert result.embed_url is None and result.state == "blocked"


def test_local_console_tls_still_verifies_named_host(tmp_path: Path):
    """A pinned development route must not disable certificate verification."""
    import subprocess
    from pivot_app.model_catalog import ModelCatalog
    cert = tmp_path / "local.crt"
    key = tmp_path / "local.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=wrong.invalid", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    import http.server
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cfg = dataclasses.replace(_settings("unused", "http://127.0.0.1:1"), model_console_ca=str(cert))
    try:
        with pytest.raises(ssl.SSLCertVerificationError):
            ModelCatalog(cfg)._console_get(f"https://magpie.pivot2.test:{server.server_port}/")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_default_mode_is_not_implicit_simulation():
    settings = AppSettings.from_env(root_dir=Path(__file__).resolve().parents[1], database_url="unused")
    assert settings.use_fake_router is False
    assert settings.router_model == ""


def test_live_failures_have_actionable_message_no_fake_or_clarify(database: str):
    async def failure(_system: str, _messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind="error", error="AuthenticationError: 401 invalid upstream credentials")

    with _client(create_app(_settings(database, "http://127.0.0.1:1"), stream_fn=failure)) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "failed", "text": "请调研并派单"})
        snap = _await_terminal(cli, "failed")
        reply = next(m for m in snap["messages"] if m["role"] == "assistant")
        assert "鉴权失败" in reply["text"] and "未生成模拟回复" in reply["text"]
        assert "invalid upstream credentials" not in reply["text"]
        assert snap["gates"] == [] and snap["tasks"] == []

    async def quota_failure(_system: str, _messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind="error", error="RateLimitError")

    with _client(create_app(_settings(database, "http://127.0.0.1:1"), stream_fn=quota_failure)) as quota:
        quota.post("/api/v1/user/messages", json={"client_message_id": "quota", "text": "请调研并派单"})
        snap = _await_terminal(quota, "quota")
        reply = next(m for m in reversed(snap["messages"]) if m["role"] == "assistant")
        assert "额度不足" in reply["text"] and not snap["gates"] and not snap["tasks"]



class AnonymousGatewayHandler(BaseHTTPRequestHandler):
    """Stand-in for a Magpie gateway that serves /v1/messages without a credential."""

    requests: list[dict[str, Any]] = []
    reject = False

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.requests.append({"path": self.path, "authorization": self.headers.get("Authorization"), "body": __import__("json").loads(body)})
        if self.reject:
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":{"type":"authentication_error","message":"denied"}}')
            return
        reply = '{"kind":"answer","text":"匿名网关真实回复"}'
        chunks = [
            f"event: message_start\ndata: {{\"type\":\"message_start\",\"message\":{{\"id\":\"msg_1\",\"type\":\"message\",\"role\":\"assistant\",\"content\":[],\"model\":\"{self.requests[-1]['body']['model']}\",\"stop_reason\":null,\"stop_sequence\":null,\"usage\":{{\"input_tokens\":1,\"output_tokens\":0}}}}}}\n\n",
            "event: content_block_start\ndata: {\"type\":\"content_block_start\",\"index\":0,\"content_block\":{\"type\":\"text\",\"text\":\"\"}}\n\n",
            f"event: content_block_delta\ndata: {{\"type\":\"content_block_delta\",\"index\":0,\"delta\":{{\"type\":\"text_delta\",\"text\":{__import__('json').dumps(reply)}}}}}\n\n",
            "event: content_block_stop\ndata: {\"type\":\"content_block_stop\",\"index\":0}\n\n",
            "event: message_delta\ndata: {\"type\":\"message_delta\",\"delta\":{\"stop_reason\":\"end_turn\",\"stop_sequence\":null},\"usage\":{\"output_tokens\":6}}\n\n",
            "event: message_stop\ndata: {\"type\":\"message_stop\"}\n\n",
        ]
        payload = "".join(chunks).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        payload = __import__("json").dumps({"data": [{"id": "workbuddy/hy4std"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


@contextmanager
def anonymous_gateway(reject: bool = False):
    AnonymousGatewayHandler.requests = []
    AnonymousGatewayHandler.reject = reject
    server = ThreadingHTTPServer(("127.0.0.1", 0), AnonymousGatewayHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_empty_credential_still_calls_gateway_and_reports_only_real_rejections(database: str, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ambient-must-not-be-used")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "ambient-must-not-be-used")

    def anonymous_cfg(url: str) -> AppSettings:
        return AppSettings(
            root_dir=Path(__file__).resolve().parents[1], database_url=database,
            admin_token="test-admin-token", model_gateway_url=url, model_api_key="",
            router_model="", use_fake_router=False, model_catalog_timeout=1.0,
        )

    # Anonymous gateway available: the turn must go out to the real gateway, not stop at
    # a credential pre-check and not fall back to a scripted/simulated reply.
    with anonymous_gateway() as url, _client(create_app(anonymous_cfg(url))) as cli:
        cli.get("/api/v1/user/settings?refresh_models=true")
        assert cli.put("/api/v1/user/settings", json={"model": "workbuddy/hy4std"}).status_code == 200
        cli.post("/api/v1/user/messages", json={"client_message_id": "anonymous-ok", "text": "请回答"})
        snap = _await_terminal(cli, "anonymous-ok")
        reply = next(m for m in reversed(snap["messages"]) if m["role"] == "assistant")
        assert reply["text"] == "匿名网关真实回复"
        assert reply["status"] == "done"
        assert len(AnonymousGatewayHandler.requests) == 1
        request = AnonymousGatewayHandler.requests[0]
        assert request["path"] == "/v1/messages"
        assert request["authorization"] is None
        assert request["body"]["model"] == "workbuddy/hy4std"

    # Only a real gateway rejection produces a failure message ("主脑调用失败"/"鉴权失败").
    with anonymous_gateway(reject=True) as url, _client(create_app(anonymous_cfg(url))) as cli:
        cli.get("/api/v1/user/settings?refresh_models=true")
        assert cli.put("/api/v1/user/settings", json={"model": "workbuddy/hy4std"}).status_code == 200
        cli.post("/api/v1/user/messages", json={"client_message_id": "anonymous-denied", "text": "请回答"})
        snap = _await_terminal(cli, "anonymous-denied")
        reply = next(m for m in reversed(snap["messages"]) if m["role"] == "assistant")
        assert "凭据未配置" not in reply["text"] and "未生成模拟回复" in reply["text"]
        assert reply["status"] == "done"
        user = next(m for m in reversed(snap["messages"]) if m["client_message_id"] == "anonymous-denied")
        assert user["status"] == "failed"
        assert len(AnonymousGatewayHandler.requests) >= 1
        assert not snap["gates"] and not snap["tasks"]


def test_missing_model_still_blocks_anonymous_turn(database: str):
    with anonymous_gateway() as url, _client(create_app(AppSettings(
        root_dir=Path(__file__).resolve().parents[1], database_url=database,
        admin_token="test-admin-token", model_gateway_url=url, model_api_key="",
        router_model="", use_fake_router=False, model_catalog_timeout=1.0,
    ))) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "no-model", "text": "请回答"})
        snap = _await_terminal(cli, "no-model")
        reply = next(m for m in reversed(snap["messages"]) if m["role"] == "assistant")
        assert "主脑模型未配置" in reply["text"]
        assert AnonymousGatewayHandler.requests == []


def test_local_model_policy_allows_verified_non_hunyuan_and_preserves_dispatch_model(database: str):
    from pivot_app.decision import Dispatch
    from pivot_app.plugin import PluginRegistry
    from pivot_app.turns import make_plan
    from pivot_ledger import Ledger

    with catalog_server() as url:
        cfg = _settings(database, url)
        app = create_app(cfg)
        with _client(app) as cli:
            assert app.state.model_catalog.allows_local_model("isolated/model-a") is True
            assert app.state.model_catalog.allows_local_model("bare-alias") is False
            cli.get("/api/v1/user/settings?refresh_models=true")
            assert app.state.model_catalog.allows_local_model("isolated/model-a") is True
            assert app.state.model_catalog.allows_local_model("unlisted/model-x") is False
            assert app.state.runner._live_stream_for_model("isolated/model-a") is not None
            with pytest.raises(ValueError, match="unverified local model"):
                app.state.runner._live_stream_for_model("unlisted/model-x")
            stream, err = app.state.runner._turn_stream("unlisted/model-x")
            assert stream is None and err and "已验证的 Magpie 目录" in err

        ledger = Ledger(database)
        try:
            ledger.upsert_setting("preference", "model.worker", {"value": "isolated/model-b"})
            plugins = PluginRegistry([cfg.root_dir / "plugins"])
            plan = make_plan(
                "trn_local_model", "owner", 1,
                Dispatch(plugin="research", title="核对", goal="检查非混元模型透传"),
                plugins, ledger=ledger,
            )
            assert plan.effects[0].task.model == "isolated/model-b"
        finally:
            ledger.dispose()
