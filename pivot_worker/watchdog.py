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


RULES = {'scope':lambda rows,detail:scope_changed(detail),
         'oscillation':lambda rows,detail:oscillating(rows)}


@dataclass
class WatchdogMonitor:
    silence_timeout_s: float = 120.0
    repeat_threshold: int = 5
    last_output_at: float = field(default_factory=time.monotonic)
    recent_summaries: deque[str] = field(default_factory=lambda: deque(maxlen=10))
    started: float = field(default_factory=time.monotonic)
    steps: int = 0
    limit_s: int = 1800
    cooldown: int = 0
    paused: bool = False
    workspace: str = ''
    attachment_files: tuple[Path, ...] = ()

    def _bound_attachment_path(self, detail):
        if self.attachment_files and detail.get('path'):
            candidate = Path(self.workspace) / detail['path']
            if Path(abspath(candidate)) in self.attachment_files:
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

    def record_output(self, summary, detail=None, *, tool_name=None):
        self.last_output_at = time.monotonic()
        self.steps += 1
        self.recent_summaries.append(summary[:96])
        rows = list(self.recent_summaries)
        if self.steps>=120 or time.monotonic()-self.started>=self.limit_s:
            return 'watchdog:hard_limit'
        detail = detail or {}
        attachment = self._bound_attachment_path(detail)
        if attachment is not None and tool_name == 'Read' and self._is_materialized_file(attachment):
            detail = {**detail, 'path': None}  # only exempt the path; keep other signals
        if self.steps<self.cooldown and not scope_changed(detail):
            return None
        if self.workspace and detail.get('path') and attachment is None:
            try:
                path = (Path(self.workspace)/detail['path']).resolve().relative_to(Path(self.workspace).resolve())
                detail = {**detail,'path':str(path)}
            except (ValueError, OSError, RuntimeError):
                pass
        signal = next((k for k,rule in RULES.items() if rule(rows,detail)),None)
        if len(rows)>=self.repeat_threshold and len(set(rows[-self.repeat_threshold:]))==1:
            signal = 'repeated_output_loop'
        if not signal and self.steps%15==0:
            signal = 'checkpoint'
        if signal:
            self.cooldown = self.steps+8
            return 'watchdog:'+signal

    def check_silence(self):
        if self.paused:
            return None
        if time.monotonic()-self.started>=self.limit_s:
            return 'watchdog:hard_limit'
        tail = self.recent_summaries[-1].lower() if self.recent_summaries else ''
        grace = 3 if any(s in tail for s in ('build','test','编译','测试')) else 1
        if time.monotonic()-self.last_output_at>self.silence_timeout_s*grace:
            return 'watchdog:silence_timeout'
