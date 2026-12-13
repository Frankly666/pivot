"""Pure conversion from a validated Router decision to an atomic Ledger plan."""
from __future__ import annotations

from typing import Any

from pivot_ledger import schema as S
from pivot_app.actions import publish_task
from pivot_app.decision import Answer, Clarify, Decision, Dispatch, Lookup, Remember
from pivot_app.plugin import PluginRegistry
from pivot_app.message_input import handles_from_message
from pivot_ledger.attachments import attachment_meta
from pivot_ledger import TaskSpec
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_tools import lookup_payload


WORKER_MODEL_PREF_KEY = "model.worker"

# Executor names in plugin manifests -> settings(namespace="executor") profile keys.
EXECUTOR_PROFILE_KEYS = {"claude-code": "claude-code", "codex": "codex", "pi": "pi"}


def _full_model_id(raw: Any) -> str | None:
    """Only a full/gateway id (`provider/name`) may be written into the job envelope."""
    val = str(raw or "").strip()
    if not val or "/" not in val or any(ch.isspace() for ch in val):
        return None
    provider, name = val.split("/", 1)
    return val if provider and name else None


def resolve_worker_model(ledger, executor: str, plugin_model: str | None) -> str | None:
    """Composer 工作机 preference -> executor profile -> plugin manifest model.

    The resolved value is passed to the Worker as the job envelope's model, so the
    Worker's CLI uses the same gateway id the operator selected.
    """
    if ledger is not None:
        with ledger.readonly() as db:
            pref = db.get(S.Setting, ("preference", WORKER_MODEL_PREF_KEY))
            preferred = (pref.value or {}).get("value") if pref is not None else None
            profile_key = EXECUTOR_PROFILE_KEYS.get(executor)
            profile = db.get(S.Setting, ("executor", profile_key)) if profile_key else None
            profile_model = (profile.value or {}).get("model") if profile is not None else None
        for candidate in (preferred, profile_model):
            full = _full_model_id(candidate)
            if full:
                return full
    return str(plugin_model or "").strip() or None


def _dispatch_spec(d: Dispatch, plugins: PluginRegistry, target: str | None, attachments: tuple[dict[str, Any], ...] = (), original=None, *, ledger=None) -> TaskSpec:
    lp = plugins.get(d.plugin)
    if lp is None:
        raise ValueError(f"unknown plugin: {d.plugin}")
    if d.continue_task and d.continue_task != target:
        raise ValueError("continuation must match explicit task reference")
    if d.continue_task and lp.manifest.name != d.plugin:
        raise ValueError("continuation plugin does not match original task")
    access = original["access"] if original is not None else lp.manifest.access
    return TaskSpec(title=d.title, goal=d.goal, plugin=d.plugin, priority=d.priority,
                    continue_task=d.continue_task, after_task=d.after_task, task_ref=target,
                    access=access, requires=tuple(lp.manifest.requires),
                    plugin_sha256=lp.sha256, plugin_bundle_uri=f"/api/v1/worker/plugins/{lp.manifest.name}/{lp.sha256}.tar",
                    executor=lp.manifest.runner.executor, timeout_s=lp.manifest.runner.timeout_s,
                    model=resolve_worker_model(ledger, lp.manifest.runner.executor, lp.manifest.runner.model),
                    attachments=attachments)


def make_plan(turn_id: str, owner: str, attempt: int, decision: Decision, plugins: PluginRegistry, *, target: str | None = None, ledger=None, message=None) -> TurnCommit:
    original = None
    if target and ledger is not None:
        with ledger.readonly() as db:
            original = db.get(S.Task, target)
            if original is None or original.session_id != message.session_id:
                raise ValueError("task reference is not accessible")
            original = {"coordinated": bool(original.dispatch_spec), "access": original.access, "plugin": original.plugin, "state": original.state}
            for dispatch in decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []:
                if dispatch.continue_task and (original["state"] not in {"done", "waiting", "failed", "cancelled"} or original["plugin"] != dispatch.plugin):
                    raise ValueError("目标任务当前不可按该插件续作；请查看原任务状态与门禁。")
    dispatches = decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []
    attachments: tuple[dict[str, Any], ...] = ()
    if message is not None and ledger is not None:
        with ledger.readonly() as db:
            attachments = tuple({"handle": handle, "media_type": meta["media_type"], "digest": meta["digest"], "size": meta["size"]} for handle in handles_from_message(message) if (meta := attachment_meta(db, handle, session_id=message.session_id)) is not None)
        if len(attachments) != len(handles_from_message(message)):
            raise ValueError("source attachment is not available")
    from dataclasses import replace
    from pivot_app.coordinator import MODELS
    requested = next((b.get('id') for b in message.blocks if b.get('kind')=='worker_model'),None) if message else None
    effects = []
    for d in dispatches:
        if target and d.continue_task == target and not d.after_task and original:
            if original['coordinated']:
                raise ValueError('请通过本卡协调代理继续任务')
            spec = _dispatch_spec(d,plugins,target,attachments,original,ledger=ledger)
            effects.append(TurnEffect(kind='dispatch',task=replace(spec,model=spec.model if spec.model in MODELS else MODELS[0])))
            continue
        if d.continue_task or target:
            raise ValueError('请通过只读产物引用关联已有结果')
        spec = _dispatch_spec(d, plugins, None, attachments, ledger=ledger)
        model = requested or spec.model
        if requested == '' and ledger:
            with ledger.readonly() as db:
                profile = db.get(S.Setting, ('executor',spec.executor))
                model = (profile.value.get('model') if profile else None) or plugins.get(d.plugin).manifest.runner.model
        if model not in MODELS:
            model = MODELS[0]
        effects.append(TurnEffect(kind='dispatch',task=replace(spec,coordinated=True,model=model,references=tuple(d.references))))
    if isinstance(decision, Clarify):
        effects = [TurnEffect(kind="clarify", question=decision.question)]
    if isinstance(decision, Remember):
        effects = [TurnEffect(kind="remember", key=decision.key, value=decision.value)]
    reply = decision.text if isinstance(decision, Answer) else ""
    if isinstance(decision, Dispatch):
        reply = f"我理解为「{decision.title}」，已派给 `{decision.plugin}`。"
        lp = plugins.get(decision.plugin)
        if lp and lp.manifest.access == "external":
            reply += "该操作涉及外部写入，请在门禁卡点击批准。"
    if isinstance(decision, Clarify):
        reply = decision.question
    if isinstance(decision, Lookup):
        if ledger is None:
            raise ValueError("lookup requires ledger")
        reply = str(lookup_payload(ledger, task_id=decision.task_id or target, query=decision.query, queries=decision.queries, session_id=message.session_id)["content"])
    if isinstance(decision, Remember):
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
