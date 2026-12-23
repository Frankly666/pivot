"""Worker-side bypass interactive PTY (stdlib pty, outbound frames only).

Path B: same Job workspace + same per-job CLAUDE_CONFIG_DIR as `claude -p`,
a sibling interactive session. No attach to the live -p process.
"""

from __future__ import annotations

import os
import sys
import codecs
import json
import pty
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable

from pivot_worker.executors import readonly_tool_args
from pivot_worker.guardrails import apply_git_boundary_config, ensure_boundary_guard_shims, strip_control_plane_secrets
from pivot_worker.procguard import JobChild, kill_group_if_ours, spawn_terminal_contained, start_guardian, stop_guardian
from pivot_worker.workspace import _write_private, prepare_workspace

_FRAME_LIMIT = 4096
_LOCAL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")


def read_session_id(config_dir: Path) -> str | None:
    """Session id persisted by the -p adapter's `system/init` parse."""
    path = Path(config_dir) / "session_id"
    try:
        if not path.is_file() or path.resolve() != path.absolute() or path.stat().st_size > 130:
            return None
        raw = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError, RuntimeError):
        return None
    return raw if _LOCAL_ID.fullmatch(raw) else None


def _update_json_file(path: Path, mutate: Callable[[dict[str, Any]], bool]) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        print(f"terminal claude state update skipped: {path.name} (not regular file)", flush=True)
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            print(f"terminal claude state update skipped: {path.name} (non-object json)", flush=True)
            return
        if mutate(data):
            _write_private(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError) as exc:
        print(f"terminal claude state update skipped: {path.name} ({type(exc).__name__})", flush=True)


def ensure_claude_onboarding_skipped(config_dir: Path, workspace: Path, *, trust_workspace: bool = False) -> None:
    """Skip Claude Code's first-run theme splash (and scratch trust prompt) for resume PTYs."""
    if config_dir.is_symlink() or not config_dir.is_dir():
        return

    def _patch_state(data: dict[str, Any]) -> bool:
        changed = False
        if data.get("hasCompletedOnboarding") is not True:
            data["hasCompletedOnboarding"] = True
            changed = True
        if trust_workspace:
            key = str(workspace.resolve())
            projects = data.get("projects")
            if not isinstance(projects, dict):
                projects = {}
                data["projects"] = projects
                changed = True
            entry = projects.get(key)
            if not isinstance(entry, dict):
                entry = {}
                projects[key] = entry
                changed = True
            if entry.get("hasTrustDialogAccepted") is not True:
                entry["hasTrustDialogAccepted"] = True
                changed = True
        return changed

    def _patch_theme(data: dict[str, Any]) -> bool:
        if "theme" in data:
            return False
        data["theme"] = "auto"
        return True

    _update_json_file(config_dir / ".claude.json", _patch_state)
    if (config_dir / "settings.json").exists():
        _update_json_file(config_dir / "settings.json", _patch_theme)


def terminal_env(config_dir: Path, state_dir: Path, access: str, readonly_only: bool) -> dict[str, str]:
    if readonly_only and (config_dir / "settings.json").is_file():
        env = {"HOME": str(state_dir / "home"), "PATH": os.defpath, "LANG": "C.UTF-8"}
    else:
        env = dict(os.environ)
        strip_control_plane_secrets(env)
    guard_bin = ensure_boundary_guard_shims(state_dir / "guard_bin")
    env["PATH"] = f"{guard_bin}:{env.get('PATH', '')}"
    env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    env["TERM"] = "xterm-256color"
    apply_git_boundary_config(env, external_approved=access == "external" and not readonly_only)
    return env


def build_interactive_cmd(access: str, readonly_only: bool, session_id: str | None, binary: str = "") -> list[str]:
    """Interaction `claude` with `--resume` when we have a real parsed session id."""
    fallback = Path.home() / ".local" / "bin" / "claude"
    claude = binary or shutil.which("claude") or (str(fallback) if fallback.is_file() else "claude")
    cmd = [claude]
    if session_id:
        cmd.extend(["--resume", session_id])
    # Same argv boundary as `-p` (allow-list + no permission prompts), so an interactive
    # session cannot answer its own prompt or `!` shell into a write tool.
    cmd.extend(readonly_tool_args(access, readonly_only))
    return cmd


