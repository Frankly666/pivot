"""Pluggable Executor SPI and built-in adapters (claude-code + fake, 02 §3.5)."""

from __future__ import annotations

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


def _progress(summary: str) -> ParsedOutput:
    return ParsedOutput(kind="progress", summary=summary, detail={"headline": summary[:80], "points": [], "risks": []})


def _terminal(kind: str, text: str, question: str | None = None) -> ParsedOutput:
    return ParsedOutput(kind=kind, summary=text[:180], detail={"headline": text[:80], "points": [text[:200]], "risks": []}, question=question)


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


class ClaudeCodeExecutor:
    """Adapter for Claude Code CLI with native skills enabled (no --disable-slash-commands)."""

    name = "claude-code"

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
        model = job.get("model")
        if model:
            cmd.extend(["--model", str(model)])
        if plugin_dir and (plugin_dir / "mcp.json").is_file():
            cmd.extend(["--mcp-config", str(plugin_dir / "mcp.json")])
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
                yield _progress(s[:180])
                continue
            etype = obj.get("type")
            if etype == "assistant":
                for blk in (obj.get("message") or {}).get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "text":
                        last_text = str(blk.get("text") or "")
                        yield _progress(last_text[:180])
            elif etype == "result":
                if obj.get("is_error"):
                    yield _terminal("terminal_failure", str(obj.get("result") or "result_is_error"))
                    return
                res_txt = str(obj.get("result") or "").strip()
                if not res_txt and not last_text.strip():
                    return
                yield _terminal("completed", res_txt or last_text)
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
