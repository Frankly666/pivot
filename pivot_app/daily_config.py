from __future__ import annotations
import asyncio, hashlib, json, logging, time, uuid
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from pivot_app.api.capability_routes import _library, _read as _read_capability
from pivot_app.api.executors import ProfileReq, _mint_local_enrollment, _profile_payload, detect_local
from pivot_app.capabilities import CapabilityStore, catalog as builtin_catalog, install as install_capability
from pivot_app.daily_worker_templates import apply_upsert_worker_template, plan_upsert_worker_template, snapshot_worker_templates
from pivot_app import onboarding
from pivot_app.executor_catalog import ACP_EXECUTORS, ALL_EXECUTOR_IDS, DEFAULT_EXECUTORS
from pivot_app.local_worker import require_control_host
from pivot_app.model_catalog import is_gateway_model_id
from pivot_app.turns import resolve_worker_model
from pivot_ledger.equipment import CAPABILITY_NS
from pivot_ledger.types import canonical_json
from pivot_app.model_catalog import selected_model
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.equipment import capability_key
from pivot_ledger.memory import excerpt, memory, recent_history, summary_context
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import utcnow
from pivot_ledger.views import msg_to_view
from pivot_loop import Tool, ToolCtx, ToolResult, run_turn
PLAN_SYSTEM = "你是 Pivot 对话配置助手（规划模式）。先调用 inspect_pivot_config 查看真实配置，再给出简洁、可执行的 Markdown 方案。规划模式只读分析，不生成变更卡片，也不要声称已修改配置或派发任务。"
AGENT_SYSTEM = ( "你是 Pivot 对话配置助手（Agent 配置模式）。1. 先调用 inspect_pivot_config 查看真实状态，绝不猜测。" "2. 用户希望修改配置时，调用 propose_config_change 生成变更确认卡；调用后不会生效，用户点击「应用变更」才生效。"
    "3. 回答简洁清晰，不声称变更已生效或已派发任务。缺少必要信息时先提问或列出可选值。" "4. 面向用户说明时使用自然中文，禁止输出 enabled=true、local_detection.*.adapter=false 等内部字段名或英文键名。" )
_TRACE_LABELS = {"models": "主脑模型与调度", "executors": "可用工具与本机检测", "workers": "已连接设备", "capabilities": "能力库与内置技能", "worker_templates": "Worker 模板预设"}
_ACTION_LABELS = { "set_main_model": "切换主脑模型", "update_executor_profile": "更新执行器配置", "set_runtime_paused": "调整后台调度状态", "toggle_capability": "调整能力开关",
    "add_builtin_skill": "添加内置技能", "setup_local_worker": "接入本机只读工作机", "upsert_worker_template": "创建或更新 Worker 模板", }
_LOG = logging.getLogger(__name__)
class InspectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    focus: Literal["all", "models", "executors", "workers", "capabilities", "worker_templates"] = "all"
def daily_mode_of(message) -> str:
    return next((block["mode"] for block in getattr(message, "blocks", None) or [] if isinstance(block, dict)
                 and block.get("kind") == "daily_mode" and block.get("mode") in ("codex", "plan", "agent")), "chat")
def _models(ctx):
    catalog, ledger = ctx["catalog"], ctx["ledger"]
    with ledger.readonly() as db:
        row = db.get(S.Setting, ("runtime", "paused"))
    return { "main_model": selected_model(ledger, ctx["settings"]), "model_catalog_state": catalog.current.state if catalog else "unavailable",
        "verified_models": [m.id for m in catalog.current.models][:40] if catalog else [],
        "paused": bool((row.value or {}).get("paused", False)) if row else False, }
def _executors(ctx, *, include_acp: bool = False):
    detection, catalog = detect_local(), ctx["catalog"]
    managed = ctx["local_worker"] is not None and catalog is not None
    for value in detection.values():
        value["managed_setup"] = managed
    return {"executors": _profile_payload(ctx["ledger"], include_acp=include_acp)["profiles"], "local_detection": detection}
