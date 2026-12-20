"""Kernel hardening H2-H4 + H1 gap tests (no real model, no real Worker)."""
from __future__ import annotations
from tests.coordination_fixture import wait_jobs, with_coordinator, advance

import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_app.settings import CodingProject
from pivot_app.decision import Dispatch
from pivot_app.plugin import PluginRegistry
from pivot_app.turns import make_plan
from pivot_ledger import Ledger, LedgerError, RedactionError, TaskSpec, WorkerEventKind, WorkerEventV2
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import utcnow
from pivot_worker import ClaudeCodeExecutor, WorkerConfig, WorkerHost, load_toml_executor
from pivot_worker.protocol import WorkerHttpClient
from pivot_worker.watchdog import WatchdogMonitor
from tests.test_app_router import _await_terminal

ROOT = Path(__file__).resolve().parents[1]
BACKOFF_S = (30, 120)
ADMIN = {"X-Admin-Token": "test-admin-token"}


# ---------------------------------------------------------------- H2 parsers
def test_h2_parsers_never_fabricate_completion():
    ex = ClaudeCodeExecutor()
    assert list(ex.parse(iter([]))) == []
    only_progress = list(ex.parse(iter(['{"type":"assistant","message":{"content":[{"type":"text","text":"hi"}]}}'])))
    assert [p.kind for p in only_progress] == ["progress"]
    ok = list(ex.parse(iter(['{"type":"result","result":"查了 A/B，结论 X"}'])))
    assert [p.kind for p in ok] == ["completed"] and ok[0].summary.startswith("查了")
    err = list(ex.parse(iter(['{"type":"result","result":"boom","is_error":true}'])))
    assert [p.kind for p in err] == ["terminal_failure"]
    assert list(ex.parse(iter(['{"type":"result"}']))) == []

    toml = load_toml_executor(_write_toml())
    assert list(toml.parse(iter([]))) == []
    assert [p.kind for p in toml.parse(iter(["working"]))] == ["progress"]
    fin = list(toml.parse(iter(["working", '{"kind":"completed","summary":"查了 A，结论 X"}'])))
    assert [p.kind for p in fin] == ["progress", "completed"]
    assert [p.kind for p in toml.parse(iter(["working", '{"kind":"blocked","summary":"缺参数","question":"?"}']))] == ["progress", "blocked"]
    assert [p.kind for p in toml.parse(iter(["working", '{"kind":"transient_error","summary":"超时"}']))] == ["progress", "transient_error"]


def _write_toml() -> Path:
    import tempfile

    d = Path(tempfile.mkdtemp())
    (d / "executor.toml").write_text('name="probe-cli"\nbinary="/bin/true"\ncapabilities=["stream"]\n', encoding="utf-8")
    return d / "executor.toml"


# ---------------------------------------------------------------- H2 host
class _HostClient(WorkerHttpClient):
    """In-memory worker client recording every event and lease seen by the host."""

    def __init__(self) -> None:
        super().__init__("http://testserver", "w", "s")
        self.events: list[dict[str, Any]] = []
        self.cancels_at: int | None = None
        self.uploaded: list[str] = []
        self.cancel_seen = threading.Event()
        self._n = 0

    def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
        self.events.append(event)
        self._n += 1
        cancel = self.cancels_at is not None and self._n >= self.cancels_at
        if cancel:
            self.cancel_seen.set()
        return {"status": "accepted", "cancel": cancel, "commands": []}

    def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
        digest = hashlib.sha256(data).hexdigest()
        self.uploaded.append(digest)
        return {"sha256": digest, "kind": kind, "title": title, "size": len(data), "uri": f"/api/v1/user/artifacts/{digest}"}

    def ensure_plugin_cached(self, name: str, sha256_val: str, bundle_uri: str, cache_root: Path) -> Path | None:
        return None


def _job(access: str = "readonly") -> dict[str, Any]:
    return {"job_id": "job_probe", "task_id": "tsk_probe", "fencing_token": 3, "lease_token": "lse_x", "access": access, "goal": "g", "plugin": {}, "executor": "probe"}


