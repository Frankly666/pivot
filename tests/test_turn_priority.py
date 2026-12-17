"""Real user HTTP routes and ledger methods, only the SQL row store is synthetic."""
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

from pivot_app.actions import bind
from pivot_app.api.user import _register_chat_routes, _register_task_routes
from pivot_app.decision import Answer, Dispatch
from pivot_app.plugin import PluginRegistry
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan, publish_turn
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.inbox import take_batch
from pivot_ledger.messages import request_hash
from pivot_ledger.types import canonical_json, sha256_text, utcnow
from pivot_ledger.views import msg_to_view, snapshot

SID = "user:primary"
ROOT = Path(__file__).resolve().parents[1]
REGISTRY = PluginRegistry([ROOT / "plugins"])
MODEL = "workbuddy/hy4std"
TASK = Dispatch(plugin="research", title="样本清点", goal="请核实清单。", priority=1)
BODY = {"client_message_id": "same", "text": "核实清单。"}
API = "/api/v1/user"


class Rows(list):
    def first(self):
        return self[0] if self else None

    def all(self):
        return self


class Store(Ledger):
    """Single-session adapter without a database engine, sockets or Worker."""
    def __init__(self):
        self._release_fence = None
        self.rows = []
        self.query = None
        self.ordered = None

    def _tx(self):
        return nullcontext(self)

    readonly = _tx

    def of(self, entity):
        return Rows(r for r in self.rows if isinstance(r, entity))

    def get(self, entity, key, **kwargs):
        keys = [c.key for c in inspect(entity).primary_key]
        target = key if isinstance(key, tuple) else (key,)
        return next((r for r in self.of(entity) if tuple(getattr(r, k) for k in keys) == target), None)

    def add(self, row):
        if isinstance(row, S.Task):
            row.wake_version = 0
        self.rows.append(row)

    def flush(self):
        pass

    def execute(self, stmt, params=None):
        if "pg_advisory_xact_lock" in str(stmt):
            return Rows()
        assert [x["name"] for x in stmt.column_descriptions] == ["session_id", "task_id"]
        return Rows((m.session_id, m.task_id) for m in self.of(S.Message) if m.role == "user")

    def scalars(self, stmt):
        entity = stmt.column_descriptions[0]["entity"]
        values = stmt.compile().params
        rows = self.of(entity)
        where = str(stmt.whereclause)
        if entity is S.Message:
            if ".client_message_id =" in where:
                return Rows(m for m in rows if m.client_message_id in values.values())
            if ".turn_id =" in where and "FOR UPDATE" in str(stmt):
                return Rows(m for m in rows if m.role == "user" and m.turn_id in values.values())
            if ".role !=" in where and "DESC" in str(stmt):
                return Rows(reversed(rows))
            if ".id !=" in where:
                return Rows(m for m in rows if m.status == "pending")
            return Rows()
        if entity is S.Task:
            if self.ordered:
                self.query = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
                return self.ordered(rows, self.query)
            return Rows(t for t in rows if t.session_id == SID)
        if entity is S.Setting:
            return Rows(r for r in rows if r.namespace in values.values())
        if entity is S.Event:
            return Rows(r for r in rows if r.kind in values.values())
        assert entity in (S.Gate, S.Worker, S.Job)
        return rows


def user_api():
    store, bus = Store(), EventBus()
    runner = SimpleNamespace(schedule=lambda *_args, **_kwargs: None)
    settings = SimpleNamespace(router_model=MODEL, cloud_origin="")
    app, router = FastAPI(), APIRouter(prefix=API)
    _register_chat_routes(router, store, REGISTRY, runner, bus, settings)
    _register_task_routes(router, store, REGISTRY, bus, settings, bind(bus, store, REGISTRY), runner)
    app.include_router(router)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic.invalid")
    return store, bus, client


def task(tid, priority=2, state="queued", session=SID, age=0):
    now = utcnow() - timedelta(minutes=age)
    return S.Task(id=tid, session_id=session, state=state, priority=priority, access="readonly",
                  goal="清点", plugin="research", iteration=1, created_at=now, updated_at=now)


