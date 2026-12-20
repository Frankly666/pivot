"""Cloud policy, exercised against the real owner API and temporary PostgreSQL, not a provider."""
import asyncio
import base64
import hashlib
import re
import shutil
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import Request

from pivot_app.feedback.contracts import LIMIT as FEEDBACK_LIMIT
from pivot_app.main import AppSettings, create_app
from pivot_cloud.auth import COOKIE, authority, require_cloud_owner
from pivot_cloud.gateway import Gateway, _allow_write
from pivot_cloud.routes import browser_route, cloud_routes, worker_route
from pivot_ledger.schedules import ScheduleStore
from tests.test_schedules_clock import rule

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://ui.pivot.test"
API = "/pivot2/api/v1/user"
PROBE = "/api/v1/user/cloud/status"
UDS = "/run/synthetic-only/owner.sock"
PASSWORD = "synthetic-test-only"
DEVICE = {"origin": ORIGIN}
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


def derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000).hex()


def owner_config():
    salt = bytes.fromhex("3f" * 16)
    return {"salt": salt.hex(), "hash": derive(PASSWORD, salt), "version": "1.0.0-test",
            "instance_id": "7b" * 16}


def make_gateway(database, tmp_path, origin=ORIGIN, web_dist=None):
    shutil.copytree(ROOT / "plugins", tmp_path / "plugins")
    dist = tmp_path / "frontend/dist"
    if web_dist:
        shutil.copytree(web_dist, dist)
    else:
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<html><head><script>window.pivot=1;</script></head></html>")
        (dist / "assets/main.js").write_text("void 0")
    settings = AppSettings(root_dir=tmp_path, port=19321, database_url=database, admin_token="fake",
                           model_gateway_url="http://127.0.0.1:1", model_api_key="fake",
                           router_model="", use_fake_router=False, coding_projects={},
                           terminal_cookie="a" * 45, cloud_origin=origin)
    app = create_app(settings)

    @app.post(PROBE)
    def probe(request: Request):
        device = require_cloud_owner(request, settings)
        return {"active": device.active, "cookies": request.cookies}

    return Gateway(app, owner_config(), derive, UDS, (("POST", PROBE),))


@pytest.fixture
def cloud(database, tmp_path):
    gate = make_gateway(database, tmp_path)
    yield gate
    gate.app.state.ledger.dispose()


def client(gate, origin=ORIGIN, *, worker=False):
    async def wrapped(scope, receive, send):
        server = ("127.0.0.1", gate.settings.port) if worker else (UDS, None)
        await gate(dict(scope, server=server, scheme="http"), receive, send)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped), base_url=origin)


async def login(browser):
    result = await browser.post("/login", data={"password": PASSWORD}, headers=DEVICE)
    assert result.status_code == 303 and result.headers["location"] == "/pivot2/"
    for prop in ("Secure", "HttpOnly", "SameSite=strict", "Path=/", "Max-Age=43200"):
        assert prop in result.headers["set-cookie"]
    return browser.cookies.get(COOKIE)


@pytest.mark.parametrize("origin", [
    "http://cloud.pivot.test", "https://127.0.0.1", "https://localhost", "https://user@host.test",
    "https://ui.test/path", "https://ui.test/", "https://ui.test#fragment", "https://ui.test?",
    "https://ui.test:443", "https://x..test", "https://UI.test", "https://x.test:0", "https://x.test\n",
])
def test_fixed_origin(origin):
    with pytest.raises(ValueError):
        authority(origin)
    assert authority("https://ui.test:10443") == "ui.test:10443"


@pytest.mark.parametrize("method,route", [
    ("POST", "/api/v1/worker/enroll"), ("POST", "/api/v1/worker/terminals/sync"),
    ("GET", "/api/v1/user/snapshot"), ("POST", "/api/v1/admin/join-codes"),
    ("GET", "/api/v1/worker/claim"), ("POST", "/api/v1/user/cloud/status"),
])
def test_worker_route_is_an_independent_subset(method, route):
    assert not worker_route(method, route)
    assert worker_route("POST", "/api/v1/worker/claim")