def _workers(ctx):
    now = utcnow()
    with ctx["ledger"].readonly() as db:
        workers = list(db.scalars(select(S.Worker).order_by(S.Worker.last_seen_at.desc().nullslast())))
    return {"workers": [ {"name": w.name, "os": (w.labels or {}).get("os"), "readonly_only": bool((w.labels or {}).get("readonly_only")),
         "paused": bool(w.paused), "revoked": bool(w.revoked), "online": bool(not w.paused and not w.revoked and w.last_seen_at
                        and (now - w.last_seen_at).total_seconds() <= 90), "adapters": sorted(k.split(":", 1)[1] for k in (w.labels or {})
                             if k.startswith("executor:"))} for w in workers[:12] ]}
def _capabilities(ctx):
    rows = _library(ctx["ledger"])
    installed = {capability_key(str(rec.get("kind")), str(rec.get("slug"))) for _, rec in rows}
    return { "capabilities": [ {"kind": rec.get("kind"), "slug": rec.get("slug"), "name": rec.get("name"),
             "enabled": bool(rec.get("enabled", True)), "auto_attach": bool(rec.get("auto_attach", True)), "access_tier": rec.get("access_tier", "readonly"),
             "executors": list(rec.get("executors") or [])} for _, rec in rows[:40] ], "builtin_skills": [ {"slug": e["slug"], "name": e["name"],
             "installed": capability_key("skill", e["slug"]) in installed} for e in (builtin_catalog(ctx["plugins"]) if ctx["plugins"] else []) ], }
def _config_snapshot(ctx: dict[str, Any], focus: str, *, include_acp: bool = False) -> dict[str, Any]:
    builders = {"models": _models, "executors": lambda c: _executors(c, include_acp=include_acp), "workers": _workers, "capabilities": _capabilities, "worker_templates": snapshot_worker_templates}
    return {key: value for name, build in builders.items() if focus in ("all", name) for key, value in build(ctx).items()}
def _build_transcript(ctx, message):
    from pivot_app.attachments import load_message_content
    with ctx["ledger"].readonly() as db:
        memo = memory(db, message.session_id)
        history = recent_history(db, message.session_id, None, memo, limit=10)
    transcript = [{"role": m.role, "content": excerpt(m.text, 1200)} for m in history if m.text]
    if transcript and transcript[0]["role"] == "assistant": transcript.pop(0)
    prompt = ("历史摘要：" + summary_context(memo) + "\n\n" if summary_context(memo) else "") + message.text
    content = load_message_content(ctx["ledger"], ctx["settings"], message, prompt, ctx["catalog"])
    return [*transcript, {"role": "user", "content": [*content.blocks, {"type": "text", "text": prompt}]}]
def _config_tools(ctx, mode, traces, proposals):
    def inspect(_ctx: ToolCtx, inp: InspectInput):
        traces.append({"tool": "inspect_pivot_config", "label": f"已检查{_TRACE_LABELS.get(inp.focus, '全部系统配置')}"})
        return ToolResult(json.dumps(_config_snapshot(ctx, inp.focus), ensure_ascii=False))
    def propose(_ctx: ToolCtx, inp: ProposeInput):
        if len(proposals) >= 5: return ToolResult("单回合最多提议 5 项变更，请先让用户确认当前卡片。", is_error=True)
        proposal, error = build_proposal(ctx, inp)
        if error or proposal is None: return ToolResult(error or "无效提议", is_error=True)
        proposals.append(proposal)
        return ToolResult(json.dumps({ "queued": True, "proposal_id": proposal["id"], "title": proposal["title"], "note": "尚未生效，需用户在卡片点击「应用变更」。",
        }, ensure_ascii=False))
    tools = [Tool( name="inspect_pivot_config", description="只读查看 Pivot 当前配置（主脑模型、执行器档案、工作机节点、能力库与内置技能）。",
        input_model=InspectInput, handler=inspect, read_only=True, )]
    if mode == "agent":
        tools.append(Tool( name="propose_config_change", description=( "提交一条可由用户点击确认的配置变更卡片；调用后不会生效。支持 "
                "set_main_model、update_executor_profile、set_runtime_paused、toggle_capability、" "add_builtin_skill、setup_local_worker、upsert_worker_template。" ),
            input_model=ProposeInput, handler=propose, read_only=True, ))
    return tools
