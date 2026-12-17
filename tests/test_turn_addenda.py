"""Real chat/ledger entry points, scripted router and simulated Worker receipts."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_ledger import LedgerError, TaskSpec, WorkerEventKind, WorkerEventV2, schema as S
from pivot_ledger.addenda import resolve_addendum
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import canonical_json, sha256_text, utcnow
from tests.test_app_router import _await_terminal
from tests.test_composer import _settings
from tests.test_ledger import _enroll
from tests.test_worker import _TestClientAdapter


TEXT = {
    "A": "只读核对移动端验收记录：Android 已测、iOS 未测，出风险摘要。",
    "B": "另派独立只读任务：预算已批、上线待定，整理两条简报。",
    "C": "给刚才移动端验收那张卡追加：按平台分组，不能把未测写成通过。",
}


@pytest.mark.parametrize("order", ["ABC", "ACB"])
def test_user_addition_reaches_only_the_named_task_and_only_once(database, tmp_path, order):
    calls = []

    async def stream(system, messages, _tools):
        prompt = messages[0]["content"][-1]["text"].split("## 当前用户消息\n")[-1]
        calls.append(prompt)
        # The new request is explicit. A mistaken model continuation must not steal task A.
        action = {"kind": "dispatch", "plugin": "research", "title": "风险摘要", "goal": prompt}
        if prompt == TEXT["B"]:
            action.update(continue_task="tsk_wrong", goal="wrong old goal")
        yield StreamEvent(kind="text_delta", text=json.dumps(action))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    app = create_app(_settings(database, tmp_path), stream_fn=stream)
    with TestClient(app) as cli:
        receipts = {}
        for cid in order:
            body = {"client_message_id": cid, "text": TEXT[cid]}
            receipts[cid] = cli.post("/api/v1/user/messages", json=body).json()
        snap = _await_terminal(cli, order[-1])
        assert calls == [TEXT["A"], TEXT["B"]]
        assert len(snap["tasks"]) == 2 and len(snap["messages"]) == 6
        for cid in order:
            reply = [m for m in snap["messages"] if m["turn_id"] == receipts[cid]["turn_id"]]
            assert len(reply) == 2 and all(m["status"] == "done" for m in reply)
            dup = cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": TEXT[cid]}).json()
            assert dup["duplicate"] and dup["turn_id"] == receipts[cid]["turn_id"]
        a = next(t for t in snap["tasks"] if t["goal"] == "风险摘要")
        b = next(t for t in snap["tasks"] if t["id"] != a["id"])
        assert b["parent_task_id"] is None
        for m in snap["messages"]:
            if m["turn_id"] == receipts["C"]["turn_id"]:
                assert [r["task_id"] for r in m["blocks"] if r["kind"] == "task_ref"] == [a["id"]]
        events = cli.get("/api/v1/user/tasks/" + a["id"]).json()["events"]
        assert sum(e["kind"] == "task_addendum" for e in events) == 1
        ledger = app.state.ledger
        with ledger.readonly() as db:
            jobs = db.scalars(select(S.Job)).all()
            assert len(jobs) == 2
            for job in jobs:
                env = dict(job.envelope)
                assert env.pop("envelope_hash") == "sha256:" + sha256_text(canonical_json(env))
        wid = _enroll(ledger)
        claimed = [ledger.claim_job(wid, 1) for _ in range(2)]
        goals = {c.task_id: c.envelope["goal"] for c in claimed}
        assert goals[a["id"]] == TEXT["A"] + "\n\n用户追加要求：" + TEXT["C"]
        assert goals[b["id"]] == TEXT["B"]


@pytest.mark.parametrize("decision", ["accept", "rework"])
def test_started_addition_keeps_original_and_requires_review_before_downstream(database, tmp_path, decision):
    app = create_app(_settings(database, tmp_path))
    with TestClient(app) as cli:
        ledger = app.state.ledger
        worker = _TestClientAdapter(cli)
        wid, _ = worker.enroll(ledger.create_join_code(), "revision-worker",
                               {"os": "linux", "git": "1", "executor:claude-code": "fake-1.0"}, 1)
        a = ledger.create_task("a", TaskSpec(title="移动端验收", goal=TEXT["A"], plugin="research"))
        claim = ledger.claim_job(wid, 1)
        ledger.create_task("d", TaskSpec(title="依赖", goal="只读复核", plugin="research", after_task=a.id))
        payload = {"client_message_id": "append", "text": "追加：按平台分组", "task_ref": a.id}
        cli.post("/api/v1/user/messages", json=payload).raise_for_status()
        snap = _await_terminal(cli, "append")
        assert "待修订" in snap["messages"][-1]["text"]
        assert cli.post("/api/v1/user/messages", json=payload).json()["duplicate"]
        with ledger.readonly() as db:
            assert db.get(S.Job, claim.job_id).envelope == claim.envelope
        # An upstream summary alone cannot satisfy the dependent job. The real
        # report must still go to review because the owner amended the leased job.
        summary = WorkerEventV2(event_id="e_summary", job_id=claim.job_id,
                                  fencing_token=claim.envelope["fencing_token"],
                                  kind=WorkerEventKind.COMPLETED, occurred_at=utcnow(),
                                  summary="已检查 2 平台，iOS 未测", lease_token=claim.lease_token)
        assert ledger.ingest_event(wid, summary).status == "rejected_receipt"
        assert ledger.claim_job(wid, 1).job_id is None
        report = worker.upload_artifact("移动端验收：Android 已测，iOS 未测。".encode(),
                                        job_id=claim.job_id, lease_token=claim.lease_token,
                                        kind="report", title="原始验收.md")
        completed = WorkerEventV2.model_validate({
            **summary.model_dump(by_alias=True), "event_id": "e_done", "artifacts": [report],
        })
        assert ledger.ingest_event(wid, completed).status == "accepted"
        detail = cli.get("/api/v1/user/tasks/" + a.id).json()
        assert detail["task"]["state"] == "waiting"
        assert "追加" in detail["task"]["next_action"]
        assert [g["kind"] for g in detail["gates"] if g["state"] == "open"] == ["review"]
        assert ledger.claim_job(wid, 1).job_id is None
        gate = next(g for g in detail["gates"] if g["state"] == "open")
        request = {"decision_id": "review", "decision": decision, "text": "保留事实"}
        path = f"/api/v1/user/gates/{gate['id']}/resolve"
        cli.post(path, json=request).raise_for_status()
        cli.post(path, json=request).raise_for_status()
        next_job = ledger.claim_job(wid, 1)
        if decision == "rework":
            assert next_job.task_id == a.id and next_job.job_id != claim.job_id
            assert next_job.envelope["goal"] == TEXT["A"] + "\n\n用户追加要求：" + payload["text"]
            assert next_job.envelope["rework_note"] == request["text"]
        else:
            assert next_job.task_id != a.id and next_job.envelope["upstream"][0]["job_id"] == claim.job_id
        assert ledger.claim_job(wid, 1).job_id is None
        if decision == "rework":
            body = "Android：已测。\niOS：未测，风险待核实，不能判定通过。"
            revised = worker.upload_artifact(body.encode(), job_id=next_job.job_id, lease_token=next_job.lease_token,
                                             kind="report", title="分平台验收.md")
            receipt = WorkerEventV2(event_id="e_revised", job_id=next_job.job_id,
                                    fencing_token=next_job.envelope["fencing_token"], lease_token=next_job.lease_token,
                                    kind=WorkerEventKind.COMPLETED, occurred_at=utcnow(),
                                    summary=body, artifacts=[revised])
            assert ledger.ingest_event(wid, receipt).status == "accepted"
            card = cli.get(f"/api/v1/user/tasks/{a.id}").json()["task"]
            assert card["id"] == a.id and card["state"] == "done"
            assert [ref["sha256"] for ref in card["artifacts"]] == [report["sha256"], revised["sha256"]]
            assert cli.get(card["artifacts"][-1]["uri"]).content.decode() == body
            downstream = ledger.claim_job(wid, 1)
            source, = downstream.envelope["upstream"]
            assert (source["job_id"], source["sha256"]) == (next_job.job_id, revised["sha256"])


def test_reject_ambiguous_foreign_conflicting_unsafe_or_stale_target(database, tmp_path):
    app = create_app(_settings(database, tmp_path))
    with TestClient(app) as cli:
        ledger = app.state.ledger

        def task(key, **kw):
            return ledger.create_task(key, TaskSpec(title="移动端验收", goal="只读检查", plugin="research", **kw))
        a, b, other, external = task("a"), task("b"), task("c", session_id="other"), task("d", access="external")
        for cid, text, target in [
            ("amb", TEXT["C"], None), ("foreign", f"给{other.id}追加：其他", None),
            ("conflict", f"给{a.id}追加：别的卡", b.id), ("external", "追加：别的要求", external.id),
        ]:
            body = {"client_message_id": cid, "text": text, "task_ref": target}
            cli.post("/api/v1/user/messages", json=body).raise_for_status()
            snap = _await_terminal(cli, cid)
            assert snap["messages"][-2]["status"] == "failed"
            assert len(snap["tasks"]) == 3
        message = ledger.accept_message("user:primary", "stale", "追加：后续", channel="web", task_ref=a.id)
        claim = ledger.claim_turn(message.turn_id, "runner")
        with ledger.readonly() as db:
            ref = resolve_addendum(db, message.session_id, "", a.id)
        ledger.cancel_task("cancel", a.id, "user")
        with pytest.raises(LedgerError, match="追加目标已变化"):
            ledger.commit_turn(TurnCommit(message.turn_id, "runner", claim.attempt, "", addendum=ref))
        with ledger.readonly() as db:
            assert db.scalar(select(S.Event).where(S.Event.kind == "task_addendum")) is None
            assert all(j.envelope["goal"] == "只读检查" for j in db.scalars(select(S.Job)))