def test_feedback_routes_are_exact_owner_browser_subset():
    item = str(uuid4())
    prefix = "/api/v1/user/feedback"
    routes = [("GET", prefix), ("POST", prefix)] + [
        ("GET", f"{prefix}/{item}/images/{index}") for index in range(6)
    ]
    for method, path in routes:
        assert browser_route(method, path) and not worker_route(method, path)
    for method, path in (("GET", prefix + "/"), ("POST", prefix + "/"), ("GET", f"{prefix}/{item}"),
                         ("PUT", prefix), ("DELETE", prefix), ("POST", f"{prefix}/{item}/images/0"),
                         ("GET", f"{prefix}/{item}/images/6"), ("GET", f"{prefix}/{item}/images/-1"),
                         ("GET", f"{prefix}/{item}/images/00"), ("GET", f"{prefix}/{item}/images/0/extra")):
        assert not browser_route(method, path)


def test_production_ui_routes_are_explicitly_whitelisted():
    allowed = {
        ("GET", "/api/v1/user/navigation"),
        ("GET", "/api/v1/user/schedules"),
        ("GET", "/api/v1/user/capabilities"),
        ("GET", "/api/v1/user/daily"),
        ("GET", "/api/v1/user/workbench"),
        ("GET", "/api/v1/user/tasks/tsk_live/walkers"),
        ("POST", "/api/v1/user/capabilities/drafts"),
        ("POST", "/api/v1/user/capabilities/drafts/preview"),
        ("PUT", "/api/v1/user/capabilities/skill/weekly-note"),
        ("PATCH", "/api/v1/user/capabilities/skill/weekly-note"),
        ("DELETE", "/api/v1/user/capabilities/skill/weekly-note"),
    }
    for method, path in allowed:
        assert browser_route(method, path), (method, path)
    for method, path in (
        ("GET", "/api/v1/user/tasks/tsk_live/walkers/extra"),
        ("POST", "/api/v1/user/capabilities/skill/weekly-note"),
        ("GET", "/api/v1/user/capabilities/skill/weekly-note"),
        ("GET", "/api/v1/user/workbench/extra"),
    ):
        assert not browser_route(method, path), (method, path)


def write_request(path, length, *, content_type="application/json", transfer_encoding=None, headers=()):
    raw = [(b"host", b"ui.pivot.test")]
    if content_type is not None:
        raw.append((b"content-type", content_type.encode()))
    if length is not None:
        raw.append((b"content-length", str(length).encode()))
    if transfer_encoding is not None:
        raw.append((b"transfer-encoding", transfer_encoding.encode()))
    raw.extend((key.encode(), value.encode()) for key, value in headers)
    return Request({
        "type": "http", "method": "POST", "scheme": "https", "path": path,
        "raw_path": path.encode(), "query_string": b"", "server": ("ui.pivot.test", 443),
        "headers": raw,
    })


def test_write_body_limits_are_route_specific():
    limit = FEEDBACK_LIMIT * 4 // 3 + 65536
    feedback = "/pivot2/api/v1/user/feedback"
    messages = API + "/messages"
    assert _allow_write(write_request(feedback, limit), False)
    assert not _allow_write(write_request(feedback, limit + 1), False)
    assert _allow_write(write_request(feedback, 1 << 20 + 1), False)
    assert not _allow_write(write_request(feedback + "/", limit), False)
    assert not _allow_write(write_request(feedback, limit, content_type="text/plain"), False)
    assert not _allow_write(write_request(feedback, limit, transfer_encoding="chunked"), False)
    assert not _allow_write(write_request(feedback, None), False)
    assert _allow_write(write_request(messages, 1 << 20), False)
    assert not _allow_write(write_request(messages, (1 << 20) + 1), False)
    business = "/pivot2" + PROBE
    intent = [("x-pivot-intent", "cloud")]
    assert _allow_write(write_request(business, 65536, headers=intent), True)
    assert not _allow_write(write_request(business, 65536), True)
    assert not _allow_write(write_request(business, 65537, headers=intent), True)


def large_json(size):
    prefix, suffix = b'{"command":"not-a-uuid","padding":"', b'"}'
    return prefix + b"x" * (size - len(prefix) - len(suffix)) + suffix


