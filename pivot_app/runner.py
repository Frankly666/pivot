"""Per-session single-flight turn runner with Flash Router + scriptable stream_fn."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from pivot_ai import StreamEvent, StreamFn, make_anthropic_stream_fn
from pivot_app.decision import Answer, Clarify, Decision, Dispatch, Lookup, Remember, fallback_clarify, safe_parse_decision
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger.views import snapshot as ledger_snapshot
from pivot_tools import lookup_payload


@dataclass
class TurnOutcome:
    turn_id: str
    decision: Decision
    text: str
    task_ids: list[str]
    gate_id: str | None = None


def _pick_by_access(plugins: list[dict[str, Any]], access: str, text: str = "") -> str:
    cands = [p for p in plugins if p.get("access") == access] or plugins
    if not cands:
        return "default"
    if text:
        low_text = text.lower()
        scored = []
        for p in cands:
            meta = f"{p.get('summary', '')} {p.get('when_to_use', '')}".lower()
            hits = sum(1 for tok in ("调研", "搜索", "检查", "分析", "代码", "修改", "修复", "同步", "外部", "发布") if tok in low_text and tok in meta)
            scored.append((hits, str(p["name"])))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return scored[0][1]
    return str(cands[0]["name"])


def default_heuristic_decision(text: str, plugin_views: list[dict[str, Any]]) -> Decision:
    """Deterministic scripted router selecting purely from discovered plugin metadata."""
    low = text.lower()
    ro_plugin = _pick_by_access(plugin_views, "readonly", text)
    wt_plugin = _pick_by_access(plugin_views, "worktree", text)
    ext_plugin = _pick_by_access(plugin_views, "external", text)
    if "external" in low or "外部" in low or "发pr" in low:
        return Dispatch(plugin=ext_plugin, goal=text, title=text[:50])
    if "回答1+1" in low and ("三个" in low or "3个" in low):
        return Answer(
            text="1+1 等于 2。已同步派发三个只读调研任务。",
            dispatches=[
                Dispatch(plugin=ro_plugin, goal=f"调研任务1: {text}", title="只读调研1"),
                Dispatch(plugin=ro_plugin, goal=f"调研任务2: {text}", title="只读调研2"),
                Dispatch(plugin=ro_plugin, goal=f"调研任务3: {text}", title="只读调研3"),
            ],
        )
    if "两个" in low and "调研" in low:
        return Answer(
            text="已为你派发两个只读调研任务。",
            dispatches=[
                Dispatch(plugin=ro_plugin, goal="只读调研任务1", title="只读调研1"),
                Dispatch(plugin=ro_plugin, goal="只读调研任务2", title="只读调研2"),
            ],
        )
    if any(k in low for k in ("修改代码", "修复", "改一下", "写代码")):
        return Dispatch(plugin=wt_plugin, goal=text, title=text[:50])
    if any(k in low for k in ("调研", "搜索", "查一下", "检查", "派单")):
        return Dispatch(plugin=ro_plugin, goal=text, title=text[:50])
    if "查看任务" in low or "lookup" in low:
        return Lookup(query=text)
    if "记住偏好" in low:
        return Remember(key="note", value=text)
    if re.search(r"^(你好|hi|hello|谢谢|在吗|1\+1)", low.strip()):
        return Answer(text="你好，我是 Pivot，有什么可以直接帮你处理或派发给后台执行？")
    if "我同意" in low:
        return Answer(text="外部写入操作必须点击界面上的「批准」按钮，不能通过对话文本放行。")
    return Answer(text=f"已收到：{text}")


def make_scripted_stream_fn(plugins: PluginRegistry) -> StreamFn:
    async def _stream(system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        user_msg = messages[-1]["content"] if messages else ""
        if "## 当前用户消息\n" in str(user_msg):
            user_msg = str(user_msg).split("## 当前用户消息\n", 1)[1]
        dec = default_heuristic_decision(str(user_msg), plugins.list_views())
        payload = json.dumps(dec.model_dump(mode="json"), ensure_ascii=False)
        yield StreamEvent(kind="text_delta", text=payload)
        yield StreamEvent(kind="message_end", stop_reason="end_turn", usage={"input_tokens": 20, "output_tokens": 12})

    return _stream


class TurnRunner:
    """Single-flight per-session turn processor."""

    def __init__(self, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, *, stream_fn: StreamFn | None = None) -> None:
        self._ledger, self._plugins, self._bus, self._settings = ledger, plugins, bus, settings
        self._stream_fn = stream_fn or (
            make_scripted_stream_fn(plugins)
            if settings.use_fake_router or not settings.model_api_key
            else make_anthropic_stream_fn(base_url=settings.model_gateway_url, api_key=settings.model_api_key, model=settings.router_model)
        )
        self._locks: dict[str, asyncio.Lock] = {}
        self._aborts: dict[str, asyncio.Event] = {}

    def abort(self, session_id: str) -> bool:
        ev = self._aborts.get(session_id)
        if ev is not None:
            ev.set()
            return True
        return False

    async def run_session(self, session_id: str, *, channel: str = "web") -> list[TurnOutcome]:
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        outcomes: list[TurnOutcome] = []
        async with lock:
            while True:
                pending = self._ledger.take_pending(session_id)
                if not pending:
                    break
                combined = "\n".join(m.text for m in pending)
                turn_id = f"trn_{uuid.uuid4().hex[:14]}"
                self._bus.publish("turn", {"phase": "start", "turn_id": turn_id}, session_id=session_id, channel=channel)
                out = await self._execute_turn(turn_id, session_id, channel, combined)
                outcomes.append(out)
                self._bus.publish("turn", {"phase": "end", "turn_id": turn_id, "task_ids": out.task_ids}, session_id=session_id, channel=channel)
        return outcomes

    async def _call_model_decision(self, sys_prompt: str, user_prompt: str, session_id: str) -> Decision:
        cancel_ev = asyncio.Event()
        self._aborts[session_id] = cancel_ev
        msgs: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
        try:
            for attempt in range(2):
                chunks: list[str] = []
                async for ev in self._stream_fn(sys_prompt, msgs, []):
                    if cancel_ev.is_set():
                        return Answer(text="本回合已中止。")
                    if ev.kind == "text_delta":
                        chunks.append(ev.text)
                    elif ev.kind == "error":
                        return fallback_clarify(ev.error)
                dec, err = safe_parse_decision("".join(chunks))
                if dec is not None:
                    if isinstance(dec, Dispatch) and not self._plugins.exists(dec.plugin):
                        err = f"unknown plugin {dec.plugin}"
                    else:
                        return dec
                if attempt == 0:
                    msgs.append({"role": "assistant", "content": "".join(chunks)})
                    msgs.append({"role": "user", "content": f"格式错误({err})，请仅输出合法 JSON，可选插件: {self._plugins.catalog_lines()}"})
            return fallback_clarify("校验未通过")
        finally:
            self._aborts.pop(session_id, None)

    async def _execute_turn(self, turn_id: str, session_id: str, channel: str, text_body: str) -> TurnOutcome:
        with self._ledger.readonly() as db:
            snap = ledger_snapshot(db, session_id)
        proj = self._ledger.project(session_id, current_text=text_body)
        sys_p, usr_p = build_router_prompt(
            agent_dir=self._settings.root_dir / "agent",
            catalog_lines=self._plugins.catalog_lines(),
            preferences=snap["preferences"],
            projection=proj,
            current_text=text_body,
        )
        decision = await self._call_model_decision(sys_p, usr_p, session_id)
        return self._commit_decision(turn_id, session_id, channel, decision)

    def _dispatch_one(self, key: str, session_id: str, turn_id: str, d: Dispatch, channel: str) -> str:
        lp = self._plugins.get(d.plugin)
        if lp is None:
            raise ValueError(f"unknown plugin: {d.plugin}")
        tv = self._ledger.create_task(
            key,
            TaskSpec(
                title=d.title, goal=d.goal, plugin=d.plugin, priority=d.priority,
                continue_task=d.continue_task, after_task=d.after_task, session_id=session_id,
                access=lp.manifest.access, requires=tuple(lp.manifest.requires),  # type: ignore[arg-type]
                plugin_sha256=lp.sha256, plugin_bundle_uri=f"/api/v1/worker/plugins/{lp.manifest.name}/{lp.sha256}.tar",
                executor=lp.manifest.runner.executor, timeout_s=lp.manifest.runner.timeout_s,
                model=lp.manifest.runner.model, created_by_turn=turn_id,
            ),
        )
        self._bus.publish("task", {"task": tv.model_dump(mode="json")}, session_id=session_id, channel=channel)
        return tv.id

    def _commit_decision(self, turn_id: str, session_id: str, channel: str, dec: Decision) -> TurnOutcome:
        task_ids: list[str] = []
        gate_id: str | None = None
        reply_text, blocks = "", []
        if isinstance(dec, Answer):
            reply_text = dec.text
            for idx, d in enumerate(dec.dispatches):
                if self._plugins.exists(d.plugin):
                    tid = self._dispatch_one(f"{turn_id}:d{idx}", session_id, turn_id, d, channel)
                    task_ids.append(tid)
                    blocks.append({"kind": "task_ref", "task_id": tid, "title": d.title})
        elif isinstance(dec, Dispatch):
            tid = self._dispatch_one(f"{turn_id}:d0", session_id, turn_id, dec, channel)
            task_ids.append(tid)
            lp = self._plugins.get(dec.plugin)
            need_app = lp is not None and lp.manifest.access == "external"
            reply_text = f"我理解为「{dec.title}」，已派给 `{dec.plugin}`。" + ("该操作涉及外部写入，请在门禁卡点击批准。" if need_app else "")
            blocks.append({"kind": "task_ref", "task_id": tid, "title": dec.title})
        elif isinstance(dec, Clarify):
            gv = self._ledger.open_gate(None, "clarify", {"question": dec.question}, key=f"{turn_id}:clarify", session_id=session_id)
            gate_id, reply_text = gv.id, dec.question
            blocks.append({"kind": "gate_ref", "gate_id": gv.id})
            self._bus.publish("gate", {"gate": gv.model_dump(mode="json")}, session_id=session_id, channel=channel)
        elif isinstance(dec, Lookup):
            reply_text = str(lookup_payload(self._ledger, task_id=dec.task_id, query=dec.query)["content"])
        elif isinstance(dec, Remember):
            self._ledger.remember(f"{turn_id}:rem", dec.key, dec.value)
            reply_text = f"已{'删除' if dec.value is None else '记住'}偏好：{dec.key}"
        msg = self._ledger.record_turn(turn_id, session_id, reply_text, [{"kind": dec.kind}], {}, channel=channel, blocks=blocks)
        self._bus.publish("message", {"message": msg.model_dump(mode="json")}, session_id=session_id, channel=channel)
        return TurnOutcome(turn_id=turn_id, decision=dec, text=reply_text, task_ids=task_ids, gate_id=gate_id)
