from __future__ import annotations
import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any
from sqlalchemy.exc import SQLAlchemyError
from pivot_loop import run_turn
from pivot_tools.lookup import make_lookup_tool
from pivot_ai import StreamFn, make_anthropic_stream_fn
from pivot_app.decision import Decision, find_unknown_plugins, fallback_clarify, safe_parse_decision
from pivot_app.live_status import TurnStatusEmitter
from pivot_app.lookup_activity import LookupActivity
from pivot_app.model_catalog import ModelCatalog, selected_model
from pivot_app.attachments import handles_from_message, load_message_content, target_summary
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt, shanghai_now, template_catalog_lines
from pivot_app.runner_helpers import (
    MAX_THINKING_CHARS as MAX_THINKING_CHARS,
    ModelCallError as ModelCallError,
    _CORRECTION_HINT,
    _model_failure_message as _model_failure_message,
    _needs_dispatch_correction,
    _reasoning_block,
    _wants_direct_answer as _wants_direct_answer,
    apply_turn_exception,
    equipment_labels,
    make_scripted_stream_fn as make_scripted_stream_fn,
)
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan, publish_turn, target_from_blocks
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.attachments import attachment_meta
from pivot_ledger.turn_commit import TurnCommit, TurnPublication
from pivot_ledger.views import preferences
logger = logging.getLogger("pivot_app.runner")
def _status_call(status, method, *args, **kwargs):
    if status is not None:
        getattr(status, method)(*args, **kwargs)