async def test_feedback_gateway_accepts_backend_limit_and_rejects_above(cloud):
    limit = FEEDBACK_LIMIT * 4 // 3 + 65536
    body = large_json(limit)
    async with client(cloud) as ui:
        ui.timeout = httpx.Timeout(30)
        await login(ui)
        headers = {**DEVICE, "content-type": "application/json",
                   "x-feedback-device": str(uuid4())}
        at_limit = await ui.post(API + "/feedback", headers=headers, content=body)
        assert at_limit.status_code == 422
        above = await ui.post(API + "/feedback", headers=headers, content=body + b" ")
        assert above.status_code == 403
        other = await ui.post(API + "/messages", headers={**DEVICE, "content-type": "application/json"},
                              content=large_json((1 << 20) + 1))
        assert other.status_code == 403


def test_unreviewed_business_registration_rejected():
    for value in ("/api/v1/user/cloud/{path}", "/api/v1/admin", "/api/v1/user/workbench", "/magpie/"):
        with pytest.raises(ValueError):
            cloud_routes((("POST", value),))


def test_ordinary_cloud_has_no_native_magpie_marker_or_frame_permission(cloud):
    assert "pivot-native-magpie" not in cloud.page
    assert "frame-src 'none'" in cloud.policy
    assert "frame-ancestors 'none'" in cloud.policy
    with pytest.raises(ValueError):
        Gateway(cloud.app, {
            **owner_config(), "native_magpie_path": "/magpie/",
        }, derive, UDS, ())