def _host(tmp_path: Path, client: _HostClient, adapter) -> WorkerHost:
    cfg = WorkerConfig("http://testserver", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
    return WorkerHost(cfg, client=client, executors={"probe": adapter})


class _Scripted:
    """Executor adapter whose subprocess prints fixed lines then exits with a code."""

    def __init__(self, lines: list[str], rc: int = 0, sleep_s: float = 0.0) -> None:
        self.name = "probe"
        self._lines, self._rc, self._sleep = lines, rc, sleep_s

    def probe(self):
        from pivot_worker import ExecutorCapabilities, ExecutorMeta

        return ExecutorMeta("probe", "t", ExecutorCapabilities(stream=True))

    def build_cmd(self, job, workspace, *, config_dir=None, plugin_dir=None) -> list[str]:
        code = "import sys,time\n"
        for line in self._lines:
            code += f"print({line!r}, flush=True)\n"
        if self._sleep:
            code += f"time.sleep({self._sleep!r})\n"
        code += f"sys.exit({self._rc})\n"
        return [sys.executable, "-c", code]

    def parse(self, lines: Iterator[str]):
        from pivot_worker.executors import ParsedOutput

        for raw in lines:
            s = raw.strip()
            if s:
                obj = json.loads(s)
                yield ParsedOutput(kind=obj["kind"], summary=obj.get("summary", ""), detail={"headline": obj.get("summary", ""), "points": [], "risks": []}, question=obj.get("question"))

    def cancel(self, proc) -> None:
        proc.kill()


def test_h2_host_requires_exit_zero_and_final_receipt(tmp_path: Path):
    c = _HostClient()
    _host(tmp_path, c, _Scripted([], rc=0)).execute_job(_job())
    assert [e["kind"] for e in c.events] == ["terminal_failure"], c.events

    c = _HostClient()
    _host(tmp_path, c, _Scripted(['{"kind":"progress","summary":"working"}'], rc=0)).execute_job(_job())
    assert [e["kind"] for e in c.events] == ["progress", "terminal_failure"], c.events

    c = _HostClient()
    _host(tmp_path, c, _Scripted(['{"kind":"completed","summary":"查了 A，结论 X"}'], rc=1)).execute_job(_job())
    assert [e["kind"] for e in c.events] == ["transient_error"], c.events

    c = _HostClient()
    ack = _host(tmp_path, c, _Scripted(['{"kind":"completed","summary":"查了 A，结论 X"}'], rc=0)).execute_job(_job(), extra_artifacts=[("report", "r.txt", b"x")])
    assert [e["kind"] for e in c.events] == ["completed"] and c.events[0]["artifacts"][0]["sha256"] == c.uploaded[0]
    assert ack["status"] == "accepted"


def test_h2_host_heartbeat_is_independent_of_stdout(tmp_path: Path):
    c = _HostClient()
    adapter = _Scripted([], rc=0, sleep_s=30.0)
    cfg = WorkerConfig("http://testserver", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
    host = WorkerHost(cfg, client=c, executors={"probe": adapter})
    host.heartbeat_interval_s, host.silence_timeout_s = 0.05, 0.1
    t = threading.Thread(target=host.execute_job, args=(_job(),), daemon=True)
    t.start()
    assert c.cancel_seen.wait(5) or any(e["kind"] == "heartbeat" for e in c.events)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(e["kind"] == "heartbeat" for e in c.events):
        time.sleep(0.02)
    kinds = [e["kind"] for e in c.events]
    assert "heartbeat" in kinds, kinds
    assert "watchdog:silence_timeout" in " ".join(e["summary"] for e in c.events), c.events
    assert "completed" not in kinds


def test_h2_host_cancel_during_silence(tmp_path: Path):
    c = _HostClient()
    c.cancels_at = 1
    adapter = _Scripted([], rc=0, sleep_s=30.0)
    cfg = WorkerConfig("http://testserver", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
    host = WorkerHost(cfg, client=c, executors={"probe": adapter})
    host.heartbeat_interval_s, host.silence_timeout_s = 0.05, 0.1
    t0 = time.monotonic()
    ack = host.execute_job(_job())
    assert time.monotonic() - t0 < 10
    assert ack["cancel"] is True
    assert "completed" not in [e["kind"] for e in c.events]


def test_h2_watchdog_only_signals():
    w = WatchdogMonitor(silence_timeout_s=0.0)
    assert w.check_silence() == "watchdog:silence_timeout"
    assert w.record_output("x") is None


# ---------------------------------------------------------------- H2 ledger
def _ledger_worker(ledger: Ledger, name: str = "hw") -> str:
    code = ledger.create_join_code(ttl_s=300, uses=5)
    return ledger.enroll(code, name, {"os": "linux", "git": "1", "executor:claude-code": "fake-1.0"}, 2).worker_id


def _ev(claim, kind: WorkerEventKind, eid: str, *, summary: str, headline: str = "", points: list[str] | None = None, artifacts: list[dict[str, Any]] | None = None) -> WorkerEventV2:
    return WorkerEventV2(
        event_id=eid, job_id=claim.job_id, fencing_token=claim.envelope["fencing_token"], kind=kind,
        occurred_at=utcnow(), summary=summary, detail={"headline": headline, "points": points or [], "risks": []},
        artifacts=artifacts or [], lease_token=claim.lease_token,
    )


def _job_row(ledger: Ledger, job_id: str) -> dict[str, Any]:
    with ledger.readonly() as db:
        return dict(db.execute(text("SELECT state, attempts, fencing_token, lease_token_hash, available_at FROM jobs WHERE id = :j"), {"j": job_id}).mappings().one())


def test_h2_ledger_rejects_empty_and_placeholder_conclusions(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        ledger.create_task("kh_empty", TaskSpec(title="调研", goal="g", plugin="research", access="readonly"))
        claim = ledger.claim_job(wid, 1)
        for i, (summary, headline) in enumerate([("", ""), ("已完成", ""), ("done", "ok"), ("完成", "完成"), ("无", "无")]):
            ack = ledger.ingest_event(wid, _ev(claim, WorkerEventKind.COMPLETED, f"e_empty_{i}", summary=summary, headline=headline))
            assert ack.status == "rejected_receipt", (summary, headline, ack.status)
        row = _job_row(ledger, claim.job_id)
        assert row["state"] == "leased" and row["attempts"] == 1
        with ledger.readonly() as db:
            assert db.execute(text("SELECT state FROM tasks")).scalar_one() == "working"
            assert db.execute(text("SELECT count(*) FROM events WHERE kind = 'completed'")).scalar_one() == 0
        # Substantive "no action" must state what was checked and why
        ack = ledger.ingest_event(wid, _ev(claim, WorkerEventKind.COMPLETED, "e_ok", summary="已核查 3 个接口，无异常，无需动作", headline="核查通过：3 个接口无异常"))
        assert ack.status == "accepted"
        assert ledger.ingest_event(wid, _ev(claim, WorkerEventKind.PROGRESS, "e_after", summary="迟到")) .status == "rejected_terminal"
    finally:
        ledger.dispose()


def test_h2_ledger_rejects_forged_or_foreign_artifacts(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        ledger.create_task("kh_art", TaskSpec(title="调研", goal="g", plugin="research", access="readonly"))
        ledger.create_task("kh_other", TaskSpec(title="其它", goal="g2", plugin="research", access="readonly"))
        claim = ledger.claim_job(wid, 1)
        other = ledger.claim_job(wid, 1)
        good = ledger.put_artifact(wid, claim.job_id, hashlib.sha256(b"a").hexdigest(), "report", "r.txt", 1, lease_token=claim.lease_token)
        foreign = ledger.put_artifact(wid, other.job_id, hashlib.sha256(b"b").hexdigest(), "report", "o.txt", 1, lease_token=other.lease_token)
        forged = {"kind": "report", "uri": "/api/v1/user/artifacts/" + "0" * 64, "sha256": "0" * 64, "title": "fake", "size": 1}
        for i, arts in enumerate([[forged], [foreign.model_dump(mode="json")], [good.model_dump(mode="json"), forged]]):
            ack = ledger.ingest_event(wid, _ev(claim, WorkerEventKind.COMPLETED, f"e_art_{i}", summary="查了 A，结论 X", headline="结论 X", artifacts=arts))
            assert ack.status == "rejected_receipt", (i, ack.status)
        assert _job_row(ledger, claim.job_id)["state"] == "leased"
        with ledger.readonly() as db:
            assert db.execute(text("SELECT count(*) FROM events WHERE kind = 'artifact_registered' AND job_id = :j"), {"j": claim.job_id}).scalar_one() == 1
        ack = ledger.ingest_event(wid, _ev(claim, WorkerEventKind.COMPLETED, "e_art_ok", summary="查了 A，结论 X", headline="结论 X", artifacts=[good.model_dump(mode="json")]))
        assert ack.status == "accepted"
    finally:
        ledger.dispose()


def test_h2_redaction_failure_does_not_close_job(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        ledger.create_task("kh_redact", TaskSpec(title="调研", goal="g", plugin="research", access="readonly"))
        claim = ledger.claim_job(wid, 1)
        secret = "-----BEGIN RSA PRIVATE KEY-----\nabc"
        ack = ledger.ingest_event(wid, _ev(claim, WorkerEventKind.COMPLETED, "e_secret", summary="查了 A", headline=secret))
        assert ack.status == "rejected_schema"
        assert _job_row(ledger, claim.job_id)["state"] == "leased"
        with ledger.readonly() as db:
            assert db.execute(text("SELECT count(*) FROM events WHERE summary LIKE '%PRIVATE KEY%' OR detail::text LIKE '%PRIVATE KEY%'")).scalar_one() == 0
        with pytest.raises(RedactionError):
            ledger.accept_message("user:primary", "kh_secret_msg", secret, channel="web")
        with ledger.readonly() as db:
            assert db.execute(text("SELECT count(*) FROM messages WHERE text LIKE '%PRIVATE KEY%'")).scalar_one() == 0
    finally:
        ledger.dispose()


def test_h2_readonly_done_and_change_review_gate(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        ro = ledger.create_task("kh_ro", TaskSpec(title="只读", goal="g", plugin="research", access="readonly"))
        pin = {"key": "fixture", "base_sha": "a" * 40}
        wt = ledger.create_task("kh_wt", TaskSpec(title="变更", goal="g", plugin="code-change", access="worktree", repo="fixture", repo_pin=pin))
        c1 = ledger.claim_job(wid, 1, pinned_repos={"fixture": pin["base_sha"]})
        c2 = ledger.claim_job(wid, 1, pinned_repos={"fixture": pin["base_sha"]})
        assert {c1.task_id, c2.task_id} == {ro.id, wt.id}
        for c in (c1, c2):
            assert ledger.ingest_event(wid, _ev(c, WorkerEventKind.COMPLETED, f"e_done_{c.job_id}", summary="已检查 2 个文件并修复空指针", headline="修复完成")).status == "accepted"
        with ledger.readonly() as db:
            states = dict(db.execute(text("SELECT id, state FROM tasks")).all())
            gates = db.execute(text("SELECT g.task_id, g.kind, g.state FROM gates g JOIN tasks t ON t.id = g.task_id")).all()
        assert states[ro.id] == "done" and states[wt.id] == "waiting"
        assert [(g[1], g[2]) for g in gates] == [("review", "open")]
    finally:
        ledger.dispose()


# ---------------------------------------------------------------- H3
def test_h3_backoff_30_120_three_claims_and_restart(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        ledger.create_task("kh_retry", TaskSpec(title="调研", goal="g", plugin="research", access="readonly"))
        t0 = utcnow()
        c1 = ledger.claim_job(wid, 1, now=t0)
        assert c1.job_id
        assert ledger.ingest_event(wid, _ev(c1, WorkerEventKind.TRANSIENT_ERROR, "e_t1", summary="网关超时"), now=t0).status == "accepted"
        r1 = _job_row(ledger, c1.job_id)
        assert r1["state"] == "pending" and r1["attempts"] == 1 and r1["fencing_token"] == c1.envelope["fencing_token"] + 1
        assert r1["available_at"] == t0 + timedelta(seconds=BACKOFF_S[0]), r1["available_at"]
        assert r1["lease_token_hash"] is None
        # a late receipt from the stale lease cannot change state
        assert ledger.ingest_event(wid, _ev(c1, WorkerEventKind.COMPLETED, "e_late", summary="查了 A，结论 X"), now=t0).status == "rejected_stale_fencing"
        assert ledger.claim_job(wid, 1, now=t0 + timedelta(seconds=29)).job_id is None
        ledger.dispose()
        # restart: the backoff lives in the row, not in memory
        ledger = Ledger(database)
        assert _job_row(ledger, c1.job_id)["available_at"] == r1["available_at"]
        t1 = t0 + timedelta(seconds=30)
        c2 = ledger.claim_job(wid, 1, now=t1)
        assert c2.job_id == c1.job_id and c2.envelope["fencing_token"] > c1.envelope["fencing_token"]
        assert ledger.ingest_event(wid, _ev(c2, WorkerEventKind.TRANSIENT_ERROR, "e_t2", summary="网关超时"), now=t1).status == "accepted"
        r2 = _job_row(ledger, c2.job_id)
        assert r2["available_at"] == t1 + timedelta(seconds=BACKOFF_S[1]), r2["available_at"]
        assert ledger.claim_job(wid, 1, now=t1 + timedelta(seconds=119)).job_id is None
        t2 = t1 + timedelta(seconds=120)
        c3 = ledger.claim_job(wid, 1, now=t2)
        assert c3.job_id == c1.job_id
        assert ledger.ingest_event(wid, _ev(c3, WorkerEventKind.TRANSIENT_ERROR, "e_t3", summary="网关超时"), now=t2).status == "accepted"
        r3 = _job_row(ledger, c3.job_id)
        assert r3["state"] == "failed" and r3["attempts"] == 3
        with ledger.readonly() as db:
            assert db.execute(text("SELECT state FROM tasks")).scalar_one() == "failed"
            notify = db.execute(text("SELECT count(*) FROM events WHERE notify AND kind = 'transient_error'")).scalar_one()
        assert notify == 1, notify
        assert ledger.claim_job(wid, 1, now=t2 + timedelta(seconds=100000)).job_id is None
    finally:
        ledger.dispose()


def test_h3_lease_expiry_uses_same_transition(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        ledger.create_task("kh_exp", TaskSpec(title="调研", goal="g", plugin="research", access="readonly"))
        t0 = utcnow()
        c1 = ledger.claim_job(wid, 1, now=t0)
        t1 = t0 + timedelta(seconds=121)
        assert ledger.expire(t1).expired_leases == 1
        r1 = _job_row(ledger, c1.job_id)
        assert r1["state"] == "pending" and r1["fencing_token"] == c1.envelope["fencing_token"] + 1 and r1["lease_token_hash"] is None
        assert r1["available_at"] == t1 + timedelta(seconds=BACKOFF_S[0]), r1["available_at"]
        assert ledger.claim_job(wid, 1, now=t1 + timedelta(seconds=29)).job_id is None
        t2 = t1 + timedelta(seconds=30)
        c2 = ledger.claim_job(wid, 1, now=t2)
        assert c2.job_id
        t3 = t2 + timedelta(seconds=121)
        assert ledger.expire(t3).expired_leases == 1
        assert _job_row(ledger, c1.job_id)["available_at"] == t3 + timedelta(seconds=BACKOFF_S[1])
        assert ledger.claim_job(wid, 1, now=t3 + timedelta(seconds=119)).job_id is None
        t4 = t3 + timedelta(seconds=120)
        c3 = ledger.claim_job(wid, 1, now=t4)
        assert c3.job_id
        assert ledger.expire(t4 + timedelta(seconds=121)).expired_leases == 1
        assert _job_row(ledger, c1.job_id)["state"] == "failed"
        with ledger.readonly() as db:
            assert db.execute(text("SELECT state FROM tasks")).scalar_one() == "failed"
            assert db.execute(text("SELECT count(*) FROM events WHERE kind = 'lease_expired' AND notify")).scalar_one() == 1
    finally:
        ledger.dispose()


def test_h3_side_effect_retries_are_not_auto_redispatched(database: str):
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        pin = {"key": "fixture", "base_sha": "a" * 40}
        ledger.create_task("kh_wt", TaskSpec(title="变更", goal="g", plugin="code-change", access="worktree", repo="fixture", repo_pin=pin))
        c1 = ledger.claim_job(wid, 1, pinned_repos={"fixture": pin["base_sha"]})
        assert ledger.ingest_event(wid, _ev(c1, WorkerEventKind.TRANSIENT_ERROR, "e_wt", summary="写入中断")).status == "accepted"
        row = _job_row(ledger, c1.job_id)
        assert row["state"] == "failed"
        with ledger.readonly() as db:
            state, blocker, na = db.execute(text("SELECT state, blocker, next_action FROM tasks")).one()
            assert state == "failed" and "核对" in (blocker or "")
            assert db.execute(text("SELECT count(*) FROM events WHERE notify AND kind = 'transient_error'")).scalar_one() == 1
        assert ledger.claim_job(wid, 1, pinned_repos={"fixture": pin["base_sha"]}).job_id is None
        # expired approval is never inherited: a new external task must wait for a fresh gate
        ext = ledger.create_task("kh_ext", TaskSpec(title="外部", goal="g", plugin="external-publish", access="external"))
        with ledger.readonly() as db:
            gid = db.execute(text("SELECT id FROM gates WHERE task_id = :t"), {"t": ext.id}).scalar_one()
        assert ledger.resolve_gate("kh_dec", gid, "user", "approve").task.state == "queued"
        assert ledger.claim_job(wid, 1, pinned_repos={"fixture": pin["base_sha"]}).job_id is not None
    finally:
        ledger.dispose()


def test_h3_missing_executor_capability_keeps_job_queued(database: str):
    ledger = Ledger(database)
    try:
        code = ledger.create_join_code(ttl_s=300, uses=5)
        wid = ledger.enroll(code, "no-exec", {"os": "linux"}, 1).worker_id
        ledger.create_task("kh_cap", TaskSpec(title="调研", goal="g", plugin="research", access="readonly", executor="claude-code"))
        assert ledger.claim_job(wid, 1).job_id is None
        with ledger.readonly() as db:
            assert db.execute(text("SELECT state FROM jobs")).scalar_one() == "pending"
            assert db.execute(text("SELECT state FROM tasks")).scalar_one() == "queued"
    finally:
        ledger.dispose()


def test_h3_gate_dedup_and_single_final_notice(database: str, tmp_path: Path):
    join_code = "kh-dedup-worker-code"
    bootstrap = Ledger(database)
    try:
        bootstrap.issue_join_code(code_id="kh_dedup", digest=hashlib.sha256(join_code.encode()).hexdigest(), ttl_s=300, uses=1, classes=["claude-code"])
        credential = bootstrap.enroll(join_code, "dedup", {"os": "linux", "git": "1", "executor:claude-code": "1"}, 2)
    finally:
        bootstrap.dispose()
    cookie = "d" * 40
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True,
                       terminal_cookie=cookie, coding_projects={"fixture": CodingProject("a" * 40, (credential.worker_id,))},
                       artifacts_dir=tmp_path / "arts", attachments_dir=tmp_path / "priv")
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as cli:
        cli.cookies.set("pivot_owner", cookie)
        wc = _SignedClient(cli)
        wc.worker_id, wc.secret = credential.worker_id, credential.secret
        owner_headers = {"Cookie": "pivot_owner=" + cookie, "Origin": "http://127.0.0.1"}
        cli.post("/api/v1/user/messages", json={"client_message_id": "kh_dedup", "text": "修改代码修复空指针", "project_key": "fixture"}, headers=owner_headers).raise_for_status()
        _await_terminal(cli, "kh_dedup")
        wait_jobs(cli)
        job = wc.claim({"os": "linux", "git": "1", "executor:claude-code": "1"},
                       pinned_repos={"fixture": "a" * 40})
        assert job is not None
        body = {"schema": "pivot.worker-event/v2", "event_id": "kh_dup_1", "job_id": job["job_id"], "fencing_token": job["fencing_token"],
                "kind": "completed", "occurred_at": utcnow().isoformat(), "summary": "已修改 1 个文件", "detail": {"headline": "修复空指针", "points": ["p"], "risks": []}, "artifacts": []}
        assert wc.event(body, job["lease_token"]).json()["status"] == "accepted"
        # duplicate delivery with a different event id must not open a second card
        body["event_id"] = "kh_dup_2"
        assert wc.event(body, job["lease_token"]).json()["status"] == "rejected_terminal"
        wait_jobs(cli,state='waiting')
        td = cli.get(f"/api/v1/user/tasks/{job['task_id']}").json()
        assert len([g for g in td["gates"] if g["state"] == "open"]) == 1
        with app.state.ledger.readonly() as db:
            assert db.execute(text("SELECT count(*) FROM gates WHERE task_id = :t AND kind = 'review'"), {"t": job["task_id"]}).scalar_one() == 1
            assert db.execute(text("SELECT count(*) FROM events WHERE kind = 'completed' AND job_id = :j"), {"j": job["job_id"]}).scalar_one() == 1
    # same task, same iteration, same params -> reuse; changed params -> new confirmation
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger, "dedup2")
        t = ledger.create_task("kh_gate", TaskSpec(title="外部", goal="g", plugin="external-publish", access="external"))
        with ledger.readonly() as db:
            first = db.execute(text("SELECT id FROM gates WHERE task_id = :t"), {"t": t.id}).scalar_one()
        ledger.resolve_gate("kh_g1", first, "user", "approve")
        again = ledger.open_gate(t.id, "approval", {"title": "外部", "goal": "g", "plugin": "external-publish", "access": "external"}, key="kh_g2")
        with ledger.readonly() as db:
            assert db.execute(text("SELECT count(*) FROM gates WHERE task_id = :t AND kind = 'approval'"), {"t": t.id}).scalar_one() == 2
        assert again.id != first
    finally:
        ledger.dispose()


class _SignedClient:
    """Minimal signed worker client over TestClient (no private attribute access)."""

    def __init__(self, cli: TestClient) -> None:
        self.cli = cli
        self.worker_id = ""
        self.secret = ""

    def _headers(self, method: str, path: str, body: bytes) -> dict[str, str]:
        import hmac
        import uuid

        ts, nonce = str(int(time.time())), uuid.uuid4().hex[:16]
        msg = f"{method}|{path}|{ts}|{nonce}|{hashlib.sha256(body).hexdigest()}".encode()
        return {"X-Pivot-Worker": self.worker_id, "X-Pivot-Nonce": nonce, "X-Pivot-Timestamp": ts,
                "X-Pivot-Signature": hmac.new(self.secret.encode(), msg, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}

    def enroll(self, code: str, name: str, labels: dict[str, str], cap: int) -> tuple[str, str]:
        r = self.cli.post("/api/v1/worker/enroll", json={"join_code": code, "name": name, "labels": labels, "capacity": cap})
        r.raise_for_status()
        self.worker_id, self.secret = r.json()["worker_id"], r.json()["secret"]
        return self.worker_id, self.secret

    def claim(self, labels: dict[str, str], *, executors: list[dict[str, Any]] | None = None,
              pinned_repos: dict[str, str] | None = None) -> dict[str, Any] | None:
        path = "/api/v1/worker/claim"
        body = json.dumps({"free_slots": 1, "labels": {**labels, "coordinator_v1": True},
                           "executors": executors or [{"name": "claude-code", "version": "1"}],
                           "capabilities": {"pinned_repo_v1": bool(pinned_repos)},
                           "pinned_repos": pinned_repos or {}}, separators=(",", ":")).encode()
        r = self.cli.post(path, content=body, headers=self._headers("POST", path, body))
        return None if r.status_code == 204 else r.json()

    def event(self, payload: dict[str, Any], lease: str) -> Any:
        path = "/api/v1/worker/events"
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        h = self._headers("POST", path, body) | {"X-Pivot-Lease": lease}
        return self.cli.post(path, content=body, headers=h)


# ---------------------------------------------------------------- H4
def test_h4_least_privilege_role_cannot_write_ledger(database: str):
    admin = database.replace("postgresql+psycopg://", "postgresql://", 1)
    db_name = admin.split("?", 1)[0].rsplit("/", 1)[-1]
    role = f"kh_ro_{os.getpid()}"
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'CREATE ROLE "{role}" LOGIN')
        conn.execute(f'GRANT CONNECT ON DATABASE "{db_name}" TO "{role}"')
    try:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'GRANT USAGE ON SCHEMA public TO "{role}"')
            conn.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role}"')
        ro = re.sub(r"//[^@]*@", f"//{role}@", admin)
        with psycopg.connect(ro, autocommit=True) as conn:
            assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] >= 0
            for sql in ("UPDATE tasks SET state = 'done'", "INSERT INTO events (id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES ('kh_x', 'x', false, '', '{}'::jsonb, 'x', now(), now())"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege) as exc:
                    conn.execute(sql)
                assert exc.value.sqlstate == "42501"
        with psycopg.connect(admin, autocommit=True) as conn:
            assert conn.execute("SELECT count(*) FROM events WHERE id = 'kh_x'").fetchone()[0] == 0
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "{role}"')
            conn.execute(f'REVOKE ALL ON SCHEMA public FROM "{role}"')
            conn.execute(f'REVOKE ALL ON DATABASE "{db_name}" FROM "{role}"')
            conn.execute(f'DROP ROLE IF EXISTS "{role}"')


def test_h4_worker_auth_negative_paths(database: str, tmp_path: Path):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True, artifacts_dir=tmp_path / "arts", attachments_dir=tmp_path / "priv")
    app = create_app(settings)
    with TestClient(app) as cli:
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 6}, headers=ADMIN).json()["join_code"]
        wc = _SignedClient(cli)
        wid, secret = wc.enroll(jc, "auth", {"os": "linux", "executor:claude-code": "1"}, 2)
        cli.post("/api/v1/user/messages", json={"client_message_id": "kh_auth", "text": "做一次只读调研"}).raise_for_status()
        _await_terminal(cli, "kh_auth")
        wait_jobs(cli)
        path = "/api/v1/worker/claim"
        body = json.dumps({"free_slots": 1, "labels": {"os": "linux","coordinator_v1":True}, "executors": [{"name": "claude-code", "version": "1"}]}, separators=(",", ":")).encode()
        h = wc._headers("POST", path, body)
        assert cli.post(path, content=body, headers=h).status_code == 200
        assert cli.post(path, content=body, headers=h).status_code == 401  # replayed nonce
        assert "replayed" in cli.post(path, content=body, headers=h).text
        stale = wc._headers("POST", path, body) | {"X-Pivot-Timestamp": str(int(time.time()) - 3600)}
        assert cli.post(path, content=body, headers=stale).status_code == 401
        bad_sig = wc._headers("POST", path, body) | {"X-Pivot-Signature": "0" * 64}
        assert cli.post(path, content=body, headers=bad_sig).status_code == 401
        assert cli.post(path, content=body, headers={"X-Pivot-Worker": wid}).status_code == 401
        # invalid lease on event
        with app.state.ledger.readonly() as db:
            jid = db.execute(text("SELECT id FROM jobs")).scalar_one()
        ev = {"schema": "pivot.worker-event/v2", "event_id": "kh_badlease", "job_id": jid, "fencing_token": 2, "kind": "progress", "occurred_at": utcnow().isoformat(), "summary": "x", "detail": {"headline": "x", "points": [], "risks": []}, "artifacts": []}
        assert wc.event(ev, "lse_wrong").json()["status"] == "rejected_identity"
        # paused worker: claim refused and events rejected
        cli.post(f"/api/v1/user/workers/{wid}/pause").raise_for_status()
        h2 = wc._headers("POST", path, body)
        assert cli.post(path, content=body, headers=h2).status_code == 204
        ev["event_id"] = "kh_paused"
        assert wc.event(ev, "lse_wrong").json()["status"] in {"rejected_paused", "rejected_identity"}
        cli.post(f"/api/v1/user/workers/{wid}/resume").raise_for_status()
        # revoked worker
        cli.post(f"/api/v1/admin/workers/{wid}/revoke", headers=ADMIN).raise_for_status()
        h3 = wc._headers("POST", path, body)
        assert cli.post(path, content=body, headers=h3).status_code == 401


def test_h4_pause_survives_restart(database: str, tmp_path: Path):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True, artifacts_dir=tmp_path / "arts", attachments_dir=tmp_path / "priv")
    with TestClient(create_app(settings)) as cli:
        cli.put("/api/v1/user/settings", json={"paused": True}).raise_for_status()
        assert cli.get("/api/v1/user/snapshot").json()["paused"] is True
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get("/api/v1/user/snapshot").json()["paused"] is True
        jc = restarted.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers=ADMIN).json()["join_code"]
        wc = _SignedClient(restarted)
        wc.enroll(jc, "paused", {"os": "linux"}, 1)
        assert wc.claim({"os": "linux"}) is None
        restarted.put("/api/v1/user/settings", json={"paused": False}).raise_for_status()


