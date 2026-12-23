"""Pure conversion from a validated Router decision to an atomic Ledger plan."""
from __future__ import annotations

import operator
import re
from fractions import Fraction
from typing import Any

from sqlalchemy import select

from pivot_ledger import schema as S
from pivot_app.decision import Answer, Calculation, Clarify, Decision, Dispatch, Lookup, Remember, TaskStatus
from pivot_app.handoff import requested_handoff, task_heading
from pivot_app.plugin import PluginRegistry
from pivot_app.message_input import handles_from_message
from pivot_app.model_catalog import is_gateway_model_id
from pivot_ledger.attachments import attachment_meta
from pivot_ledger import TaskSpec
from pivot_ledger.turn_commit import TurnCommit, TurnEffect


from pivot_app.executor_catalog import DEFAULT_EXECUTORS

WORKER_MODEL_PREF_KEY = "model.worker"

# Executor names in plugin manifests -> settings(namespace="executor") profile keys.
EXECUTOR_PROFILE_KEYS = DEFAULT_EXECUTORS.profile_keys()

_OPERATIONS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "×": operator.mul,
               "/": operator.truediv, "÷": operator.truediv}
_TASK_STATES = {"queued": "排队中", "working": "执行中", "waiting": "等待中",
                "done": "已完成", "failed": "失败", "cancelled": "已取消"}


def _immediate_reply(request: Calculation | TaskStatus | None, message, ledger) -> str:
    """The model may point to a source, never supply the value or a receipt."""
    if not request or not message or message.role != "user":
        return ""
    if isinstance(request, Calculation):
        expr = request.expression
        parts = re.fullmatch(r"([0-9]{1,12}) *([-+*/×÷]) *([0-9]{1,12})", expr)
        if not parts or expr not in message.text:
            return ""
        # Reject a slice of a longer number, decimal or compound expression.
        token = r"[A-Za-z0-9._+*/×÷%()^-]"
        compact = re.sub(r"\s*([-+*/×÷%()^])\s*", r"\1", message.text)
        if not re.search(rf"(?<!{token}){re.escape(expr.replace(' ', ''))}(?!{token})", compact):
            return ""
        a, op, b = parts.groups()
        if op in ("/", "÷") and not int(b):
            return ""
        result = _OPERATIONS[op](Fraction(a), Fraction(b))
        return f"{expr} = {result}。"
    if isinstance(request, TaskStatus) and ledger is not None:
        tid = request.task_id
        if not re.search(rf"(?<![a-zA-Z0-9_]){re.escape(tid)}(?![a-zA-Z0-9_])", message.text):
            return ""
        with ledger.readonly() as db:
            state = db.scalar(select(S.Task.state).where(S.Task.session_id == message.session_id, S.Task.id == tid))
        if state in _TASK_STATES:
            return f"此前任务 {tid} 查询时的状态：{_TASK_STATES[state]}。"
    return ""


def resolve_worker_model(ledger, executor: str, plugin_model: str | None, *, requested=None) -> str | None:
    """Composer 工作机 preference -> executor profile -> plugin manifest model.

    The resolved value is passed to the Worker as the job envelope's model, so the
    Worker's CLI uses the same gateway id the operator selected.
    """
    if requested:
        return requested
    if ledger is not None:
        with ledger.readonly() as db:
            if requested == "":
                profile = db.get(S.Setting, ("executor", executor))
                return (profile.value.get("model") if profile else None) or plugin_model
            pref = db.get(S.Setting, ("preference", WORKER_MODEL_PREF_KEY))
            preferred = (pref.value or {}).get("value") if pref is not None else None
            profile_key = EXECUTOR_PROFILE_KEYS.get(executor)
            profile = db.get(S.Setting, ("executor", profile_key)) if profile_key else None
            profile_model = (profile.value or {}).get("model") if profile is not None else None
        for candidate in (preferred, profile_model):
            full = is_gateway_model_id(candidate)
            if full:
                return full
    return str(plugin_model or "").strip() or None


def plugin_task_spec(lp, ledger, *, requested=None, access=None, **fields) -> TaskSpec:
    from pivot_app.coordinator import MODELS
    runner = lp.manifest.runner
    model = resolve_worker_model(ledger, runner.executor, runner.model, requested=requested)
    return TaskSpec(**fields, plugin=lp.manifest.name, access=access or lp.manifest.access,
                    requires=tuple(lp.manifest.requires), plugin_sha256=lp.sha256,
                    plugin_bundle_uri=f"/api/v1/worker/plugins/{lp.manifest.name}/{lp.sha256}.tar",
                    executor=runner.executor, timeout_s=runner.timeout_s,
                    model=is_gateway_model_id(model) or MODELS[0])


