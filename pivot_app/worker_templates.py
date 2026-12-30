"""Validation, availability and settings writes for Worker templates."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_app.capabilities import _ASSIGNED_SECRET
from pivot_app.executor_catalog import ALL_EXECUTOR_IDS
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.equipment import library_entries, may_carry
from pivot_ledger.placement import executor_available
from pivot_ledger.redact import RedactionError, has_credential, redact_text
from pivot_ledger.types import utcnow
from pivot_ledger.worker_templates import (
    BUILTIN_WORKER_TEMPLATES,
    MAX_REVIEW_ROUNDS,
    TEMPLATE_SLUG_PATTERN,
    WORKER_TEMPLATE_NS,
    builtin_worker_template,
    get_worker_template,
    list_worker_templates,
    template_instructions_sha256,
)

EquipmentKey = Annotated[str, Field(pattern=r"^(skill|mcp|tool):[a-z][a-z0-9-]{1,39}$")]


class _TemplateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkerTemplateHandoff(_TemplateModel):
    review_template: str = Field(pattern=TEMPLATE_SLUG_PATTERN)
    auto_rework_on_findings: bool = True
    max_review_rounds: int = Field(default=2, ge=1, le=MAX_REVIEW_ROUNDS)


class WorkerTemplateWrite(_TemplateModel):
    slug: str | None = Field(default=None, pattern=TEMPLATE_SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=40)
    summary: str = Field(default="", max_length=200)
    when_to_use: str = Field(default="", max_length=300)
    instructions: str = Field(min_length=1, max_length=12000)
    equipment: list[EquipmentKey] = Field(default_factory=list, max_length=24)
    inherit_global_auto_attach: bool = False
    access_tier: Literal["readonly", "worktree", "external"] = "readonly"
    executor: str | None = None
    model: str | None = Field(default=None, max_length=128)
    effort: Literal["low", "medium", "high"] | None = None
    timeout_s: int | None = Field(default=None, ge=30, le=7200)
    handoff: WorkerTemplateHandoff | None = None
    enabled: bool = True

    @field_validator("equipment")
    @classmethod
    def unique_keys(cls, keys: list[str]) -> list[str]:
        return list(dict.fromkeys(keys))

    @field_validator("executor")
    @classmethod
    def known_executor(cls, value: str | None) -> str | None:
        if value is not None and value not in ALL_EXECUTOR_IDS:
            raise ValueError("未知的执行器。")
        return value

    @field_validator("model")
    @classmethod
    def valid_model(cls, value: str | None) -> str | None:
        if value is not None and (not value or value.startswith("-") or re.search(r"\s", value)):
            raise ValueError("模型标识不能为空、包含空白或以短横线开头。")
        return value


class WorkerTemplatePatch(_TemplateModel):
    enabled: bool | None = None
    inherit_global_auto_attach: bool | None = None


class WorkerTemplateReadiness(_TemplateModel):
    ready: bool
    issues: list[str]
    missing_capabilities: list[str]
    missing_env_keys: list[str]


class WorkerTemplateView(WorkerTemplateWrite):
    slug: str = Field(pattern=TEMPLATE_SLUG_PATTERN)
    builtin: bool
    customized: bool
    updated_at: str | None = None
    instructions_sha256: str
    readiness: WorkerTemplateReadiness


class WorkerTemplateDeleteResult(_TemplateModel):
    slug: str
    deleted: bool


def _check_text(field: str, value: str) -> None:
    try:
        if (
            has_credential(value)
            or _ASSIGNED_SECRET.search(value)
            or redact_text(value, field=field, max_chars=12000) != value
        ):
            raise LedgerError("template_secret_like", f"{field} 含有疑似凭据。", status=422)
    except RedactionError as exc:
        raise LedgerError("template_secret_like", f"{field} 含有不允许的内容。", status=422) from exc


def _validate(model: type[BaseModel], data: dict[str, Any]) -> BaseModel:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        field = ".".join(map(str, error["loc"]))
        raise LedgerError("invalid_template", f"模板字段 {field} 无效。", status=422) from exc


@dataclass(frozen=True)
class _Inventory:
    library: dict[str, dict[str, Any]]
    profiles: dict[str, dict[str, Any]]
    workers: list[dict[str, Any]]


def _inventory(db: Session) -> _Inventory:
    profiles = select(S.Setting).where(S.Setting.namespace == "executor")
    online = select(S.Worker.labels).where(
        ~S.Worker.paused,
        ~S.Worker.revoked,
        S.Worker.last_seen_at > utcnow() - timedelta(seconds=90),
    )
    return _Inventory(
        library_entries(db), {r.key: r.value for r in db.scalars(profiles)}, list(db.scalars(online))
    )


def _allowed_executors(inv: _Inventory, access: str, requested: str | None, issues: list[str]) -> set[str]:
    allowed = set()
    candidates = (requested,) if requested else ALL_EXECUTOR_IDS
    for executor in candidates:
        profile = inv.profiles.get(executor)
        if profile is not None and not profile.get("enabled", True):
            if requested:
                issues.append(f"执行器 {executor} 已停用，请在设置中启用。")
        elif profile is not None and access not in profile.get("allowed_access", ["readonly"]):
            if requested:
                issues.append(f"执行器 {executor} 未开启 {access} 权限，请检查执行器设置。")
        else:
            allowed.add(executor)
    return allowed


def _missing_env(workers: list[dict[str, Any]], keys: set[str], issues: list[str]) -> list[str]:
    if not keys:
        return []
    missing = keys.copy()
    for labels in workers:
        known = labels.get("capability_env")
        if isinstance(known, dict):
            present = {k for k in keys if known.get(k) is True}
            if present == keys:
                return []
            missing -= present
    if missing:
        issues.append(f"请在执行机配置并上报 MCP 环境变量 {'、'.join(sorted(missing))}。")
    else:
        issues.append("请在同一台执行机上配齐所有 MCP 环境变量。")
    return sorted(missing)


def _readiness(inv: _Inventory, template: dict[str, Any]) -> dict[str, Any]:
    access, requested = template.get("access_tier", "readonly"), template.get("executor")
    issues: list[str] = []
    missing: list[str] = []
    env_keys: set[str] = set()
    executors = _allowed_executors(inv, access, requested, issues)
    for key in template.get("equipment") or ():
        entry = inv.library.get(key)
        if entry is None:
            missing.append(key)
            issues.append(f"缺少能力 {key}，请先安装。")
            continue
        if not entry.get("enabled", True):
            issues.append(f"能力 {key} 已停用，请在能力库中启用。")
        supported = {
            eid
            for eid in ((requested,) if requested else ALL_EXECUTOR_IDS)
            if may_carry(entry, access=access, executor=eid)
        }
        if not supported:
            issues.append(f"能力 {key} 不支持 {access} 权限或所选执行器，请调整模板。")
        executors &= supported
        if entry["kind"] == "mcp":
            for server in (entry.get("mcp") or {}).values():
                env_keys.update(server.get("env") or {})
    workers = [
        labels
        for labels in inv.workers
        if (access == "readonly" or not labels.get("readonly_only"))
        and any(executor_available(labels.get(f"executor:{eid}")) for eid in executors)
    ]
    if not inv.workers:
        issues.append("暂无在线执行机，请启动执行机并确认心跳正常。")
    elif not workers:
        target = f"执行器 {requested}" if requested else "可用执行器"
        issues.append(f"没有在线执行机同时满足 {access} 权限、{target} 和模板能力要求。")
    missing_env = _missing_env(workers, env_keys, issues)
    return {
        "ready": not issues,
        "issues": issues,
        "missing_capabilities": missing,
        "missing_env_keys": missing_env,
    }


def evaluate_readiness(db: Session, template: dict[str, Any]) -> dict[str, Any]:
    return _readiness(_inventory(db), template)


def template_view_in_tx(
    db: Session, tpl: dict[str, Any], *, inventory: _Inventory | None = None
) -> dict[str, Any]:
    return {
        **tpl,
        "instructions_sha256": template_instructions_sha256(tpl["instructions"]),
        "readiness": _readiness(inventory or _inventory(db), tpl),
    }


def list_template_views(ledger: Ledger, *, enabled_only: bool = False) -> list[dict[str, Any]]:
    with ledger.readonly() as db:
        templates = list_worker_templates(db, enabled_only=enabled_only)
        inventory = _inventory(db)
        return [template_view_in_tx(db, tpl, inventory=inventory) for tpl in templates]


def _require(db: Session, slug: str) -> dict[str, Any]:
    tpl = get_worker_template(db, slug)
    if tpl is None:
        raise LedgerError("not_found", "模板不存在。", status=404)
    return tpl


def upsert_worker_template_in_tx(db: Session, slug: str, body_dict: dict[str, Any]) -> dict[str, Any]:
    if body_dict.get("slug") is not None and body_dict["slug"] != slug:
        raise LedgerError("invalid_template", "模板标识与路径不一致。", status=422)
    data = _validate(WorkerTemplateWrite, {**body_dict, "slug": slug}).model_dump(mode="json")
    if data["handoff"] and data["handoff"]["review_template"] == slug:
        raise LedgerError("invalid_template", "模板不能复核自身。", status=422)
    for field in ("name", "summary", "when_to_use", "instructions", "model"):
        _check_text(field, data[field] or "")
    data["updated_at"] = utcnow().isoformat()
    Ledger.upsert_setting_in_tx(db, WORKER_TEMPLATE_NS, slug, data)
    db.flush()
    return template_view_in_tx(db, _require(db, slug))


def upsert_worker_template(ledger: Ledger, slug: str, body_dict: dict[str, Any]) -> dict[str, Any]:
    with ledger._tx() as db:
        return upsert_worker_template_in_tx(db, slug, body_dict)


def patch_worker_template(ledger: Ledger, slug: str, patch_dict: dict[str, Any]) -> dict[str, Any]:
    changes = _validate(WorkerTemplatePatch, patch_dict).model_dump(exclude_none=True)
    with ledger._tx() as db:
        tpl = _require(db, slug)
        if not changes:
            return template_view_in_tx(db, tpl)
        body = {k: tpl[k] for k in WorkerTemplateWrite.model_fields if k in tpl}
        return upsert_worker_template_in_tx(db, slug, {**body, **changes})


def reset_worker_template(ledger: Ledger, slug: str) -> dict[str, Any]:
    with ledger._tx() as db:
        factory = builtin_worker_template(slug)
        if factory is None:
            _require(db, slug)
            raise LedgerError("not_builtin", "只能重置内置模板。", status=409)
        row = db.get(S.Setting, (WORKER_TEMPLATE_NS, slug))
        if row is not None:
            db.delete(row)
        return template_view_in_tx(db, factory)


def delete_worker_template(ledger: Ledger, slug: str) -> dict[str, Any]:
    if slug in BUILTIN_WORKER_TEMPLATES:
        raise LedgerError("builtin_protected", "内置模板只能停用或重置。", status=409)
    if not ledger.delete_setting(WORKER_TEMPLATE_NS, slug):
        raise LedgerError("not_found", "模板不存在。", status=404)
    return {"slug": slug, "deleted": True}


def requested_template(ledger: Ledger, message) -> str | None:
    if not message or message.role != 'user' or message.task_id:
        return None
    explicit = next((b for b in message.blocks if b.get('kind') == 'worker_template'), None)
    if explicit:
        return explicit['slug']
    if ledger and message.text.lstrip().startswith('@'):
        from pivot_ledger.worker_templates import template_mention
        with ledger.readonly() as db:
            return template_mention(message.text, list_worker_templates(db))
    return None
