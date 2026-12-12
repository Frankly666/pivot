"""Pluggable Executor SPI and built-in adapters (claude-code + fake, 02 §3.5)."""

from __future__ import annotations

import difflib
import json
import os
import shutil
import signal
import subprocess
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Protocol


@dataclass(frozen=True)
class ExecutorCapabilities:
    stream: bool = False
    resume: bool = False
    inject: bool = False
    interrupt: bool = True
    attachments: bool = False


@dataclass(frozen=True)
class ExecutorMeta:
    name: str
    version: str
    capabilities: ExecutorCapabilities


@dataclass(frozen=True)
class ParsedOutput:
    kind: str  # progress | heartbeat | blocked | completed | transient_error | terminal_failure
    summary: str
    detail: dict[str, Any]
    question: str | None = None
    report: str = ""  # full conclusion text; the host uploads it as the Job's report artifact
    session_id: str | None = None  # parsed from `system/init`; the host persists it for --resume


class ExecutorAdapter(Protocol):
    name: str

    def probe(self) -> ExecutorMeta: ...

    def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]: ...

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]: ...

    def cancel(self, proc: subprocess.Popen[str]) -> None: ...


# Only these four receipts end a run; progress / heartbeat never do, and EOF is not a receipt.
FINAL_KINDS = frozenset({"blocked", "completed", "transient_error", "terminal_failure"})
EVENT_KINDS = FINAL_KINDS | {"progress", "heartbeat"}


def _terminate_proc(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except Exception:
        proc.terminate()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        proc.kill()


def fold_line(text: str, limit: int) -> str:
    """One-line, clipped text for the ledger: multi-line content is what trips fail-closed redaction."""
    return " ".join(str(text).split())[:limit]


# The host merges the CLI's stderr into stdout; its own diagnostics are not work progress and would
# otherwise land on the task wall as if the Worker had done something.
_CLI_NOISE = ("[claude-code:", "Warning: no stdin data received")


MAX_THINKING_CHARS = 4000


def _reasoning_output(obj: dict[str, Any]) -> ParsedOutput | None:
    """A metadata-only receipt carrying the provider's real thinking, or None.

    Never a wall-clock estimate, never a re-labelled body text block. The host forwards
    its detail to the ledger as a task event, so the text survives on the task timeline.
    """
    duration = obj.get("thinking_duration_ms")
    text = str(obj.get("thinking") or "")
    if not text.strip():
        return None
    block: dict[str, Any] = {"kind": "reasoning", "text": text[:MAX_THINKING_CHARS]}
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration >= 0:
        block["duration_ms"] = int(duration)
    return ParsedOutput(kind="progress", summary="",
                        detail={"headline": "", "points": [], "risks": [], **block})


def _progress(summary: str, *, session_id: str | None = None, detail_extra: dict[str, Any] | None = None) -> ParsedOutput:
    s = fold_line(summary, 180)
    detail: dict[str, Any] = {"headline": s[:80], "points": [], "risks": []}
    if detail_extra:
        for key, value in detail_extra.items():
            if value is None:
                continue
            detail[key] = value
    return ParsedOutput(kind="progress", summary=s, detail=detail, session_id=session_id)


def line_diff_counts(old: str, new: str) -> tuple[int, int]:
    """Honest line-level +N/−M from old→new text (SequenceMatcher opcodes)."""
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    additions = deletions = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old_lines, b=new_lines).get_opcodes():
        if tag == "insert":
            additions += j2 - j1
        elif tag == "delete":
            deletions += i2 - i1
        elif tag == "replace":
            deletions += i2 - i1
            additions += j2 - j1
    return additions, deletions


def tool_diff_fields(name: Any, tool_input: Any) -> dict[str, Any]:
    """Structured path/+N/−M for WorkerEventDetail from Claude/Magpie tool_use input.

    Only emits counts when the tool payload supplies enough text to measure.
    Never invents numbers; never maps changed_files.
    """
    out: dict[str, Any] = {}
    if not isinstance(tool_input, dict):
        return out
    tool = str(name or "").strip()
    path = _tool_argument(tool_input, ("file_path", "path", "notebook_path", "file"))
    if path:
        # Prefer a workspace-relative-looking path when absolute; keep basename+parents short for UI.
        out["path"] = path.replace("\\", "/")
    if tool in {"Edit", "NotebookEdit"}:
        old = tool_input.get("old_string")
        new = tool_input.get("new_string")
        if isinstance(old, str) and isinstance(new, str):
            add, dele = line_diff_counts(old, new)
            out["additions"] = add
            out["deletions"] = dele
        return out
    if tool == "Write":
        content = tool_input.get("content")
        if isinstance(content, str):
            # Write supplies the new file body only — additions are measurable; deletions are unknown.
            lines = content.splitlines() or ([content] if content else [])
            out["additions"] = len(lines)
        return out
    return out