def _tool_status_label(tool_name, tool_input, *, done=False, failed=False):
    data, target = tool_input or {}, ""
    if tool_name == "inspect_pivot_config":
        target = _TRACE_LABELS.get(str(data.get("focus") or "all"), "全部系统配置")
        return f"检查{target}失败" if failed else f"已检查{target}" if done else f"正在检查{target}…"
    if tool_name == "propose_config_change":
        target = _ACTION_LABELS.get(str(data.get("action") or ""), "配置变更")
        return f"生成「{target}」确认卡失败" if failed else f"已生成「{target}」确认卡" if done else f"正在生成「{target}」确认卡…"
    return f"执行 {tool_name} 失败" if failed else f"已完成 {tool_name}" if done else f"正在执行 {tool_name}…"
class _DailyLiveEmitter:
    def __init__(self, bus, session_id: str, turn_id: str, mode: str, *, label_fn=_tool_status_label) -> None:
        self._bus, self._sid, self._tid, self._mode, self._label_fn = bus, session_id, turn_id, mode, label_fn
        self.steps, self.thinking, self._live_parts = [], [], []
        self.duration_ms, self._last_text, self._last_think, self._phase = None, 0.0, 0.0, ""
        self._inputs, self._started = {}, {}
    def publish(self, phase, label, *, thinking_text="", force=False):
        now = time.monotonic()
        if not force and phase == self._phase == "thinking" and now - self._last_think < 0.35: return
        self._phase, self._last_think = phase, now if phase == "thinking" else self._last_think
        payload = { "turn_id": self._tid, "phase": phase, "label": label, "mode": self._mode, "steps": [dict(step) for step in self.steps],
            **({"thinking": thinking_text} if thinking_text else {}), **({"thinking_duration_ms": self.duration_ms} if self.duration_ms is not None else {}), }
        self._bus.publish("daily_status", payload, session_id=self._sid, channel="web")
    def on_live(self, ev):
        try:
            if ev.kind == "text_delta" and ev.text:
                self._live_parts.append(ev.text)
                now = time.monotonic()
                if self._phase != "responding": self.publish("responding", "正在输出回答…", force=True)
                if now - self._last_text > 0.08 or len(self._live_parts) == 1:
                    self._bus.publish("daily_text", {"turn_id": self._tid, "text": "".join(self._live_parts)}, session_id=self._sid, channel="web")
                    self._last_text = now
            elif ev.kind == "thinking_delta" and ev.text:
                self.thinking.append(ev.text)
                self.publish("thinking", "正在思考…", thinking_text="".join(self.thinking)[-480:])
            elif ev.kind == "thinking_duration" and ev.thinking_duration_ms is not None: self.duration_ms = ev.thinking_duration_ms
        except Exception: _LOG.warning("Failed to publish live daily event for turn %s", self._tid, exc_info=True)
    def tool_start(self, ev):
        cid = ev.tool_call_id or f"step_{len(self.steps) + 1}"
        self._started[cid], self._inputs[cid] = time.monotonic(), dict(ev.tool_input or {})
        if self._live_parts:
            self._live_parts.clear()
            self._bus.publish("daily_text", {"turn_id": self._tid, "text": ""}, session_id=self._sid, channel="web")
        label = self._label_fn(ev.tool_name, self._inputs[cid])
        self.steps.append({"id": cid, "tool": ev.tool_name, "label": label, "status": "running"})
        self.publish("tool_running", label, force=True)
    def tool_end(self, ev):
        call_id, failed = ev.tool_call_id or "", bool(ev.result and ev.result.is_error)
        started = self._started.pop(call_id, None)
        tool_input = self._inputs.pop(call_id, None)
        for item in self.steps:
            if item["id"] == call_id:
                item.update( status="error" if failed else "done", label=self._label_fn(ev.tool_name, tool_input, done=not failed, failed=failed),
                    **({"duration_ms": int((time.monotonic() - started) * 1000)} if started is not None else {}), )
                break
        self.publish("thinking", "正在整理结果…", force=True)
    def flush_text(self):
        if self._live_parts:
            self._bus.publish( "daily_text", {"turn_id": self._tid, "text": "".join(self._live_parts)}, session_id=self._sid, channel="web", )
