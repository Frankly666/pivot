"""ASGI to real child job, placement and launch arguments. Never start a process."""
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock, patch

import pytest

from pivot_app.api.worker import ClaimReq, _claim_labels
from pivot_ledger import schema as S
from pivot_ledger.jobs import resume, spawn
from pivot_worker.config import WorkerConfig
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.host import WorkerHost
from tests.test_super_agent_api import BODY, GET, POST, READ, SEND, client, state
from tests.test_worker_capability import Store as Claims

VERSION = "2.1.332 (Claude Code)"
STEP = {"step_id":"read", "role_label":"评审", "executor":"custom", "equipment":["mcp:sample","tool:write"],
        "goal":"--option-like-text\n只作合成资料分析。"}


async def planned():
    runtime = state()
    db = runtime.ledger
    async with client(runtime) as c:
        assert (await c.post(POST, json=BODY, headers=SEND)).status_code == 201
        card, = db.of(S.Task)
        with patch("pivot_ledger.jobs.resolve_task_equipment", side_effect=AssertionError), \
                patch("pivot_ledger.jobs.available_executors", side_effect=AssertionError):
            job = spawn(db, card, STEP, "coordinator", 0)
            retry = resume(db, card, job, "retry", "")
        for item in (job, retry):
            e = item.envelope
            assert e["input_only_v1"] and "input_only_v1=True" in item.requires
            assert "os=linux" in item.requires and "os=linux|darwin" not in item.requires
            assert e["access"] == "readonly" and e["executor"] == "claude-code" and not e["repo"]
            assert not e["attachments"] and not e["equipment"] and not e.get("references")
        assert (await c.get(GET, headers=READ)).json()["phase"] == "waiting"
        card.access = "worktree"
        with pytest.raises(ValueError):
            spawn(db, card, STEP, "invalid", 0)
        card.access = "readonly"
    # Server column defaults assigned by PostgreSQL in production.
    job.fencing_token, job.attempts = 1, 0
    return card, job


def worker(root):
    cfg = WorkerConfig(server_url="http://127.0.0.1:1", worker_id="w", name="synthetic", secret="",
                       state_dir=root, template_dir=root/"template", labels={"os":"linux","coordinator_v1":True})
    return WorkerHost(cfg, client=Mock(), executors={"claude-code":ClaudeCodeExecutor()})


async def test_replay_compatible_probe_and_fresh_claim_only(tmp_path):
    db = Claims()
    db.task, db.job = await planned()
    host = worker(tmp_path)
    with patch("sys.platform", "linux"), patch("pivot_worker.executors.shutil.which", return_value="synthetic"), \
            patch("pivot_worker.executors.subprocess.run", return_value=CompletedProcess([], 0, VERSION + "\n")):
        host._claim(0)
    wire = dict(host.client.claim.call_args.kwargs)
    wire.pop("wait_s")
    assert wire["executors"][0]["version"] == VERSION
    assert wire["capabilities"]["input_only_v1"] is True
    wire["labels"]["input_only_v1"] = True
    for flag, version in [(False,VERSION), ("true",VERSION), (1,VERSION), (True,None), (True,"unavailable"),
                          (True,"2.0.0 (Claude Code)"), (True,"unknown")]:
        source = {**wire, "capabilities":{"input_only_v1":flag},
                  "executors":[{"name":"claude-code","version":version}]}
        db.node.labels = _claim_labels(ClaimReq(**source))
        assert not db.node.labels.get("input_only_v1")
        assert db.claim_job("w",1,input_only=True).job_id is None
    db.node.labels = _claim_labels(ClaimReq(**wire))
    assert db.node.labels["input_only_v1"]
    assert db.claim_job("w",1).job_id is None  # An older long-poll cannot borrow a fresh presence.
    assert db.job.state == "pending" and not db.job.attempts
    assert db.claim_job("w",1,input_only=True).job_id == db.job.id
    assert db.claim_job("w",1,input_only=True).job_id is None and db.job.attempts == 1


@patch.dict(os.environ, {"SYNTHETIC_UNRELATED":"not-inherited"})
async def test_only_stdin_without_tools_templates_or_user_environment(tmp_path):
    _, job = await planned()
    host = worker(tmp_path)
    host.cfg.template_dir.mkdir()
    (host.cfg.template_dir/"mcp.json").write_text('{"mcpServers":{"unused":{}}}')
    def no_process(cmd, *, cwd, env, stdin):
        assert env["HOME"] == cwd and not list(Path(cwd).iterdir())
        assert "SYNTHETIC_UNRELATED" not in env
        assert stdin.read().decode() == STEP["goal"] and STEP["goal"] not in cmd
        assert "--bare" in cmd and "--strict-mcp-config" in cmd and "--restricted" in cmd
        assert cmd[cmd.index("--tools")+1] == "" and "--allowedTools" not in cmd
        assert json.loads(cmd[cmd.index("--mcp-config")+1]) == {"mcpServers":{}}
        settings = json.loads(cmd[cmd.index("--settings")+1])
        assert settings["disableAllHooks"] and not any(settings["enabledPlugins"].values())
        return Mock()
    with patch("pivot_worker.host.spawn_contained", side_effect=no_process), \
            patch("pivot_worker.input_only.magpie_gateway_env",return_value={}), \
            patch("pivot_worker.input_only.shutil.which", return_value="synthetic"), \
            patch("pivot_worker.host.materialize_claude_config", side_effect=AssertionError):
        prepared, adapter, files = host._prepare_job(job.envelope)
        assert not files
        first = host._launch(prepared,adapter)[2]
        assert host._launch(prepared,adapter)[2] != first
    assert not host.client.mock_calls


async def test_bad_envelopes_denied_before_data_fetch_or_launch(tmp_path):
    _, job = await planned()
    host = worker(tmp_path)
    for invalid in [{"equipment":[{"kind":"tool"}]}, {"attachments":[{"kind":"text"}]}, {"repo":{"key":"x"}},
                    {"access":"external"}, {"input_only_v1":False}, {"model":"other"}, {"plugin":{"name":"other"}},
                    {"references":[{"task_id":"another"}]}, {"executor":"custom"}]:
        with pytest.raises(RuntimeError):
            host._prepare_job({**job.envelope, **invalid})
    host.executors["claude-code"] = Mock()
    with pytest.raises(RuntimeError):
        host._prepare_job(job.envelope)
    assert not host.client.mock_calls
