"""Real PostgreSQL, API and WorkerHost. The router and model are deterministic test doubles."""

import hashlib
import json
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_ledger import Ledger, LedgerError, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow
from pivot_worker import ClaudeCodeExecutor, FakeExecutor, WorkerConfig, WorkerHost
from tests.test_app_router import _await_terminal
from tests.test_worker import _TestClientAdapter


class _ReportExecutor(ClaudeCodeExecutor):
    """Use the product prompt and result parser; read the actual bound file in a child."""

    def probe(self):
        return FakeExecutor("claude-code").probe()

    def build_cmd(self, job, workspace, **kwargs):
        prompt = super().build_cmd(job, workspace, **kwargs)[2]
        return [sys.executable, "-c", """
import json, re, sys
from pathlib import Path
prompt = sys.argv[1]
if "必须读取已验收上游报告" in prompt:
    report = Path(prompt.split("必须读取已验收上游报告 ")[1].split("，")[0]).read_text()
    value = int(re.search(r"数字=(\\d+)", report)[1])
    text = f"计算结果={value * 2}\\n" + prompt.splitlines()[-1]
else:
    text = "原始材料：" + "注" * 200 + "\\n上游结论：\\n" + prompt
print(json.dumps({"type": "result", "is_error": False, "result": text}))
""", prompt]


def _cfg(database, tmp_path):
    return replace(AppSettings.from_env(root_dir=Path(__file__).resolve().parents[1], database_url=database),
                   use_fake_router=True, artifacts_dir=tmp_path / "art", attachments_dir=tmp_path / "att")


@pytest.mark.parametrize("number", [42, 17])
def test_bound_report_through_messages_claim_worker_and_user_artifact(database, tmp_path, number):
    async def stream(*args):
        decision = {"kind": "answer", "text": "两项已排队", "dispatches": [
            {"title": "材料核对", "plugin": "research", "goal": f"数字={number}"},
            {"title": "计算", "plugin": "research", "goal": "将上游报告给出的数乘二", "after_task": "$1"},
        ]}
        yield StreamEvent(kind="text_delta", text=json.dumps(decision))
        yield StreamEvent(kind="message_end")

    app = create_app(_cfg(database, tmp_path), stream_fn=stream)
    with TestClient(app) as http:
        client = _TestClientAdapter(http)
        labels = {"os": "linux", "git": "1"}
        wid, sec = client.enroll(app.state.ledger.create_join_code(), "test-worker", labels, 2)
        host = WorkerHost(WorkerConfig("http://testserver", wid, sec, "test-worker", labels,
                                       state_dir=tmp_path / "agent"),
                          client=client, executors={"claude-code": _ReportExecutor()})
        http.post("/api/v1/user/messages", json={"client_message_id": "chain", "text": "核对后再计算"}).raise_for_status()
        snapshot = _await_terminal(http, "chain")
        assert len(snapshot["tasks"]) == 2
        first = host._claim(0)
        assert first and not first["upstream"] and host._claim(0) is None
        assert host.execute_job(first)["status"] == "accepted"
        record = http.get("/api/v1/user/tasks/" + first["task_id"]).json()["task"]
        assert record["state"] == "done"
        digest = record["artifacts"][0]["sha256"]
        second = host._claim(0)
        ref, = second["upstream"]
        assert (ref["task_id"], ref["job_id"], ref["sha256"]) == (first["task_id"], first["job_id"], digest)
        url = f"/api/v1/worker/artifacts/{digest}"
        headers = {"X-Pivot-Job": second["job_id"], "X-Pivot-Lease": second["lease_token"]}
        assert client._request("GET", url, extra_headers={**headers, "X-Pivot-Lease": "wrong"})[0] == 403
        assert client._request("GET", url, extra_headers=headers)[0] == 200
        assert host.execute_job(second)["status"] == "accepted"
        assert client._request("GET", url, extra_headers=headers)[0] == 403
        detail = http.get("/api/v1/user/tasks/" + second["task_id"]).json()
        assert detail["task"]["state"] == "done"
        assert sum(e["kind"] == "source_bound" for e in detail["events"]) == 1
        data = http.get(detail["task"]["artifacts"][0]["uri"]).content.decode()
        assert f"计算结果={number * 2}" in data and digest in data
        assert not list((tmp_path / "agent").glob("source-*"))


