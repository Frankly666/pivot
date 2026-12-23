"""Worker host runtime helpers: startup failure mapping, event framing, stdout pumping, and lease heartbeat."""

from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pivot_worker.executors import ExecutorAdapter, fold_line
from pivot_worker.watchdog import WatchdogMonitor

_END = object()
_POLL_S = 0.2
_MAX_SEND_FAILURES = 3
_GOAL_BOILERPLATE = re.compile(
    r"^\s*(?:【[^】]{0,40}只读[^】]{0,40}】|只读任务[^。\n]*[。]?\s*|严禁修改[^。\n]*[。]?\s*|禁止修改[^。\n]*[。]?\s*|项目根\s*[:：]\s*[^\s。；]+[。；\s]*)+"
)


def _startup_failure(exc: Exception) -> tuple[str, str, str]:
    """Map startup failures to stable, safe user-facing receipt fields."""
    from pivot_worker.references import SourceHandoffError

    if isinstance(exc, SourceHandoffError):
        labels = {
            "source_report_invalid": ("来源报告无效", "已校验的来源报告格式或摘要不合法。"),
            "source_report_unavailable": ("来源报告不可用", "已校验的来源报告当前无法读取。"),
            "source_report_empty": ("来源报告为空", "来源报告没有可核对的正文。"),
            "source_report_too_large": ("来源报告过大", "来源报告超过当前执行器可安全交接的范围。"),
        }
        if exc.code in labels:
            headline, summary = labels[exc.code]
            return headline, summary, exc.code
        return "执行器无法启动", "执行器未能启动，未执行任何动作。", "executor_unavailable"
    text = str(exc)
    if "no matching executor capability" in text:
        return "缺少匹配执行器", "本机没有可用的匹配执行器。", "executor_missing"
    if "managed Worker needs the dispatched gateway model id" in text:
        return "模型参数无效", "托管执行器缺少有效的网关模型标识。", "model_invalid"
    if "Magpie authorization" in text:
        return "网关认证缺失", "托管执行器缺少网关认证。", "gateway_auth_missing"
    if "input-only" in text or "input_only" in text:
        return "输入隔离不可用", "该任务不符合只读输入隔离要求。", "input_isolation_unavailable"
    if "reference paths" in text or "job envelope" in text:
        return "任务信封无效", "任务信封包含不允许的内部路径字段。", "invalid_job_envelope"
    if "attachment" in text:
        return "附件交接不支持", "所选执行器不支持该附件交接。", "attachment_unsupported"
    return "执行器无法启动", "执行器未能启动，未执行任何动作。", "executor_unavailable"


