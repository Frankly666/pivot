"""Synthetic job launch through WorkerHost for managed setup's actual execution seam."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pivot_app.local_worker import _trusted_binary
from pivot_worker import executors, host
from pivot_worker.config import WorkerConfig


def _managed(tmp_path):
    return WorkerConfig(server_url="http://127.0.0.1:19653", worker_id="wrk_fixture",
                        secret="worker-fixture", readonly_only=True, name="managed-fixture",
                        state_dir=tmp_path, managed_claude_bin="/synthetic/claude",
                        managed_gateway_url="http://127.0.0.1:19654")


def test_managed_job_reuses_exact_selected_route_without_global_config_or_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://never-connect.test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "global-should-not-leak")
    monkeypatch.setenv("PIVOT_MAGPIE_URL", "https://also-never.test")
    monkeypatch.setenv("PIVOT_MAGPIE_TOKEN", "configured-test-token")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/irrelevant-socket")
    capture = {}
    def spawn(cmd, *, cwd, env):
        capture.update(cmd=cmd, env=env, cwd=cwd)
        return SimpleNamespace()
    monkeypatch.setattr(host, "spawn_contained", spawn)
    worker = host.WorkerHost(_managed(tmp_path), client=SimpleNamespace(ensure_plugin_cached=lambda *_a: None))
    job, adapter, _ = worker._prepare_job({
        "job_id": "synthetic-job", "access": "readonly", "executor": "claude-code",
        "model": "workbuddy/hy4flash", "goal": "summarize two points",
    })
    worker._launch(job, adapter)
    env = capture["env"]
    assert env["HOME"] == str(tmp_path / "home")
    assert not set(env) & {"SSH_AUTH_SOCK", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "PIVOT_MAGPIE_TOKEN"}
    cfg = json.loads((Path(env["CLAUDE_CONFIG_DIR"]) / "settings.json").read_text())
    assert cfg["env"] == {"ANTHROPIC_BASE_URL": "http://127.0.0.1:19654", "ANTHROPIC_AUTH_TOKEN": "configured-test-token"}
    assert capture["cmd"][0] == "/synthetic/claude"
    assert capture["cmd"][capture["cmd"].index("--model") + 1] == "workbuddy/hy4flash"
    assert "--fallback-model" not in capture["cmd"]
    assert "configured-test-token" not in " ".join(capture["cmd"])
    with pytest.raises(RuntimeError, match="gateway model id"):
        worker._prepare_job({**job, "model": "sonnet"})


def test_managed_probe_neither_receives_token_nor_reports_unparsed_output(tmp_path, monkeypatch):
    monkeypatch.setenv("PIVOT_MAGPIE_TOKEN", "configured-test-token")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "incidental-test-token")
    calls = []
    def run(_cmd, **kwargs):
        env = kwargs["env"]
        assert set(env) <= {"HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "PATH", "LANG"}
        calls.append(_cmd)
        return SimpleNamespace(returncode=0, stdout="2.1.337 (Claude Code)" if len(calls) == 1
                               else "2.1.337 (Claude Code)\nconfigured-test-token")
    monkeypatch.setattr(executors, "subprocess", SimpleNamespace(run=run, DEVNULL=-3))
    adapter = executors.ClaudeCodeExecutor(binary="/synthetic/claude")
    assert adapter.probe().version == "2.1.337"
    assert adapter.probe().version == "unavailable"



def test_untrusted_relative_or_group_writable_cli_is_not_used(tmp_path):
    with pytest.raises(OSError):
        _trusted_binary("claude")
    binary = tmp_path / "claude"
    binary.write_text("fixture")
    binary.chmod(0o775)
    with pytest.raises(OSError):
        _trusted_binary(str(binary))