async def answer_config(runner, message, stream, owner, attempt, mode: Literal["plan", "agent"]):
    ctx = { "ledger": runner._ledger, "settings": runner._settings, "catalog": runner._catalog,
        "plugins": runner._plugins, "local_worker": getattr(runner, "_local_worker", None), }
    transcript, traces, proposals, audit = _build_transcript(ctx, message), [], [], []
    cancel = runner._aborts.setdefault(message.turn_id, asyncio.Event())
    live, parts, usage = _DailyLiveEmitter(runner._bus, message.session_id, message.turn_id, mode), [], {}
    live.publish("connecting", "正在连接模型并分析需求…", force=True)
    async for ev in run_turn( AGENT_SYSTEM if mode == "agent" else PLAN_SYSTEM, transcript, _config_tools(ctx, mode, traces, proposals), stream,
        cancel_event=cancel, max_rounds=8, max_tool_batch=16, on_live=live.on_live, ):
        if ev.kind == "text_delta" and ev.text: parts.append(ev.text)
        elif ev.kind == "tool_start":
            parts.clear(); audit.append({"name": ev.tool_name}); live.tool_start(ev)
        elif ev.kind == "tool_end": live.tool_end(ev)
        elif ev.kind == "thinking_duration" and ev.thinking_duration_ms is not None: live.duration_ms = ev.thinking_duration_ms
        elif ev.kind == "turn_end": usage, parts = ev.usage, parts or ([ev.text] if ev.text else [])
        elif ev.kind == "error":
            if cancel.is_set() or ev.error == "aborted": return TurnCommit(message.turn_id, owner, attempt, "本回合已停止。", stopped=True), usage, None
            if ev.error in {"max_rounds_exceeded", "tool_batch_limit"}: break
            raise RuntimeError(ev.error)
    live.flush_text()
    reply = "".join(parts).strip() or ("已生成配置变更卡，请核对后点击「应用变更」。" if proposals else "已完成只读检查。")
    blocks = ([{"kind": "config_trace", "items": traces}] if traces else []) + proposals
    reasoning = {"kind": "reasoning", "text": "".join(live.thinking), "duration_ms": live.duration_ms} if live.thinking else None
    return TurnCommit(message.turn_id, owner, attempt, reply, tool_calls=audit, daily_blocks=blocks), usage, reasoning
def _write_proposal(ledger, bus, sid: str, proposal_id: str, update):
    marker = {"kind": "config_proposal", "id": proposal_id}
    with ledger._tx() as db:
        row = db.scalar( select(S.Message).where( S.Message.session_id == sid, S.Message.role == "assistant", S.Message.blocks.contains([marker]),
            ).order_by(S.Message.created_at.desc(), S.Message.id.desc()).limit(1).with_for_update() )
        if row is None: raise LedgerError("not_found", "未找到该配置变更提议。", status=404)
        blocks = list(row.blocks)
        idx = next( i for i, item in enumerate(row.blocks) if isinstance(item, dict) and item.get("kind") == marker["kind"] and item.get("id") == proposal_id )
        updated = update(db, dict(blocks[idx]))
        if updated == blocks[idx]: return updated
        blocks[idx], row.blocks = updated, blocks
        db.flush()
        view = msg_to_view(row)
    bus.publish("message", {"message": view.model_dump(mode="json")}, session_id=sid, channel="web")
    if updated["status"] == "applied" and updated["action"] == "set_runtime_paused": bus.publish("runtime", {"paused": bool(updated["payload"].get("paused"))})
    if updated["status"] == "applied" and updated["action"] == "upsert_worker_template": bus.publish("runtime", {"worker_templates_refresh": True}, session_id="user:primary", channel="web")
    return updated
def _check_pending(block):
    if block.get("status") in {"applying", "uncertain"}: raise LedgerError("verification_pending", "变更正在执行或结果尚未确定，请核对实际配置。", status=409)
def dismiss_proposal(ledger, bus, settings, sid: str, proposal_id: str):
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")): raise LedgerError("forbidden", "云端暂不支持对话配置变更。", status=403)
    def update(_db, block):
        _check_pending(block)
        if block.get("status") == "applied": raise LedgerError("already_applied", "该变更已应用，不能再取消。", status=409)
        return block if block.get("status") == "dismissed" else {**block, "status": "dismissed", "resolved_at": utcnow().isoformat()}
    return _write_proposal(ledger, bus, sid, proposal_id, update)