def _report_title(report: str, goal: str) -> str:
    for line in report.splitlines()[:20]:
        raw = line.strip()
        if not raw.startswith("#"):
            continue
        heading = re.sub(r"^#+\s*", "", raw)
        heading = re.sub(r"^(?:只读)?(?:排查|核查|分析|检查)?报告\s*[:：]\s*", "", heading).strip()
        heading = re.sub(r"[\\/:*?\"<>|]+", "-", heading).strip(" -.")
        if len(heading) >= 4:
            return f"{heading[:36]}.md"
    cleaned = _GOAL_BOILERPLATE.sub("", goal).strip()
    cleaned = re.sub(r"[\\/:*?\"<>|]+", "-", fold_line(cleaned, 36)).strip(" -.")
    return f"{cleaned or 'report'}.md"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_event(
    job: dict[str, Any],
    kind: str,
    summary: str,
    detail: dict[str, Any],
    *,
    question: str | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    return {
        "schema": "pivot.worker-event/v2",
        "event_id": f"evt_{uuid.uuid4().hex[:14]}",
        "job_id": job["job_id"],
        "fencing_token": job["fencing_token"],
        "kind": kind,
        "occurred_at": _iso_now(),
        "summary": summary[:200],
        "detail": {k: v for k, v in detail.items() if k != "session_id"},
        "session_id": session_id,
        "question": question,
        "artifacts": artifacts or [],
    }


def _is_refused(ack: dict[str, Any]) -> bool:
    """The control plane no longer accepts this execution: an explicit cancel or any terminal rejection."""
    return bool(ack.get("cancel")) or str(ack.get("status") or "").startswith("rejected_")


def _pump_output(
    adapter: ExecutorAdapter,
    proc: subprocess.Popen[str],
    outbox: queue.Queue[Any],
    on_session: Callable[[str], None] | None = None,
) -> None:
    """Read the executor stream off the main loop so heartbeats never depend on stdout."""
    try:
        assert proc.stdout is not None
        for parsed in adapter.parse(iter(proc.stdout.readline, "")):
            if on_session is not None and parsed.session_id:
                on_session(parsed.session_id)
            outbox.put(parsed)
    except Exception as exc:  # noqa: BLE001 - a broken parser is a missing receipt, never a success
        outbox.put(("parse_error", repr(exc)[:120]))
    finally:
        outbox.put(_END)


def _reap(proc: subprocess.Popen[str], adapter: ExecutorAdapter) -> int:
    try:
        return int(proc.wait(timeout=10))
    except subprocess.TimeoutExpired:
        adapter.cancel(proc)
        return int(proc.wait(timeout=10))


def _verified_final_workspace(child: Any, job: dict[str, Any]) -> Path | None:
    if not (child and job.get("git_snapshot_paths")):
        return None
    try:
        os.killpg(child.pgid, 0)
    except ProcessLookupError:
        return Path(child.workspace)
    except OSError:
        return None
    return None


class _Heartbeat(threading.Thread):
    """Lease renewal and watchdog signals that never wait for the executor's stdout."""

    def __init__(
        self,
        send: Callable[..., dict[str, Any]],
        adapter: ExecutorAdapter,
        proc: subprocess.Popen[str],
        watchdog: WatchdogMonitor,
        interval_s: float,
        lock: threading.Lock,
    ) -> None:
        super().__init__(daemon=True, name="pivot-worker-heartbeat")
        self._send, self._adapter, self._proc, self._watchdog = send, adapter, proc, watchdog
        self._interval_s, self._lock = interval_s, lock
        self._stopping = threading.Event()
        self._failures = 0
        self._epoch, self._warned = watchdog.last_output_at, False
        self.halt = threading.Event()
        self.refusal: dict[str, Any] = {}

    def stop(self) -> None:
        self._stopping.set()
        self.join(timeout=5.0)

    def run(self) -> None:
        while not self._stopping.wait(self._interval_s) and self._tick():
            pass

    def _signals(self) -> list[dict[str, Any]]:
        acks = [self._send("heartbeat", "心跳", {"headline": "心跳", "points": [], "risks": []})]
        if _is_refused(acks[0]) or self._proc.poll() is not None:
            return acks
        if self._watchdog.last_output_at != self._epoch:
            self._epoch, self._warned = self._watchdog.last_output_at, False
        warn = self._watchdog.check_silence()
        if warn and (not self._warned or warn.endswith("hard_limit")):
            self._warned = True
            acks.append(self._send("progress", warn, {"headline": warn, "points": list(self._watchdog.recent_summaries), "risks": [warn]}))
        return acks

    def _tick(self) -> bool:
        try:
            refused = next((a for a in self._signals() if _is_refused(a)), None)
        except Exception:  # noqa: BLE001 - an unreachable control plane cannot renew the lease
            self._failures += 1
            if self._failures < _MAX_SEND_FAILURES:
                return True
            self.refusal = {"status": "control_plane_unreachable", "cancel": False, "commands": []}
        else:
            self._failures = 0
            if refused is None:
                return True
            self.refusal = refused
        self.halt.set()
        with self._lock:
            if self._proc.poll() is None:
                self._adapter.cancel(self._proc)
        return False
