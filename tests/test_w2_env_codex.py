"""W-2 · ADR-0005 §5/§6: the child's environment whitelist and the Codex adapter.

Offline: no model, no network. The Codex tests drive a fake binary that speaks the documented JSONL shape;
they are NOT evidence that the real `codex` behaves this way (see docs/w2-verification.md).
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from pivot_worker import FakeExecutor, WorkerConfig, WorkerHost
from pivot_worker.codex import READONLY_SANDBOX, WORKTREE_SANDBOX, CodexExecutor, codex_home_config, sandbox_for
from pivot_worker.config import GATEWAY_TOKEN_PLACEHOLDER, resolve_job_profile
from pivot_worker.env import EXPLICIT_NAMES, build_child_env, inherited_names, stripped_names
from pivot_worker.executors import ClaudeCodeExecutor
from tests.test_w2_profile import _Client, _job

OPERATOR = {
    "PATH": "/usr/bin:/bin", "HOME": "/home/op", "LANG": "en_US.UTF-8", "LC_ALL": "C", "TZ": "Asia/Shanghai",
    "TMPDIR": "/tmp", "XDG_CACHE_HOME": "/home/op/.cache", "HTTPS_PROXY": "http://proxy:3128", "NO_PROXY": "example.com",
    "NODE_EXTRA_CA_CERTS": "/etc/ca.pem", "SSL_CERT_FILE": "/etc/ca.pem", "LD_LIBRARY_PATH": "/opt/lib",
    "ANTHROPIC_AUTH_TOKEN": "operator-token", "ANTHROPIC_API_KEY": "operator-key", "ANTHROPIC_BASE_URL": "https://operator.example",
    "ANTHROPIC_MODEL": "operator-model", "ANTHROPIC_DEFAULT_SONNET_MODEL": "operator-sonnet", "ANTHROPIC_CUSTOM_HEADERS": "x: y",
    "CLAUDE_CODE_MESSAGING_TOKEN": "ide-token", "CLAUDE_CODE_MESSAGING_SOCKET": "/tmp/ide.sock", "CLAUDE_CODE_SESSION_ID": "sess",
    "CLAUDE_CODE_ENTRYPOINT": "ide", "CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "999999",
    "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "1000000", "CLAUDE_CODE_EFFORT_LEVEL": "max", "CLAUDE_CODE_SUBAGENT_MODEL": "x",
    "CLAUDE_EFFORT": "max", "CLAUDE_PID": "123", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50", "CLAUDECODE": "1",
    "ENABLE_TOOL_SEARCH": "true", "CODEX_API_KEY": "operator-codex", "CODEX_HOME": "/home/op/.codex", "OPENAI_API_KEY": "operator-openai",
    "SSH_AUTH_SOCK": "/tmp/ssh.sock", "GIT_ASKPASS": "/usr/bin/askpass", "GH_TOKEN": "gh", "GITHUB_TOKEN": "gh", "GLAB_TOKEN": "gl",
    "AWS_SECRET_ACCESS_KEY": "aws", "KUBECONFIG": "/home/op/.kube/config", "PIVOT_ADMIN_TOKEN": "admin", "PIVOT_WORKER_SECRET": "worker",
    "MAGPIE_WEB_KEY": "web", "PGPASSWORD": "pg", "DATABASE_URL": "postgres://x", "TERM": "xterm", "SHELL": "/bin/zsh",
}
STRIPPED = (
    "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_CUSTOM_HEADERS", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_MAX_OUTPUT_TOKENS", "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
    "CLAUDE_CODE_EFFORT_LEVEL", "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_EFFORT", "CLAUDE_PID", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
    "CLAUDECODE", "ENABLE_TOOL_SEARCH", "CODEX_API_KEY", "CODEX_HOME", "OPENAI_API_KEY", "SSH_AUTH_SOCK", "GIT_ASKPASS",
    "GH_TOKEN", "GITHUB_TOKEN", "GLAB_TOKEN", "AWS_SECRET_ACCESS_KEY", "KUBECONFIG", "PIVOT_ADMIN_TOKEN", "PIVOT_WORKER_SECRET",
    "MAGPIE_WEB_KEY", "PGPASSWORD", "DATABASE_URL", "TERM", "SHELL",
)
KEPT = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR", "XDG_CACHE_HOME", "HTTPS_PROXY", "NO_PROXY", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "LD_LIBRARY_PATH")


@contextmanager
def _operator_env(**extra: str) -> Iterator[None]:
    """Put `extra` into this process's environment, then restore the environment exactly as it was."""
    saved = dict(os.environ)
    os.environ.update(extra)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def _flag(cmd: list[str], flag: str) -> Any:
    return cmd[cmd.index(flag) + 1]