def reconcile_proposal(ledger, bus, settings, sid: str, proposal_id: str, outcome: Literal["confirmed_applied", "confirmed_not_applied"], note: str = ""):
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")): raise LedgerError("forbidden", "云端暂不支持对话配置变更。", status=403)
    if outcome not in ("confirmed_applied", "confirmed_not_applied"): raise LedgerError("invalid_outcome", "核对结论无效。", status=422)
    clean_note = note.strip()[:200]
    def update(_db, block):
        if block.get("status") not in {"applying", "uncertain"}: raise LedgerError("not_reconcilable", "仅处于执行中或结果未确认的变更卡片支持人工核对恢复。", status=409)
        now, restored = utcnow().isoformat(), block.get("original_summary") or block.get("summary") or ""
        result = { k: v for k, v in block.items() if k not in {"operation_id", "original_summary"} } | { "summary": restored, "reconciled_at": now,
            "reconcile_outcome": outcome, "status": "applied" if outcome == "confirmed_applied" else "pending", "error": "", }
        return result | ({"reconcile_note": clean_note} if clean_note else {}) | ({"resolved_at": now} if outcome == "confirmed_applied" else {})
    return _write_proposal(ledger, bus, sid, proposal_id, update)
def _apply_once(ctx, sid, proposal_id, *, execute=None):
    execute = execute or execute_proposal
    operation, failure = uuid.uuid4().hex, None
    def perform(block, db=None):
        nonlocal failure
        try:
            outcome = execute(ctx if db is None else {**ctx, "db": db}, block) if db is None else _nested_execute(db, execute, ctx, block)
        except Exception as exc:
            failure = exc
            error = str(getattr(exc, "detail", str(exc)))[:200]
            return { **block, "status": "uncertain" if db is None and not ( isinstance(exc, LedgerError)
                    and exc.code in {"integrity_error", "not_found", "unavailable", "profile_not_ready", "forbidden"} ) else "failed", "error": error,
                **({"summary": "执行结果未确认，请先核对实际配置，勿直接重复执行。" + block.get("summary", "")} if db is None and not isinstance(exc, LedgerError) else {}), }
        return {**block, "status": "applied", "error": "", "result": outcome, "resolved_at": utcnow().isoformat()}
    def claim(db, block):
        _check_pending(block)
        if block.get("status") == "applied": return block
        if block.get("status") == "dismissed": raise LedgerError("dismissed", "该变更已取消。", status=409)
        return { **block, "status": "applying", "operation_id": operation, "started_at": utcnow().isoformat(), "original_summary": block.get("summary") or "",
            "summary": "正在应用变更。如果执行中断，请核对实际配置。" + (block.get("summary") or ""),
        } if block["action"] in {"setup_local_worker", "add_builtin_skill"} else perform(block, db)
    result = _write_proposal(ctx["ledger"], ctx["bus"], sid, proposal_id, claim)
    if result["status"] == "applying":
        original = dict(result)
        original["summary"] = original.pop("original_summary")
        final = perform(original)
        def finish(_db, current):
            if (current.get("operation_id"), current.get("status"), current.get("sha256")) != ( operation, "applying", original.get("sha256") ):
                raise LedgerError("proposal_changed", "配置提议已变化，请核对实际配置。", status=409)
            return final
        result = _write_proposal(ctx["ledger"], ctx["bus"], sid, proposal_id, finish)
    if failure is not None: raise failure
    return result
def _nested_execute(db, execute, ctx, block):
    with db.begin_nested():
        return execute({**ctx, "db": db}, block)
async def apply_proposal(ledger, bus, settings, catalog, plugins, local_worker, request, sid: str, proposal_id: str):
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")): raise LedgerError("forbidden", "云端暂不支持对话配置变更。", status=403)
    ctx = {"ledger": ledger, "bus": bus, "settings": settings, "catalog": catalog, "plugins": plugins, "local_worker": local_worker, "request": request}
    return await asyncio.to_thread(_apply_once, ctx, sid, proposal_id)