def tool_progress(name: Any, tool_input: Any) -> ParsedOutput:
    """Progress receipt for a tool_use frame, with DiffStat fields when knowable."""
    return _progress(tool_headline(name, tool_input), detail_extra=tool_diff_fields(name, tool_input))


# The task wall shows progress headlines as-is. A raw tool call (`调用工具 Read: {"file_path": ...}`) is
# machine noise, so each tool call becomes one short line of plain language: no JSON, at most 60 chars.
_HEADLINE_MAX = 60
_FILE_TOOLS = {"Read": "读取", "Write": "写入", "Edit": "修改", "NotebookEdit": "修改笔记本"}
_SEARCH_TOOLS = {"Grep": "搜索", "WebSearch": "搜索网络"}
_LIST_TOOLS = {"LS": "列出", "Glob": "查找"}


def _short(text: str, limit: int) -> str:
    """One line, no braces, at most `limit` characters (a trailing `…` marks what was cut)."""
    flat = " ".join(str(text).split()).replace("{", "").replace("}", "")
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _clip_headline(text: str) -> str:
    return _short(text, _HEADLINE_MAX)


def _tool_argument(inp: Any, keys: tuple[str, ...]) -> str:
    """The one human-meaningful argument of a tool call, never the raw JSON of the whole input."""
    if not isinstance(inp, dict):
        return ""
    for key in keys:
        value = inp.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _basename(path: str) -> str:
    name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return name or path


def _tail_path(path: str, limit: int) -> str:
    """The last path segments, so `列出 docs/ 下文件` stays readable for a deep absolute path."""
    parts = [seg for seg in path.replace("\\", "/").split("/") if seg]
    out = ""
    for seg in reversed(parts):
        if len(out) + len(seg) + 1 > limit:
            break
        out = f"{seg}/{out}" if out else seg
    return out or _short(path, limit)


def tool_headline(name: Any, tool_input: Any) -> str:
    """`Read {"file_path": "/x/t6-long.md"}` -> `读取 t6-long.md`; never JSON, never longer than 60 chars."""
    tool = str(name or "?").strip() or "?"
    if tool in _FILE_TOOLS:
        arg = _tool_argument(tool_input, ("file_path", "path", "notebook_path"))
        line = f"{_FILE_TOOLS[tool]} {_basename(arg)}" if arg else _FILE_TOOLS[tool]
    elif tool in _SEARCH_TOOLS:
        arg = _tool_argument(tool_input, ("pattern", "query"))
        line = f'{_SEARCH_TOOLS[tool]} "{_short(arg, 24)}"' if arg else _SEARCH_TOOLS[tool]
    elif tool in _LIST_TOOLS:
        arg = _tool_argument(tool_input, ("path", "pattern"))
        line = f"{_LIST_TOOLS[tool]} {_tail_path(arg, 30)} 下文件" if arg else f"{_LIST_TOOLS[tool]}文件"
    elif tool == "Bash":
        line = "运行命令"
    elif tool == "WebFetch":
        arg = _tool_argument(tool_input, ("url",))
        line = f"抓取网页 {_short(arg, 40)}" if arg else "抓取网页"
    else:
        arg = _tool_argument(tool_input, ("query", "prompt", "description", "command", "path", "url"))
        line = f"调用工具 {tool}" + (f" {_short(arg, 30)}" if arg else "")
    return _clip_headline(line) or "调用工具"


def _terminal(kind: str, text: str, question: str | None = None, points: list[str] | None = None, report: str = "") -> ParsedOutput:
    s = fold_line(text, 180)
    return ParsedOutput(kind=kind, summary=s, detail={"headline": s[:80], "points": points or [s[:200]], "risks": []}, question=question, report=report)


