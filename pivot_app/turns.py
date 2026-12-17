"""Pure conversion from a validated Router decision to an atomic Ledger plan."""
from __future__ import annotations

import re
from typing import Any

from pivot_ledger import schema as S
from pivot_app.actions import publish_task
from pivot_app.decision import Answer, Clarify, Decision, Dispatch, Lookup, Remember
from pivot_app.plugin import PluginRegistry
from pivot_app.message_input import handles_from_message
from pivot_ledger.addenda import resolve_addendum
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


_NEW_READONLY = re.compile(
    r"^(?:请)?(?:另派|新建|另开|单独派|再派)(?:一项|一个|一张)?(?:独立|新)?(?:的)?只读(?:任务|卡片?)[：:]\s*\S"
)
_ADDENDUM = re.compile(
    r"^(?:请)?(?:(?:给|向|为|对)?\s*(?:刚才|之前)?"
    r"(?:(?P<label>[^，。！？：:\n]{0,80}?)(?:那张卡|这张卡|任务卡|这项任务|那项任务|卡片)"
    r"|(?P<id>tsk_[a-zA-Z0-9_-]+))\s*)?(?:追加|补充)(?:要求)?[：:]\s*\S", re.DOTALL,
)


def addendum_plan(db, message, turn_id: str, owner: str, attempt: int) -> TurnCommit | None:
    match = _ADDENDUM.match(message.text)
    if not match:
        return None
    label = (match["id"] or match["label"] or "").strip()
    target = target_from_blocks(message.blocks)
    if handles_from_message(message):
        raise ValueError("追加不能替换来源，请另行提交附件任务。")
    ref = resolve_addendum(db, message.session_id, label, target)
    return TurnCommit(turn_id, owner, attempt, reply="", addendum=ref)


def make_plan(turn_id: str, owner: str, attempt: int, decision: Decision, plugins: PluginRegistry, *, target: str | None = None, ledger=None, message=None) -> TurnCommit:
    original = None
    if target and ledger is not None:
        with ledger.readonly() as db:
            from pivot_ledger import schema as S
            original = db.get(S.Task, target)
            if original is None or original.session_id != message.session_id:
                raise ValueError("task reference is not accessible")
            original = {"access": original.access, "plugin": original.plugin, "state": original.state}
            for dispatch in decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []:
                if dispatch.continue_task and (original["state"] not in {"done", "waiting", "failed", "cancelled"} or original["plugin"] != dispatch.plugin):
                    raise ValueError("目标任务当前不可按该插件续作；请查看原任务状态与门禁。")
    dispatches = decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []
    if any(d.continue_task for d in dispatches):
        if len(dispatches) != 1 or dispatches[0].after_task:
            raise ValueError("续作必须单独指定同一任务，不能混合派单或增加来源。")
        if message and not target and _NEW_READONLY.match(message.text):
            # A spurious continuation may not hijack an explicit new readonly task.
            d = dispatches[0]
            plugin = plugins.get(d.plugin)
            if plugin and plugin.manifest.access == "readonly":
                decision = d.model_copy(update={"continue_task": None, "goal": message.text,
                                                "title": message.text[:60]})
                dispatches = [decision]
        if dispatches[0].continue_task and message and handles_from_message(message):
            raise ValueError("续作不能更换原附件，请单独提交新附件任务。")
    attachments: tuple[dict[str, Any], ...] = ()
    if message is not None and ledger is not None:
        with ledger.readonly() as db:
            attachments = tuple({"handle": handle, "media_type": meta["media_type"], "digest": meta["digest"], "size": meta["size"]} for handle in handles_from_message(message) if (meta := attachment_meta(db, handle, session_id=message.session_id)) is not None)
        if len(attachments) != len(handles_from_message(message)):
            raise ValueError("source attachment is not available")
    effects = [TurnEffect(kind="dispatch", task=_dispatch_spec(d, plugins, target, attachments, original if d.continue_task else None, ledger=ledger)) for d in dispatches]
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
        reply = str(lookup_payload(ledger, task_id=decision.task_id or target, query=decision.query, session_id=message.session_id)["content"])
    if isinstance(decision, Remember):
        reply = f"已{'删除' if decision.value is None else '记住'}偏好：{decision.key}"
    return TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, reply=reply, effects=effects, tool_calls=[{"kind": decision.kind}])


def publish_turn(bus, session_id: str, channel: str, turn_id: str, publication) -> None:
    if publication.duplicate:
        return
    for message in publication.messages:
        bus.publish("message", {"message": message}, session_id=session_id, channel=channel)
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
