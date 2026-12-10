"""SA-86 P0-fix: queued turn sees the previous reply; session clarify closes both ways."""
from __future__ import annotations

import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pivot_ai import StreamEvent
from sqlalchemy import select

from pivot_app import AppSettings, create_app
from pivot_ledger import Ledger
from pivot_ledger import schema as S
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_ledger.types import utcnow

ROOT = Path(__file__).resolve().parents[1]
ANSWER = '{"kind":"answer","text":"好的"}'
CLARIFY_PREFIX = "上一轮 clarify 问句: "


def _settings(database: str, tmp_path: Path) -> AppSettings:
    base = AppSettings.from_env(root_dir=ROOT, database_url=database)
    return replace(base, use_fake_router=True, router_model="test-model", model_api_key="test",
                   artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


def _status(cli: TestClient, client_id: str) -> str:
    snap = cli.get("/api/v1/user/snapshot").json()
    return next(m["status"] for m in snap["messages"] if m["client_message_id"] == client_id)


def _await_terminal(cli: TestClient, client_id: str, limit: float = 5.0) -> str:
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        status = _status(cli, client_id)
        if status in {"done", "failed", "aborted"}:
            return status
        time.sleep(0.01)
    raise AssertionError(f"{client_id} did not finish")


def _prompt_text(messages: list) -> str:
    content = messages[-1]["content"]
    return "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict)) if isinstance(content, list) else str(content)


def _ask(ledger: Ledger, client_id: str, question: str) -> str:
    """Commit a turn that asks `question` as a session clarify; returns the gate id."""
    msg = ledger.accept_message("user:primary", client_id, "帮我调研", channel="web")
    claimed = ledger.claim_turn(msg.turn_id or "", f"owner-{client_id}")
    assert claimed is not None
    pub = ledger.commit_turn(TurnCommit(turn_id=msg.turn_id or "", owner=f"owner-{client_id}", attempt=claimed.attempt,
                                         reply=question, effects=[TurnEffect(kind="clarify", question=question)]))
    return pub.gates[0]["id"]


def _gate_state(ledger: Ledger, gate_id: str) -> str:
    with ledger.readonly() as db:
        row = db.get(S.Gate, gate_id)
        assert row is not None
        return row.state


def _answer_messages(ledger: Ledger, session_id: str = "user:primary") -> list[S.Message]:
    with ledger.readonly() as db:
        return list(db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.client_message_id.like("clarify_answer:%"))).all())


# ---------- 1: B (queued while A was running) sees A's assistant reply ----------

def test_queued_turn_sees_previous_turn_reply_committed_after_it(database: str):
    """A's reply is written when A commits, i.e. *after* B was queued; B must still see it."""
    ledger = Ledger(database)
    try:
        a = ledger.accept_message("user:primary", "q-a", "第一句", channel="web")
        claimed = ledger.claim_turn(a.turn_id or "", "owner-a")
        assert claimed is not None
        b = ledger.accept_message("user:primary", "q-b", "第二句", channel="web")  # queued while A is in flight
        ledger.commit_turn(TurnCommit(turn_id=a.turn_id or "", owner="owner-a", attempt=claimed.attempt, reply="A 的回答"))
        ledger.accept_message("user:primary", "q-c", "第三句", channel="web")  # queued behind B
        p = ledger.project("user:primary", current_text=b.text, current_message_id=b.id)
        assert "assistant: A 的回答" in p.text
        assert p.text.index("user: 第一句") < p.text.index("assistant: A 的回答")
        assert "user: 第二句" not in p.text  # the current message itself
        assert "第三句" not in p.text
        with ledger.readonly() as db:
            assert db.get(S.Message, b.id).created_at < db.scalars(select(S.Message).where(S.Message.turn_id == a.turn_id, S.Message.role == "assistant")).first().created_at
    finally:
        ledger.dispose()


