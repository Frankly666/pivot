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


def test_non_readonly_job_gets_bypass_permissions():
    """Step-0 rework: a non-readonly `claude -p` needs write permission; nobody answers prompts in -p mode.

    Evidence 2026-12-09 (VERIFY 11-fail-cause-chain): Write / mkdir / `printf >` redirection
    were denied 16 times because the session ran with permissionMode=default.
    """
    ex = ClaudeCodeExecutor()
    for access in ("worktree", "external"):
        cmd = ex.build_cmd({"goal": "g", "model": "sonnet", "access": access}, Path("/tmp"))
        assert "--permission-mode" in cmd, (access, cmd)
        assert _flag(cmd, "--permission-mode") == "bypassPermissions"
        # The full tool set stays; no read-only boundary is applied.
        assert "--tools" not in cmd and "--permission-prompts" not in cmd
    # An access value outside the writable tiers gets neither boundary nor bypass.
    odd = ex.build_cmd({"goal": "g", "model": "sonnet", "access": "bogus"}, Path("/tmp"))
    assert "--permission-mode" not in odd and "--tools" not in odd


def test_readonly_job_never_gets_bypass_permissions():
    """The readonly boundary is untouched by the rework: allow-list, no prompts, no bypass."""
    from pivot_worker.executors import write_permission_args

    ex = ClaudeCodeExecutor()
    cmd = ex.build_cmd({"goal": "g", "model": "sonnet", "access": "readonly"}, Path("/tmp"))
    assert _flag(cmd, "--tools") == ",".join(READONLY_TOOLS)
    assert _flag(cmd, "--allowedTools") == ",".join(READONLY_TOOLS)
    assert _flag(cmd, "--disallowedTools") == ",".join(WRITE_TOOLS)
    assert _flag(cmd, "--permission-prompts") == "none"
    assert "--permission-mode" not in cmd, cmd
    # The helper itself refuses readonly / unknown tiers.
    assert write_permission_args("readonly") == []
    assert write_permission_args("") == []
    assert write_permission_args("worktree") == ["--permission-mode", "bypassPermissions"]
    assert write_permission_args("external") == ["--permission-mode", "bypassPermissions"]


# ---------------------------------------------------------------- ② ④ parsing the real stream
def test_recorded_success_stream_parses_to_progress_then_completed_with_usage():
    ex = ClaudeCodeExecutor()
    out = list(ex.parse(iter(_fixture("m1_claude_stream_success.jsonl"))))
    kinds = [p.kind for p in out]
    assert kinds[0] == "progress" and kinds[-1] == "completed", kinds
    progress = [p for p in out if p.summary]
    assert progress[0].summary == "读取 notes.txt"  # plain language, not `调用工具 Read: {...}`
    assert len(out) == 4  # init session id, tool call, final answer text, receipt
    assert out[0].session_id == "fef7186a-7647-48ee-ac38-c7a80023ccd4"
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
    assert any(p.summary == "写入 pwned.txt" for p in out)
    assert any(p.summary == "运行命令" for p in out)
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


# ---------------------------------------------------------------- stderr noise, watchdog cadence, rework note
def test_cli_stderr_diagnostics_are_not_reported_as_progress():
    ex = ClaudeCodeExecutor()
    lines = [
        '[claude-code:unrecognized_model] {"model":"workbuddy/kimi-k3.1-pro","query_source":"sdk"}',
        "Warning: no stdin data received in 3s, proceeding without it.",
        '{"type":"result","is_error":false,"result":"已核查 2 个文件，结论：无异常"}',
    ]
    out = list(ex.parse(iter(lines)))
    assert [p.kind for p in out] == ["completed"]
    # a real non-JSON line from a different executor still counts as progress
    assert [p.kind for p in ex.parse(iter(["something happened"]))] == ["progress"]


def test_report_artifact_title_comes_from_the_goal_not_the_report(tmp_path: Path):
    client = _RecordingClient()
    host = _host(tmp_path, client, _fixture("m1_claude_stream_success.jsonl"))
    host.execute_job(_job(goal="汇总蓝鲸项目进展与待办"))
    _kind, title, data = client.uploaded[0]
    assert title == "汇总蓝鲸项目进展与待办.md"
    assert "蓝鲸" in data.decode("utf-8")


def test_worker_toml_controls_heartbeat_and_watchdog_cadence(tmp_path: Path):
    toml = tmp_path / "pivot2.toml"
    toml.write_text(
        'server_url = "http://127.0.0.1:1"\nname = "w"\nreadonly_only = true\n'
        'heartbeat_interval_s = 0.05\nsilence_timeout_s = 0.2\nreadonly_model = "workbuddy/minimax-m4"\n',
        encoding="utf-8",
    )
    cfg = WorkerConfig.from_env_and_toml(toml)
    assert cfg.readonly_only is True and cfg.heartbeat_interval_s == 0.05 and cfg.silence_timeout_s == 0.2
    host = WorkerHost(cfg)
    assert host.heartbeat_interval_s == 0.05 and host.silence_timeout_s == 0.2
    assert host.executors["claude-code"].resolve_model("sonnet") == "workbuddy/minimax-m4"


def test_continuation_carries_the_new_instruction_as_rework_note(database: str, tmp_path: Path):
    """The real rework path: a user message referencing a finished readonly task -> router continue_task -> new Job."""
    from dataclasses import replace

    from fastapi.testclient import TestClient
    from sqlalchemy import desc, select

    from pivot_app import AppSettings, create_app
    from pivot_app.decision import Dispatch
    from pivot_app.turns import make_plan
    from pivot_ledger import Ledger, TaskSpec, WorkerEventKind
    from pivot_ledger import schema as S
    from tests.test_kernel_hardening import _ev, _ledger_worker

    root = Path(__file__).resolve().parents[1]
    settings = replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=True)
    ledger = Ledger(database)
    try:
        wid = _ledger_worker(ledger)
        first = ledger.create_task("m1_first", TaskSpec(title="汇总进展", goal="读取素材并汇总进展", plugin="research", access="readonly"))
        claim = ledger.claim_job(wid, 1)
        assert claim.job_id is not None
        assert ledger.ingest_event(wid, _ev(claim, WorkerEventKind.COMPLETED, "e_m1_done", summary="已读取素材并汇总进展，结论：进展 3 项")).status == "accepted"
        with TestClient(create_app(settings)) as cli:
            accepted = ledger.accept_message("user:primary", "m1_rework", "补充列出待办事项", channel="web", task_ref=first.id)
            claimed = ledger.claim_turn(accepted.turn_id or "", "m1-owner")
            assert claimed is not None
            decision = Dispatch(plugin="research", goal="补充列出待办事项", title="汇总进展", continue_task=first.id)
            plan = make_plan(accepted.turn_id or "", "m1-owner", claimed.attempt, decision, cli.app.state.plugins, target=first.id, ledger=ledger, message=claimed.message)
            publication = ledger.commit_turn(plan)
        view = publication.tasks[0]
        assert view["id"] == first.id and view["iteration"] == 2 and view["state"] == "queued"
        with ledger.readonly() as db:
            jobs = list(db.scalars(select(S.Job).where(S.Job.task_id == first.id).order_by(desc(S.Job.created_at))).all())
        env = dict(jobs[0].envelope or {})
        assert env["goal"] == "读取素材并汇总进展"
        assert env["rework_note"] == "补充列出待办事项"
        assert env["iteration"] == 2 and jobs[0].state == "pending"
        assert [j.state for j in jobs] == ["pending", "done"]
    finally:
        ledger.dispose()
