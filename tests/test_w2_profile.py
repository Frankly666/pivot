"""W-2 · Worker daemon: tool reporting, profile-driven execution, timeout, access capability.

Offline only: fake control plane, fake executors, real child processes. No model, no network, no 8441.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from pivot_worker import FakeExecutor, WorkerConfig, WorkerHost
from pivot_worker.config import ExecutorProfile, parse_profile, resolve_job_profile
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.host import safe_probe

PROFILE = {
    "model": "workbuddy/profile-model", "fallback_model": "workbuddy/profile-fallback", "allowed_access": ["readonly"],
    "max_concurrent": 2, "timeout_s": 900, "effort": "low", "heartbeat_interval_s": 5, "enabled": True,
}


class _Client:
    """Fake control plane: records events, answers the profile endpoint, hands out one Job."""

    def __init__(self, job: dict[str, Any] | None = None, profile: dict[str, Any] | None = None, profile_status: int = 200, refuse_at: int | None = None) -> None:
        self.events: list[dict[str, Any]] = []
        self.claims: list[dict[str, Any]] = []
        self.job, self.profile, self.profile_status, self.refuse_at = job, profile, profile_status, refuse_at

    def claim(self, free_slots: int, labels: dict[str, Any], executors: list[dict[str, Any]], *, wait_s: int = 0) -> dict[str, Any] | None:
        self.claims.append({"labels": labels, "executors": executors})
        return self.job

    def get_profile(self, tool_class: str) -> dict[str, Any] | None:
        if self.profile_status == 404:
            return None
        return self.profile

    def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
        self.events.append(event)
        if self.refuse_at is not None and len(self.events) >= self.refuse_at:
            return {"status": "accepted", "cancel": True, "commands": []}
        return {"status": "accepted", "cancel": False, "commands": []}

    def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
        return {"kind": kind, "uri": "/x", "sha256": "0" * 64, "title": title, "size": len(data)}

    def ensure_plugin_cached(self, *a: Any) -> None:
        return None


def _job(**extra: Any) -> dict[str, Any]:
    base = {"job_id": "job_w2", "task_id": "tsk_w2", "fencing_token": 1, "lease_token": "lse_x", "access": "readonly",
            "goal": "g", "plugin": {}, "executor": "probe", "timeout_s": 1800}
    return {**base, **extra}


def _host(tmp_path: Path, client: _Client, adapter: Any, **cfg_kw: Any) -> WorkerHost:
    cfg = WorkerConfig("http://worker.invalid", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state", **cfg_kw)
    host = WorkerHost(cfg, client=client, executors={"probe": adapter})
    host.heartbeat_interval_s, host.silence_timeout_s = 0.05, 0.2
    return host


def _flag(cmd: list[str], flag: str) -> str:
    return cmd[cmd.index(flag) + 1]


# ------------------------------------------------------------------ 1 · tool reporting (ADR §9)
def test_startup_reports_every_tool_class_and_version():
    ex = ClaudeCodeExecutor()
    inventory = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}), client=_Client(), executors={"claude-code": ex}).executor_inventory()
    assert inventory[0]["name"] == "claude-code"
    assert isinstance(inventory[0]["version"], str) and inventory[0]["version"]
    assert inventory[0]["attachment_input"] is True


def test_every_heartbeat_reports_the_tools_again(tmp_path: Path):
    client = _Client(refuse_at=3)
    adapter = FakeExecutor("probe", mode="script", script="import time\ntime.sleep(60)\n")
    host = _host(tmp_path, client, adapter)
    assert host.execute_job(_job())["cancel"] is True
    beats = [e for e in client.events if e["kind"] == "heartbeat"]
    assert len(beats) >= 2, [e["kind"] for e in client.events]
    assert all("工具 probe=fake-1.0" in b["detail"]["points"] for b in beats), beats[0]


def test_a_probe_that_explodes_is_reported_as_unavailable_and_never_crashes():
    class _Boom:
        name = "boom"

        def probe(self):
            raise RuntimeError("probe exploded")

    meta = safe_probe(_Boom())
    assert meta.name == "boom" and meta.version == "unavailable"
    host = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}), client=_Client(), executors={"boom": _Boom()})
    assert host.tool_report() == ["boom=unavailable"] and host.executor_inventory()[0]["version"] == "unavailable"


def test_a_missing_tool_binary_is_unavailable_not_a_crash():
    original = os.environ.get("PATH")
    os.environ["PATH"] = str(Path(os.sep) / "nonexistent-pivot-bin")
    try:
        assert ClaudeCodeExecutor().probe().version == "unavailable"
    finally:
        if original is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = original


# ------------------------------------------------------------------ 2 · the profile decides (ADR §1)
def test_claim_profile_overrides_toml_model_fallback_and_effort():
    cfg = WorkerConfig("http://x", "w", "s", "n", {}, readonly_model="workbuddy/toml-model", fallback_model="workbuddy/toml-fallback")
    prof = resolve_job_profile(cfg, _job(executor="claude-code", profile=PROFILE))
    assert (prof.model, prof.fallback_model, prof.effort) == ("workbuddy/profile-model", "workbuddy/profile-fallback", "low")
    host = WorkerHost(cfg, client=_Client(), executors={"claude-code": ClaudeCodeExecutor()})
    cmd = host._with_profile(_job(model="sonnet"), prof)  # the envelope's alias never reaches the CLI
    assert _flag(ClaudeCodeExecutor().build_cmd(cmd, Path("/tmp")), "--model") == "workbuddy/profile-model"
    built = ClaudeCodeExecutor().build_cmd(cmd, Path("/tmp"))
    assert _flag(built, "--fallback-model") == "workbuddy/profile-fallback" and _flag(built, "--effort") == "low"


def test_profile_timeout_is_the_minimum_of_envelope_and_profile():
    cfg = WorkerConfig("http://x", "w", "s", "n", {})
    assert resolve_job_profile(cfg, _job(profile=PROFILE, timeout_s=1800)).timeout_s == 900
    assert resolve_job_profile(cfg, _job(profile={**PROFILE, "timeout_s": 3600}, timeout_s=300)).timeout_s == 300
    assert resolve_job_profile(cfg, _job(timeout_s=1800)).timeout_s == 1800


def test_profile_heartbeat_interval_is_used_while_a_job_runs(tmp_path: Path):
    client = _Client(refuse_at=2)
    adapter = FakeExecutor("probe", mode="script", script="import time\ntime.sleep(60)\n")
    host = _host(tmp_path, client, adapter)
    host.heartbeat_interval_s = 30.0
    started = time.monotonic()
    host.execute_job(_job(profile={**PROFILE, "heartbeat_interval_s": 0.05}))
    assert time.monotonic() - started < 5.0  # a 30s heartbeat could not have fired in this run
    assert client.events[0]["kind"] == "heartbeat", [e["kind"] for e in client.events]


def test_old_control_plane_without_a_profile_falls_back_to_toml():
    cfg = WorkerConfig("http://x", "w", "s", "n", {}, readonly_model="workbuddy/toml-model", fallback_model="workbuddy/toml-fallback")
    assert parse_profile("claude-code", None) is None
    assert parse_profile("claude-code", "not-an-object") is None
    prof = resolve_job_profile(cfg, _job(executor="claude-code"))
    assert prof.model == "" and prof.fallback_model == "workbuddy/toml-fallback"
    host = WorkerHost(cfg, client=_Client(), executors={"claude-code": ClaudeCodeExecutor()})
    cmd = ClaudeCodeExecutor(readonly_model="workbuddy/toml-model", fallback_model="workbuddy/toml-fallback").build_cmd(host._with_profile(_job(), prof), Path("/tmp"))
    assert _flag(cmd, "--model") == "workbuddy/toml-model" and _flag(cmd, "--fallback-model") == "workbuddy/toml-fallback"
    assert "--effort" not in cmd


def test_old_control_plane_job_runs_to_completion_through_the_host(tmp_path: Path):
    client = _Client()
    host = _host(tmp_path, client, FakeExecutor("probe", mode="complete"))
    assert host.execute_job(_job())["status"] == "accepted"
    assert [e["kind"] for e in client.events][-1] == "completed"


def test_profile_404_is_treated_as_an_old_control_plane():
    host = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}), client=_Client(profile_status=404), executors={"claude-code": ClaudeCodeExecutor()})
    assert host.profile_for("claude-code") is None and host.access_labels() == {}


# ------------------------------------------------------------------ 5 · wall clock (ADR §1.5)
def test_a_job_that_outruns_the_profile_timeout_is_killed_and_closed_as_timeout(tmp_path: Path):
    client = _Client()
    pid = tmp_path / "pid"
    adapter = FakeExecutor("probe", mode="script", script=f"import os,time\nopen({str(pid)!r},'w').write(str(os.getpid()))\ntime.sleep(60)\n")
    host = _host(tmp_path, client, adapter)
    host.heartbeat_interval_s = 30.0
    ack = host.execute_job(_job(profile={**PROFILE, "timeout_s": 0.3}))
    assert ack["status"] == "accepted"
    assert [e["kind"] for e in client.events] == ["terminal_failure"], [e["kind"] for e in client.events]
    assert client.events[0]["detail"]["risks"] == ["job_timeout"]
    proc = subprocess.run([sys.executable, "-c", f"import os; os.kill({int(pid.read_text())}, 0)"], capture_output=True)
    assert proc.returncode != 0, "the executor process was still alive after the timeout"


def test_a_job_within_the_timeout_still_completes(tmp_path: Path):
    client = _Client()
    host = _host(tmp_path, client, FakeExecutor("probe", mode="complete"))
    host.execute_job(_job(profile={**PROFILE, "timeout_s": 30}))
    assert [e["kind"] for e in client.events][-1] == "completed"


# ------------------------------------------------------------------ 8 · a new machine only takes readonly (ADR §7.1)
def test_a_new_machine_reports_only_readonly_and_refuses_everything_else(tmp_path: Path):
    client = _Client(job=_job(), profile=PROFILE)
    host = _host(tmp_path, client, FakeExecutor("probe", mode="complete"), allowed_access=("readonly",))
    assert host.access_labels() == {"access:readonly": "1"}
    assert host.run_once() is True
    assert client.claims[0]["labels"]["access:readonly"] == "1" and "access:worktree" not in client.claims[0]["labels"]

    for access in ("worktree", "external"):
        client = _Client()
        state = tmp_path / f"state-{access}"
        host = WorkerHost(WorkerConfig("http://worker.invalid", "w", "s", "probe", {"os": "linux"}, state_dir=state, allowed_access=("readonly",)),
                          client=client, executors={"probe": FakeExecutor("probe", mode="complete")})
        host.execute_job(_job(access=access, profile=PROFILE))
        assert [e["kind"] for e in client.events] == ["terminal_failure"]
        assert client.events[0]["detail"]["risks"] == ["worker_access_not_allowed"]
        assert not (state / "children").exists()  # a refused Job starts nothing


def test_access_capability_comes_from_the_profile_when_the_control_plane_has_one():
    host = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}), client=_Client(profile={**PROFILE, "allowed_access": ["readonly", "worktree"]}),
                      executors={"claude-code": ClaudeCodeExecutor()})
    assert host.access_labels() == {"access:readonly": "1", "access:worktree": "1"}


def test_profile_is_a_plain_dataclass_with_safe_defaults():
    prof = parse_profile("claude-code", {"model": "  workbuddy/x  ", "timeout_s": -5, "max_concurrent": 0, "allowed_access": ["readonly", 3, ""]})
    assert isinstance(prof, ExecutorProfile)
    assert (prof.model, prof.timeout_s, prof.max_concurrent, prof.allowed_access) == ("workbuddy/x", 0.0, 1, ("readonly",))
    assert replace(prof, enabled=False).enabled is False