class TerminalPTY:
    """One bypass PTY, registered as a JobChild so every containment layer applies."""

    def __init__(self, command: dict[str, Any], state_dir: Path, *, cmd: list[str] | None = None) -> None:
        self.command = command
        self.terminal_id = str(command.get("terminal_id") or "")
        self.job_id = str(command.get("job_id") or "")
        if command.get("mode") == "resume" and (not _LOCAL_ID.fullmatch(self.job_id) or not command.get("workspace_path")):
            raise PermissionError("resume unavailable")
        self.workspace = Path(command['workspace_path']).resolve() if command.get('workspace_path') else prepare_workspace({'job_id':self.job_id},state_dir)
        if self.workspace not in {(state_dir/folder/self.job_id).absolute() for folder in ('scratch','worktrees')} or not self.workspace.is_dir():
            raise ValueError('workspace unavailable')
        self.config_dir = state_dir / "configs" / self.job_id
        self.session_id = None
        writable = (not command.get('readonly_only') and command.get('access')=='worktree' and command.get('mode')=='pause')
        env = {'PATH':'/usr/bin:/bin','HOME':str(self.workspace),'TERM':'xterm-256color','LANG':'C.UTF-8',
               'HISTFILE':'/dev/null','PS1':'\\w $ '}
        if command.get('mode')=='resume':
            self.session_id = read_session_id(self.config_dir)
            recorded = command.get("claude_session_id")
            access = str(command.get("access") or "")
            readonly_only = bool(command.get("readonly_only"))
            allowed = (access == "worktree" and not readonly_only) or access == "readonly"
            if (not allowed or not self.session_id
                    or (recorded is not None and recorded != self.session_id)):
                raise PermissionError('resume unavailable')
            ensure_claude_onboarding_skipped(self.config_dir, self.workspace, trust_workspace=(access == "readonly"))
            env = terminal_env(self.config_dir, state_dir, access, readonly_only)
            model = str(command.get("model") or "")
            command_line = build_interactive_cmd(access, readonly_only, self.session_id)
            if model and _MODEL_ID.fullmatch(model):
                command_line.extend(["--model", model])
        else:
            if cmd is None and sys.platform == "darwin":
                raise PermissionError("darwin shell disabled")
            command_line = cmd or [sys.executable,'-I','-B',str(Path(__file__).with_name('shell.py')),'write' if writable else 'read']
        self.master_fd, self.proc, self.child = self._open(command_line, env)
        self.outbox: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        self._stop = threading.Event()
        self._pump = threading.Thread(target=self._read_loop, daemon=True, name=f"pivot-pty-{self.terminal_id[:12]}")
        self._pump.start()

    def _open(self, cmd: list[str], env: dict[str, str]) -> tuple[int, subprocess.Popen[bytes], JobChild]:
        master, slave = pty.openpty()
        try:
            proc = spawn_terminal_contained(cmd, cwd=str(self.workspace), env=env, slave_fd=slave)
        except Exception:
            os.close(master)
            raise
        finally:
            os.close(slave)
        child = JobChild(job_id=f"{self.job_id}-term-{self.terminal_id}", pgid=proc.pid, marker="bash" if str(Path(__file__).with_name("shell.py")) in cmd else Path(cmd[0]).name, workspace=str(self.workspace))
        start_guardian(child)
        return master, proc, child

    def register(self, children: Any, records: Any) -> None:
        children.add(self.child)
        records.write(self.child)

    def _read_loop(self) -> None:
        decoder = codecs.getincrementaldecoder('utf-8')('replace')
        try:
            while not self._stop.is_set():
                try:
                    ready, _, _ = select.select([self.master_fd], [], [], 0.1)
                except OSError:
                    break
                if not ready:
                    continue
                try:
                    raw = os.read(self.master_fd, _FRAME_LIMIT)
                except OSError:
                    break
                if not raw:
                    break
                self.outbox.put({"type": "output", "terminal_id": self.terminal_id, "data": decoder.decode(raw)})
        finally:
            self.outbox.put({"type": "exit", "terminal_id": self.terminal_id, "code": self.proc.poll()})

    def apply(self, frame: dict[str, Any]) -> None:
        kind = frame.get("type")
        if kind in {"input", "resize"} and frame.get("data"):
            with suppress(OSError):
                os.write(self.master_fd, frame["data"].encode("utf-8"))
        if kind == "resize":
            with suppress(OSError):
                import fcntl
                import termios

                fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, struct.pack("HHHH", int(frame.get("rows") or 24), int(frame.get("cols") or 80), 0, 0))
        if kind == "close":
            self.close()

    def drain(self, limit: int = 32) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while len(out) < limit:
            try:
                out.append(self.outbox.get_nowait())
            except queue.Empty:
                break
        return out

    def close(self, children: Any | None = None, records: Any | None = None) -> None:
        self._stop.set()
        try:
            os.close(self.master_fd)
        except OSError:
            pass
        if self.proc.poll() is None:
            with suppress(OSError):
                os.killpg(self.proc.pid, signal.SIGTERM)
        try:
            self.proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            with suppress(OSError):
                os.killpg(self.proc.pid, signal.SIGKILL)
        kill_group_if_ours(self.child)
        stop_guardian(self.child)
        if children is not None:
            children.discard(self.child.pgid)
        if records is not None:
            records.remove(self.child.job_id)
        self._pump.join(timeout=1.0)


