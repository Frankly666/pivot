"""Codex executor adapter (`codex exec --json`): a built-in tool class, disabled unless the TOML enables it.

Codex speaks JSONL (`thread.started` / `turn.started` / `item.*` / `turn.completed` / `turn.failed` / `error`),
not the Worker's own `{"kind": ...}` receipt, so the TOML executor cannot drive it (ADR-0005 §6). The
conclusion is whatever `codex exec -o <file>` wrote; the sandbox is always passed explicitly.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Iterator

from pivot_worker.executors import (
    ExecutorCapabilities,
    ExecutorMeta,
    ParsedOutput,
    _as_object,
    _progress,
    _terminal,
    goal_with_notes,
    resolve_model_id,
    terminate_proc,
)

# `exec` is documented as read-only by default, but an older branch documents `danger-full-access`;
# passing it explicitly is what makes the guarantee independent of the installed version.
READONLY_SANDBOX = "read-only"
WORKTREE_SANDBOX = "workspace-write"
_SANDBOX_BY_ACCESS = {"readonly": READONLY_SANDBOX, "worktree": WORKTREE_SANDBOX}


def codex_home_config(gateway_url: str) -> str:
    """`$CODEX_HOME/config.toml`: a provider key is only honoured at the user level, never in a project file."""
    base = gateway_url.rstrip("/")
    if not base.endswith("/v1"):
        base += "/v1"
    return (
        'model_provider = "pivot"\n\n'
        "[model_providers.pivot]\n"
        f'base_url = "{base}"\n'
        'env_key = "CODEX_API_KEY"\n'
        'wire_api = "responses"\n'
    )


def sandbox_for(access: str) -> str | None:
    """`external` has no sandbox: the Worker refuses those Jobs before a command is ever built."""
    return _SANDBOX_BY_ACCESS.get(str(access or "readonly"))


def _item_line(item: dict[str, Any]) -> str | None:
    kind = str(item.get("type") or item.get("item_type") or "")
    if kind == "command_execution":
        return "运行命令"
    if kind == "file_change":
        changes = item.get("changes")
        n = len(changes) if isinstance(changes, list) else 1
        return f"修改 {n} 个文件"
    if kind == "assistant_message":
        text = str(item.get("text") or "").strip()
        return text or None
    if kind in {"reasoning", "mcp_tool_call", "web_search"}:
        return None  # thinking and tool plumbing are not progress the user needs on the wall
    return None


def _usage_points(usage: Any) -> list[str] | None:
    if not isinstance(usage, dict):
        return None
    def n(key: str) -> int:
        value = usage.get(key)
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
    return [f"用量 in={n('input_tokens')} out={n('output_tokens')} cache_read={n('cached_input_tokens')}"]


class CodexExecutor:
    """Adapter for the Codex CLI in non-interactive `exec` mode."""

    name = "codex"

    def __init__(self, *, model_map: dict[str, str] | None = None, model: str = "", fallback_model: str = "") -> None:
        self._model_map = {k.lower(): v for k, v in (model_map or {}).items()}
        self._model, self._fallback_model = model, fallback_model

    def probe(self) -> ExecutorMeta:
        binary = shutil.which("codex")
        version = "unavailable"
        if binary:
            try:
                p = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5, check=False)
                version = (p.stdout or "").strip() or "installed"
            except (OSError, subprocess.SubprocessError):
                version = "unavailable"
        return ExecutorMeta(name=self.name, version=version, capabilities=ExecutorCapabilities(stream=True, interrupt=True, attachments=True))

    def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]:
        binary = shutil.which("codex") or "codex"
        access = str(job.get("access") or "readonly")
        sandbox = sandbox_for(access)
        if sandbox is None:
            raise ValueError(f"codex has no sandbox for access={access}")
        model = resolve_model_id(job.get("model"), self._model_map, self._model)
        last_message = Path(str(job.get("last_message_file") or (config_dir / "last-message.txt" if config_dir else workspace / "last-message.txt")))
        last_message.parent.mkdir(parents=True, exist_ok=True)
        # `--skip-git-repo-check` is required: a readonly Job's scratch directory is not a git repository.
        cmd = [binary, "exec", "--sandbox", sandbox, "--skip-git-repo-check", "-C", str(workspace), "--json", "-o", str(last_message)]
        if model:
            cmd.extend(["-m", model])
        cmd.append(goal_with_notes(job))
        return cmd

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
        """Progress comes from `item.*`; only `turn.completed` / `turn.failed` end a run. EOF alone never does."""
        last_text = ""
        for raw in lines:
            s = raw.strip()
            if not s:
                continue
            obj = _as_object(s)
            if obj is None:
                yield _progress(s)
                continue
            etype = str(obj.get("type") or "")
            if etype.startswith("item."):
                item = obj.get("item") if isinstance(obj.get("item"), dict) else obj
                line = _item_line(item)
                if line:
                    if str(item.get("type") or "") == "assistant_message":
                        last_text = line
                    yield _progress(line)
            elif etype == "turn.completed":
                text = str(obj.get("last_agent_message") or obj.get("result") or last_text).strip()
                if not text:
                    return
                yield _terminal("completed", text, points=_usage_points(obj.get("usage")), report=text)
                return
            elif etype == "turn.failed":
                err = obj.get("error")
                message = str((err or {}).get("message") if isinstance(err, dict) else err or "turn_failed")
                yield _terminal("terminal_failure", message)
                return
            elif etype == "error":
                yield _progress(str(obj.get("message") or "codex error"))

    def cancel(self, proc: subprocess.Popen[str]) -> None:
        terminate_proc(proc)
