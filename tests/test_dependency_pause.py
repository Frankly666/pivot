"""Real PostgreSQL, chat and app process restart; scripted router and Worker receipts."""
import json
import multiprocessing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_ledger import LedgerError, TaskSpec, schema as S
from tests.test_app_router import _await_terminal
from tests.test_composer import _settings
from tests.test_delivery_restore import _event, _upload
from tests.test_ledger import _enroll

PAUSE = "先暂停下游；不要使用这份报告，等我补第3项实测证据"
PATH = "/api/v1/user/messages"
SPEC = TaskSpec(title="上游", goal="核对实测证据", plugin="research")


def _send(cli, cid, text, target=None):
    body = {"client_message_id": cid, "text": text, "task_ref": target}
    result = cli.post(PATH, json=body)
    result.raise_for_status()
    snap = _await_terminal(cli, cid)
    reply, = [m for m in snap["messages"] if m["turn_id"] == result.json()["turn_id"] and m["role"] == "assistant"]
    return reply["text"]


def _before_restart(database, tmp_path, channel):
    async def route(*_):
        decision = {"kind": "answer", "text": "已排队", "dispatches": [
            {"title": SPEC.title, "goal": SPEC.goal, "plugin": "research"},
            {"title": "下游", "goal": "按实测判断", "plugin": "research", "after_task": "$1"},
        ]}
        yield StreamEvent(kind="text_delta", text=json.dumps(decision))
        yield StreamEvent(kind="message_end")

    app = create_app(_settings(database, tmp_path), stream_fn=route)
    with TestClient(app) as cli:
        ledger = app.state.ledger
        wid = _enroll(ledger)
        _send(cli, "pair", "先核对实测，再按报告判断")
        first = ledger.claim_job(wid, 1)
        assert first.job_id and first.lease_token and not ledger.claim_job(wid, 1).job_id
        reply = _send(cli, "pause", PAUSE)
        with ledger.readonly() as db:
            child = db.scalars(select(S.Task).where(S.Task.after_task_id == first.task_id)).one()
            assert "已暂停" in reply and child.id in reply and child.state == "waiting"
            assert db.get(S.Job, first.job_id).state == "leased"
            child_job = db.scalars(select(S.Job).where(S.Job.task_id == child.id)).one()
            assert child_job.attempts == 0 and child_job.state == "pending"
            channel.send((wid, first, child.id, child_job.id))


def test_owner_pause_rejects_old_source_across_server_restart(database, tmp_path):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_before_restart, args=(database, tmp_path, child))
    proc.start()
    proc.join(timeout=20)
    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=5)
    assert proc.exitcode == 0
    wid, first, tid, jid = parent.recv()

    async def revise(*_):
        action = {"kind": "dispatch", "title": "补测", "goal": "第3项已补测", "plugin": "research",
                  "continue_task": first.task_id}
        yield StreamEvent(kind="text_delta", text=json.dumps(action))
        yield StreamEvent(kind="message_end")

    app = create_app(_settings(database, tmp_path), stream_fn=revise)
    with TestClient(app) as cli:
        ledger = app.state.ledger
        assert cli.post(PATH, json={"client_message_id": "pause", "text": PAUSE}).json()["duplicate"]
        assert not ledger.claim_job(wid, 1).job_id
        old = _upload(ledger, wid, first, "第3项未测")
        completion = _event(first, "old", refs=[old])
        assert ledger.ingest_event(wid, completion).status == "accepted"
        assert ledger.ingest_event(wid, completion).status == "duplicate"
        assert ledger.ingest_event(wid, {**completion, "event_id": "late"}).status == "rejected_terminal"
        assert not ledger.claim_job(wid, 1).job_id
        assert "未恢复" in _send(cli, "early", "恢复下游", tid)
        with pytest.raises(LedgerError, match="暂停"):
            ledger.create_task("bypass", replace(SPEC, continue_task=tid))
        assert not ledger.claim_job(wid, 1).job_id
        _send(cli, "new", "补充证据，第3项已补测，重新核对", first.task_id)
        fresh = ledger.claim_job(wid, 1)
        assert fresh.task_id == first.task_id and fresh.job_id != first.job_id
        ref = _upload(ledger, wid, fresh, "第3项补测未通过")
        assert ledger.ingest_event(wid, _event(fresh, "new", refs=[ref])).status == "accepted"
        assert not ledger.claim_job(wid, 1).job_id
        assert "已恢复" in _send(cli, "resume", "恢复下游", tid)
        active = ledger.claim_job(wid, 1)
        assert active.job_id == jid
        assert active.envelope["upstream"] == [{"task_id": fresh.task_id, "job_id": fresh.job_id,
            "iteration": 2, "sha256": ref["sha256"], "size": ref["size"]}]
        for source, digest, expected in [(first, old, "rejected_receipt"), (fresh, ref, "accepted")]:
            body = f"整体未通过\ntask_id={source.task_id}；\njob_id={source.job_id}，sha256={digest['sha256']}"
            receipt = _event(active, "verify_" + source.job_id, refs=[_upload(ledger, wid, active, body)])
            assert ledger.ingest_event(wid, receipt).status == expected
        assert ledger.ingest_event(wid, receipt).status == "duplicate"
        with ledger.readonly() as db:
            assert db.get(S.Task, tid).state == "done"
            for job_id in (first.job_id, jid):
                assert db.get(S.Job, job_id).attempts == 1
                assert len(db.scalars(select(S.Event).filter_by(job_id=job_id, kind="completed")).all()) == 1
            kinds = db.scalars(select(S.Event.kind).where(S.Event.job_id == jid)).all()
            for kind in ("dependency_paused", "dependency_resumed", "source_bound"):
                assert kinds.count(kind) == 1


