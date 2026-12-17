"""Verified three-line followups via real owner/Worker API and a controlled report."""
import hashlib

import pytest
from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_app.report_format import _three_lines, format_plan
from pivot_ledger import LedgerError, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow
from tests.test_app_router import _await_terminal
from tests.test_composer import _settings
from tests.test_worker import _TestClientAdapter


@pytest.mark.parametrize("separator", ["\n", "／"])
def test_reformat_bound_current_report_only(database, tmp_path, separator):
    calls = []

    async def dispatch(*_):
        calls.append(1)
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"核对","title":"核对"}')
        yield StreamEvent(kind="message_end")

    settings = _settings(database, tmp_path)
    app = create_app(settings, stream_fn=dispatch)
    with TestClient(app) as cli:
        ledger = app.state.ledger
        worker = _TestClientAdapter(cli)
        labels = {"os": "linux", "git": "1"}
        worker.enroll(ledger.create_join_code(), "format-worker", labels, 1)
        endpoint = "/api/v1/user/messages"
        cli.post(endpoint, json={"client_message_id": "seed", "text": "把三句事实写成三行短报告"}).raise_for_status()
        task, = _await_terminal(cli, "seed")["tasks"]
        target = task["id"]
        job = worker.claim(1, labels, [{"name": "claude-code"}])
        assert job["task_id"] == target
        facts = ['甲批（42 件）"SIGNED_OK"', '乙批 (17) `batch-a.json`', '丙批 https://example.invalid/qa/r10?case=A2&mark=%22ok%22']
        data = ("原始输入：" + separator.join(facts) + "\n结论说明：以上三项已核对").encode()
        ref = worker.upload_artifact(data, job_id=job["job_id"], lease_token=job["lease_token"], kind="report", title="事实.md")
        event = {"event_id": "current", "kind": "completed", "job_id": job["job_id"], "summary": "本轮核对完成",
                 "fencing_token": job["fencing_token"], "occurred_at": utcnow().isoformat(), "artifacts": [ref]}
        assert worker.send_event(event, lease_token=job["lease_token"])["status"] == "accepted"
        url = f"/api/v1/user/tasks/{target}"
        before = cli.get(url).json()["task"]
        assert before["state"] == "done" and before["artifacts"][0]["sha256"] == hashlib.sha256(data).hexdigest()

        def ask(cid, text, **kwargs):
            payload = {"client_message_id": cid, "text": text, **kwargs}
            receipt = cli.post(endpoint, json=payload).json()
            snap = _await_terminal(cli, cid)
            assert not snap["gates"] and len(snap["tasks"]) == 1
            return next(m for m in snap["messages"] if m["turn_id"] == receipt["turn_id"] and m["role"] == "assistant")

        prompt = "只改格式，不改事实。换成三行。"
        assert "指定" in ask("none", prompt)["text"]
        for response in (ask("explicit", prompt, task_ref=target), ask("named", f"请对 {target}：{prompt}"),
                         ask("literal", f"把 {target} 的原报告改成三行，保留数字、代码、引号和链接")):
            assert response["text"] == "\n".join(facts)
            assert response["blocks"] == [{"kind": "task_ref", "task_id": target}]
        assert "新依据" in ask("mixed", "改三行并把甲批改成已退回", task_ref=target)["text"]
        assert "新依据" in ask("mixed-no-ref", "请改三行并把甲批标为已退回")["text"]
        assert "指定" in ask("mismatch", "tsk_other，" + prompt, task_ref=target)["text"]
        # A peer reuses the same client ID but must not read the web session’s report.
        peer = ledger.accept_message("im:wecom:other", "named", f"{target}：{prompt}", channel="wecom")
        claim = ledger.claim_turn(peer.turn_id, "peer")
        with ledger.readonly() as db:
            plan = format_plan(db, claim.message, settings, peer.turn_id, "peer", claim.attempt)
        assert plan.report_ref is None and facts[0] not in plan.reply
        ledger.commit_turn(plan)
        assert cli.get(url).json()["task"] == before and cli.get(ref["uri"]).content == data
        with ledger.readonly() as db:
            assert db.query(S.Job).count() == 1
        # The same length is not enough; the on-disk bytes must match the accepted SHA.
        path = settings.artifacts_dir / ref["sha256"]
        path.write_bytes(data.replace(b"42", b"33"))
        assert "无法" in ask("corrupt", prompt, task_ref=target)["text"]
        assert len(calls) == 1
        path.write_bytes(data)
        pending = ledger.accept_message("user:primary", "race", prompt, channel="web", task_ref=target)
        claim = ledger.claim_turn(pending.turn_id, "race")
        with ledger.readonly() as db:
            plan = format_plan(db, claim.message, settings, pending.turn_id, "race", claim.attempt)
        assert plan.reply == "\n".join(facts)
        ledger.create_task("new-iteration", TaskSpec(title="续作", goal="重做", plugin="research", continue_task=target))
        with pytest.raises(LedgerError, match="报告已变化"):
            ledger.commit_turn(plan)


@pytest.mark.parametrize("raw", ['"一／二／三"', '一／二', '一\n二\n三\n四', '一\n二\npassword=private'])
def test_no_guessing_ambiguous_or_redacted_facts(raw):
    assert _three_lines(raw) is None


def test_explicit_pending_addendum_still_updates_job(database, tmp_path):
    app = create_app(_settings(database, tmp_path))
    with TestClient(app) as cli:
        ledger = app.state.ledger
        card = ledger.create_task("current", TaskSpec(title="核对", goal="核对批次", plugin="research"))
        payload = {"client_message_id": "add", "task_ref": card.id, "text": "追加：改成三行"}
        cli.post("/api/v1/user/messages", json=payload).raise_for_status()
        snap = _await_terminal(cli, "add")
        assert "已将追加要求写入" in snap["messages"][-1]["text"]
        with ledger.readonly() as db:
            job = db.query(S.Job).one()
            assert job.task_id == card.id and payload["text"] in job.envelope["goal"]