def _event(claim, eid, *, summary="核对后有明确结论", refs=()):
    return {"event_id": eid, "job_id": claim.job_id, "fencing_token": claim.envelope["fencing_token"],
            "lease_token": claim.lease_token, "occurred_at": utcnow(), "kind": "completed", "summary": summary,
            "detail": {"points": ["用量 in=12 out=23"]}, "artifacts": list(refs)}


def _upload(ledger, worker, claim, body):
    data = body.encode()
    return ledger.put_artifact(worker, claim.job_id, hashlib.sha256(data).hexdigest(), "report", "r.md",
                               len(data), lease_token=claim.lease_token, content=data).model_dump(mode="json")


def test_negative_missing_foreign_stale_and_wrong_source(database):
    led = Ledger(database)
    try:
        wid = led.enroll(led.create_join_code(), "worker", {"executor:claude-code": "1"}, 1).worker_id
        spec = TaskSpec(title="核对", goal="产出报告", plugin="research")
        up = led.create_task("one", spec)
        for i, invalid in enumerate((replace(spec, after_task="tsk_missing"),
                                     replace(spec, session_id="other", after_task=up.id))):
            with pytest.raises(LedgerError, match="上游任务"):
                led.create_task(f"deny{i}", invalid)
        down = led.create_task("two", replace(spec, after_task=up.id, priority=0))
        a = led.claim_job(wid, 1)
        assert a.task_id == up.id and led.claim_job(wid, 1).job_id is None
        ref = _upload(led, wid, a, "核对结果：材料未齐")
        bad = _upload(led, wid, a, "已完成")
        for event in (_event(a, "no-body"), _event(a, "placeholder-body", refs=[bad]),
                      _event(a, "usage-only", summary="done", refs=[ref])):
            assert led.ingest_event(wid, event).status == "rejected_receipt"
            assert led.claim_job(wid, 1).job_id is None
        late = utcnow() + timedelta(minutes=3)
        assert led.ingest_event(wid, _event(a, "late", refs=[ref]), now=late).status == "rejected_stale_fencing"
        led.expire(late)
        retry = led.claim_job(wid, 1, now=late + timedelta(minutes=1))
        assert retry.job_id == a.job_id
        assert led.ingest_event(wid, _event(retry, "prior-fence", refs=[ref])).status == "rejected_receipt"
        short = _upload(led, wid, retry, "无需再查")
        assert led.ingest_event(wid, _event(retry, "no-reason", summary="无需再查", refs=[short])).status == "rejected_receipt"
        ref = _upload(led, wid, retry, "无需再查：" + "材料" * 100 + "\n核对结果：由于材料未齐，不能判定通过。")
        assert led.ingest_event(wid, _event(retry, "current", summary="无需再查", refs=[ref])).status == "accepted"
        b = led.claim_job(wid, 1)
        assert b.task_id == down.id
        cite = f"task_id={a.task_id}; job_id={a.job_id}; sha256={ref['sha256']}"
        for i, body in enumerate(["只有结论", cite, "已完成\n" + cite, "资料残缺\n" + cite.replace(a.job_id, "job_wrong")]):
            assert led.ingest_event(wid, _event(b, f"bad{i}", refs=[_upload(led, wid, b, body)])).status == "rejected_receipt"
        good = _upload(led, wid, b, "资料残缺\n" + cite)
        led.create_task("new-round", replace(spec, continue_task=up.id))
        assert led.ingest_event(wid, _event(b, "stale", refs=[good])).status == "rejected_receipt"
        with led.readonly() as db:
            assert db.get(S.Task, down.id).state == "working" and not db.get(S.Task, down.id).artifacts
    finally:
        led.dispose()


def test_silence_warns_then_deadline_cancels(tmp_path):
    from tests.test_worker_hardening import _alive, _host, _job, _RecordingClient, _silent_child

    client = _RecordingClient()
    adapter, pid_file = _silent_child(tmp_path)
    _host(tmp_path, client, adapter).execute_job(_job(timeout_s=1))
    assert any(e["summary"] == "watchdog:silence_timeout" for e in client.events)
    assert client.events[-1]["kind"] == "transient_error"
    assert not _alive(int(pid_file.read_text()))


def test_rejected_receipt_is_closed_not_replayed(tmp_path):
    from tests.test_worker_hardening import _host, _job, _kinds, _RecordingClient

    client = _RecordingClient(refuse_at=1, refusal={"status": "rejected_receipt"})
    host = _host(tmp_path, client, FakeExecutor("probe"), beat_s=30)
    assert host.execute_job(_job())["status"] == "rejected_receipt"
    assert _kinds(client) == ["completed", "terminal_failure"]
