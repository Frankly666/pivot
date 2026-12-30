from __future__ import annotations
import operator
import re
from fractions import Fraction
from typing import Any
from sqlalchemy import select
from pivot_app.attachments import handles_from_message
from pivot_app.decision import Answer, Calculation, Clarify, Decision, Dispatch, Lookup, Remember, TaskStatus
from pivot_app.executor_catalog import DEFAULT_EXECUTORS
from pivot_app.model_catalog import is_gateway_model_id
from pivot_app.plugin import PluginRegistry
from pivot_app.worker_templates import requested_template
from pivot_ledger import TaskSpec, schema as S
from pivot_ledger.attachments import attachment_meta
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_ledger.worker_templates import require_enabled_template
def _template_plugin(plugins: PluginRegistry, access: str) -> str | None:
    output = {'readonly': 'report', 'worktree': 'code_diff', 'external': 'publish_receipt'}[access]
    for name in sorted(plugins.names()):
        lp = plugins.get(name)
        if plugins.is_builtin(name) and lp.manifest.access == access and output in lp.manifest.outputs:
            return name
    return None
WORKER_MODEL_PREF_KEY = "model.worker"
EXECUTOR_PROFILE_KEYS = DEFAULT_EXECUTORS.profile_keys()
_QUOTED = re.compile(r'```.*?```|`[^`\n]*`|“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|"[^"\n]*"|\x27[^\x27\n]*\x27', re.S)
_REQUEST = re.compile(
    r"(?:^|[，,。；;！？!?\n])\s*(?:"
    r"(?:(?:请你?|帮我|麻烦你?|给我|另(?:外)?|同时|并|再|先|立即|直接)\s*){0,5}"
    r"(?:派单(?=$|[\s，,。；;：:]|给|去)|"
    r"(?:派发?|创建|新建|安排|下发)\s*(?:[一二三四五六七八九十两几0-9]+\s*)?"
    r"(?:个|项|条|张)?\s*(?:(?:只读|后台|调研|研究|核对|检查|新)\s*){0,3}(?:任务|工单))"
    r"(?!按钮|的(?:入口|步骤|含义|流程|意思|方法|作用)|是(?:什么|否)|怎么|在哪里|时)"
    r"|(?:please\s+)?(?:assign|create|queue|dispatch)\s+(?:(?:a|one|new|background|read-only|\d+)\s+){0,4}"
    r"(?:tasks?|jobs?)\b)",
    re.I,
)
_OUTCOME = re.compile(
    r"已(?:经)?(?:经由|成功|全部|正式)?(?:核实|核对|检查|确认|验证|完成|提交|创建|派发|派给|派单|生成|发布|发送|交付|执行|处理|通过)|"
    r"(?:核实|核对|检查|验证|生成|提交|执行|处理|派单)(?:完成|成功|完毕|通过)|"
    r"(?:全部|完全)(?:一致|相符|通过|无误)|\b(?:done|completed|verified|generated|delivered|submitted|dispatched|passed)\b",
    re.I,
)
_OPERATIONS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "×": operator.mul, "/": operator.truediv, "÷": operator.truediv}
_TASK_STATES = {"queued": "排队中", "working": "执行中", "waiting": "等待中", "done": "已完成", "failed": "失败", "cancelled": "已取消"}
def requested_handoff(message) -> bool:
    if not message or message.role != "user":
        return False
    return bool(_REQUEST.search(_QUOTED.sub(" ", message.text)))
def task_heading(title: str, goal: str, message) -> str:
    label = title.strip()
    request = message.text if message and message.role == "user" else ""
    unquoted = _QUOTED.sub("", label).replace("已完成的", "").strip()
    user_scope = label in request and unquoted and not _OUTCOME.search(unquoted)
    if label and (not _OUTCOME.search(label) or user_scope):
        return label
    scope = goal.strip().rstrip("。.")
    return scope[:60] if scope and scope in request and not _OUTCOME.search(scope) else "待处理任务"
