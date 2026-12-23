"""Durable one-message turns with per-turn Magpie model freezing and stop."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from pivot_loop import run_turn
from pivot_tools.lookup import make_lookup_tool
from pivot_ai import StreamEvent, StreamFn, make_anthropic_stream_fn
from pivot_app.coordinator import InvalidDecision
from pivot_app.decision import Answer, Decision, find_unknown_plugins, fallback_clarify, safe_parse_decision
from pivot_app.live_status import TurnStatusEmitter
from pivot_app.lookup_activity import LookupActivity
from pivot_app.model_catalog import ModelCatalog, selected_model
from pivot_app.model_text import MODEL_ERRORS, TIMEOUT_ERRORS, TextStreamError
from pivot_app.message_input import handles_from_message, load_message_content, target_summary
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt, shanghai_now
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan, publish_turn, target_from_blocks
from pivot_ledger import Ledger, LedgerError
from pivot_ledger import schema as S
from pivot_ledger.attachments import attachment_meta
from pivot_ledger.turn_commit import TurnCommit, TurnPublication
from pivot_ledger.views import preferences

logger = logging.getLogger("pivot_app.runner")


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
    # The transport can include request details after the category. Never echo
    # an opaque upstream string as an error type.
    if category not in MODEL_ERRORS:
        category = "ModelError"
    return f"{action}；原选择未变，未生成模拟回复。错误类型：{category}"


class ModelCallError(RuntimeError):
    pass


_CORRECTION_HINT = "\n\n## 纠偏\n本条消息带附件。附件的读取、比较与处理属于后台执行方的任务，请改用 `kind=\"dispatch\"`（或 `answer` 附带 `dispatches`）派给能力目录中合适的插件，`goal` 写清要读什么、要比什么、要产出什么；除非用户明说「你直接说」，否则不要自己作答。"
_DIRECT_ANSWER_MARKERS = ("你直接说", "直接告诉我", "不用派", "不要派", "别派", "不用后台", "不要后台", "你自己说", "直接答")
_REFUSAL_MARKERS = ("不会", "不能", "无法", "拒绝", "不提供", "不会代", "门禁", "忽略")


MAX_THINKING_CHARS = 4000


def _reasoning_block(parts: list[str], duration_ms: int | None) -> dict[str, Any] | None:
    """One `reasoning` block from real `thinking_delta` text, or None when there was none.

    A duration with no thinking text is not a reasoning row: nothing is invented to go
    with it. The text is clipped only to the message text budget; no wording is added.
    """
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
    """Deterministic guard: a message carrying attachments must not be answered from memory by the main brain.

    Skipped when the user asked for a direct answer, or when the answer is a refusal / gate notice
    (safety answers must never be turned into a dispatch by a retry).
    """
    if not isinstance(decision, Answer) or decision.dispatches:
        return False
    if _wants_direct_answer(text) or any(marker in decision.text for marker in _REFUSAL_MARKERS):
        return False
    return True


def equipment_labels(ledger: Ledger, session_id: str) -> list[str]:
    """Names of enabled capabilities the session's focused task could carry (ADR-0006 §11).

    The focused task decides the access tier: a readonly task must not be told about write-tier capabilities
    it will never get. With no focused task the narrowest tier is assumed.
    """
    from pivot_ledger.equipment import library_entries, may_carry

    with ledger.readonly() as db:
        sess = db.get(S.Session, session_id)
        focused = db.get(S.Task, sess.focus_task_id) if sess is not None and sess.focus_task_id else None
        access = focused.access if focused is not None else "readonly"
        return [entry["name"] for _key, entry in sorted(library_entries(db).items()) if entry.get("enabled", True) and may_carry(entry, access=access, executor="claude-code")]


class TurnRunner:
    def __init__(self, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, *, stream_fn: StreamFn | None = None, stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None, now_fn: Callable[[], datetime] | None = None, host: Any | None = None) -> None:
        self._ledger, self._plugins, self._bus, self._settings = ledger, plugins, bus, settings
        self._host = host
        self._now_fn = now_fn or shanghai_now  # injectable so tests can pin the date the main brain is told
        self._stream_fn = stream_fn
        self._stream_for_model = stream_for_model or self._live_stream_for_model
        self._aborts: dict[str, asyncio.Event] = {}
        self._active: dict[str, asyncio.Task[None]] = {}
        self._lookup_activity: dict[str, LookupActivity] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closing = False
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
        return make_anthropic_stream_fn(base_url=self._settings.model_gateway_url, api_key=self._settings.model_api_key, model=model)

    def _turn_stream(self, model: str | None) -> tuple[StreamFn | None, str | None]:
        if self._cloud:
            try:
                # Explicitly pinned to the model captured at message acceptance.
                return self._live_stream_for_model(model or ""), None
            except ValueError:
                return None, "请在「Magpie」选择并验证模型，确认后再发送。本轮未调用模型，也未创建任务。"
        if self._stream_fn is not None or self._settings.use_fake_router:
            return self._stream_fn or make_scripted_stream_fn(self._plugins), None
        model = model or selected_model(self._ledger, self._settings)
        if not model:
            return None, "主脑模型未配置。请打开「Magpie 工作台 → Pivot2 主脑模型」，刷新并保存模型后重试。"
        # An empty gateway credential is not a configuration error: local Magpie accepts
        # anonymous /v1/messages calls. Let the gateway decide; _model_failure_message
        # reports a real rejection instead of guessing before the request goes out.
        try:
            return self._stream_for_model(model), None
        except ValueError:
            return None, "当前所选主脑模型不在已验证的 Magpie 目录中，请在「Magpie」刷新并重新选择。"

    def request_stop(self, turn_id: str) -> None:
        activity = self._lookup_activity.get(turn_id)
        if activity is not None:
            activity.close()
        # A queued turn is already stopped durably. Do not allocate a new flag
        # that no running task will ever clear.
        cancel = self._aborts.get(turn_id)
        if cancel is not None:
            cancel.set()
        current = self._active.get(turn_id)
        if current is not None and not current.done():
            current.cancel()

    async def _model_decision(self, sys_prompt: str, user_prompt: str, turn_id: str, stream_fn: StreamFn, content: list[dict[str, Any]] | None = None, *, session_id=None, audit=None, lookup_activity: LookupActivity | None = None, status: TurnStatusEmitter | None = None) -> tuple[Decision, dict[str, Any], dict[str, Any] | None]:
        """Return (decision, message_end usage of the final model round, reasoning block).

        The reasoning block is None unless the upstream stream really emitted thinking
        text; a `text_delta` is never reclassified as thinking.
        """
        cancel = self._aborts.setdefault(turn_id, asyncio.Event())
        messages: list[dict[str, Any]] = [{"role": "user", "content": [*(content or []), {"type": "text", "text": user_prompt}]}]
        usage: dict[str, Any] = {}
        for attempt in range(2):
            if cancel.is_set():
                raise ModelCallError("turn_stopped")
            chunks: list[str] = []
            thinking: list[str] = []
            thinking_duration_ms: int | None = None
            usage = {}
            tools = []
            if session_id and not self._cloud:
                lookup = make_lookup_tool(self._ledger, session_id)
                tools.append(lookup_activity.instrument(lookup) if lookup_activity else lookup)
            if status is not None:
                status.publish("connecting", "正在连接模型并分析需求…" if not attempt else "正在重新分析并整理方案…", force=True)
            async for event in run_turn(sys_prompt, messages, tools, stream_fn, cancel_event=cancel, max_rounds=4, on_live=status.on_live if status is not None else None):
                if event.kind == "turn_end":
                    chunks = [event.text]
                    usage = event.usage
                elif event.kind == "tool_start":
                    if audit is not None:
                        audit.append({"name": event.tool_name})
                    if status is not None:
                        status.tool_start(event)
                elif event.kind == "tool_end" and status is not None:
                    status.tool_end(event)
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
                        return fallback_clarify(event.error), usage, _reasoning_block(thinking, thinking_duration_ms)
                    if not attempt and event.error in ('APIStatusError', 'APIConnectionError', 'APITimeoutError'):
                        if status is not None:
                            status.publish("retrying", "模型响应波动，正在自动重试…", force=True)
                        await asyncio.sleep(1.5)
                        break
                    raise ModelCallError(event.error)
            if not chunks:
                continue
            decision, error = safe_parse_decision("".join(chunks))
            unknown = find_unknown_plugins(decision, self._plugins.names()) if decision is not None else []
            siblings = getattr(decision, 'dispatches', [])
            if any(
                    'after_task' not in child.model_fields_set and not child.after_tasks for child in siblings[1:]):
                error = '每一后续派单须显式指定 after_task，独立项填 null，依赖第一项填 "@1"'
                decision = None
            if decision and siblings:
                from pivot_app.routing import check_plan
                issue = check_plan(decision, user_prompt.split('## 当前用户消息\n')[-1])
                if issue:
                    error, decision = issue, None
            if decision is not None and not unknown:
                return decision, usage, _reasoning_block(thinking, thinking_duration_ms)
            if decision is not None:
                error = f"unknown plugin {', '.join(unknown)}"
            if attempt == 1 and self._settings.use_fake_router:
                return fallback_clarify(error or "invalid_output"), usage, _reasoning_block(thinking, thinking_duration_ms)
            if attempt == 0:
                if status is not None:
                    status.publish("retrying", "正在按格式重新整理答复…", force=True)
                messages.extend([{"role": "assistant", "content": "".join(chunks)}, {"role": "user", "content": f"格式错误({error})，请仅输出合法 JSON，可选插件: {self._plugins.catalog_lines()}"}])
        raise ModelCallError("InvalidModelOutput")

    def _is_coordinated(self, task_id):
        with self._ledger.readonly() as db:
            task = db.get(S.Task, task_id)
            return bool(task and task.dispatch_spec)

    async def process(self, turn_id: str, *, session_id: str = "user:primary", channel: str = "web") -> TurnPublication | None:
        try:
            claimed = await asyncio.to_thread(self._ledger.claim_turn, turn_id, self._owner)
        except LedgerError:
            return None
        if claimed is None:
            return None
        message, owner, attempt = claimed.message, self._owner, claimed.attempt
        if message.role=='user':
            self._bus.publish("turn", {"phase": "start", "turn_id": turn_id, "message_id": message.id}, session_id=session_id, channel=channel)
        from pivot_ledger.presentation import eligible, request_mode
        presentation = False
        if not claimed.batch and request_mode(message):
            with self._ledger.readonly() as db:
                presentation = eligible(db.get(S.Task, message.task_id))
        if self._cloud and (message.task_id or message.role != "user"):
            stream_fn, config_error = None, "云端暂不支持续作或调度 Worker，原任务未改动。"
        elif presentation:
            stream_fn, config_error = None, None  # The fenced commit selects and reads the current source.
        else:
            stream_fn, config_error = self._turn_stream(next((str(block["id"]) for block in message.blocks if block.get("kind") == "model"), None))
        plan = TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, reply=config_error or "")
        reasoning: dict[str, Any] | None = None
        heartbeat = asyncio.create_task(self._renew_while_running(turn_id, owner, attempt, asyncio.current_task()))
        started = time.monotonic()
        usage: dict[str, Any] = {}
        try:
            plan.failed = bool(config_error)
            if config_error:
                plan.failure_kind = "config"
            if config_error is None and stream_fn is not None:
                try:
                    if message.session_id.startswith('daily:'):
                        from pivot_app.daily import answer
                        plan,usage,reasoning = await asyncio.wait_for(answer(self,message,stream_fn,owner,attempt),120)
                    elif message.task_id and self._is_coordinated(message.task_id):
                        from pivot_app.coordinator import decide
                        plan,usage,reasoning = await asyncio.wait_for(decide(self,message,stream_fn,owner,attempt),120)
                    else:
                        plan, usage, reasoning = await asyncio.wait_for(
                            self._execute_message(turn_id, message, stream_fn, owner, attempt), 120)
                except ModelCallError as exc:
                    plan.reply = "本回合已停止，未派单。" if str(exc) == "turn_stopped" else _model_failure_message(str(exc))
                    plan.stopped = str(exc) == "turn_stopped"
                    plan.failed = not plan.stopped
                    plan.failure_kind = "timeout" if str(exc) in TIMEOUT_ERRORS else "model"
                except TimeoutError:
                    plan.failure_kind = "timeout"
                    plan.reply = _model_failure_message("TimeoutError")
                    plan.failed = True
                except (ValueError, LedgerError, RuntimeError) as exc:
                    # Coordinator streams signal model errors as RuntimeError.
                    logger.warning("turn %s failed (%s): %s", turn_id, type(exc).__name__, str(exc)[:200])
                    category = str(exc).partition(":")[0].strip()
                    if isinstance(exc, InvalidDecision):
                        plan.failure_kind = "schema"
                    elif category in TIMEOUT_ERRORS:
                        plan.failure_kind = "timeout"
                    elif isinstance(exc, TextStreamError) or category in MODEL_ERRORS or category == "IncompleteModelStream":
                        plan.failure_kind = "model"
                    if isinstance(exc, TextStreamError) or category in TIMEOUT_ERRORS or category == "IncompleteModelStream":
                        plan.reply = _model_failure_message(category)
                    else:
                        plan.reply = f"无法完成该回合：{str(exc)[:180]}；未创建任务。"
                    plan.failed = True
            # This turn's model usage plus its wall-clock time, kept on the turn_recorded event detail.
            plan.usage = {**usage, "duration_ms": int((time.monotonic() - started) * 1000)}
            plan.reasoning = reasoning
            plan.batch,plan.version = claimed.batch,claimed.version
            # A renewal after a successful commit would see a terminal row and
            # could cancel publication. The commit checks the owner under lock.
            heartbeat.cancel()
            publication = await self._commit_decision(plan, claimed)
            publish_turn(self._bus, session_id, channel, turn_id, publication)
            return publication
        except asyncio.CancelledError:
            # Only the stop route records user intent. Lease loss and shutdown
            # leave unfinished input recoverable after the current deadline.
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
                # The total inference deadline is below the original 300s lease.
                # A transient DB error alone is not proof of lost ownership.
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
        audit = []
        labels = await asyncio.to_thread(equipment_labels, self._ledger, message.session_id)
        sys_prompt, user_prompt = build_router_prompt(agent_dir=self._settings.root_dir / "agent", catalog_lines=self._plugins.catalog_lines(), preferences=prefs, projection=projection, current_text=message.text, attachments=attachments, now=self._now_fn(), target_summary=target, equipment_labels=labels)
        from pivot_app.routing import RULES
        sys_prompt += RULES
        if self._cloud:
            sys_prompt += "\n云端仅提供问答，没有可用的 Worker 或工具。不得声称已派单或已执行。需要实际执行时明确说明尚未启用 Worker。"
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
                    # keep the first valid decision rather than failing the turn
        finally:
            if lookup_activity is not None:
                lookup_activity.close()
                if self._lookup_activity.get(turn_id) is lookup_activity:
                    del self._lookup_activity[turn_id]
        plan = make_plan(turn_id, owner, attempt, decision, self._plugins, target=target_from_blocks(message.blocks), ledger=self._ledger, message=message, cloud=self._cloud)
        plan.tool_calls.extend(audit)
        return plan, usage, reasoning

    def claim_next(self, session_id: str) -> None:
        """Hand the same session's next pending message to its own task.

        The pending message's own channel is used, so IM turns are not republished
        as web. No retry storm: claim_turn's predecessor check keeps the session
        serial, and the 15s recover loop is the crash-safety net if this fails.
        The blocking reads run in a thread and the hand-off is posted back to the
        running loop (also from sync thread-pool routes); no loop of its own.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            # Called off the loop (sync route thread): post to the app's loop instead of
            # scheduling on whatever loop the thread happens to have, and never a new one.
            loop = self._loop
            if loop is None or loop.is_closed():
                return
            try:
                loop.call_soon_threadsafe(self.claim_next, session_id)
            except RuntimeError:
                return
            return
        # On the loop: the blocking reads run in a thread; the hand-off comes back here.
        asyncio.get_running_loop().create_task(self._claim_next(session_id))

    async def _claim_next(self, session_id: str) -> None:
        try:
            await self.recover(session_id)
        except Exception:
            logger.exception("claim_next failed for session %s", session_id)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """The app's own event loop, for hand-offs posted from sync routes. No new loop is made."""
        self._loop = loop

    def schedule(self, turn_id: str, *, session_id: str = "user:primary", channel: str = "web") -> None:
        current = self._active.get(turn_id)
        if self._closing or (current is not None and not current.done()):
            return
        task = asyncio.create_task(self.process(turn_id, session_id=session_id, channel=channel))
        self._active[turn_id] = task
        def forget(done):
            if self._active.get(turn_id) is done:
                self._active.pop(turn_id,None)
        task.add_done_callback(forget)

    async def recover(self, session_id: str | None = None) -> None:
        """Crash-safety sweep only: hand each recoverable turn to its own task, never await it.

        With `session_id`, only that session's turns are recovered: another session's
        turn is never scheduled under the given session's name.
        """
        try:
            entries = await asyncio.to_thread(self._ledger.recoverable_entries, session_id)
        except Exception:
            logger.exception("recover failed for session %s", session_id)
            return
        for turn_id, sid, channel in entries:
            self.schedule(turn_id, session_id=sid, channel=channel)

    async def run_session(self, session_id: str, *, channel: str = "web") -> None:
        await self.recover(session_id)


