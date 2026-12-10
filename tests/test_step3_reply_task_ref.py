"""Step 3 kernel: an assistant reply inherits the task_ref of the user message it answers.

Frontend binding (frontend/src/features/mission/activityFeedAdapter.ts):
  messageTaskRef() reads the first task id found in message.blocks
  taskMessagesToFeedEntries(): messageTaskRef(message) === taskId
  GlobalSuperAgentDrawer.tsx: messageTaskRef(message) === null
So an assistant reply without a task_ref falls into the global drawer instead of
the task's dialog. These tests assert the ledger now puts the inherited ref first.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from pivot_app.turns import make_plan
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.turn_commit import TurnCommit, TurnEffect

ROOT = Path(__file__).resolve().parents[1]


def _task(ledger: Ledger, key: str) -> str:
    return ledger.create_task(key, TaskSpec(title="原调研", goal="读取素材并汇总", plugin="research", access="readonly", session_id="user:primary")).id


def _blocks(db, turn_id: str, role: str) -> list[dict[str, Any]]:
    row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == role)).one()
    return list(row.blocks or [])


def _refs(blocks: list[dict[str, Any]]) -> list[str]:
    return [b["task_id"] for b in blocks if b.get("kind") == "task_ref"]


def _counts(db) -> tuple[int, int]:
    return db.scalar(select(func.count()).select_from(S.Task)), db.scalar(select(func.count()).select_from(S.Job))


def _commit_pure_answer(ledger: Ledger, client_id: str, *, task_ref: str | None, reply: str = "这是一个纯回答") -> tuple[str, Any]:
    accepted = ledger.accept_message("user:primary", client_id, "帮我解释一下结论", channel="web", task_ref=task_ref)
    turn_id = accepted.turn_id or ""
    claimed = ledger.claim_turn(turn_id, "step3-owner")
    assert claimed is not None
    # A pure answer / query / clarification produces no dispatch effect.
    publication = ledger.commit_turn(TurnCommit(turn_id=turn_id, owner="step3-owner", attempt=claimed.attempt, reply=reply))
    return turn_id, publication


def test_pure_answer_inherits_user_task_ref_without_new_task_or_job(database: str):
    ledger = Ledger(database)
    try:
        task_id = _task(ledger, "step3-original")
        with ledger.readonly() as db:
            before = _counts(db)

        turn_id, publication = _commit_pure_answer(ledger, "step3-pure-answer", task_ref=task_id)

        assert publication.status == "done" and publication.task_ids == [] and publication.tasks == []
        with ledger.readonly() as db:
            user_blocks = _blocks(db, turn_id, "user")
            assistant_blocks = _blocks(db, turn_id, "assistant")
            after = _counts(db)
        assert _refs(user_blocks) == [task_id]
        assert assistant_blocks == [{"kind": "task_ref", "task_id": task_id}]
        assert _refs(assistant_blocks) == [task_id]  # first (and only) ref -> taskMessagesToFeedEntries(task_id)
        assert after == before, "纯回答不得创建新任务或新 job"
    finally:
        ledger.dispose()


def test_pure_answer_without_user_task_ref_stays_unbound(database: str):
    ledger = Ledger(database)
    try:
        turn_id, publication = _commit_pure_answer(ledger, "step3-global-answer", task_ref=None)

        assert publication.status == "done" and publication.task_ids == []
        with ledger.readonly() as db:
            user_blocks = _blocks(db, turn_id, "user")
            assistant_blocks = _blocks(db, turn_id, "assistant")
        assert _refs(user_blocks) == []
        assert assistant_blocks == []
        assert _refs(assistant_blocks) == []  # null -> global drawer, unchanged behavior
    finally:
        ledger.dispose()


def test_dispatch_turn_keeps_user_task_ref_first_and_dispatched_ref_after(database: str):
    ledger = Ledger(database)
    try:
        task_id = _task(ledger, "step3-dispatch-original")
        accepted = ledger.accept_message("user:primary", "step3-dispatch-turn", "再查一家", channel="web", task_ref=task_id)
        turn_id = accepted.turn_id or ""
        claimed = ledger.claim_turn(turn_id, "step3-owner")
        assert claimed is not None
        spec = TaskSpec(title="新调研", goal="再查一家", plugin="research", access="readonly", session_id=turn_id and "user:primary")
        plan = TurnCommit(turn_id=turn_id, owner="step3-owner", attempt=claimed.attempt, reply="已派单", effects=[TurnEffect(kind="dispatch", task=spec)])
        publication = ledger.commit_turn(plan)

        assert publication.task_ids and publication.tasks
        dispatched = publication.task_ids[0]
        with ledger.readonly() as db:
            assistant_blocks = _blocks(db, turn_id, "assistant")
        assert assistant_blocks == [
            {"kind": "task_ref", "task_id": task_id},
            {"kind": "task_ref", "task_id": dispatched},
        ]
        assert _refs(assistant_blocks)[0] == task_id
        assert dispatched in _refs(assistant_blocks)[1:]
        assert dispatched != task_id
    finally:
        ledger.dispose()


def test_failed_turn_reply_also_inherits_user_task_ref(database: str):
    ledger = Ledger(database)
    try:
        task_id = _task(ledger, "step3-failed-original")
        accepted = ledger.accept_message("user:primary", "step3-failed-turn", "查一下", channel="web", task_ref=task_id)
        turn_id = accepted.turn_id or ""
        claimed = ledger.claim_turn(turn_id, "step3-owner")
        assert claimed is not None
        publication = ledger.commit_turn(TurnCommit(turn_id=turn_id, owner="step3-owner", attempt=claimed.attempt, reply="本回合失败", failed=True))
        assert publication.status == "failed"
        with ledger.readonly() as db:
            assert _refs(_blocks(db, turn_id, "assistant")) == [task_id]
    finally:
        ledger.dispose()


def test_aborted_turn_creates_no_assistant_message(database: str):
    ledger = Ledger(database)
    try:
        task_id = _task(ledger, "step3-aborted-original")
        accepted = ledger.accept_message("user:primary", "step3-aborted-turn", "停", channel="web", task_ref=task_id)
        turn_id = accepted.turn_id or ""
        claimed = ledger.claim_turn(turn_id, "step3-owner")
        assert claimed is not None
        publication = ledger.commit_turn(TurnCommit(turn_id=turn_id, owner="step3-owner", attempt=claimed.attempt, reply="", stopped=True))
        assert publication.status == "aborted"
        with ledger.readonly() as db:
            assert db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == "assistant")).first() is None
    finally:
        ledger.dispose()


def test_continue_task_state_restriction_is_unchanged(database: str, tmp_path: Path):
    """make_plan still refuses continue_task unless the original task state is done/waiting/failed/cancelled."""
    from pivot_app import AppSettings, create_app
    from pivot_app.decision import Dispatch
    from fastapi.testclient import TestClient
    from dataclasses import replace

    ledger = Ledger(database)
    try:
        task_id = _task(ledger, "step3-continue-running")  # freshly queued -> state=queued
        accepted = ledger.accept_message("user:primary", "step3-continue-turn", "继续做", channel="web", task_ref=task_id)
        claimed = ledger.claim_turn(accepted.turn_id or "", "step3-owner")
        assert claimed is not None
        settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True)
        with TestClient(create_app(settings)) as cli:
            try:
                make_plan(accepted.turn_id or "", "step3-owner", claimed.attempt,
                          Dispatch(plugin="research", goal="继续做", title="继续做", continue_task=task_id),
                          cli.app.state.plugins, target=task_id, ledger=ledger, message=claimed.message)
            except ValueError as exc:
                assert "目标任务当前不可按该插件续作" in str(exc)
            else:
                raise AssertionError("continue_task 状态限制被放宽了")
    finally:
        ledger.dispose()
