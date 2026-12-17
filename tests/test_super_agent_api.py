"""Private CLI boundary through the real ASGI handlers, compiler, ledger and bus.
In-memory rows stand in for SQL. No database, sockets, credentials or model calls.
"""
import asyncio
import os
from contextlib import contextmanager
from dataclasses import replace
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import pytest

from pivot_app.api.super_agent import create_api, listen
from pivot_app.settings import AppSettings, SuperAgentPort
from pivot_app.sse import EventBus
from pivot_ledger import schema as S
from pivot_ledger.types import sha256_text
from tests.test_turn_priority import MODEL, REGISTRY, ROOT, SID, Rows, Store

ID = "12345678-1234-4000-8123-123456789abc"
CONFIG = SuperAgentPort("demo", "q" * 43, "s" * 43, 19762)
POST = "/v1/dispatch"
GET = "/v1/requests/" + ID
GOAL = "只依据这些合成资料，列出方案 A 和方案 B 的取舍。"
BODY = {"request_id": ID, "goal": GOAL, "confirm_sha256": sha256_text(GOAL)}
READ = {"Authorization": "Bearer " + CONFIG.query_token}
SEND = {"Authorization": "Bearer " + CONFIG.dispatch_token}


class Memory(Store):
    def __init__(self):
        super().__init__()
        self.lock = RLock()
        self.commits = 0
        self.locks = 0

    @contextmanager
    def _tx(self):
        with self.lock:
            rows = self.rows.copy()
            try:
                yield self
                self.commits += 1
            except Exception:
                self.rows = rows
                raise

    def execute(self, stmt, params=None):
        if "pg_advisory_xact_lock" in str(stmt):
            self.locks += 1
        return super().execute(stmt, params)

    def scalars(self, stmt):
        col = stmt.column_descriptions[0]
        if col["entity"] is S.Job and col["name"] == "state":
            p = stmt.compile().params
            return Rows(j.state for j in self.of(S.Job) if j.task_id == p["task_id_1"]
                        and j.iteration == p["iteration_1"] and j.state in p["state_1"])
        return super().scalars(stmt)


def state(conf=CONFIG):
    return SimpleNamespace(ledger=Memory(), plugins=REGISTRY, bus=EventBus(),
        settings=AppSettings(ROOT, "", "", "", "", MODEL, False, super_agent=conf))


def client(runtime, peer="127.0.0.1"):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=create_api(runtime), client=(peer, 51091)),
        base_url="http://127.0.0.1:" + str(runtime.settings.super_agent.port))


@patch.dict(os.environ, {}, clear=True)
def test_default_off_and_invalid_configuration():
    assert SuperAgentPort.from_env() is None
    with pytest.raises(ValueError):
        create_api(state(None))
    os.environ["PIVOT_SUPER_AGENT_ENABLED"] = "1"
    with pytest.raises(ValueError):
        SuperAgentPort.from_env()
    assert CONFIG.query_token not in repr(CONFIG) and CONFIG.dispatch_token not in repr(CONFIG)
    for mutation in [{"query_token": ""}, {"caller": "x:y"}, {"query_token": CONFIG.dispatch_token},
                     {"port": 80}, {"port": True}, {"port": 8441}, {"port": 65536}, {"port": "http://lab.invalid"}]:
        with pytest.raises(ValueError):
            replace(CONFIG, **mutation)
    for mutation in [{"admin_token": CONFIG.dispatch_token}, {"port": CONFIG.port}]:
        with pytest.raises(ValueError):
            replace(state().settings, **mutation)


