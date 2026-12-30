"""Universal stdlib-only Agent Client Protocol (ACP) JSON-RPC 2.0 executor."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from pivot_worker.skill_context import compose_goal_context

from pivot_worker.executors import (
    ExecutorCapabilities,
    ExecutorMeta,
    ParsedOutput,
    _as_object,
    _progress,
    _reasoning_output,
    _terminal,
    _terminate_proc,
    tool_progress,
)

_SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
_DEFAULT_VER_RE = r"(\d{1,6}\.\d{1,6}\.\d{1,6}(?:[-+][A-Za-z0-9.]+)?)"


@dataclass(frozen=True)
class AcpAgentSpec:
    name: str
    label: str
    binary: str
    acp_args: tuple[str, ...]
    version_args: tuple[str, ...] = ("--version",)
    version_pattern: str = _DEFAULT_VER_RE
    gateway_env: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "binary": self.binary,
            "acp_args": list(self.acp_args),
            "version_args": list(self.version_args),
            "version_pattern": self.version_pattern,
            "gateway_env": list(self.gateway_env),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AcpAgentSpec:
        name = str(data.get("name") or "").strip()
        binary = str(data.get("binary") or "").strip()
        raw_args = data.get("acp_args")
        if not _SAFE_ID.fullmatch(name) or not binary or not isinstance(raw_args, list):
            raise ValueError(f"invalid ACP agent spec: {name!r}")
        acp_args = tuple(str(x) for x in raw_args if isinstance(x, str))
        ver_raw = data.get("version_args", ["--version"])
        ver_args = tuple(str(x) for x in ver_raw if isinstance(x, str)) or ("--version",)
        gw_raw = data.get("gateway_env", [])
        gw_env = tuple(str(x) for x in gw_raw if isinstance(x, str)) if isinstance(gw_raw, list) else ()
        return cls(
            name=name,
            label=str(data.get("label") or name),
            binary=binary,
            acp_args=acp_args,
            version_args=ver_args,
            version_pattern=str(data.get("version_pattern") or _DEFAULT_VER_RE),
            gateway_env=gw_env,
        )


BUILTIN_ACP_SPECS: dict[str, AcpAgentSpec] = {
    "gemini": AcpAgentSpec(
        name="gemini",
        label="Gemini CLI",
        binary="gemini",
        acp_args=("--experimental-acp",),
        gateway_env=("GEMINI_API_BASE", "GEMINI_API_KEY"),
    ),
    "opencode": AcpAgentSpec(
        name="opencode",
        label="OpenCode",
        binary="opencode",
        acp_args=("acp",),
        gateway_env=("OPENAI_BASE_URL", "OPENAI_API_KEY"),
    ),
    "goose": AcpAgentSpec(
        name="goose",
        label="Goose",
        binary="goose",
        acp_args=("acp",),
        gateway_env=("OPENAI_HOST", "OPENAI_API_KEY"),
    ),
}


def load_acp_manifests(dirs: list[Path] | None) -> dict[str, AcpAgentSpec]:
    loaded: dict[str, AcpAgentSpec] = {}
    for base in dirs or []:
        agents_dir = base / "agents"
        if not agents_dir.is_dir() or agents_dir.is_symlink():
            continue
        for path in sorted(agents_dir.glob("*.json")):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
                spec = AcpAgentSpec.from_dict(raw)
                loaded[spec.name] = spec
            except (OSError, ValueError, TypeError):
                continue
    return loaded


def _probe_acp(spec: AcpAgentSpec, explicit_binary: str = "") -> str:
    from pivot_worker.cli_adapters import find_worker_cli
    binary = explicit_binary or find_worker_cli(spec.binary)
    if not binary:
        return "unavailable"
    try:
        proc = subprocess.run(
            [binary, *spec.version_args],
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        if proc.returncode == 0:
            text = (proc.stdout or proc.stderr or "").strip()
            match = re.search(spec.version_pattern, text)
            return match.group(1) if match else (text.splitlines()[0][:32] if text else "available")
    except (OSError, subprocess.TimeoutExpired, UnicodeError, re.error):
        return "unavailable"
    return "unavailable"


def _goal_text(job: dict[str, Any]) -> str:
    goal = str(job.get("goal") or "")
    if str(job.get("access") or "readonly") == "readonly":
        goal += "\n\n只读交付方式：最终回答全文由 Worker 自动登记为报告，无需写文件。已有充分材料时直接给出结果和依据。"
    return goal


class AcpExecutor:
    def __init__(self, spec: AcpAgentSpec, *, binary: str = "") -> None:
        self.spec = spec
        self.name = spec.name
        self._binary = binary

    def gateway_env_for(self, url: str, token: str) -> dict[str, str]:
        if len(self.spec.gateway_env) < 2:
            return {}
        base_key, token_key = self.spec.gateway_env[0], self.spec.gateway_env[1]
        base = url.rstrip("/")
        if base_key.endswith("_URL"):
            base = f"{base}/v1"
        return {base_key: base, token_key: token}

    def probe(self) -> ExecutorMeta:
        return ExecutorMeta(
            name=self.name,
            version=_probe_acp(self.spec, self._binary),
            capabilities=ExecutorCapabilities(
                stream=True,
                resume=True,
                inject=False,
                interrupt=True,
                attachments=False,
            ),
        )

    def build_cmd(
        self,
        job: dict[str, Any],
        workspace: Path,
        *,
        config_dir: Path | None = None,
        plugin_dir: Path | None = None,
    ) -> list[str]:
        spec_data = self.spec.to_dict()
        if self._binary:
            spec_data["binary"] = self._binary
        cmd = [
            sys.executable,
            "-m",
            "pivot_worker.acp_executor",
            "--spec",
            json.dumps(spec_data, ensure_ascii=False),
            "--workspace",
            str(workspace),
            "--access",
            str(job.get("access") or "readonly"),
        ]
        goal = _goal_text(job) + compose_goal_context(job, config_dir)
        if config_dir is not None:
            config_dir.mkdir(parents=True, exist_ok=True)
            goal_file = config_dir / "acp_goal.txt"
            goal_file.write_text(goal, encoding="utf-8")
            cmd.extend(["--goal-file", str(goal_file)])
        else:
            cmd.extend(["--goal", goal])
        return cmd

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
        last_text = ""
        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            obj = _as_object(line)
            if obj is None:
                yield _progress(line)
                continue
            etype = obj.get("type")
            if etype == "session" and obj.get("session_id"):
                yield ParsedOutput("progress", "", {"headline": "", "points": [], "risks": []}, session_id=str(obj["session_id"])[:128])
            elif etype == "reasoning" and obj.get("text"):
                out = _reasoning_output({"thinking": str(obj["text"])})
                if out is not None:
                    yield out
            elif etype == "tool":
                yield tool_progress(str(obj.get("name") or "Tool"), obj.get("input"))
            elif etype == "progress" and str(obj.get("text") or "").strip():
                last_text = str(obj["text"])
                yield _progress(last_text)
            elif etype == "completed":
                report = str(obj.get("text") or last_text)
                yield _terminal("completed", report or "已完成", report=report)
                return
            elif etype == "error":
                yield _terminal("terminal_failure", str(obj.get("message") or "acp_failed"))
                return

    def cancel(self, proc: subprocess.Popen[str]) -> None:
        _terminate_proc(proc)


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _pick_permission_option(options: list[dict[str, Any]], access: str, tool_kind: str) -> str | None:
    readonly = access == "readonly"
    is_read_tool = tool_kind.lower() in {"read", "search", "fetch", "think", "list", "grep", "glob"}
    want_allow = (not readonly) or is_read_tool
    preferred = ("allow_once", "allow_always") if want_allow else ("reject_once", "reject_always")
    for kind in preferred:
        for opt in options:
            if opt.get("kind") == kind and opt.get("optionId"):
                return str(opt["optionId"])
    if options and options[0].get("optionId") and want_allow:
        return str(options[0]["optionId"])
    return None


def _handle_update(update: dict[str, Any], chunks: list[str]) -> None:
    kind = str(update.get("sessionUpdate") or update.get("type") or "")
    content = update.get("content") if isinstance(update.get("content"), dict) else {}
    text = str(content.get("text") or update.get("text") or "")
    if kind == "agent_thought_chunk" and text:
        _emit({"type": "reasoning", "text": text})
    elif kind == "agent_message_chunk" and text:
        chunks.append(text)
        _emit({"type": "progress", "text": "".join(chunks)})
    elif kind in {"tool_call", "tool_call_update"}:
        name = str(update.get("title") or update.get("name") or update.get("kind") or "Tool")
        inp = update.get("rawInput") or update.get("input") or {}
        _emit({"type": "tool", "name": name, "input": inp if isinstance(inp, dict) else {"value": str(inp)}})


def _parse_driver_args(argv: list[str] | None) -> tuple[AcpAgentSpec, str, str, str]:
    parser = argparse.ArgumentParser(prog="pivot-acp-driver")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--access", default="readonly")
    parser.add_argument("--goal", default="")
    parser.add_argument("--goal-file", type=Path, default=None)
    args = parser.parse_args(argv)
    spec = AcpAgentSpec.from_dict(json.loads(args.spec))
    goal = args.goal_file.read_text(encoding="utf-8") if args.goal_file else args.goal
    return spec, goal, args.workspace, args.access


def _pump_acp_session(proc: subprocess.Popen[str], workspace: str, access: str, goal: str) -> int:
    assert proc.stdin is not None and proc.stdout is not None
    state: dict[str, Any] = {"session_id": "", "next_id": 0}
    chunks: list[str] = []

    def send_raw(obj: dict[str, Any]) -> None:
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def send_req(method: str, params: dict[str, Any]) -> int:
        state["next_id"] += 1
        send_raw({"jsonrpc": "2.0", "id": state["next_id"], "method": method, "params": params})
        return state["next_id"]

    def on_term(_sig: int, _frame: Any) -> None:
        if state["session_id"]:
            try:
                send_raw({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": state["session_id"]}})
            except OSError:
                pass
        _terminate_proc(proc)
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, on_term)
    init_id = send_req("initialize", {"protocolVersion": 1, "clientInfo": {"name": "pivot-worker", "version": "1.0"}})
    new_id = prompt_id = None
    for line in proc.stdout:
        msg = _as_object(line.strip())
        if msg is None:
            continue
        method = msg.get("method")
        if method == "session/update" and isinstance(msg.get("params"), dict):
            update = msg["params"].get("update")
            if isinstance(update, dict):
                _handle_update(update, chunks)
        elif method == "session/request_permission" and "id" in msg and isinstance(msg.get("params"), dict):
            params = msg["params"]
            opts = params.get("options") if isinstance(params.get("options"), list) else []
            tc = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
            choice = _pick_permission_option(opts, access, str(tc.get("kind") or tc.get("title") or ""))
            outcome = {"outcome": "selected", "optionId": choice} if choice else {"outcome": "cancelled"}
            send_raw({"jsonrpc": "2.0", "id": msg["id"], "result": {"outcome": outcome}})
        elif "id" in msg:
            if "error" in msg and isinstance(msg["error"], dict):
                _emit({"type": "error", "message": str(msg["error"].get("message") or "acp_rpc_error")})
                return 1
            result = msg.get("result") if isinstance(msg.get("result"), dict) else {}
            if msg["id"] == init_id:
                new_id = send_req("session/new", {"cwd": workspace, "mcpServers": []})
            elif msg["id"] == new_id:
                state["session_id"] = str(result.get("sessionId") or "")
                if state["session_id"]:
                    _emit({"type": "session", "session_id": state["session_id"]})
                prompt_id = send_req("session/prompt", {"sessionId": state["session_id"], "prompt": [{"type": "text", "text": goal}]})
            elif msg["id"] == prompt_id:
                _emit({"type": "completed", "text": "".join(chunks)})
                return 0
    _emit({"type": "error", "message": "ACP 进程提前退出"})
    return 1


def run_acp_driver(argv: list[str] | None = None) -> int:
    from pivot_worker.cli_adapters import find_worker_cli
    spec, goal, workspace, access = _parse_driver_args(argv)
    binary = find_worker_cli(spec.binary) if not os.path.isabs(spec.binary) else spec.binary
    if not binary:
        _emit({"type": "error", "message": f"未找到 ACP 可执行文件：{spec.binary}"})
        return 1
    proc = subprocess.Popen(
        [binary, *spec.acp_args], cwd=workspace,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, bufsize=1, start_new_session=True,
    )
    try:
        return _pump_acp_session(proc, workspace, access, goal)
    except Exception as exc:  # noqa: BLE001
        _emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        return 1
    finally:
        _terminate_proc(proc)


if __name__ == "__main__":
    raise SystemExit(run_acp_driver())
