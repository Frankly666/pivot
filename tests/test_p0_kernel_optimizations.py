from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from pivot_app.coordinator import Work, _same_failed_wake_dispatch, context
from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.jobs import spawn
from pivot_ledger.types import utcnow
from pivot_worker.config import WorkerConfig
from pivot_worker.host import _startup_failure
from pivot_worker.host import WorkerHost
from pivot_worker.references import SourceHandoffError, with_sources
from pivot_worker.watchdog import WatchdogMonitor


def test_oversized_sources_are_verified_readonly_files(tmp_path):
    bodies = [b"a" * 30000, b"b" * 29454, b"c" * 26105]
    lookup = {sha256(body).hexdigest(): body for body in bodies}
    refs = [{"task_id": f"tsk_{index}", "sha256": digest} for index, digest in enumerate(lookup)]
    client = SimpleNamespace(_request=lambda method, path: (200, lookup[path.rsplit("/", 1)[-1]]))
    job = with_sources(client, {"job_id": "tsk_source", "goal": "核对", "references": refs}, tmp_path)
    paths = tuple(Path(path) for path in job["reference_files"])
    assert len(paths) == 3
    assert all(path.read_bytes() == body and path.stat().st_mode & 0o777 == 0o444 for path, body in zip(paths, bodies))
    monitor = WatchdogMonitor(workspace=str(tmp_path / "workspace"), reference_files=paths,
                              protected_roots=(tmp_path.resolve(),))
    assert monitor.record_output("read", {"path": str(paths[0])}, tool_name="Read") is None
    assert monitor.record_output("read", {"path": str(tmp_path / "other")}, tool_name="Read") == "watchdog:scope"
    with pytest.raises(SourceHandoffError, match="input-only"):
        with_sources(client, {"job_id": "tsk_source", "goal": "核对", "input_only_v1": True, "references": refs}, tmp_path)


def test_startup_failure_codes_are_sanitized():
    headline, summary, code = _startup_failure(SourceHandoffError("source_report_too_large", "/secret/path"))
    assert code == "source_report_too_large" and "/secret" not in summary and headline
    assert _startup_failure(RuntimeError("no matching executor capability for job: secret"))[2] == "executor_missing"
    assert _startup_failure(RuntimeError("managed Worker needs the dispatched gateway model id"))[2] == "model_invalid"
    assert _startup_failure(RuntimeError("attachment or reference paths must come from this Worker"))[2] == "invalid_job_envelope"
    assert _startup_failure(RuntimeError("PRIVATE details"))[2] == "executor_unavailable"


def test_wake_guard_blocks_only_unchanged_deterministic_retry():
    failed = {"state": "failed", "step": "inspect", "parent": None, "parent_ids": [],
              "executor": "claude-code", "goal": "检查输入", "failure_code": "model_invalid", "retryable": False}
    data = {"default_executor": "claude-code", "jobs": [failed]}
    same = Work(step_id="inspect", goal="检查输入", role_label="核查")
    changed = Work(step_id="inspect", goal="检查其他", role_label="核查")
    assert _same_failed_wake_dispatch(data, [same]) == "model_invalid"
    assert _same_failed_wake_dispatch(data, [changed]) is None


def test_wake_guard_strips_parent_receipt_suffix_and_normalizes_parents():
    failed = {"state": "failed", "step": "merge_report", "parent": "job_1",
              "parent_ids": ["job_1", "job_2"], "executor": "claude-code",
              "goal": "汇总统一逻辑正文\n本卡前序回执：前序已完成\n只读产物：[\"abc\"]",
              "failure_code": "source_report_too_large", "retryable": False}
    data = {"default_executor": "claude-code", "revision": 1, "jobs": [failed]}
    same = Work(step_id="merge_report", goal="汇总统一逻辑正文", role_label="汇总", parent_job_ids=["job_1", "job_2"])
    other_parent = Work(step_id="merge_report", goal="汇总统一逻辑正文", role_label="汇总", parent_job_ids=["job_1"])
    assert _same_failed_wake_dispatch(data, [same]) == "source_report_too_large"
    assert _same_failed_wake_dispatch(data, [other_parent]) is None


def test_host_rejects_spoofed_reference_fields(tmp_path):
    cfg = WorkerConfig(server_url="http://127.0.0.1:1", worker_id="wrk_1", secret="sec",
                       name="node", state_dir=tmp_path, enabled_executors=("fake",))
    host = WorkerHost(cfg, executors={"fake": SimpleNamespace(probe=lambda: SimpleNamespace(capabilities=SimpleNamespace(attachments=False)))})
    for field in ("reference_files", "reference_dir"):
        with pytest.raises(RuntimeError, match="reference paths") as exc:
            host._prepare_job({"job_id": "job_1", "executor": "fake", field: ["/etc/passwd"]})
        assert _startup_failure(exc.value)[2] == "invalid_job_envelope"


def test_coordinator_context_exposes_batched_failure_metadata(database):
    ledger = Ledger(database)
    try:
        task = ledger.create_task("t", TaskSpec("title", "goal", "research", coordinated=True))
        turn = schedule_wakes(ledger)[0][2]
        with ledger._tx() as db:
            card = db.get(S.Task, task.id)
            job = spawn(db, card, {"step_id": "merge", "goal": "汇总", "role_label": "汇总"}, turn, 0)
            job.state = "failed"
            now = utcnow()
            db.add(S.Event(id="evt_fail_1", task_id=task.id, job_id=job.id, kind="terminal_failure",
                           summary="来源报告过大", detail={"risks": ["source_report_too_large"]},
                           actor="wrk_1", occurred_at=now, ingested_at=now))
            msg = db.get(S.Message, "msg_" + turn.removeprefix("trn_"))
        _, data = context(ledger, msg)
        entry = next(j for j in data["jobs"] if j["id"] == job.id)
        assert entry["failure_code"] == "source_report_too_large"
        assert entry["retryable"] is False
    finally:
        ledger.dispose()