def test_h4_worker_process_physical_boundary(database: str, tmp_path: Path):
    """Run the executor in a user+mount+net namespace jail and prove what it can reach."""
    if shutil.which("unshare") is None or shutil.which("chroot") is None:
        pytest.skip("namespace isolation unavailable")
    probe = tmp_path / "jail" / "probe.py"
    probe.parent.mkdir(parents=True)
    probe.write_text(
        "import json, os, socket, sys\n"
        "os.chdir('/workspace')\n"
        "out = {'cwd': os.getcwd()}\n"
        "for k in ('PIVOT_ADMIN_TOKEN', 'PIVOT_DATABASE_URL', 'DATABASE_URL', 'PIVOT_MAGPIE_TOKEN', 'PIVOT_MAGPIE_URL', 'PIVOT_WORKER_SECRET'):\n"
        "    out['env_' + k] = k in os.environ\n"
        "out['secret_files_visible'] = os.path.exists(os.environ['KH_OUTSIDE'])\n"
        "open('/workspace/wrote.txt', 'w').write('ok')\n"
        "out['workspace_writable'] = os.path.exists('/workspace/wrote.txt')\n"
        "out['attachment'] = open('/attachments/input-1.txt').read().strip()\n"
        "try:\n"
        "    open('/attachments/x', 'w').write('no'); out['attachment_writable'] = True\n"
        "except OSError:\n"
        "    out['attachment_writable'] = False\n"
        "for p in ('/usr/bin/x', '/etc/x'):\n"
        "    try:\n"
        "        open(p, 'w').write('x'); out['ro_' + p] = False\n"
        "    except OSError:\n"
        "        out['ro_' + p] = True\n"
        "try:\n"
        "    socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=2).close(); out['control_plane_reachable'] = True\n"
        "except OSError:\n"
        "    out['control_plane_reachable'] = False\n"
        "open('/workspace/probe.json', 'w').write(json.dumps(out))\n"
        "print('probe-done')\n",
        encoding="utf-8",
    )
    # control-plane listener on the host side
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    outside = tmp_path / "outside" / "secret.txt"
    outside.parent.mkdir(parents=True)
    outside.write_text("CONTROL_PLANE_SECRET", encoding="utf-8")
    att_dir = tmp_path / "att"
    att_dir.mkdir()
    (att_dir / "input-1.txt").write_text("ATTACHMENT_BODY", encoding="utf-8")
    (att_dir / "input-1.txt").chmod(0o400)
    att_dir.chmod(0o500)
    ws = tmp_path / "ws"
    ws.mkdir()
    jail = _build_jail(tmp_path / "root", ws=ws, attachments=att_dir, probe_dir=probe.parent)
    os.environ.update({"PIVOT_ADMIN_TOKEN": "leak", "PIVOT_DATABASE_URL": database, "DATABASE_URL": database, "PIVOT_MAGPIE_TOKEN": "leak", "PIVOT_MAGPIE_URL": "http://127.0.0.1:3425", "PIVOT_WORKER_SECRET": "leak", "KH_OUTSIDE": str(outside)})
    try:
        c = _HostClient()
        cfg = WorkerConfig("http://testserver", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
        host = WorkerHost(cfg, client=c, executors={"probe": _JailAdapter("/usr/bin/python3", jail, ws, probe, port)})
        host.execute_job(_job())
    finally:
        srv.close()
        for k in ("PIVOT_ADMIN_TOKEN", "PIVOT_DATABASE_URL", "DATABASE_URL", "PIVOT_MAGPIE_TOKEN", "PIVOT_MAGPIE_URL", "PIVOT_WORKER_SECRET", "KH_OUTSIDE"):
            os.environ.pop(k, None)
    assert any(e["kind"] == "progress" and e["summary"] == "probe-done" for e in c.events), [(e["kind"], e["summary"]) for e in c.events]
    assert "completed" not in [e["kind"] for e in c.events]
    out = json.loads((ws / "probe.json").read_text())
    assert out["cwd"] == "/workspace"
    assert not any(v for k, v in out.items() if k.startswith("env_")), out
    assert out["secret_files_visible"] is False
    assert out["workspace_writable"] is True and (ws / "wrote.txt").is_file()
    assert out["attachment"] == "ATTACHMENT_BODY" and out["attachment_writable"] is False
    assert out["ro_/usr/bin/x"] is True and out["ro_/etc/x"] is True
    assert out["control_plane_reachable"] is False
    # unapproved external write is blocked by the boundary shim
    guard = tmp_path / "guard_bin"
    from pivot_worker.guardrails import ensure_boundary_guard_shims

    ensure_boundary_guard_shims(guard)
    blocked = subprocess.run([str(guard / "gh"), "pr", "create"], env={"PATH": f"{guard}:/usr/bin:/bin", "PIVOT_ALLOW_EXTERNAL_WRITE": "0"}, capture_output=True, text=True)
    assert blocked.returncode == 126


def _build_jail(root: Path, *, ws: Path, attachments: Path, probe_dir: Path) -> Path:
    for d in ("usr", "etc", "bin", "lib", "lib64", "sbin", "dev", "tmp", "workspace", "attachments", "probe"):
        (root / d).mkdir(parents=True, exist_ok=True)
    setup = root.parent / "jail-setup.sh"
    setup.write_text(
        f'set -e\nROOT="$1"; shift\n'
        'for d in usr etc bin lib lib64 sbin; do\n'
        '  [ -e "/$d" ] || continue\n'
        '  mount --rbind "/$d" "$ROOT/$d"\n'
        '  mount --make-rprivate "$ROOT/$d"\n'
        '  mount -o remount,bind,ro "$ROOT/$d" 2>/dev/null || true\n'
        'done\n'
        'for n in null zero random urandom; do : > "$ROOT/dev/$n"; mount --bind "/dev/$n" "$ROOT/dev/$n"; done\n'
        'mount -t tmpfs tmpfs "$ROOT/tmp"\n'
        f'mount --bind "{ws}" "$ROOT/workspace"\n'
        f'mount --bind "{attachments}" "$ROOT/attachments"\n'
        'mount -o remount,bind,ro "$ROOT/attachments"\n'
        f'mount --bind "{probe_dir}" "$ROOT/probe"\n'
        'cd "$ROOT/workspace"\n'
        'exec chroot "$ROOT" "$@"\n',
        encoding="utf-8",
    )
    return setup


class _JailAdapter(_Scripted):
    def __init__(self, python: str, setup: Path, ws: Path, probe: Path, port: int) -> None:
        super().__init__([])
        self._python, self._setup, self._ws, self._probe, self._port = python, setup, ws, probe, port

    def build_cmd(self, job, workspace, *, config_dir=None, plugin_dir=None) -> list[str]:
        return ["unshare", "--user", "--map-root-user", "--mount", "--net", "--", "/bin/sh", str(self._setup), str(self._setup.parent / "root"),
                self._python, "-I", "/probe/probe.py", str(self._port)]

    def parse(self, lines: Iterator[str]):
        from pivot_worker.executors import ParsedOutput

        for raw in lines:
            s = raw.strip()
            if s:
                yield ParsedOutput(kind="progress", summary=s[:200], detail={"headline": "probe", "points": [], "risks": []})


# ---------------------------------------------------------------- H1 crash / reconnect gaps
def _h1_settings(database: str, tmp_path: Path) -> AppSettings:
    return replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True, artifacts_dir=tmp_path / "arts", attachments_dir=tmp_path / "priv")


