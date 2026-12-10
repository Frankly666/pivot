"""HUD P0 kernel read model: created_by_turn, active_job, task-bound clarify gate."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_app import create_app
from pivot_ledger import Ledger, TaskSpec, WorkerEventKind, WorkerEventV2
from pivot_ledger import schema as S
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_ledger.types import utcnow
from pivot_ledger.views import get_task, list_tasks, search_tasks, snapshot
from tests.test_walker_takeover import _settings

ROOT = Path(__file__).resolve().parents[1]


def _enroll(ledger: Ledger) -> str:
    code = ledger.create_join_code(ttl_s=300, uses=5)
    return ledger.enroll(code, "w-hud", {"os": "linux", "git": "1", "executor:claude-code": "fake-1.0"}, 2).worker_id


def _clarify(ledger: Ledger, client_id: str, question: str, task_ref: str | None) -> tuple[str, Any]:
    accepted = ledger.accept_message("user:primary", client_id, "帮我解释一下结论", channel="web", task_ref=task_ref)
    turn_id = accepted.turn_id or ""
    claimed = ledger.claim_turn(turn_id, "hud-owner")
    assert claimed is not None
    publication = ledger.commit_turn(TurnCommit(turn_id=turn_id, owner="hud-owner", attempt=claimed.attempt, reply=question, effects=[TurnEffect(kind="clarify", question=question)]))
    return turn_id, publication


def test_created_by_turn_is_exposed_on_every_task_read_path(database: str):
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "hud-turn-1", "派个任务", channel="web")
        turn_id = accepted.turn_id or ""
        claimed = ledger.claim_turn(turn_id, "hud-owner")
        assert claimed is not None
        spec = TaskSpec(title="HUD", goal="读模型", plugin="research", access="readonly", executor="claude-code")
        pub = ledger.commit_turn(TurnCommit(turn_id=turn_id, owner="hud-owner", attempt=claimed.attempt, reply="已派单", effects=[TurnEffect(kind="dispatch", task=spec)]))
        task_id = pub.task_ids[0]
        assert pub.tasks[0]["created_by_turn"] == turn_id
        with ledger.readonly() as db:
            assert snapshot(db, "user:primary")["tasks"][0]["created_by_turn"] == turn_id
            assert list_tasks(db)[0].created_by_turn == turn_id
            assert search_tasks(db, "HUD")[0].created_by_turn == turn_id
            detail = get_task(db, task_id)
            assert detail is not None and detail["task"]["created_by_turn"] == turn_id
    finally:
        ledger.dispose()


def test_active_job_fields_and_derived_times(database: str):
    ledger = Ledger(database)
    try:
        wid = _enroll(ledger)
        task = ledger.create_task("k_hud", TaskSpec(title="耗时", goal="跑一轮", plugin="research", access="readonly", executor="claude-code"))
        # A pending job has no provable start or completion time.
        with ledger.readonly() as db:
            job0 = get_task(db, task.id)["task"]["active_job"]  # type: ignore[index]
        assert job0["job_id"] and job0["job_state"] == "pending"
        assert job0["executor"] == "claude-code" and job0["worker_id"] is None and job0["worker_name"] is None
        assert job0["started_at"] is None and job0["completed_at"] is None
        assert job0["attempts"] == 0 and job0["fencing_token"] == 1

        claim = ledger.claim_job(wid, 1)
        assert claim.job_id and claim.lease_token
        with ledger.readonly() as db:
            leased = get_task(db, task.id)["task"]["active_job"]  # type: ignore[index]
            lease_ev = db.scalars(select(S.Event).where(S.Event.job_id == claim.job_id, S.Event.kind == "job_leased")).one()
            expected_start = lease_ev.occurred_at.isoformat()
        assert leased["job_id"] == claim.job_id and leased["job_state"] == "leased"
        assert leased["worker_id"] == wid and leased["worker_name"] == "w-hud"
        assert leased["executor"] == "claude-code"
        assert leased["started_at"] == expected_start and leased["completed_at"] is None
        assert leased["attempts"] == 1 and leased["fencing_token"] == claim.envelope["fencing_token"]

        occurred = utcnow()
        ev = WorkerEventV2(event_id="evt_hud_completed", job_id=claim.job_id, fencing_token=claim.envelope["fencing_token"], kind=WorkerEventKind.COMPLETED, occurred_at=occurred, summary="查了 A，结论 X", detail={"headline": "查了 A，结论 X", "points": ["p"], "risks": []}, lease_token=claim.lease_token)
        assert ledger.ingest_event(wid, ev).status == "accepted"
        with ledger.readonly() as db:
            done = get_task(db, task.id)["task"]["active_job"]  # type: ignore[index]
            assert snapshot(db, "user:primary")["tasks"][0]["active_job"]["job_state"] == "done"
            assert list_tasks(db)[0].active_job is not None and list_tasks(db)[0].active_job.job_state == "done"
            assert search_tasks(db, "耗时")[0].active_job.job_state == "done"
        assert done["job_state"] == "done" and done["worker_name"] == "w-hud"
        assert done["started_at"] == expected_start
        assert datetime.fromisoformat(done["completed_at"]).astimezone(UTC) == occurred.astimezone(UTC), "terminal event occurred_at is the only provable end time"
    finally:
        ledger.dispose()


def test_task_ref_clarify_binds_to_task_and_session_clarify_stays_unbound(database: str, tmp_path: Any):
    ledger = Ledger(database)
    try:
        task = ledger.create_task("k_hud_gate", TaskSpec(title="门禁", goal="问清楚", plugin="research", access="readonly"))
        _, publication = _clarify(ledger, "hud-gate-1", "要不要继续？", task.id)
        assert publication.gates[0]["task_id"] == task.id
        assert publication.gates[0]["payload"]["task_ref"] == task.id
        with ledger.readonly() as db:
            row = db.scalars(select(S.Gate).where(S.Gate.id == publication.gates[0]["id"])).one()
            assert row.task_id == task.id and row.payload["question"] == "要不要继续？"
            assert get_task(db, task.id)["gates"][0]["task_id"] == task.id  # type: ignore[index]
            assert [g["task_id"] for g in snapshot(db, "user:primary")["gates"]] == [task.id]

        # A second clarify in the same task must not violate uq_gates_open_clarify.
        _, second = _clarify(ledger, "hud-gate-2", "换个问法？", task.id)
        assert second.gates[0]["task_id"] == task.id
        with ledger.readonly() as db:
            opens = db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.kind == "clarify", S.Gate.state == "open")).all()
            assert len(opens) == 1

        # No task_ref -> session-level clarify, unchanged.
        _, global_pub = _clarify(ledger, "hud-global", "全局问题？", None)
        assert global_pub.gates[0]["task_id"] is None
        assert "task_ref" not in global_pub.gates[0]["payload"]
        with ledger.readonly() as db:
            assert any(g.task_id is None for g in db.scalars(select(S.Gate).where(S.Gate.kind == "clarify", S.Gate.state == "open")).all())

        settings = _settings(database, tmp_path)
        with TestClient(create_app(settings)) as cli:
            body = cli.get("/api/v1/user/snapshot").json()
            card = next(t for t in body["tasks"] if t["id"] == task.id)
            assert card["active_job"]["job_id"]
            detail = cli.get(f"/api/v1/user/tasks/{task.id}").json()
            assert detail["task"]["id"] == task.id
            assert any(g["task_id"] == task.id and g["payload"].get("task_ref") == task.id for g in detail["gates"])
    finally:
        ledger.dispose()