# ------------------------------------------------------------------ §5 · the whitelist
def test_only_the_whitelisted_operator_variables_survive():
    env = build_child_env(OPERATOR, gateway_url="http://127.0.0.1:3425", gateway_token="", model="workbuddy/m", config_dir="/cfg")
    kept = sorted(k for k in OPERATOR if k in env and k not in EXPLICIT_NAMES)
    assert inherited_names(OPERATOR) == kept == sorted(KEPT)
    assert stripped_names(OPERATOR) == sorted(set(OPERATOR) - set(KEPT))
    # A stripped name may reappear only because the Worker sets it itself - and then never with the operator's value.
    inherited_by_mistake = [name for name in STRIPPED if name in env and (name not in EXPLICIT_NAMES or env[name] == OPERATOR[name])]
    assert inherited_by_mistake == [], inherited_by_mistake
    for name in KEPT:
        if name != "NO_PROXY":  # the one kept variable the Worker rewrites on purpose (see the proxy test)
            assert env[name] == OPERATOR[name], name


def test_the_model_line_is_set_explicitly_from_the_machine_gateway_and_the_profile():
    env = build_child_env(OPERATOR, gateway_url="http://127.0.0.1:3425", gateway_token="machine-token", model="workbuddy/kimi-k3.1-pro", config_dir="/cfg")
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:3425"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "machine-token"
    assert env["CLAUDE_CONFIG_DIR"] == "/cfg"
    for tier in ("HAIKU", "SONNET", "OPUS", "FABLE"):
        assert env[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] == "workbuddy/kimi-k3.1-pro"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1" and env["CLAUDE_CODE_MCP_ALLOWLIST_ENV"] == "1"
    assert "CLAUDE_CODE_ALWAYS_ENABLE_EFFORT" not in env
    assert set(env) - set(OPERATOR) <= set(EXPLICIT_NAMES)


def test_a_gateway_without_a_token_gets_a_fixed_non_secret_placeholder():
    env = build_child_env({}, gateway_url="http://127.0.0.1:3425", gateway_token="", model="m", config_dir="/cfg")
    assert env["ANTHROPIC_AUTH_TOKEN"] == GATEWAY_TOKEN_PLACEHOLDER


def test_effort_and_codex_home_are_only_set_when_asked_for():
    env = build_child_env({}, gateway_url="http://127.0.0.1:3425", gateway_token="t", model="m", config_dir="/cfg", effort="low", codex_home="/codex/job")
    assert env["CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"] == "1" and env["CODEX_HOME"] == "/codex/job" and env["CODEX_API_KEY"] == "t"


def test_loopback_is_kept_out_of_the_proxy():
    env = build_child_env(OPERATOR, gateway_url="http://127.0.0.1:3425", gateway_token="", model="m", config_dir="/cfg")
    assert env["NO_PROXY"] == "example.com,127.0.0.1,localhost"