def _dispatch_stream(calls: list[str], crash_at: str | None = None, started: threading.Event | None = None, release: threading.Event | None = None):
    """Scripted router that records every model call and can kill the process at a named point."""
    async def stream(_s, messages, _t):
        calls.append("model")
        if crash_at == "after_claim" and started is not None:
            started.set()
            while release is not None and not release.is_set():
                await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"崩溃恢复只派一单","title":"崩溃恢复"}')
        yield StreamEvent(kind="message_end")
    return with_coordinator(stream)


def _turn_counts(database: str, turn_id: str) -> dict[str, int]:
    with Ledger(database).readonly() as db:
        return {
            "tasks": db.execute(text("SELECT count(*) FROM tasks WHERE created_by_turn = :t"), {"t": turn_id}).scalar_one(),
            "jobs": db.execute(text("SELECT count(*) FROM jobs j JOIN tasks t ON t.id = j.task_id WHERE t.created_by_turn = :t"), {"t": turn_id}).scalar_one(),
            "replies": db.execute(text("SELECT count(*) FROM messages WHERE turn_id = :t AND role = 'assistant'"), {"t": turn_id}).scalar_one(),
        }


def test_h1_crash_after_accept_restarts_and_recovers_once(database: str, tmp_path: Path):
    calls: list[str] = []
    settings = _h1_settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "kh_h1_accept", "调研崩溃恢复", channel="web")
        assert ledger.recoverable_turns() == [accepted.turn_id]
    finally:
        ledger.dispose()
    # process "restarts": a brand-new app recovers the turn with no new request
    with TestClient(create_app(settings, stream_fn=_dispatch_stream(calls))) as cli:
        snap = _await_terminal(cli, "kh_h1_accept")
        wait_jobs(cli)
        assert next(m for m in snap["messages"] if m["client_message_id"] == "kh_h1_accept")["status"] == "done"
    assert _turn_counts(database, accepted.turn_id) == {"tasks": 1, "jobs": 1, "replies": 1}
    assert calls == ["model"]
    with TestClient(create_app(settings, stream_fn=_dispatch_stream(calls))) as restarted:
        assert restarted.get("/api/v1/user/snapshot").json()["active_turn"] is None
    assert calls == ["model"], calls


