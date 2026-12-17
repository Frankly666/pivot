"""Real root-turn lookup, PostgreSQL, and existing ASGI SSE; provider frames are synthetic."""

from __future__ import annotations

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from pivot_ai import StreamEvent
from pivot_app.lookup_activity import LookupActivity
from pivot_app.main import AppSettings, create_app
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow
from pivot_tools import lookup


ROOT = Path(__file__).resolve().parents[2]
USER = "user:primary"
ORIGIN = "http://127.0.0.1:19961"
BASE = "/api/v1/user"
OWNER = "synthetic-local-owner-" * 2
PRIVATE_INPUT = "only-test-query-never-sse"
PRIVATE_OUTPUT = "only-test-result-never-sse"


@pytest.fixture
def work_app(database, tmp_path):
    apps = []

    def make(stream, *, fake=False):
        settings = AppSettings(root_dir=ROOT, database_url=database, admin_token="synthetic",
                               model_gateway_url="http://127.0.0.1:1", model_api_key="",
                               router_model="", use_fake_router=fake, port=19961,
                               terminal_cookie=OWNER, artifacts_dir=tmp_path / "artifacts",
                               attachments_dir=tmp_path / "attachments")
        app = create_app(settings, stream_fn=stream)
        apps.append(app)
        return app

    yield make
    for app in apps:
        app.state.ledger.dispose()


def stream(fn_name="lookup", tool_input=None, returned=None):
    async def model(_system, conversation, _tools):
        blocks = conversation[-1]["content"]
        if blocks and blocks[0].get("type") == "tool_result":
            if returned is not None:
                returned.extend(blocks)
            yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"完成。"}')
            yield StreamEvent(kind="message_end", stop_reason="end_turn")
        else:
            yield StreamEvent(kind="tool_use", tool_name=fn_name, tool_call_id=PRIVATE_INPUT,
                              tool_input={"query": PRIVATE_INPUT} if tool_input is None else tool_input)
            yield StreamEvent(kind="message_end", stop_reason="tool_use")

    return model


@asynccontextmanager
async def sse(app, query="work_activity=true", *, cookie=OWNER, headers=(), origin=ORIGIN,
              path=BASE + "/stream"):
    """Hold the actual route's ASGI body open instead of HTTPX's full-body buffering."""
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    await incoming.put({"type": "http.request", "body": b"", "more_body": False})
    origin = urlsplit(origin)
    fields = [(b"host", origin.netloc.encode()), *headers]
    if cookie is not None:
        fields.append((b"cookie", f"pivot_owner={cookie}".encode()))
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
             "http_version": "1.1", "method": "GET", "scheme": origin.scheme, "path": path,
             "raw_path": path.encode(), "root_path": "", "query_string": query.encode(),
             "headers": fields, "client": ("127.0.0.1", 123), "server": (origin.hostname, origin.port)}
    task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
    try:
        status = await asyncio.wait_for(outgoing.get(), 5)
        assert status["type"] == "http.response.start" and status["status"] == 200

        async def event():
            while True:
                message = await asyncio.wait_for(outgoing.get(), 5)
                data = message.get("body", b"").decode()
                if data:
                    lines = data.splitlines()
                    kind = next(line[7:] for line in lines if line.startswith("event: "))
                    return kind, json.loads(next(line[6:] for line in lines if line.startswith("data: "))), lines

        yield event
    finally:
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(task, 5)


async def drain(recv, terminal):
    frames = []
    for _ in range(16):
        frame = await recv()
        frames.append(frame)
        if terminal(frame):
            return frames
    raise AssertionError("expected an SSE terminal frame")


def ended(frame):
    return frame[0] == "turn" and frame[1]["phase"] == "end"


def activities(frames):
    return [frame for frame in frames if frame[0] == "turn_activity"]


async def post(http):
    response = await http.post(BASE + "/messages", json={"client_message_id": "test-a2", "text": "核对记录", "channel": "web"})
    assert response.status_code == 200
    return response.json()["turn_id"]


