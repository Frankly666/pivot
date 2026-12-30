from __future__ import annotations
import codecs, json, os, pty, queue, re, select, shutil, signal, struct, subprocess, sys, threading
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
    path = Path(config_dir) / "session_id"
    try:
        valid = path.is_file() and path.resolve() == path.absolute() and path.stat().st_size <= 130
        raw = path.read_text(encoding="utf-8").strip() if valid else ""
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
        elif mutate(data):
            _write_private(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError) as exc:
        print(f"terminal claude state update skipped: {path.name} ({type(exc).__name__})", flush=True)
def _patch_state(data: dict[str, Any], workspace: Path, trust: bool) -> bool:
    changed = data.get("hasCompletedOnboarding") is not True
    data["hasCompletedOnboarding"] = True
    if trust:
        key = str(workspace.resolve())
        projects = data.setdefault("projects", {})
        if not isinstance(projects, dict):
            projects = {}
            data["projects"] = projects
            changed = True
        entry = projects.setdefault(key, {})
        if not isinstance(entry, dict):
            entry = {}
            projects[key] = entry
            changed = True
        changed |= entry.get("hasTrustDialogAccepted") is not True
        entry["hasTrustDialogAccepted"] = True
    return changed
def _patch_theme(data: dict[str, Any]) -> bool:
    if "theme" in data:
        return False
    data["theme"] = "auto"
    return True
def ensure_claude_onboarding_skipped(config_dir: Path, workspace: Path, *, trust_workspace: bool = False) -> None:
    if config_dir.is_symlink() or not config_dir.is_dir():
        return
    _update_json_file(config_dir / ".claude.json", lambda data: _patch_state(data, workspace, trust_workspace))
    settings = config_dir / "settings.json"
    if settings.exists():
        _update_json_file(settings, _patch_theme)
def terminal_env(config_dir: Path, state_dir: Path, access: str, readonly_only: bool) -> dict[str, str]:
    readonly = readonly_only and (config_dir / "settings.json").is_file()
    env = {"HOME": str(state_dir / "home"), "PATH": os.defpath, "LANG": "C.UTF-8"} if readonly else dict(os.environ)
    if not readonly:
        strip_control_plane_secrets(env)
    guard = ensure_boundary_guard_shims(state_dir / "guard_bin")
    env.update(PATH=f"{guard}:{env.get('PATH', '')}", CLAUDE_CONFIG_DIR=str(config_dir), TERM="xterm-256color")
    apply_git_boundary_config(env, external_approved=access == "external" and not readonly_only)
    return env
def build_interactive_cmd(access: str, readonly_only: bool, session_id: str | None, binary: str = "") -> list[str]:
    fallback = Path.home() / ".local" / "bin" / "claude"
    claude = binary or shutil.which("claude") or (str(fallback) if fallback.is_file() else "claude")
    return [claude, *(["--resume", session_id] if session_id else []), *readonly_tool_args(access, readonly_only)]