def test_h1_crash_after_claim_restarts_and_recovers_once(database: str, tmp_path: Path):
    calls: list[str] = []
    settings = _h1_settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "kh_h1_claim", "调研领取后崩溃", channel="web")
        claimed = ledger.claim_turn(accepted.turn_id or "", "crashed-owner")
        assert claimed is not None and claimed.attempt == 1
        with ledger._tx() as db:  # the owner died without committing; its lease is now stale
            from pivot_ledger import schema as S

            owner = db.get(S.Setting, ("turn_owner", accepted.turn_id))
            owner.value = {**dict(owner.value or {}), "lease_until": "2020-01-01T00:00:00+00:00"}
        assert ledger.recoverable_turns() == [accepted.turn_id]
    finally:
        ledger.dispose()
    with TestClient(create_app(settings, stream_fn=_dispatch_stream(calls))) as cli:
        snap = _await_terminal(cli, "kh_h1_claim")
        wait_jobs(cli)
        assert next(m for m in snap["messages"] if m["client_message_id"] == "kh_h1_claim")["status"] == "done"
    assert _turn_counts(database, accepted.turn_id) == {"tasks": 1, "jobs": 1, "replies": 1}
    assert calls == ["model"]


def test_h1_crash_before_commit_restarts_and_recovers_once(database: str, tmp_path: Path):
    """Model already answered, but the process died before commit_turn: a restart must not duplicate effects."""
    calls: list[str] = []
    settings = _h1_settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "kh_h1_commit", "调研提交前崩溃", channel="web")
        claimed = ledger.claim_turn(accepted.turn_id or "", "crashed-owner")
        assert claimed is not None
        plan = make_plan(accepted.turn_id or "", "crashed-owner", claimed.attempt, Dispatch(plugin="research", goal="崩溃恢复只派一单", title="崩溃恢复"), PluginRegistry([ROOT / "plugins"]), ledger=ledger, message=claimed.message)
        with ledger._tx() as db:
            from pivot_ledger import schema as S

            owner = db.get(S.Setting, ("turn_owner", accepted.turn_id))
            owner.value = {**dict(owner.value or {}), "lease_until": "2020-01-01T00:00:00+00:00"}
        assert ledger.recoverable_turns() == [accepted.turn_id]
        try:
            ledger.commit_turn(plan)
        except LedgerError as exc:
            assert exc.code == "stale_turn_owner"
        else:
            raise AssertionError("stale owner committed after lease expiry")
        assert _turn_counts(database, accepted.turn_id) == {"tasks": 0, "jobs": 0, "replies": 0}
    finally:
        ledger.dispose()
    with TestClient(create_app(settings, stream_fn=_dispatch_stream(calls))) as cli:
        snap = _await_terminal(cli, "kh_h1_commit")
        wait_jobs(cli)
        assert next(m for m in snap["messages"] if m["client_message_id"] == "kh_h1_commit")["status"] == "done"
    assert _turn_counts(database, accepted.turn_id) == {"tasks": 1, "jobs": 1, "replies": 1}
    assert calls == ["model"]