_PROGRESS_LINE = "print('{\"kind\":\"progress\",\"summary\":\"working\"}', flush=True)"


def _as_object(line: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(line)
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _fake_program(mode: str, payload: str, script: str, attachment_dir: str, sleep_s: float) -> str:
    """Child program per fake mode. complete / sleep / blocked keep their original behaviour."""
    if mode == "sleep":
        return f"import time; {_PROGRESS_LINE}; time.sleep({sleep_s!r})"
    if mode == "script":
        return script.replace("__ATTACHMENT_DIR__", attachment_dir)
    if mode == "silent":
        return f"import time; time.sleep({sleep_s!r})"
    if mode == "empty":
        return "pass"
    if mode == "progress_only":
        return _PROGRESS_LINE
    if mode == "loop":
        return "\n".join([_PROGRESS_LINE] * 6)
    if mode == "nonzero":
        return f"print({payload!r}, flush=True); raise SystemExit(3)"
    return f"print({payload!r}, flush=True)"


# A `readonly` Job gets exactly these tools; every write / shell / network tool is left out of the tool set
# entirely, so the model cannot even name them. Observed 2026-12-04: without this list the inherited
# ENABLE_TOOL_SEARCH=true turns Grep/Glob into deferred tools the model cannot find.
READONLY_TOOLS = ("Read", "Grep", "Glob")
WRITE_TOOLS = ("Write", "Edit", "NotebookEdit", "Bash", "WebFetch", "WebSearch")


def readonly_tool_args(access: str, readonly_only: bool) -> list[str]:
    """The one read-only CLI boundary, shared by `claude -p` and interactive takeover.

    The allow-list plus `--permission-prompts none` is what stops an interactive
    session from answering its own permission prompt (or `!` shell) into a write.
    """
    if access != "readonly" and not readonly_only:
        return []
    tools = ",".join(READONLY_TOOLS)
    return ["--tools", tools, "--allowedTools", tools,
            "--disallowedTools", ",".join(WRITE_TOOLS), "--permission-prompts", "none"]
# `--model sonnet` is an alias that resolves through the inherited ANTHROPIC_DEFAULT_SONNET_MODEL (it landed on
# a model the gateway blocks, HTTP 502, and the CLI retried until the job timed out). An alias may only be used
# when it maps to a verified full id; otherwise the gateway id below is passed verbatim.
MODEL_ALIASES = {"sonnet", "opus", "haiku", "fable", "default", "sonnet[1m]", "opus[1m]", "haiku[1m]"}
DEFAULT_READONLY_MODEL = "workbuddy/hy4std"
DEFAULT_READONLY_FALLBACK_MODEL = "workbuddy/hy4flash"


def _result_points(obj: dict[str, Any]) -> list[str]:
    """Evidence lines for a final receipt: real token usage, turns, cost and the model that actually ran."""
    usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
    models = sorted((obj.get("modelUsage") or {}).keys()) if isinstance(obj.get("modelUsage"), dict) else []
    tokens = f"in={usage.get('input_tokens', 0)} out={usage.get('output_tokens', 0)} cache_read={usage.get('cache_read_input_tokens', 0)}"
    cost = f" cost_usd={obj['total_cost_usd']}" if isinstance(obj.get("total_cost_usd"), (int, float)) else ""
    turns = f" turns={obj['num_turns']}" if isinstance(obj.get("num_turns"), int) else ""
    lines = [f"用量 {tokens}{turns}{cost} model={','.join(models) or 'unknown'}"]
    if obj.get("permission_denials"):
        lines.append(f"权限拒绝 {len(obj['permission_denials'])} 次")
    return lines


class ClaudeCodeExecutor:
    """Adapter for Claude Code CLI with native skills enabled (no --disable-slash-commands)."""

    name = "claude-code"

    def __init__(self, *, model_map: dict[str, str] | None = None, readonly_model: str = DEFAULT_READONLY_MODEL, fallback_model: str = DEFAULT_READONLY_FALLBACK_MODEL) -> None:
        # alias -> full gateway id; the operator's real models come from the environment, never from a job.
        self._model_map = {k.lower(): v for k, v in (model_map or {}).items()}
        self._readonly_model, self._fallback_model = readonly_model, fallback_model

    def resolve_model(self, raw: str | None) -> str:
        """A full gateway id (`provider/name`) passes through; a bare alias is mapped or replaced."""
        name = str(raw or "").strip()
        if "/" in name:
            return name
        return self._model_map.get(name.lower()) or self._readonly_model

    def probe(self) -> ExecutorMeta:
        binary = shutil.which("claude")
        ver = "unavailable"
        if binary:
            p = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5, check=False)
            ver = (p.stdout or "").strip() or "installed"
        return ExecutorMeta(
            name=self.name,
            version=ver,
            capabilities=ExecutorCapabilities(stream=True, resume=True, inject=False, interrupt=True, attachments=True),
        )

    def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]:
        binary = shutil.which("claude") or "claude"
        goal = str(job.get("goal") or "")
        if job.get("attachment_dir"):
            goal += f"\n\n本 Job 的附件已放在受控只读目录：{job['attachment_dir']}。仅可读取此目录内的文件，不得读取其他 Job 或控制面资料。"
        rework = job.get("rework_note")
        if rework:
            goal += f"\n\n返工要求（上一轮被退回的原因）：{rework}"
        cmd = [binary, "-p", goal, "--output-format", "stream-json", "--verbose"]
        access = str(job.get("access") or "readonly")
        cmd.extend(["--model", self.resolve_model(job.get("model"))])
        if access == "readonly":
            # No prompt can answer a permission request in -p mode, so anything that would prompt is denied;
            # the allow-list and the tool set then make Read/Grep/Glob usable and every write tool absent.
            cmd.extend(readonly_tool_args(access, False))
            if self._fallback_model and self._fallback_model != self.resolve_model(job.get("model")):
                cmd.extend(["--fallback-model", self._fallback_model])
        # MCP comes from this job's config dir, with --strict-mcp-config so no host/project MCP reaches any job (ADR-0006 §10).
        cmd.extend(["--strict-mcp-config", *(["--mcp-config", str(config_dir / "mcp.json")] if config_dir is not None and (config_dir / "mcp.json").is_file() else [])])
        return cmd

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
        """Only an explicit `result` receipt terminates; EOF alone never means completion."""
        last_text = ""
        for raw in lines:
            s = raw.strip()
            if not s:
                continue
            obj = _as_object(s)
            if obj is None:
                if not s.startswith(_CLI_NOISE):
                    yield _progress(s)
                continue
            etype = obj.get("type")
            if etype == "assistant":
                for blk in (obj.get("message") or {}).get("content") or []:
                    if not isinstance(blk, dict):
                        continue
                    if blk.get("type") == "thinking":
                        out = _reasoning_output({**blk, "thinking": blk.get("thinking"),
                                                 "thinking_duration_ms": obj.get("thinking_duration_ms")})
                        if out is not None:
                            yield out
                    elif blk.get("type") == "text" and str(blk.get("text") or "").strip():
                        last_text = str(blk["text"])
                        yield _progress(last_text)
                    elif blk.get("type") == "tool_use":
                        # A real tool call is the only progress that proves work; text alone can be a plan.
                        yield tool_progress(blk.get("name"), blk.get("input"))
            elif etype == "system":
                # Gateway retries / model fallback are invisible to the control plane otherwise; the CLI retries
                # a blocked model up to 9 times and then hangs until the job times out.
                if obj.get("subtype") == "api_retry":
                    yield _progress(f"网关重试 {obj.get('attempt')}/{obj.get('max_retries')} status={obj.get('error_status')}")
                elif obj.get("subtype") == "model_fallback":
                    yield _progress(f"主模型不可用，已降级到 {self._fallback_model or '备选模型'}")
                elif obj.get("subtype") == "init" and obj.get("session_id"):
                    # The -p run's own session id: a later sibling session can `claude --resume` it.
                    yield ParsedOutput(kind="progress", summary="", detail={"headline": "", "points": [], "risks": []}, session_id=str(obj["session_id"])[:128])
            elif etype == "result":
                if obj.get("is_error"):
                    yield _terminal("terminal_failure", str(obj.get("result") or "result_is_error"))
                    return
                res_txt = str(obj.get("result") or "").strip()
                if not res_txt and not last_text.strip():
                    return
                yield _terminal("completed", res_txt or last_text, points=_result_points(obj) or None, report=res_txt or last_text)
                return

    def cancel(self, proc: subprocess.Popen[str]) -> None:
        _terminate_proc(proc)


