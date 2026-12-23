"""Owner API and real PostgreSQL verification, including recovery and competing schedulers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from pivot_app import AppSettings, create_app
from pivot_app.api.schedules import OWNER
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.schedule_schema import Plan, Run, installed
from pivot_ledger.schedules import ScheduleStore
from tests.test_schedules_clock import START, rule

HOST = "http://127.0.0.1:19623"
BASE = "/api/v1/user/schedules"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def store(database):
    ledger = Ledger(database)
    test = ScheduleStore(ledger, OWNER, lambda: START)
    yield test
    ledger.dispose()


def create(store, draft=None):
    return store.command("create", uuid4(), draft=draft or rule())


def action(store, plan, verb, rid=None, **kw):
    return store.command(verb, rid or uuid4(), version=plan["version"], plan_id=plan["id"], **kw)


def card(db, key, state="working", session=OWNER, repo="project", blocker=None):
    db.add(S.Task(id=key, session_id=session, state=state, plugin="research", access="readonly", goal="test",
                  repo=repo, blocker=blocker, created_at=START, updated_at=START))


def race(n, fn):
    barrier = Barrier(n)
    def together(i):
        barrier.wait(timeout=10)
        return fn(i)
    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(together, range(n)))


def test_first_install_replay_restart_and_sweep_concurrency(store, database):
    with store.ledger.readonly() as db:
        assert not installed(db)
    assert not store.list() and not store.tick()
    assert len(store.preview(rule())) == 3
    with store.ledger.readonly() as db:
        assert not installed(db)
    commands = [uuid4(), uuid4()]
    results = race(6, lambda i: store.command("create", commands[i % 2], draft=rule()))
    assert len({row["id"] for row in results}) == len(store.list()) == 2
    with store.ledger.readonly() as db:
        assert installed(db)
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0005"
    with pytest.raises(LedgerError, match="编号"):
        store.command("create", commands[0], draft=rule(body="修改"))
    now = START + timedelta(minutes=48)
    restarted = ScheduleStore(Ledger(database), OWNER, lambda: now)
    try:
        store.clock = lambda: now
        assert sum(race(8, lambda i: (restarted if i % 2 else store).tick())) == 2
        for view in restarted.list():
            assert view["next_run_at"] == START + timedelta(hours=1)
            assert view["last_run"]["scheduled_at"] == (START + timedelta(minutes=45)).isoformat()
            assert view["unread_count"] == 1
            assert len(restarted.history(view["id"])["items"]) == 1
        assert not restarted.tick()
    finally:
        restarted.ledger.dispose()


def test_rollback_before_install_and_after_run(store):
    from pivot_ledger import schedules
    def interrupt(operation):
        # Real SQL error *after* PostgreSQL receives our inserts, before commit.
        def abort(db, _):
            db.execute(text("SELECT 1/0"))
        event.listen(store.ledger._Session, "after_flush", abort)
        try:
            with pytest.raises(SQLAlchemyError) as failed:
                operation()
            assert failed.value.orig.sqlstate == "22012"
        finally:
            event.remove(store.ledger._Session, "after_flush", abort)
    interrupt(lambda: create(store))
    with store.ledger.readonly() as db:
        assert not installed(db)
        assert not db.scalar(select(func.count()).select_from(S.Idempotency))
    with pytest.raises(SQLAlchemyError) as denied:
        with store.ledger._tx() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            schedules.ensure_installed(db)
    assert denied.value.orig.sqlstate == "25006"
    with store.ledger.readonly() as db:
        assert not installed(db)
    original = create(store)
    store.clock = lambda: original["next_run_at"]
    interrupt(store.tick)
    assert store.list() == [original] and not store.history(original["id"])["items"]
    assert store.tick() and not store.tick()


def test_pause_resume_skip_archive_and_concurrent_edit(store):
    plan = create(store)
    req = uuid4()
    paused = action(store, plan, "pause", req)
    assert paused["state"] == "paused" and not paused["next_run_at"]
    assert action(store, plan, "pause", req) == paused
    with pytest.raises(LedgerError):
        action(store, plan, "archive", req)
    with pytest.raises(LedgerError):
        action(store, plan, "edit", draft=rule(title="过时修改"))
    store.clock = lambda: START + timedelta(days=3)
    assert not store.tick()
    manual = action(store, paused, "run")
    assert manual["state"] == "paused" and manual["unread_count"] == 1
    resumed = action(store, manual, "resume")
    assert resumed["next_run_at"] == store.clock() + timedelta(minutes=15)
    skipped = action(store, resumed, "skip")
    assert skipped["last_run"]["status"] == "skipped" and skipped["unread_count"] == 1
    assert skipped["next_run_at"] == resumed["next_run_at"] + timedelta(minutes=15)
    store.clock = lambda: skipped["next_run_at"]
    def change(i):
        if i:
            return store.tick()
        try:
            action(store, skipped, "edit", draft=rule(dict(type="daily", at="09:30")))
            return True
        except LedgerError as exc:
            assert exc.code == "revision"
            return False
    assert sum(race(2, change)) == 1
    archived = action(store, store.list()[0], "archive")
    assert archived["state"] == "archived" and not archived["next_run_at"]
    with pytest.raises(LedgerError):
        action(store, archived, "resume")
    assert store.history(plan["id"])["items"]


def test_pagination_read_watermark_and_global_pause(store):
    plan = create(store)
    store.ledger.set_runtime("stop", paused=True)
    store.clock = lambda: START + timedelta(minutes=15)
    assert not store.tick()
    with pytest.raises(LedgerError):
        action(store, plan, "run")
    store.ledger.set_runtime("start", paused=False)
    req = uuid4()
    manual = action(store, plan, "run", req)
    assert action(store, plan, "run", req) == manual
    assert manual["next_run_at"] == plan["next_run_at"] and store.tick()
    assert store.list()[0]["unread_count"] == 2
    stale_read = action(store, manual, "read", through_run_id=int(manual["last_run"]["id"]))
    assert stale_read["unread_count"] == 1
    for index in range(50):
        store.clock = lambda: START + timedelta(minutes=30 + index * 15)
        assert store.tick()
    rows = store.history(plan["id"])
    assert rows["has_more"] and len(rows["items"]) == 50
    more = store.history(plan["id"], int(rows["items"][-1]["id"]))
    assert not more["has_more"] and len(more["items"]) == 2
    assert store.list()[0]["unread_count"] == 51
    other = ScheduleStore(store.ledger, "other")
    assert not other.list() and other.unread() == 0 and store.unread() == 51
    with pytest.raises(LedgerError):
        other.history(plan["id"])
    with pytest.raises(LedgerError):
        action(other, store.list()[0], "archive")


def test_owner_tasks_inspect_only_no_inbox_or_gate_mutations(store):
    with store.ledger._tx() as db:
        card(db, "before", "failed")
        card(db, "active")
        card(db, "old_gate")
        card(db, "stranger", session="other", repo="other_project")
        card(db, "another", repo="other_repo")
        db.add(S.Session(session_id=OWNER, channel="web", focus_task_id="active", created_at=START, updated_at=START))
    def inspect(**kwargs):
        return rule(kind="inspect", body="", **kwargs)
    for foreign in (dict(task_id="stranger"), dict(repo="other_project")):
        with pytest.raises(LedgerError):
            create(store, inspect(watch="failed", **foreign))
    plan = create(store, inspect(watch="failed", repo="project"))
    baseline = action(store, plan, "run")
    assert not baseline["unread_count"] and "基线" in baseline["last_run"]["summary"]
    with store.ledger._tx() as db:
        for key in ("active", "stranger", "another"):
            db.get(S.Task, key).state = "failed"
    changed = action(store, baseline, "run")
    assert changed["unread_count"] == 1 and changed["last_run"]["task_ids"] == ["active"]
    repeat = action(store, changed, "run")
    assert repeat["unread_count"] == 1 and not repeat["last_run"]["notified"]
    waiting = action(store, repeat, "edit", draft=inspect(watch="waiting"))
    waiting = action(store, waiting, "run")
    with store.ledger._tx() as db:
        card(db, "blocked", blocker="需要新证据")
        card(db, "waiting", state="waiting")
        for key in ("old_gate", "active"):
            db.add(S.Gate(id="gate_" + key, session_id=OWNER, task_id=key, kind="approval", state="open", created_at=START))
    changes = action(store, waiting, "run")
    assert changes["last_run"]["task_ids"] == ["blocked", "old_gate", "waiting"]
    with store.ledger.readonly() as db:
        assert db.get(S.Session, OWNER).focus_task_id == "active"
        assert db.scalar(select(func.count()).select_from(S.Task)) == 7
        assert db.scalar(select(func.count()).select_from(S.Gate).where(S.Gate.state == "open")) == 2
        for cls in (S.Message, S.Job, S.Event):
            assert db.scalar(select(func.count()).select_from(cls)) == 0


def test_read_failure_preserves_checkpoint_and_deduplicates(store):
    with store.ledger._tx() as db:
        card(db, "a")
    draft = rule(kind="inspect", body="", task_id="a", watch="status")
    first = action(store, create(store, draft), "run")
    with store.ledger._tx() as db:
        db.get(S.Task, "a").session_id = "other"
    failure = action(store, first, "run")
    assert failure["last_run"]["status"] == "failed" and failure["unread_count"] == 1
    repeat = action(store, failure, "run")
    assert not repeat["last_run"]["notified"] and repeat["unread_count"] == 1
    with store.ledger._tx() as db:
        task = db.get(S.Task, "a")
        task.session_id, task.state = OWNER, "done"
    fresh = action(store, repeat, "run")
    assert fresh["unread_count"] == 2 and "执行中 → 已完成" in fresh["last_run"]["summary"]


def private_app(database):
    return create_app(AppSettings(ROOT, database, "", "", "", "", True, terminal_cookie="a" * 40, port=19623))


async def test_private_owner_web_no_reflection_and_replay(database):
    import asyncio
    app = private_app(database)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as web:
            assert (await web.get(BASE)).status_code == 403
            assert (await web.get(BASE + "/unread")).status_code == 403
            web.cookies.set("pivot_owner", app.state.settings.terminal_cookie)
            assert (await web.get(BASE + "/unread")).json() == {"unread_count": 0}
            draft = rule().model_dump(mode="json", exclude_none=True)
            body = dict(request_id=str(uuid4()), draft=draft)
            for headers in ({}, {"Origin": "https://example.test"}, {"Origin": HOST, "X-Forwarded-Port": "8445"}):
                assert (await web.post(BASE, json=body, headers=headers)).status_code == 403
            web.headers["Origin"] = HOST
            response = await web.get(BASE)
            assert response.status_code == 200 and response.json()["items"] == []
            assert "no-store" in response.headers["cache-control"]
            assert len((await web.post(BASE + "/preview", json=draft)).json()["next_runs"]) == 3
            rejected = await web.post(BASE, json={**body, "private": "do-not-echo"})
            assert rejected.status_code == 422 and "do-not-echo" not in rejected.text
            def readonly(db, tx, conn):
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            event.listen(app.state.ledger._Session, "after_begin", readonly)
            try:
                response = await web.post(BASE, json=body)
                assert response.status_code == 503 and "CREATE TABLE" not in response.text
            finally:
                event.remove(app.state.ledger._Session, "after_begin", readonly)
            with app.state.ledger.readonly() as db:
                assert not installed(db)
            other = dict(request_id=str(uuid4()), draft=draft)
            posts = await asyncio.gather(*(web.post(BASE, json=data) for data in (body, other, body, other)))
            assert [p.status_code for p in posts] == [200] * 4
            assert posts[0].json() == posts[2].json() != posts[1].json() == posts[3].json()
            url = BASE + "/" + posts[0].json()["id"]
            command = dict(request_id=str(uuid4()), version=1)
            assert (await web.post(url + "/read", json=command)).status_code == 422
            run = await web.post(url + "/run", json=command)
            assert run.status_code == 200 and run.json()["unread_count"] == 1
            assert (await web.post(url + "/run", json=command)).json() == run.json()
            with app.state.ledger.readonly() as db:
                assert db.scalar(select(func.count()).select_from(Plan)) == 2
                assert db.scalar(select(func.count()).select_from(Run)) == 1
            single = (await web.get(url + "/runs")).json()
            assert single["items"] == [run.json()["last_run"]] and not single["has_more"]
            summary = await web.get(BASE + "/unread")
            assert summary.json() == {"unread_count": 1} and "no-store" in summary.headers["cache-control"]
            version = run.json()["version"]
            payload = dict(request_id=str(uuid4()), version=version, through_run_id=single["items"][0]["id"])
            assert (await web.post(url + "/read", json=payload)).json()["unread_count"] == 0
            assert (await web.get(BASE + "/unread")).json() == {"unread_count": 0}
            payload = dict(request_id=str(uuid4()), version=version, draft=dict(draft, title="复查"))
            assert (await web.put(url, json=payload)).json()["draft"]["title"] == "复查"
            assert (await web.put(url, json=dict(payload, request_id=str(uuid4())))).status_code == 409
    finally:
        app.state.ledger.dispose()


async def test_startup_without_browser_late_once(database):
    import asyncio
    from datetime import UTC, datetime
    app = private_app(database)
    due = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=3)
    previous = ScheduleStore(app.state.ledger, OWNER, lambda: due - timedelta(minutes=1))
    create(previous, rule(dict(type="once", at=due.strftime("%Y-%m-%dT%H:%M")), timezone="UTC"))
    async with app.router.lifespan_context(app):
        for _ in range(50):
            await asyncio.sleep(.05)
            view = previous.list()[0]
            if view["state"] == "completed":
                break
        assert view["state"] == "completed" and view["unread_count"] == 1
        assert view["last_run"]["trigger"] == "scheduled" and view["last_run"]["summary"] == "复核"
        assert len(previous.history(view["id"])["items"]) == 1


def test_inspection_needs_two_samples_until_baselined(store):
    check = rule(kind="inspect", watch="waiting", body="")
    short = rule(kind="inspect", watch="waiting", body="", end_at=START + timedelta(minutes=16))
    assert len(store.preview(short)) == 1
    with pytest.raises(LedgerError, match="至少"):
        create(store, short)
    active = create(store, check)
    with pytest.raises(LedgerError, match="至少"):
        action(store, active, "edit", draft=short)
    sampled = action(store, active, "run")
    assert action(store, sampled, "edit", draft=short)["next_run_at"] == active["next_run_at"]


def test_cross_watermark_and_first_due_coalescing(store):
    inspect = rule(kind="inspect", watch="failed", body="")
    plan = create(store, inspect)
    other = create(store)
    with store.ledger._tx() as db:
        card(db, "preexisting", state="failed")
    store.clock = lambda: START + timedelta(days=5)
    assert store.tick() and store.tick() and not store.tick()
    plans = {row["id"]: row for row in store.list()}
    assert plans[plan["id"]]["unread_count"] == 0
    assert plans[other["id"]]["unread_count"] == 1
    with pytest.raises(LedgerError, match="对应"):
        action(store, plans[other["id"]], "read", through_run_id=int(plans[plan["id"]]["last_run"]["id"]))
    with store.ledger._tx() as db:
        card(db, "recent", state="failed")
    store.clock = lambda: START + timedelta(days=5, minutes=15)
    assert store.tick() and store.tick() and not store.tick()
    assert store.history(plan["id"])["items"][0]["task_ids"] == ["recent"]


@pytest.mark.parametrize("public,host,cookie,code", [
    ("https://example.test", "127.0.0.1", "owner", 404),
    ("", "0.0.0.0", "owner", 404),
    ("", "127.0.0.1", "", 403),
])
async def test_no_public_or_unauthenticated_fallback(database, public, host, cookie, code):
    app = create_app(AppSettings(ROOT, database, "", "", "", "", True, public_origin=public, host=host,
                                 terminal_cookie=cookie, port=19623))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as web:
            web.cookies.set("pivot_owner", "owner")
            assert (await web.get(BASE)).status_code == code
        with app.state.ledger.readonly() as db:
            assert not installed(db)
    finally:
        app.state.ledger.dispose()



def test_unread_is_only_new_notifications_not_activity(store):
    plan = create(store, rule(kind="inspect", watch="waiting", body=""))
    baseline = action(store, plan, "run")
    repeat = action(store, baseline, "run")
    assert store.unread() == 0
    with store.ledger._tx() as db:
        card(db, "requires-input", "waiting")
    changed = action(store, repeat, "run")
    assert store.unread() == 1
    action(store, changed, "archive")
    second = action(store, create(store), "run")
    assert store.unread() == 2
    action(store, second, "read", through_run_id=int(second["last_run"]["id"]))
    assert store.unread() == 1