async def test_layered_auth_and_tls_policy(cloud):
    async with client(cloud) as ui:
        health = await ui.get("/api/health")
        assert health.json() == {"ok": True, "contract": "pivot2-cloud-v1",
                                 "version": "1.0.0-test", "instance": "7b" * 16}
        assert (await ui.get("/pivot2/")).headers["location"] == "/login"
        assert (await ui.get(API + "/snapshot")).status_code == 401
        assert (await ui.get("/pivot2/assets/main.js")).status_code == 401
        for headers in ({"origin": "https://attacker.test"}, {"sec-fetch-site": "cross-site"}, {},
                        {"host": "fake.test"}, {"forwarded": "for=example"}, {"x-forwarded-host": "ui.pivot.test"}):
            assert (await ui.post("/login", data={"password": PASSWORD}, headers=headers)).status_code == 403
        for bad in ("x-forwarded-host", "x-forwarded-proto", "x-forwarded-for", "forwarded", "x-real-ip"):
            assert (await ui.get("/login", headers={bad: "bad"})).status_code == 403
        assert not ui.cookies
        external = {"sec-fetch-mode":"navigate", "sec-fetch-dest":"document", "sec-fetch-site":"cross-site"}
        assert (await ui.get("/pivot2/", headers=external)).status_code == 303
        await login(ui)
        assert (await ui.get(API + "/messages", headers=external)).status_code == 403
        page = await ui.get("/pivot2/")
        assert 'name="pivot-cloud" content="1"' in page.text
        assert "no-store" in page.headers["cache-control"]
        assert "'sha256-" in page.headers["content-security-policy"]
        assert "script-src 'unsafe-inline'" not in page.headers["content-security-policy"]
        assert (await ui.get("/pivot2/assets/main.js")).text == "void 0"
        assert (await ui.get("/pivot2/assets/main.js.map")).status_code == 404
        assert (await ui.get(API + "/snapshot")).status_code == 200
        feedback = {**DEVICE, "X-Feedback-Device": str(uuid4())}
        assert (await ui.get(API + "/feedback")).status_code == 403
        assert (await ui.get(API + "/feedback/", headers=feedback)).status_code == 404
        submitted = await ui.post(API + "/feedback", headers=feedback, json={
            "command": str(uuid4()), "description": "云端反馈", "images": [PNG],
        })
        assert submitted.status_code == 200
        feedback_id = submitted.json()["id"]
        history = await ui.get(API + "/feedback", headers=feedback)
        assert history.status_code == 200 and history.json()[0]["id"] == feedback_id
        image = await ui.get(API + f"/feedback/{feedback_id}/images/0", headers=feedback)
        assert image.status_code == 200 and image.content == base64.b64decode(PNG)
        other = {**DEVICE, "X-Feedback-Device": str(uuid4())}
        assert (await ui.get(API + "/feedback", headers=other)).json() == []
        assert (await ui.get(API + f"/feedback/{feedback_id}/images/0", headers=other)).status_code == 404
        assert (await ui.get(API + f"/feedback/{feedback_id}/images/6", headers=feedback)).status_code == 404
        for path in ("/api/v1/user/snapshot", "/api/v1/admin/channels", "/api/v1/worker/claim", "/magpie/",
                     API + "/channels/anything/page", API + "/executor-local-setup",
                     API + "/gates/check/resolve", API + "/tasks/t/actions/retry",
                     API + "/worker-package", API + "/terminals/t",
                     API + "/join-codes", API + "/worker-bootstrap.sh", API + "/cloud/not-reviewed",
                     API + "/release-status", API + "/capability-drafts/preview",
                     API + "/capability-drafts/confirm", API + "/capability-drafts/list",
                     API + "/capability-drafts/publish-skill",
                     "/pivot2/api/v1/admin/channels", "/pivot2/api/v1/worker/claim", "/docs", "/openapi.json"):
            for method in ("GET", "POST"):
                assert (await ui.request(method, path, headers=DEVICE, json={})).status_code == 404
        assert (await ui.get(API + "/workbench", headers=DEVICE)).status_code in {200, 403}
        assert (await ui.get(API + "/tasks/t/walkers", headers=DEVICE)).status_code == 404
        for path in ("/messages?channel=probe", "/snapshot?peer_id=not-owner", "/tasks?channel=web&channel=im"):
            assert (await ui.get(API + path)).status_code == 403
        data = {"client_message_id": "cross-channel", "text": "ignored", "channel": "probe", "peer_id": "other"}
        assert (await ui.post(API + "/messages", json=data, headers=DEVICE)).status_code == 403
        for method, path, data in [
            ("POST", "/messages", {"client_message_id":"not-a-task", "text":"ignored", "task_ref":"tsk_X"}),
            ("PUT", "/settings", {"model": "other/model"}),
            ("PUT", "/preferences", {"model.main": "other/model", "model.worker": "other/model"}),
            ("POST", "/messages", {"client_message_id":"invalid-model","text":"ignored",
                                  "worker_model":"workbuddy/hy4std"}),
        ]:
            assert (await ui.request(method, API + path, headers=DEVICE, json=data)).status_code == 403
        assert (await ui.get(API + "/messages")).json() == []
        for suffix in ("", "/attachments", "/stop"):
            assert (await ui.post(API + "/daily/" + str(uuid4()) + suffix, headers=DEVICE, json={})).status_code == 404
        for header in ({}, {"origin": "null"}, {"origin": ORIGIN, "sec-fetch-site": "same-site"}):
            assert (await ui.put(API + "/preferences", json={"view": "grid"}, headers=header)).status_code == 403
        assert (await ui.put(API + "/preferences", data={"view": "grid"}, headers=DEVICE)).status_code == 403
        assert (await ui.post("/pivot2" + PROBE, headers=DEVICE, json={})).status_code == 403
        explicit = DEVICE | {"X-Pivot-Intent": "cloud"}
        approval = await ui.post("/pivot2" + PROBE, headers=explicit, json={})
        assert approval.json() == {"active": True, "cookies": {}}
        assert "set-cookie" not in approval.headers
        assert (await ui.post(API + "/attachments", headers=DEVICE | {"Content-Type": "application/octet-stream",
                               "X-Attachment-Name": "check.txt"}, content=b"synthetic")).status_code == 200
        stream = await ui.get(API + "/stream?once=true", headers=DEVICE)
        assert "event: heartbeat" in stream.text and stream.headers["x-accel-buffering"] == "no"

    # No public principal can be created by headers alone, even at the internal API.
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=cloud.app), base_url=ORIGIN) as direct:
        assert (await direct.get("/api/v1/user/snapshot", headers={"pivot.cloud_owner": "true"})).status_code == 403
    async with client(cloud, "http://127.0.0.1:19321", worker=True) as worker:
        assert (await worker.post("/api/v1/worker/claim", json={})).status_code == 401
        assert (await worker.get("/pivot2/")).status_code == 404
        assert (await worker.get("/api/health")).status_code == 404
        assert (await worker.post("/api/v1/worker/claim", headers=DEVICE, json={})).status_code == 404