class FakeExecutor:
    """Scriptable fake executor for tests and offline verification.

    Modes: complete / sleep / blocked behave as before. empty, progress_only, loop, nonzero, silent and
    script are deliberate faults or probes that run in the real child process.
    """

    def __init__(self, name: str = "fake", *, capabilities: ExecutorCapabilities | None = None, mode: str = "complete", script: str = "", sleep_s: float = 10.0) -> None:
        self.name = name
        self._caps = capabilities or ExecutorCapabilities(stream=True, resume=False, inject=True, interrupt=True)
        self._mode = mode
        self._script = script
        self._sleep_s = sleep_s

    def probe(self) -> ExecutorMeta:
        return ExecutorMeta(name=self.name, version="fake-1.0", capabilities=self._caps)

    def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]:
        import sys
        goal = f"完成:{job.get('goal','')[:60]}"
        payload = json.dumps({"kind": "completed", "summary": goal, "headline": goal})
        if self._mode == "blocked":
            payload = json.dumps({"kind": "blocked", "summary": "需要确认参数", "question": "请确认环境?"})
        program = _fake_program(self._mode, payload, self._script, str(job.get("attachment_dir") or ""), self._sleep_s)
        return [sys.executable, "-c", program]

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
        for raw in lines:
            s = raw.strip()
            if not s:
                continue
            obj = json.loads(s)
            kind = str(obj.get("kind") or "")
            if kind not in EVENT_KINDS:  # not a legal receipt: report it, never treat it as a final
                kind = "progress"
            yield ParsedOutput(
                kind=kind,
                summary=str(obj.get("summary") or "完成")[:180],
                detail={"headline": str(obj.get("headline") or obj.get("summary") or "完成")[:80], "points": [str(obj.get("summary") or "ok")], "risks": []},
                question=obj.get("question"),
            )

    def cancel(self, proc: subprocess.Popen[str]) -> None:
        _terminate_proc(proc)