@pytest.mark.parametrize("finish", ["done", "failed", "aborted", "replaced"])
async def test_real_lookup_live_only_no_private_content_or_late_completion(work_app, monkeypatch, finish):
    observed, released, handler_exited = threading.Event(), threading.Event(), threading.Event()
    actual_instrument = LookupActivity.instrument
    actual_history = lookup.history
    returned = []

    def read(db, sid, task, query, queries, limit):
        assert (sid, query) == (USER, PRIVATE_INPUT)
        observed.set()
        assert released.wait(5)
        if finish == "failed":
            raise ValueError(PRIVATE_OUTPUT)
        return actual_history(db, sid, task, query, queries, limit)

    def instrument(self, tool):
        wrapped = actual_instrument(self, tool)

        def observe_exit(*args):
            try:
                return wrapped.handler(*args)
            finally:
                handler_exited.set()

        return replace(wrapped, handler=observe_exit)

    monkeypatch.setattr(lookup, "history", read)
    monkeypatch.setattr(LookupActivity, "instrument", instrument)
    app = work_app(stream(returned=returned))
    ledger, bus = app.state.ledger, app.state.bus
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
            async with sse(app, headers=[(b"sec-fetch-site", b"same-origin")]) as recv:
                turn = await post(http)
                assert await asyncio.to_thread(observed.wait, 5)
                first = await drain(recv, lambda f: f[0] == "turn_activity")
                [(kind, payload, lines)] = activities(first)
                assert (kind, payload["phase"], payload["turn_id"]) == ("turn_activity", "begin", turn)
                assert set(payload) == {"cursor", "session_id", "channel", "epoch", "kind", "phase", "turn_id", "activity_id"}
                assert all(not line.startswith("id: ") for line in lines)
                assert PRIVATE_INPUT not in str(lines) and PRIVATE_OUTPUT not in str(lines)
                activity = payload["activity_id"]
                assert len(activity) == 32

                # A reconnection during an actual blocked lookup cannot replay its begin.
                async with sse(app) as fresh:
                    async def finish_turn():
                        if finish == "aborted":
                            res = await http.post(BASE + "/turns/abort", params={"turn_id": turn})
                            assert res.status_code == 200 and res.json()["aborted"]
                        elif finish == "replaced":
                            with ledger._tx() as db:
                                meta = db.get(S.Setting, ("turn_owner", turn))
                                meta.value = {**meta.value, "attempt": meta.value["attempt"] + 1}
                        released.set()
                        assert await asyncio.to_thread(handler_exited.wait, 5)
                        active = app.state.runner._active.get(turn)
                        if active is not None:
                            await asyncio.wait_for(asyncio.shield(active), 5)
                        if finish == "replaced":
                            # The same connection remains healthy after the stale runner exits.
                            bus.publish("heartbeat", {"ok": True})
                            bus.publish("heartbeat", {"ok": True})
                        bus.publish("runtime", {"test_cutoff": True})

                    await finish_turn()
                    def cutoff(f):
                        return f[0] == "runtime" and f[1].get("test_cutoff") is True

                    tail, reconnect = await drain(recv, cutoff), await drain(fresh, cutoff)
                    phases = [f[1]["phase"] for f in activities(tail)]
                    assert phases == ([finish] if finish in {"done", "failed"} else [])
                    assert all(f[1]["phase"] != "begin" for f in activities(reconnect))
                    assert all(f[1]["activity_id"] == activity for f in activities(tail))
                    assert not any(PRIVATE_INPUT in str(f) or PRIVATE_OUTPUT in str(f) for f in activities(tail + reconnect))
                    if finish in {"done", "failed"}:
                        assert any(ended(frame) for frame in tail)
                        assert returned[0]["is_error"] == (finish == "failed")
                    elif finish == "aborted":
                        assert not returned
                    elif finish == "replaced":
                        assert sum(f[0] == "heartbeat" for f in tail) == 2
                        assert not any(ended(f) for f in tail)
                assert not any(e.event == "turn_activity" for e in bus.after(0))
    finally:
        released.set()


@pytest.mark.parametrize("which", ["invalid", "unknown", "fake"])
async def test_nonexecuting_or_fake_actions_stay_silent(work_app, monkeypatch, which):
    def should_not_read(*_):
        raise AssertionError("unvalidated/unknown tool called a real lookup")

    if which != "fake":
        monkeypatch.setattr(lookup, "history", should_not_read)
    app = work_app(stream(fn_name="unknown" if which == "unknown" else "lookup",
                          tool_input={"queries": {"invalid": True}} if which == "invalid" else None),
                   fake=which == "fake")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
        async with sse(app) as recv:
            await post(http)
            assert not activities(await drain(recv, ended))


