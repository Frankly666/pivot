"""Real PG, ASGI and local HTTP. The SSE data below is synthetic, not provider acceptance."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select
from sqlalchemy.exc import SQLAlchemyError

import pivot_app.cloud_business as cloud_business_module
from pivot_app.api.capability_drafts import CAPABILITY_VERSION_NS, MAX_CAPABILITY_VERSION, _publish
from pivot_app.api.draft_input import DraftRequest, PublishSkill, parse_draft
from pivot_app.cloud_business import ProbeError, _check_stream, _manage_capability, register_cloud_business
from pivot_app.main import create_app
from pivot_app.model_catalog import ModelCatalog, cloud_route_id, selected_model
from pivot_app.settings import AppSettings
from pivot_cloud.auth import Device, grant
from pivot_cloud.peer import _MARK
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key, library_entries
from pivot_ledger.types import canonical_json, sha256_text, utcnow

ORIGIN = "https://pivot.example.test"
ROOT = Path(__file__).resolve().parents[2]
MODEL = "acme/text.one"
OTHER = "example/text.one"
STATUS = "/api/v1/user/cloud/status"
VERIFY = "/api/v1/user/cloud/verify"
EXECUTOR_STATUS = "/api/v1/user/cloud/executor-status"
CAPABILITIES = "/api/v1/user/cloud/capabilities"
MANAGE = CAPABILITIES + "/manage"
EXECUTOR_IDS = ["claude-code", "codex", "pi", "cursor"]
SECRET = "synthetic-gateway-credential-do-not-echo"
CONFIG = {"instance_id": "ab" * 16}
MANAGE_SCOPE = "cloud-manage:" + CONFIG["instance_id"]
CHALLENGE = {"kind": "answer", "text": "synthetic"}


def message_start_event(model):
    msg = {"id": "msg_stub", "type": "message", "role": "assistant", "model": model,
           "content": [], "stop_reason": None, "stop_sequence": None,
           "usage": {"input_tokens": 9, "output_tokens": 0}}
    return {"type": "message_start", "message": msg}


def block_start_event(index, block):
    return {"type": "content_block_start", "index": index, "content_block": block}


def block_delta_event(index, delta):
    return {"type": "content_block_delta", "index": index, "delta": delta}


def block_stop_event(index):
    return {"type": "content_block_stop", "index": index}


def message_delta_event(stop_reason="end_turn"):
    return {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 12}}


def message_stop_event():
    return {"type": "message_stop"}


def sse(events):
    return "".join("event: %s\ndata: %s\n\n" % (row["type"], json.dumps(row)) for row in events)


def reply_events(model, answer, stop_reason="end_turn"):
    return [
        message_start_event(model),
        block_start_event(0, {"type": "text", "text": ""}),
        block_delta_event(0, {"type": "text_delta", "text": answer}),
        block_stop_event(0),
        message_delta_event(stop_reason),
        message_stop_event(),
    ]


def frames(model, answer):
    return sse(reply_events(model, answer)).encode()


def assert_stream_error(raw, code, *, model=MODEL, challenge=CHALLENGE):
    with pytest.raises(ProbeError) as exc:
        _check_stream(raw, model, challenge)
    assert exc.value.code == code
    assert str(exc.value) == code


@pytest.fixture
def gateway():
    state = SimpleNamespace(data=[], calls=[], behavior="ok", answer=json.dumps(CHALLENGE),
                            reached=threading.Event(), release=threading.Event())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, mime, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            if status == 307:
                self.send_header("Location", "/forbidden")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            assert self.path == "/v1/models" and self.headers.get("Authorization") == "Bearer " + SECRET
            self.send(json.dumps({"data": state.data}).encode(), "application/json")

        def do_POST(self):
            assert (self.headers.get("Authorization") == "Bearer " + SECRET
                    or self.headers.get("x-api-key") == SECRET)
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.calls.append((self.path, req))
            assert self.path == "/v1/messages"
            if state.behavior == "redirect":
                return self.send(SECRET.encode(), "text/plain", 307)
            if state.behavior == "reject":
                return self.send(SECRET.encode(), "text/plain", 401)
            if state.behavior == "unavailable":
                return self.send(SECRET.encode(), "text/plain", 503)
            if state.behavior == "plain":
                return self.send(b"{}", "application/json")
            if state.behavior == "delay":
                state.reached.set()
                assert state.release.wait(5)
            text = state.answer
            if req["max_tokens"] == 512:
                text = req["messages"][0]["content"].partition("object: ")[2]
            body = frames(OTHER if state.behavior == "wrong" else req["model"], text)
            if state.behavior == "truncated":
                body = body.split(b"event: message_stop")[0]
            if state.behavior == "oversize":
                body += b"x" * 33000
            self.send(body, "text/event-stream")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = "http://127.0.0.1:" + str(server.server_port)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        state.release.set()
        server.shutdown()
        server.server_close()
        thread.join(3)


@pytest.fixture
def cloud(database, gateway, tmp_path):
    settings = AppSettings(root_dir=ROOT, database_url=database, admin_token="admin-test",
                           model_gateway_url=gateway.url, model_api_key=SECRET,
                           router_model="never/default", use_fake_router=False,
                           terminal_cookie="z" * 48, artifacts_dir=tmp_path / "blobs",
                           attachments_dir=tmp_path / "files", coding_projects={})
    object.__setattr__(settings, "cloud_origin", ORIGIN)  # A supplies cloud_origin at packaging.
    app = create_app(settings)
    register_cloud_business(app, settings=settings, state=tmp_path, config=CONFIG, catalog=app.state.model_catalog)
    device = Device("test device", "test", monotonic() + 300)

    async def authorized(scope, receive, send):
        await app(grant(scope, device), receive, send)

    def client(as_owner=True):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=authorized if as_owner else app),
                                 base_url=ORIGIN, headers={"Origin": ORIGIN}, trust_env=False)

    try:
        yield SimpleNamespace(app=app, business=app.state.cloud_business, ledger=app.state.ledger,
                              catalog=app.state.model_catalog, settings=settings, device=device,
                              runner=app.state.runner, client=client)
    finally:
        app.state.ledger.dispose()


def verify(client, model=MODEL, command=None, **fields):
    return client.post(VERIFY, json={"model": model, "confirm": "test-and-select", **fields},
                       headers={"X-Command-Id": command or str(uuid4()), "X-Pivot-Intent": "cloud"})


async def turn(cloud, body):
    message = cloud.ledger.accept_message("user:primary", str(uuid4()), body, channel="web",
                                          model=selected_model(cloud.ledger, cloud.settings))
    publication = await cloud.runner.process(message.turn_id)
    assert not publication.tasks
    with cloud.ledger.readonly() as db:
        reply = db.scalar(select(S.Message).where(S.Message.turn_id == message.turn_id,
                                                  S.Message.role == "assistant"))
        assert reply is not None
        return reply.text


def add_worker(cloud, worker_id, *, labels=None, last_seen_at=None, paused=False, revoked=False,
               name=None, secret_hash=None):
    with cloud.ledger._tx() as db:
        db.add(S.Worker(
            id=worker_id,
            name=name or worker_id,
            labels=dict(labels) if labels is not None else {
                "coordinator_v1": True, "executor:claude-code": "2.1.0",
            },
            capacity=1,
            secret_hash=secret_hash or "hash-" + worker_id,
            revoked=revoked,
            paused=paused,
            last_seen_at=last_seen_at,
            created_at=utcnow(),
        ))


def db_footprint(cloud):
    tables = (S.Message, S.Session, S.Task, S.Event, S.Job, S.Gate, S.Worker, S.Setting, S.Idempotency)
    with cloud.ledger.readonly() as db:
        workers = [
            (worker.id, worker.name, dict(worker.labels), worker.capacity, worker.secret_hash,
             worker.revoked, worker.paused,
             worker.last_seen_at.isoformat() if worker.last_seen_at else None,
             worker.created_at.isoformat())
            for worker in db.scalars(select(S.Worker).order_by(S.Worker.id))
        ]
        counts = {
            table.__tablename__: db.scalar(select(func.count()).select_from(table))
            for table in tables
        }
    return workers, counts


def executor_projection(body):
    return {key: body[key] for key in ("state", "valid_until", "last_report_at", "nodes", "executors")}


def skill_content(slug):
    return f"---\nname: {slug}\ndescription: 核对原文\n---\n按日期核对 {slug} 的原文。\n"


def publish_skill(ledger, settings, plugins, slug, *, namespace="toolbox_versions",
                  source="intranet-http"):
    draft = parse_draft(DraftRequest(kind="skill", slug=slug, name=slug, content=skill_content(slug)))
    body = PublishSkill(slug=slug, sha256=draft.sha256, confirm=True)
    with ledger._tx() as db:
        if db.get(S.Setting, (namespace, capability_key("skill", slug))) is None:
            db.add(S.Setting(namespace=namespace, key=capability_key("skill", slug),
                             value=draft.model_dump(mode="json"), updated_at=utcnow()))
    return _publish(ledger, settings, plugins, namespace, body, source=source)


def capability_value(ledger, slug):
    with ledger.readonly() as db:
        row = db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug)))
        return dict(row.value) if row is not None else None


def version_value(ledger, slug):
    with ledger.readonly() as db:
        row = db.get(S.Setting, (CAPABILITY_VERSION_NS, capability_key("skill", slug)))
        return row.value["last_version"] if row is not None else None


def put_high_water(ledger, slug, version):
    with ledger._tx() as db:
        db.add(S.Setting(namespace=CAPABILITY_VERSION_NS, key=capability_key("skill", slug),
                         value={"last_version": version}, updated_at=utcnow()))


def put_managed_row(ledger, slug, version, **fields):
    value = {
        "kind": "skill", "slug": slug, "name": fields.pop("name", slug),
        "summary": fields.pop("summary", "legacy"), "access_tier": "readonly",
        "enabled": fields.pop("enabled", False), "auto_attach": False,
        "source": "intranet-http", "version": version, "sha256": "a" * 64,
        **fields,
    }
    with ledger._tx() as db:
        db.add(S.Setting(namespace=CAPABILITY_NS, key=capability_key("skill", slug),
                         value=value, updated_at=utcnow()))


def put_legacy_receipt(ledger, scope, command, slug, version, action="delete"):
    response = {
        "state": "deleted" if action == "delete" else "managed",
        "kind": "skill", "slug": slug, "version": str(version),
        "capability": None if action == "delete" else {"slug": slug, "version": str(version)},
    }
    with ledger._tx() as db:
        db.add(S.Idempotency(scope=scope, key=command,
                             result={"payload_hash": "legacy", "action": action, "response": response},
                             created_at=utcnow()))


def manage_payload_hash(action, slug, version, name=None):
    body = {"action": action, "kind": "skill", "slug": slug, "version": str(version)}
    if action == "rename":
        body["name"] = name
    elif action == "delete":
        body["confirm"] = True
    return sha256_text(canonical_json(body))


def manage_capability(ledger, command, action, slug, version, *, name=None, payload_hash=None,
                      check_owner=None, scope=MANAGE_SCOPE):
    if payload_hash is None:
        payload_hash = manage_payload_hash(action, slug, version, name)
    return _manage_capability(ledger, scope, command, action, slug, str(version), name,
                              payload_hash, check_owner=check_owner)


def idempotency_rows(ledger, command, *, scope=MANAGE_SCOPE):
    with ledger.readonly() as db:
        return db.scalars(select(S.Idempotency).where(
            S.Idempotency.scope == scope, S.Idempotency.key == command)).all()


@pytest.mark.asyncio
async def test_clean_boot_no_provider_no_model_or_worker(cloud, gateway):
    await cloud.business.resume()
    async with cloud.client() as client:
        status = await client.get(STATUS)
        assert status.json() == {"catalog_state": "empty", "models": [], "selected": None,
                                 "verified_at": None, "worker": "unavailable"}
        assert (await verify(client)).status_code == 409
        assert SECRET not in status.text
    assert "选择并验证" in await turn(cloud, "Hello")
    assert selected_model(cloud.ledger, cloud.settings) is None
    assert not gateway.calls
    with cloud.ledger.readonly() as db:
        assert db.scalar(select(S.Task)) is None
        assert db.scalar(select(S.Setting).where(S.Setting.namespace == "model")) is None


@pytest.mark.asyncio
async def test_auth_csrf_and_explicit_consent(cloud, gateway):
    gateway.data = [{"id": MODEL}]
    async with cloud.client(False) as client:
        assert (await client.get(STATUS, headers={"X-Pivot-Owner": "true"})).status_code == 403
        assert (await verify(client)).status_code == 403
    async with cloud.client() as client:
        assert (await client.post(VERIFY, json={"model": MODEL})).status_code == 400
        assert (await verify(client, url=gateway.url)).status_code == 400
        assert (await verify(client, confirm="")).status_code == 400
        assert (await verify(client, OTHER)).status_code == 409
        assert (await verify(client, command="repeat")).status_code == 400
        assert (await client.post(VERIFY, headers={"X-Command-Id": str(uuid4()), "X-Pivot-Intent": "cloud",
                                                  "Content-Type": "application/json"},
                                 content='{"model":"a/b","model":"acme/text.one","confirm":"test-and-select"}')).status_code == 400
        client.headers["Origin"] = "https://other.example.test"
        assert (await verify(client)).status_code == 403
        cloud.device.revoked.set()
        client.headers["Origin"] = ORIGIN
        assert (await verify(client)).status_code == 403
    assert not gateway.calls


@pytest.mark.asyncio
async def test_verified_route_one_shot_and_turn_without_worker(cloud, gateway):
    gateway.data = [{"id": MODEL}, {"id": OTHER}, {"id": "bare"}]
    await cloud.business.resume()
    assert cloud.business.status()["models"] == [MODEL, OTHER]
    assert not gateway.calls and not cloud.business.status()["verified_at"]
    command = str(uuid4())
    async with cloud.client() as client:
        result = await verify(client, command=command)
        assert result.status_code == 200 and result.json()["verified_at"] and result.json()["selected"] == MODEL
        assert SECRET not in result.text and cloud.device.binding not in result.text
        assert (await verify(client, command=command)).status_code == 409
        assert (await verify(client, OTHER)).status_code == 429
    assert len(gateway.calls) == 1
    assert gateway.calls[0][1]["max_tokens"] == 512
    assert "synthetic" in await turn(cloud, "简短问答")
    gateway.answer = '{"kind":"dispatch","title":"查验","goal":"查验数据","plugin":"research"}'
    assert "未启用 Worker" in await turn(cloud, "请派一个只读任务")
    assert len(gateway.calls) == 3
    assert all(path == "/v1/messages" and data["model"] == MODEL and not data.get("tools")
               for path, data in gateway.calls)
    assert cloud.runner._turn_stream(OTHER)[0] is None
    assert cloud.runner._turn_stream(None)[0] is None
    with cloud.ledger.readonly() as db:
        assert db.scalar(select(S.Task)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("behavior", "code"), [
    ("wrong", "model_mismatch"),
    ("truncated", "incomplete_answer"),
    ("redirect", "gateway_unavailable"),
    ("reject", "upstream_rejected"),
    ("unavailable", "gateway_unavailable"),
    ("plain", "not_event_stream"),
    ("oversize", "too_large"),
])
async def test_failed_probe_keeps_choice_and_no_retry(cloud, gateway, behavior, code):
    gateway.data = [{"id": MODEL}, {"id": OTHER}]
    gateway.behavior = behavior
    cloud.ledger.upsert_setting("model", "router", {"id": OTHER})
    async with cloud.client() as client:
        result = await verify(client)
        assert result.status_code == 422
        assert result.json() == {"detail": code}
        assert SECRET not in result.text
        assert gateway.url not in result.text
    assert len(gateway.calls) == 1
    assert gateway.calls[0][1]["model"] == MODEL
    assert cloud.catalog.cloud_selection(cloud.ledger) == (OTHER, None)


@pytest.mark.asyncio
async def test_revoke_and_concurrent_click(cloud, gateway):
    gateway.data = [{"id": MODEL}]
    gateway.behavior = "delay"
    async with cloud.client() as client:
        running = asyncio.create_task(verify(client))
        assert await asyncio.to_thread(gateway.reached.wait, 3)
        assert (await verify(client)).status_code == 409
        cloud.device.revoked.set()
        gateway.release.set()
        assert (await running).status_code == 403
    assert len(gateway.calls) == 1 and not cloud.business.status()["selected"]


@pytest.mark.asyncio
async def test_restart_tamper_and_directory_change(cloud, gateway):
    gateway.data = [{"id": MODEL}]
    async with cloud.client() as client:
        assert (await verify(client)).status_code == 200
    other = ModelCatalog(cloud.settings)
    other.cloud_instance = CONFIG["instance_id"]
    assert other.cloud_selection(cloud.ledger) == (MODEL, None)
    other.refresh()
    assert other.cloud_selection(cloud.ledger)[1]
    other.cloud_instance = "cd" * 16
    assert not other.cloud_selection(cloud.ledger)[1]
    other.cloud_instance = CONFIG["instance_id"]
    gateway.data.append({"id": OTHER})
    other.refresh()
    assert not other.cloud_selection(cloud.ledger)[1]
    gateway.data = [{"id": MODEL}]
    other.refresh()
    with cloud.ledger.readonly() as db:
        value = db.get(S.Setting, ("model", "router")).value
    value["cloud"]["verified_at"] = "forged"
    cloud.ledger.upsert_setting("model", "router", value)
    assert not other.cloud_selection(cloud.ledger)[1]


@pytest.mark.asyncio
async def test_executor_status_empty_instance_is_read_only_and_fixed(cloud, gateway, monkeypatch):
    async def forbidden(*_args, **_kwargs):
        pytest.fail("executor status must not refresh models, probe, or verify")

    monkeypatch.setattr(cloud.catalog, "refresh", forbidden)
    monkeypatch.setattr(cloud.business, "verify", forbidden)
    catalog_state = cloud.business.status()["catalog_state"]
    before = db_footprint(cloud)
    async with cloud.client() as client:
        response = await client.get(EXECUTOR_STATUS)
    assert response.status_code == 200
    body = response.json()
    assert db_footprint(cloud) == before
    assert cloud.business.status()["catalog_state"] == catalog_state
    assert gateway.calls == []
    assert set(body) == {"checked_at", "valid_until", "state", "last_report_at", "nodes", "executors"}
    assert body["state"] == "unconfigured"
    assert body["last_report_at"] is None
    assert body["nodes"] == {
        "total": 0, "online": 0, "pending_report": 0, "stale": 0,
        "paused": 0, "revoked": 0, "unclassified": 0,
    }
    assert [entry["id"] for entry in body["executors"]] == EXECUTOR_IDS
    for entry in body["executors"]:
        assert set(entry) == {"id", "state", "reason", "online_nodes", "last_report_at"}
        assert entry["state"] == "unconfigured"
        assert entry["reason"] == "no_registration"
        assert entry["online_nodes"] == 0
        assert entry["last_report_at"] is None
    checked = datetime.fromisoformat(body["checked_at"])
    valid = datetime.fromisoformat(body["valid_until"])
    assert checked.tzinfo is not None
    assert valid - checked == timedelta(seconds=90)


@pytest.mark.asyncio
async def test_executor_status_valid_heartbeats_report_latest_time_and_earliest_expiry(cloud, gateway):
    now = utcnow()
    seen_a = now - timedelta(seconds=20)
    seen_b = now - timedelta(seconds=10)
    seen_c = now - timedelta(seconds=5)
    add_worker(cloud, "node-a", labels={"coordinator_v1": True, "executor:claude-code": "2.1.0"},
               last_seen_at=seen_a)
    add_worker(cloud, "node-b", labels={"coordinator_v1": True, "executor:claude-code": "2.1.0",
                                        "executor:codex": True}, last_seen_at=seen_b)
    add_worker(cloud, "node-c", labels={"coordinator_v1": True, "executor:codex": "0.104.0"},
               last_seen_at=seen_c)
    async with cloud.client() as client:
        response = await client.get(EXECUTOR_STATUS)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "online"
    assert body["nodes"] == {
        "total": 3, "online": 3, "pending_report": 0, "stale": 0,
        "paused": 0, "revoked": 0, "unclassified": 0,
    }
    assert datetime.fromisoformat(body["last_report_at"]) == seen_c
    assert datetime.fromisoformat(body["valid_until"]) == seen_a + timedelta(seconds=90)
    executors = {entry["id"]: entry for entry in body["executors"]}
    assert executors["claude-code"]["state"] == "online"
    assert executors["claude-code"]["reason"] is None
    assert executors["claude-code"]["online_nodes"] == 2
    assert datetime.fromisoformat(executors["claude-code"]["last_report_at"]) == seen_b
    assert executors["codex"]["state"] == "online"
    assert executors["codex"]["reason"] is None
    assert executors["codex"]["online_nodes"] == 2
    assert datetime.fromisoformat(executors["codex"]["last_report_at"]) == seen_c
    for class_id in ("pi", "cursor"):
        assert executors[class_id]["state"] == "partial"
        assert executors[class_id]["reason"] == "missing_adapter"
        assert executors[class_id]["online_nodes"] == 0
        assert executors[class_id]["last_report_at"] is None
    assert gateway.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("case", "offset_s", "paused", "revoked", "reason", "bucket"), [
    ("pending", None, False, False, "pending_report", "pending_report"),
    ("stale", -100, False, False, "stale", "stale"),
    ("future", 120, False, False, "stale", "stale"),
    ("paused", -5, True, False, "paused", "paused"),
    ("revoked", -5, False, True, "revoked", "revoked"),
])
async def test_executor_status_classifies_partial_heartbeats(
        cloud, case, offset_s, paused, revoked, reason, bucket):
    now = utcnow()
    seen = None if offset_s is None else now + timedelta(seconds=offset_s)
    add_worker(cloud, "node-" + case, labels={"coordinator_v1": True, "executor:claude-code": "2.1.0"},
               last_seen_at=seen, paused=paused, revoked=revoked)
    async with cloud.client() as client:
        response = await client.get(EXECUTOR_STATUS)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "partial"
    assert body["nodes"] == {
        "total": 1, "online": 0, "pending_report": 0, "stale": 0,
        "paused": 0, "revoked": 0, "unclassified": 0, bucket: 1,
    }
    executors = {entry["id"]: entry for entry in body["executors"]}
    assert executors["claude-code"]["state"] == "partial"
    assert executors["claude-code"]["reason"] == reason
    assert executors["claude-code"]["online_nodes"] == 0
    assert all(entry["state"] == "partial" and entry["online_nodes"] == 0 for entry in executors.values())
    if revoked or seen is None or seen > now:
        assert body["last_report_at"] is None
    elif bucket == "stale":
        assert datetime.fromisoformat(body["last_report_at"]) == seen


@pytest.mark.asyncio
async def test_executor_status_never_lights_unclassified_or_wrong_class_nodes(cloud):
    now = utcnow()
    codex_seen = now - timedelta(seconds=10)
    add_worker(cloud, "node-codex", labels={"coordinator_v1": True, "executor:codex": "0.104.0"},
               last_seen_at=codex_seen)
    add_worker(cloud, "node-future", labels={"coordinator_v1": True, "executor:future-cli": "1", "custom": True},
               last_seen_at=now - timedelta(seconds=5))
    add_worker(cloud, "node-invalid", labels={"coordinator_v1": True, "executor:claude-code": "missing",
                                              "executor:pi": "unknown"},
               last_seen_at=now - timedelta(seconds=5))
    async with cloud.client() as client:
        response = await client.get(EXECUTOR_STATUS)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "online"
    assert body["nodes"] == {
        "total": 3, "online": 1, "pending_report": 0, "stale": 0,
        "paused": 0, "revoked": 0, "unclassified": 2,
    }
    executors = {entry["id"]: entry for entry in body["executors"]}
    assert executors["codex"]["state"] == "online"
    assert executors["codex"]["online_nodes"] == 1
    assert datetime.fromisoformat(executors["codex"]["last_report_at"]) == codex_seen
    for class_id in ("claude-code", "pi", "cursor"):
        assert executors[class_id]["state"] == "partial"
        assert executors[class_id]["reason"] == "missing_adapter"
        assert executors[class_id]["online_nodes"] == 0
        assert executors[class_id]["last_report_at"] is None


@pytest.mark.asyncio
async def test_executor_status_redacts_worker_facts_and_storage_errors(cloud, monkeypatch):
    markers = [
        "wrk_secret_node_id", "node-display-secret-name", "secret-hash-marker",
        "raw-token-9f8e", "rm -rf /srv/private-repo", "/srv/private-repo",
        "secret-env-marker", "raw-exception-marker",
    ]
    add_worker(cloud, "wrk_secret_node_id", name="node-display-secret-name",
               secret_hash="secret-hash-marker",
               labels={"coordinator_v1": True, "executor:claude-code": "2.1.0",
                       "token": "raw-token-9f8e", "command": "rm -rf /srv/private-repo",
                       "path": "/srv/private-repo", "env": {"OPENAI_API_KEY": "secret-env-marker"},
                       "last_error": "Traceback raw-exception-marker"},
               last_seen_at=utcnow() - timedelta(seconds=5))
    async with cloud.client() as client:
        response = await client.get(EXECUTOR_STATUS)
    assert response.status_code == 200
    body = response.json()
    for marker in markers:
        assert marker not in response.text
    assert set(body) == {"checked_at", "valid_until", "state", "last_report_at", "nodes", "executors"}
    assert set(body["nodes"]) == {
        "total", "online", "pending_report", "stale", "paused", "revoked", "unclassified",
    }
    for entry in body["executors"]:
        assert set(entry) == {"id", "state", "reason", "online_nodes", "last_report_at"}
        assert entry["id"] in EXECUTOR_IDS

    def broken_readonly():
        raise SQLAlchemyError("raw-exception-marker")

    monkeypatch.setattr(cloud.ledger, "readonly", broken_readonly)
    async with cloud.client() as client:
        failed = await client.get(EXECUTOR_STATUS)
    assert failed.status_code == 503
    assert failed.json() == {"detail": "节点状态暂不可用，请稍后重试。"}
    assert "raw-exception-marker" not in failed.text


@pytest.mark.asyncio
async def test_executor_status_auth_query_and_method_boundaries(cloud):
    async with cloud.client() as client:
        assert (await client.get(EXECUTOR_STATUS)).status_code == 200
        assert (await client.get(EXECUTOR_STATUS + "?refresh=1")).status_code == 400
        assert (await client.get(EXECUTOR_STATUS + "?x=")).status_code == 400
        assert (await client.post(EXECUTOR_STATUS)).status_code == 405
        assert (await client.get(
            EXECUTOR_STATUS, headers={"Origin": "https://other.example.test"})).status_code == 403
        assert (await client.get(
            EXECUTOR_STATUS, headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"})).status_code == 403
        assert (await client.get(
            EXECUTOR_STATUS, headers={"Host": "other.example.test"})).status_code == 403
    async with cloud.client(False) as anonymous:
        assert (await anonymous.get(
            EXECUTOR_STATUS, headers={"X-Pivot-Owner": "true"})).status_code == 403

    async def owner_no_origin(scope, receive, send):
        await cloud.app(grant(scope, cloud.device), receive, send)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=owner_no_origin), base_url=ORIGIN,
                                 trust_env=False) as client:
        assert (await client.get(
            EXECUTOR_STATUS, headers={"Sec-Fetch-Site": "cross-site"})).status_code == 403
        assert (await client.get(EXECUTOR_STATUS)).status_code == 200
    cloud.device.revoked.set()
    async with cloud.client() as revoked:
        assert (await revoked.get(EXECUTOR_STATUS)).status_code == 403


@pytest.mark.asyncio
async def test_executor_status_intranet_requires_exact_peer_uid_and_owner_grant(cloud):
    uid = os.geteuid() + 43000
    origin = "http://private.pivot.test"
    settings = replace(cloud.settings, cloud_origin=origin, intranet_ingress_uid=uid)
    app = create_app(settings)
    register_cloud_business(app, settings=settings, state=settings.root_dir, config=CONFIG,
                            catalog=app.state.model_catalog)
    device = Device("intranet", "test", monotonic() + 300)

    def transport(peer_uid, *, owner=True):
        async def wrapped(scope, receive, send):
            child = dict(scope)
            if peer_uid is not None:
                child["pivot.intranet_peer"] = (_MARK, peer_uid)
            if owner:
                child = grant(child, device)
            await app(child, receive, send)
        return httpx.ASGITransport(app=wrapped)

    try:
        async with httpx.AsyncClient(transport=transport(uid), base_url=origin,
                                     headers={"Origin": origin}, trust_env=False) as client:
            assert (await client.get(EXECUTOR_STATUS)).status_code == 200
        for bad_transport in (transport(uid + 1), transport(None), transport(uid, owner=False)):
            async with httpx.AsyncClient(transport=bad_transport, base_url=origin,
                                         headers={"Origin": origin}, trust_env=False) as client:
                assert (await client.get(EXECUTOR_STATUS)).status_code == 403
    finally:
        app.state.ledger.dispose()


@pytest.mark.asyncio
async def test_executor_status_repeated_refresh_and_restart_have_no_side_effects(cloud, gateway):
    seen = utcnow() - timedelta(seconds=10)
    add_worker(cloud, "node-steady", labels={"coordinator_v1": True, "executor:claude-code": "2.1.0"},
               last_seen_at=seen)
    before = db_footprint(cloud)
    async with cloud.client() as client:
        first = await client.get(EXECUTOR_STATUS)
        second = await client.get(EXECUTOR_STATUS)
    assert first.status_code == second.status_code == 200
    assert executor_projection(first.json()) == executor_projection(second.json())
    assert db_footprint(cloud) == before
    assert gateway.calls == []

    restarted = create_app(cloud.settings)
    register_cloud_business(restarted, settings=cloud.settings, state=cloud.settings.root_dir,
                            config=CONFIG, catalog=restarted.state.model_catalog)
    device = Device("restarted", "test", monotonic() + 300)

    async def authorized(scope, receive, send):
        await restarted(grant(scope, device), receive, send)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=authorized), base_url=ORIGIN,
                                     headers={"Origin": ORIGIN}, trust_env=False) as client:
            after = await client.get(EXECUTOR_STATUS)
        assert after.status_code == 200
        assert executor_projection(after.json()) == executor_projection(first.json())
        assert db_footprint(cloud) == before
        assert gateway.calls == []
    finally:
        restarted.state.ledger.dispose()


@pytest.mark.asyncio
async def test_cloud_skill_version_is_monotonic_across_delete_recreate_and_replay(cloud):
    slug = "versioned-note"
    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, slug)
    assert capability_value(cloud.ledger, slug)["version"] == 1
    assert version_value(cloud.ledger, slug) == 1

    async with cloud.client() as client:
        snapshot = await client.get(CAPABILITIES)
    assert snapshot.status_code == 200
    workspace = snapshot.json()["workspace"]
    assert [item["slug"] for item in workspace] == [slug]
    assert all(not item["slug"].startswith("skill:") for item in workspace)

    rename_hash = manage_payload_hash("rename", slug, "1", "每周笔记")
    rename_command = str(uuid4())
    renamed = manage_capability(cloud.ledger, rename_command, "rename", slug, "1",
                                name="每周笔记", payload_hash=rename_hash)
    assert renamed["state"] == "managed" and renamed["version"] == "2"
    assert renamed["capability"]["name"] == "每周笔记"
    assert capability_value(cloud.ledger, slug)["version"] == 2
    assert version_value(cloud.ledger, slug) == 2

    assert manage_capability(cloud.ledger, str(uuid4()), "enable", slug, "2")["version"] == "3"
    assert manage_capability(cloud.ledger, str(uuid4()), "disable", slug, "3")["version"] == "4"
    delete_hash = manage_payload_hash("delete", slug, "4")
    delete_command = str(uuid4())
    deleted = manage_capability(cloud.ledger, delete_command, "delete", slug, "4",
                                payload_hash=delete_hash)
    assert deleted == {"state": "deleted", "kind": "skill", "slug": slug,
                       "version": "5", "capability": None}
    assert capability_value(cloud.ledger, slug) is None
    assert version_value(cloud.ledger, slug) == 5

    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, slug)
    republished = capability_value(cloud.ledger, slug)
    assert republished["version"] == 6 and republished["enabled"] is False
    assert republished["source"] == "intranet-http" and republished["name"] == slug
    assert version_value(cloud.ledger, slug) == 6

    replay = manage_capability(cloud.ledger, delete_command, "delete", slug, "4",
                               payload_hash=delete_hash)
    assert replay == deleted
    assert capability_value(cloud.ledger, slug)["version"] == 6
    assert version_value(cloud.ledger, slug) == 6
    assert len(idempotency_rows(cloud.ledger, delete_command)) == 1

    with pytest.raises(HTTPException) as conflict:
        manage_capability(cloud.ledger, delete_command, "delete", slug, "4", payload_hash="b" * 64)
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException) as stale:
        manage_capability(cloud.ledger, str(uuid4()), "delete", slug, "5")
    assert stale.value.status_code == 409
    assert capability_value(cloud.ledger, slug)["version"] == 6

    old_rename = manage_capability(cloud.ledger, rename_command, "rename", slug, "1",
                                   name="每周笔记", payload_hash=rename_hash)
    assert old_rename["version"] == "2" and old_rename["capability"]["name"] == "每周笔记"
    assert capability_value(cloud.ledger, slug)["name"] == slug
    assert capability_value(cloud.ledger, slug)["version"] == 6

    with cloud.ledger.readonly() as db:
        capability_rows = list(db.scalars(select(S.Setting.key).where(
            S.Setting.namespace == CAPABILITY_NS)))
        worker_entries = set(library_entries(db))
    assert capability_rows == [capability_key("skill", slug)]
    assert worker_entries == {capability_key("skill", slug)}


def test_cloud_skill_version_upgrade_uses_rows_and_workspace_receipts(cloud):
    put_managed_row(cloud.ledger, "legacy-seven", 7)
    advanced = manage_capability(cloud.ledger, str(uuid4()), "enable", "legacy-seven", "7")
    assert advanced["version"] == "8"
    assert capability_value(cloud.ledger, "legacy-seven")["version"] == 8
    assert version_value(cloud.ledger, "legacy-seven") == 8

    put_managed_row(cloud.ledger, "legacy-no-reuse", 7)
    put_legacy_receipt(cloud.ledger, MANAGE_SCOPE, str(uuid4()), "legacy-no-reuse", 6, "delete")
    advanced = manage_capability(cloud.ledger, str(uuid4()), "disable", "legacy-no-reuse", "7")
    assert advanced["version"] == "8"
    assert capability_value(cloud.ledger, "legacy-no-reuse")["version"] == 8

    put_legacy_receipt(cloud.ledger, MANAGE_SCOPE, str(uuid4()), "legacy-deleted", 5, "delete")
    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, "legacy-deleted")
    assert capability_value(cloud.ledger, "legacy-deleted")["version"] == 6
    assert version_value(cloud.ledger, "legacy-deleted") == 6

    other_scope = "cloud-manage:" + "cd" * 16
    put_legacy_receipt(cloud.ledger, other_scope, str(uuid4()), "other-workspace", 9, "delete")
    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, "other-workspace")
    assert capability_value(cloud.ledger, "other-workspace")["version"] == 1
    assert version_value(cloud.ledger, "other-workspace") == 1


def test_cloud_skill_version_upgrade_isolates_reused_legacy_row(cloud):
    slug = "legacy-reused"
    put_managed_row(cloud.ledger, slug, 2, name="旧名称", enabled=True, summary="保留内容")
    delete_command = str(uuid4())
    put_legacy_receipt(cloud.ledger, MANAGE_SCOPE, str(uuid4()), slug, 4, "rename")
    put_legacy_receipt(cloud.ledger, MANAGE_SCOPE, delete_command, slug, 5, "delete")

    failed_command = str(uuid4())
    with pytest.raises(HTTPException) as isolated:
        manage_capability(cloud.ledger, failed_command, "disable", slug, "2")
    assert isolated.value.status_code == 409
    row = capability_value(cloud.ledger, slug)
    assert row["version"] == 6 and row["name"] == "旧名称" and row["enabled"] is True
    assert row["summary"] == "保留内容" and row["source"] == "intranet-http"
    assert row["access_tier"] == "readonly" and row["auto_attach"] is False
    assert row["sha256"] == "a" * 64
    assert version_value(cloud.ledger, slug) == 6
    assert not idempotency_rows(cloud.ledger, failed_command)

    replayed = manage_capability(cloud.ledger, delete_command, "delete", slug, "5",
                                 payload_hash="legacy")
    assert replayed["state"] == "deleted" and replayed["version"] == "5"
    assert capability_value(cloud.ledger, slug)["version"] == 6

    with pytest.raises(HTTPException) as stale:
        manage_capability(cloud.ledger, str(uuid4()), "disable", slug, "5")
    assert stale.value.status_code == 409
    applied = manage_capability(cloud.ledger, str(uuid4()), "disable", slug, "6")
    assert applied["version"] == "7"
    assert capability_value(cloud.ledger, slug)["enabled"] is False
    assert version_value(cloud.ledger, slug) == 7


def test_cloud_skill_version_exhaustion_is_explicit_409_without_wrap(cloud):
    exhausted = "exhausted-row"
    put_managed_row(cloud.ledger, exhausted, MAX_CAPABILITY_VERSION)
    with pytest.raises(HTTPException) as error:
        manage_capability(cloud.ledger, str(uuid4()), "enable", exhausted, str(MAX_CAPABILITY_VERSION))
    assert error.value.status_code == 409
    assert capability_value(cloud.ledger, exhausted)["version"] == MAX_CAPABILITY_VERSION
    assert capability_value(cloud.ledger, exhausted)["enabled"] is False

    reused = "exhausted-reuse"
    put_managed_row(cloud.ledger, reused, MAX_CAPABILITY_VERSION - 1)
    put_legacy_receipt(cloud.ledger, MANAGE_SCOPE, str(uuid4()), reused, MAX_CAPABILITY_VERSION)
    with pytest.raises(HTTPException) as error:
        manage_capability(cloud.ledger, str(uuid4()), "disable", reused,
                          str(MAX_CAPABILITY_VERSION - 1))
    assert error.value.status_code == 409
    assert capability_value(cloud.ledger, reused)["version"] == MAX_CAPABILITY_VERSION - 1
    assert version_value(cloud.ledger, reused) is None

    publishable = "exhausted-publish"
    put_high_water(cloud.ledger, publishable, MAX_CAPABILITY_VERSION)
    with pytest.raises(HTTPException) as error:
        publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, publishable)
    assert error.value.status_code == 409
    assert capability_value(cloud.ledger, publishable) is None
    assert version_value(cloud.ledger, publishable) == MAX_CAPABILITY_VERSION

    boundary = "max-boundary"
    put_managed_row(cloud.ledger, boundary, MAX_CAPABILITY_VERSION - 1)
    reached = manage_capability(cloud.ledger, str(uuid4()), "enable", boundary,
                                str(MAX_CAPABILITY_VERSION - 1))
    assert reached["version"] == str(MAX_CAPABILITY_VERSION)
    assert capability_value(cloud.ledger, boundary)["version"] == MAX_CAPABILITY_VERSION
    assert version_value(cloud.ledger, boundary) == MAX_CAPABILITY_VERSION
    with pytest.raises(HTTPException) as error:
        manage_capability(cloud.ledger, str(uuid4()), "disable", boundary,
                          str(MAX_CAPABILITY_VERSION))
    assert error.value.status_code == 409


def test_manage_rechecks_owner_at_every_lock_and_write_boundary_and_rolls_back(cloud):
    for fail_at in range(1, 7):
        slug = f"guard-{fail_at}"
        publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, slug)
        device = Device("guard", "test", monotonic() + 300)
        calls = 0

        def check_owner():
            nonlocal calls
            calls += 1
            if calls == fail_at:
                if fail_at % 2:
                    device.revoked.set()
                else:
                    device.until = monotonic() - 1
            if not device.active:
                raise HTTPException(403, "主人会话已失效。")

        command = str(uuid4())
        with pytest.raises(HTTPException) as error:
            _manage_capability(
                cloud.ledger, MANAGE_SCOPE, command, "rename", slug, "1", "新名称",
                manage_payload_hash("rename", slug, "1", "新名称"), check_owner=check_owner,
            )
        assert error.value.status_code == 403
        assert calls == fail_at
        row = capability_value(cloud.ledger, slug)
        assert row["version"] == 1 and row["name"] == slug and row["enabled"] is False
        assert version_value(cloud.ledger, slug) == 1
        assert not idempotency_rows(cloud.ledger, command)


@pytest.mark.asyncio
async def test_manage_route_rechecks_owner_after_flush_and_rolls_back(cloud):
    uid = os.geteuid() + 43031
    origin = "http://private.pivot.test"
    settings = replace(cloud.settings, cloud_origin=origin, intranet_ingress_uid=uid)
    app = create_app(settings)
    register_cloud_business(app, settings=settings, state=settings.root_dir, config=CONFIG,
                            catalog=app.state.model_catalog)
    device = Device("flush-manage", "test", monotonic() + 300)
    ledger = app.state.ledger
    expire = {"armed": False, "fired": 0}

    def expire_after_flush(session, flush_context):
        if expire["armed"]:
            expire["fired"] += 1
            device.until = monotonic() - 1

    async def wrapped(scope, receive, send):
        child = dict(scope, **{"pivot.intranet_peer": (_MARK, uid)})
        await app(grant(child, device), receive, send)

    event.listen(ledger._Session, "after_flush", expire_after_flush)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped), base_url=origin,
                                     headers={"Origin": origin}, trust_env=False) as client:
            for action, extra in [("rename", {"name": "新名称"}), ("enable", {}),
                                  ("disable", {}), ("delete", {"confirm": True})]:
                slug = f"flush-{action}"
                publish_skill(ledger, settings, app.state.plugins, slug)
                command = str(uuid4())
                body = {"action": action, "kind": "skill", "slug": slug, "version": "1", **extra}
                device.until = monotonic() + 300
                expire.update(armed=True, fired=0)
                response = await client.post(
                    MANAGE, json=body,
                    headers={"X-Pivot-Intent": "cloud", "X-Command-Id": command},
                )
                expire["armed"] = False
                assert response.status_code == 403, action
                assert expire["fired"] == 1, action
                row = capability_value(ledger, slug)
                assert row["version"] == 1 and row["name"] == slug, action
                assert row["enabled"] is False, action
                assert version_value(ledger, slug) == 1, action
                assert not idempotency_rows(ledger, command), action

            slug = "flush-valid"
            publish_skill(ledger, settings, app.state.plugins, slug)
            command = str(uuid4())
            device.until = monotonic() + 300
            expire.update(armed=False, fired=0)
            allowed = await client.post(
                MANAGE, json={"action": "enable", "kind": "skill", "slug": slug, "version": "1"},
                headers={"X-Pivot-Intent": "cloud", "X-Command-Id": command},
            )
            expire["armed"] = False
            assert allowed.status_code == 200 and allowed.json()["version"] == "2"
            assert expire["fired"] == 0
            assert capability_value(ledger, slug)["enabled"] is True
            assert version_value(ledger, slug) == 2
            assert len(idempotency_rows(ledger, command)) == 1
    finally:
        expire["armed"] = False
        event.remove(ledger._Session, "after_flush", expire_after_flush)
        ledger.dispose()


def test_manage_reused_isolation_rechecks_owner_after_flush_and_rolls_back(cloud):
    slug = "flush-reused"
    put_managed_row(cloud.ledger, slug, 2, name="旧名称", enabled=True)
    put_legacy_receipt(cloud.ledger, MANAGE_SCOPE, str(uuid4()), slug, 5, "delete")
    device = Device("flush-reused", "test", monotonic() + 300)
    expire = {"armed": False, "fired": 0}

    def expire_after_flush(session, flush_context):
        if expire["armed"]:
            expire["fired"] += 1
            device.until = monotonic() - 1

    def check_owner():
        if not device.active:
            raise HTTPException(403, "主人会话已失效。")

    event.listen(cloud.ledger._Session, "after_flush", expire_after_flush)
    try:
        command = str(uuid4())
        expire.update(armed=True, fired=0)
        with pytest.raises(HTTPException) as denied:
            manage_capability(cloud.ledger, command, "disable", slug, "2", check_owner=check_owner)
        expire["armed"] = False
        assert denied.value.status_code == 403 and expire["fired"] == 1
        row = capability_value(cloud.ledger, slug)
        assert row["version"] == 2 and row["name"] == "旧名称" and row["enabled"] is True
        assert version_value(cloud.ledger, slug) is None
        assert not idempotency_rows(cloud.ledger, command)

        device.until = monotonic() + 300
        command = str(uuid4())
        with pytest.raises(HTTPException) as isolated:
            manage_capability(cloud.ledger, command, "disable", slug, "2", check_owner=check_owner)
        assert isolated.value.status_code == 409
        assert capability_value(cloud.ledger, slug)["version"] == 6
        assert version_value(cloud.ledger, slug) == 6
        assert not idempotency_rows(cloud.ledger, command)
    finally:
        expire["armed"] = False
        event.remove(cloud.ledger._Session, "after_flush", expire_after_flush)


def test_manage_cached_receipt_rechecks_owner_before_returning_it(cloud):
    slug = "cached-receipt"
    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, slug)
    command = str(uuid4())
    payload_hash = manage_payload_hash("rename", slug, "1", "缓存名称")
    first = manage_capability(cloud.ledger, command, "rename", slug, "1",
                              name="缓存名称", payload_hash=payload_hash)
    assert first["version"] == "2"

    for fail_at in range(1, 5):
        device = Device("cached", "test", monotonic() + 300)
        calls = 0

        def check_owner():
            nonlocal calls
            calls += 1
            if calls == fail_at:
                device.revoked.set()
            if not device.active:
                raise HTTPException(403, "主人会话已失效。")

        with pytest.raises(HTTPException) as error:
            manage_capability(cloud.ledger, command, "rename", slug, "1", name="缓存名称",
                              payload_hash=payload_hash, check_owner=check_owner)
        assert error.value.status_code == 403
        assert calls == fail_at
        assert capability_value(cloud.ledger, slug)["version"] == 2
        assert len(idempotency_rows(cloud.ledger, command)) == 1


def test_manage_and_publish_serialize_versions_through_the_workspace_lock(cloud):
    slug = "concurrent-version"
    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, slug)
    commands = [str(uuid4()) for _ in range(8)]

    def attempt(index):
        try:
            result = manage_capability(
                cloud.ledger, commands[index], "rename", slug, "1", name=f"并发名称-{index}",
                payload_hash=manage_payload_hash("rename", slug, "1", f"并发名称-{index}"),
            )
            return 200, result
        except HTTPException as exc:
            return exc.status_code, None

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert sorted(status for status, _ in results) == [200] + [409] * 7
    assert capability_value(cloud.ledger, slug)["version"] == 2
    assert version_value(cloud.ledger, slug) == 2
    assert sum(len(idempotency_rows(cloud.ledger, command)) for command in commands) == 1

    race_slug = "publish-delete-race"
    publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, race_slug)

    def delete_or_publish(kind):
        try:
            if kind == "delete":
                return 200, manage_capability(cloud.ledger, str(uuid4()), "delete", race_slug, "1")
            publish_skill(cloud.ledger, cloud.settings, cloud.app.state.plugins, race_slug)
            return 200, None
        except HTTPException as exc:
            return exc.status_code, None

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(delete_or_publish, ("delete", "publish")))
    assert sum(status == 200 for status, _ in outcomes) >= 1
    row = capability_value(cloud.ledger, race_slug)
    high_water = version_value(cloud.ledger, race_slug)
    if row is None:
        assert high_water == 2
        assert sorted(status for status, _ in outcomes) == [200, 409]
    else:
        assert high_water == 3 and row["version"] == 3
        assert sorted(status for status, _ in outcomes) == [200, 200]


@pytest.mark.asyncio
async def test_manage_route_rechecks_after_slow_body_and_threadpool_start(cloud, monkeypatch):
    uid = os.geteuid() + 43011
    origin = "http://private.pivot.test"
    settings = replace(cloud.settings, cloud_origin=origin, intranet_ingress_uid=uid)
    app = create_app(settings)
    register_cloud_business(app, settings=settings, state=settings.root_dir, config=CONFIG,
                            catalog=app.state.model_catalog)
    device = Device("intranet", "test", monotonic() + 300)
    publish_skill(app.state.ledger, settings, app.state.plugins, "slow-body")
    publish_skill(app.state.ledger, settings, app.state.plugins, "queued-note")

    async def wrapped(scope, receive, send):
        child = dict(scope, **{"pivot.intranet_peer": (_MARK, uid)})
        await app(grant(child, device), receive, send)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped), base_url=origin,
                                     headers={"Origin": origin}, trust_env=False) as client:
            body = json.dumps({"action": "enable", "kind": "skill", "slug": "slow-body",
                               "version": "1"}).encode()
            started, release = asyncio.Event(), asyncio.Event()

            async def chunks():
                yield body[:24]
                started.set()
                await release.wait()
                yield body[24:]

            command = str(uuid4())
            request = asyncio.create_task(client.post(
                MANAGE, content=chunks(),
                headers={"Content-Type": "application/json", "X-Pivot-Intent": "cloud",
                         "X-Command-Id": command},
            ))
            await started.wait()
            await asyncio.sleep(.05)
            device.revoked.set()
            release.set()
            slow = await request
            assert slow.status_code == 403
            assert capability_value(app.state.ledger, "slow-body")["version"] == 1
            assert capability_value(app.state.ledger, "slow-body")["enabled"] is False
            assert not idempotency_rows(app.state.ledger, command)

            queued, proceed = asyncio.Event(), asyncio.Event()
            original = cloud_business_module.run_in_threadpool

            async def delayed(function, *args, **kwargs):
                queued.set()
                await proceed.wait()
                return await original(function, *args, **kwargs)

            monkeypatch.setattr(cloud_business_module, "run_in_threadpool", delayed)
            device.revoked.clear()
            device.until = monotonic() + 300
            queued_command = str(uuid4())
            request = asyncio.create_task(client.post(
                MANAGE, json={"action": "enable", "kind": "skill", "slug": "queued-note",
                              "version": "1"},
                headers={"X-Pivot-Intent": "cloud", "X-Command-Id": queued_command},
            ))
            await queued.wait()
            device.until = monotonic() - 1
            proceed.set()
            queued_response = await request
            assert queued_response.status_code == 403
            assert capability_value(app.state.ledger, "queued-note")["version"] == 1
            assert capability_value(app.state.ledger, "queued-note")["enabled"] is False
            assert not idempotency_rows(app.state.ledger, queued_command)
    finally:
        app.state.ledger.dispose()


@pytest.mark.parametrize("model", ["x", "auto/one", "vendor/auto", "../evil", "a/b/c", "a/...", "https://a/b",
                                   "a/b\n", "a/b?override", "a/@key", "x/" + "x" * 150, None, {}, 1])
def test_not_a_cloud_route(model):
    assert not cloud_route_id(model)


def test_stream_accepts_comments_ping_and_multiline_data():
    start_lines = json.dumps(message_start_event(MODEL), indent=2).splitlines()
    raw = (
        ": leading keepalive\n\n"
        "event: ping\n"
        "data: {\"type\":\"ping\"}\n\n"
        ": before message_start\n"
        "event: message_start\n"
        ": inside frame\n"
        + "".join("data: " + line + "\n" for line in start_lines)
        + "\n"
        "event: ping\n"
        "data: {\"type\":\n"
        "data:  \"ping\"}\n\n"
        + sse([
            block_start_event(0, {"type": "text", "text": ""}),
            block_delta_event(0, {"type": "text_delta", "text": json.dumps(CHALLENGE)}),
            block_stop_event(0),
            message_delta_event(),
            message_stop_event(),
        ])
    ).encode()
    _check_stream(raw, MODEL, CHALLENGE)


def test_stream_accepts_thinking_blocks_before_one_text_block():
    raw = sse([
        message_start_event(MODEL),
        block_start_event(0, {"type": "thinking", "thinking": ""}),
        block_delta_event(0, {"type": "thinking_delta", "thinking": json.dumps(CHALLENGE)}),
        block_delta_event(0, {"type": "signature_delta", "signature": "sig"}),
        block_stop_event(0),
        block_start_event(1, {"type": "redacted_thinking", "data": "opaque"}),
        block_stop_event(1),
        block_start_event(2, {"type": "thinking", "thinking": ""}),
        block_delta_event(2, {"type": "thinking_delta", "thinking": "more"}),
        block_stop_event(2),
        block_start_event(3, {"type": "text", "text": ""}),
        block_delta_event(3, {"type": "text_delta", "text": json.dumps(CHALLENGE)}),
        block_stop_event(3),
        message_delta_event(),
        message_stop_event(),
    ]).encode()
    _check_stream(raw, MODEL, CHALLENGE)


@pytest.mark.parametrize("answer", [
    "\n\t " + json.dumps(CHALLENGE) + " \r\n",
    "```json\n" + json.dumps(CHALLENGE, indent=2) + "\n```",
    "``` json\n" + json.dumps(CHALLENGE) + "\n```",
    "```\n" + json.dumps(CHALLENGE) + "\n```",
])
def test_stream_accepts_whitespace_and_single_fence(answer):
    _check_stream(frames(MODEL, answer), MODEL, CHALLENGE)


def test_stream_rejects_wrong_model_truncation_and_non_end_turn():
    assert_stream_error(frames(OTHER, json.dumps(CHALLENGE)), "model_mismatch")
    no_stop = reply_events(MODEL, json.dumps(CHALLENGE))[:-1]
    assert_stream_error(sse(no_stop).encode(), "incomplete_answer")
    assert_stream_error(frames(MODEL, json.dumps(CHALLENGE))[:-1], "incomplete_answer")
    assert_stream_error(
        sse(reply_events(MODEL, json.dumps(CHALLENGE), stop_reason="max_tokens")).encode(),
        "incomplete_answer",
    )


def test_stream_rejects_tool_use_second_text_and_trailing_event():
    tool_use = sse([
        message_start_event(MODEL),
        block_start_event(0, {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {}}),
        block_delta_event(0, {"type": "input_json_delta", "partial_json": "{}"}),
        block_stop_event(0),
        message_delta_event(),
        message_stop_event(),
    ]).encode()
    assert_stream_error(tool_use, "unsupported_content")

    second_text = sse(
        reply_events(MODEL, json.dumps(CHALLENGE))[:-2]
        + [
            block_start_event(1, {"type": "text", "text": ""}),
            block_delta_event(1, {"type": "text_delta", "text": "again"}),
            block_stop_event(1),
            message_delta_event(),
            message_stop_event(),
        ]
    ).encode()
    assert_stream_error(second_text, "unsupported_content")

    trailing = sse(reply_events(MODEL, json.dumps(CHALLENGE)) + [{"type": "ping"}]).encode()
    assert_stream_error(trailing, "invalid_stream")


def test_stream_never_uses_thinking_or_non_text_as_the_answer():
    thinking_only = sse([
        message_start_event(MODEL),
        block_start_event(0, {"type": "thinking", "thinking": ""}),
        block_delta_event(0, {"type": "thinking_delta", "thinking": json.dumps(CHALLENGE)}),
        block_stop_event(0),
        message_delta_event(),
        message_stop_event(),
    ]).encode()
    assert_stream_error(thinking_only, "incomplete_answer")

    thinking_plus_wrong_text = sse([
        message_start_event(MODEL),
        block_start_event(0, {"type": "thinking", "thinking": ""}),
        block_delta_event(0, {"type": "thinking_delta", "thinking": json.dumps(CHALLENGE)}),
        block_stop_event(0),
        block_start_event(1, {"type": "text", "text": ""}),
        block_delta_event(1, {"type": "text_delta", "text": "not the challenge"}),
        block_stop_event(1),
        message_delta_event(),
        message_stop_event(),
    ]).encode()
    assert_stream_error(thinking_plus_wrong_text, "answer_mismatch")


@pytest.mark.parametrize("answer", [
    "Here is the answer: " + json.dumps(CHALLENGE),
    json.dumps(CHALLENGE) + "{}",
    json.dumps({"kind": "answer", "text": "other"}),
    '{"kind":"answer","text":"synthetic","text":"synthetic"}',
    "```json\n" + json.dumps(CHALLENGE) + "\n```\nExtra",
])
def test_stream_rejects_non_exact_answer_json(answer):
    assert_stream_error(frames(MODEL, answer), "answer_mismatch")


def test_stream_rejects_malformed_frames():
    good = frames(MODEL, json.dumps(CHALLENGE))
    assert_stream_error(good.replace(b"event: message_start", b"event: unexpected", 1), "invalid_stream")
    assert_stream_error(good.replace(b"data: {\"type\": \"message_start\"",
                                     b"data: {\"type\": \"message_start\", \"x\": }", 1), "invalid_stream")