def test_projection_order_is_turn_order_not_write_time(database: str):
    """Turns are ordered by their user message even when the earlier turn's reply was written last."""
    ledger = Ledger(database)
    try:
        now = utcnow()
        with ledger._tx() as db:
            # Turn 1's reply and turn 2 were written, then turn 1's reply landed last (late commit).
            for n, (created, reply_at) in enumerate(((0, 30), (10, 20)), start=1):
                db.add(S.Message(id=f"msg_o{n}", session_id="user:primary", channel="web", client_message_id=f"ord-{n}",
                                role="user", text=f"第{n}句", blocks=[], status="done", turn_id=f"trn_o{n}", created_at=now + timedelta(seconds=created)))
                db.add(S.Message(id=f"msg_o{n}r", session_id="user:primary", channel="web", client_message_id=f"ord-{n}r",
                                 role="assistant", text=f"第{n}句的回答", blocks=[], status="done", turn_id=f"trn_o{n}", created_at=now + timedelta(seconds=reply_at)))
            db.add(S.Message(id="msg_o3", session_id="user:primary", channel="web", client_message_id="ord-3",
                            role="user", text="现在这句", blocks=[], status="processing", turn_id="trn_o3", created_at=now + timedelta(seconds=15)))
        p = ledger.project("user:primary", current_text="现在这句", current_message_id="msg_o3")
        assert p.text.index("第1句的回答") < p.text.index("第2句的回答")
        assert "user: 现在这句" not in p.text
    finally:
        ledger.dispose()


def test_queued_turn_sees_clarify_gate_written_after_it(database: str):
    """A's clarify gate is created at A's commit (after B queued); B still gets the question."""
    ledger = Ledger(database)
    try:
        a = ledger.accept_message("user:primary", "cl-a", "帮我查一下", channel="web")
        claimed = ledger.claim_turn(a.turn_id or "", "owner-a")
        b = ledger.accept_message("user:primary", "cl-b", "就刚才那个", channel="web")
        ledger.commit_turn(TurnCommit(turn_id=a.turn_id or "", owner="owner-a", attempt=claimed.attempt, reply="查哪个范围？",
                                      effects=[TurnEffect(kind="clarify", question="查哪个范围？")]))
        with ledger.readonly() as db:
            assert db.get(S.Message, b.id).created_at < db.scalars(select(S.Gate).where(S.Gate.session_id == "user:primary")).first().created_at
        p = ledger.project("user:primary", current_text=b.text, current_message_id=b.id)
        # The gate was written after B queued; its question is still carried into B's projection
        # (as A's assistant line, which is why no duplicate clarify line is appended).
        assert "查哪个范围？" in p.text and p.text.index("user: 帮我查一下") < p.text.index("查哪个范围？")
        # created_at alone proves nothing: a question no earlier turn asked is not injected.
        with ledger._tx() as db:
            for gate in db.scalars(select(S.Gate).where(S.Gate.session_id == "user:primary")).all():
                gate.payload = {"question": "没人问过的问题？"}
        assert CLARIFY_PREFIX not in ledger.project("user:primary", current_text=b.text, current_message_id=b.id).text
    finally:
        ledger.dispose()


# ---------- 2: session clarify closes both ways ----------

def test_plain_turn_closes_earlier_open_session_clarify(database: str, tmp_path: Path):
    seen: list[str] = []

    async def stream(_system, messages, _tools):
        seen.append(_prompt_text(messages))
        yield StreamEvent(kind="text_delta", text=ANSWER)
        yield StreamEvent(kind="message_end")

    ledger = Ledger(database)
    gate_id = _ask(ledger, "sc-ask", "要查哪个范围？")
    ledger.dispose()
    app = create_app(_settings(database, tmp_path), stream_fn=stream)
    with TestClient(app) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "sc-b", "text": "就查竞品"})
        assert _await_terminal(cli, "sc-b") == "done"
        # The answering turn saw the question in its own projection.
        assert "要查哪个范围？" in seen[0]  # the question is in the answering turn's own projection
        assert _gate_state(app.state.ledger, gate_id) == "cancelled"
        # A later, unrelated turn no longer gets the question injected.
        cli.post("/api/v1/user/messages", json={"client_message_id": "sc-c", "text": "别的事"})
        assert _await_terminal(cli, "sc-c") == "done"
        # No clarify line is injected any more; the question only survives as ordinary history
        # (the earlier turn's own reply), which is a different thing from an open question.
        assert CLARIFY_PREFIX not in seen[-1]
        assert seen[-1].count("要查哪个范围？") == 1 and "assistant: 要查哪个范围？" in seen[-1]
        answering = next(m for m in cli.get("/api/v1/user/messages").json() if m["client_message_id"] == "sc-b")
        with app.state.ledger.readonly() as db:
            closed = db.get(S.Gate, gate_id)
            assert closed.state == "cancelled" and closed.resolved_by == "superseded"
            assert closed.payload["closed_by_turn"] == answering["turn_id"]  # closed by the turn that answered it