EXECUTOR_LABELS, EFFORT_LABELS = DEFAULT_EXECUTORS.short_labels() | {spec.id: spec.short_label for spec in ACP_EXECUTORS}, {"low": "低", "medium": "中", "high": "高"}
FIELD_LABELS = { "model": "执行模型", "fallback_model": "备用模型", "effort": "思考强度", "max_concurrent": "最大并发",
    "timeout_s": "超时（秒）", "heartbeat_interval_s": "心跳间隔（秒）", "enabled": "启用状态", }
def _ledger_abort(condition: bool, code: str, message: str, status: int) -> None:
    if condition:
        raise LedgerError(code, message, status=status)
class ProposeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["set_main_model", "update_executor_profile", "set_runtime_paused", "toggle_capability", "add_builtin_skill", "setup_local_worker", "upsert_worker_template"]
    template: dict[str, Any] | None = None
    model: str | None = Field(default=None, max_length=128)
    executor_class: str | None = Field(default=None, max_length=32)
    fallback_model: str | None = Field(default=None, max_length=128)
    effort: Literal["low", "medium", "high"] | None = None
    max_concurrent: int | None = Field(default=None, ge=1, le=32)
    timeout_s: int | None = Field(default=None, ge=10, le=7200)
    heartbeat_interval_s: int | None = Field(default=None, ge=1, le=120)
    enabled: bool | None = None
    paused: bool | None = None
    kind: Literal["skill", "mcp", "tool"] | None = None
    slug: str | None = Field(default=None, max_length=128)
    auto_attach: bool | None = None
    reason: str = Field(default="", max_length=200)
def proposal_digest(action: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json({"action": action, "payload": payload}).encode("utf-8")).hexdigest()
def _bool_label(value: Any) -> str:
    return "开启" if value else "关闭"
def _fmt_field(key: str, val: Any) -> str:
    return _bool_label(val) if key == "enabled" else EFFORT_LABELS.get(str(val), str(val)) if key == "effort" else str(val)
def _plan_model(ctx, inp: ProposeInput):
    if not inp.model or ctx["catalog"] is None or not ctx["catalog"].is_verified_model(inp.model): return None, "模型不在已验证目录中，请先查看 verified_models 后再提议。"
    before = selected_model(ctx["ledger"], ctx["settings"]) or "未设置"
    if before == inp.model: return None, f"当前主脑模型已经是 {inp.model}。"
    return ("切换主脑模型", [{"field": "主脑模型", "before": before, "after": inp.model}], {"model": inp.model}), None
def _plan_executor(ctx, inp: ProposeInput):
    cls = inp.executor_class or ""
    if cls not in ALL_EXECUTOR_IDS: return None, f"未知执行器：{cls}；可选 {', '.join(ALL_EXECUTOR_IDS)}。"
    current = _profile_payload(ctx["ledger"], include_acp=True)["profiles"][cls]
    updates = {k: getattr(inp, k) for k in FIELD_LABELS if getattr(inp, k) is not None}
    if not updates: return None, "未指定任何要修改的执行器字段。"
    for key in ("model", "fallback_model"):
        if key in updates and (ctx["catalog"] is None or not ctx["catalog"].is_verified_model(updates[key])): return None, f"{key} 不在已验证模型目录中。"
    merged = {k: current.get(k) for k in ProfileReq.model_fields} | updates
    try:
        ProfileReq.model_validate(merged)
    except ValidationError as exc:
        return None, f"参数不合法：{exc.errors()[0].get('msg', 'invalid')}"
    changes = [{"field": FIELD_LABELS[k], "before": _fmt_field(k, current.get(k)), "after": _fmt_field(k, v)}
               for k, v in updates.items() if current.get(k) != v]
    if not changes: return None, "所选字段与当前配置一致，无需变更。"
    return (f"更新 {EXECUTOR_LABELS.get(cls, cls)} 配置", changes, {"executor_class": cls, "updates": updates}), None
def _plan_paused(ctx, inp: ProposeInput):
    if inp.paused is None: return None, "缺少 paused 布尔值。"
    with ctx["ledger"].readonly() as db:
        row = db.get(S.Setting, ("runtime", "paused"))
    current = bool((row.value or {}).get("paused", False)) if row else False
    if current == inp.paused: return None, f"当前系统已处于{'暂停' if inp.paused else '运行'}状态。"
    title = "暂停后台调度" if inp.paused else "恢复后台调度"
    return (title, [{"field": "调度状态", "before": "暂停" if current else "运行", "after": "暂停" if inp.paused else "运行"}], {"paused": bool(inp.paused)}), None