async def test_listener_only_binds_the_port_and_releases_it():
    vm = SimpleNamespace(state=state())
    fake = Mock()
    class Child:
        def __init__(self, config):
            assert config.host == "127.0.0.1" and not config.proxy_headers
            assert not config.access_log and config.lifespan == "off" and config.ws == "none"
            self.started = self.should_exit = False

        async def serve(self, sockets):
            assert sockets == [fake]
            self.started = True
            while not self.should_exit:
                await asyncio.sleep(.001)

    with patch("pivot_app.api.super_agent.socket") as module, patch("pivot_app.api.super_agent._LocalServer", Child):
        module.socket.return_value.__enter__.return_value = fake
        async with listen(vm):
            fake.bind.assert_called_once_with(("127.0.0.1", CONFIG.port))
        module.socket.return_value.__exit__.assert_called_once()
        fake.bind.side_effect = OSError("occupied")
        async with listen(vm):
            assert fake.bind.call_count == 2  # no retry, no falling back to other ports


async def test_only_explicit_local_parties_and_two_routes():
    runtime = state()
    async with client(runtime) as c:
        for other in ({}, READ, {"Authorization": "Bearer invalid"}):
            assert (await c.post(POST, headers=other, json=BODY)).status_code == 401
        assert (await c.get(GET, headers=SEND)).status_code == 401
        for key in ("origin", "referer", "cookie", "x-forwarded-port", "host", "forwarded", "sec-fetch-site"):
            assert (await c.post(POST, headers={**SEND, key: "other"}, json=BODY)).status_code == 403
        for path in ("/docs", "/openapi.json", "/api/v1/user/tasks", GET + "/", "/v1/requests/not-a-key"):
            assert (await c.get(path, headers=READ)).status_code == 404
        assert (await c.get(GET + "?session_id=other", headers=READ)).status_code == 403
    async with client(runtime, "192.0.2.5") as c:
        assert (await c.post(POST, headers=SEND, json=BODY)).status_code == 403
    assert not runtime.ledger.rows and runtime.ledger.commits == 0


async def test_body_is_exact_and_never_echoed():
    runtime = state()
    async with client(runtime) as c:
        for key in ("url", "command", "after_task", "plugin", "priority", "shell", "equipment", "session",
                    "task_ref", "model", "worker", "approve", "repo", "channel", "callback", "path"):
            r = await c.post(POST, json={**BODY, key: GOAL}, headers=SEND)
            assert r.status_code == 422 and GOAL not in r.text
        for goal in (" \t\n", "a" * 4001, "a\u202etest", "password: synthetic", "a\x00b",
                     CONFIG.query_token, "text: " + CONFIG.dispatch_token):
            r = await c.post(POST, headers=SEND, json={**BODY, "goal":goal, "confirm_sha256":sha256_text(goal)})
            assert r.status_code == 422 and goal not in r.text
        for payload in ({**BODY, "goal": "changed"}, {"goal": GOAL}, {**BODY, "request_id": ID.upper()}):
            r = await c.post(POST, headers=SEND, json=payload)
            assert r.status_code == 422 and GOAL not in r.text
        assert (await c.post(POST, headers=SEND, content="x")).status_code == 415
        assert (await c.post(POST, headers=SEND, json={"goal":"a"*25000})).status_code == 413
        for raw in [b'{"goal":"first","goal":"last"}', b"\xff", b"{}", b"[" * 1500]:
            assert (await c.post(POST, headers={**SEND, "content-type":"application/json"}, content=raw)).status_code == 422
    assert not runtime.ledger.rows and not runtime.bus.cursor