def test_h1_sse_reconnect_calibrates_from_snapshot(database: str, tmp_path: Path):
    calls: list[str] = []
    settings = _h1_settings(database, tmp_path)
    app = create_app(settings, stream_fn=_dispatch_stream(calls))
    with TestClient(app) as cli:
        receipt = cli.post("/api/v1/user/messages", json={"client_message_id": "kh_h1_sse", "text": "调研断线重连"}).json()
        _await_terminal(cli, "kh_h1_sse")
        events = app.state.bus.after(0)
        assert [e.event for e in events] == ["message", "turn", "message", "message", "task", "turn"], [e.event for e in events]
        offline_at = events[1].cursor  # client saw the turn start, then dropped before the commit
        assert all(e.cursor > offline_at for e in events[2:])
        # reconnecting at the old cursor replays exactly what was committed after the drop
        replay = cli.get(f"/api/v1/user/stream?after={offline_at}&once=1").text
        assert replay.count("event: message") == 2 and replay.count("event: task") == 1 and replay.count("event: turn") == 1
        snap = cli.get("/api/v1/user/snapshot").json()
        task = next(t for t in snap["tasks"] if t["goal"] == "崩溃恢复")
        assert task["state"] == "queued" and task["id"] in replay
        assert snap["active_turn"] is None
        assistant = next(m for m in snap["messages"] if m["role"] == "assistant")
        assert "已提交后台任务" in assistant["text"]
        assert any(block.get("kind") == "task_ref" and block.get("task_id") == task["id"] for block in assistant["blocks"])
        assert [m for m in snap["messages"] if m["client_message_id"] == "kh_h1_sse"][0]["turn_id"] == receipt["turn_id"]
        assert len([t for t in snap["tasks"] if t["goal"] == "崩溃恢复"]) == 1
    # a restarted process has an empty SSE buffer: only the ledger snapshot can calibrate
    with TestClient(create_app(settings, stream_fn=_dispatch_stream(calls))) as restarted:
        assert restarted.get("/api/v1/user/stream?after=0&once=1").text.count("event: message") == 0
        snap = restarted.get("/api/v1/user/snapshot").json()
        assert [t["goal"] for t in snap["tasks"]].count("崩溃恢复") == 1 and snap["active_turn"] is None
        assert len([m for m in snap["messages"] if m["role"] == "assistant"]) == 1
    assert calls == ["model"]
