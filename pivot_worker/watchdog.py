import time
from collections import deque
from os.path import abspath
from pathlib import Path, PurePosixPath

def oscillating(rows):
    return any(len(rows) >= n * 3 and rows[-3 * n:] == rows[-n:] * 3 and len(set(rows[-n:])) > 1 for n in (2, 3))
def scope_changed(detail):
    path = PurePosixPath(detail.get('path') or '.')
    return path.is_absolute() or '..' in path.parts or (detail.get('changed_files') or 0) > 60
READONLY_TOOLS = frozenset({'Read', 'Glob', 'Grep', 'LS'})
WRITE_TOOLS = frozenset({'Write', 'Edit', 'NotebookEdit', 'MultiEdit'})
RULES = {'oscillation': lambda rows, detail: oscillating(rows)}
class WatchdogMonitor:
    def __init__(self, silence_timeout_s: float = 120.0, repeat_threshold: int = 5, last_output_at=None, recent_summaries=None, recent_signatures=None, started=None, steps: int = 0, limit_s: int = 1800, cooldown: int = 0, paused: bool = False, workspace: str = '', attachment_files=(), reference_files=(), allow_readonly_paths: bool = False, protected_roots=(), last_scope_reason=None, last_scope_path=None) -> None:
        self.__dict__.update(silence_timeout_s=silence_timeout_s, repeat_threshold=repeat_threshold, last_output_at=time.monotonic() if last_output_at is None else last_output_at, started=time.monotonic() if started is None else started, recent_summaries=recent_summaries or deque(maxlen=10), recent_signatures=recent_signatures or deque(maxlen=10), steps=steps, limit_s=limit_s, cooldown=cooldown, paused=paused, workspace=workspace, attachment_files=attachment_files, reference_files=reference_files, allow_readonly_paths=allow_readonly_paths, protected_roots=protected_roots, last_scope_reason=last_scope_reason, last_scope_path=last_scope_path)
    def _in_protected_root(self, candidate):
        if not self.protected_roots: return False
        try:
            resolved = candidate.resolve(strict=False)
            return any(resolved == root or resolved.is_relative_to(root) for root in (r.resolve(strict=False) for r in self.protected_roots))
        except (OSError, RuntimeError, ValueError):
            return True
    def _bound_attachment_path(self, detail):
        allowed = self.attachment_files + self.reference_files
        candidate = Path(self.workspace) / detail['path'] if detail.get('path') else None
        return candidate if allowed and candidate and Path(abspath(candidate)) in allowed else None
    @staticmethod
    def _is_materialized_file(candidate):
        try:
            resolved = candidate.resolve(strict=True)
            return resolved == Path(abspath(candidate)) and resolved.is_file()
        except (OSError, RuntimeError):
            return False
    def _normalise_path(self, detail, attachment, candidate, tool_name):
        if attachment is not None and tool_name == 'Read' and self._is_materialized_file(attachment): return {**detail, 'path': None}
        if not (self.workspace and detail.get('path')): return detail
        if attachment is None:
            try:
                return {**detail, 'path': str(candidate.resolve().relative_to(Path(self.workspace).resolve()))}
            except (ValueError, OSError, RuntimeError):
                pass
        return ({**detail, 'path': None} if self.allow_readonly_paths and tool_name in READONLY_TOOLS and attachment is None and not self._in_protected_root(candidate) else detail)
    def _finish(self, signal, reason, path):
        self.cooldown = self.steps + 8
        self.last_scope_reason, self.last_scope_path = (reason if signal == 'scope' else None), (path if signal == 'scope' else None)
        return 'watchdog:' + signal
    def record_output(self, summary, detail=None, *, tool_name=None, step_key=None):
        self.last_output_at, self.steps, detail = time.monotonic(), self.steps + 1, detail or {}
        self.recent_summaries.append(summary[:96]), self.recent_signatures.append(step_key or summary[:96])
        rows = list(self.recent_signatures)
        if self.steps >= 120 or time.monotonic() - self.started >= self.limit_s: return 'watchdog:hard_limit'
        attachment = self._bound_attachment_path(detail)
        candidate = Path(self.workspace) / detail['path'] if self.workspace and detail.get('path') else Path(detail['path']) if detail.get('path') else None
        detail = self._normalise_path(detail, attachment, candidate, tool_name)
        scope_path = str(detail.get('path') or '')
        scope_reason = ('too_many_changed_files' if (detail.get('changed_files') or 0) > 60 else
                        'write_outside_workspace' if scope_changed(detail) and tool_name in WRITE_TOOLS else
                        'protected_path' if scope_changed(detail) and (attachment is not None or (candidate is not None and self._in_protected_root(candidate))) else
                        'outside_workspace' if scope_changed(detail) else None)
        urgent = scope_reason in ('write_outside_workspace', 'protected_path') or scope_reason == 'outside_workspace' and not self.allow_readonly_paths and scope_path != self.last_scope_path
        if self.steps < self.cooldown and not urgent: return None
        signal = 'scope' if scope_reason else 'oscillation' if oscillating(rows) else None
        if len(rows) >= self.repeat_threshold and len(set(rows[-self.repeat_threshold:])) == 1: signal = 'repeated_output_loop'
        if not signal and self.steps % 15 == 0: signal = 'checkpoint'
        if signal: return self._finish(signal, scope_reason, scope_path)
        self.last_scope_reason = None
    def check_silence(self):
        if self.paused: return None
        elapsed = time.monotonic() - self.started
        if elapsed >= self.limit_s: return 'watchdog:hard_limit'
        tail = self.recent_summaries[-1].lower() if self.recent_summaries else ''
        grace = 3 if any(s in tail for s in ('build', 'test', '编译', '测试')) else 1
        if time.monotonic() - self.last_output_at > self.silence_timeout_s * grace: return 'watchdog:silence_timeout'
