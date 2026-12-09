"""Worker-side bypass interactive PTY (stdlib pty, outbound frames only).

Path B: same Job workspace + same per-job CLAUDE_CONFIG_DIR as `claude -p`,
a sibling interactive session. No attach to the live -p process.
"""

from __future__ import annotations

import os
import pty
import queue
import select
import shutil
import signal
import struct
import subprocess
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable

from pivot_worker.executors import readonly_tool_args, write_permission_args
from pivot_worker.guardrails import apply_git_boundary_config, ensure_boundary_guard_shims, strip_control_plane_secrets
from pivot_worker.procguard import JobChild, kill_group_if_ours, spawn_terminal_contained, start_guardian, stop_guardian
from pivot_worker.workspace import prepare_workspace

_FRAME_LIMIT = 4096


def read_session_id(config_dir: Path) -> str | None:
    """Session id persisted by the -p adapter's `system/init` parse."""
    path = Path(config_dir) / "session_id"
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return raw if raw and all(ch.isalnum() or ch in "-_" for ch in raw) and len(raw) <= 128 else None


def terminal_env(config_dir: Path, state_dir: Path, access: str, readonly_only: bool) -> dict[str, str]:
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
    claude = binary or shutil.which("claude") or "claude"
    cmd = [claude]
    if session_id:
        cmd.extend(["--resume", session_id])
    # Same argv boundary as `-p` (allow-list + no permission prompts), so an interactive
    # session cannot answer its own prompt or `!` shell into a write tool.
    cmd.extend(readonly_tool_args(access, readonly_only))
    # A non-readonly takeover gets write permission in its job workspace (mirrors `-p`);
    # the readonly argv above is never touched.
    if not readonly_only:
        cmd.extend(write_permission_args(access))
    return cmd


class TerminalPTY:
    """One bypass PTY, registered as a JobChild so every containment layer applies."""

    def __init__(self, command: dict[str, Any], state_dir: Path, *, cmd: list[str] | None = None) -> None:
        self.command = command
        self.terminal_id = str(command.get("terminal_id") or "")
        self.job_id = str(command.get("job_id") or "")
        job = {"job_id": self.job_id}
        self.workspace = prepare_workspace(job, state_dir)
        self.config_dir = state_dir / "configs" / self.job_id
        self.session_id = str(command.get("claude_session_id") or "") or read_session_id(self.config_dir)
        env = terminal_env(self.config_dir, state_dir, str(command.get("access") or "readonly"), bool(command.get("readonly_only")))
        command_line = cmd or build_interactive_cmd(str(command.get("access") or "readonly"), bool(command.get("readonly_only")), self.session_id)
        self.master_fd, self.proc, self.child = self._open(command_line, env)
        self.outbox: queue.Queue[dict[str, Any]] = queue.Queue()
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
        child = JobChild(job_id=f"{self.job_id}-term-{self.terminal_id}", pgid=proc.pid, marker=Path(cmd[0]).name, workspace=str(self.workspace))
        start_guardian(child)
        return master, proc, child

    def register(self, children: Any, records: Any) -> None:
        children.add(self.child)
        records.write(self.child)

    def _read_loop(self) -> None:
        try:
            while not self._stop.is_set():
                ready, _, _ = select.select([self.master_fd], [], [], 0.1)
                if not ready:
                    continue
                try:
                    raw = os.read(self.master_fd, _FRAME_LIMIT)
                except OSError:
                    break
                if not raw:
                    break
                self.outbox.put({"type": "output", "terminal_id": self.terminal_id, "data": raw.decode("utf-8", "replace")})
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
                self.terminals[tid] = _FailedTerminal(tid, f"终端无法启动：{type(exc).__name__}")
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
        self.outbox: queue.Queue[dict[str, Any]] = queue.Queue()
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
