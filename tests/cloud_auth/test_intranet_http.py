"""A's app policy with a simulated accepted socket, actual PG and a synthetic Magpie HTTP server."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import sys
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import uvicorn
from sqlalchemy import func, select
from uvicorn.server import ServerState

from pivot_app.cloud_business import CLOUD_ROUTES, register_cloud_business
from pivot_app.main import AppSettings, create_app
from pivot_cloud.auth import authority
from pivot_cloud.gateway import Gateway
from pivot_cloud.peer import _accepted_uid, owner_transport, peer_uid
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.types import utcnow
from tests.cloud_business import test_business

MODEL, SECRET, gateway = test_business.MODEL, test_business.SECRET, test_business.gateway

ROOT = Path(__file__).resolve().parents[2]
UDS = "/synthetic-only/pivot-owner.sock"
ORIGIN = "http://private.pivot.test"
API = "/pivot2/api/v1/user"
UID = os.geteuid() + 43000
PORT = 19321


class SyntheticSocket:
    def __init__(self, uid=UID, family=socket.AF_UNIX, path=UDS, failure=None):
        self.family = family
        self.path = path if family == socket.AF_UNIX else ("127.0.0.1", PORT)
        self.uid = uid
        self.failure = failure

    def getsockname(self):
        return self.path

    def getpeername(self):
        return "" if self.family == socket.AF_UNIX else ("127.0.0.1", 62000)

    def getsockopt(self, level, opt, limit):
        if sys.platform == "darwin":
            assert (level, opt, limit) == (0, socket.LOCAL_PEERCRED, 128)
            if self.failure:
                raise self.failure
            return struct.pack("=II", 0, self.uid & 0xffffffff)
        assert (level, opt, limit) == (socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        if self.failure:
            raise self.failure
        return struct.pack("3i", 31, self.uid, 31)


def _edge(app, config, *args):
    if app.state.settings.intranet_ingress_uid is None:
        return Gateway(app, config, *args)
    return Gateway(app, config, *args, owner_state=app.state.settings.root_dir)


def _owner_headers(edge, headers):
    from time import monotonic
    from pivot_cloud.auth import Device
    if edge.access:
        token = "s" * 43
        edge.access.sessions[hashlib.sha256(token.encode()).hexdigest()] = Device("test", "", monotonic() + 30)
        headers.setdefault("Cookie", "pivot_owner=" + token)


def client(edge, sock=None, *, origin=ORIGIN, **headers):
    if sock and sock.uid == UID and sock.family == socket.AF_UNIX:
        _owner_headers(edge, headers)
    config = uvicorn.Config(edge, http=owner_transport(UDS), interface="asgi3",
                            proxy_headers=False, lifespan="off", ws="none", log_config=None)
    protocol = owner_transport(UDS)(config, ServerState(), {})
    transport = SimpleNamespace(get_extra_info=lambda name: sock if name == "socket" else None)
    protocol.connection_made(transport)

    async def asgi(scope, receive, send):
        actual = dict(scope, server=protocol.server, client=protocol.client, scheme=protocol.scheme)
        return await protocol.app(actual, receive, send)

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi), base_url=origin,
                             trust_env=False, headers=headers)


@pytest.fixture
def intranet(database, tmp_path, gateway):
    shutil.copytree(ROOT / "plugins", tmp_path / "plugins")
    dist = tmp_path / "frontend/dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><head></head><body>HTTP fixture</body></html>")
    (dist / "assets/app.js").write_text("void 0")
    (tmp_path / "owner.key").write_text("a" * 48)
    (tmp_path / "owner.key").chmod(0o600)
    settings = AppSettings(root_dir=tmp_path, database_url=database, admin_token="synthetic-admin",
                           model_console_backend="http://127.0.0.1:19009",
                           model_console_key_file=str(tmp_path / "owner.key"),
                           model_gateway_url=gateway.url, model_api_key=SECRET, router_model="",
                           use_fake_router=False, coding_projects={}, terminal_cookie="a" * 48,
                           cloud_origin=ORIGIN, port=PORT, intranet_ingress_uid=UID,
                           attachments_dir=tmp_path / "attachments", artifacts_dir=tmp_path / "blobs")
    app = create_app(settings)
    cfg = {"version": "1.0.0-synthetic", "instance_id": "83" * 16}
    register_cloud_business(app, settings=settings, state=tmp_path, config=cfg, catalog=app.state.model_catalog)

    def no_password(*args):
        pytest.fail("HTTP must not create or resolve a Pivot password")

    try:
        yield _edge(app, cfg, no_password, UDS, CLOUD_ROUTES)
    finally:
        app.state.ledger.dispose()


def test_fixed_http_origin_does_not_change_default_https():
    from dataclasses import replace

    assert authority(ORIGIN, scheme="http") == "private.pivot.test"
    assert authority("http://private.pivot.test:8090", scheme="http") == "private.pivot.test:8090"
    with pytest.raises(ValueError):
        authority(ORIGIN)
    for bad in ("http://private.pivot.test:80", "http://PRIVATE.pivot.test", "http://127.0.0.1",
                "http://private.pivot.test/", "http://private.pivot.test?x", "https://private.pivot.test",
                "http://owner@private.pivot.test", "http://private.pivot.test./"):
        with pytest.raises(ValueError):
            authority(bad, scheme="http")
    root = AppSettings(root_dir=ROOT, port=PORT, database_url="unused", admin_token="test",
                       model_gateway_url="", model_api_key="", router_model="", use_fake_router=False,
                       coding_projects={}, terminal_cookie="a" * 48)
    for uid in (0, os.geteuid(), True, -1):
        with pytest.raises(ValueError):
            replace(root, cloud_origin=ORIGIN, intranet_ingress_uid=uid)
    with pytest.raises(ValueError):
        replace(root, cloud_origin=ORIGIN)
    with pytest.raises(ValueError):
        replace(root, intranet_ingress_uid=UID)


def test_synthetic_accept_load_checks_name_family_and_os_return_and_not_headers():
    assert _accepted_uid(SyntheticSocket(), UDS) == UID
    assert _accepted_uid(SyntheticSocket(path=UDS + ".other"), UDS) is None
    assert _accepted_uid(SyntheticSocket(family=socket.AF_INET), UDS) is None
    assert _accepted_uid(SyntheticSocket(failure=PermissionError(1, "synthetic")), UDS) is None
    assert _accepted_uid(SyntheticSocket(uid=-1), UDS) is None
    assert peer_uid({"pivot.intranet_peer": (True, UID)}) is None


@pytest.mark.parametrize("sock", [
    None, SyntheticSocket(uid=UID + 1), SyntheticSocket(path=UDS + ".other"),
    SyntheticSocket(failure=PermissionError(1, "synthetic")),
])
async def test_missing_or_wrong_kernel_identity_never_borrows_headers(intranet, sock):
    async with client(intranet, sock) as no:
        for p in ("/", "/login", "/pivot2/", "/devices", API + "/snapshot", API + "/stream?once=true",
                  "/api/health", API + "/cloud/status", API + "/tasks"):
            reply = await no.get(p, headers={"X-Pivot-Owner": "true", "Remote-User": "owner",
                                             "X-Forwarded-For": "127.0.0.1", "X-Connector-Uid": str(UID)})
            assert reply.status_code == 403 and "set-cookie" not in reply.headers
        assert (await no.get("/pivot2/")).status_code == 403
        assert (await no.get(API + "/snapshot", headers={"Origin": ORIGIN})).status_code == 403


async def test_readiness_uid_and_worker_listener_never_owner(intranet):
    async with client(intranet, SyntheticSocket(uid=os.geteuid())) as service:
        response = await service.get("/api/health")
        assert response.json() == {"ok": True, "version": "1.0.0-synthetic", "instance": "83" * 16,
                                   "contract": "pivot2-intranet-http-v1"}
        assert "strict-transport-security" not in response.headers
        for p in ("/pivot2/", "/login", API + "/snapshot", API + "/stream?once=true"):
            assert (await service.get(p)).status_code == 403
        assert (await service.get("/api/health", headers={"Host": "cross.example.test"})).status_code == 403
    async with client(intranet, SyntheticSocket(family=socket.AF_INET), origin=f"http://127.0.0.1:{PORT}") as worker:
        assert (await worker.get("/pivot2/")).status_code == 404
        assert (await worker.get("/api/health")).status_code == 404
        assert (await worker.post("/api/v1/worker/claim", json={})).status_code == 401


async def test_authorized_http_owner_does_not_leak_cookies_or_open_legacy_routes(intranet):
    async with client(intranet, SyntheticSocket()) as owner, client(intranet, SyntheticSocket()) as second:
        assert (await owner.get("/")).headers["location"] == "/pivot2/"
        page = await owner.get("/pivot2/")
        assert page.status_code == 200 and 'name="pivot-intranet-http" content="1"' in page.text
        assert page.headers["cache-control"] == "private, no-store"
        assert "strict-transport-security" not in page.headers
        assert page.headers["x-frame-options"] == "DENY"
        assert "form-action 'self'" in page.headers["content-security-policy"]
        assert "set-cookie" not in page.headers and not owner.cookies
        for method, p in (("GET", "/login"), ("POST", "/login"), ("GET", "/devices"),
                          ("POST", "/devices/revoke"), ("POST", "/logout"),
                          ("GET", "/magpie/"),
                          ("POST", API + "/gates/t/resolve"), ("GET", "/api/v1/admin/workers"),
                          ("POST", "/api/v1/worker/claim"), ("GET", API + "/executor-local-setup"),
                          ("GET", API + "/channels/foo/bar"), ("GET", API + "/tasks/t/terminals")):
            assert (await owner.request(method, p, headers={"Origin": ORIGIN}, json={})).status_code == 404
        assert (await owner.get(API + "/workbench", headers={"Origin": ORIGIN})).status_code in {200, 403}
        assert (await owner.get(API + "/snapshot", headers={"Cookie": "legacy=1"})).status_code == 403
        for header in ({"Authorization": "Bearer ignored"},
                       {"Forwarded": "host=private.pivot.test"}, {"X-Forwarded-Proto": "https"},
                       {"Host": "private.pivot.test:80"}):
            assert (await owner.get(API + "/snapshot", headers=header)).status_code == 403
        draft = {"order": ["work", "chat"], "revision": 0}
        for header in ({}, {"Origin": "null"}, {"Origin": "https://private.pivot.test"},
                       {"Origin": "http://offsite.test"}, {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"}):
            assert (await owner.put(API + "/navigation", headers=header, json=draft)).status_code == 403
        assert (await owner.put(API + "/navigation", headers={"Origin": ORIGIN}, data=draft)).status_code == 403
        assert (await owner.put(API + "/navigation", headers={"Origin": ORIGIN}, json=draft)).status_code == 200
        assert (await second.get(API + "/navigation")).json()["order"] == draft["order"]
        stream = await second.get(API + "/stream?once=true")
        assert "event: heartbeat" in stream.text
        assert "access-control-allow-origin" not in stream.headers
        assert not second.cookies


def test_native_magpie_marker_and_frame_policy_are_explicit_opt_in(intranet):
    assert "pivot-native-magpie" not in intranet.page
    assert "frame-src 'none'" in intranet.policy
    enabled = _edge(intranet.app, {
        "version": "test", "instance_id": "fa" * 16, "native_magpie_path": "/magpie/",
    }, None, UDS, CLOUD_ROUTES)
    assert '<meta name="pivot-native-magpie" content="/magpie/">' in enabled.page
    assert "frame-src 'self'" in enabled.policy
    assert "frame-ancestors 'none'" in enabled.policy
    for bad in ("/other/", "", None, 1):
        with pytest.raises(ValueError):
            _edge(intranet.app, {
                "version": "test", "instance_id": "fa" * 16, "native_magpie_path": bad,
            }, None, UDS, CLOUD_ROUTES)


async def test_native_magpie_http_headers_keep_frame_ancestors_closed(intranet):
    enabled = _edge(intranet.app, {
        "version": "test", "instance_id": "fa" * 16, "native_magpie_path": "/magpie/",
    }, None, UDS, CLOUD_ROUTES)
    async with client(intranet, SyntheticSocket()) as owner:
        plain = await owner.get("/pivot2/")
        assert "pivot-native-magpie" not in plain.text
        assert "frame-src 'none'" in plain.headers["content-security-policy"]
    async with client(enabled, SyntheticSocket()) as owner:
        page = await owner.get("/pivot2/")
        assert page.status_code == 200
        assert '<meta name="pivot-native-magpie" content="/magpie/">' in page.text
        assert "frame-src 'self'" in page.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert page.headers["x-frame-options"] == "DENY"


async def test_actual_cloud_business_over_simulated_ingress_and_real_postgres(intranet, gateway):
    app = intranet.app
    command = str(uuid4())
    async with app.router.lifespan_context(app), client(intranet, SyntheticSocket()) as owner:
        await app.state.cloud_business.resume()
        status = await owner.get(API + "/cloud/status")
        assert status.json() == {"catalog_state": "empty", "selected": None, "verified_at": None,
                                 "models": [], "worker": "unavailable"}
        msg = "测试空配置保留对话"
        receipt = await owner.post(API + "/messages", headers={"Origin": ORIGIN},
                                   json={"client_message_id": str(uuid4()), "text": msg})
        assert receipt.status_code == 200
        async with asyncio.timeout(8):
            while True:
                messages = (await owner.get(API + "/messages")).json()
                if any(item["role"] == "assistant" and "本轮未调用模型" in item["text"] for item in messages):
                    assert any(item["role"] == "user" and item["text"] == msg for item in messages)
                    break
                await asyncio.sleep(.05)
        assert gateway.calls == []
        gateway.data = [{"id": MODEL}]
        await app.state.cloud_business.resume()
        listed = (await owner.get(API + "/cloud/status")).json()
        assert listed["selected"] is None and listed["models"] == [MODEL]
        command_headers = {"Origin": ORIGIN, "X-Pivot-Intent": "cloud", "X-Command-Id": command}
        body = {"model": MODEL, "confirm": "test-and-select"}
        r = await owner.post(API + "/cloud/verify", json=body, headers=command_headers)
        assert r.status_code == 200 and r.json()["selected"] == MODEL and r.json()["verified_at"]
        assert r.json()["worker"] == "unavailable"  # model compatibility is not Worker readiness
        assert SECRET not in r.text and "set-cookie" not in r.headers
        assert (await owner.post(API + "/cloud/verify", json=body, headers=command_headers)).status_code == 409
        assert len(gateway.calls) == 1 and gateway.calls[0][0] == "/v1/messages"
        with app.state.ledger.readonly() as db:
            for table in (S.Task, S.Job, S.Worker):
                assert db.scalar(select(func.count()).select_from(table)) == 0

async def test_intranet_release_status_is_owner_only_pure_and_exact(intranet, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("Reading release status must not initiate network activity")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    status = API + "/release-status"
    async with client(intranet, SyntheticSocket()) as owner:
        response = await owner.get(status)
        assert response.json() == {"state": "unconfigured", "current": None, "target": None,
                                   "checked_at": None, "valid_until": None, "findings": []}
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        assert "default-src 'none'" in response.headers["content-security-policy"]
        assert "set-cookie" not in response.headers
        for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            assert (await owner.request(method, status, headers={"Origin": ORIGIN})).status_code == 404
        for suffix in ("/", "/apply", "/restart", "?refresh=1", "?source=http%3A%2F%2Fexample.test"):
            assert (await owner.get(status + suffix)).status_code == 404
        assert (await owner.get(status, headers={"Host": "other.pivot.test"})).status_code == 403
        assert (await owner.get(status, headers={"Origin": "http://other.pivot.test"})).status_code == 403
    for sock in (None, SyntheticSocket(uid=UID + 1), SyntheticSocket(uid=os.geteuid())):
        async with client(intranet, sock) as denied:
            assert (await denied.get(status)).status_code == 403
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=intranet.app),
                                base_url=ORIGIN, trust_env=False) as direct:
        reply = await direct.get("/api/v1/user/release-status", headers={"X-Pivot-Owner": "true"})
        assert reply.status_code == 403


_DRAFT = API + "/capability-drafts/"
_SKILL = {"kind": "skill", "name": "weekly-note", "spec": {"content": "按日期整理已提供的事实。"}}


def _review():
    return {"Origin": ORIGIN, "X-Pivot-Intent": "cloud", "X-Command-Id": str(uuid4()),
            "Content-Type": "application/json"}


async def test_intranet_drafts_need_the_approved_transport_and_exact_post(intranet):
    headers = _review()
    for sock in (None, SyntheticSocket(uid=UID + 1), SyntheticSocket(uid=os.geteuid())):
        async with client(intranet, sock) as denied:
            for action in ("preview", "confirm", "list", "publish-skill"):
                spoof = {**headers, "X-Pivot-Owner": "true", "X-Connector-Uid": str(UID)}
                assert (await denied.post(_DRAFT + action, headers=spoof, json={})).status_code == 403
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=intranet.app), base_url=ORIGIN) as direct:
        assert (await direct.post(_DRAFT[7:] + "list", headers=headers, json={})).status_code == 403
    async with client(intranet, SyntheticSocket()) as owner:
        for verb, path in (("GET", _DRAFT + "list"), ("PUT", _DRAFT + "confirm"),
                           ("POST", _DRAFT + "publish"), ("POST", _DRAFT + "preview/"),
                           ("POST", API + "/capabilities/drafts"), ("POST", API + "/plugins/imports")):
            assert (await owner.request(verb, path, headers=headers, json={})).status_code == 404
        for delta in ({"Origin": "http://not-owner.test"}, {"Host": "other.pivot.test"},
                      {"X-Forwarded-Host": "other.pivot.test"}, {"Sec-Fetch-Site": "cross-site"},
                      {"Cookie": "legacy=1"}, {"X-Command-Id": "bad"}, {"X-Pivot-Intent": "wrong"},
                      {"Content-Type": "text/plain"}):
            assert (await owner.post(_DRAFT + "list", headers={**headers, **delta}, json={})).status_code == 403
        for suffix in ("list?override=1", "%6cist"):
            assert (await owner.post(_DRAFT + suffix, headers=headers, json={})).status_code == 403
        assert (await owner.post(_DRAFT + "preview", headers=headers, json={"x": "a" * 16384})).status_code == 403
        assert (await owner.post(_DRAFT + "list", headers=headers, json={})).json() == {"drafts": []}


async def test_intranet_drafts_private_create_only_and_separate_workspace_review(intranet, gateway):
    bodies = [_SKILL, {"kind": "mcp", "name": "docs", "spec": {"url": "https://docs.example.org/mcp"}},
              {"kind": "tool", "name": "digest", "spec": {"summary": "只读摘要"}},
              {"kind": "plugin", "name": "project-planning", "spec": {
                  "summary": "核对计划", "when_to_use": "核对验收时", "instructions": "注明未测项。"}}]
    async with client(intranet, SyntheticSocket()) as owner:
        for body in bodies:
            headers = _review()
            response = await owner.post(_DRAFT + "preview", headers=headers, json=body)
            assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
            assert "set-cookie" not in response.headers and not owner.cookies
            preview = response.json()
            assert preview["state"] == "preview" and preview["draft"]["enabled"] is False
            ticket = {k: preview[k] for k in ("id", "sha256")}
            assert (await owner.post(_DRAFT + "confirm", headers=_review(), json=ticket)).status_code == 409
            altered = {**ticket, "sha256": "0" * 64}
            assert (await owner.post(_DRAFT + "confirm", headers=headers, json=altered)).status_code == 409
            assert (await owner.post(_DRAFT + "confirm", headers=headers, json=ticket)).json() == {
                "state": "private", "enabled": False, "sha256": ticket["sha256"]}
            assert (await owner.post(_DRAFT + "confirm", headers=headers, json=ticket)).status_code == 409
            assert (await owner.post(_DRAFT + "preview", headers=headers, json=body)).status_code == 409

        headers = _review()
        listing = (await owner.post(_DRAFT + "list", headers=headers, json={})).json()
        assert len(listing["drafts"]) == 4
        assert all(not item["enabled"] and not item["auto_attach"] for item in listing["drafts"])
        assert intranet.app.state.plugins.get("project-planning") is None
        assert not (await owner.get(API + "/messages")).json()
        assert gateway.calls == []
        skill = next(d for d in listing["drafts"] if d["kind"] == "skill")
        publish = {"name": skill["name"], "sha256": skill["sha256"], "confirm": True}
        endpoint = _DRAFT + "publish-skill"
        assert (await owner.post(endpoint, headers=headers, json=publish)).status_code == 422
        publish["id"] = listing["id"]
        assert (await owner.post(endpoint, headers=_review(), json=publish)).status_code == 409
        assert (await owner.post(endpoint, headers=headers, json={**publish, "confirm": False})).status_code == 422
        assert (await owner.post(endpoint, headers=headers, json={**publish, "name": "docs"})).status_code == 409
        published = (await owner.post(endpoint, headers=headers, json=publish)).json()
        assert published["state"] == "workspace" and published["source"] == "intranet-http"
        assert published["enabled"] is False and published["auto_attach"] is False
        assert published["access_tier"] == "readonly" and published["executable"] is False
        assert (await owner.post(endpoint, headers=headers, json=publish)).status_code == 409
        with intranet.app.state.ledger.readonly() as db:
            saved = db.get(S.Setting, ("capability", "skill:weekly-note")).value
            assert not saved["enabled"] and not saved["auto_attach"] and saved["access_tier"] == "readonly"
            assert saved["source"] == "intranet-http" and saved["version"] == 1
            assert db.get(S.Setting, ("capability", "mcp:docs")) is None


async def test_intranet_drafts_expires_and_does_not_leak_to_another_instance(intranet, monkeypatch):
    from pivot_app.api import conversation_drafts as drafts

    alt = _edge(intranet.app, {"version": "test", "instance_id": "fa" * 16}, None, UDS, CLOUD_ROUTES)
    headers = _review()
    async with client(intranet, SyntheticSocket()) as owner, client(alt, SyntheticSocket()) as other:
        preview = (await owner.post(_DRAFT + "preview", headers=headers, json=_SKILL)).json()
        ticket = {k: preview[k] for k in ("id", "sha256")}
        assert (await other.post(_DRAFT + "confirm", headers=headers, json=ticket)).status_code == 409
        now = drafts.time.monotonic()
        monkeypatch.setattr(drafts, "time", SimpleNamespace(monotonic=lambda: now + 301))
        assert (await owner.post(_DRAFT + "confirm", headers=headers, json=ticket)).status_code == 409
        preview = (await owner.post(_DRAFT + "preview", headers=headers, json=_SKILL)).json()
        ticket = {k: preview[k] for k in ("id", "sha256")}
        assert (await owner.post(_DRAFT + "confirm", headers=headers, json=ticket)).status_code == 200
        assert (await other.post(_DRAFT + "list", headers=headers, json={})).json() == {"drafts": []}
        assert len((await owner.post(_DRAFT + "list", headers=headers, json={})).json()["drafts"]) == 1


async def test_real_unix_socket_rejects_unapproved_service_peer(intranet):
    # Keep the path short enough for sockaddr_un on both Darwin and Linux.
    import tempfile
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        await _assert_real_peer_rejected(intranet, str(Path(folder) / "owner.sock"))


async def _assert_real_peer_rejected(intranet, path):
    settings = intranet.app.state.settings
    assert os.geteuid() != settings.intranet_ingress_uid
    edge = _edge(intranet.app, {"version": "test", "instance_id": "fa" * 16}, None, path, CLOUD_ROUTES)
    config = uvicorn.Config(edge, interface="asgi3", http=owner_transport(path), proxy_headers=False,
                            log_config=None, access_log=False, lifespan="off", ws="none")
    server = uvicorn.Server(config)
    try:
        listener = socket.socket(socket.AF_UNIX)
    except PermissionError:
        pytest.skip("Host policy forbids AF_UNIX; real connector transport not exercised.")
    with listener:
        listener.bind(path)
        listener.listen()
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        task.result()
                    await asyncio.sleep(.02)
            async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=path),
                                         base_url=ORIGIN, trust_env=False) as direct:
                assert (await direct.get("/api/health")).status_code == 200
                assert (await direct.post(_DRAFT + "list", headers=_review(), json={})).status_code == 403
        finally:
            server.should_exit = True
            await task


_CAPABILITIES = API + "/cloud/capabilities"
_MANAGE = _CAPABILITIES + "/manage"
_CLOUD_ORIGIN = "https://ui.pivot.test"
_CLOUD_PASSWORD = "synthetic-ordinary-cloud-owner"


def _cloud_derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000).hex()


def _cloud_config():
    salt = bytes.fromhex("3f" * 16)
    return {"salt": salt.hex(), "hash": _cloud_derive(_CLOUD_PASSWORD, salt),
            "version": "1.0.0-synthetic", "instance_id": "83" * 16}


def _direct_gateway_client(edge, *, uid=UID, origin=ORIGIN, **headers):
    """Simulate an accepted ingress peer without requiring Linux SO_PEERCRED locally."""
    from pivot_cloud.peer import _MARK
    if uid == UID:
        _owner_headers(edge, headers)

    async def asgi(scope, receive, send):
        scheme = "http" if getattr(edge, "ingress_uid", None) is not None else "https"
        actual = dict(scope, server=(UDS, None), client=None, scheme=scheme,
                      raw_path=scope.get("raw_path") or scope["path"].encode())
        if uid is not None:
            actual["pivot.intranet_peer"] = (_MARK, uid)
        await edge(actual, receive, send)

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi), base_url=origin,
                             trust_env=False, headers=headers)


async def _publish_intranet_skill(owner, name="weekly-note", content="按日期整理已提供的事实。"):
    pair = _review()
    preview = await owner.post(_DRAFT + "preview", headers=pair,
                               json={"kind": "skill", "name": name, "spec": {"content": content}})
    assert preview.status_code == 200, preview.text
    ticket = {key: preview.json()[key] for key in ("id", "sha256")}
    confirmed = await owner.post(_DRAFT + "confirm", headers=pair, json=ticket)
    assert confirmed.status_code == 200, confirmed.text
    publish_pair = _review()
    listing_response = await owner.post(_DRAFT + "list", headers=publish_pair, json={})
    assert listing_response.status_code == 200, listing_response.text
    listing = listing_response.json()
    matches = [item for item in listing["drafts"] if item["kind"] == "skill" and item["name"] == name]
    assert len(matches) == 1 and listing.get("id")
    row = matches[0]
    published = await owner.post(_DRAFT + "publish-skill", headers=publish_pair,
                                 json={"name": name, "sha256": row["sha256"], "confirm": True, "id": listing["id"]})
    assert published.status_code == 200, published.text
    return published.json(), row


async def test_intranet_drafts_roundtrip_frontmatter_and_boundaries(intranet):
    content = "---\r\nname: weekly-note\r\ndescription: 按日期整理\r\n---\r\n按日期整理已提供的事实。"
    for denied_uid in (None, UID + 1, os.geteuid()):
        async with _direct_gateway_client(intranet, uid=denied_uid) as denied:
            assert (await denied.post(_DRAFT + "preview", headers=_review(), json=_SKILL)).status_code == 403
    async with _direct_gateway_client(intranet) as owner:
        for delta in ({"Origin": "http://other.test"}, {"Host": "other.pivot.test"},
                      {"X-Forwarded-Host": "other.pivot.test"}, {"Sec-Fetch-Site": "cross-site"},
                      {"Cookie": "legacy=1"}, {"Authorization": "Bearer ignored"},
                      {"X-Pivot-Intent": "wrong"}, {"X-Command-Id": "bad"}):
            assert (await owner.post(_DRAFT + "preview", headers={**_review(), **delta},
                                     json=_SKILL)).status_code == 403
        assert (await owner.post(_DRAFT + "list?override=1", headers=_review(), json={})).status_code in (400, 403)
        oversized = {**_SKILL, "spec": {"content": "x" * 17000}}
        assert (await owner.post(_DRAFT + "preview", headers=_review(), json=oversized)).status_code in (403, 413)
        for bad_url in ("http://127.0.0.1/mcp", "https://localhost/mcp",
                        "https://docs.example.org/mcp?token=do-not-echo",
                        "https://user:do-not-echo@docs.example.org/mcp",
                        "https://docs.example.org:4444/mcp"):
            response = await owner.post(_DRAFT + "preview", headers=_review(),
                                        json={"kind": "mcp", "name": "docs", "spec": {"url": bad_url}})
            assert response.status_code in (403, 422) and "do-not-echo" not in response.text
        for bad_content in ("token=do-not-echo", "---\nallowed-tools: all\n---\nbody",
                            "---\nname: one\nname: two\n---\nbody", "---\nname: only\n---"):
            response = await owner.post(_DRAFT + "preview", headers=_review(),
                                        json={"kind": "skill", "name": "weekly-note",
                                              "spec": {"content": bad_content}})
            assert response.status_code == 422 and "do-not-echo" not in response.text

        pair = _review()
        preview = await owner.post(_DRAFT + "preview", headers=pair,
                                   json={"kind": "skill", "name": "weekly-note", "spec": {"content": content}})
        assert preview.status_code == 200
        shown = preview.json()
        assert shown["state"] == "preview" and shown["draft"]["spec"]["content"] == content
        assert shown["draft"]["enabled"] is False and shown["draft"]["auto_attach"] is False
        assert shown["draft"]["access_tier"] == "readonly"
        ticket = {key: shown[key] for key in ("id", "sha256")}
        assert (await owner.post(_DRAFT + "confirm", headers=_review(), json=ticket)).status_code == 409
        confirmed = await owner.post(_DRAFT + "confirm", headers=pair, json=ticket)
        assert confirmed.json() == {"state": "private", "sha256": ticket["sha256"], "enabled": False}
        assert (await owner.post(_DRAFT + "confirm", headers=pair, json=ticket)).status_code == 409

        listing_pair = _review()
        listing = (await owner.post(_DRAFT + "list", headers=listing_pair, json={})).json()
        row = next(item for item in listing["drafts"] if item["kind"] == "skill" and item["name"] == "weekly-note")
        assert row["sha256"] == ticket["sha256"] and listing.get("id")
        publish = {"name": "weekly-note", "sha256": row["sha256"], "confirm": True, "id": listing["id"]}
        assert (await owner.post(_DRAFT + "publish-skill", headers=_review(), json=publish)).status_code == 409
        published = (await owner.post(_DRAFT + "publish-skill", headers=listing_pair, json=publish)).json()
        assert published["sha256"] == row["sha256"]
        assert published["content_sha256"] == hashlib.sha256(content.encode()).hexdigest()
        assert published["state"] == "workspace" and published["source"] == "intranet-http"
        assert published["kind"] == "skill" and published["slug"] == "weekly-note" and published["name"] == "weekly-note"
        assert published["enabled"] is False and published["auto_attach"] is False
        assert published["access_tier"] == "readonly" and published["executable"] is False
        assert (await owner.post(_DRAFT + "publish-skill", headers=listing_pair, json=publish)).status_code == 409
        replay_pair = _review()
        replay_listing = (await owner.post(_DRAFT + "list", headers=replay_pair, json={})).json()
        replay = {"name": "weekly-note", "sha256": row["sha256"], "confirm": True, "id": replay_listing["id"]}
        assert (await owner.post(_DRAFT + "publish-skill", headers=replay_pair, json=replay)).status_code == 409
        with intranet.app.state.ledger.readonly() as db:
            saved = db.get(S.Setting, ("capability", "skill:weekly-note")).value
            assert saved["source"] == "intranet-http" and saved["version"] == 1
            assert saved["enabled"] is False and saved["auto_attach"] is False
            assert saved["access_tier"] == "readonly"
            assert db.get(S.Setting, ("capability", "mcp:docs")) is None
        blob = intranet.app.state.settings.artifacts_dir / f"{published['content_sha256']}.blob"
        assert blob.read_bytes() == content.encode()

        mcp_pair = _review()
        mcp_preview = await owner.post(_DRAFT + "preview", headers=mcp_pair,
                                       json={"kind": "mcp", "name": "docs", "spec": {"url": "https://docs.example.org/mcp"}})
        assert mcp_preview.status_code == 200
        mcp_ticket = {key: mcp_preview.json()[key] for key in ("id", "sha256")}
        assert (await owner.post(_DRAFT + "confirm", headers=mcp_pair, json=mcp_ticket)).status_code == 200
        mcp_list_pair = _review()
        mcp_listing = (await owner.post(_DRAFT + "list", headers=mcp_list_pair, json={})).json()
        mcp_row = next(item for item in mcp_listing["drafts"] if item["kind"] == "mcp" and item["name"] == "docs")
        assert (await owner.post(_DRAFT + "publish-skill", headers=mcp_list_pair, json={
            "name": "docs", "sha256": mcp_row["sha256"], "confirm": True, "id": mcp_listing["id"],
        })).status_code in (404, 409)
        with intranet.app.state.ledger.readonly() as db:
            assert db.get(S.Setting, ("capability", "mcp:docs")) is None

    alt = _edge(intranet.app, {"version": "test", "instance_id": "fa" * 16}, None, UDS, CLOUD_ROUTES)
    async with _direct_gateway_client(alt) as other:
        fresh_pair = _review()
        preview = await other.post(_DRAFT + "preview", headers=fresh_pair,
                                   json={"kind": "skill", "name": "alt-note",
                                         "spec": {"content": "另一实例的草稿。"}})
        assert preview.status_code == 200
        fresh_ticket = {key: preview.json()[key] for key in ("id", "sha256")}
    async with _direct_gateway_client(intranet) as owner:
        assert (await owner.post(_DRAFT + "confirm", headers=fresh_pair, json=fresh_ticket)).status_code == 409


def test_cloud_capability_routes_are_fixed_and_registered():
    assert CLOUD_ROUTES == (
        ("GET", "/api/v1/user/cloud/status"),
        ("POST", "/api/v1/user/cloud/verify"),
        ("GET", "/api/v1/user/cloud/capabilities"),
        ("POST", "/api/v1/user/cloud/capabilities/manage"),
        ("GET", "/api/v1/user/cloud/executor-status"),
        ("POST", "/api/v1/user/cloud/daily/send"),
        ("POST", "/api/v1/user/cloud/daily/stop"),
        ("POST", "/api/v1/user/cloud/daily/attachments"),
    )


async def test_cloud_capabilities_projection_is_whitelisted_and_owner_only(intranet):
    async with _direct_gateway_client(intranet) as owner:
        published, _ = await _publish_intranet_skill(owner, content="只读技能正文，不得在目录响应中出现。")
        assert published["source"] == "intranet-http"

    with intranet.app.state.ledger._tx() as db:
        rows = [
            ("skill", "legacy-skill", {
                "kind": "skill", "slug": "legacy-skill", "name": "token=do-not-show",
                "summary": "see https://hidden.example/private", "access_tier": "readonly",
                "enabled": True, "auto_attach": False, "source": "user", "sha256": "a" * 64,
            }),
            ("mcp", "legacy-mcp", {
                "kind": "mcp", "slug": "legacy-mcp", "name": "Legacy MCP", "summary": "legacy",
                "access_tier": "readonly", "enabled": False, "auto_attach": False, "source": "user",
                "mcp": {"legacy-mcp": {"type": "http", "url": "https://hidden.example/mcp",
                                       "headers": {"Authorization": "Bearer do-not-show"}}},
            }),
            ("tool", "legacy-tool", {
                "kind": "tool", "slug": "legacy-tool", "name": "Legacy Tool", "summary": "token=private-text",
                "access_tier": "worktree", "enabled": False, "auto_attach": False, "source": "user",
                "command": "/bin/sh", "args": ["-c", "secret-command"],
            }),
            ("plugin", "legacy-plugin", {
                "kind": "plugin", "slug": "legacy-plugin", "name": "Legacy Plugin", "source": "user",
            }),
        ]
        for kind, slug, value in rows:
            db.add(S.Setting(namespace=CAPABILITY_NS, key=capability_key(kind, slug),
                             value=value, updated_at=utcnow()))

    async with _direct_gateway_client(intranet) as owner:
        response = await owner.get(_CAPABILITIES)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        assert "set-cookie" not in response.headers
        data = response.json()
        assert set(data) == {"catalog", "workspace", "can_manage", "can_draft"}
        assert data["can_manage"] is True and data["can_draft"] is True
        by_key = {(item["kind"], item["slug"]): item for item in data["workspace"]}
        assert ("plugin", "legacy-plugin") not in by_key
        managed = by_key[("skill", "weekly-note")]
        assert managed["source"] == "intranet-http" and managed["version"] == "1"
        assert managed["enabled"] is False and managed["auto_attach"] is False
        assert managed["access_tier"] == "readonly" and managed["executable"] is False
        assert managed["allowed_actions"] == ["rename", "enable", "delete"]
        legacy_skill = by_key[("skill", "legacy-skill")]
        assert legacy_skill["name"] == "legacy-skill" and legacy_skill["summary"] == ""
        assert legacy_skill["source"] == "user" and legacy_skill["allowed_actions"] == []
        legacy_mcp = by_key[("mcp", "legacy-mcp")]
        assert legacy_mcp["executable"] is False and legacy_mcp["allowed_actions"] == []
        legacy_tool = by_key[("tool", "legacy-tool")]
        assert legacy_tool["executable"] is True and legacy_tool["allowed_actions"] == []
        allowed_keys = {"kind", "slug", "name", "summary", "status", "enabled", "auto_attach",
                        "installed", "access_tier", "source", "version", "allowed_actions", "executable"}
        for item in [*data["catalog"], *data["workspace"]]:
            assert set(item) <= allowed_keys
        assert data["catalog"] and all(
            item["kind"] == "skill" and item["source"] == "builtin" and item["allowed_actions"] == []
            and "installed" in item for item in data["catalog"])
        assert all(not ({"content", "mcp", "command", "args", "url", "env", "headers", "sha256"} & set(item))
                   for item in data["workspace"])
        for secret in ("do-not-show", "hidden.example", "Authorization", "Bearer", "/bin/sh",
                       "secret-command", "private-text", "只读技能正文"):
            assert secret not in response.text

    for denied_uid in (None, UID + 1, os.geteuid()):
        async with _direct_gateway_client(intranet, uid=denied_uid) as denied:
            assert (await denied.get(_CAPABILITIES)).status_code == 403
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=intranet.app), base_url=ORIGIN,
                                 trust_env=False) as direct:
        for headers in ({}, {"X-Pivot-Owner": "true", "Remote-User": "owner"}):
            assert (await direct.get(_CAPABILITIES[7:], headers=headers)).status_code == 403
    async with _direct_gateway_client(intranet) as owner:
        for headers in ({"Origin": "http://other.test"}, {"Host": "other.pivot.test"},
                        {"X-Forwarded-Host": "other.pivot.test"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Cookie": "legacy=1"}, {"Authorization": "Bearer ignored"},
                        {"Forwarded": "host=private.pivot.test"}):
            assert (await owner.get(_CAPABILITIES, headers=headers)).status_code == 403
        assert (await owner.get(_CAPABILITIES + "?x=1")).status_code == 400
        for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            assert (await owner.request(method, _CAPABILITIES, headers={"Origin": ORIGIN})).status_code in (403, 404, 405)
        assert (await owner.get(_CAPABILITIES + "/")).status_code == 404
        assert (await owner.get(API + "/cloud/%63apabilities")).status_code == 403


async def test_ordinary_cloud_capabilities_are_read_only_and_owner_scoped(intranet):
    async with _direct_gateway_client(intranet) as owner:
        await _publish_intranet_skill(owner, content="普通云端不应看到这段正文。")
    settings = replace(intranet.app.state.settings, cloud_origin=_CLOUD_ORIGIN, intranet_ingress_uid=None)
    app = create_app(settings)
    cfg = _cloud_config()
    register_cloud_business(app, settings=settings, state=settings.root_dir, config=cfg, catalog=app.state.model_catalog)
    gateway = _edge(app, cfg, _cloud_derive, UDS, CLOUD_ROUTES)
    try:
        async with _direct_gateway_client(gateway, uid=None, origin=_CLOUD_ORIGIN) as browser:
            assert (await browser.get(_CAPABILITIES)).status_code == 401
            assert (await browser.get(_CAPABILITIES, headers={"Origin": "https://attacker.test"})).status_code == 403
            login = await browser.post("/login", data={"password": _CLOUD_PASSWORD},
                                       headers={"Origin": _CLOUD_ORIGIN})
            assert login.status_code == 303 and login.headers["location"] == "/pivot2/"
            reply = await browser.get(_CAPABILITIES)
            assert reply.status_code == 200
            assert reply.headers["cache-control"] == "private, no-store"
            assert "普通云端不应看到这段正文" not in reply.text
            data = reply.json()
            assert data["can_manage"] is False and data["can_draft"] is False
            skill = next(item for item in data["workspace"] if item["slug"] == "weekly-note")
            assert skill["source"] == "intranet-http" and skill["allowed_actions"] == []
            assert (await browser.get(_CAPABILITIES, headers={"Origin": "https://attacker.test"})).status_code == 403
            assert (await browser.get(_CAPABILITIES + "?x=1")).status_code == 400
            manage_headers = {"Origin": _CLOUD_ORIGIN, "X-Pivot-Intent": "cloud",
                              "X-Command-Id": str(uuid4())}
            body = {"action": "enable", "kind": "skill", "slug": "weekly-note", "version": "1"}
            assert (await browser.post(_MANAGE, headers=manage_headers, json=body)).status_code == 403
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=_CLOUD_ORIGIN,
                                     trust_env=False) as direct:
            assert (await direct.get(_CAPABILITIES[7:])).status_code == 403
            assert (await direct.post(_MANAGE[7:], headers=_review(), json={})).status_code == 403
    finally:
        app.state.ledger.dispose()
    with intranet.app.state.ledger.readonly() as db:
        record = db.get(S.Setting, ("capability", "skill:weekly-note")).value
        assert record["version"] == 1 and record["enabled"] is False


async def test_cloud_manage_request_boundary_and_fail_closed_errors(intranet):
    async with _direct_gateway_client(intranet) as owner:
        await _publish_intranet_skill(owner)
        body = {"action": "enable", "kind": "skill", "slug": "weekly-note", "version": "1"}
        for denied_uid in (None, UID + 1, os.geteuid()):
            async with _direct_gateway_client(intranet, uid=denied_uid) as denied:
                assert (await denied.post(_MANAGE, headers=_review(), json=body)).status_code == 403
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=intranet.app), base_url=ORIGIN,
                                     trust_env=False) as direct:
            assert (await direct.post(_MANAGE[7:], headers=_review(), json=body)).status_code == 403
        valid = _review()
        for delta in ({"Origin": "http://other.test"}, {"Host": "other.pivot.test"},
                      {"X-Forwarded-Host": "other.pivot.test"}, {"Sec-Fetch-Site": "cross-site"},
                      {"Cookie": "legacy=1"}, {"Authorization": "Bearer ignored"}):
            assert (await owner.post(_MANAGE, headers={**valid, **delta}, json=body)).status_code == 403
        for headers in (
            {"Origin": ORIGIN, "X-Command-Id": str(uuid4())},
            {"Origin": ORIGIN, "X-Pivot-Intent": "wrong", "X-Command-Id": str(uuid4())},
            {"Origin": ORIGIN, "X-Pivot-Intent": "cloud", "X-Command-Id": "bad"},
            {"Origin": ORIGIN, "X-Pivot-Intent": "cloud"},
        ):
            assert (await owner.post(_MANAGE, headers=headers, json=body)).status_code in (400, 403)
        duplicate_intent = httpx.Headers([
            ("Origin", ORIGIN), ("X-Pivot-Intent", "cloud"), ("X-Pivot-Intent", "cloud"),
            ("X-Command-Id", str(uuid4())), ("Content-Type", "application/json"),
        ])
        assert (await owner.post(_MANAGE, headers=duplicate_intent, content=json_body(body))).status_code == 403
        duplicate_command = httpx.Headers([
            ("Origin", ORIGIN), ("X-Pivot-Intent", "cloud"), ("X-Command-Id", str(uuid4())),
            ("X-Command-Id", str(uuid4())), ("Content-Type", "application/json"),
        ])
        assert (await owner.post(_MANAGE, headers=duplicate_command, content=json_body(body))).status_code == 400
        assert (await owner.post(_MANAGE + "?x=1", headers=valid, json=body)).status_code == 400
        assert (await owner.post(_MANAGE + "/", headers=valid, json=body)).status_code == 404
        for content_type in ("text/plain", None):
            headers = {**valid}
            if content_type is None:
                headers["Content-Type"] = ""
            else:
                headers["Content-Type"] = content_type
            assert (await owner.post(_MANAGE, headers=headers, content=json_body(body))).status_code in (403, 415)
        at_limit = {**body, "pad": "x" * 17000}
        too_large = await owner.post(_MANAGE, headers=valid, content=json_body(at_limit))
        assert too_large.status_code == 413 and "x" * 100 not in too_large.text
        far_too_large = json_body({**body, "pad": "y" * 70000})
        assert (await owner.post(_MANAGE, headers=valid, content=far_too_large)).status_code == 403
        raw_cases = [
            b'{"action":"enable","action":"disable","kind":"skill","slug":"weekly-note","version":"1"}',
            b'[]',
            b'{"action":"enable","kind":"skill","slug":"weekly-note","version":"1","x":NaN}',
            json_body({**body, "auto_attach": True}),
            json_body({**body, "confirm": True}),
        ]
        for raw in raw_cases:
            response = await owner.post(_MANAGE, headers=valid, content=raw)
            assert response.status_code == 422
        for bad_name in ("token=do-not-echo", "Authorization: Bearer do-not-echo", "<script>alert(1)</script>",
                         "https://hidden.example/a", "bad\nname", "   "):
            rename = {"action": "rename", "kind": "skill", "slug": "weekly-note", "version": "1",
                      "name": bad_name}
            response = await owner.post(_MANAGE, headers=_review(), json=rename)
            assert response.status_code == 422
            for leaked in ("do-not-echo", "hidden.example", "alert(1)", "Authorization", "Bearer"):
                assert leaked not in response.text
        for invalid in (
            {"action": "install", "kind": "skill", "slug": "weekly-note", "version": "1"},
            {"action": "enable", "kind": "skill", "slug": "weekly-note", "version": "0"},
            {"action": "enable", "kind": "skill", "slug": "weekly-note", "version": 1},
            {"action": "delete", "kind": "skill", "slug": "weekly-note", "version": "1"},
            {"action": "delete", "kind": "skill", "slug": "weekly-note", "version": "1", "confirm": False},
        ):
            assert (await owner.post(_MANAGE, headers=_review(), json=invalid)).status_code == 422
        for invalid_kind in ("mcp", "tool", "plugin"):
            invalid = {"action": "enable", "kind": invalid_kind, "slug": "weekly-note", "version": "1"}
            assert (await owner.post(_MANAGE, headers=_review(), json=invalid)).status_code == 403
        with intranet.app.state.ledger.readonly() as db:
            record = db.get(S.Setting, ("capability", "skill:weekly-note")).value
            assert record["version"] == 1 and record["enabled"] is False and record["auto_attach"] is False
            assert record["name"] == "weekly-note" and record["source"] == "intranet-http"


def json_body(value):
    return json.dumps(value, ensure_ascii=False).encode()


async def test_cloud_manage_only_allows_eligible_intranet_skills(intranet):
    with intranet.app.state.ledger._tx() as db:
        values = [
            ("skill", "local-skill", {
                "kind": "skill", "slug": "local-skill", "name": "本地", "summary": "",
                "access_tier": "readonly", "enabled": False, "auto_attach": False,
                "source": "user", "version": 1, "sha256": "b" * 64,
            }),
            ("skill", "intranet-auto", {
                "kind": "skill", "slug": "intranet-auto", "name": "自动", "summary": "",
                "access_tier": "readonly", "enabled": False, "auto_attach": True,
                "source": "intranet-http", "version": 1, "sha256": "c" * 64,
            }),
            ("skill", "intranet-write", {
                "kind": "skill", "slug": "intranet-write", "name": "写入", "summary": "",
                "access_tier": "worktree", "enabled": False, "auto_attach": False,
                "source": "intranet-http", "version": 1, "sha256": "d" * 64,
            }),
            ("mcp", "legacy-mcp", {
                "kind": "mcp", "slug": "legacy-mcp", "name": "MCP", "source": "intranet-http",
                "enabled": False, "auto_attach": False, "access_tier": "readonly", "version": 1,
            }),
            ("tool", "legacy-tool", {
                "kind": "tool", "slug": "legacy-tool", "name": "Tool", "source": "intranet-http",
                "enabled": False, "auto_attach": False, "access_tier": "readonly", "version": 1,
            }),
            ("plugin", "legacy-plugin", {
                "kind": "plugin", "slug": "legacy-plugin", "name": "Plugin", "source": "intranet-http",
                "enabled": False, "auto_attach": False, "access_tier": "readonly", "version": 1,
            }),
        ]
        for kind, slug, value in values:
            db.add(S.Setting(namespace=CAPABILITY_NS, key=capability_key(kind, slug),
                             value=value, updated_at=utcnow()))
    async with _direct_gateway_client(intranet) as owner:
        for kind, slug, status in (
            ("skill", "local-skill", 403), ("skill", "intranet-auto", 403),
            ("skill", "intranet-write", 403), ("mcp", "legacy-mcp", 403),
            ("tool", "legacy-tool", 403), ("plugin", "legacy-plugin", 403),
            ("skill", "missing-skill", 404),
        ):
            body = {"action": "enable", "kind": kind, "slug": slug, "version": "1"}
            assert (await owner.post(_MANAGE, headers=_review(), json=body)).status_code == status
    with intranet.app.state.ledger.readonly() as db:
        for kind, slug in (("skill", "local-skill"), ("skill", "intranet-auto"), ("skill", "intranet-write")):
            record = db.get(S.Setting, (CAPABILITY_NS, capability_key(kind, slug))).value
            assert record["version"] == 1 and record["enabled"] is False


async def test_cloud_manage_rename_toggle_delete_version_and_idempotency(intranet):
    content = "按日期整理已提供的事实。"
    content_sha = hashlib.sha256(content.encode()).hexdigest()
    async with _direct_gateway_client(intranet) as owner:
        published, _ = await _publish_intranet_skill(owner, content=content)
        assert published["content_sha256"] == content_sha
        command = str(uuid4())
        rename_body = {"action": "rename", "kind": "skill", "slug": "weekly-note", "version": "1",
                       "name": "每周笔记"}
        renamed = await owner.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=rename_body)
        assert renamed.status_code == 200
        receipt = renamed.json()
        assert receipt["state"] == "managed" and receipt["version"] == "2"
        capability = receipt["capability"]
        assert capability["name"] == "每周笔记" and capability["version"] == "2"
        assert capability["enabled"] is False and capability["auto_attach"] is False
        assert capability["source"] == "intranet-http" and capability["access_tier"] == "readonly"
        assert capability["allowed_actions"] == ["rename", "enable", "delete"]
        replay = await owner.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=rename_body)
        assert replay.status_code == 200 and replay.json() == receipt
        with intranet.app.state.ledger.readonly() as db:
            assert db.get(S.Setting, ("capability", "skill:weekly-note")).value["version"] == 2
        different = {**rename_body, "name": "另一个名称"}
        conflict = await owner.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=different)
        assert conflict.status_code == 409 and "另一个名称" not in conflict.text
        stale = await owner.post(_MANAGE, headers=_review(),
                                 json={**rename_body, "version": "1", "name": "旧版本"})
        assert stale.status_code == 409 and "旧版本" not in stale.text
        enable_body = {"action": "enable", "kind": "skill", "slug": "weekly-note", "version": "2"}
        enabled = await owner.post(_MANAGE, headers=_review(), json=enable_body)
        assert enabled.status_code == 200
        enabled_capability = enabled.json()["capability"]
        assert enabled.json()["version"] == "3" and enabled_capability["enabled"] is True
        assert enabled_capability["auto_attach"] is False and "disable" in enabled_capability["allowed_actions"]
        disable_body = {"action": "disable", "kind": "skill", "slug": "weekly-note", "version": "3"}
        concurrently = await asyncio.gather(
            owner.post(_MANAGE, headers=_review(), json=disable_body),
            owner.post(_MANAGE, headers=_review(),
                       json={"action": "rename", "kind": "skill", "slug": "weekly-note", "version": "3",
                             "name": "并发名称"}),
        )
        assert sorted(response.status_code for response in concurrently) == [200, 409]
        with intranet.app.state.ledger.readonly() as db:
            record = db.get(S.Setting, ("capability", "skill:weekly-note")).value
            assert record["version"] == 4 and record["auto_attach"] is False
            assert record["source"] == "intranet-http" and record["access_tier"] == "readonly"
        delete_body = {"action": "delete", "kind": "skill", "slug": "weekly-note", "version": "4", "confirm": True}
        delete_headers = {**_review(), "X-Command-Id": str(uuid4())}
        deleted = await owner.post(_MANAGE, headers=delete_headers, json=delete_body)
        assert deleted.status_code == 200
        assert deleted.json() == {"state": "deleted", "kind": "skill", "slug": "weekly-note",
                                  "version": "5", "capability": None}
        with intranet.app.state.ledger.readonly() as db:
            assert db.get(S.Setting, ("capability", "skill:weekly-note")) is None
        blob = intranet.app.state.settings.artifacts_dir / f"{content_sha}.blob"
        assert blob.read_text() == content
        delete_replay = await owner.post(_MANAGE, headers=delete_headers, json=delete_body)
        assert delete_replay.status_code == 200 and delete_replay.json() == deleted.json()
        assert (await owner.post(_MANAGE, headers=delete_headers,
                                 json={**delete_body, "version": "3"})).status_code == 409
        snapshot = (await owner.get(_CAPABILITIES)).json()
        assert all(item["slug"] != "weekly-note" for item in snapshot["workspace"])


async def test_cloud_manage_persists_across_restart_and_is_instance_scoped(intranet):
    rename_body = {"action": "rename", "kind": "skill", "slug": "weekly-note", "version": "1",
                   "name": "重启后仍在"}
    command = str(uuid4())
    async with _direct_gateway_client(intranet) as owner:
        await _publish_intranet_skill(owner)
        first = await owner.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=rename_body)
        assert first.status_code == 200 and first.json()["version"] == "2"
        pair = _review()
        preview = await owner.post(_DRAFT + "preview", headers=pair,
                                   json={"kind": "skill", "name": "restart-ticket",
                                         "spec": {"content": "重启前生成的确认票。"}})
        assert preview.status_code == 200
        old_ticket = {key: preview.json()[key] for key in ("id", "sha256")}
    restart_app = create_app(intranet.app.state.settings)
    restart_cfg = {"version": "1.0.0-synthetic", "instance_id": "83" * 16}
    register_cloud_business(restart_app, settings=intranet.app.state.settings,
                            state=intranet.app.state.settings.root_dir, config=restart_cfg,
                            catalog=restart_app.state.model_catalog)
    restart_gateway = _edge(restart_app, restart_cfg, None, UDS, CLOUD_ROUTES)
    try:
        async with _direct_gateway_client(restart_gateway) as fresh:
            replay = await fresh.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=rename_body)
            assert replay.status_code == 200 and replay.json() == first.json()
            with restart_app.state.ledger.readonly() as db:
                record = db.get(S.Setting, ("capability", "skill:weekly-note")).value
                assert record["version"] == 2 and record["name"] == "重启后仍在"
            snapshot = (await fresh.get(_CAPABILITIES)).json()
            assert any(item["slug"] == "weekly-note" and item["name"] == "重启后仍在"
                       and item["version"] == "2" for item in snapshot["workspace"])
            assert (await fresh.post(_DRAFT + "confirm", headers=pair, json=old_ticket)).status_code == 409
            pair2 = _review()
            preview2 = await fresh.post(_DRAFT + "preview", headers=pair2,
                                        json={"kind": "skill", "name": "second-note",
                                              "spec": {"content": "重启后继续。"}})
            assert preview2.status_code == 200
            ticket2 = {key: preview2.json()[key] for key in ("id", "sha256")}
            assert (await fresh.post(_DRAFT + "confirm", headers=pair2, json=ticket2)).status_code == 200
    finally:
        restart_app.state.ledger.dispose()
    other_app = create_app(intranet.app.state.settings)
    other_cfg = {"version": "1.0.0-synthetic", "instance_id": "fa" * 16}
    register_cloud_business(other_app, settings=intranet.app.state.settings,
                            state=intranet.app.state.settings.root_dir, config=other_cfg,
                            catalog=other_app.state.model_catalog)
    other_gateway = _edge(other_app, other_cfg, None, UDS, CLOUD_ROUTES)
    try:
        async with _direct_gateway_client(other_gateway) as other:
            old = await other.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=rename_body)
            assert old.status_code == 409
            current = {**rename_body, "version": "2", "name": "另一实例改名"}
            applied = await other.post(_MANAGE, headers={**_review(), "X-Command-Id": command}, json=current)
            assert applied.status_code == 200 and applied.json()["version"] == "3"
            assert applied.json() != first.json()
    finally:
        other_app.state.ledger.dispose()
