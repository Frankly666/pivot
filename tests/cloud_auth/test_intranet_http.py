"""A's app policy with a simulated accepted socket, actual PG and a synthetic Magpie HTTP server."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import socket
import struct
import sys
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
        assert (level, opt, limit) == (socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        if self.failure:
            raise self.failure
        return struct.pack("3i", 31, self.uid, 31)


def client(edge, sock=None, *, origin=ORIGIN, **headers):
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
    settings = AppSettings(root_dir=tmp_path, database_url=database, admin_token="synthetic-admin",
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
        yield Gateway(app, cfg, no_password, UDS, CLOUD_ROUTES)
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


async def test_authorized_http_owner_has_no_cookies_owner_routes_stay_closed(intranet):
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
                          ("GET", "/magpie/"), ("GET", API + "/workbench"),
                          ("POST", API + "/gates/t/resolve"), ("GET", "/api/v1/admin/workers"),
                          ("POST", "/api/v1/worker/claim"), ("GET", API + "/executor-local-setup"),
                          ("GET", API + "/channels/foo/bar"), ("GET", API + "/tasks/t/terminals")):
            assert (await owner.request(method, p, headers={"Origin": ORIGIN}, json={})).status_code == 404
        for header in ({"Cookie": "legacy=1"}, {"Authorization": "Bearer ignored"},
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
    enabled = Gateway(intranet.app, {
        "version": "test", "instance_id": "fa" * 16, "native_magpie_path": "/magpie/",
    }, None, UDS, CLOUD_ROUTES)
    assert '<meta name="pivot-native-magpie" content="/magpie/">' in enabled.page
    assert "frame-src 'self'" in enabled.policy
    assert "frame-ancestors 'none'" in enabled.policy
    for bad in ("/other/", "", None, 1):
        with pytest.raises(ValueError):
            Gateway(intranet.app, {
                "version": "test", "instance_id": "fa" * 16, "native_magpie_path": bad,
            }, None, UDS, CLOUD_ROUTES)


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux SO_PEERCRED transport")
async def test_native_magpie_http_headers_keep_frame_ancestors_closed(intranet):
    enabled = Gateway(intranet.app, {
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
    return {"Origin": ORIGIN, "X-Pivot-Intent": "cloud", "X-Command-Id": str(uuid4())}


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
        assert (await owner.post(endpoint, headers=headers, json=publish)).json()["state"] == "workspace"
        assert (await owner.post(endpoint, headers=headers, json=publish)).status_code == 409
        with intranet.app.state.ledger.readonly() as db:
            saved = db.get(S.Setting, ("capability", "skill:weekly-note")).value
            assert not saved["enabled"] and not saved["auto_attach"] and saved["access_tier"] == "readonly"
            assert db.get(S.Setting, ("capability", "mcp:docs")) is None


async def test_intranet_drafts_expires_and_does_not_leak_to_another_instance(intranet, monkeypatch):
    from pivot_app.api import conversation_drafts as drafts

    alt = Gateway(intranet.app, {"version": "test", "instance_id": "fa" * 16}, None, UDS, CLOUD_ROUTES)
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


async def test_real_linux_unix_socket_rejects_unapproved_service_peer(intranet, tmp_path):
    # This checks actual SO_PEERCRED, not a second identity or a company login.
    path = str(tmp_path / "owner.sock")
    settings = intranet.app.state.settings
    assert os.geteuid() != settings.intranet_ingress_uid
    edge = Gateway(intranet.app, {"version": "test", "instance_id": "fa" * 16}, None, path, CLOUD_ROUTES)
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
