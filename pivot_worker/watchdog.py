"""Cheap local signals, bounded traces. Only the ledger may decide to stop work."""
import time
from collections import deque
from dataclasses import dataclass, field
from os.path import abspath
from pathlib import Path, PurePosixPath


def oscillating(rows):
    return any(len(rows)>=n*3 and rows[-3*n:]==rows[-n:]*3 and len(set(rows[-n:]))>1 for n in (2,3))


def scope_changed(detail):
    path = PurePosixPath(detail.get('path') or '.')
    return path.is_absolute() or '..' in path.parts or (detail.get('changed_files') or 0)>60


READONLY_TOOLS = frozenset({'Read', 'Glob', 'Grep', 'LS'})
WRITE_TOOLS = frozenset({'Write', 'Edit', 'NotebookEdit', 'MultiEdit'})

RULES = {'oscillation': lambda rows, detail: oscillating(rows)}


@dataclass
class WatchdogMonitor:
    silence_timeout_s: float = 120.0
    repeat_threshold: int = 5
    last_output_at: float = field(default_factory=time.monotonic)
    recent_summaries: deque[str] = field(default_factory=lambda: deque(maxlen=10))
    recent_signatures: deque[str] = field(default_factory=lambda: deque(maxlen=10))
    started: float = field(default_factory=time.monotonic)
    steps: int = 0
    limit_s: int = 1800
    cooldown: int = 0
    paused: bool = False
    workspace: str = ''
    attachment_files: tuple[Path, ...] = ()
    reference_files: tuple[Path, ...] = ()
    allow_readonly_paths: bool = False
    protected_roots: tuple[Path, ...] = ()
    last_scope_reason: str | None = None
    last_scope_path: str | None = None

    def _in_protected_root(self, candidate):
        if not self.protected_roots:
            return False
        try:
            resolved = candidate.resolve(strict=False)
            return any(resolved == root or resolved.is_relative_to(root)
                       for root in (r.resolve(strict=False) for r in self.protected_roots))
        except (OSError, RuntimeError, ValueError):
            return True

    def _bound_attachment_path(self, detail):
        allowed = self.attachment_files + self.reference_files
        if allowed and detail.get('path'):
            candidate = Path(self.workspace) / detail['path']
            if Path(abspath(candidate)) in allowed:
                return candidate
        return None

    @staticmethod
    def _is_materialized_file(candidate):
        try:
            # Match the exact file installed for this job, not a directory, basename or symlink alias.
            resolved = candidate.resolve(strict=True)
            return resolved == Path(abspath(candidate)) and resolved.is_file()
        except (OSError, RuntimeError):
            return False

    def record_output(self, summary, detail=None, *, tool_name=None, step_key=None):
        self.last_output_at = time.monotonic()
        self.steps += 1
        self.recent_summaries.append(summary[:96])
        self.recent_signatures.append(step_key or summary[:96])
        rows = list(self.recent_signatures)
        if self.steps>=120 or time.monotonic()-self.started>=self.limit_s:
            return 'watchdog:hard_limit'
        detail = detail or {}
        attachment = self._bound_attachment_path(detail)
        candidate = (Path(self.workspace) / detail['path']) if self.workspace and detail.get('path') else (Path(detail['path']) if detail.get('path') else None)
        if attachment is not None and tool_name == 'Read' and self._is_materialized_file(attachment):
            detail = {**detail, 'path': None}  # only exempt the path; keep other signals
        elif self.workspace and detail.get('path') and attachment is None:
            try:
                path = candidate.resolve().relative_to(Path(self.workspace).resolve())
                detail = {**detail, 'path': str(path)}
            except (ValueError, OSError, RuntimeError):
                if self.allow_readonly_paths and tool_name in READONLY_TOOLS and not self._in_protected_root(candidate):
                    detail = {**detail, 'path': None}
        elif self.allow_readonly_paths and tool_name in READONLY_TOOLS and detail.get('path') and attachment is None and not self._in_protected_root(candidate):
            detail = {**detail, 'path': None}
        scope_reason = None
        scope_path = None
        if (detail.get('changed_files') or 0) > 60:
            scope_reason = 'too_many_changed_files'
        elif scope_changed(detail):
            scope_path = str(detail.get('path') or '')
            if tool_name in WRITE_TOOLS:
                scope_reason = 'write_outside_workspace'
            elif attachment is not None or (candidate is not None and self._in_protected_root(candidate)):
                scope_reason = 'protected_path'
            else:
                scope_reason = 'outside_workspace'
        urgent_scope = scope_reason in ('write_outside_workspace', 'protected_path') or (
            scope_reason == 'outside_workspace' and not self.allow_readonly_paths and scope_path != self.last_scope_path
        )
        if self.steps < self.cooldown and not urgent_scope:
            return None
        signal = 'scope' if scope_reason else next((k for k, rule in RULES.items() if rule(rows, detail)), None)
        if len(rows)>=self.repeat_threshold and len(set(rows[-self.repeat_threshold:]))==1:
            signal = 'repeated_output_loop'
        if not signal and self.steps%15==0:
            signal = 'checkpoint'
        if signal:
            self.cooldown = self.steps+8
            self.last_scope_reason = scope_reason if signal == 'scope' else None
            self.last_scope_path = scope_path if signal == 'scope' else None
            return 'watchdog:'+signal
        self.last_scope_reason = None

    def check_silence(self):
        if self.paused:
            return None
        if time.monotonic()-self.started>=self.limit_s:
            return 'watchdog:hard_limit'
        tail = self.recent_summaries[-1].lower() if self.recent_summaries else ''
        grace = 3 if any(s in tail for s in ('build','test','编译','测试')) else 1
        if time.monotonic()-self.last_output_at>self.silence_timeout_s*grace:
            return 'watchdog:silence_timeout'