@pytest.mark.parametrize(("query", "cookie", "headers"), [
    ("", OWNER, ()),
    ("work_activity=true", None, ()),
    ("work_activity=true", "wrong", ()),
    ("work_activity=true", OWNER, ((b"origin", b"http://different.test"),)),
    ("work_activity=true", OWNER, ((b"sec-fetch-site", b"cross-site"),)),
    ("work_activity=true&channel=im&peer_id=test", OWNER, ()),
])
async def test_legacy_stream_receives_no_activity_without_exact_private_work_optin(work_app, query, cookie, headers):
    app = work_app(stream())
    bus = app.state.bus
    async with sse(app, query, cookie=cookie, headers=headers) as recv:
        # Runtime broadcasts prove this is a live legacy stream, not a 403/closed connection.
        bus.publish_lookup_activity("trn_" + "2" * 16, "a" * 32, "begin")
        bus.publish("runtime", {"test_cutoff": True})
        frames = await drain(recv, lambda f: f[0] == "runtime")
        assert frames[0][0] == "runtime"


async def test_valid_cloud_owner_stream_remains_available_without_lookup_activity(database, tmp_path):
    from tests.cloud_auth.test_cloud_entry import API, COOKIE, ORIGIN as CLOUD_ORIGIN, UDS, client, login, make_gateway

    gate = make_gateway(database, tmp_path)
    bus = gate.app.state.bus

    async def through_gateway(scope, receive, send):
        await gate(dict(scope, server=(UDS, None), scheme="http"), receive, send)

    try:
        async with client(gate) as browser:
            synthetic_session = await login(browser)
        async with sse(through_gateway, origin=CLOUD_ORIGIN, path=API + "/stream", cookie=None,
                       headers=[(b"cookie", f"{COOKIE}={synthetic_session}".encode())]) as recv:
            bus.publish_lookup_activity("trn_" + "2" * 16, "a" * 32, "begin")
            bus.publish("runtime", {"test_cutoff": True})
            assert (await recv())[0] == "runtime"
    finally:
        gate.app.state.ledger.dispose()


async def test_activity_read_failure_does_not_change_original_lookup(work_app, monkeypatch):
    output = []
    actual_history = lookup.history

    def unavailable(self):
        raise RuntimeError(PRIVATE_OUTPUT)

    def recorded(*args):
        output.append(args[3])
        return actual_history(*args)

    monkeypatch.setattr(LookupActivity, "_lease_deadline", unavailable)
    monkeypatch.setattr(lookup, "history", recorded)
    returned = []
    app = work_app(stream(returned=returned))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as http:
        async with sse(app) as recv:
            await post(http)
            assert not activities(await drain(recv, ended))
            assert output == [PRIVATE_INPUT] and not returned[0]["is_error"]


@pytest.mark.parametrize("scope", ["thread", "other_session", "wrong_channel", "wake", "expired", "wrong_attempt", "task_ref", "not_processing"])
async def test_exact_db_scope_and_current_lease_before_begin(work_app, scope):
    app = work_app(stream())
    ledger, bus = app.state.ledger, app.state.bus
    msg = ledger.accept_message(USER, "test-db-scope", "查", channel="web")
    assert ledger.claim_turn(msg.turn_id, "synthetic-runner")
    with ledger._tx() as db:
        row = db.get(S.Message, msg.id)
        meta = db.get(S.Setting, ("turn_owner", msg.turn_id))
        if scope == "thread":
            row.task_id = "synthetic-test-task"
        if scope == "other_session":
            row.session_id = "daily:synthetic"
        if scope == "wrong_channel":
            row.channel = "im"
        if scope == "wake":
            row.role = "wake"
        if scope == "expired":
            meta.value = {**meta.value, "lease_until": (utcnow() - timedelta(seconds=1)).isoformat()}
        if scope == "task_ref":
            row.blocks = [{"kind": "task_ref", "task_id": "test"}]
        if scope == "not_processing":
            row.status = "aborted"
    observer = LookupActivity(ledger, bus, msg.turn_id, msg.id, "synthetic-runner", 2 if scope == "wrong_attempt" else 1)
    async with sse(app) as recv:
        assert not await asyncio.to_thread(observer._emit, "a" * 32, "begin")
        bus.publish("runtime", {"test_cutoff": True})
        assert (await recv())[0] == "runtime"
