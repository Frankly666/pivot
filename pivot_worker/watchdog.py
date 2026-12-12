"""Cheap local signals, bounded traces. Only the ledger may decide to stop work."""
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import PurePosixPath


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

    def record_output(self, summary, detail=None):
        self.last_output_at = time.monotonic()
        self.steps += 1
        self.recent_summaries.append(summary[:96])
        rows = list(self.recent_summaries)
        if self.steps>=120 or time.monotonic()-self.started>=self.limit_s:
            return 'watchdog:hard_limit'
        if self.steps<self.cooldown and not scope_changed(detail or {}):
            return None
        if self.workspace and detail and detail.get('path'):
            try:
                from pathlib import Path
                path = (Path(self.workspace)/detail['path']).resolve().relative_to(Path(self.workspace).resolve())
                detail = {**detail,'path':str(path)}
            except (ValueError,OSError):
                pass
        signal = next((k for k,rule in RULES.items() if rule(rows,detail or {})),None)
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