def _plan_capability(ctx, inp: ProposeInput):
    if not inp.kind or not inp.slug: return None, "缺少能力 kind 或 slug。"
    record = _read_capability(ctx["ledger"], inp.kind, inp.slug)
    if record is None: return None, f"未找到能力 {inp.kind}/{inp.slug}。"
    updates = {k: getattr(inp, k) for k in ("enabled", "auto_attach") if getattr(inp, k) is not None}
    if not updates: return None, "请至少指定 enabled 或 auto_attach。"
    changes = [{"field": "启用" if k == "enabled" else "自动装配", "before": _bool_label(record.get(k, True)), "after": _bool_label(v)}
               for k, v in updates.items() if bool(record.get(k, True)) != bool(v)]
    if not changes: return None, "目标开关与当前状态一致，无需变更。"
    return (f"调整能力「{record.get('name') or inp.slug}」", changes, {"kind": inp.kind, "slug": inp.slug, "updates": updates}), None
def _plan_skill(ctx, inp: ProposeInput):
    if not inp.slug or ctx["plugins"] is None: return None, "缺少内置技能 slug。"
    entry = next((e for e in builtin_catalog(ctx["plugins"]) if e["slug"] == inp.slug), None)
    if entry is None: return None, f"未找到内置技能 {inp.slug}。"
    if _read_capability(ctx["ledger"], "skill", inp.slug) is not None: return None, f"内置技能 {inp.slug} 已在能力库中。"
    return (f"添加内置技能「{entry['name']}」", [{"field": "技能", "before": "未添加", "after": f"{entry['name']} ({inp.slug})"}], {"slug": inp.slug}), None
def _plan_worker(ctx, inp: ProposeInput):
    if (inp.executor_class or "claude-code") != "claude-code": return None, "本机一键接入目前仅支持 Claude Code。"
    if ctx["local_worker"] is None or ctx["catalog"] is None: return None, "当前控制服务未启用本机工作机托管。"
    profile = _profile_payload(ctx["ledger"])["profiles"]["claude-code"]
    if not profile.get("enabled") or not is_gateway_model_id(profile.get("model")): return None, "Claude Code 档案未启用或模型未就绪，请先提议 update_executor_profile。"
    return ("接入本机只读工作机", [{"field": "工作机", "before": "按当前节点状态", "after": f"配置并启动 Claude Code（{profile['model']}）"}], {"executor_class": "claude-code"}), None
_PLANNERS = { "set_main_model": _plan_model, "update_executor_profile": _plan_executor, "set_runtime_paused": _plan_paused,
    "toggle_capability": _plan_capability, "add_builtin_skill": _plan_skill, "setup_local_worker": _plan_worker, "upsert_worker_template": plan_upsert_worker_template, }
def build_proposal(ctx: dict[str, Any], inp: ProposeInput) -> tuple[dict[str, Any] | None, str | None]:
    planned, err = _PLANNERS[inp.action](ctx, inp)
    if err or planned is None:
        return None, err
    title, changes, payload = planned
    proposal = {"kind": "config_proposal", "id": f"prop_{uuid.uuid4().hex[:12]}", "action": inp.action, "title": title,
                "summary": inp.reason.strip(), "changes": changes, "payload": payload, "sha256": proposal_digest(inp.action, payload), "status": "pending"}
    return proposal, None
def _apply_model(ctx, payload, _block):
    model = payload.get("model")
    _ledger_abort(ctx["catalog"] is None or not ctx["catalog"].is_verified_model(model), "invalid_model", "所选模型已不在已验证目录中，请刷新模型目录后重试。", 422)
    ctx["ledger"].upsert_setting_in_tx(ctx["db"], "model", "router", {"id": model})
    return f"主脑模型已切换为 {model}。"
