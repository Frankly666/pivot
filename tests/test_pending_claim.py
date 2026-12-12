"""R36-11 reproduction: a card-scoped user message must hold its unleased jobs.

Temporary PostgreSQL only: no model requests, real dispatch, HTTP or service ports.
Reference fixtures: tests/test_review34.py (coordinated card + real claim paths).
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit
from pivot_app.coordinator import Decision

SESSION = "user:primary"
LABELS = {"coordinator_v1": True, "executor:claude-code": True, "skill_context": True}


def card(ledger: Ledger, worker: str, title: str) -> tuple[str, str]:
    """Dispatch one coordinated card with exactly one pending job, via real claim/commit."""
    t = ledger.create_task("pending-claim-" + title, TaskSpec(
        title, "核对" + title, "research", coordinated=True, model="workbuddy/hy4std"))
    turn = next(turn for _, _, turn, _, _ in schedule_wakes(ledger) if turn)
    c = ledger.claim_turn(turn, "test")
    assert c is not None
    plan = Decision(action="run", reply="安排核对", jobs=[dict(goal="核对" + title, step_id="check")])
    ledger.commit_turn(TurnCommit(turn, "test", c.attempt, plan.reply, card=plan.model_dump(), version=c.version))
    with ledger.readonly() as db:
        jobs = list(db.scalars(select(S.Job).where(S.Job.task_id == t.id)))
        assert len(jobs) == 1 and jobs[0].state == "pending"
        return t.id, jobs[0].id


def states(ledger: Ledger, *ids: str) -> dict[str, str]:
    with ledger.readonly() as db:
        return {j: db.get(S.Job, j).state for j in ids}


def test_pending_message_blocks_same_card_only(database):
    """Pending scoped message: card A's unleased job is withheld; card B's is claimable."""
    l = Ledger(database)
    w = l.enroll(l.create_join_code(), "worker", LABELS, 4).worker_id
    a, job_a = card(l, w, "西库")
    b, job_b = card(l, w, "东库")
    m = l.accept_message(SESSION, "cancel-east", "目标变了，取消东库分析", channel="web", task_ref=a)
    assert m.status == "pending"

    got = l.claim_job(w, 1)
    print("pending", "message", m.status, "claimed", got.job_id, "states", states(l, job_a, job_b))
    assert got.job_id == job_b
    assert states(l, job_a, job_b) == {job_a: "pending", job_b: "leased"}

    # Other cards are not starved by the busy card (filter before LIMIT).
    c, job_c = card(l, w, "南库")
    got = l.claim_job(w, 1)
    print("other-card", "claimed", got.job_id, "card", c)
    assert got.job_id == job_c
    assert states(l, job_a) == {job_a: "pending"}


def test_running_message_and_release(database):
    """Processing scoped message also withholds; after turn commit the job is claimable."""
    l = Ledger(database)
    w = l.enroll(l.create_join_code(), "worker", LABELS, 4).worker_id
    a, job_a = card(l, w, "西库")
    b, job_b = card(l, w, "东库")
    m = l.accept_message(SESSION, "change-west", "核对时请标明日期", channel="web", task_ref=a)
    c = l.claim_turn(m.turn_id, "test")
    assert c is not None and m.status == "pending"
    with l.readonly() as db:
        assert db.get(S.Message, m.id).status == "processing"

    got = l.claim_job(w, 1)
    print("running", "claimed", got.job_id, "states", states(l, job_a, job_b))
    assert got.job_id == job_b
    assert states(l, job_a) == {job_a: "pending"}

    pub = l.commit_turn(TurnCommit(m.turn_id, "test", c.attempt, "已记录变更", version=c.version,
        card=dict(action="wait", keep_jobs=[job_a])))
    after = l.claim_job(w, 1)
    print("after-commit", pub.status, "claimed", after.job_id, "states", states(l, job_a, job_b))
    assert pub.status == "done" and after.job_id == job_a
    assert states(l, job_a) == {job_a: "leased"}


def test_concurrent_claim_races_with_message(database):
    """Concurrent claims never lease card A's job while its scoped message is pending."""
    l = Ledger(database)
    w = l.enroll(l.create_join_code(), "worker", LABELS, 8).worker_id
    a, job_a = card(l, w, "西库")
    b, job_b = card(l, w, "东库")
    c, job_c = card(l, w, "南库")
    m = l.accept_message(SESSION, "race-cancel", "原分析继续", channel="web", task_ref=a)
    assert m.status == "pending"

    barrier = threading.Barrier(8, timeout=10)
    def claim(_):
        barrier.wait()
        return l.claim_job(w, 1).job_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(claim, range(8)))
    won = [j for j in ids if j]
    print("concurrent", "won", won, "states", states(l, job_a, job_b, job_c))
    assert job_a not in won
    assert set(won) == {job_b, job_c}
    assert states(l, job_a) == {job_a: "pending"}

    # Handle the change, then show the released job really is claimable under concurrency.
    t = l.claim_turn(m.turn_id, "test")
    assert t is not None
    assert l.commit_turn(TurnCommit(m.turn_id, "test", t.attempt, "已记录变更", version=t.version,
        card=dict(action="wait", keep_jobs=[job_a]))).status == "done"
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(claim, range(8)))
    print("concurrent-after", "won", [j for j in ids if j])
    assert job_a in [j for j in ids if j]
    assert states(l, job_a) == {job_a: "leased"}
    l.dispose()