@pytest.mark.parametrize("priority", [0, 1, 2, 3, None])
async def test_priority_freezes_into_claim_and_new_tasks_only(priority):
    store, bus, client = user_api()
    body = {**BODY, **({"priority": priority} if priority is not None else {})}
    async with client:
        receipt = await client.post(API + "/messages", json=body)
        assert receipt.status_code == 200 and not receipt.json()["duplicate"]
        tid = receipt.json()["turn_id"]
        claimed = store.claim_turn(tid, "a")
        frozen = [b["value"] for b in claimed.message.blocks if b["kind"] == "priority"]
        assert frozen == ([priority] if priority is not None else [])
        # Reclaim from the stored message after a lease expiry, not from the request.
        store.get(S.Setting, ("turn_owner", tid)).value["lease_until"] = (utcnow() - timedelta(minutes=1)).isoformat()
        claimed = store.claim_turn(tid, "b")
        assert claimed.attempt == 2
        decision = Answer(text="ignored", dispatches=[TASK, TASK.model_copy(update={"priority": 3, "after_task": "@1"})])
        plan = make_plan(tid, claimed.owner, claimed.attempt, decision, REGISTRY, ledger=store, message=claimed.message)
        expected = [priority] * 2 if priority is not None else [1, 3]
        assert [e.task.priority for e in plan.effects] == expected
        pub = store.commit_turn(plan)
        publish_turn(bus, SID, "web", tid, pub)
        assert [x["priority"] for x in pub.tasks] == expected
        assert pub.tasks[1]["after_task_id"] == pub.tasks[0]["id"] and not store.of(S.Job)
        assert [e.data["task"]["priority"] for e in bus.after(0) if e.event == "task"] == expected
        before = bus.cursor
        publish_turn(bus, SID, "web", tid, store.commit_turn(plan))
        retry = await client.post(API + "/messages", json=body)
        assert retry.status_code == 200 and retry.json()["duplicate"] and retry.json()["turn_id"] == tid
        changed = await client.post(API + "/messages", json={**BODY, "priority": 3 if priority != 3 else 0})
        assert changed.status_code == 409 and bus.cursor == before and len(store.of(S.Task)) == 2
        again = (await client.get(API + "/snapshot")).json()
        assert [row["priority"] for row in again["tasks"]] == expected
        assert not any(b["kind"] == "priority" for b in again["messages"][-1]["blocks"])


async def test_invalid_values_rejected_at_both_routes_and_ledger():
    store, bus, client = user_api()
    store.add(task("one"))
    async with client:
        for value in [-1, 4, True, False, 1.0, "0", {}, []]:
            assert (await client.post(API + "/messages", json={**BODY, "priority": value})).status_code == 422
            assert (await client.post(API + "/tasks/one/priority", json={"priority": value})).status_code == 422
            with pytest.raises(LedgerError):
                store.accept_message(SID, "a", "test", channel="web", priority=value)
            with pytest.raises(LedgerError):
                store.set_priority("abc", "one", value)
        for extra in [{"priority": 0, "task_ref": "one"}, {"blocks": [{"kind": "priority", "value": 0}]}]:
            assert (await client.post(API + "/messages", json={**BODY, **extra})).status_code == 422
        with pytest.raises(LedgerError):
            store.accept_message("daily:thread", "a", "test", channel="web", priority=0)
        assert store.get(S.Task, "one").priority == 2 and not store.of(S.Message) and bus.cursor == 0


def test_legacy_hash_is_unchanged_and_different_explicit_selections_cannot_batch():
    assert request_hash("x", None, []) == sha256_text(canonical_json({"text": "x", "task_ref": None, "attachments": []}))
    assert request_hash("x", None, [], MODEL) == sha256_text(canonical_json(["x", None, [], MODEL]))
    store = Store()
    for i, priority in enumerate([0, 1, None]):
        store.accept_message(SID, str(i), str(i), channel="web", priority=priority)
    first, second, last = store.of(S.Message)
    first.status = "processing"
    assert take_batch(store, first, msg_to_view(first))[1] == []
    second.status = "processing"
    assert take_batch(store, second, msg_to_view(second))[1] == []
    assert all(b["kind"] != "priority" for b in last.blocks)
    default = TASK.model_copy(update={"priority": 2})
    plan = make_plan("t", "x", 1, default, REGISTRY, ledger=store, message=msg_to_view(last))
    assert plan.effects[0].task.priority == 2


