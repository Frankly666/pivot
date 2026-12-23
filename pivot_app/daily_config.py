"""Codex-style read-only inspection and confirm-before-apply config proposals for local Daily chat."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from pivot_app.api.capabilities import _library
from pivot_app.api.executors import _profile_payload, detect_local
from pivot_app.capabilities import catalog as builtin_catalog
from pivot_app.daily_config_ops import ProposeInput, build_proposal, execute_proposal
from pivot_app.model_catalog import selected_model
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.equipment import capability_key
from pivot_ledger.memory import excerpt, memory, recent_history, summary_context
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import utcnow
from pivot_ledger.views import msg_to_view
from pivot_loop import Tool, ToolCtx, ToolResult, run_turn

PLAN_SYSTEM = (
    "你是 Pivot 对话配置助手（规划模式）。先调用 inspect_pivot_config 查看真实配置，"
    "再给出简洁、可执行的 Markdown 方案。规划模式只读分析，不生成变更卡片，也不要声称已修改配置或派发任务。"
)
AGENT_SYSTEM = (
    "你是 Pivot 对话配置助手（Agent 配置模式）。"
    "1. 先调用 inspect_pivot_config 查看真实状态，绝不猜测。"
    "2. 用户希望修改配置时，调用 propose_config_change 生成变更确认卡；调用后不会生效，用户点击「应用变更」才生效。"
    "3. 回答简洁清晰，不声称变更已生效或已派发任务。缺少必要信息时先提问或列出可选值。"
    "4. 面向用户说明时使用自然中文，禁止输出 enabled=true、local_detection.*.adapter=false 等内部字段名或英文键名。"
)
_TRACE_LABELS = {"models": "主脑模型与调度", "executors": "可用工具与本机检测", "workers": "已连接设备", "capabilities": "能力库与内置技能"}
_LOG = logging.getLogger(__name__)
_ACTION_LABELS = {
    "set_main_model": "切换主脑模型",
    "update_executor_profile": "更新执行器配置",
    "set_runtime_paused": "调整后台调度状态",
    "toggle_capability": "调整能力开关",
    "add_builtin_skill": "添加内置技能",
    "setup_local_worker": "接入本机只读工作机",
}


class InspectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    focus: Literal["all", "models", "executors", "workers", "capabilities"] = "all"


def daily_mode_of(message) -> str:
    for block in getattr(message, "blocks", None) or []:
        if isinstance(block, dict) and block.get("kind") == "daily_mode" and block.get("mode") in ("plan", "agent"):
            return block["mode"]
    return "chat"


def _config_snapshot(ctx: dict[str, Any], focus: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    ledger, catalog, plugins = ctx["ledger"], ctx["catalog"], ctx["plugins"]
    if focus in ("all", "models"):
        out["main_model"] = selected_model(ledger, ctx["settings"])
        out["model_catalog_state"] = catalog.current.state if catalog is not None else "unavailable"
        out["verified_models"] = [m.id for m in catalog.current.models][:40] if catalog is not None else []
        with ledger.readonly() as db:
            row = db.get(S.Setting, ("runtime", "paused"))
            out["paused"] = bool((row.value or {}).get("paused", False)) if row else False
    if focus in ("all", "executors"):
        detection = detect_local()
        can_manage = ctx["local_worker"] is not None and catalog is not None
        for name in detection:
            detection[name]["managed_setup"] = can_manage
        out["executors"], out["local_detection"] = _profile_payload(ledger)["profiles"], detection
    if focus in ("all", "workers"):
        now = utcnow()
        with ledger.readonly() as db:
            workers = list(db.scalars(select(S.Worker).order_by(S.Worker.last_seen_at.desc().nullslast())))
        out["workers"] = [{"name": w.name, "os": (w.labels or {}).get("os"), "readonly_only": bool((w.labels or {}).get("readonly_only")),
                           "paused": bool(w.paused), "revoked": bool(w.revoked),
                           "online": bool(not w.paused and not w.revoked and w.last_seen_at and (now - w.last_seen_at).total_seconds() <= 90),
                           "adapters": sorted(k.split(":", 1)[1] for k in (w.labels or {}) if k.startswith("executor:"))} for w in workers[:12]]
    if focus in ("all", "capabilities"):
        rows = _library(ledger)
        installed = {capability_key(str(rec.get("kind")), str(rec.get("slug"))) for _k, rec in rows}
        out["capabilities"] = [{"kind": rec.get("kind"), "slug": rec.get("slug"), "name": rec.get("name"),
                                "enabled": bool(rec.get("enabled", True)), "auto_attach": bool(rec.get("auto_attach", True)),
                                "access_tier": rec.get("access_tier", "readonly"), "executors": list(rec.get("executors") or [])} for _k, rec in rows[:40]]
        out["builtin_skills"] = [{"slug": e["slug"], "name": e["name"], "installed": capability_key("skill", e["slug"]) in installed}
                                 for e in (builtin_catalog(plugins) if plugins is not None else [])]
    return out


def _build_transcript(ctx: dict[str, Any], message) -> list[dict[str, Any]]:
    from pivot_app.message_input import load_message_content
    with ctx["ledger"].readonly() as db:
        memo = memory(db, message.session_id)
        history = recent_history(db, message.session_id, None, memo, limit=10)
        transcript = [{"role": m.role, "content": excerpt(m.text, 1200)} for m in history if m.text]
    if transcript and transcript[0]["role"] == "assistant":
        transcript.pop(0)
    summary = summary_context(memo)
    prompt = ("历史摘要：" + summary + "\n\n" if summary else "") + message.text
    content = load_message_content(ctx["ledger"], ctx["settings"], message, prompt, ctx["catalog"])
    return [*transcript, {"role": "user", "content": [*content.blocks, {"type": "text", "text": prompt}]}]


def _config_tools(ctx: dict[str, Any], mode: str, traces: list[dict[str, str]], proposals: list[dict[str, Any]]) -> list[Tool]:
    def _inspect(_ctx: ToolCtx, inp: InspectInput) -> ToolResult:
        traces.append({"tool": "inspect_pivot_config", "label": f"已检查{_TRACE_LABELS.get(inp.focus, '全部系统配置')}"})
        return ToolResult(json.dumps(_config_snapshot(ctx, inp.focus), ensure_ascii=False))

    def _propose(_ctx: ToolCtx, inp: ProposeInput) -> ToolResult:
        if len(proposals) >= 5:
            return ToolResult("单回合最多提议 5 项变更，请先让用户确认当前卡片。", is_error=True)
        proposal, err = build_proposal(ctx, inp)
        if err or proposal is None:
            return ToolResult(err or "无效提议", is_error=True)
        proposals.append(proposal)
        return ToolResult(json.dumps({"queued": True, "proposal_id": proposal["id"], "title": proposal["title"], "note": "尚未生效，需用户在卡片点击「应用变更」。"}, ensure_ascii=False))

    tools = [Tool(name="inspect_pivot_config", description="只读查看 Pivot 当前配置（主脑模型、执行器档案、工作机节点、能力库与内置技能）。", input_model=InspectInput, handler=_inspect, read_only=True)]
    if mode == "agent":
        tools.append(Tool(name="propose_config_change", description="提交一条可由用户点击确认的配置变更卡片；调用后不会生效。支持 set_main_model、update_executor_profile、set_runtime_paused、toggle_capability、add_builtin_skill、setup_local_worker。", input_model=ProposeInput, handler=_propose, read_only=True))
    return tools


def _tool_status_label(tool_name: str, tool_input: dict[str, Any] | None, *, done: bool = False, failed: bool = False) -> str:
    data = tool_input or {}
    if tool_name == "inspect_pivot_config":
        target = _TRACE_LABELS.get(str(data.get("focus") or "all"), "全部系统配置")
        if failed:
            return f"检查{target}失败"
        return f"已检查{target}" if done else f"正在检查{target}…"
    if tool_name == "propose_config_change":
        target = _ACTION_LABELS.get(str(data.get("action") or ""), "配置变更")
        if failed:
            return f"生成「{target}」确认卡失败"
        return f"已生成「{target}」确认卡" if done else f"正在生成「{target}」确认卡…"
    if failed:
        return f"执行 {tool_name} 失败"
    return f"已完成 {tool_name}" if done else f"正在执行 {tool_name}…"


class _DailyLiveEmitter:
    def __init__(self, bus, session_id: str, turn_id: str, mode: str) -> None:
        self._bus, self._sid, self._tid, self._mode = bus, session_id, turn_id, mode
        self.steps: list[dict[str, Any]] = []
        self.thinking: list[str] = []
        self.duration_ms: int | None = None
        self._inputs: dict[str, dict[str, Any]] = {}
        self._started: dict[str, float] = {}
        self._live_parts: list[str] = []
        self._last_text = 0.0
        self._last_think = 0.0
        self._phase = ""

    def publish(self, phase: str, label: str, *, thinking_text: str = "", force: bool = False) -> None:
        now = time.monotonic()
        if not force and phase == self._phase and phase == "thinking" and now - self._last_think < 0.35:
            return
        self._phase = phase
        if phase == "thinking":
            self._last_think = now
        payload: dict[str, Any] = {"turn_id": self._tid, "phase": phase, "label": label, "mode": self._mode,
                                   "steps": [dict(step) for step in self.steps]}
        if thinking_text:
            payload["thinking"] = thinking_text
        if self.duration_ms is not None:
            payload["thinking_duration_ms"] = self.duration_ms
        self._bus.publish("daily_status", payload, session_id=self._sid, channel="web")

    def on_live(self, ev) -> None:
        try:
            if ev.kind == "text_delta" and ev.text:
                self._live_parts.append(ev.text)
                now = time.monotonic()
                if self._phase != "responding":
                    self.publish("responding", "正在输出回答…", force=True)
                if now - self._last_text > 0.08 or len(self._live_parts) == 1:
                    self._bus.publish("daily_text", {"turn_id": self._tid, "text": "".join(self._live_parts)},
                                      session_id=self._sid, channel="web")
                    self._last_text = now
            elif ev.kind == "thinking_delta" and ev.text:
                self.thinking.append(ev.text)
                self.publish("thinking", "正在思考…", thinking_text="".join(self.thinking)[-480:])
            elif ev.kind == "thinking_duration" and ev.thinking_duration_ms is not None:
                self.duration_ms = ev.thinking_duration_ms
        except Exception:
            _LOG.warning("Failed to publish live daily event for turn %s", self._tid, exc_info=True)

    def tool_start(self, ev) -> None:
        call_id = ev.tool_call_id or f"step_{len(self.steps) + 1}"
        self._started[call_id] = time.monotonic()
        self._inputs[call_id] = dict(ev.tool_input or {})
        label = _tool_status_label(ev.tool_name, self._inputs[call_id])
        self.steps.append({"id": call_id, "tool": ev.tool_name, "label": label, "status": "running"})
        self.publish("tool_running", label, force=True)

    def tool_end(self, ev) -> None:
        call_id = ev.tool_call_id or ""
        failed = bool(ev.result and ev.result.is_error)
        started = self._started.pop(call_id, None)
        tool_input = self._inputs.pop(call_id, None)
        elapsed_ms = int((time.monotonic() - started) * 1000) if started is not None else None
        for item in self.steps:
            if item["id"] == call_id:
                item["status"] = "error" if failed else "done"
                item["label"] = _tool_status_label(ev.tool_name, tool_input, done=not failed, failed=failed)
                if elapsed_ms is not None:
                    item["duration_ms"] = elapsed_ms
                break
        self.publish("thinking", "正在整理结果…", force=True)

    def flush_text(self) -> None:
        if final_text := "".join(self._live_parts):
            self._bus.publish("daily_text", {"turn_id": self._tid, "text": final_text},
                              session_id=self._sid, channel="web")


async def answer_config(runner, message, stream, owner, attempt, mode: Literal["plan", "agent"]):
    ctx = {"ledger": runner._ledger, "settings": runner._settings, "catalog": runner._catalog,
           "plugins": runner._plugins, "local_worker": getattr(runner, "_local_worker", None)}
    transcript = _build_transcript(ctx, message)
    traces: list[dict[str, str]] = []
    proposals: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    cancel = runner._aborts.setdefault(message.turn_id, asyncio.Event())
    live = _DailyLiveEmitter(runner._bus, message.session_id, message.turn_id, mode)
    parts, usage = [], {}
    live.publish("connecting", "正在连接模型并分析需求…", force=True)
    async for ev in run_turn(AGENT_SYSTEM if mode == "agent" else PLAN_SYSTEM, transcript, _config_tools(ctx, mode, traces, proposals), stream, cancel_event=cancel, max_rounds=4, on_live=live.on_live):
        if ev.kind == "text_delta" and ev.text:
            parts.append(ev.text)
        elif ev.kind == "tool_start":
            audit.append({"name": ev.tool_name})
            live.tool_start(ev)
        elif ev.kind == "tool_end":
            live.tool_end(ev)
        elif ev.kind == "thinking_duration" and ev.thinking_duration_ms is not None:
            live.duration_ms = ev.thinking_duration_ms
        elif ev.kind == "turn_end":
            usage = ev.usage
            parts = parts or ([ev.text] if ev.text else [])
        elif ev.kind == "error":
            if cancel.is_set() or ev.error == "aborted":
                return TurnCommit(message.turn_id, owner, attempt, "本回合已停止。", stopped=True), usage, None
            raise RuntimeError(ev.error)
    live.flush_text()
    reply = "".join(parts).strip() or ("已生成配置变更卡，请核对后点击「应用变更」。" if proposals else "已完成只读检查。")
    daily_blocks = ([{"kind": "config_trace", "items": traces}] if traces else []) + proposals
    reasoning = {"kind": "reasoning", "text": "".join(live.thinking), "duration_ms": live.duration_ms} if live.thinking else None
    return TurnCommit(message.turn_id, owner, attempt, reply, tool_calls=audit, daily_blocks=daily_blocks), usage, reasoning


def _write_proposal(ledger, bus, sid: str, proposal_id: str, update) -> dict[str, Any]:
    marker = {"kind": "config_proposal", "id": proposal_id}
    with ledger._tx() as db:
        row = db.scalar(select(S.Message).where(
            S.Message.session_id == sid, S.Message.role == "assistant", S.Message.blocks.contains([marker])
        ).order_by(S.Message.created_at.desc(), S.Message.id.desc()).limit(1).with_for_update())
        if row is None:
            raise LedgerError("not_found", "未找到该配置变更提议。", status=404)
        blocks = list(row.blocks)
        idx = next(i for i, item in enumerate(blocks) if isinstance(item, dict) and
                   item.get("kind") == marker["kind"] and item.get("id") == proposal_id)
        updated = update(db, dict(blocks[idx]))
        if updated == blocks[idx]:
            return updated
        blocks[idx] = updated
        row.blocks = blocks
        db.flush()
        view = msg_to_view(row)
    bus.publish("message", {"message": view.model_dump(mode="json")}, session_id=sid, channel="web")
    if updated["status"] == "applied" and updated["action"] == "set_runtime_paused":
        bus.publish("runtime", {"paused": bool(updated["payload"].get("paused"))})
    return updated


def _check_pending(block):
    if block.get("status") in {"applying", "uncertain"}:
        raise LedgerError("verification_pending", "变更正在执行或结果尚未确定，请核对实际配置。", status=409)


def dismiss_proposal(ledger, bus, settings, sid: str, proposal_id: str) -> dict[str, Any]:
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")):
        raise LedgerError("forbidden", "云端暂不支持对话配置变更。", status=403)

    def _update(db, block):
        _check_pending(block)
        if block.get("status") == "applied":
            raise LedgerError("already_applied", "该变更已应用，不能再取消。", status=409)
        return block if block.get("status") == "dismissed" else {**block, "status": "dismissed", "resolved_at": utcnow().isoformat()}

    return _write_proposal(ledger, bus, sid, proposal_id, _update)


def reconcile_proposal(
    ledger, bus, settings, sid: str, proposal_id: str,
    outcome: Literal["confirmed_applied", "confirmed_not_applied"], note: str = "",
) -> dict[str, Any]:
    """Explicit owner reconciliation for proposals stuck in `applying` or `uncertain`.

    Never re-executes side effects automatically: the operator verifies actual host
    state first, then either seals the proposal as applied or resets it to pending.
    """
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")):
        raise LedgerError("forbidden", "云端暂不支持对话配置变更。", status=403)
    if outcome not in ("confirmed_applied", "confirmed_not_applied"):
        raise LedgerError("invalid_outcome", "核对结论无效。", status=422)
    clean_note = note.strip()[:200]

    def _update(_db, block):
        if block.get("status") not in {"applying", "uncertain"}:
            raise LedgerError("not_reconcilable", "仅处于执行中或结果未确认的变更卡片支持人工核对恢复。", status=409)
        now = utcnow().isoformat()
        restored_summary = block.get("original_summary") or block.get("summary") or ""
        updated = {k: v for k, v in block.items() if k not in {"operation_id", "original_summary"}}
        updated["summary"] = restored_summary
        updated["reconciled_at"] = now
        updated["reconcile_outcome"] = outcome
        if clean_note:
            updated["reconcile_note"] = clean_note
        if outcome == "confirmed_applied":
            updated["status"] = "applied"
            updated["error"] = ""
            updated["resolved_at"] = now
        else:
            updated["status"] = "pending"
            updated["error"] = ""
        return updated

    return _write_proposal(ledger, bus, sid, proposal_id, _update)


def _apply_once(ctx, sid, proposal_id, *, execute=execute_proposal):
    args = ctx["ledger"], ctx["bus"], sid, proposal_id
    operation = uuid.uuid4().hex
    failure = None

    def perform(block, db=None):
        nonlocal failure
        try:
            if db is None:
                outcome = execute(ctx, block)
            else:
                # Roll back the setting on a validation failure while retaining the error card.
                with db.begin_nested():
                    outcome = execute({**ctx, "db": db}, block)
        except Exception as exc:
            failure = exc
            error = str(getattr(exc, "detail", str(exc)))[:200]
            if db is None and not (isinstance(exc, LedgerError) and exc.code in {
                    "integrity_error", "not_found", "unavailable", "profile_not_ready", "forbidden"}):
                return {**block, "status": "uncertain", "error": error,
                        "summary": "执行结果未确认，请先核对实际配置，勿直接重复执行。" + block.get("summary", "")}
            return {**block, "status": "failed", "error": error}
        return {**block, "status": "applied", "error": "", "result": outcome, "resolved_at": utcnow().isoformat()}

    def claim(db, block):
        _check_pending(block)
        if block.get("status") == "applied":
            return block
        if block.get("status") == "dismissed":
            raise LedgerError("dismissed", "该变更已取消。", status=409)
        if block["action"] in {"setup_local_worker", "add_builtin_skill"}:
            return {**block, "status": "applying", "operation_id": operation,
                    "started_at": utcnow().isoformat(), "original_summary": block.get("summary") or "",
                    "summary": "正在应用变更。如果执行中断，请核对实际配置。" + (block.get("summary") or "")}
        return perform(block, db)

    result = _write_proposal(*args, claim)
    if result["status"] == "applying":
        # No database connection or message lock is held across local installation.
        original = dict(result)
        original["summary"] = original.pop("original_summary")
        final = perform(original)

        def finish(db, current):
            if (current.get("operation_id") != operation or current.get("status") != "applying"
                    or current.get("sha256") != original.get("sha256")):
                raise LedgerError("proposal_changed", "配置提议已变化，请核对实际配置。", status=409)
            return final

        result = _write_proposal(*args, finish)
    if failure is not None:
        raise failure
    return result


async def apply_proposal(ledger, bus, settings, catalog, plugins, local_worker, request, sid: str, proposal_id: str) -> dict[str, Any]:
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")):
        raise LedgerError("forbidden", "云端暂不支持对话配置变更。", status=403)
    ctx = {"ledger": ledger, "bus": bus, "settings": settings, "catalog": catalog, "plugins": plugins, "local_worker": local_worker, "request": request}
    return await asyncio.to_thread(_apply_once, ctx, sid, proposal_id)