def _apply_executor(ctx, payload, _block):
    cls, updates = str(payload.get("executor_class") or ""), dict(payload.get("updates") or {})
    _ledger_abort(cls not in ALL_EXECUTOR_IDS, "invalid_executor", f"未知执行器：{cls}", 422)
    _ledger_abort( any( key in updates and ( ctx["catalog"] is None or not ctx["catalog"].is_verified_model(updates[key])
            ) for key in ("model", "fallback_model") ), "invalid_model", "模型已不在已验证目录中。", 422, )
    row = ctx["db"].get(S.Setting, ("executor", cls), with_for_update=True)
    current = (row.value if row else None) or onboarding.default_profile()
    validated = ProfileReq.model_validate({k: current.get(k) for k in ProfileReq.model_fields} | updates).model_dump(mode="json")
    ctx["ledger"].upsert_setting_in_tx(ctx["db"], "executor", cls, {**validated, "updated_at": utcnow().isoformat()})
    return f"已更新 {EXECUTOR_LABELS.get(cls, cls)} 配置。"
def _apply_paused(ctx, payload, block):
    paused = bool(payload.get("paused"))
    ctx["ledger"].set_runtime_in_tx(ctx["db"], f"cfg_{block['id']}", paused=paused)
    return "已暂停后台调度。" if paused else "已恢复后台调度。"
def _apply_capability(ctx, payload, _block):
    kind, slug = str(payload.get("kind") or ""), str(payload.get("slug") or "")
    key = capability_key(kind, slug)
    row = ctx["db"].get(S.Setting, (CAPABILITY_NS, key), with_for_update=True)
    record = dict(row.value or {}) if row is not None else None
    _ledger_abort(record is None, "not_found", f"能力 {kind}/{slug} 已不存在。", 404)
    record.update({k: bool(v) for k, v in dict(payload.get("updates") or {}).items() if k in {"enabled", "auto_attach"}})
    ctx["ledger"].upsert_setting_in_tx(ctx["db"], CAPABILITY_NS, key, record)
    return f"已更新能力「{record.get('name') or slug}」。"
def _apply_skill(ctx, payload, _block):
    slug = str(payload.get("slug") or "")
    entry = next((e for e in (builtin_catalog(ctx["plugins"]) if ctx["plugins"] is not None else []) if e["slug"] == slug), None)
    _ledger_abort(entry is None, "not_found", f"未找到内置技能 {slug}。", 404)
    body = {k: entry[k] for k in ("kind", "slug", "name", "summary", "category", "access_tier", "content") if k in entry} | {"executors": ["claude-code"]}
    install_capability(ctx["ledger"], CapabilityStore(ctx["ledger"], ctx["settings"]), "skill", slug, body)
    return f"已添加内置技能「{entry['name']}」。"
def _apply_worker(ctx, _payload, _block):
    require_control_host(ctx["request"], ctx["settings"])
    _ledger_abort(ctx["local_worker"] is None or ctx["catalog"] is None, "unavailable", "当前控制服务不能托管本机工作机。", 403)
    profile = _profile_payload(ctx["ledger"])["profiles"]["claude-code"]
    effective = resolve_worker_model(ctx["ledger"], "claude-code", profile.get("model"))
    _ledger_abort(not profile.get("enabled") or not is_gateway_model_id(effective), "profile_not_ready", "Claude Code 档案未启用或模型未就绪。", 422)
    result = ctx["local_worker"].apply(ctx["ledger"], ctx["settings"], ctx["catalog"], effective, _mint_local_enrollment)
    _ledger_abort(not result.get("ok"), "setup_failed", f"本机工作机配置未完成：{result.get('error') or result.get('stage')}", 409)
    return f"本机工作机已配置（{effective}），当前状态：{result.get('stage')}。"
_APPLIERS = { "set_main_model": _apply_model, "update_executor_profile": _apply_executor, "set_runtime_paused": _apply_paused,
    "toggle_capability": _apply_capability, "add_builtin_skill": _apply_skill, "setup_local_worker": _apply_worker, "upsert_worker_template": apply_upsert_worker_template, }
def execute_proposal(ctx: dict[str, Any], block: dict[str, Any]) -> str:
    action, payload = str(block.get("action") or ""), dict(block.get("payload") or {})
    if proposal_digest(action, payload) != block.get("sha256"):
        raise LedgerError("integrity_error", "配置提议校验失败，已拒绝执行。", status=409)
    handler = _APPLIERS.get(action)
    if handler is None:
        raise LedgerError("unknown_action", f"不支持的配置动作：{action}", status=422)
    return handler(ctx, payload, block)