async def test_two_sessions_revoke_stream_and_refresh(cloud):
    async with client(cloud) as phone, client(cloud) as pc:
        phone.headers["User-Agent"] = "Mobile"
        token = await login(phone)
        assert token != await login(pc)
        nav = {"order": ["work", "chat"], "revision": 0}
        assert (await phone.put(API + "/navigation", json=nav, headers=DEVICE)).status_code == 200
        assert (await pc.get(API + "/navigation")).json()["order"] == nav["order"]
        devices = (await pc.get("/devices")).text
        assert "手机或平板" in devices and token not in devices
        csrf, target = re.search('name="csrf" value="([^"]+)".*?name="id" value="([^"]+)"', devices).groups()
        assert (await pc.post("/devices/revoke", data={"id": target}, headers=DEVICE)).status_code == 403
        stream = asyncio.create_task(phone.get(API + "/stream", headers=DEVICE))
        async with asyncio.timeout(4):
            while not cloud.app.state.bus._waiters:
                await asyncio.sleep(.01)
            assert (await pc.post("/devices/revoke", data={"csrf": csrf, "id": target},
                                  headers=DEVICE)).status_code == 303
            assert (await stream).status_code == 200
        assert not cloud.app.state.bus._waiters
        assert (await phone.get(API + "/messages")).status_code == 401
        assert (await pc.get(API + "/messages")).status_code == 200
        assert (await pc.post("/logout", data={"csrf": csrf}, headers=DEVICE)).status_code == 303
        assert (await pc.get(API + "/messages")).status_code == 401
        assert not pc.cookies


async def test_cloud_limits_and_expiry(cloud, monkeypatch):
    import pivot_cloud.auth as auth
    async with client(cloud) as ui:
        await login(ui)
        issued = auth.monotonic()
        monkeypatch.setattr(auth, "monotonic", lambda: issued + auth.LIFETIME)
        assert (await ui.get(API + "/snapshot")).status_code == 401
        for _ in range(8):
            assert (await ui.post("/login", data={"password": "wrong"}, headers=DEVICE)).status_code == 403
        assert (await ui.post("/login", data={"password": PASSWORD}, headers=DEVICE)).status_code == 429
        monkeypatch.setattr(auth, "monotonic", lambda: issued + auth.LIFETIME + 61)
        await login(ui)


async def test_cloud_scheduled_run_not_disabled_and_guard_requirements(cloud):
    for change in (dict(coding_projects=None), dict(public_origin=ORIGIN), dict(terminal_enabled=True),
                   dict(host="0.0.0.0"), dict(model_console_mode="same-origin")):
        with pytest.raises(ValueError):
            replace(cloud.settings, **change)
    start = datetime.now(timezone.utc) - timedelta(minutes=20)
    store = ScheduleStore(cloud.app.state.ledger, "user:primary", lambda: start)
    plan = store.command("create", uuid4(), draft=rule())
    assert not plan["last_run"]
    async with cloud.app.router.lifespan_context(cloud.app):
        async with client(cloud) as browser:
            await login(browser)
            async with asyncio.timeout(12):
                while not (run := (await browser.get(API + "/schedules")).json()["items"][0]["last_run"]):
                    await asyncio.sleep(.05)
            assert run["status"] == "reminded" and run["trigger"] == "scheduled"
            history = (await browser.get(API + "/schedules/" + plan["id"] + "/runs")).json()["items"]
            assert len(history) == 1


async def test_same_owner_schedule_across_devices_duplicate_and_restart(cloud):
    from pivot_ledger import schema as schema
    from sqlalchemy import select, func

    path = API + "/schedules"
    payload = {"request_id": str(uuid4()), "draft": rule().model_dump(mode="json")}
    async with client(cloud) as phone, client(cloud) as desktop:
        await login(phone)
        await login(desktop)
        first, again = await asyncio.gather(
            phone.post(path, headers=DEVICE, json=payload),
            desktop.post(path, headers=DEVICE, json=payload),
        )
        assert first.status_code == again.status_code == 200
        assert first.json()["id"] == again.json()["id"]
        assert len((await phone.get(path)).json()["items"]) == 1
        restart = create_app(cloud.settings)
        window = Gateway(restart, owner_config(), derive, UDS, ())
        async with restart.router.lifespan_context(restart), client(window) as fresh:
            fresh.cookies.update(phone.cookies)
            assert (await fresh.get(path)).status_code == 401
            await login(fresh)
            assert (await fresh.get(path)).json()["items"][0]["id"] == first.json()["id"]
            assert (await fresh.get(API + "/navigation")).json()["revision"] == 0
            with restart.state.ledger.readonly() as db:
                for table in (schema.Message, schema.Task, schema.Job):
                    assert db.scalar(select(func.count()).select_from(table)) == 0