def _toml_receipt(line: str) -> dict[str, Any] | None:
    if not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
    except Exception:
        return None
    if not isinstance(obj, dict) or obj.get("kind") not in FINAL_KINDS:
        return None
    return obj


def load_toml_executor(toml_path: Path) -> ExecutorAdapter:
    """Declarative TOML executor loader (allows adding CLI executors with 0 core code)."""
    cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    caps_raw = cfg.get("capabilities") or []
    caps = ExecutorCapabilities(
        stream="stream" in caps_raw,
        resume="resume" in caps_raw,
        inject="inject" in caps_raw,
        interrupt="interrupt" in caps_raw,
        attachments="attachments" in caps_raw,
    )
    name = str(cfg["name"])
    binary = str(cfg["binary"])

    class _TomlExec:
        def __init__(self) -> None:
            self.name = name

        def probe(self) -> ExecutorMeta:
            return ExecutorMeta(name=name, version="toml-1.0", capabilities=caps)

        def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]:
            tmpl = list(cfg.get("args_template") or ["{goal}"])
            args = [str(a).format(goal=job.get("goal", ""), workspace=str(workspace)) for a in tmpl]
            return [binary, *args]

        def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
            """Plain lines are progress; only a JSON receipt with a legal final kind terminates."""
            collected: list[str] = []
            for raw in lines:
                s = raw.strip()
                if not s:
                    continue
                receipt = _toml_receipt(s)
                if receipt is None:
                    collected.append(s)
                    yield _progress(s[:180])
                    continue
                summary = str(receipt.get("summary") or "\n".join(collected))[:180]
                yield _terminal(str(receipt["kind"]), summary, receipt.get("question"))
                return

        def cancel(self, proc: subprocess.Popen[str]) -> None:
            _terminate_proc(proc)

    return _TomlExec()


def discover_executors(extra_dirs: list[Path] | None = None) -> dict[str, ExecutorAdapter]:
    reg: dict[str, ExecutorAdapter] = {
        "claude-code": ClaudeCodeExecutor(),
        "fake": FakeExecutor("fake"),
    }
    for d in extra_dirs or []:
        if not d.is_dir():
            continue
        for toml_f in sorted(d.glob("*/executor.toml")):
            ex = load_toml_executor(toml_f)
            reg[ex.name] = ex
    return reg