class TerminalManager:
    """Commands from the outbound sync channel -> PTYs -> outbound frames."""

    def __init__(self, state_dir: Path, children: Any, records: Any, *, runner: Callable[..., TerminalPTY] | None = None) -> None:
        self.state_dir = state_dir
        self.children, self.records = children, records
        self._runner = runner or TerminalPTY
        self.terminals: dict[str, TerminalPTY] = {}
        self._acks: list[dict[str, Any]] = []

    def handle(self, command: dict[str, Any]) -> None:
        kind, payload = command.get("kind"), dict(command.get("payload") or {})
        tid = str(payload.get("terminal_id") or "")
        if kind == "open_terminal" and tid and tid not in self.terminals:
            try:
                term = self._runner(payload, self.state_dir)
            except Exception as exc:  # noqa: BLE001 - honest error, never a fake terminal
                reason = ("无法确认或恢复此作业的 Claude Code 原会话，请查看执行记录。"
                          if payload.get("mode") == "resume"
                          else "macOS 本机节点目前仅支持打开 Claude Code 会话，暂不支持独立 shell。"
                          if str(exc) == "darwin shell disabled"
                          else f"终端无法启动：{type(exc).__name__}")
                self.terminals[tid] = _FailedTerminal(tid, reason)
                return
            term.register(self.children, self.records)
            self.terminals[tid] = term
        elif kind == "close_terminal" and tid:
            self._close(tid)

    def _close(self, tid: str) -> None:
        term = self.terminals.pop(tid, None)
        if term is not None:
            term.close(self.children, self.records)

    def frames(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tid, term in list(self.terminals.items()):
            got = term.drain()
            out.extend(got)
            if any(f.get("type") == "exit" for f in got) and not isinstance(term, _FailedTerminal):
                self._close(tid)
        return out

    def accept(self, frames: list[dict[str, Any]]) -> None:
        for frame in frames:
            tid = str(frame.get("terminal_id") or "")
            term = self.terminals.get(tid)
            if term is not None:
                term.apply(frame)
            if frame.get("ack"):
                self._acks.append({"terminal_id": tid, "ack": frame["ack"], "seq": frame.get("seq")})

    def acks(self) -> list[dict[str, Any]]:
        """Best-effort outbound frame receipts; cleared once sent (at most once per sync)."""
        out, self._acks = self._acks, []
        return out[:64]

    def close_all(self) -> None:
        for tid in list(self.terminals):
            self._close(tid)


class _FailedTerminal:
    """An honest error frame for a PTY that could not be started."""

    def __init__(self, terminal_id: str, message: str) -> None:
        self.terminal_id = terminal_id
        self.outbox: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        self.outbox.put({"type": "error", "terminal_id": terminal_id, "message": message})

    def register(self, children: Any, records: Any) -> None:
        return None

    def drain(self, limit: int = 32) -> list[dict[str, Any]]:
        try:
            return [self.outbox.get_nowait()]
        except queue.Empty:
            return []

    def apply(self, frame: dict[str, Any]) -> None:
        return None

    def close(self, children: Any | None = None, records: Any | None = None) -> None:
        return None