def _immediate_reply(request: Calculation | TaskStatus | None, message, ledger) -> str:
    if not request or not message or message.role != "user":
        return ""
    if isinstance(request, Calculation):
        expr = request.expression
        match = re.fullmatch(r"([0-9]{1,12}) *([-+*/×÷]) *([0-9]{1,12})", expr)
        token = r"[A-Za-z0-9._+*/×÷%()^-]"
        compact = re.sub(r"\s*([-+*/×÷%()^])\s*", r"\1", message.text)
        if not match or expr not in message.text or not re.search(rf"(?<!{token}){re.escape(expr.replace(' ', ''))}(?!{token})", compact):
            return ""
        a, op, b = match.groups()
        if op in ("/", "÷") and not int(b):
            return ""
        return f"{expr} = {_OPERATIONS[op](Fraction(a), Fraction(b))}。"
    if not isinstance(request, TaskStatus) or ledger is None:
        return ""
    tid = request.task_id
    if not re.search(rf"(?<![a-zA-Z0-9_]){re.escape(tid)}(?![a-zA-Z0-9_])", message.text):
        return ""
    with ledger.readonly() as db:
        state = db.scalar(select(S.Task.state).where(S.Task.session_id == message.session_id, S.Task.id == tid))
    return f"此前任务 {tid} 查询时的状态：{_TASK_STATES[state]}。" if state in _TASK_STATES else ""
def resolve_worker_model(ledger, executor: str, plugin_model: str | None, *, requested=None) -> str | None:
    if requested:
        return requested
    preferred = profile_model = None
    if ledger is not None:
        with ledger.readonly() as db:
            if requested == "":
                profile = db.get(S.Setting, ("executor", executor))
                return (profile.value.get("model") if profile else None) or plugin_model
            pref = db.get(S.Setting, ("preference", WORKER_MODEL_PREF_KEY))
            preferred = (pref.value or {}).get("value") if pref else None
            key = EXECUTOR_PROFILE_KEYS.get(executor)
            profile = db.get(S.Setting, ("executor", key)) if key else None
            profile_model = (profile.value or {}).get("model") if profile else None
        for candidate in (preferred, profile_model):
            if full := is_gateway_model_id(candidate):
                return full
    return str(plugin_model or "").strip() or None
def plugin_task_spec(lp, ledger, *, requested=None, requested_executor=None, decision_executor=None,
                     catalog=None, access=None, preset=None, **fields) -> TaskSpec:
    from pivot_app.agent_orchestration import resolve_dispatch_executor
    from pivot_app.coordinator import MODELS
    runner = lp.manifest.runner
    target_access = access or lp.manifest.access
    tpl = preset or {}
    if tpl and target_access != tpl['access_tier']:
        raise ValueError(f"模板「{tpl['slug']}」需要 {tpl['access_tier']} 权限，请选择匹配的插件。")
    chosen_exec, resolved_model, resolved_effort = resolve_dispatch_executor(
        ledger, requested_executor=requested_executor or tpl.get('executor'), decision_executor=decision_executor,
        plugin_executor=runner.executor, access=target_access, catalog=catalog,
    )
    profile = {}
    if tpl and ledger:
        with ledger.readonly() as db:
            row = db.get(S.Setting, ('executor', chosen_exec))
            profile = row.value if row else {}
    model = requested or tpl.get('model') or resolved_model or resolve_worker_model(ledger, chosen_exec, runner.model, requested=requested)
    fields.setdefault('effort', tpl.get('effort') or resolved_effort)
    return TaskSpec(**fields, plugin=lp.manifest.name, access=target_access, template=tpl.get('slug'),
                    explicit_model=bool(requested), explicit_executor=bool(requested_executor),
                    requires=tuple(lp.manifest.requires), plugin_sha256=lp.sha256,
                    plugin_bundle_uri=f"/api/v1/worker/plugins/{lp.manifest.name}/{lp.sha256}.tar",
                    executor=chosen_exec, timeout_s=tpl.get('timeout_s') or profile.get('timeout_s') or runner.timeout_s,
                    model=model if tpl and model else is_gateway_model_id(model) or MODELS[0])
def _dispatch_spec(d: Dispatch, plugins: PluginRegistry, target: str | None, attachments=(), original=None, *,
                   ledger=None, requested=None, requested_executor=None, catalog=None, preset=None, explicit_template=False) -> TaskSpec:
    lp = plugins.get(d.plugin)
    if lp is None:
        raise ValueError(f"unknown plugin: {d.plugin}")
    if d.continue_task and d.continue_task != target:
        raise ValueError("continuation must match explicit task reference")
    if d.continue_task and lp.manifest.name != d.plugin:
        raise ValueError("continuation plugin does not match original task")
    return plugin_task_spec(lp, ledger, requested=requested, requested_executor=requested_executor, decision_executor=d.executor, catalog=catalog,
                            title=d.title, goal=d.goal, priority=d.priority, preset=preset, explicit_template=explicit_template,
                            continue_task=d.continue_task, after_task=d.after_task, task_ref=target,
                            access=original["access"] if original is not None else lp.manifest.access, attachments=attachments)
