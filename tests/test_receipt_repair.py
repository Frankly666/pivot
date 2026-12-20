"""R36-03 Worker client side: a refused `completed` receipt must not re-run the job.

Offline: scripted fake child process and an in-memory control plane. No model, no network,
no database and no real dispatch. The server's `rejected_receipt` carries a `reason` while
the lease stays valid; the Worker may repair the receipt once in that lease, then terminate
honestly with the already uploaded report and known structured facts.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pivot_worker import FakeExecutor, WorkerConfig, WorkerHost, WorkerHttpClient
from pivot_worker.host import _is_refused

REASON = "no_action_without_checks_and_reason"
SUMMARY = "已核对报名24人到场18人，出席率75%。无需额外资料。"
HEADLINE = "出席率计算"
REPORT = ("report", "出席率.md", "# 读书会简报\n报名 24 人、到场 18 人，出席率 75%。\n".encode("utf-8"))
SCRIPT = "print(" + repr(json.dumps({"kind": "completed", "summary": SUMMARY, "headline": HEADLINE}, ensure_ascii=False)) + ", flush=True)"


def _ack(status: str = "accepted", **extra: Any) -> dict[str, Any]:
    return {"status": status, "cancel": False, "commands": [], **extra}


class _Client(WorkerHttpClient):
    """In-memory control plane: replays per-kind acks and records every submission."""

    def __init__(self, completed_replies: list[dict[str, Any]]) -> None:
        super().__init__("http://worker.invalid", "w", "s")
        self.completed_replies = completed_replies
        self.events: list[dict[str, Any]] = []
        self.leases: list[str] = []
        self.uploaded: list[bytes] = []
        self.completed_seen = 0

    def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
        self.events.append(event)
        self.leases.append(lease_token)
        if event["kind"] != "completed":
            return _ack()
        reply = self.completed_replies[min(self.completed_seen, len(self.completed_replies) - 1)]
        self.completed_seen += 1
        return {**_ack(), **reply}

    def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
        self.uploaded.append(data)
        return {"sha256": hashlib.sha256(data).hexdigest(), "kind": kind, "title": title, "size": len(data), "uri": "/api/v1/user/artifacts/" + hashlib.sha256(data).hexdigest()}

    def ensure_plugin_cached(self, name: str, sha256_val: str, bundle_uri: str, cache_root: Path) -> Path | None:
        return None


class _CountingExecutor(FakeExecutor):
    def __init__(self, script: str) -> None:
        super().__init__("probe", mode="script", script=script)
        self.build_calls = 0

    def build_cmd(self, *args: Any, **kwargs: Any) -> list[str]:
        self.build_calls += 1
        return super().build_cmd(*args, **kwargs)


def _job() -> dict[str, Any]:
    return {"job_id": "job_receipt", "task_id": "tsk_receipt", "fencing_token": 1, "lease_token": "lse_same", "access": "readonly", "goal": "只读核算", "plugin": {}, "executor": "probe"}


def _run(tmp_path: Path, client: _Client) -> tuple[dict[str, Any], _CountingExecutor]:
    ex = _CountingExecutor(SCRIPT)
    cfg = WorkerConfig("http://worker.invalid", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
    host = WorkerHost(cfg, client=client, executors={"probe": ex})
    host.heartbeat_interval_s = 30.0
    return host.execute_job(_job(), extra_artifacts=[REPORT]), ex


def _completed(client: _Client) -> list[dict[str, Any]]:
    return [e for e in client.events if e["kind"] == "completed"]


def _ref(client: _Client) -> dict[str, Any]:
    return {"sha256": hashlib.sha256(REPORT[2]).hexdigest(), "kind": "report", "title": REPORT[1], "size": len(REPORT[2]), "uri": "/api/v1/user/artifacts/" + hashlib.sha256(REPORT[2]).hexdigest()}


def test_rejected_receipt_repairs_once_without_rerunning_or_fabricating(tmp_path: Path):
    client = _Client([_ack("rejected_receipt", reason=REASON), _ack()])
    ack, ex = _run(tmp_path, client)

    assert ack["status"] == "accepted"
    assert ex.build_calls == 1, "the command must run exactly once"
    assert client.uploaded == [REPORT[2]], "the uploaded report is kept, not re-uploaded"
    assert len(_completed(client)) == 2, "one repair in the same lease, no more"
    first, second = _completed(client)
    assert first["event_id"] != second["event_id"]
    assert set(client.leases) == {"lse_same"}
    for ev in (first, second):
        assert ev["summary"] == SUMMARY and ev["detail"]["headline"] == HEADLINE
        assert ev["artifacts"] == [_ref(client)], "the real report is attached to the receipt"
    assert second["detail"]["points"] == [*first["detail"]["points"], REPORT[2].decode().splitlines()[1]], "known structured facts are preserved"
    assert "receipt_rejected:" + REASON in second["detail"]["risks"]
    assert not any(e["kind"] == "terminal_failure" for e in client.events)


def test_second_rejection_terminates_honestly_with_the_report(tmp_path: Path):
    client = _Client([_ack("rejected_receipt", reason=REASON), _ack("rejected_receipt", reason=REASON)])
    ack, ex = _run(tmp_path, client)

    assert ack["status"] == "accepted"  # the terminal failure itself was accepted
    assert ex.build_calls == 1 and client.uploaded == [REPORT[2]]
    assert len(_completed(client)) == 2, "repair exactly once"
    final = client.events[-1]
    assert final["kind"] == "terminal_failure", "no transient_error: no requeue or re-execution"
    assert REASON in final["summary"]
    assert "receipt_rejected:" + REASON in final["detail"]["risks"]
    assert final["artifacts"] == [_ref(client)], "the uploaded report stays attached to the card"
    assert not any(e["kind"] == "transient_error" for e in client.events)


def test_expired_or_stale_rejection_is_never_retried(tmp_path: Path):
    for i, reply in enumerate((_ack("rejected_stale_fencing", reason="expected=3,got=2"),
                               _ack("rejected_receipt", reason="lease_expired"),
                               _ack("rejected_terminal", reason="task=done,job=done"))):
        client = _Client([reply, _ack()])
        ack, ex = _run(tmp_path / f"case{i}", client)
        assert ack["status"] == reply["status"]
        assert ex.build_calls == 1 and len(_completed(client)) == 1
        assert not [e for e in client.events if e["kind"] in ("terminal_failure", "transient_error")]
        assert client.uploaded == [REPORT[2]]


def test_refusal_classification_keeps_the_repairable_receipt_lease():
    assert _is_refused(_ack("rejected_receipt", reason=REASON))
    assert _is_refused(_ack("rejected_receipt", reason="expected=3,got=2"))
    assert _is_refused(_ack("rejected_stale_fencing", reason="expected=3,got=2"))
    assert _is_refused(_ack("rejected_terminal", reason="task=done,job=done"))
    assert _is_refused(_ack(cancel=True))


def test_repair_skips_prompt_blockquotes_and_records_final_rejection_reason(tmp_path: Path):
    report = (
        "report",
        "排查.md",
        "# 报告\n---\n> 只读交付方式：无需写文件。\n主组件 CollectCardFlipContainer.kt 已核对源码，结果一致。\n".encode("utf-8"),
    )
    client = _Client([
        _ack("rejected_receipt", reason="empty_or_placeholder_conclusion"),
        _ack("rejected_receipt", reason=REASON),
    ])
    ex = _CountingExecutor(SCRIPT)
    cfg = WorkerConfig("http://worker.invalid", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
    host = WorkerHost(cfg, client=client, executors={"probe": ex})
    host.heartbeat_interval_s = 30.0
    host.execute_job(_job(), extra_artifacts=[report])
    second = _completed(client)[1]
    assert all(not p.startswith(">") and p != "---" for p in second["detail"]["points"])
    assert any("CollectCardFlipContainer.kt" in p for p in second["detail"]["points"])
    final = client.events[-1]
    assert final["kind"] == "terminal_failure"
    assert final["detail"]["risks"] == [f"receipt_rejected:{REASON}"]
