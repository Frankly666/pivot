"""Worker watchdog signals (report-only; server decides kill/abort)."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field


@dataclass
class WatchdogMonitor:
    silence_timeout_s: float = 120.0
    repeat_threshold: int = 5
    last_output_at: float = field(default_factory=time.monotonic)
    recent_summaries: deque[str] = field(default_factory=lambda: deque(maxlen=10))

    def record_output(self, summary: str) -> str | None:
        self.last_output_at = time.monotonic()
        self.recent_summaries.append(summary)
        if len(self.recent_summaries) >= self.repeat_threshold:
            tail = list(self.recent_summaries)[-self.repeat_threshold :]
            if len(set(tail)) == 1:
                return "watchdog:repeated_output_loop"
        return None

    def check_silence(self) -> str | None:
        if time.monotonic() - self.last_output_at > self.silence_timeout_s:
            return "watchdog:silence_timeout"
        return None
