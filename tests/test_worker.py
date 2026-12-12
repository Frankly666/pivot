"""Tests for pivot_worker host, executor SPI, guardrails, artifacts, and cancel."""

from __future__ import annotations
from tests.coordination_fixture import wait_jobs, with_coordinator, advance

import os
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_worker import FakeExecutor, WorkerConfig, WorkerHost, WorkerHttpClient
from pivot_worker.guardrails import ensure_boundary_guard_shims, strip_control_plane_secrets
from tests.test_app_router import _await_terminal


class _TestClientAdapter(WorkerHttpClient):
    def __init__(self, tc: TestClient, worker_id: str = "", secret: str = "") -> None:
        super().__init__("http://testserver", worker_id, secret)
        self._tc = tc

    def _request(self, method: str, path: str, body: bytes = b"", extra_headers: dict[str, str] | None = None, *, sign: bool = True) -> tuple[int, bytes]:
        headers = self._signed_headers(method, path, body, extra_headers) if sign else dict(extra_headers or {})
        resp = self._tc.request(method, path, content=body if method in {"POST", "PUT"} else None, headers=headers)
        return resp.status_code, resp.content

    def claim(self, free_slots: int, labels: dict[str, Any], executors: list[dict[str, Any]], *, wait_s: int = 0) -> dict[str, Any] | None:
        import json
        path = "/api/v1/worker/claim"
        body = json.dumps({"free_slots": free_slots, "labels": {**labels, "coordinator_v1": True}, "executors": executors}, separators=(",", ":")).encode("utf-8")
        headers = self._signed_headers("POST", path, body, {"Content-Type": "application/json"})
        resp = self._tc.post(path, content=body, headers=headers)
        if resp.status_code == 204:
            return None
        return resp.json()


def test_worker_host_claim_plugin_artifact_and_guardrails(database: str, tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    settings = replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=True)
    app = create_app(settings)
    with TestClient(app) as cli:
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": settings.admin_token}).json()["join_code"]
        adapter_cli = _TestClientAdapter(cli)
        wid, sec = adapter_cli.enroll(jc, "local-test-worker", {"os": "linux", "git": "1"}, 2)
        tpl = tmp_path / "template"
        (tpl / "skills" / "base-skill").mkdir(parents=True)
        (tpl / "skills" / "base-skill" / "SKILL.md").write_text("# Base Skill", encoding="utf-8")

        cfg = WorkerConfig(
            server_url="http://testserver",
            worker_id=wid,
            secret=sec,
            name="local-test-worker",
            labels={"os": "linux", "git": "1"},
            state_dir=tmp_path / "worker_state",
            template_dir=tpl,
        )
        host = WorkerHost(cfg, client=adapter_cli, executors={"claude-code": FakeExecutor("claude-code"), "fake": FakeExecutor("fake")})
        cli.post("/api/v1/user/messages", json={"client_message_id": "w_msg_1", "text": "做一次只读调研：核验worker"}).raise_for_status()
        _await_terminal(cli, "w_msg_1")
        wait_jobs(cli)
        job = adapter_cli.claim(1, cfg.labels, host.executor_inventory())
        assert job is not None
        ack = host.execute_job(job, extra_artifacts=[("report", "调研报告.txt", b"hello-artifact")])
        assert ack["status"] == "accepted"
        wait_jobs(cli,state='done')
        td = cli.get(f"/api/v1/user/tasks/{job['task_id']}").json()
        assert td["task"]["state"] == "done"
        assert len(td["task"]["artifacts"]) == 1
        art_uri = td["task"]["artifacts"][0]["uri"]
        assert cli.get(art_uri).content == b"hello-artifact"
        # Check guardrails stripped secrets and blocked gh pr create
        env = {"PIVOT_ADMIN_TOKEN": "leak", "PATH": os.environ.get("PATH", "")}
        strip_control_plane_secrets(env)
        assert "PIVOT_ADMIN_TOKEN" not in env
        gdir = ensure_boundary_guard_shims(tmp_path / "gb")
        proc = subprocess.run([str(gdir / "gh"), "pr", "create"], env={"PATH": f"{gdir}:/usr/bin:/bin", "PIVOT_ALLOW_EXTERNAL_WRITE": "0"}, capture_output=True, text=True)
        assert proc.returncode == 126


def test_worker_cancel_command_terminates_process(database: str, tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    settings = replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=True)
    app = create_app(settings)
    with TestClient(app) as cli:
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": settings.admin_token}).json()["join_code"]
        adapter_cli = _TestClientAdapter(cli)
        wid, sec = adapter_cli.enroll(jc, "w-cancel", {"os": "linux"}, 1)
        cfg = WorkerConfig(server_url="http://testserver", worker_id=wid, secret=sec, name="w-cancel", labels={"os": "linux"}, state_dir=tmp_path / "ws2")
        host = WorkerHost(cfg, client=adapter_cli, executors={"claude-code": FakeExecutor("claude-code", mode="sleep"), "fake": FakeExecutor("sleep", mode="sleep")})
        cli.post("/api/v1/user/messages", json={"client_message_id": "w_msg_cancel", "text": "调研长时间任务"}).raise_for_status()
        _await_terminal(cli, "w_msg_cancel")
        wait_jobs(cli)
        job = adapter_cli.claim(1, cfg.labels, host.executor_inventory())
        assert job is not None
        # Cancel task on server before execution reports progress
        cli.post(f"/api/v1/user/tasks/{job['task_id']}/cancel").raise_for_status()
        ack = host.execute_job(job)
        assert ack["cancel"] is True or ack["status"] == "rejected_terminal"
