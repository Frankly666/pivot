"""Small user task routes kept together to share the owner/session plumbing."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from pivot_app.actions import ACTION_SCOPES, ActionResult, ActionView, publish_task, render_goal
from pivot_app.api.handback import local_owner
from pivot_app.decision import Dispatch
from pivot_app.extensions import load_extension_by_id, validate_extension_config
from pivot_app.settings import AppSettings
from pivot_app.turns import make_plan
from pivot_ledger import Ledger, schema as S
from pivot_ledger.dependencies import published, ready
from pivot_ledger.equipment import EQUIPMENT_NS, library_entries, may_carry, task_overrides
from pivot_ledger.redact import redact_text
from pivot_ledger.tasks import create_task_in_tx
from pivot_ledger.types import canonical_json, sha256_text, utcnow


class Choice(BaseModel):
    key: str = Field(max_length=140)
    op: Literal["add", "remove", "default"]


def routes(router: APIRouter, ledger: Ledger, session) -> None:
    def get(db, task_id: str, sid: str, lock: bool = False):
        task = db.get(S.Task, task_id, with_for_update=lock)
        if not task or task.session_id != sid:
            raise HTTPException(404, "任务不存在")
        if (task.dispatch_spec or {}).get("input_only_v1"):
            return {}, {}
        executor = task.model_policy.get("executor", "claude-code")
        options = { key: value for key, value in library_entries(db).items() if value.get("enabled", True)
            and may_carry(value, access=task.access, executor=executor) }
        current = {item["kind"] + ":" + item["slug"]: item for item in task_overrides(db, task_id)}
        return options, current

    @router.get("/tasks/{tid}/equipment", response_model=list[dict[str, str]])
    def read(tid: str, sid: str = Depends(session)):
        with ledger.readonly() as db:
            options, current = get(db, tid, sid)
            return [ {"key": key, "name": value["name"], "op": current.get(key, {}).get("op", "default")} for key, value in options.items() ]

    @router.put("/tasks/{tid}/equipment", response_model=list[dict[str, str]])
    def write(tid: str, choice: Choice, sid: str = Depends(session)):
        if choice.op not in {"add", "remove", "default"}:
            raise HTTPException(422, "能力操作无效")
        with ledger._tx() as db:
            options, current = get(db, tid, sid, True)
            if choice.key not in options:
                raise HTTPException(422, "能力不可用")
            entry = options[choice.key]
            if choice.op == "default":
                current.pop(choice.key, None)
            else:
                current[choice.key] = {"op": choice.op, "kind": entry["kind"], "slug": entry["slug"]}
            db.merge(S.Setting(namespace=EQUIPMENT_NS, key=tid, value={"items": list(current.values())}, updated_at=utcnow()))
        return read(tid, sid)


def _dirs(settings: AppSettings) -> tuple[Any, ...]:
    return (settings.root_dir / "extensions", *getattr(settings, "extension_dirs", ()))


def _restricted(settings: Any) -> bool:
    return bool(getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")))


def _saved(ledger: Ledger, ext_id: str) -> dict[str, Any]:
    return {key: row["value"] for key, row in ledger.list_settings(f"ext_cfg:{ext_id}").items() if "value" in row}


def _enabled(ledger: Ledger, ext_id: str, default: bool) -> bool:
    row = ledger.get_setting("extension", ext_id)
    return row["enabled"] if isinstance(row, dict) and isinstance(row.get("enabled"), bool) else default


def _writable(host: Any | None, settings: AppSettings) -> None:
    if host is None:
        raise HTTPException(404, "微内核宿主不可用。")
    if _restricted(settings):
        raise HTTPException(403, "受限云端暂不支持修改扩展。")


def _load(settings: AppSettings, ext_id: str, message: str):
    try:
        return load_extension_by_id(_dirs(settings), ext_id)
    except KeyError:
        raise HTTPException(404, f"未找到扩展：{ext_id}") from None
    except Exception as exc:
        raise HTTPException(422, f"{message}：{exc}") from None


async def _toggle(host: Any, ledger: Ledger, settings: AppSettings, ext_id: str, body: dict[str, bool]):
    _writable(host, settings)
    if type(body.get("enabled")) is not bool:
        raise HTTPException(422, "需要布尔值字段 enabled。")
    enabled = body["enabled"]
    manifest, plugin = _load(settings, ext_id, "扩展加载失败")
    ledger.upsert_setting("extension", ext_id, {"enabled": enabled})
    if not enabled:
        await host.unmount(ext_id)
    elif plugin is not None and ext_id not in host.mounted_plugins:
        host.clear_diagnostic(ext_id)
        host.mount_safe((plugin,), source="extensions")
    host.record_manifest({**manifest.to_dict(config_overrides=_saved(ledger, ext_id)), "enabled": enabled})
    return {"id": ext_id, "enabled": enabled, "mounted": ext_id in host.mounted_plugins}


async def _reload(host: Any, ledger: Ledger, settings: AppSettings, ext_id: str):
    _writable(host, settings)
    await host.unmount(ext_id)
    host.clear_diagnostic(ext_id)
    manifest, plugin = _load(settings, ext_id, "热重载失败")
    enabled = _enabled(ledger, ext_id, manifest.enabled)
    if enabled and plugin is not None:
        host.mount_safe((plugin,), source="extensions")
    host.record_manifest({**manifest.to_dict(config_overrides=_saved(ledger, ext_id)), "enabled": enabled})
    return {"id": ext_id, "reloaded": True, "enabled": enabled, "mounted": ext_id in host.mounted_plugins}


def _config(host: Any, ledger: Ledger, settings: AppSettings, ext_id: str, body: dict[str, Any]):
    _writable(host, settings)
    try:
        manifest, _ = load_extension_by_id(_dirs(settings), ext_id)
        cleaned = validate_extension_config(manifest.config_schema, body)
    except KeyError:
        raise HTTPException(404, f"未找到扩展：{ext_id}") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    for key, value in cleaned.items():
        ledger.upsert_setting(f"ext_cfg:{ext_id}", key, {"value": value})
    merged = manifest.resolve_config(_saved(ledger, ext_id))
    host.record_manifest({
        **manifest.to_dict(config_overrides=merged),
        "enabled": _enabled(ledger, ext_id, manifest.enabled),
    })
    return {"id": ext_id, "config": merged}


def register_host_routes(router: APIRouter, ledger: Ledger, settings: AppSettings, host: Any | None) -> None:
    @router.get("/host/plugins", response_model=dict[str, Any])
    def host_plugins() -> dict[str, Any]:
        return host.introspect() if host is not None else {key: [] for key in ("plugins", "extensions", "diagnostics", "services", "events", "waterfalls")}

    @router.post("/host/extensions/{ext_id}/toggle", response_model=dict[str, Any])
    async def toggle_host_extension(ext_id: str, body: dict[str, bool]) -> dict[str, Any]:
        return await _toggle(host, ledger, settings, ext_id, body)

    @router.post("/host/extensions/{ext_id}/reload", response_model=dict[str, Any])
    async def reload_host_extension(ext_id: str) -> dict[str, Any]:
        return await _reload(host, ledger, settings, ext_id)

    @router.put("/host/extensions/{ext_id}/config", response_model=dict[str, Any])
    def update_host_extension_config(ext_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return _config(host, ledger, settings, ext_id, body)


@dataclass(frozen=True)
class Option:
    action: ActionView
    goal: str
    reports: list[dict]


def _fail(code: int, message: str):
    raise HTTPException(code, message)


def _owner(request, settings, sid):
    valid = sid == "user:primary" and getattr(settings, "terminal_cookie", "")
    valid = valid and request.headers.get("host") and (request.method != "POST" or request.headers.get("origin"))
    valid or _fail(403, "仅限本机主人会话")
    try:
        local_owner(request, settings)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, "仅限本机主人同源会话") from None


def _options(db, settings, task, plugins):
    frozen = task.dispatch_spec or {}
    loaded = plugins.get(task.plugin)
    valid = loaded and task.state == "done" and (task.latest_result or "").strip()
    valid = valid and task.access == "readonly" and frozen.get("access") == "readonly"
    valid = valid and frozen.get("plugin") == task.plugin and frozen.get("plugin_sha256") == loaded.sha256
    valid = valid and loaded.root_dir == settings.root_dir / "plugins" / task.plugin and not loaded.root_dir.is_symlink()
    if not valid or loaded.manifest.name != task.plugin or loaded.manifest.access != "readonly" or loaded.manifest.outputs != ["report"]:
        return []
    entries = [item for item in loaded.manifest.followups if item.id and item.plugin == task.plugin and item.on == ["done"]]
    if not entries:
        return []
    paused = db.get(S.Setting, ("runtime", "paused"))
    policy = db.get(S.Setting, ("runtime", "policy"))
    if (paused and paused.value.get("paused")) or (policy and "readonly" not in policy.value.get("allowed_access", ["readonly"])):
        return []
    reports = published(db, task)
    if not reports:
        return []
    for job_id in {ref["job_id"] for ref in reports}:
        package = (db.get(S.Job, job_id).envelope or {}).get("plugin") or {}
        if package.get("name") != task.plugin or package.get("sha256") != loaded.sha256:
            return []
    data = {"goal": frozen.get("goal") or task.goal, "latest_result": task.latest_result}
    return [Option(
        ActionView(
            id=f"followup:{entry.id}:{sha256_text(canonical_json([task.session_id, task.id, task.iteration, loaded.sha256, entry.id, data, reports]))}",
            kind="followup", label=entry.label,
            confirm="将基于本次结果新建一个只读研究任务。确认继续？",
        ), render_goal(entry.goal or entry.label, data), reports,
    ) for entry in entries]


def offer(request, settings, db, task_id, sid, plugins):
    try:
        _owner(request, settings, sid)
    except HTTPException:
        return []
    task = db.get(S.Task, task_id)
    return [item.action for item in _options(db, settings, task, plugins)] if task and task.session_id == sid else []


def _create(db, settings, ledger, plugins, task, action_id, command_id):
    option = next((item for item in _options(db, settings, task, plugins) if item.action.id == action_id), None)
    option or _fail(409, "结果或插件已变化，请刷新任务。")
    try:
        dispatch = Dispatch(plugin=task.plugin, title=option.action.label, goal=option.goal, after_task=task.id)
        spec = make_plan(command_id, "owner", 1, dispatch, plugins, ledger=ledger).effects[0].task
        valid = spec and spec.access == "readonly" and spec.plugin_sha256 == task.dispatch_spec["plugin_sha256"]
        valid or _fail(409, "插件已变化，请刷新任务。")
        title, goal = redact_text(spec.title, max_chars=200), redact_text(spec.goal)
    except ValueError:
        _fail(422, "无法从本次结果生成后续任务，请检查目标与结果。")
    child = create_task_in_tx(db, command_id, spec, title, goal)
    row = db.get(S.Task, child.id)
    ready(db, row) and row.dispatch_spec["references"] == option.reports or _fail(409, "原始报告已变化，请刷新任务。")
    return child.id


def submit(request, settings, projector, bus, ledger, plugins, task_id, action_id, req, sid):
    _owner(request, settings, sid)
    ("text" not in req.model_fields_set and req.command_id.strip()) or _fail(422, "结果动作仅接受操作标识。")
    key, identity = req.command_id, {"source": task_id, "session": sid, "action": action_id}
    with ledger._tx() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": "result_action:" + key})
        source = db.get(S.Task, task_id, with_for_update=True)
        source and source.session_id == sid or _fail(404, "任务不存在或无权操作。")
        cached = db.get(S.Idempotency, ("result_action", key))
        duplicate = any(db.get(S.Idempotency, (scope, key)) for scope in ACTION_SCOPES.values())
        (not duplicate and (not cached or cached.result["identity"] == identity)) or _fail(409, "该操作标识已用于其他动作。")
        child_id = cached.result["child"] if cached else _create(db, settings, ledger, plugins, source, action_id, key)
        cached or db.add(S.Idempotency(scope="result_action", key=key, created_at=utcnow(), result={"identity": identity, "child": child_id}))
        parent, child = projector.load(db, task_id, sid), projector.load(db, child_id, sid)
        parent and child and child.after_task_id == parent.id or _fail(409, "关联任务不可用，请刷新任务。")
    cached or publish_task(bus, child)
    return ActionResult(task=parent, created_task=child)