def test_task_bound_clarify_and_task_ref_turn_are_left_alone(database: str):
    """A turn bound to a task closes nothing; a plain turn closes the session clarify, never the task one."""
    ledger = Ledger(database)
    try:
        now = utcnow()
        with ledger._tx() as db:
            db.add(S.Task(id="tsk_gate", session_id="user:primary", state="waiting", plugin="research", access="readonly",
                          priority=2, goal="调研", artifacts=[], iteration=1, created_at=now, updated_at=now))
            db.flush()
            db.add(S.Gate(id="gat_task", session_id="user:primary", task_id="tsk_gate", kind="clarify", state="open",
                          payload={"question": "任务澄清？"}, created_at=now, expires_at=now + timedelta(hours=1)))
        session_gate = _ask(ledger, "tb-ask", "会话澄清？")

        def run(client_id: str, task_ref: str | None) -> None:
            msg = ledger.accept_message("user:primary", client_id, "这个任务怎么样", channel="web", task_ref=task_ref)
            claimed = ledger.claim_turn(msg.turn_id or "", f"o-{client_id}")
            assert claimed is not None
            ledger.commit_turn(TurnCommit(turn_id=msg.turn_id or "", owner=f"o-{client_id}", attempt=claimed.attempt, reply="还行"))

        run("tr-1", "tsk_gate")  # task talk: closes nothing, not even the session gate
        assert _gate_state(ledger, "gat_task") == "open" and _gate_state(ledger, session_gate) == "open"
        run("tr-2", None)  # a plain turn closes the session clarify but never the one hanging on the task
        assert _gate_state(ledger, session_gate) == "cancelled"
        assert _gate_state(ledger, "gat_task") == "open"
        with ledger.readonly() as db:
            closed = db.get(S.Gate, session_gate)
            assert closed.payload["closed_by_turn"] == db.scalars(select(S.Message).where(S.Message.client_message_id == "tr-2")).first().turn_id
    finally:
        ledger.dispose()


def test_legacy_session_clarify_without_turn_id_is_still_closed(database: str):
    """A gate older than this change carries no turn_id: it is recognised by the question an earlier turn asked."""
    ledger = Ledger(database)
    try:
        now = utcnow()
        with ledger._tx() as db:
            for n, (role, text, created) in enumerate((("user", "帮我调研", 10), ("assistant", "要查哪个范围？", 9)), start=1):
                db.add(S.Message(id=f"msg_lg{n}", session_id="user:primary", channel="web", client_message_id=f"lg-{n}",
                                 role=role, text=text, blocks=[], status="done", turn_id="trn_lg", created_at=now - timedelta(seconds=created)))
            db.add(S.Gate(id="gat_legacy", session_id="user:primary", kind="clarify", state="open",
                          payload={"question": "要查哪个范围？"}, created_at=now + timedelta(seconds=2), expires_at=now + timedelta(hours=1)))
        msg = ledger.accept_message("user:primary", "lg-next", "就查竞品", channel="web")
        p = ledger.project("user:primary", current_text=msg.text, current_message_id=msg.id)
        assert f"{CLARIFY_PREFIX}要查哪个范围？" in p.text or "assistant: 要查哪个范围？" in p.text
        claimed = ledger.claim_turn(msg.turn_id or "", "o-lg")
        assert claimed is not None
        ledger.commit_turn(TurnCommit(turn_id=msg.turn_id or "", owner="o-lg", attempt=claimed.attempt, reply="好的"))
        assert _gate_state(ledger, "gat_legacy") == "cancelled"
        # A question nobody asked is not an earlier turn's and stays as it is.
        with ledger._tx() as db:
            db.add(S.Gate(id="gat_orphan", session_id="user:primary", kind="clarify", state="open",
                          payload={"question": "没人问过？"}, created_at=now + timedelta(hours=2), expires_at=now + timedelta(hours=3)))
        nxt = ledger.accept_message("user:primary", "lg-again", "再来一句", channel="web")
        claimed = ledger.claim_turn(nxt.turn_id or "", "o-lg2")
        assert claimed is not None
        ledger.commit_turn(TurnCommit(turn_id=nxt.turn_id or "", owner="o-lg2", attempt=claimed.attempt, reply="好的"))
        assert _gate_state(ledger, "gat_orphan") == "open"
    finally:
        ledger.dispose()


