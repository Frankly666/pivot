"""Real PG, ASGI and local HTTP. The SSE data below is synthetic, not provider acceptance."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from pivot_app.cloud_business import ProbeError, _check_stream, register_cloud_business
from pivot_app.main import create_app
from pivot_app.model_catalog import ModelCatalog, cloud_route_id, selected_model
from pivot_app.settings import AppSettings
from pivot_cloud.auth import Device, grant
from pivot_ledger import schema as S

ORIGIN = "https://pivot.example.test"
ROOT = Path(__file__).resolve().parents[2]
MODEL = "acme/text.one"
OTHER = "example/text.one"
STATUS = "/api/v1/user/cloud/status"
VERIFY = "/api/v1/user/cloud/verify"
SECRET = "synthetic-gateway-credential-do-not-echo"
CONFIG = {"instance_id": "ab" * 16}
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