def test_plain_pause_is_scoped_and_works_without_a_model(database, tmp_path):
    app = create_app(replace(_settings(database, tmp_path, fake=False), model_api_key=""))
    with TestClient(app) as cli:
        ledger = app.state.ledger
        wid = _enroll(ledger)
        first = ledger.create_task("one", SPEC)
        child = replace(SPEC, after_task=first.id)
        a, b = ledger.create_task("two", child), ledger.create_task("three", child)
        assert "唯一" in _send(cli, "ambiguous", "暂停下游")
        assert "未执行" in _send(cli, "wrong", f"暂停下游 {b.id}", a.id)
        assert "已暂停" in _send(cli, "pause", "暂停下游", a.id)
        snap = cli.get("/api/v1/user/snapshot").json()
        assert not snap["paused"] and len(snap["tasks"]) == 3
        source = ledger.claim_job(wid, 1)
        ref = _upload(ledger, wid, source, "核对结果：已测")
        assert ledger.ingest_event(wid, _event(source, "source", refs=[ref])).status == "accepted"
        assert ledger.claim_job(wid, 1).task_id == b.id and not ledger.claim_job(wid, 1).job_id
        assert "未执行" in _send(cli, "too-late", "暂停下游", b.id)
        assert "已恢复" in _send(cli, "resume", f"恢复下游 {a.id}")
        assert ledger.claim_job(wid, 1).task_id == a.id


def test_legacy_followup_requires_accepted_evidence_after_cancelled_source(database, tmp_path):
    app = create_app(_settings(database, tmp_path))
    with TestClient(app) as cli:
        ledger = app.state.ledger
        worker = _enroll(ledger)
        upstream = ledger.create_task("up", SPEC)
        first = ledger.claim_job(worker, 1)
        abandoned = _upload(ledger, worker, first, "旧报告未验收")
        ledger.cancel_task("cancel", upstream.id, "user")
        follow = cli.post(f"/api/v1/user/tasks/{upstream.id}/followup",
                          json={"plugin": "research", "title": "继续", "goal": "独立复核"})
        follow.raise_for_status()
        assert "上游已取消" in follow.json()["next_action"]
        assert not ledger.claim_job(worker, 1).job_id
        ledger.create_task("redo", replace(SPEC, continue_task=upstream.id))
        fresh = ledger.claim_job(worker, 1)
        assert fresh.task_id == upstream.id and fresh.job_id != first.job_id
        assert not ledger.claim_job(worker, 1).job_id
        ref = _upload(ledger, worker, fresh, "新报告已核对")
        assert ledger.ingest_event(worker, _event(fresh, "fresh", refs=[ref])).status == "accepted"
        downstream = ledger.claim_job(worker, 1)
        assert downstream.task_id == follow.json()["id"]
        bound, = downstream.envelope["upstream"]
        assert bound["job_id"] == fresh.job_id and bound["sha256"] == ref["sha256"] != abandoned["sha256"]


def test_declined_report_cannot_be_reused_by_new_job_or_after_resume(database, tmp_path):
    app = create_app(_settings(database, tmp_path))
    with TestClient(app) as cli:
        ledger = app.state.ledger
        wid = _enroll(ledger)
        up = ledger.create_task("up", SPEC)
        down = ledger.create_task("down", replace(SPEC, after_task=up.id))

        def complete(seq, body):
            if seq:
                ledger.create_task(f"round-{seq}", replace(SPEC, continue_task=up.id))
            claim = ledger.claim_job(wid, 1)
            assert claim.task_id == up.id
            ref = _upload(ledger, wid, claim, body)
            assert ledger.ingest_event(wid, _event(claim, f"report-{seq}", refs=[ref])).status == "accepted"
            return ref["sha256"]

        old = complete(0, "仅有旧证据")
        assert "已暂停" in _send(cli, "refuse", PAUSE, down.id)
        assert complete(1, "仅有旧证据") == old
        assert "未恢复" in _send(cli, "bad", "恢复下游", down.id)
        assert not ledger.claim_job(wid, 1).job_id
        assert complete(2, "补充证据：第三项未执行") != old
        assert "已恢复" in _send(cli, "good", "恢复下游", down.id)
        assert complete(3, "仅有旧证据") == old
        assert not ledger.claim_job(wid, 1).job_id
        new = complete(4, "补充证据：第三项未通过")
        claim = ledger.claim_job(wid, 1)
        assert claim.task_id == down.id and claim.envelope["upstream"][0]["sha256"] == new


def test_formatting_and_foreign_commands_leave_dependency_untouched(database, tmp_path):
    app = create_app(_settings(database, tmp_path))
    with TestClient(app) as cli:
        ledger = app.state.ledger
        a = ledger.create_task("up", SPEC)
        b = ledger.create_task("down", replace(SPEC, after_task=a.id))
        c = ledger.create_task("peer", replace(SPEC, session_id="other"))
        d = ledger.create_task("foreign", replace(SPEC, session_id="other", after_task=c.id))
        for idx, text in enumerate(("只改格式，不改事实。换成三行。", "请把「暂停下游」改成三行。", "不要暂停下游")):
            _send(cli, f"fmt-{idx}", text, b.id)
        assert "未执行" in _send(cli, "foreign", f"暂停下游 {d.id}")
        with ledger.readonly() as db:
            assert all(db.get(S.Task, tid).state == "queued" for tid in (b.id, d.id))
            assert not db.scalar(select(S.Event).where(S.Event.kind == "dependency_paused"))