async def test_card_priority_is_owned_scoped_idempotent_and_published_once():
    store, bus, client = user_api()
    for row in (task("a", state="working"), task("b", state="waiting"), task("c", session="other")):
        store.add(row)
    async with client:
        async def apply(tid, value, cmd="once"):
            return await client.post(API + f"/tasks/{tid}/priority", json={"priority": value},
                                     headers={"X-Command-Id": cmd})
        first = await apply("a", 0)
        assert first.status_code == 200 and first.json()["priority"] == 0 and first.json()["state"] == "working"
        assert (await apply("c", 0)).status_code == 404
        assert (await apply("b", 0)).status_code == 409
        assert (await apply("a", 3)).status_code == 409
        assert (await apply("a", 0)).json()["priority"] == 0 and bus.cursor == 1
        assert (await apply("a", 2, "new")).json()["priority"] == 2
        assert (await apply("a", 0)).json()["priority"] == 2 and bus.cursor == 2
        assert (await apply("b", 1, "waiting")).json()["state"] == "waiting"
        assert store.get(S.Task, "c").priority == 2 and not store.of(S.Job)


def window_rows(rows, query):
    """Verify emitted PostgreSQL ordering/bounds; emulate these only, with no database."""
    sql = " ".join(query.split())
    assert sql.count("tasks.session_id = 'user:primary'") == 3
    assert sql.count("LIMIT 50") == 2
    active = "('queued', 'working', 'waiting')"
    assert f"tasks.state IN {active} ORDER BY tasks.priority, tasks.updated_at DESC, tasks.id LIMIT 50" in sql
    assert f"tasks.state NOT IN {active}) ORDER BY tasks.updated_at DESC, tasks.id LIMIT 50" in sql
    assert sql.endswith(f"ORDER BY CASE WHEN (tasks.state IN {active}) THEN tasks.priority ELSE 4 END,"
                        " tasks.updated_at DESC, tasks.id")
    visible = [r for r in rows if r.session_id == SID]
    live = [r for r in visible if r.state in ("queued", "working", "waiting")]
    done = [r for r in visible if r not in live]
    recent = lambda row: (-row.updated_at.timestamp(), row.id)
    return Rows(sorted(live, key=lambda r: (r.priority, *recent(r)))[:50] + sorted(done, key=recent)[:50])


def test_snapshot_reserves_separate_active_and_terminal_windows_before_truncation():
    store = Store()
    store.ordered = window_rows
    for i in range(80):
        store.add(task(f"active-{i}", priority=2, age=i))
        store.add(task(f"past-{i}", priority=i % 4, state=("failed", "cancelled", "done")[i % 3], age=i))
    store.add(task("old-important", priority=1, state="waiting", age=100))
    store.add(task("old-urgent", priority=0, state="working", age=120))
    store.add(task("foreign", priority=0, session="other"))
    ids = [r["id"] for r in snapshot(store, SID)["tasks"]]
    assert ids[:2] == ["old-urgent", "old-important"]
    assert ids[2:50] == [f"active-{i}" for i in range(48)]
    assert ids[50:] == [f"past-{i}" for i in range(50)]
    stamp = utcnow()
    for i in reversed(range(65)):
        row = task(f"urgent-{i:02d}", priority=0)
        row.updated_at = stamp
        store.add(row)
    ids = [r["id"] for r in snapshot(store, SID)["tasks"]]
    assert ids[:50] == [f"urgent-{i:02d}" for i in range(50)]
    assert ids[50:] == [f"past-{i}" for i in range(50)]


async def test_null_and_omitted_are_identical_but_differ_from_zero_and_worker_model_changes():
    store, bus, client = user_api()
    async with client:
        explicit = {**BODY, "worker_model": MODEL}
        first = await client.post(API + "/messages", json=explicit)
        assert first.status_code == 200
        same = await client.post(API + "/messages", json={**explicit, "priority": None})
        assert same.json()["duplicate"]
        for changes in ({"priority": 0}, {"worker_model": "workbuddy/hy4flash"}, {"text": "changed"}):
            assert (await client.post(API + "/messages", json={**explicit, **changes})).status_code == 409
        assert bus.cursor == 1 and len(store.of(S.Message)) == 1


