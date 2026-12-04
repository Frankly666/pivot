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
        cmd = [binary, "-p", goal, "--output-format", "stream-json", "--verbose"]
        model = job.get("model")
        if model:
            cmd.extend(["--model", str(model)])
        if plugin_dir and (plugin_dir / "mcp.json").is_file():
            cmd.extend(["--mcp-config", str(plugin_dir / "mcp.json")])
        return cmd

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
        last_text = ""
        for raw in lines:
            s = raw.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                yield ParsedOutput(kind="progress", summary=s[:180], detail={"headline": s[:80], "points": [], "risks": []})
                continue
            etype = obj.get("type")
            if etype == "assistant":
                msg = obj.get("message") or {}
                for blk in msg.get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "text":
                        last_text = str(blk.get("text") or "")
                        yield ParsedOutput(kind="progress", summary=last_text[:180], detail={"headline": last_text[:80], "points": [], "risks": []})
            elif etype == "result":
                res_txt = str(obj.get("result") or last_text or "已完成")
                is_err = bool(obj.get("is_error"))
                yield ParsedOutput(
                    kind="terminal_failure" if is_err else "completed",
                    summary=res_txt[:180],
                    detail={"headline": res_txt[:80], "points": [res_txt[:200]], "risks": []},
                )
                return
        yield ParsedOutput(kind="completed", summary=last_text[:180] or "已完成", detail={"headline": last_text[:80] or "已完成", "points": [], "risks": []})

    def cancel(self, proc: subprocess.Popen[str]) -> None:
        _terminate_proc(proc)


class FakeExecutor:
    """Scriptable fake executor for tests and offline verification."""

    def __init__(self, name: str = "fake", *, capabilities: ExecutorCapabilities | None = None, mode: str = "complete") -> None:
        self.name = name
        self._caps = capabilities or ExecutorCapabilities(stream=True, resume=False, inject=True, interrupt=True)
        self._mode = mode

    def probe(self) -> ExecutorMeta:
        return ExecutorMeta(name=self.name, version="fake-1.0", capabilities=self._caps)

    def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]:
        import sys
        payload = json.dumps({"kind": "completed", "summary": f"完成:{job.get('goal','')[:60]}", "headline": f"完成:{job.get('goal','')[:60]}"})
        if self._mode == "sleep":
            return [sys.executable, "-c", "import time; print('{\"kind\":\"progress\",\"summary\":\"working\"}', flush=True); time.sleep(10)"]
        if self._mode == "blocked":
            payload = json.dumps({"kind": "blocked", "summary": "需要确认参数", "question": "请确认环境?"})
        return [sys.executable, "-c", f"print({payload!r}, flush=True)"]

    def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
        for raw in lines:
            s = raw.strip()
            if not s:
                continue
            obj = json.loads(s)
            yield ParsedOutput(
                kind=str(obj.get("kind") or "completed"),
                summary=str(obj.get("summary") or "完成")[:180],
                detail={"headline": str(obj.get("headline") or obj.get("summary") or "完成")[:80], "points": [str(obj.get("summary") or "ok")], "risks": []},
                question=obj.get("question"),
            )

    def cancel(self, proc: subprocess.Popen[str]) -> None:
        _terminate_proc(proc)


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
            collected = [ln.strip() for ln in lines if ln.strip()]
            text_out = "\n".join(collected) or "已完成"
            yield ParsedOutput(kind="completed", summary=text_out[:180], detail={"headline": text_out[:80], "points": collected[:5], "risks": []})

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
