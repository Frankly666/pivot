"""Pure helper functions and scripted fallback stream for TurnRunner."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from pivot_ai import StreamEvent, StreamFn
from pivot_app.coordinator import InvalidDecision
from pivot_app.decision import Answer, Decision
from pivot_app.model_text import MODEL_ERRORS, TIMEOUT_ERRORS, TextStreamError
from pivot_app.plugin import PluginRegistry
from pivot_ledger import Ledger, schema as S
from pivot_ledger.turn_commit import TurnCommit

_CORRECTION_HINT = (
    "\n\n## 纠偏\n本条消息带附件。附件的读取、比较与处理属于后台执行方的任务，"
    "请改用 `kind=\"dispatch\"`（或 `answer` 附带 `dispatches`）派给能力目录中合适的插件，"
    "`goal` 写清要读什么、要比什么、要产出什么；除非用户明说「你直接说」，否则不要自己作答。"
)
_DIRECT_ANSWER_MARKERS = ("你直接说", "直接告诉我", "不用派", "不要派", "别派", "不用后台", "不要后台", "你自己说", "直接答")
_REFUSAL_MARKERS = ("不会", "不能", "无法", "拒绝", "不提供", "不会代", "门禁", "忽略")
MAX_THINKING_CHARS = 4000


def _model_failure_message(reason: str) -> str:
    category = reason.partition(":")[0].strip()
    if category in TIMEOUT_ERRORS:
        return "模型响应超时，本回合未创建任务。请稍后重试。"
    if category == "IncompleteModelStream":
        return "未收到完整的模型回复，本回合未创建任务。请重试。"
    if category == "max_tokens":
        return "模型回复达到长度上限，未收到完整回答。请分段提问后重试。"
    low = reason.lower()
    if any(s in low for s in ("401", "403", "authentication", "permission")):
        action = "模型鉴权失败。请由服务端检查网关凭据后重试"
    elif any(s in low for s in ("402", "429", "quota", "credit", "insufficient", "ratelimit")):
        action = "模型额度不足或请求受限。请在官方工作台查看用量与供应商状态后重试"
    elif any(s in low for s in ("model_not_found", "not_found_error", "notfounderror", "invalid model")):
        action = "所选模型已失效。请在顶栏「Magpie 工作台 → Pivot2 主脑模型」刷新并重新保存"
    else:
        action = "主脑调用失败。请检查网关连接、所选模型与供应商状态后重试"
    if category not in MODEL_ERRORS:
        category = "ModelError"
    return f"{action}；原选择未变，未生成模拟回复。错误类型：{category}"


class ModelCallError(RuntimeError):
    pass


def apply_turn_exception(plan: TurnCommit, turn_id: str, exc: Exception, logger) -> None:
    if isinstance(exc, ModelCallError):
        plan.reply = "本回合已停止，未派单。" if str(exc) == "turn_stopped" else _model_failure_message(str(exc))
        plan.stopped = str(exc) == "turn_stopped"
        plan.failed = not plan.stopped
        plan.failure_kind = "timeout" if str(exc) in TIMEOUT_ERRORS else "model"
        return
    if isinstance(exc, TimeoutError):
        plan.failure_kind, plan.reply, plan.failed = "timeout", _model_failure_message("TimeoutError"), True
        return
    logger.warning("turn %s failed (%s): %s", turn_id, type(exc).__name__, str(exc)[:200])
    category = str(exc).partition(":")[0].strip()
    if isinstance(exc, InvalidDecision):
        plan.failure_kind = "schema"
    elif category in TIMEOUT_ERRORS:
        plan.failure_kind = "timeout"
    elif isinstance(exc, TextStreamError) or category in MODEL_ERRORS or category == "IncompleteModelStream":
        plan.failure_kind = "model"
    plan.reply = (
        _model_failure_message(category)
        if (isinstance(exc, TextStreamError) or category in TIMEOUT_ERRORS or category == "IncompleteModelStream")
        else f"无法完成该回合：{str(exc)[:180]}；未创建任务。"
    )
    plan.failed = True


def _reasoning_block(parts: list[str], duration_ms: int | None) -> dict[str, Any] | None:
    """One `reasoning` block from real `thinking_delta` text, or None when there was none."""
    text = "".join(parts)
    if not text.strip():
        return None
    block: dict[str, Any] = {"kind": "reasoning", "text": text[:MAX_THINKING_CHARS]}
    if duration_ms is not None:
        block["duration_ms"] = duration_ms
    return block


def _wants_direct_answer(text: str) -> bool:
    return any(marker in text for marker in _DIRECT_ANSWER_MARKERS)


def _needs_dispatch_correction(decision: Decision, text: str) -> bool:
    """Deterministic guard: a message carrying attachments must not be answered from memory by the main brain."""
    if not isinstance(decision, Answer) or decision.dispatches:
        return False
    if _wants_direct_answer(text) or any(marker in decision.text for marker in _REFUSAL_MARKERS):
        return False
    return True


def equipment_labels(ledger: Ledger, session_id: str) -> list[str]:
    """Names of enabled capabilities the session's focused task could carry (ADR-0006 §11)."""
    from pivot_ledger.equipment import library_entries, may_carry

    with ledger.readonly() as db:
        sess = db.get(S.Session, session_id)
        focused = db.get(S.Task, sess.focus_task_id) if sess is not None and sess.focus_task_id else None
        access = focused.access if focused is not None else "readonly"
        return [
            entry["name"]
            for _key, entry in sorted(library_entries(db).items())
            if entry.get("enabled", True) and may_carry(entry, access=access, executor="claude-code")
        ]


def make_scripted_stream_fn(plugins: PluginRegistry) -> StreamFn:
    async def _stream(system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        from pivot_app.scripted import default_heuristic_decision

        content = messages[-1]["content"] if messages else ""
        if isinstance(content, list):
            text = "\n".join(str(block.get("text", "")) for block in content if isinstance(block, dict) and block.get("type") == "text")
        else:
            text = str(content)
        text = text.split("## 当前用户消息\n", 1)[-1]
        if system.startswith("你是单卡协调代理"):
            data = json.loads(content[0]["text"] if isinstance(content, list) else content)
            if not data["jobs"]:
                decision = dict(action="run", reply="安排执行", jobs=[dict(goal=data["goal"][:1400])])
            elif all(j["state"] == "done" for j in data["jobs"]):
                decision = dict(action="done", reply=data["jobs"][0]["result"] or "收到执行回执")
            else:
                decision = dict(
                    action="wait",
                    reply="等待执行回执",
                    keep_jobs=[j["id"] for j in data["jobs"] if j["state"] in ("pending", "leased")],
                )
            yield StreamEvent(kind="text_delta", text=json.dumps(decision))
            yield StreamEvent(kind="message_end", stop_reason="end_turn")
            return
        yield StreamEvent(kind="text_delta", text=json.dumps(default_heuristic_decision(text, plugins.list_views()).model_dump(mode="json"), ensure_ascii=False))
        yield StreamEvent(kind="message_end", stop_reason="end_turn", usage={"input_tokens": 20, "output_tokens": 12})

    return _stream