def _dispatch_spec(d: Dispatch, plugins: PluginRegistry, target: str | None, attachments: tuple[dict[str, Any], ...] = (), original=None, *, ledger=None, requested=None) -> TaskSpec:
    lp = plugins.get(d.plugin)
    if lp is None:
        raise ValueError(f"unknown plugin: {d.plugin}")
    if d.continue_task and d.continue_task != target:
        raise ValueError("continuation must match explicit task reference")
    if d.continue_task and lp.manifest.name != d.plugin:
        raise ValueError("continuation plugin does not match original task")
    access = original["access"] if original is not None else lp.manifest.access
    return plugin_task_spec(lp, ledger, requested=requested, title=d.title, goal=d.goal, priority=d.priority,
                            continue_task=d.continue_task, after_task=d.after_task, task_ref=target,
                            access=access, attachments=attachments)


def _handoff_reply(decision: Answer | Dispatch, effects: list[TurnEffect], message, ledger) -> str:
    """A caption cannot prove a handoff. Only a successful commit publishes this receipt."""
    tasks = [e.task for e in effects if e.kind == "dispatch" and e.task]
    if not tasks and isinstance(decision, Answer) and not requested_handoff(message):
        return decision.text
    reply = "已提交后台任务，结果尚未返回。可在任务卡查看进度。" if tasks else "本轮未创建任务，也没有新的执行结果。"
    external = dict.fromkeys(task.plugin for task in tasks if task.access == "external")
    if external:
        reply += f"插件 {'、'.join(external)} 涉及外部写入，须经你在门禁卡批准后才能执行。"
    if isinstance(decision, Answer) and (immediate := _immediate_reply(decision.immediate, message, ledger)):
        reply = f"{immediate}\n\n{reply}"
    return reply


def _new_task_priority(message, default: int) -> int:
    """The accepted user message, not mutable defaults or a model echo, owns the override."""
    if message and message.role == "user" and not message.task_id:
        for block in message.blocks:
            if block.get("kind") == "priority":
                from pivot_ledger.types import validate_priority
                return validate_priority(block.get("value"))
    return default


def _selected_repo(message, decision, target):
    pin = next((b["repo"] for b in message.blocks if b.get("kind") == "repo_pin"), None) if message else None
    if pin is not None:
        from pivot_ledger.repo_pin import valid_pin
        rows = decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []
        if not valid_pin(pin) or target or len(rows) > 1 or any(row.continue_task for row in rows):
            raise ValueError("已选项目只能新建一张编程卡，不能改投或续办其他卡。")
    return pin


def _bind_worktree(spec, pin):
    if pin is None:
        if spec.access == "worktree":
            raise ValueError("请先在私人工作台选择已登记的编程项目，未创建任务。")
        return spec
    if spec.access != "worktree" or spec.executor != "claude-code":
        raise ValueError("已选项目只用于编程任务，未创建其他任务。")
    from dataclasses import replace
    return replace(spec, repo=pin["key"], repo_pin=pin)


def _cloud_plan(turn_id: str, owner: str, attempt: int, decision: Decision, ledger, message, target: str | None) -> TurnCommit:
    if isinstance(decision, Answer) and not decision.dispatches and not target and not requested_handoff(message):
        reply = decision.text
    elif isinstance(decision, Clarify):
        reply = decision.question
    elif isinstance(decision, Lookup) and not decision.operation:
        from pivot_app.routing import lookup_reply
        reply = lookup_reply(ledger, decision, message, target)
    else:
        return TurnCommit(turn_id, owner, attempt, "云端暂未启用 Worker，仅支持问答。本轮未创建任务或执行操作。",
                          failed=True, failure_kind="config")
    return TurnCommit(turn_id, owner, attempt, reply, tool_calls=[{"kind": decision.kind}])


def _dispatch_effects(dispatches, plugins: PluginRegistry, target: str | None, attachments, original, ledger, message, pin) -> list[TurnEffect]:
    from dataclasses import replace

    requested = next((b.get("id") for b in message.blocks if b.get("kind") == "worker_model"), None) if message else None
    effects: list[TurnEffect] = []
    for d in dispatches:
        if target and d.continue_task == target and not d.after_task and original:
            if original["coordinated"]:
                raise ValueError("请通过本卡协调代理继续任务")
            effects.append(TurnEffect(kind="dispatch", task=_dispatch_spec(d, plugins, target, attachments, original, ledger=ledger)))
            continue
        if d.continue_task or target:
            raise ValueError("请通过只读产物引用关联已有结果")
        heading = task_heading(d.title, d.goal, message)
        frozen = {"title": heading, "priority": _new_task_priority(message, d.priority)}
        spec = _bind_worktree(_dispatch_spec(d.model_copy(update=frozen), plugins, None, attachments, ledger=ledger, requested=requested), pin)
        effects.append(TurnEffect(kind="dispatch", task=replace(spec, coordinated=True, references=tuple(d.references), after_tasks=tuple(d.after_tasks))))
    return effects