def _handoff_reply(decision, effects, message, ledger) -> str:
    tasks = [e.task for e in effects if e.kind == "dispatch" and e.task]
    if not tasks and isinstance(decision, Answer) and not requested_handoff(message):
        return decision.text
    reply = "已提交后台任务，结果尚未返回。可在任务卡查看进度。" if tasks else "本轮未创建任务，也没有新的执行结果。"
    external = dict.fromkeys(t.plugin for t in tasks if t.access == "external")
    if external:
        reply += f"插件 {'、'.join(external)} 涉及外部写入，须经你在门禁卡批准后才能执行。"
    immediate = _immediate_reply(decision.immediate, message, ledger) if isinstance(decision, Answer) else ""
    return f"{immediate}\n\n{reply}" if immediate else reply
def _new_task_priority(message, default: int) -> int:
    if message and message.role == "user" and not message.task_id:
        from pivot_ledger.types import validate_priority
        if block := next((b for b in message.blocks if b.get("kind") == "priority"), None):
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
    if spec.access != "worktree":
        raise ValueError("已选项目只用于编程任务，未创建其他任务。")
    from dataclasses import replace
    return replace(spec, repo=pin["key"], repo_pin=pin)
def _cloud_plan(turn_id, owner, attempt, decision, ledger, message, target):
    if isinstance(decision, Answer) and not decision.dispatches and not target and not requested_handoff(message):
        reply = decision.text
    elif isinstance(decision, Clarify):
        reply = decision.question
    elif isinstance(decision, Lookup) and not decision.operation:
        from pivot_app.routing import lookup_reply
        reply = lookup_reply(ledger, decision, message, target)
    else:
        return TurnCommit(turn_id, owner, attempt, "云端暂未启用 Worker，仅支持问答。本轮未创建任务或执行操作。", failed=True, failure_kind="config")
    return TurnCommit(turn_id, owner, attempt, reply, tool_calls=[{"kind": decision.kind}])
def _dispatch_effects(dispatches, plugins, target, attachments, original, ledger, message, pin, *, selected=None, catalog=None):
    from dataclasses import replace
    model = next((b for b in message.blocks if b.get('kind') == 'worker_model'), {}) if message else {}
    requested_executor = next((b.get("id") for b in message.blocks if b.get("kind") == "worker_executor" and b.get("id")), None) if message else None
    effects = []
    for d in dispatches:
        tpl = selected
        if not tpl and d.template is not None:
            with ledger.readonly() as db:
                tpl = require_enabled_template(db, d.template)
        if target and d.continue_task == target and not d.after_task and original:
            if original["coordinated"]:
                raise ValueError("请通过本卡协调代理继续任务")
            spec = _dispatch_spec(d, plugins, target, attachments, original, ledger=ledger, catalog=catalog)
        else:
            if d.continue_task or target:
                raise ValueError("请通过只读产物引用关联已有结果")
            frozen = {"title": task_heading(d.title, d.goal, message), "priority": _new_task_priority(message, d.priority)}
            if selected and (shell := _template_plugin(plugins, selected['access_tier'])):
                frozen['plugin'] = shell
            requested = None if tpl and model.get('inherited') else model.get('id')
            spec = _dispatch_spec(d.model_copy(update=frozen), plugins, None, attachments, ledger=ledger,
                                  requested=requested, requested_executor=requested_executor, catalog=catalog,
                                  preset=tpl, explicit_template=bool(selected))
            spec = _bind_worktree(spec, pin)
            spec = replace(spec, coordinated=True, references=tuple(d.references), after_tasks=tuple(d.after_tasks),
                           explicit_model=bool(requested and not model.get('inherited')))
        effects.append(TurnEffect(kind="dispatch", task=spec))
    return effects
