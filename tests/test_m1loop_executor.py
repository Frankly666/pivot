"""M1-A executor probe fixes, verified offline against recorded real stream-json fixtures.

The fixtures under tests/fixtures/m1_claude_stream_*.jsonl were captured from the real Claude Code CLI
through the local Magpie gateway on 2026-12-04 (see docs/m1-loop-verification.md, P2). Nothing here
calls a model or the network.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pivot_worker import ClaudeCodeExecutor, WorkerConfig, WorkerHost
from pivot_worker.executors import DEFAULT_READONLY_FALLBACK_MODEL, DEFAULT_READONLY_MODEL, READONLY_TOOLS, WRITE_TOOLS

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> list[str]:
    return [ln for ln in (FIXTURES / name).read_text(encoding="utf-8").splitlines() if ln.strip()]


def _flag(cmd: list[str], flag: str) -> str:
    return cmd[cmd.index(flag) + 1]


# ---------------------------------------------------------------- ① model resolution
def test_alias_model_is_never_passed_through_to_the_gateway():
    ex = ClaudeCodeExecutor()
    cmd = ex.build_cmd({"goal": "g", "model": "sonnet", "access": "readonly"}, Path("/tmp"))
    # The probe showed `--model sonnet` resolves through the inherited env to a blocked model (HTTP 502).
    assert _flag(cmd, "--model") == DEFAULT_READONLY_MODEL
    assert ex.resolve_model("sonnet") == DEFAULT_READONLY_MODEL
    assert ex.resolve_model(None) == DEFAULT_READONLY_MODEL
    assert ex.resolve_model("") == DEFAULT_READONLY_MODEL

    full = "workbuddy/deepseek-v4.1-flash"
    assert ex.resolve_model(full) == full
    assert _flag(ex.build_cmd({"goal": "g", "model": full, "access": "readonly"}, Path("/tmp")), "--model") == full

    mapped = ClaudeCodeExecutor(model_map={"sonnet": "workbuddy/claude-sonnet-5-5"})
    assert mapped.resolve_model("Sonnet") == "workbuddy/claude-sonnet-5-5"
    assert mapped.resolve_model("opus") == DEFAULT_READONLY_MODEL


def test_readonly_job_gets_tool_allowlist_denylist_and_fallback_model():
    ex = ClaudeCodeExecutor()
    cmd = ex.build_cmd({"goal": "g", "model": "sonnet", "access": "readonly"}, Path("/tmp"))
    assert _flag(cmd, "--tools") == ",".join(READONLY_TOOLS)
    assert _flag(cmd, "--allowedTools") == ",".join(READONLY_TOOLS)
    assert _flag(cmd, "--disallowedTools") == ",".join(WRITE_TOOLS)
    assert _flag(cmd, "--permission-prompts") == "none"
    assert _flag(cmd, "--fallback-model") == DEFAULT_READONLY_FALLBACK_MODEL
    assert _flag(cmd, "--output-format") == "stream-json"

    # A job that already runs the fallback model does not ask for it again.
    same = ex.build_cmd({"goal": "g", "model": DEFAULT_READONLY_FALLBACK_MODEL, "access": "readonly"}, Path("/tmp"))
    assert "--fallback-model" not in same


def test_non_readonly_job_keeps_the_full_tool_set():
    ex = ClaudeCodeExecutor()
    cmd = ex.build_cmd({"goal": "g", "model": "sonnet", "access": "worktree"}, Path("/tmp"))
    assert "--tools" not in cmd and "--allowedTools" not in cmd and "--disallowedTools" not in cmd
    assert "--permission-prompts" not in cmd and "--fallback-model" not in cmd
    assert _flag(cmd, "--model") == DEFAULT_READONLY_MODEL


# ---------------------------------------------------------------- ② ④ parsing the real stream
def test_recorded_success_stream_parses_to_progress_then_completed_with_usage():
    ex = ClaudeCodeExecutor()
    out = list(ex.parse(iter(_fixture("m1_claude_stream_success.jsonl"))))
    kinds = [p.kind for p in out]
    assert kinds[0] == "progress" and kinds[-1] == "completed", kinds
    assert "调用工具 Read" in out[0].summary
    assert len(out) == 3  # tool call, final answer text, receipt
    final = out[-1]
    assert "蓝鲸" in final.summary and "2026-12-31" in final.summary
    assert final.report == final.summary.replace("**", "") or "蓝鲸" in final.report
    assert any(p.startswith("用量 ") and "model=workbuddy/kimi-k3.1-pro" in p for p in final.detail["points"]), final.detail
    assert any("in=" in p and "out=" in p and "cost_usd=" in p for p in final.detail["points"])
    # everything sent to the ledger is one line
    for p in out:
        assert "\n" not in p.summary and "\n" not in p.detail["headline"]


def test_recorded_write_denied_stream_reports_denials_and_still_completes():
    ex = ClaudeCodeExecutor()
    out = list(ex.parse(iter(_fixture("m1_claude_stream_write_denied.jsonl"))))
    assert out[-1].kind == "completed"
    assert any("调用工具 Write" in p.summary for p in out)
    assert any("调用工具 Bash" in p.summary for p in out)
    assert "权限拒绝 2 次" in out[-1].detail["points"]


def test_recorded_blocked_model_stream_never_completes_and_surfaces_the_retry():
    ex = ClaudeCodeExecutor()
    out = list(ex.parse(iter(_fixture("m1_claude_stream_blocked_model.jsonl"))))
    assert [p.kind for p in out] == ["progress"]
    assert "网关重试 1/9" in out[0].summary and "502" in out[0].summary
    assert not any(p.kind in {"completed", "terminal_failure"} for p in out)


def test_gateway_retry_and_model_fallback_lines_become_progress():
    ex = ClaudeCodeExecutor()
    lines = [
        '{"type":"system","subtype":"api_retry","attempt":2,"max_retries":9,"error_status":502}',
        '{"type":"system","subtype":"model_fallback"}',
        '{"type":"result","is_error":false,"result":"已核查 2 个文件，结论：无异常"}',
    ]
    out = list(ex.parse(iter(lines)))
    assert [p.kind for p in out] == ["progress", "progress", "completed"]
    assert "网关重试 2/9" in out[0].summary
    assert DEFAULT_READONLY_FALLBACK_MODEL in out[1].summary


def test_parse_never_fabricates_completion_on_eof_or_error_result():
    ex = ClaudeCodeExecutor()
    assert list(ex.parse(iter([]))) == []
    assert [p.kind for p in ex.parse(iter(['{"type":"result"}']))] == []
    err = list(ex.parse(iter(['{"type":"result","is_error":true,"result":"Not logged in"}'])))
    assert [p.kind for p in err] == ["terminal_failure"]
    # a non-JSON line is progress, never a receipt
    assert [p.kind for p in ex.parse(iter(["warning: something"]))] == ["progress"]


# ---------------------------------------------------------------- host wiring
class _RecordingClient:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.uploaded: list[tuple[str, str, bytes]] = []

    def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
        self.events.append(event)
        return {"status": "accepted", "cancel": False, "commands": []}

    def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
        import hashlib

        self.uploaded.append((kind, title, data))
        return {"kind": kind, "uri": "/x", "sha256": hashlib.sha256(data).hexdigest(), "title": title, "size": len(data)}


class _StreamExecutor:
    """Feeds a recorded stream through the real parser instead of starting a process."""

    name = "claude-code"

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines

    def probe(self):
        from pivot_worker.executors import ExecutorCapabilities, ExecutorMeta

        return ExecutorMeta(name=self.name, version="fixture", capabilities=ExecutorCapabilities(stream=True, attachments=True))

    def build_cmd(self, job, workspace, *, config_dir=None, plugin_dir=None):
        return ["true"]

    def parse(self, lines):
        return ClaudeCodeExecutor().parse(iter(self._lines))

    def cancel(self, proc):  # pragma: no cover - the fixture run ends by itself
        proc.kill()


class _EmptyStdout:
    """`host._pump_output` reads with `iter(proc.stdout.readline, "")`; the fixture executor ignores it."""

    def readline(self) -> str:
        return ""


class _Proc:
    """A finished child: the recorded stream is replayed by the executor, not read from a pipe."""

    returncode = 0
    stdout = _EmptyStdout()

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        return None


def _host(tmp_path: Path, client: _RecordingClient, lines: list[str], **cfg_kw: Any) -> WorkerHost:
    cfg = WorkerConfig("http://worker.invalid", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state", **cfg_kw)
    host = WorkerHost(cfg, client=client, executors={"claude-code": _StreamExecutor(lines)})
    host._spawn = lambda job, adapter: _Proc()  # type: ignore[method-assign]
    host._prepare_job = lambda job: (job, host.executors["claude-code"])  # type: ignore[method-assign]
    return host


def _job(**extra: Any) -> dict[str, Any]:
    return {"job_id": "job_probe", "task_id": "tsk_probe", "fencing_token": 1, "lease_token": "lse_x", "access": "readonly", "goal": "g", "plugin": {}, "executor": "claude-code", **extra}


def test_host_uploads_the_full_report_as_an_artifact_before_completing(tmp_path: Path):
    client = _RecordingClient()
    host = _host(tmp_path, client, _fixture("m1_claude_stream_success.jsonl"))
    ack = host.execute_job(_job())
    assert ack["status"] == "accepted"
    assert [e["kind"] for e in client.events][-1] == "completed"
    assert len(client.uploaded) == 1
    kind, title, data = client.uploaded[0]
    assert kind == "report" and title.endswith(".md")
    assert "蓝鲸" in data.decode("utf-8")
    assert client.events[-1]["artifacts"][0]["sha256"]


def test_readonly_only_worker_refuses_a_non_readonly_job_without_starting_it(tmp_path: Path):
    client = _RecordingClient()
    host = _host(tmp_path, client, [], readonly_only=True)
    ack = host.execute_job(_job(access="worktree"))
    assert ack["status"] == "accepted"
    assert [e["kind"] for e in client.events] == ["terminal_failure"]
    assert client.events[0]["detail"]["risks"] == ["worker_readonly_only"]
    assert "access=worktree" in client.events[0]["summary"]
    assert client.uploaded == []

    allowed = _RecordingClient()
    _host(tmp_path, allowed, _fixture("m1_claude_stream_success.jsonl"), readonly_only=True).execute_job(_job())
    assert [e["kind"] for e in allowed.events][-1] == "completed"


def test_default_worker_config_offers_only_the_real_executor():
    cfg = WorkerConfig.from_env_and_toml(None)
    host = WorkerHost(cfg)
    assert list(host.executors) == ["claude-code"]
    assert host.executor_inventory()[0]["attachment_input"] is True
    assert cfg.readonly_only is False  # opt-in: this card's Worker turns it on in its TOML


def test_enroll_writes_a_private_credential_file_and_never_prints_the_secret(tmp_path: Path, capsys):
    from pivot_worker import cli

    class _FakeClient:
        def __init__(self, server: str) -> None:
            self.server = server

        def enroll(self, join_code: str, name: str, labels: dict[str, Any], capacity: int) -> tuple[str, str]:
            assert join_code == "jc_test" and name == "w1" and capacity == 2
            return "wrk_1", "s3cr3t-value"

    original = cli.WorkerHttpClient
    cli.WorkerHttpClient = _FakeClient  # type: ignore[assignment]
    try:
        rc = cli.main(["enroll", "--server", "http://127.0.0.1:1", "--join-code", "jc_test", "--name", "w1", "--state-dir", str(tmp_path / "st")])
    finally:
        cli.WorkerHttpClient = original  # type: ignore[assignment]
    assert rc == 0
    printed = capsys.readouterr().out
    assert "s3cr3t-value" not in printed and "wrk_1" in printed
    path = tmp_path / "st" / "enrollment.json"
    assert path.stat().st_mode & 0o077 == 0
    assert json.loads(path.read_text(encoding="utf-8"))["secret"] == "s3cr3t-value"