def test_the_host_spawns_children_with_the_whitelist_and_the_explicit_model_line(tmp_path: Path):
    """What `host._spawn` really passes, observed inside the child: no operator model environment at all.

    The operator environment is this process's own (a real developer shell) plus the names a machine may
    plausibly export, so the assertions are about what a real child sees: no operator value of any ANTHROPIC_*
    name, no CLAUDECODE, no CLAUDE_CODE_* except the ones the Worker sets itself, and no PIVOT_* / MAGPIE_* /
    PG* / DATABASE_URL control-plane or database credential.
    """
    out = tmp_path / "env.json"
    script = f"import json,os\nopen({str(out)!r},'w').write(json.dumps(dict(os.environ)))\nprint('{{\"kind\":\"completed\",\"summary\":\"ok\"}}', flush=True)\n"
    host = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}, state_dir=tmp_path / "state", gateway_url="http://127.0.0.1:3425"),
                      client=_Client(), executors={"probe": FakeExecutor("probe", mode="script", script=script)})
    families = ("ANTHROPIC_", "CLAUDE", "PIVOT_", "MAGPIE_", "PG", "DATABASE_URL", "ENABLE_TOOL_SEARCH", "CODEX_", "OPENAI_")
    operator = {k: v for k, v in os.environ.items() if k.startswith(families)}
    operator.update({k: v for k, v in OPERATOR.items() if k.startswith(families)})
    operator.update(PIVOT_ADMIN_TOKEN="admin", PIVOT_DATABASE_URL="postgres://x", PIVOT_WORKER_SECRET="worker", PIVOT_MAGPIE_TOKEN="magpie",
                    PIVOT_MAGPIE_URL="http://127.0.0.1:3425", MAGPIE_WEB_KEY="web", PGPASSWORD="pg", PGHOST="127.0.0.1", DATABASE_URL="postgres://x")
    with _operator_env(**operator, PATH=f"{tmp_path / 'state' / 'guard_bin'}:{OPERATOR['PATH']}", HOME=OPERATOR["HOME"], NO_PROXY=OPERATOR["NO_PROXY"]):
        assert host.execute_job(_job(model="workbuddy/kimi-k3.1-pro", fallback_model="workbuddy/minimax-m4"))["status"] == "accepted"
    got = json.loads(out.read_text(encoding="utf-8"))
    explicit = set(EXPLICIT_NAMES)
    host_added = {"PIVOT_ALLOW_EXTERNAL_WRITE"}  # written by the git boundary after the whitelist, value "0"/"1"
    # must not have: the control-plane / database / Magpie families, the nested-session marker, the IDE bridge
    assert [n for n in got if n.startswith(("PIVOT_", "MAGPIE_", "PG")) and n not in host_added] == []
    assert "DATABASE_URL" not in got and "CLAUDECODE" not in got and "ENABLE_TOOL_SEARCH" not in got
    assert "CLAUDE_CODE_MESSAGING_TOKEN" not in got and "CLAUDE_CODE_SESSION_ID" not in got and "CODEX_HOME" not in got
    for name in operator:
        if name not in explicit and name not in host_added:
            assert name not in got, name
    # ...and no operator *credential* survives under any name. A value is a credential when it is not one of the
    # Worker's own fixed strings and not this machine's gateway URL, which an operator may legitimately export too.
    worker_values = {got[name] for name in explicit if name in got} | {"0", "1", "false", "true", got["ANTHROPIC_BASE_URL"]}
    secrets = [v for k, v in operator.items() if k.startswith(("ANTHROPIC_", "CLAUDE", "MAGPIE_", "PIVOT_", "PG", "DATABASE_URL"))]
    assert [v for v in secrets if v not in worker_values and v in got.values()] == []
    assert operator["ANTHROPIC_AUTH_TOKEN"] not in got.values() and operator["ANTHROPIC_API_KEY"] not in got.values()
    assert "workbuddy/kimi-k3.1-pro" not in operator.values()  # the operator never supplied the Job's model
    # must have: the machine's own gateway line and this Job's own config directory
    assert got["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:3425" and got["ANTHROPIC_AUTH_TOKEN"] == GATEWAY_TOKEN_PLACEHOLDER
    assert got["CLAUDE_CONFIG_DIR"].endswith("configs/job_w2")
    assert got["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "workbuddy/kimi-k3.1-pro" and got["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "workbuddy/kimi-k3.1-pro"
    assert got["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1" and got["CLAUDE_CODE_MCP_ALLOWLIST_ENV"] == "1"
    assert got["PIVOT_ALLOW_EXTERNAL_WRITE"] == "0" and got["NO_PROXY"].endswith("127.0.0.1,localhost")
    assert got["PATH"].split(":")[0] == str(tmp_path / "state" / "guard_bin")
    assert got["HOME"] == OPERATOR["HOME"] and got["LANG"] == os.environ.get("LANG", "")


def test_the_host_sets_effort_and_keeps_the_gateway_token_out_of_the_operator_env(tmp_path: Path):
    out = tmp_path / "env.json"
    token_file = tmp_path / "gateway-token"
    token_file.write_text("machine-gateway-token\n", encoding="utf-8")
    script = f"import json,os\nopen({str(out)!r},'w').write(json.dumps(dict(os.environ)))\nprint('{{\"kind\":\"completed\",\"summary\":\"ok\"}}', flush=True)\n"
    cfg = WorkerConfig("http://x", "w", "s", "n", {}, state_dir=tmp_path / "state", gateway_token_file=str(token_file))
    host = WorkerHost(cfg, client=_Client(), executors={"probe": FakeExecutor("probe", mode="script", script=script)})
    with _operator_env(ANTHROPIC_AUTH_TOKEN="operator-token"):
        assert host.execute_job(_job(profile={"model": "workbuddy/profile-model", "effort": "low"}))["status"] == "accepted"
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["ANTHROPIC_AUTH_TOKEN"] == "machine-gateway-token" and got["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "workbuddy/profile-model"
    assert got["CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"] == "1" and "CLAUDE_CODE_EFFORT_LEVEL" not in got


def test_an_effort_the_cli_does_not_accept_is_not_passed_and_is_reported_on_the_wall(tmp_path: Path):
    """Decision 7: only low|medium|high|xhigh|max reach `--effort`; anything else runs without it and says so."""
    for value in ("ultra", "LOW", "  ", "none", "xhigh"):
        prof = resolve_job_profile(WorkerConfig("http://x", "w", "s", "n", {}), _job(profile={"effort": value}))
        assert (prof.effort, prof.effort_rejected) == (value if value == "xhigh" else "", "" if value in ("xhigh", "  ") else value)
    cmd = ClaudeCodeExecutor().build_cmd(_job(executor="claude-code", effort="ultra"), Path("/tmp"))
    assert "--effort" not in cmd and _flag(cmd, "--model")  # the CLI would reject `ultra` and take the whole Job down with it
    client = _Client()
    host = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}, state_dir=tmp_path / "state"), client=client, executors={"probe": FakeExecutor("probe")})
    assert host.execute_job(_job(profile={"effort": "ultra"}))["status"] == "accepted"
    notice = [e for e in client.events if e["kind"] == "progress" and e["detail"]["risks"] == ["effort_not_accepted"]]
    assert len(notice) == 1 and "ultra" in notice[0]["summary"]
    assert [e["kind"] for e in client.events][-1] == "completed"  # the Job still runs to the end


# ------------------------------------------------------------------ §6 · Codex
FAKE_CODEX = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("codex-cli 0.0.0-fake"); raise SystemExit(0)
out = args[args.index("-o") + 1] if "-o" in args else ""
dump = out + ".env.json" if out else ""
if dump:
    open(dump, "w").write(json.dumps({"codex_home": os.environ.get("CODEX_HOME", ""), "codex_key": os.environ.get("CODEX_API_KEY", ""),
                                      "openai": os.environ.get("OPENAI_API_KEY", ""), "anthropic": os.environ.get("ANTHROPIC_AUTH_TOKEN", ""),
                                      "cwd": os.getcwd()}))
emit = lambda o: print(json.dumps(o), flush=True)
emit({"type": "thread.started", "thread_id": "t1"}); emit({"type": "turn.started"})
emit({"type": "item.completed", "item": {"type": "command_execution", "command": "ls"}})
emit({"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "a"}, {"path": "b"}]}})
emit({"type": "item.completed", "item": {"type": "reasoning", "text": "thinking"}})
if os.environ.get("FAKE_CODEX_MODE") == "fail":
    emit({"type": "turn.failed", "error": {"message": "model rejected"}}); raise SystemExit(1)
emit({"type": "item.completed", "item": {"type": "assistant_message", "text": "final answer"}})
emit({"type": "turn.completed", "usage": {"input_tokens": 11, "output_tokens": 7, "cached_input_tokens": 3}})
if out:
    open(out, "w").write("final answer\n")
'''


def _fake_codex(tmp_path: Path) -> str:
    """A stand-in `codex` on PATH that speaks the documented `exec --json` shape; returns PATH with it prepended."""
    binary = tmp_path / "codex"
    binary.write_text(FAKE_CODEX, encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return f"{tmp_path}:{os.environ.get('PATH', '')}"


def test_readonly_jobs_pass_the_readonly_sandbox_explicitly(tmp_path: Path):
    ex = CodexExecutor(model_map={}, model="workbuddy/codex-model")
    cmd = ex.build_cmd({"goal": "g", "access": "readonly"}, tmp_path, config_dir=tmp_path / "cfg")
    assert cmd[1] == "exec" and _flag(cmd, "--sandbox") == READONLY_SANDBOX == "read-only"
    assert "--skip-git-repo-check" in cmd and _flag(cmd, "-m") == "workbuddy/codex-model"
    assert "--json" in cmd and _flag(cmd, "-o").endswith("last-message.txt") and cmd[-1] == "g"
    assert _flag(ex.build_cmd({"goal": "g", "access": "worktree"}, tmp_path), "--sandbox") == WORKTREE_SANDBOX


def test_external_access_never_reaches_a_codex_command():
    assert sandbox_for("external") is None
    try:
        CodexExecutor().build_cmd({"goal": "g", "access": "external"}, Path("/tmp"))
    except ValueError as exc:
        assert "external" in str(exc)
    else:  # pragma: no cover - the adapter must refuse
        raise AssertionError("external access must not produce a codex command")


def test_codex_home_config_names_the_machine_gateway_and_responses_wire():
    text = codex_home_config("http://127.0.0.1:3425")
    assert 'model_provider = "pivot"' in text and 'base_url = "http://127.0.0.1:3425/v1"' in text
    assert 'env_key = "CODEX_API_KEY"' in text and 'wire_api = "responses"' in text


def test_fake_binary_stream_parses_to_plain_progress_then_completed(tmp_path: Path):
    ex = CodexExecutor(model_map={}, model="workbuddy/codex-model")
    with _operator_env(PATH=_fake_codex(tmp_path), FAKE_CODEX_MODE="ok"):
        p = subprocess.run(ex.build_cmd({"goal": "g", "access": "readonly"}, tmp_path, config_dir=tmp_path / "cfg"), capture_output=True, text=True, timeout=20)
        version = ex.probe().version
    out = list(ex.parse(iter(p.stdout.splitlines())))
    assert [o.kind for o in out] == ["progress", "progress", "progress", "completed"], [o.summary for o in out]
    assert [o.summary for o in out[:3]] == ["运行命令", "修改 2 个文件", "final answer"]  # reasoning never reaches the wall
    assert out[-1].report == "final answer" and "in=11 out=7 cache_read=3" in out[-1].detail["points"][0]
    assert (tmp_path / "cfg" / "last-message.txt").read_text(encoding="utf-8").strip() == "final answer"
    assert version == "codex-cli 0.0.0-fake"


def test_fake_binary_failure_is_terminal_and_eof_is_never_completion(tmp_path: Path):
    ex = CodexExecutor()
    failed = list(ex.parse(iter(['{"type":"turn.failed","error":{"message":"model rejected"}}'])))
    assert [(o.kind, o.summary) for o in failed] == [("terminal_failure", "model rejected")]
    assert list(ex.parse(iter([]))) == []
    assert [o.kind for o in ex.parse(iter(['{"type":"item.completed","item":{"type":"command_execution"}}']))] == ["progress"]
    assert list(ex.parse(iter(['{"type":"turn.completed"}']))) == []
    with _operator_env(PATH=_fake_codex(tmp_path), FAKE_CODEX_MODE="fail"):
        p = subprocess.run(ex.build_cmd({"goal": "g", "access": "readonly"}, tmp_path), capture_output=True, text=True, timeout=20)
    kinds = [o.kind for o in ex.parse(iter(p.stdout.splitlines()))]
    assert kinds[-1] == "terminal_failure" and "completed" not in kinds and p.returncode == 1


def test_a_missing_codex_binary_is_reported_as_unavailable(tmp_path: Path):
    with _operator_env(PATH=str(tmp_path / "empty")):
        assert CodexExecutor().probe().version == "unavailable"


def test_codex_is_discoverable_but_not_offered_unless_enabled():
    from pivot_worker.executors import discover_executors

    assert isinstance(discover_executors()["codex"], CodexExecutor)
    default = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}), client=_Client())
    assert list(default.executors) == ["claude-code"]
    both = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}, enabled_executors=("claude-code", "codex")), client=_Client())
    assert sorted(both.executors) == ["claude-code", "codex"]


def test_a_codex_job_runs_through_the_host_with_its_own_codex_home(tmp_path: Path):
    """End to end through WorkerHost: CODEX_HOME is this Job's own; the operator's CODEX_* / OPENAI_* are gone."""
    seen = tmp_path / "last.txt.env.json"
    _fake_codex(tmp_path)
    host = WorkerHost(WorkerConfig("http://x", "w", "s", "n", {}, state_dir=tmp_path / "state", readonly_model="workbuddy/codex-model"),
                      client=_Client(), executors={"codex": CodexExecutor(model_map={}, model="workbuddy/codex-model")})
    home = tmp_path / "state" / "configs" / "codex" / "job_w2"
    # The child no longer inherits the operator's PATH, so the test's fake binary is put in front of it via the whitelist.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "codex").write_bytes((tmp_path / "codex").read_bytes())
    (bin_dir / "codex").chmod(0o755)
    operator = {"PATH": f"{bin_dir}:{OPERATOR['PATH']}", "CODEX_API_KEY": "operator-codex", "CODEX_HOME": "/home/op/.codex", "OPENAI_API_KEY": "operator-openai"}
    with _operator_env(**operator):
        ack = host.execute_job(_job(executor="codex", model=None, last_message_file=str(tmp_path / "last.txt")))
    assert ack["status"] == "accepted" and [e["kind"] for e in host.client.events][-1] == "completed"
    cfg_text = (home / "config.toml").read_text(encoding="utf-8")
    assert 'model_provider = "pivot"' in cfg_text and 'base_url = "http://127.0.0.1:3425/v1"' in cfg_text and "operator" not in cfg_text
    got = json.loads(seen.read_text(encoding="utf-8"))
    assert got["codex_home"] == str(home)  # a home of this Job's own, not the operator's
    assert got["codex_key"] == GATEWAY_TOKEN_PLACEHOLDER and got["openai"] == "" and got["anthropic"] == GATEWAY_TOKEN_PLACEHOLDER