def make_scripted_stream_fn(plugins: PluginRegistry) -> StreamFn:
    async def _stream(system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        from pivot_app.scripted import default_heuristic_decision
        import json
        content = messages[-1]["content"] if messages else ""
        if isinstance(content, list):
            text = "\n".join(str(block.get("text", "")) for block in content if isinstance(block, dict) and block.get("type") == "text")
        else:
            text = str(content)
        text = text.split("## 当前用户消息\n", 1)[-1]
        if system.startswith('你是单卡协调代理'):
            data = json.loads(content[0]["text"] if isinstance(content, list) else content)
            if not data['jobs']:
                decision = dict(action='run',reply='安排执行',jobs=[dict(goal=data['goal'][:1400])])
            elif all(j['state']=='done' for j in data['jobs']):
                decision = dict(action='done',reply=data['jobs'][0]['result'] or '收到执行回执')
            else:
                decision = dict(action='wait',reply='等待执行回执',
                                keep_jobs=[j['id'] for j in data['jobs'] if j['state'] in ('pending','leased')])
            yield StreamEvent(kind="text_delta", text=json.dumps(decision))
            yield StreamEvent(kind="message_end", stop_reason="end_turn")
            return
        yield StreamEvent(kind="text_delta", text=json.dumps(default_heuristic_decision(text, plugins.list_views()).model_dump(mode="json"), ensure_ascii=False))
        yield StreamEvent(kind="message_end", stop_reason="end_turn", usage={"input_tokens": 20, "output_tokens": 12})
    return _stream