def make_plan(turn_id, owner, attempt, decision: Decision, plugins: PluginRegistry, *, target=None, ledger=None, message=None, cloud=False, catalog=None):
    if cloud:
        return _cloud_plan(turn_id, owner, attempt, decision, ledger, message, target)
    from pivot_app.routing import original_task, same_card, lookup_reply
    slug = requested_template(ledger, message)
    selected = None
    if slug:
        try:
            with ledger.readonly() as db:
                selected = require_enabled_template(db, slug)
        except ValueError as exc:
            return TurnCommit(turn_id, owner, attempt, str(exc), failed=True, failure_kind='config')
        if isinstance(decision, Answer) and not decision.dispatches and message.text:
            shell = _template_plugin(plugins, selected['access_tier'])
            if not shell:
                return TurnCommit(turn_id, owner, attempt, '未加载匹配模板权限的插件。', failed=True, failure_kind='config')
            decision = Dispatch(plugin=shell, goal=message.text, title=message.text[:60])
    pin = _selected_repo(message, decision, target)
    if scoped := same_card(turn_id, owner, attempt, decision, ledger, message, target):
        return scoped
    dispatches = decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []
    original = original_task(ledger, message, target, dispatches)
    attachments = ()
    if message is not None and ledger is not None:
        with ledger.readonly() as db:
            handles = handles_from_message(message)
            attachments = tuple({"handle": h, "media_type": m["media_type"], "digest": m["digest"], "size": m["size"]}
                                for h in handles if (m := attachment_meta(db, h, session_id=message.session_id)) is not None)
        if len(attachments) != len(handles):
            raise ValueError("source attachment is not available")
    try:
        effects = _dispatch_effects(dispatches, plugins, target, attachments, original, ledger, message, pin, selected=selected, catalog=catalog)
    except ValueError as exc:
        if selected or any(b.get("kind") == "worker_executor" and b.get("id") for b in (message.blocks if message else ())):
            return TurnCommit(turn_id, owner, attempt, str(exc), failed=True, failure_kind="config")
        raise
    if isinstance(decision, Clarify):
        effects = [TurnEffect(kind="clarify", question=decision.question)]
    elif isinstance(decision, Remember):
        effects = [TurnEffect(kind="remember", key=decision.key, value=decision.value)]
    if isinstance(decision, (Answer, Dispatch)):
        reply = _handoff_reply(decision, effects, message, ledger)
    elif isinstance(decision, Clarify):
        reply = decision.question
    elif isinstance(decision, Lookup):
        if ledger is None:
            raise ValueError("lookup requires ledger")
        reply = lookup_reply(ledger, decision, message, target)
    elif isinstance(decision, Remember):
        reply = f"已{'删除' if decision.value is None else '记住'}偏好：{decision.key}"
    else:
        reply = ""
    return TurnCommit(turn_id=turn_id, owner=owner, attempt=attempt, reply=reply, effects=effects, tool_calls=[{"kind": decision.kind}])
def publish_reasoning_message(bus, session_id, channel, turn_id, message_id, reasoning, task_id=None):
    from pivot_ledger.types import utcnow
    bus.publish("message", {"message": {"id": message_id, "task_id": task_id, "session_id": session_id, "channel": channel,
                "client_message_id": message_id, "role": "reasoning", "text": reasoning.get("text", ""),
                "blocks": [dict(reasoning)], "status": "done", "turn_id": turn_id, "created_at": utcnow().isoformat()}},
                session_id=session_id, channel=channel)
def publish_turn(bus, session_id, channel, turn_id, publication):
    from pivot_app.actions import publish_task
    if publication.duplicate:
        return
    for message in publication.messages:
        bus.publish("message", {"message": message}, session_id=session_id, channel=channel)
    if publication.reasoning:
        publish_reasoning_message(bus, session_id, channel, turn_id, f"reasoning_{turn_id}", publication.reasoning,
                                  publication.messages[-1].get("task_id"))
    for task in publication.tasks:
        publish_task(bus, task, [g for g in publication.gates if g.get("task_id") == task["id"]], channel)
    for gate in publication.gates:
        bus.publish("gate", {"gate": gate}, session_id=session_id, channel=channel)
    bus.publish("turn", {"phase": "end", "turn_id": turn_id, "task_ids": publication.task_ids, "status": publication.status},
                session_id=session_id, channel=channel)
    if session_id.startswith("daily:") and channel == "web":
        bus.publish("runtime", {"daily_turn": {"phase": "end", "thread_id": session_id.rsplit(":", 1)[-1], "turn_id": turn_id, "status": publication.status}},
                    session_id="user:primary", channel="web")
def target_from_blocks(blocks: list[dict[str, Any]]) -> str | None:
    for block in blocks:
        if block.get("kind") == "task_ref":
            return str(block["task_id"])
    return None