class TerminalPTY:
    def __init__(self, command: dict[str, Any], state_dir: Path, *, cmd: list[str] | None = None) -> None:
        self.command, self.terminal_id, self.job_id = command, str(command.get("terminal_id") or ""), str(command.get("job_id") or "")
        if command.get("mode") == "resume" and (not _LOCAL_ID.fullmatch(self.job_id) or not command.get("workspace_path")):
            raise PermissionError("resume unavailable")
        self.workspace = ( Path(command["workspace_path"]).resolve() if command.get("workspace_path") else prepare_workspace({"job_id": self.job_id}, state_dir)
        )
        if self.workspace not in {(state_dir / folder / self.job_id).absolute() for folder in ("scratch", "worktrees")} or not self.workspace.is_dir():
            raise ValueError("workspace unavailable")
        self.config_dir = state_dir / "configs" / self.job_id
        self.session_id, env, line = self._command(command, state_dir, cmd)
        self.master_fd, self.proc, self.child = self._open(line, env)
        self.outbox, self._stop = queue.Queue(maxsize=256), threading.Event()
        self._pump = threading.Thread(target=self._read_loop, daemon=True, name=f"pivot-pty-{self.terminal_id[:12]}")
        self._pump.start()
    def _command(self, command: dict[str, Any], state_dir: Path, cmd: list[str] | None):
        writable = not command.get("readonly_only") and command.get("access") == "worktree" and command.get("mode") == "pause"
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.workspace), "TERM": "xterm-256color", "LANG": "C.UTF-8", "HISTFILE": "/dev/null", "PS1": "\\w $ "}
        if command.get("mode") != "resume":
            if cmd is None and sys.platform == "darwin":
                raise PermissionError("darwin shell disabled")
            return None, env, cmd or [sys.executable, "-I", "-B", str(Path(__file__).with_name("shell.py")), "write" if writable else "read"]
        session = read_session_id(self.config_dir)
        access, readonly, recorded = str(command.get("access") or ""), bool(command.get("readonly_only")), command.get("claude_session_id")
        if not session or not ((access == "worktree" and not readonly) or access == "readonly") or (recorded is not None and recorded != session):
            raise PermissionError("resume unavailable")
        ensure_claude_onboarding_skipped(self.config_dir, self.workspace, trust_workspace=access == "readonly")
        line, model = build_interactive_cmd(access, readonly, session), str(command.get("model") or "")
        if model and _MODEL_ID.fullmatch(model):
            line.extend(["--model", model])
        return session, terminal_env(self.config_dir, state_dir, access, readonly), line
    def _open(self, cmd: list[str], env: dict[str, str]) -> tuple[int, subprocess.Popen[bytes], JobChild]:
        master, slave = pty.openpty()
        try:
            proc = spawn_terminal_contained(cmd, cwd=str(self.workspace), env=env, slave_fd=slave)
        except Exception:
            os.close(master)
            raise
        finally:
            os.close(slave)
        marker = "bash" if str(Path(__file__).with_name("shell.py")) in cmd else Path(cmd[0]).name
        child = JobChild(job_id=f"{self.job_id}-term-{self.terminal_id}", pgid=proc.pid, marker=marker, workspace=str(self.workspace))
        start_guardian(child)
        return master, proc, child
    def register(self, children: Any, records: Any) -> None:
        children.add(self.child)
        records.write(self.child)
    def _read_loop(self) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            while not self._stop.is_set():
                try:
                    ready, _, _ = select.select([self.master_fd], [], [], 0.1)
                    raw = os.read(self.master_fd, _FRAME_LIMIT) if ready else None
                except OSError:
                    break
                if raw is None:
                    continue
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
        out = []
        while len(out) < limit:
            try:
                out.append(self.outbox.get_nowait())
            except queue.Empty:
                break
        return out
    def close(self, children: Any | None = None, records: Any | None = None) -> None:
        self._stop.set()
        with suppress(OSError):
            os.close(self.master_fd)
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
    def __init__(self, state_dir: Path, children: Any, records: Any, *, runner: Callable[..., TerminalPTY] | None = None) -> None:
        self.state_dir, self.children, self.records = state_dir, children, records
        self._runner, self.terminals, self._acks = runner or TerminalPTY, {}, []
    def handle(self, command: dict[str, Any]) -> None:
        kind, payload = command.get("kind"), dict(command.get("payload") or {})
        tid = str(payload.get("terminal_id") or "")
        if kind == "close_terminal" and tid:
            self._close(tid)
        elif kind == "open_terminal" and tid and tid not in self.terminals:
            try:
                term = self._runner(payload, self.state_dir)
            except Exception as exc:  # noqa: BLE001
                reason = "无法确认或恢复此作业的 Claude Code 原会话，请查看执行记录。" if payload.get("mode") == "resume" else "终端无法启动：" + type(exc).__name__
                if str(exc) == "darwin shell disabled":
                    reason = "macOS 本机节点目前仅支持打开 Claude Code 会话，暂不支持独立 shell。"
                self.terminals[tid] = _FailedTerminal(tid, reason)
            else:
                term.register(self.children, self.records)
                self.terminals[tid] = term
    def _close(self, tid: str) -> None:
        term = self.terminals.pop(tid, None)
        if term is not None:
            term.close(self.children, self.records)
    def frames(self) -> list[dict[str, Any]]:
        out = []
        for tid, term in list(self.terminals.items()):
            got = term.drain()
            out.extend(got)
            if any(f.get("type") == "exit" for f in got) and not isinstance(term, _FailedTerminal):
                self._close(tid)
        return out
    def accept(self, frames: list[dict[str, Any]]) -> None:
        for frame in frames:
            tid = str(frame.get("terminal_id") or "")
            if (term := self.terminals.get(tid)) is not None:
                term.apply(frame)
            if frame.get("ack"):
                self._acks.append({"terminal_id": tid, "ack": frame["ack"], "seq": frame.get("seq")})
    def acks(self) -> list[dict[str, Any]]:
        out, self._acks = self._acks, []
        return out[:64]
    def close_all(self) -> None:
        for tid in list(self.terminals):
            self._close(tid)
class _FailedTerminal:
    def __init__(self, terminal_id: str, message: str) -> None:
        self.terminal_id, self.outbox = terminal_id, queue.Queue(maxsize=256)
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
