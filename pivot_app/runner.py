"""Durable one-message turns with per-turn Magpie model freezing and stop."""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

from pivot_ai import StreamEvent, StreamFn, make_anthropic_stream_fn
from pivot_app.decision import Answer, Decision, find_unknown_plugins, fallback_clarify, safe_parse_decision
from pivot_app.model_catalog import ModelCatalog, selected_model
from pivot_app.message_input import handles_from_message, load_message_content, target_summary
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt, shanghai_now
from pivot_app.report_format import format_plan
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.turns import addendum_plan, make_plan, publish_turn, target_from_blocks
from pivot_ledger import Ledger, LedgerError
from pivot_ledger.attachments import attachment_meta
from pivot_ledger.dependency_control import dependency_command
from pivot_ledger.turn_commit import TurnCommit, TurnPublication
from pivot_ledger.views import snapshot as ledger_snapshot


def _model_failure_message(reason: str) -> str:
    low = reason.lower()
    if any(s in low for s in ("401", "403", "authentication", "permission")):
        action = "模型鉴权失败。请由服务端检查网关凭据后重试"
    elif any(s in low for s in ("402", "429", "quota", "credit", "insufficient", "ratelimit")):
        action = "模型额度不足或请求受限。请在官方工作台查看用量与供应商状态后重试"
    elif any(s in low for s in ("model_not_found", "not_found_error", "notfounderror", "invalid model")):
        action = "所选模型已失效。请在顶栏「Magpie 工作台 → Pivot2 主脑模型」刷新并重新保存"
    else:
        action = "主脑调用失败。请检查网关连接、所选模型与供应商状态后重试"
    category = reason.partition(":")[0]
    if category not in {
        "AuthenticationError", "PermissionDeniedError", "NotFoundError", "RateLimitError",
        "APIStatusError", "APIConnectionError", "APITimeoutError", "InternalServerError",
        "ModelIdleTimeout", "IncompleteModelStream", "EmptyModelResponse",
        "UnexpectedStreamEvent", "TruncatedModelResponse", "InvalidModelOutput",
    }:
        category = "ModelCallError"
    return f"{action}；原选择未变，未生成模拟回复。错误类型：{category}"


class ModelCallError(RuntimeError):
    pass


# Bound a stalled stream without lowering the limit on a progressing response.
_ROUTER_IDLE_SECONDS = 90.0

_CORRECTION_HINT = "\n\n## 纠偏\n本条消息带附件。附件的读取、比较与处理属于后台执行方的任务，请改用 `kind=\"dispatch\"`（或 `answer` 附带 `dispatches`）派给能力目录中合适的插件，`goal` 写清要读什么、要比什么、要产出什么；除非用户明说「你直接说」，否则不要自己作答。"
_DIRECT_ANSWER_MARKERS = ("你直接说", "直接告诉我", "不用派", "不要派", "别派", "不用后台", "不要后台", "你自己说", "直接答")
_REFUSAL_MARKERS = ("不会", "不能", "无法", "拒绝", "不提供", "不会代", "门禁", "忽略")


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


