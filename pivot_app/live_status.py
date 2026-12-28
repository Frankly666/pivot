import logging
import time
from typing import Any

logger = logging.getLogger("pivot_app.live_status")


def _short(value: Any, limit: int = 28) -> str:
    flat = " ".join(str(value or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _fmt_range(offset: Any, length: Any) -> str:
    start, span = max(0, int(offset or 0)), max(0, int(length or 0))
    if span <= 0:
        return ""
    end = start + span
    return f"{start}–{end} B" if end < 1024 else f"{start // 1024}–{(end + 1023) // 1024} KB"


def describe_tool(tool_name: str, tool_input: dict[str, Any] | None, *, done: bool = False, failed: bool = False) -> tuple[str, str]:
    data = tool_input or {}
    if tool_name == "lookup":
        task_id = str(data.get("task_id") or "").strip()
        queries = [str(x).strip() for x in data.get("queries", ()) if str(x).strip()]
        query = str(data.get("query") or "").strip()
        target = (f"任务 {task_id}" if task_id else f"历史任务「{_short('、'.join(queries), 32)}」" if queries
                  else f"历史任务「{_short(query, 28)}」" if query else "最近任务")
        verb = "查询" if task_id else "搜索"
        return "search", f"{verb}{target}失败" if failed else f"已{verb}{target}" if done else f"正在{verb}{target}"
    if tool_name == "read_artifact_slice":
        span = _fmt_range(data.get("offset", 0), data.get("length", 4096))
        suffix = f"（{span}）" if span else ""
        return "read", f"读取报告片段{suffix}失败" if failed else f"已读取报告片段{suffix}" if done else f"正在读取报告片段{suffix}"
    safe = _short(tool_name, 24)
    return "command", f"执行 {safe} 失败" if failed else f"已完成 {safe}" if done else f"正在执行 {safe}"


class TurnStatusEmitter:
    def __init__(self, bus, session_id: str, channel: str, turn_id: str, *, task_id: str | None = None,
                 responding_label: str = "正在生成回复…") -> None:
        self._bus, self._session_id, self._channel, self._turn_id = bus, session_id, channel, turn_id
        self._task_id, self._responding_label = task_id, responding_label
        self._steps, self._started, self._inputs, self._thinking = [], {}, {}, []
        self._duration_ms, self._phase, self._last_think = None, "", 0.0

    def publish(self, phase: str, label: str, *, thinking_preview: str = "", force: bool = False) -> None:
        if self._bus is None or not hasattr(self._bus, "publish_turn_status"):
            return
        now = time.monotonic()
        if not force and phase == self._phase == "thinking" and now - self._last_think < 0.35:
            return
        self._phase, self._last_think = phase, now if phase == "thinking" else self._last_think
        payload = {"turn_id": self._turn_id, "task_id": self._task_id, "phase": phase, "label": label,
                   "steps": [dict(step) for step in self._steps]}
        if thinking_preview:
            payload["thinking"] = thinking_preview
        if self._duration_ms is not None:
            payload["thinking_duration_ms"] = self._duration_ms
        try:
            self._bus.publish_turn_status(self._session_id, self._channel, payload)
        except Exception:
            logger.warning("Failed to publish turn_status for %s", self._turn_id, exc_info=True)

    def on_live(self, ev) -> None:
        if ev.kind == "thinking_delta" and ev.text:
            self._thinking.append(ev.text)
            self.publish("thinking", "正在思考分析…", thinking_preview=" ".join("".join(self._thinking).split())[-240:])
        elif ev.kind == "thinking_duration" and ev.thinking_duration_ms is not None:
            self._duration_ms = ev.thinking_duration_ms
        elif ev.kind == "text_delta" and ev.text and self._phase != "responding":
            self.publish("responding", self._responding_label, force=True)

    def tool_start(self, ev) -> None:
        call_id = ev.tool_call_id or f"step_{len(self._steps) + 1}"
        tool_input = dict(ev.tool_input or {})
        self._started[call_id], self._inputs[call_id] = time.monotonic(), tool_input
        kind, label = describe_tool(ev.tool_name, tool_input)
        self._steps.append({"id": call_id, "tool": ev.tool_name, "kind": kind, "label": label, "status": "running"})
        self.publish("tool_running", label, force=True)

    def tool_end(self, ev) -> None:
        call_id, failed = ev.tool_call_id or "", bool(ev.result and ev.result.is_error)
        started, tool_input = self._started.pop(call_id, None), self._inputs.pop(call_id, None)
        elapsed = int((time.monotonic() - started) * 1000) if started is not None else None
        kind, label = describe_tool(ev.tool_name, tool_input, done=not failed, failed=failed)
        for step in self._steps:
            if step["id"] == call_id:
                step.update(kind=kind, label=label, status="error" if failed else "done")
                if elapsed is not None:
                    step["duration_ms"] = elapsed
                break
        self.publish("thinking", "正在整合结果…", force=True)
