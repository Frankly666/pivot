"""Tests for the universal stdlib-only ACP JSON-RPC 2.0 executor and cloud executor routes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from pivot_cloud.routes import browser_route, workbench_route, worker_route
from pivot_worker.acp_executor import AcpAgentSpec, AcpExecutor, BUILTIN_ACP_SPECS, load_acp_manifests


def test_builtin_acp_specs_and_manifest_discovery(tmp_path: Path):
    assert {"gemini", "opencode", "goose"} <= set(BUILTIN_ACP_SPECS)
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    (agents_dir / "custom-acp.json").write_text(
        json.dumps({
            "name": "custom-acp",
            "label": "Custom ACP",
            "binary": "custom-acp-cli",
            "acp_args": ["acp", "--stdio"],
            "gateway_env": ["OPENAI_BASE_URL", "OPENAI_API_KEY"],
        }),
        encoding="utf-8",
    )
    (agents_dir / "bad.json").write_text(json.dumps({"name": "../evil", "binary": "sh", "acp_args": []}), encoding="utf-8")
    loaded = load_acp_manifests([tmp_path])
    assert list(loaded) == ["custom-acp"]
    ex = AcpExecutor(loaded["custom-acp"])
    env = ex.gateway_env_for("http://127.0.0.1:18773/", "tok-123")
    assert env == {"OPENAI_BASE_URL": "http://127.0.0.1:18773/v1", "OPENAI_API_KEY": "tok-123"}


def test_acp_executor_end_to_end_jsonrpc_and_readonly_permissions(tmp_path: Path):
    fake_agent = tmp_path / "fake_acp_agent.py"
    fake_agent.write_text(
        """import json, sys
def send(obj):
    print(json.dumps(obj), flush=True)
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    if m == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif m == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "ses_acp_1"}})
    elif m == "session/prompt":
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "ses_acp_1", "update": {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking step"}}}})
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "ses_acp_1", "update": {"sessionUpdate": "tool_call", "title": "Read file", "kind": "read", "rawInput": {"path": "README.md"}}}})
        send({"jsonrpc": "2.0", "id": 99, "method": "session/request_permission", "params": {"toolCall": {"kind": "edit", "title": "Edit file"}, "options": [{"optionId": "allow", "kind": "allow_once"}, {"optionId": "deny", "kind": "reject_once"}]}})
    elif msg.get("id") == 99:
        outcome = msg["result"]["outcome"]
        assert outcome == {"outcome": "selected", "optionId": "deny"}, outcome
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "ses_acp_1", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Hello from ACP"}}}})
        send({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        break
""",
        encoding="utf-8",
    )
    wrapper = tmp_path / "run_fake.py"
    wrapper.write_text(f"import runpy, sys\nrunpy.run_path({str(fake_agent)!r}, run_name='__main__')\n", encoding="utf-8")
    spec = AcpAgentSpec(name="gemini", label="Fake Gemini", binary=sys.executable, acp_args=(str(wrapper),))
    executor = AcpExecutor(spec)
    cfg_dir = tmp_path / "cfg"
    cmd = executor.build_cmd({"goal": "check repo", "access": "readonly"}, tmp_path, config_dir=cfg_dir)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    outputs = list(executor.parse(iter(proc.stdout)))
    rc = proc.wait(timeout=10)
    assert rc == 0, proc.stderr.read() if proc.stderr else ""
    assert any(o.session_id == "ses_acp_1" for o in outputs)
    assert any(o.tool_name == "Read file" for o in outputs)
    assert outputs[-1].kind == "completed"
    assert "Hello from ACP" in outputs[-1].report


def test_owner_workbench_routes_expose_executor_hub_without_weakening_public_cloud():
    for method, path in (
        ("GET", "/api/v1/user/executor-profiles"),
        ("PUT", "/api/v1/user/executor-profiles/gemini"),
        ("GET", "/api/v1/user/join-codes"),
        ("POST", "/api/v1/user/join-codes"),
        ("DELETE", "/api/v1/user/join-codes/jcd_123"),
        ("GET", "/api/v1/user/worker-bootstrap.sh"),
        ("GET", "/api/v1/user/worker-package"),
        ("POST", "/api/v1/user/workers/wrk_1/pause"),
        ("POST", "/api/v1/user/workers/wrk_1/resume"),
    ):
        assert workbench_route(method, path), (method, path)
        assert not browser_route(method, path), (method, path)
        assert not worker_route(method, path), (method, path)
    assert not workbench_route("POST", "/api/v1/admin/join-codes")
    assert not workbench_route("POST", "/api/v1/worker/claim")
    assert not workbench_route("DELETE", "/api/v1/user/workers/wrk_1")