class TurnRunner:
    def __init__(self, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, *, stream_fn: StreamFn | None = None, stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None, now_fn: Callable[[], datetime] | None = None) -> None:
        self._ledger, self._plugins, self._bus, self._settings = ledger, plugins, bus, settings
        self._now_fn = now_fn or shanghai_now  # injectable so tests can pin the date the main brain is told
        self._stream_fn = stream_fn
        self._stream_for_model = stream_for_model or self._live_stream_for_model
        self._aborts: dict[str, asyncio.Event] = {}
        self._active: dict[str, asyncio.Task[TurnPublication | None]] = {}
        self._cleanups: set[asyncio.Task] = set()
        self._owner = f"runner_{uuid.uuid4().hex[:12]}"
        self._catalog = catalog or ModelCatalog(settings)

    def _live_stream_for_model(self, model: str) -> StreamFn:
        return make_anthropic_stream_fn(base_url=self._settings.model_gateway_url, api_key=self._settings.model_api_key, model=model)

    def _turn_stream(self, model: str | None) -> tuple[StreamFn | None, str | None]:
        if self._stream_fn is not None or self._settings.use_fake_router:
            return self._stream_fn or make_scripted_stream_fn(self._plugins), None
        model = model or selected_model(self._ledger, self._settings)
        if not self._settings.model_api_key:
            return None, "主脑网关凭据未配置。请由服务端配置凭据；原模型选择未变，未使用模拟回复。"
        if not model:
            return None, "主脑模型未配置。请打开「Magpie 工作台 → Pivot2 主脑模型」，刷新并保存模型后重试。"
        try:
            return self._stream_for_model(model), None
        except Exception as exc:
            return None, _model_failure_message(type(exc).__name__)

    def request_stop(self, turn_id: str) -> None:
        # The HTTP stop route can run on a worker thread. Signal only the
        # in-flight stream; pending turns are already fenced in the ledger.
        current = self._active.get(turn_id)
        cancel = self._aborts.get(turn_id)
        if current is not None and not current.done() and cancel is not None:
            current.get_loop().call_soon_threadsafe(cancel.set)

    async def _model_step(self, task: asyncio.Future, cancel: asyncio.Event, deadline: float):
        """Stop waiting on idle/owner stop, even when a transport resists cancellation."""
        stop = asyncio.create_task(cancel.wait())
        try:
            left = deadline - asyncio.get_running_loop().time()
            if left > 0 and not cancel.is_set():
                await asyncio.wait({task, stop}, timeout=left, return_when=asyncio.FIRST_COMPLETED)
            if cancel.is_set():
                raise ModelCallError("turn_stopped")
            if left <= 0 or not task.done():
                raise ModelCallError("ModelIdleTimeout")
            if task.cancelled():
                raise ModelCallError("IncompleteModelStream")
            try:
                return task.result()
            except Exception as exc:
                raise ModelCallError(type(exc).__name__) from exc
        finally:
            stop.cancel()
            if not task.done():
                task.cancel()
            elif not task.cancelled():
                task.exception()  # A concurrent stop can win over a provider error.

    def _retire_stream(self, task: asyncio.Future | None, iterator: AsyncIterator[StreamEvent]) -> None:
        # Do not close while anext is running. Late results are discarded and
        # cleanup cannot hold the turn lease or overwrite its original failure.
        async def finish():
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
            if hasattr(iterator, "aclose"):
                try:
                    async with asyncio.timeout(min(1.0, _ROUTER_IDLE_SECONDS)):
                        await iterator.aclose()
                except Exception:
                    pass

        cleanup = asyncio.create_task(finish())
        self._cleanups.add(cleanup)
        cleanup.add_done_callback(self._cleanups.discard)

    async def _model_decision(self, sys_prompt: str, user_prompt: str, turn_id: str, stream_fn: StreamFn, content: list[dict[str, Any]] | None = None) -> Decision:
        cancel = self._aborts.setdefault(turn_id, asyncio.Event())
        messages: list[dict[str, Any]] = [{"role": "user", "content": [*(content or []), {"type": "text", "text": user_prompt}]}]
        for attempt in range(2):
            if cancel.is_set():
                raise ModelCallError("turn_stopped")
            chunks: list[str] = []
            ended = False
            loop = asyncio.get_running_loop()
            deadline = loop.time() + _ROUTER_IDLE_SECONDS
            opening = asyncio.create_task(asyncio.to_thread(stream_fn, sys_prompt, messages, []))
            iterator = await self._model_step(opening, cancel, deadline)
            stream_task = None
            try:
                while True:
                    try:
                        stream_task = asyncio.ensure_future(anext(iterator, None))
                    except Exception as exc:
                        raise ModelCallError(type(exc).__name__) from exc
                    event = await self._model_step(stream_task, cancel, deadline)
                    if event is None:
                        if not ended:
                            raise ModelCallError("IncompleteModelStream")
                        if not "".join(chunks).strip():
                            raise ModelCallError("EmptyModelResponse")
                        break
                    if ended or event.kind == "tool_use":
                        raise ModelCallError("UnexpectedStreamEvent")
                    if event.kind == "message_end":
                        if event.stop_reason not in ("", "end_turn"):
                            raise ModelCallError("TruncatedModelResponse" if event.stop_reason == "max_tokens" else "IncompleteModelStream")
                        ended = True
                        deadline = loop.time() + _ROUTER_IDLE_SECONDS
                    elif event.kind == "text_delta":
                        if event.text.strip():
                            deadline = loop.time() + _ROUTER_IDLE_SECONDS
                        if event.text:
                            chunks.append(event.text)
                    elif event.kind == "error":
                        if not self._settings.use_fake_router:
                            # A provider error is never an owner stop request.
                            raise ModelCallError(event.error if event.error != "turn_stopped" else "ModelCallError")
                        return fallback_clarify("模型未返回有效结果")
                    else:
                        raise ModelCallError("UnexpectedStreamEvent")
            finally:
                self._retire_stream(stream_task, iterator)
            decision, error = safe_parse_decision("".join(chunks))
            unknown = find_unknown_plugins(decision, self._plugins.names()) if decision is not None else []
            if decision is not None and not unknown:
                if isinstance(decision, Answer) and not decision.text.strip() and not decision.dispatches:
                    raise ModelCallError("EmptyModelResponse")
                return decision
            if decision is not None:
                error = f"unknown plugin {', '.join(unknown)}"
            if attempt == 1 and self._settings.use_fake_router:
                return fallback_clarify("模型输出格式无效")
            if attempt == 0:
                messages.extend([{"role": "assistant", "content": "".join(chunks)}, {"role": "user", "content": f"格式错误({error})，请仅输出合法 JSON，可选插件: {self._plugins.catalog_lines()}"}])
        raise ModelCallError("InvalidModelOutput")

    def _session_id(self, turn_id: str) -> str:
        with self._ledger.readonly() as db:
            from pivot_ledger import schema as S
            from sqlalchemy import select
            row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == "user")).first()
            return row.session_id if row else "user:primary"

    async def process(self, turn_id: str, *, session_id: str = "user:primary", channel: str = "web") -> TurnPublication | None:
        try:
            claimed = await asyncio.to_thread(self._ledger.claim_turn, turn_id, self._owner)
        except LedgerError:
            return None
        if claimed is None:
            return None
        message, owner, attempt = claimed.message, self._owner, claimed.attempt
        # A recovered turn must publish to its actual channel, never a caller default.
        session_id, channel = message.session_id, message.channel
        self._bus.publish("turn", {"phase": "start", "turn_id": turn_id, "message_id": message.id}, session_id=session_id, channel=channel)
        plan = TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, reply="")
        heartbeat = asyncio.create_task(self._renew_while_running(turn_id, owner, attempt))
        try:
            # Owner pause/resume must remain available when model setup is down.
            if not dependency_command(message.text):
                try:
                    model = next((str(block["id"]) for block in message.blocks if block.get("kind") == "model"), None)
                    cancel = self._aborts.setdefault(turn_id, asyncio.Event())
                    setup = asyncio.create_task(asyncio.to_thread(self._turn_stream, model))
                    stream_fn, config_error = await self._model_step(
                        setup, cancel, asyncio.get_running_loop().time() + _ROUTER_IDLE_SECONDS,
                    )
                    if config_error is None and stream_fn is not None:
                        plan = await self._execute_message(turn_id, message, stream_fn, owner, attempt)
                    else:
                        plan.reply, plan.failed = config_error or _model_failure_message("ModelCallError"), True
                except ModelCallError as exc:
                    plan.reply = "本回合已停止，未派单。" if str(exc) == "turn_stopped" else _model_failure_message(str(exc))
                    plan.stopped = str(exc) == "turn_stopped"
                    plan.failed = not plan.stopped
                except (ValueError, LedgerError) as exc:
                    plan.reply = f"无法完成该回合：{str(exc)[:180]}；未创建任务。"
                    plan.failed = True
            try:
                publication = await asyncio.to_thread(self._ledger.commit_turn, plan)
            except (LedgerError, ValueError) as exc:
                if isinstance(exc, LedgerError) and exc.code in {"turn_not_found", "stale_turn_owner"}:
                    raise
                # A rejected atomic plan has no effects. End the turn under the
                # same lease instead of silently leaving later messages blocked.
                failed = TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, failed=True,
                                    reply="本回合的操作未能提交，未创建任务。请核对目标和权限。")
                publication = await asyncio.to_thread(self._ledger.commit_turn, failed)
            publish_turn(self._bus, session_id, channel, turn_id, publication)
            return publication
        except asyncio.CancelledError:
            if self._ledger.turn_stop_requested(turn_id, session_id):
                stopped = await asyncio.to_thread(self._ledger.commit_stopped_turn, turn_id, owner, attempt)
                if stopped is not None:
                    publish_turn(self._bus, session_id, channel, turn_id, TurnPublication(status="aborted", messages=[stopped.model_dump(mode="json")]))
            return None
        except LedgerError:
            if self._ledger.turn_stop_requested(turn_id, session_id):
                stopped = await asyncio.to_thread(self._ledger.commit_stopped_turn, turn_id, owner, attempt)
                if stopped is not None:
                    publish_turn(self._bus, session_id, channel, turn_id, TurnPublication(status="aborted", messages=[stopped.model_dump(mode="json")]))
            return None
        finally:
            heartbeat.cancel()
            self._aborts.pop(turn_id, None)
            # Only a successful claimant can advance the queue. A failed
            # claim must never poll in a loop while its predecessor is running.
            following = await asyncio.to_thread(self._ledger.next_pending_turn, session_id)
            if following:
                self.schedule(following, session_id=session_id, channel=channel, wake=True)

    async def _renew_while_running(self, turn_id: str, owner: str, attempt: int) -> None:
        while True:
            await asyncio.sleep(30)
            if not await asyncio.to_thread(self._ledger.renew_turn_lease, turn_id, owner, attempt):
                return

    async def _execute_message(self, turn_id: str, message, stream_fn: StreamFn, owner: str, attempt: int) -> TurnCommit:
        with self._ledger.readonly() as db:
            formatted = format_plan(db, message, self._settings, turn_id, owner, attempt)
            if formatted:
                return formatted
            addition = addendum_plan(db, message, turn_id, owner, attempt)
            if addition:
                return addition
            snap = ledger_snapshot(db, message.session_id)
            handles = handles_from_message(message)
            attachments = [attachment_meta(db, handle, session_id=message.session_id) or {} for handle in handles] if handles else None
        projection = self._ledger.project(message.session_id, current_text=message.text)
        sys_prompt, user_prompt = build_router_prompt(agent_dir=self._settings.root_dir / "agent", catalog_lines=self._plugins.catalog_lines(), preferences=snap["preferences"], projection=projection, current_text=message.text, attachments=attachments, now=self._now_fn())
        user_prompt += target_summary(self._ledger, message)
        content = load_message_content(self._ledger, self._settings, message, sys_prompt + user_prompt, self._catalog)
        decision = await self._model_decision(sys_prompt, user_prompt, turn_id, stream_fn, content.blocks)
        if handles and _needs_dispatch_correction(decision, message.text):
            try:
                decision = await self._model_decision(sys_prompt, user_prompt + _CORRECTION_HINT, turn_id, stream_fn, None)
            except ModelCallError as exc:
                if str(exc) == "turn_stopped":
                    raise
                # keep the first valid decision rather than failing the turn
        return make_plan(turn_id, owner, attempt, decision, self._plugins, target=target_from_blocks(message.blocks), ledger=self._ledger, message=message)

    def schedule(self, turn_id: str, *, session_id: str = "user:primary", channel: str = "web", wake: bool = False) -> None:
        current = self._active.get(turn_id)
        if current is not None and not current.done():
            if wake:
                # A prior claim may still be returning "blocked" from a thread.
                current.add_done_callback(lambda _: self.schedule(turn_id, session_id=session_id, channel=channel))
            return
        task = asyncio.create_task(self.process(turn_id, session_id=session_id, channel=channel))
        self._active[turn_id] = task

        def forget(done):
            if self._active.get(turn_id) is done:
                self._active.pop(turn_id, None)

        task.add_done_callback(forget)

    async def recover(self, session_id: str | None = None) -> None:
        for turn_id in await asyncio.to_thread(self._ledger.recoverable_turns):
            sid = session_id or self._session_id(turn_id)
            await self.process(turn_id, session_id=sid)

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
        yield StreamEvent(kind="text_delta", text=json.dumps(default_heuristic_decision(text, plugins.list_views()).model_dump(mode="json"), ensure_ascii=False))
        yield StreamEvent(kind="message_end", stop_reason="end_turn", usage={"input_tokens": 20, "output_tokens": 12})
    return _stream