async def test_full_synthetic_asgi_runner_priority_survives_worker_selection_and_sse():
    import asyncio
    import json
    from pivot_ai import StreamEvent
    from pivot_app.runner import TurnRunner

    async def stream(*_args):
        yield StreamEvent(kind="text_delta", text=TASK.model_dump_json())
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    store, bus = Store(), EventBus()
    settings = SimpleNamespace(root_dir=ROOT, attachments_dir=None, router_model=MODEL, cloud_origin="", use_fake_router=False)
    runner = TurnRunner(store, REGISTRY, bus, settings, stream_fn=stream, catalog=SimpleNamespace())
    runner.claim_next = lambda sid: None
    app, router = FastAPI(), APIRouter(prefix=API)
    _register_chat_routes(router, store, REGISTRY, runner, bus, settings)
    app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic.invalid") as web:
        body = {**BODY, "priority": 0, "worker_model": "workbuddy/hy4flash"}
        response = await web.post(API + "/messages", json=body)
        tid = response.json()["turn_id"]
        published = await asyncio.wait_for(runner._active[tid], timeout=5)
        assert published.status == "done" and len(published.tasks) == 1
        row, = store.of(S.Task)
        assert row.priority == row.dispatch_spec["priority"] == 0
        assert row.dispatch_spec["model"] == "workbuddy/hy4flash"
        events = (await web.get(API + "/stream?once=true")).text
        frames = [json.loads(line[6:]) for line in events.splitlines() if line.startswith("data: ")]
        assert [f["task"]["priority"] for f in frames if "task" in f] == [0]
        before = bus.cursor
        assert (await web.post(API + "/messages", json=body)).json()["duplicate"]
        assert bus.cursor == before and not store.of(S.Job)
        assert (await web.get(API + "/snapshot")).json()["tasks"][0]["priority"] == 0


def test_explicit_priority_never_rewrites_continued_tasks_or_direct_answers():
    store = Store()
    existing = task("prior", priority=3)
    existing.dispatch_spec = {"goal": "原始核对任务"}
    store.add(existing)
    message = store.accept_message(SID, "current", "请补充范围。", channel="web", priority=0)
    decision = TASK.model_copy(update={"continue_task": existing.id})
    plan = make_plan("t", "x", 1, decision, REGISTRY, ledger=store, message=message)
    assert [effect.kind for effect in plan.effects] == ["forward"] and existing.priority == 3
    direct = make_plan("t", "x", 1, Answer(text="收到"), REGISTRY, ledger=store, message=message)
    assert direct.reply == "收到" and not direct.effects


@pytest.mark.parametrize("priority", [None, 0, 1, 2, 3])
@pytest.mark.parametrize("worker_model", [None, "", MODEL, "workbuddy/hy4flash"])
async def test_composer_choices_survive_handoff_and_card_edits(priority, worker_model):
    """Omitting a model inherits a preference; an explicit empty string bypasses it."""
    from pivot_ledger.jobs import spawn

    store, bus, client = user_api()
    flash = "workbuddy/hy4flash"
    preference = S.Setting(namespace="preference", key="model.worker", value={"value": flash}, updated_at=utcnow())
    profile = S.Setting(namespace="executor", key="claude-code", value={"model": MODEL}, updated_at=utcnow())
    store.add(preference)
    store.add(profile)
    body = {**BODY}
    if worker_model is not None:
        body["worker_model"] = worker_model
    if priority is not None:
        body["priority"] = priority
    expected = flash if worker_model is None else worker_model or MODEL
    level = TASK.priority if priority is None else priority
    async with client:
        receipt = await client.post(API + "/messages", json=body)
        assert receipt.status_code == 200
        tid = receipt.json()["turn_id"]
        preference.value = {"value": MODEL}
        claim = store.claim_turn(tid, "owner")
        plan = make_plan(tid, claim.owner, claim.attempt, TASK, REGISTRY, ledger=store, message=claim.message)
        store.commit_turn(plan)
        card, = store.of(S.Task)
        assert card.priority == level and card.model_policy["model"] == expected
        cursor = bus.cursor
        assert (await client.post(API + "/messages", json=body)).json()["duplicate"]
        other = MODEL if worker_model != MODEL else flash
        assert (await client.post(API + "/messages", json={**body, "worker_model": other})).status_code == 409
        assert bus.cursor == cursor

        # Editing an existing card must not replace its pending job or re-read model settings.
        profile.value = {"model": flash}
        item = {"step_id": "count", "goal": "核实清单", "role_label": "reader"}
        job = spawn(store, card, item, tid, 0)
        envelope = dict(job.envelope)
        assert envelope["model"] == expected and envelope["executor"] == "claude-code"
        changed = await client.post(API + f"/tasks/{card.id}/priority", json={"priority": (level + 1) % 4})
        assert changed.status_code == 200 and changed.json()["priority"] == (level + 1) % 4
        assert store.of(S.Job) == [job] and job.state == "pending" and job.envelope == envelope