class TurnRunner:
    def __init__(self, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, *, stream_fn: StreamFn | None = None, stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None, now_fn: Callable[[], datetime] | None = None, host: Any | None = None) -> None:
        self._ledger, self._plugins, self._bus, self._settings = ledger, plugins, bus, settings
        self._host, self._now_fn, self._stream_fn = host, now_fn or shanghai_now, stream_fn
        self._stream_for_model = stream_for_model or self._live_stream_for_model
        self._aborts, self._active, self._lookup_activity = {}, {}, {}
        self._loop, self._closing = None, False
        self._owner = f"runner_{uuid.uuid4().hex[:12]}"
        self._catalog = catalog or ModelCatalog(settings)
        self._cloud = bool(getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")))
    def _live_stream_for_model(self, model: str) -> StreamFn:
        if self._cloud:
            selected, proof = self._catalog.cloud_selection(self._ledger)
            if model != selected or not proof or self._settings.use_fake_router:
                raise ValueError("unverified cloud model")
            return make_anthropic_stream_fn(base_url=self._settings.model_gateway_url,
                                            api_key=self._settings.model_api_key, model=model, pinned=True)
        if not self._catalog.allows_local_model(model):
            raise ValueError("unverified local model")
        return make_anthropic_stream_fn(base_url=self._settings.model_gateway_url, api_key=self._settings.model_api_key, model=model, timeout=120.0)
    def _turn_stream(self, model: str | None) -> tuple[StreamFn | None, str | None]:
        if self._cloud:
            try:
                return self._live_stream_for_model(model or ""), None
            except ValueError:
                return None, "请在「Magpie」选择并验证模型，确认后再发送。本轮未调用模型，也未创建任务。"
        if self._stream_fn is not None or self._settings.use_fake_router:
            return self._stream_fn or make_scripted_stream_fn(self._plugins), None
        model = model or selected_model(self._ledger, self._settings)
        if not model:
            return None, "主脑模型未配置。请打开「Magpie 工作台 → Pivot2 主脑模型」，刷新并保存模型后重试。"
        try:
            return self._stream_for_model(model), None
        except ValueError:
            return None, "当前所选主脑模型不在已验证的 Magpie 目录中，请在「Magpie」刷新并重新选择。"
    def request_stop(self, turn_id: str) -> None:
        activity = self._lookup_activity.get(turn_id)
        if activity is not None:
            activity.close()
        cancel = self._aborts.get(turn_id)
        if cancel is not None:
            cancel.set()
        current = self._active.get(turn_id)
        if current is not None and not current.done():
            current.cancel()
    async def _run_decision_attempt(
        self, sys_prompt: str, messages: list[dict[str, Any]], stream_fn: StreamFn, cancel: asyncio.Event,
        attempt: int, *, session_id=None, audit=None, lookup_activity: LookupActivity | None = None,
        status: TurnStatusEmitter | None = None,
    ) -> tuple[list[str], dict[str, Any], list[str], int | None, Decision | None]:
        chunks: list[str] = []
        thinking: list[str] = []
        thinking_duration_ms: int | None = None
        usage: dict[str, Any] = {}
        tools = []
        if session_id and not self._cloud:
            lookup = make_lookup_tool(self._ledger, session_id)
            tools.append(lookup_activity.instrument(lookup) if lookup_activity else lookup)
        _status_call(status, "publish", "connecting", "正在连接模型并分析需求…" if not attempt else "正在重新分析并整理方案…", force=True)
        async for event in run_turn(sys_prompt, messages, tools, stream_fn, cancel_event=cancel, max_rounds=4, on_live=status.on_live if status is not None else None):
            if event.kind == "turn_end":
                chunks, usage = [event.text], event.usage
            elif event.kind == "tool_start":
                if audit is not None:
                    audit.append({"name": event.tool_name})
                _status_call(status, "tool_start", event)
            elif event.kind == "tool_end":
                _status_call(status, "tool_end", event)
            elif event.kind == "thinking_delta":
                thinking.append(event.text)
            elif event.kind == "thinking_duration" and event.thinking_duration_ms is not None:
                thinking_duration_ms = event.thinking_duration_ms
            elif event.kind == "error":
                if cancel.is_set():
                    raise ModelCallError("turn_stopped")
                if event.error == "IncompleteModelStream":
                    raise ModelCallError(event.error)
                if self._settings.use_fake_router:
                    return chunks, usage, thinking, thinking_duration_ms, fallback_clarify(event.error)
                if not attempt and event.error in ("APIStatusError", "APIConnectionError", "APITimeoutError"):
                    _status_call(status, "publish", "retrying", "模型响应波动，正在自动重试…", force=True)
                    await asyncio.sleep(1.5)
                    return [], usage, thinking, thinking_duration_ms, None
                raise ModelCallError(event.error)
        return chunks, usage, thinking, thinking_duration_ms, None
    async def _model_decision(self, sys_prompt: str, user_prompt: str, turn_id: str, stream_fn: StreamFn, content: list[dict[str, Any]] | None = None, *, session_id=None, audit=None, lookup_activity: LookupActivity | None = None, status: TurnStatusEmitter | None = None) -> tuple[Decision, dict[str, Any], dict[str, Any] | None]:
        cancel = self._aborts.setdefault(turn_id, asyncio.Event())
        messages: list[dict[str, Any]] = [{"role": "user", "content": [*(content or []), {"type": "text", "text": user_prompt}]}]
        for attempt in range(2):
            if cancel.is_set():
                raise ModelCallError("turn_stopped")
            chunks, usage, thinking, thinking_duration_ms, fallback = await self._run_decision_attempt(
                sys_prompt, messages, stream_fn, cancel, attempt,
                session_id=session_id, audit=audit, lookup_activity=lookup_activity, status=status,
            )
            if fallback is not None:
                return fallback, usage, _reasoning_block(thinking, thinking_duration_ms)
            if not chunks:
                continue
            decision, error = safe_parse_decision("".join(chunks))
            unknown = find_unknown_plugins(decision, self._plugins.names()) if decision is not None else []
            siblings = getattr(decision, "dispatches", [])
            if any("after_task" not in child.model_fields_set and not child.after_tasks for child in siblings[1:]):
                error, decision = '每一后续派单须显式指定 after_task，独立项填 null，依赖第一项填 "@1"', None
            if decision and siblings:
                from pivot_app.routing import check_plan
                if issue := check_plan(decision, user_prompt.split("## 当前用户消息\n")[-1]):
                    error, decision = issue, None
            if decision is not None and not unknown:
                return decision, usage, _reasoning_block(thinking, thinking_duration_ms)
            if decision is not None:
                error = f"unknown plugin {', '.join(unknown)}"
            if attempt == 1 and self._settings.use_fake_router:
                return fallback_clarify(error or "invalid_output"), usage, _reasoning_block(thinking, thinking_duration_ms)
            if attempt == 0:
                _status_call(status, "publish", "retrying", "正在按格式重新整理答复…", force=True)
                messages.extend([{"role": "assistant", "content": "".join(chunks)}, {"role": "user", "content": f"格式错误({error})，请仅输出合法 JSON，可选插件: {self._plugins.catalog_lines()}"}])
        raise ModelCallError("InvalidModelOutput")
    def _is_coordinated(self, task_id):
        with self._ledger.readonly() as db:
            task = db.get(S.Task, task_id)
            return bool(task and task.dispatch_spec)
    def _resolve_turn_stream(self, claimed, message) -> tuple[StreamFn | None, str | None]:
        from pivot_ledger.presentation import eligible, request_mode
        presentation = False
        if not claimed.batch and request_mode(message):
            with self._ledger.readonly() as db:
                presentation = eligible(db.get(S.Task, message.task_id))
        if self._cloud and (message.task_id or message.role != "user"):
            return None, "云端暂不支持续作或调度 Worker，原任务未改动。"
        if presentation:
            return None, None
        return self._turn_stream(next((str(block["id"]) for block in message.blocks if block.get("kind") == "model"), None))
    async def _run_turn_plan(self, turn_id: str, message, stream_fn: StreamFn, owner: str, attempt: int, plan: TurnCommit) -> tuple[TurnCommit, dict[str, Any], dict[str, Any] | None]:
        is_daily = message.session_id.startswith("daily:")
        try:
            if is_daily:
                from pivot_app.daily import answer
                from pivot_app.daily_config import daily_mode_of
                timeout_s = 300 if (not self._cloud and daily_mode_of(message) in ("codex", "agent", "plan")) else 120
                return await asyncio.wait_for(answer(self, message, stream_fn, owner, attempt), timeout_s)
            if message.task_id and self._is_coordinated(message.task_id):
                from pivot_app.coordinator import decide
                return await asyncio.wait_for(decide(self, message, stream_fn, owner, attempt), 120)
            return await asyncio.wait_for(self._execute_message(turn_id, message, stream_fn, owner, attempt), 120)
        except (ModelCallError, TimeoutError, ValueError, LedgerError, RuntimeError) as exc:
            apply_turn_exception(plan, turn_id, exc, logger, daily=is_daily)
        return plan, {}, None
    async def process(self, turn_id: str, *, session_id: str = "user:primary", channel: str = "web") -> TurnPublication | None:
        try:
            claimed = await asyncio.to_thread(self._ledger.claim_turn, turn_id, self._owner)
        except LedgerError:
            return None
        if claimed is None:
            return None
        message, owner, attempt = claimed.message, self._owner, claimed.attempt
        if message.role == "user":
            self._bus.publish("turn", {"phase": "start", "turn_id": turn_id, "message_id": message.id}, session_id=session_id, channel=channel)
            if session_id.startswith("daily:") and channel == "web":
                self._bus.publish("runtime", {"daily_turn": {"phase": "start", "thread_id": session_id.rsplit(":", 1)[-1], "turn_id": turn_id}},
                                  session_id="user:primary", channel="web")
        stream_fn, config_error = self._resolve_turn_stream(claimed, message)
        plan = TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, reply=config_error or "")
        reasoning: dict[str, Any] | None = None
        heartbeat = asyncio.create_task(self._renew_while_running(turn_id, owner, attempt, asyncio.current_task()))
        started = time.monotonic()
        usage: dict[str, Any] = {}
        try:
            plan.failed = bool(config_error)
            plan.failure_kind = "config" if config_error else None
            plan, usage, reasoning = (await self._run_turn_plan(turn_id, message, stream_fn, owner, attempt, plan)
                                      if stream_fn is not None and not config_error else (plan, {}, None))
            plan.usage = {**usage, "duration_ms": int((time.monotonic() - started) * 1000)}
            plan.reasoning = reasoning
            plan.batch, plan.version = claimed.batch, claimed.version
            heartbeat.cancel()
            publication = await self._commit_decision(plan, claimed)
            publish_turn(self._bus, session_id, channel, turn_id, publication)
            return publication
        except asyncio.CancelledError:
            return None
        except LedgerError as exc:
            if exc.code != "stale_turn_owner" and not await asyncio.to_thread(
                    self._ledger.turn_stop_requested, turn_id, session_id):
                raise
            return None
        finally:
            heartbeat.cancel()
            if self._active.get(turn_id) in (None, asyncio.current_task()):
                self._aborts.pop(turn_id, None)
                self._active.pop(turn_id, None)
            if not self._closing:
                self.claim_next(session_id)
    async def _commit_decision(self, plan, claimed):
        turn_id, owner, attempt = plan.turn_id, plan.owner, plan.attempt
        message = claimed.message
        if self._host is not None:
            plan = await self._host.run_waterfall_async(
                "turn/pre-commit",
                {"plan": plan, "message": message, "claimed": claimed},
                lambda payload: payload["plan"],
            )
        try:
            publication = await asyncio.to_thread(self._ledger.commit_turn, plan)
        except (ValueError,LedgerError) as exc:
            if isinstance(exc,LedgerError) and exc.code=='stale_turn_owner':
                raise
            logger.warning("turn %s commit rejected (%s): %s", turn_id, type(exc).__name__, str(exc)[:200])
            publication = None
            if message.session_id.startswith('daily:'):
                slim_blocks = [
                    {**b, "items": [{k: v for k, v in item.items() if k != "output"} for item in b["items"]]}
                    if isinstance(b, dict) and b.get("kind") == "tool_runs" and isinstance(b.get("items"), list) else b
                    for b in (plan.daily_blocks or [])
                ]
                trimmed = TurnCommit(
                    turn_id, owner, attempt, (plan.reply or '(已处理)')[:30_000],
                    tool_calls=plan.tool_calls, daily_blocks=slim_blocks,
                    batch=claimed.batch, version=claimed.version,
                )
                try:
                    publication = await asyncio.to_thread(self._ledger.commit_turn, trimmed)
                except (ValueError, LedgerError) as retry_exc:
                    if isinstance(retry_exc, LedgerError) and retry_exc.code == 'stale_turn_owner':
                        raise
                    logger.warning("turn %s fallback commit rejected (%s): %s", turn_id, type(retry_exc).__name__, str(retry_exc)[:200])
            if publication is None:
                reason = ('回答未能保存，请分段提问或缩短要求后重试。' if message.session_id.startswith('daily:')
                          else '决策未通过账本校验，请补充指令。')
                failure = TurnCommit(turn_id,owner,attempt,reason,
                                     failed=True,batch=claimed.batch,version=claimed.version,failure_kind="ledger")
                publication = await asyncio.to_thread(self._ledger.commit_turn,failure)
        if self._host is not None:
            await self._host.emit_async(
                "turn/post-commit",
                {"turn_id": turn_id, "session_id": message.session_id, "channel": message.channel, "publication": publication},
            )
        return publication
    async def _renew_while_running(self, turn_id, owner, attempt, running) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                renewed = await asyncio.wait_for(
                    asyncio.to_thread(self._ledger.renew_turn_lease, turn_id, owner, attempt), 15)
            except (TimeoutError, OSError, SQLAlchemyError):
                logger.warning("Turn renewal unavailable for %s attempt %s", turn_id, attempt, exc_info=True)
                continue
            if not renewed:
                if running is not None and not running.done():
                    running.cancel()
                return
    async def close(self):
        self._closing = True
        running = list(self._active.values())
        for task in running:
            task.cancel()
        if running:
            await asyncio.gather(*running, return_exceptions=True)
    async def _execute_message(self, turn_id: str, message, stream_fn: StreamFn, owner: str, attempt: int) -> tuple[TurnCommit, dict[str, Any], dict[str, Any] | None]:
        if (self._cloud and getattr(self._settings, "intranet_ingress_uid", None) is not None and message.channel == "web"
                and (message.client_message_id or "").startswith("text_review_") and not handles_from_message(message)
                and not any(b.get("kind") == "task_ref" for b in message.blocks)):
            from pivot_app.first_run import EXAMPLE, PROMPT, review_plan
            if message.text != EXAMPLE or message.session_id != "user:primary":
                return TurnCommit(turn_id, owner, attempt, "首次体验仅支持内置的核对清单任务。",
                                  failed=True, failure_kind="config"), {}, None
            decision, usage, reasoning = await self._model_decision(PROMPT, message.text, turn_id, stream_fn)
            return review_plan(self, decision, message, owner, attempt), usage, reasoning
        with self._ledger.readonly() as db:
            prefs = preferences(db)
            handles = handles_from_message(message)
            attachments = [attachment_meta(db, handle, session_id=message.session_id) or {} for handle in handles] if handles else None
        projection = await asyncio.to_thread(self._ledger.project, message.session_id, current_text=message.text, current_message_id=message.id)
        target = await asyncio.to_thread(target_summary, self._ledger, message)
        audit, labels = [], await asyncio.to_thread(equipment_labels, self._ledger, message.session_id)
        template_lines = [] if self._cloud else await asyncio.to_thread(template_catalog_lines, self._ledger, message)
        sys_prompt, user_prompt = build_router_prompt(agent_dir=self._settings.root_dir / "agent", catalog_lines=self._plugins.catalog_lines(), preferences=prefs, projection=projection, current_text=message.text, attachments=attachments, now=self._now_fn(), target_summary=target, equipment_labels=labels, template_lines=template_lines)
        from pivot_app.routing import RULES
        sys_prompt += RULES
        if self._cloud:
            sys_prompt += "\n云端仅提供问答，没有可用的 Worker 或工具。不得声称已派单或已执行。需要实际执行时明确说明尚未启用 Worker。"
        else:
            from pivot_app.agent_orchestration import build_runtime_context_block
            sys_prompt += "\n\n" + await asyncio.to_thread(build_runtime_context_block, self._ledger, self._settings)
        content = load_message_content(self._ledger, self._settings, message, sys_prompt + user_prompt, self._catalog)
        lookup_activity = None
        status = TurnStatusEmitter(self._bus, message.session_id, getattr(message, "channel", "web"), turn_id, responding_label="正在生成回复与调度方案…")
        if (not self._cloud and not getattr(self._settings, "use_fake_router", False)
                and message.session_id == "user:primary" and getattr(message, "channel", None) == "web"
                and message.role == "user" and message.task_id is None
                and not any(block.get("kind") == "task_ref" for block in message.blocks)):
            lookup_activity = LookupActivity(self._ledger, self._bus, turn_id, message.id, owner, attempt)
            self._lookup_activity[turn_id] = lookup_activity
        try:
            decision, usage, reasoning = await self._model_decision(sys_prompt, user_prompt, turn_id, stream_fn, content.blocks, session_id=message.session_id, audit=audit, lookup_activity=lookup_activity, status=status)
            if not self._cloud and handles and _needs_dispatch_correction(decision, message.text):
                try:
                    decision, usage, retry_reasoning = await self._model_decision(sys_prompt, user_prompt + _CORRECTION_HINT, turn_id, stream_fn, None, session_id=message.session_id, audit=audit, lookup_activity=lookup_activity, status=status)
                    if reasoning is None:
                        reasoning = retry_reasoning
                except ModelCallError as exc:
                    if str(exc) == "turn_stopped":
                        raise
        finally:
            if lookup_activity is not None:
                lookup_activity.close()
                if self._lookup_activity.get(turn_id) is lookup_activity:
                    del self._lookup_activity[turn_id]
        plan = make_plan(turn_id, owner, attempt, decision, self._plugins, target=target_from_blocks(message.blocks), ledger=self._ledger, message=message, cloud=self._cloud, catalog=self._catalog)
        plan.tool_calls.extend(audit)
        return plan, usage, reasoning
    def claim_next(self, session_id: str) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            loop = self._loop
            if loop is None or loop.is_closed():
                return
            try:
                loop.call_soon_threadsafe(self.claim_next, session_id)
            except RuntimeError:
                return
            return
        asyncio.get_running_loop().create_task(self._claim_next(session_id))
    async def _claim_next(self, session_id: str) -> None:
        try:
            await self.recover(session_id)
        except Exception:
            logger.exception("claim_next failed for session %s", session_id)
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
    def schedule(self, turn_id: str, *, session_id: str = "user:primary", channel: str = "web") -> None:
        current = self._active.get(turn_id)
        if self._closing or (current is not None and not current.done()):
            return
        async def start() -> None:
            # Give a subsequent IM message a chance to enqueue behind this turn.
            # Web requests retain the immediate path used by the interactive UI.
            if channel != "web":
                await asyncio.sleep(0.015)
            return await self.process(turn_id, session_id=session_id, channel=channel)
        task = asyncio.create_task(start())
        self._active[turn_id] = task
        def forget(done):
            if self._active.get(turn_id) is done:
                self._active.pop(turn_id,None)
        task.add_done_callback(forget)
    async def recover(self, session_id: str | None = None) -> None:
        try:
            entries = await asyncio.to_thread(self._ledger.recoverable_entries, session_id)
        except Exception:
            logger.exception("recover failed for session %s", session_id)
            return
        for turn_id, sid, channel in entries:
            self.schedule(turn_id, session_id=sid, channel=channel)
    async def run_session(self, session_id: str, *, channel: str = "web") -> None:
        await self.recover(session_id)