def test_failed_turn_leaves_session_clarify_open(database: str):
    ledger = Ledger(database)
    try:
        gate_id = _ask(ledger, "fk-ask", "要查哪个范围？")
        msg = ledger.accept_message("user:primary", "fk-b", "就查竞品", channel="web")
        claimed = ledger.claim_turn(msg.turn_id or "", "o-fk")
        assert claimed is not None
        ledger.commit_turn(TurnCommit(turn_id=msg.turn_id or "", owner="o-fk", attempt=claimed.attempt, reply="模型调用失败", failed=True))
        assert _gate_state(ledger, gate_id) == "open"
    finally:
        ledger.dispose()


def test_resolving_session_clarify_becomes_a_turn_and_schedules_the_main_brain(database: str, tmp_path: Path):
    seen: list[str] = []

    async def stream(_system, messages, _tools):
        seen.append(_prompt_text(messages).split("## 当前用户消息\n", 1)[-1].split("\n")[0])
        yield StreamEvent(kind="text_delta", text=ANSWER)
        yield StreamEvent(kind="message_end")

    app = create_app(_settings(database, tmp_path), stream_fn=stream)
    with TestClient(app) as cli:
        ledger = app.state.ledger
        gate_id = _ask(ledger, "rs-ask", "要查哪个范围？")
        r = cli.post(f"/api/v1/user/gates/{gate_id}/resolve", json={"decision_id": "d1", "decision": "answer", "text": "查竞品"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "resolved" and body["turn"]
        assert _await_terminal(cli, f"clarify_answer:{gate_id}") == "done"
        assert seen == ["查竞品"]
        assert _gate_state(ledger, gate_id) == "resolved"
        msg = _answer_messages(ledger)[0]
        assert (msg.text, msg.role, msg.turn_id) == ("查竞品", "user", body["turn"])


def test_repeated_resolve_does_not_create_a_second_message(database: str):
    ledger = Ledger(database)
    try:
        gate_id = _ask(ledger, "rp-ask", "要查哪个范围？")
        first = ledger.resolve_gate("d-same", gate_id, "user", "answer", "查竞品", "user:primary")
        assert ledger.resolve_gate("d-same", gate_id, "user", "answer", "查竞品", "user:primary").turn == first.turn
        assert first.turn and len(_answer_messages(ledger)) == 1
        # Another decision on an already resolved gate: already_resolved, no new message.
        other = ledger.resolve_gate("d-other", gate_id, "user", "answer", "别的", "user:primary")
        assert other.status == "already_resolved" and other.turn is None
        assert len(_answer_messages(ledger)) == 1
    finally:
        ledger.dispose()


def test_task_clarify_resolution_is_unchanged(database: str):
    ledger = Ledger(database)
    try:
        now = utcnow()
        with ledger._tx() as db:
            db.add(S.Task(id="tsk_cl", session_id="user:primary", state="working", plugin="research", access="readonly",
                          priority=2, goal="调研", artifacts=[], iteration=1, created_at=now, updated_at=now))
            db.flush()
            db.add(S.Job(id="job_cl", task_id="tsk_cl", iteration=1, state="leased", envelope={"goal": "调研"}, requires=[],
                         fencing_token=1, idempotency_key="k1", attempts=1, created_at=now, updated_at=now))
            db.add(S.Gate(id="gat_tcl", session_id="user:primary", task_id="tsk_cl", kind="clarify", state="open",
                          payload={"question": "范围？"}, created_at=now, expires_at=now + timedelta(hours=1)))
        res = ledger.resolve_gate("d-task", "gat_tcl", "user", "answer", "全部", "user:primary")
        assert res.status == "resolved" and res.turn is None and res.task is not None
        assert _answer_messages(ledger) == []
    finally:
        ledger.dispose()


def test_empty_session_clarify_answer_is_rejected_and_leaves_gate_open(database: str):
    ledger = Ledger(database)
    try:
        gate_id = _ask(ledger, "em-ask", "要查哪个范围？")
        with pytest.raises(Exception) as exc:
            ledger.resolve_gate("d-empty", gate_id, "user", "answer", "   ", "user:primary")
        assert getattr(exc.value, "status", None) == 422
        assert _gate_state(ledger, gate_id) == "open"
        assert _answer_messages(ledger) == []
    finally:
        ledger.dispose()
