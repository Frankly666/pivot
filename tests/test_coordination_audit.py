"""Real coordinator, runner and reducer. Only stream frames and SQL rows are synthetic."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from pivot_ai import StreamEvent
from pivot_app.runner import TurnRunner
from pivot_ledger import schema as S
from pivot_ledger.coordination import reduce_card
from pivot_ledger.turn_commit import TurnCommit, TurnPublication
from pivot_ledger.types import utcnow
from tests.test_release_assessment import Store
from tests.test_turn_priority import API, REGISTRY, task, user_api


@pytest.mark.parametrize("kind", ["config", "model", "schema", "timeout", "ledger", "other"])
async def test_failure_source_is_bounded_before_retry_or_gate(kind):
    store, bus, client = user_api()
    card = task("tsk_report", state="working")
    card.dispatch_spec = {"goal":card.goal}
    card.model_policy, card.working_state, card.artifacts, card.wake_round = {}, {}, [], 0
    store.add(card)
    async with client:
        receipt = await client.post(API+"/messages", json={
            "client_message_id":"ask", "task_ref":card.id, "text":"请交付验收报告。"})
        assert receipt.status_code == 200
        turn = receipt.json()["turn_id"]

    async def stream(system, *_):
        assert "报告交付" in system and "不能用这份说明代替执行凭据" in system
        if kind == "model":
            yield StreamEvent(kind="error", error="AuthenticationError: PRIVATE-body")
            return
        if kind == "timeout":
            raise TimeoutError("PRIVATE-body")
        if kind == "other":
            raise ValueError("PRIVATE-body")
        # A valid lookup with side effects is rejected only at the ledger boundary.
        text = ('{"action":"lookup","reply":"PRIVATE-body","commitments":[{"id":"c1","text":"x","done":false}]}' if kind == "ledger"
                else '{"action":"PRIVATE-body"}')
        yield StreamEvent(kind="text_delta", text=text)
        yield StreamEvent(kind="message_end")

    runner = TurnRunner(store, REGISTRY, bus, SimpleNamespace(), stream_fn=stream, catalog=SimpleNamespace())
    runner.claim_next = lambda _sid: None
    if kind == "config":
        runner._turn_stream = lambda _: (None, "PRIVATE-body")
    for i in range(3):
        if i:
            store.get(S.Setting, ("turn_owner", turn)).value["lease_until"] = (utcnow()-timedelta(seconds=1)).isoformat()
        result = await runner.process(turn)
        failed = [e for e in store.of(S.Event) if e.kind == "coordination_failed"]
        assert len(failed) == i+1
        assert failed[-1].detail == dict(turn=turn, stage="协调", failures=i+1, retry=i<2, failure_kind=kind)
        assert not store.of(S.Job)
        if i < 2:
            assert result.status == "pending" and not store.of(S.Gate)
    assert result.status == "failed" and card.state == "waiting" and len(store.of(S.Gate)) == 1
    assert all("PRIVATE" not in str((e.detail,e.summary)) for e in store.of(S.Event))
    assert "PRIVATE" not in str(store.of(S.Gate)[0].payload)
    event, = [e for e in store.of(S.Event) if e.kind == "coordination"]
    assert event.detail["requested_action"] is None and event.detail["action"] == "ask"
    assert event.detail["state"] == "waiting" and "coverage_gaps" not in event.detail


class AuditStore(Store):
    def add(self, row):
        super().add(row)
        if isinstance(row, S.Event):
            self.last = row


@pytest.mark.parametrize("request_action", ["done", "ask", "wait"])
def test_report_delivery_is_not_approval_and_unchecked_coverage_is_absent(request_action):
    db = AuditStore("根据材料逐项汇报，给出验收报告。")
    text = "已核对合成记录，2项检查通过，1项未运行。整体未通过。"
    assert db.ingest(text).status == "accepted"
    assert db.job.state == "done" and db.task.state == "working"
    plan = TurnCommit("test", "owner", 1, text, card={"action":request_action}, version=db.task.wake_version)
    reduce_card(db,db.task,SimpleNamespace(role="wake"),plan,TurnPublication(status="done"))
    event = db.last
    assert event.kind == "coordination" and event.detail["eligible_jobs"] == 1
    assert event.detail["requested_action"] == event.detail["action"] == request_action
    assert event.detail["state"] == db.task.state and text not in str(event.detail)
    if request_action == "done":
        assert db.task.state == "done" and db.task.latest_result == text and not db.created_gates
        assert event.detail["coverage_gaps"] == 0
    else:
        assert db.task.state == "waiting" and db.created_gates[0].kind == "clarify"
        assert "coverage_gaps" not in event.detail


@pytest.mark.parametrize("exhausted", [False, True])
def test_unfulfilled_execution_stays_incomplete(exhausted):
    db = AuditStore("先核对记录，再实际核验剩余项并交付报告。")
    assert db.ingest("核对合成记录，2项检查通过。").status == "accepted"
    db.task.working_state["commitments"] = [{"id":"verify", "text":"核验剩余项", "done":False}]
    if exhausted:
        db.task.wake_round = 5
    db.finish("全部通过。")
    assert db.job.state == "done" and db.last.detail["pending_commitments"] == 1
    assert db.last.detail["requested_action"] == "done"
    assert "核验剩余项" not in str(db.last.detail)
    if exhausted:
        assert db.last.detail["action"] == "ask" and db.task.state == "waiting"
        assert len(db.created_gates) == 1
    else:
        assert db.last.kind == "delivery_incomplete" and db.task.state == "working" and not db.created_gates


def test_accepted_brief_cannot_hide_rejected_report():
    db = AuditStore("汇报检查状态，交付一份报告。")
    assert db.ingest("检查项1通过。检查项2通过。检查项3未执行。",
                     displayed="已核对记录，2项通过。").status == "accepted"
    db.finish("整体通过。")
    assert db.job.state == "done" and db.task.state == "working"
    assert db.last.kind == "delivery_incomplete" and db.last.detail["coverage_gaps"] > 0


def test_preexisting_gate_wins_even_with_report_and_done_request():
    db = AuditStore("核对数据并交付一份报告。")
    assert db.ingest("已核对清单，3项记录一致。").status == "accepted"
    gate = S.Gate(id="pending", task_id=db.task.id, session_id=db.task.session_id, kind="approval",
                  state="open", payload={"question":"仍待人工批准"}, created_at=utcnow())
    db.add(gate)
    db.finish("已交付。")
    assert db.last.detail["requested_action"] == "done" and db.last.detail["action"] == "wait"
    assert db.last.detail["state"] == "waiting" and db.task.phase == "approval"
    assert db.created_gates == [gate] and gate.state == "open"