async def test_create_once_visible_on_board_commit_then_publish():
    runtime = state()
    db = runtime.ledger
    history = []
    def observe(*args, **kwargs):
        history.append((db.commits, args, kwargs))
    async with client(runtime) as c, asyncio.timeout(5):
        with patch.object(runtime.bus, "publish", side_effect=observe):
            results = await asyncio.gather(*(c.post(POST, json=BODY, headers=SEND) for _ in range(4)))
        assert sorted(r.status_code for r in results) == [200, 200, 200, 201]
        assert len(history) == 1 and history[0][0] >= 1 and db.locks == 4
        assert history[0][1][0] == "task" and history[0][2] == {"session_id":SID, "channel":"web"}
        card, = db.of(S.Task)
        assert card.wake_version == 1 and card.phase == "planning" and card.state == "queued"
        assert card.access == "readonly" and card.session_id == SID and card.repo is None
        assert card.dispatch_spec["request"] == card.dispatch_spec["goal"] == GOAL
        assert card.dispatch_spec["coordinated"] and card.dispatch_spec["timeout_s"] == 900
        assert history[0][1][1]["task"]["id"] == card.id
        assert not db.of(S.Job) and not db.of(S.Message) and not db.of(S.Gate)
        assert len(db.of(S.Idempotency)) == 1 and GOAL not in str(db.of(S.Idempotency)[0].result)
        for r in results:
            assert GOAL not in r.text and r.json()["task_id"] == card.id
            assert r.json()["duplicate"] == (r.status_code == 200)
        conflict = {**BODY, "goal":"other", "confirm_sha256":sha256_text("other")}
        assert (await c.post(POST, headers=SEND, json=conflict)).status_code == 409
        assert len(db.of(S.Task)) == 1
        assert (await c.get(GET, headers=READ)).headers["cache-control"] == "private, no-store"


async def test_scoped_replays_and_opaque_superseded_round():
    runtime = state()
    async with client(runtime) as c:
        assert (await c.post(POST, headers=SEND, json=BODY)).status_code == 201
        card, = runtime.ledger.of(S.Task)
        card.state,card.phase,card.latest_result = "done", "private instructions", "secret report"
        r = await c.get(GET, headers=READ)
        assert r.json()["state"] == "done" and r.json()["phase"] is None
        assert card.phase not in r.text and card.latest_result not in r.text
        original = runtime.settings
        runtime.settings = replace(original, super_agent=replace(CONFIG, caller="other"))
        async with client(runtime) as other:
            assert (await other.get(GET, headers=READ)).status_code == 404
        runtime.settings = replace(original, super_agent=replace(CONFIG, query_token="z" * 44))
        async with client(runtime) as rotated:
            assert (await rotated.get(GET, headers=READ)).status_code == 401
            assert (await rotated.get(GET, headers={"Authorization":"Bearer " + "z" * 44})).status_code == 200
        runtime.settings = original
        card.session_id = "other"
        assert (await c.get(GET, headers=READ)).status_code == 404
        card.session_id,card.iteration = SID,2
        result = (await c.get(GET, headers=READ)).json()
        assert result == dict(request_id=ID, task_id=card.id, state="superseded", phase=None,
                              updated_at=None, needs_attention=None)


async def test_no_hidden_fallback_when_paused_or_denied():
    for key, value, status in [("paused", {"paused": True},409), ("policy", {"allowed_access":[]},403)]:
        runtime = state()
        runtime.ledger.add(S.Setting(namespace="runtime", key=key, value=value))
        async with client(runtime) as c:
            assert (await c.post(POST, headers=SEND, json=BODY)).status_code == status
            assert not runtime.ledger.of(S.Task) and not runtime.bus.cursor
    runtime = state()
    runtime.plugins = Mock(get=Mock(return_value=None))
    async with client(runtime) as c:
        assert (await c.post(POST, headers=SEND, json=BODY)).status_code == 409


async def test_fixed_template_and_full_confirmed_text(tmp_path):
    runtime = state()
    goal = "\t\n" + "分" * 3997 + " "
    body = {**BODY, "goal":goal, "confirm_sha256":sha256_text(goal)}
    async with client(runtime) as c:
        original = runtime.settings
        runtime.settings = replace(original, root_dir=tmp_path)
        assert (await c.post(POST, headers=SEND, json=body)).status_code == 409
        runtime.settings = original
        assert (await c.post(POST, headers=SEND, json=body)).status_code == 201
        task, = runtime.ledger.of(S.Task)
        assert task.plugin == "research" and task.dispatch_spec["request"] == task.dispatch_spec["goal"] == goal