def make_plan(turn_id: str, owner: str, attempt: int, decision: Decision, plugins: PluginRegistry, *, target: str | None = None, ledger=None, message=None, cloud: bool = False) -> TurnCommit:
    if cloud:
        return _cloud_plan(turn_id, owner, attempt, decision, ledger, message, target)
    from pivot_app.routing import original_task, same_card

    pin = _selected_repo(message, decision, target)
    if scoped := same_card(turn_id, owner, attempt, decision, ledger, message, target):
        return scoped
    dispatches = decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []
    original = original_task(ledger, message, target, dispatches)
    attachments: tuple[dict[str, Any], ...] = ()
    if message is not None and ledger is not None:
        with ledger.readonly() as db:
            attachments = tuple({"handle": handle, "media_type": meta["media_type"], "digest": meta["digest"], "size": meta["size"]} for handle in handles_from_message(message) if (meta := attachment_meta(db, handle, session_id=message.session_id)) is not None)
        if len(attachments) != len(handles_from_message(message)):
            raise ValueError("source attachment is not available")
    effects = _dispatch_effects(dispatches, plugins, target, attachments, original, ledger, message, pin)
    if isinstance(decision, Clarify):
        effects = [TurnEffect(kind="clarify", question=decision.question)]
    elif isinstance(decision, Remember):
        effects = [TurnEffect(kind="remember", key=decision.key, value=decision.value)]
    reply = ""
    if isinstance(decision, (Answer, Dispatch)):
        reply = _handoff_reply(decision, effects, message, ledger)
    elif isinstance(decision, Clarify):
        reply = decision.question
    elif isinstance(decision, Lookup):
        if ledger is None:
            raise ValueError("lookup requires ledger")
        from pivot_app.routing import lookup_reply
        reply = lookup_reply(ledger, decision, message, target)
    elif isinstance(decision, Remember):
        reply = f"已{'删除' if decision.value is None else '记住'}偏好：{decision.key}"
    return TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, reply=reply, effects=effects, tool_calls=[{"kind": decision.kind}])


def publish_reasoning_message(bus, session_id: str, channel: str, turn_id: str, message_id: str, reasoning: dict[str, Any], task_id=None) -> None:
    """One `message` SSE frame for a turn's real thinking, after its settled messages.

    `reasoning` is the exact `{"kind": "reasoning", "text": ..., "duration_ms": ...}` block
    `_reasoning_block` built from `thinking_delta` frames. Nothing is published when the
    model gave no thinking. The same block is also kept on the assistant MessageDto's
    `blocks` at commit so a snapshot/reconnect still sees it; the reader should pick the
    turn's reasoning by `turn_id` rather than drawing both.
    """
    from pivot_ledger.types import utcnow

    bus.publish("message", {"message": {
        "id": message_id, "task_id": task_id,
        "session_id": session_id,
        "channel": channel,
        "client_message_id": message_id,
        "role": "reasoning",
        "text": reasoning.get("text", ""),
        "blocks": [dict(reasoning)],
        "status": "done",
        "turn_id": turn_id,
        "created_at": utcnow().isoformat(),
    }}, session_id=session_id, channel=channel)


def publish_turn(bus, session_id: str, channel: str, turn_id: str, publication) -> None:
    from pivot_app.actions import publish_task
    if publication.duplicate:
        return
    for message in publication.messages:
        bus.publish("message", {"message": message}, session_id=session_id, channel=channel)
    if publication.reasoning:
        publish_reasoning_message(bus, session_id, channel, turn_id,
                                  f"reasoning_{turn_id}", publication.reasoning, publication.messages[-1].get("task_id"))
    for task in publication.tasks:
        publish_task(bus, task, [g for g in publication.gates if g.get("task_id") == task["id"]], channel)
    for gate in publication.gates:
        bus.publish("gate", {"gate": gate}, session_id=session_id, channel=channel)
    bus.publish("turn", {"phase": "end", "turn_id": turn_id, "task_ids": publication.task_ids, "status": publication.status}, session_id=session_id, channel=channel)


def target_from_blocks(blocks: list[dict[str, Any]]) -> str | None:
    for block in blocks:
        if block.get("kind") == "task_ref":
            return str(block["task_id"])
    return None
