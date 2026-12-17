"""Owner-only actions on verified task results. Never mount a private draft or accept a client goal."""
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import text

from pivot_app.actions import ACTION_SCOPES, ActionResult, ActionView, publish_task, render_goal
from pivot_app.api.handback import local_owner
from pivot_app.decision import Dispatch
from pivot_app.turns import make_plan
from pivot_ledger import schema as S
from pivot_ledger.dependencies import published, ready
from pivot_ledger.redact import redact_text
from pivot_ledger.tasks import create_task_in_tx
from pivot_ledger.types import canonical_json, sha256_text, utcnow


@dataclass(frozen=True)
class Option:
    action: ActionView
    goal: str
    reports: list[dict]


def _owner(request, settings, sid):
    if (sid != "user:primary" or not getattr(settings, "terminal_cookie", "") or not request.headers.get("host")
            or (request.method == "POST" and not request.headers.get("origin"))):
        raise HTTPException(403, "仅限本机主人会话")
    try:
        local_owner(request, settings)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, "仅限本机主人同源会话") from None


def _options(db, settings, task, plugins):
    """The first slot accepts only opt-in, built-in, read-only self-followups."""
    frozen = task.dispatch_spec or {}
    loaded = plugins.get(task.plugin)
    if (not loaded or task.state != "done" or not (task.latest_result or "").strip()
            or task.access != "readonly" or frozen.get("access") != "readonly"
            or frozen.get("plugin") != task.plugin or frozen.get("plugin_sha256") != loaded.sha256
            or loaded.root_dir != settings.root_dir / "plugins" / task.plugin or loaded.root_dir.is_symlink()):
        return []
    manifest = loaded.manifest
    if manifest.name != task.plugin or manifest.access != "readonly" or manifest.outputs != ["report"]:
        return []
    entries = [f for f in manifest.followups if f.id and f.plugin == task.plugin and f.on == ["done"]]
    if not entries:
        return []
    paused = db.get(S.Setting, ("runtime", "paused"))
    policy = db.get(S.Setting, ("runtime", "policy"))
    if ((paused and paused.value.get("paused"))
            or (policy and "readonly" not in policy.value.get("allowed_access", ["readonly"]))):
        return []
    reports = published(db, task)
    if not reports:
        return []
    for job_id in {ref["job_id"] for ref in reports}:
        job = db.get(S.Job, job_id)
        package = job.envelope.get("plugin") or {}
        if package.get("name") != task.plugin or package.get("sha256") != loaded.sha256:
            return []
    data = {"goal": frozen.get("goal") or task.goal, "latest_result": task.latest_result}
    options = []
    for entry in entries:
        revision = sha256_text(canonical_json([task.session_id, task.id, task.iteration, loaded.sha256,
                                              entry.id, data, reports]))
        view = ActionView(id=f"followup:{entry.id}:{revision}", kind="followup", label=entry.label,
                          confirm="将基于本次结果新建一个只读研究任务。确认继续？")
        options.append(Option(view, render_goal(entry.goal or entry.label, data), reports))
    return options


def offer(request, settings, db, task_id, sid, plugins):
    try:
        _owner(request, settings, sid)
    except HTTPException:
        return []  # A task remains readable without the right to start a new one.
    task = db.get(S.Task, task_id)
    return [o.action for o in _options(db, settings, task, plugins)] if task and task.session_id == sid else []


def _create(db, settings, ledger, plugins, task, action_id, command_id):
    option = next((o for o in _options(db, settings, task, plugins) if o.action.id == action_id), None)
    if not option:
        raise HTTPException(409, "结果或插件已变化，请刷新任务。")
    try:
        dispatch = Dispatch(plugin=task.plugin, title=option.action.label, goal=option.goal, after_task=task.id)
        plan = make_plan(command_id, "owner", 1, dispatch, plugins, ledger=ledger)
        spec = plan.effects[0].task
        if (not spec or spec.access != "readonly" or spec.plugin_sha256 != task.dispatch_spec["plugin_sha256"]):
            raise HTTPException(409, "插件已变化，请刷新任务。")
        title = redact_text(spec.title, max_chars=200)
        goal = redact_text(spec.goal)
    except ValueError:
        raise HTTPException(422, "无法从本次结果生成后续任务，请检查目标与结果。") from None
    child = create_task_in_tx(db, command_id, spec, title, goal)
    # Resolve this already-complete dependency now, while the parent is locked.
    row = db.get(S.Task, child.id)
    if not ready(db, row) or row.dispatch_spec["references"] != option.reports:
        raise HTTPException(409, "原始报告已变化，请刷新任务。")
    return child.id


def submit(request, settings, projector, bus, ledger, plugins, task_id, action_id, req, sid):
    _owner(request, settings, sid)
    if "text" in req.model_fields_set or not req.command_id.strip():
        raise HTTPException(422, "结果动作仅接受操作标识。")
    key = req.command_id
    identity = {"source": task_id, "session": sid, "action": action_id}
    with ledger._tx() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
                   {"scope": "result_action:" + key})
        source = db.get(S.Task, task_id, with_for_update=True)
        if not source or source.session_id != sid:
            raise HTTPException(404, "任务不存在或无权操作。")
        cached = db.get(S.Idempotency, ("result_action", key))
        if (any(db.get(S.Idempotency, (scope, key)) for scope in ACTION_SCOPES.values())
                or (cached and cached.result["identity"] != identity)):
            raise HTTPException(409, "该操作标识已用于其他动作。")
        if cached:
            child_id = cached.result["child"]
        else:
            child_id = _create(db, settings, ledger, plugins, source, action_id, key)
            db.add(S.Idempotency(scope="result_action", key=key, created_at=utcnow(),
                                 result={"identity": identity, "child": child_id}))
        parent, child = projector.load(db, task_id, sid), projector.load(db, child_id, sid)
        if not parent or not child or child.after_task_id != parent.id:
            raise HTTPException(409, "关联任务不可用，请刷新任务。")
    if not cached:
        publish_task(bus, child)
    return ActionResult(task=parent, created_task=child)
