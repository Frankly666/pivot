"""Validated proposal builders and executors for local Daily config Agent mode."""
from __future__ import annotations

import hashlib
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pivot_app import onboarding
from pivot_app.api.capabilities import _read as _read_capability
from pivot_app.api.executors import ProfileReq, _mint_local_enrollment, _profile_payload
from pivot_app.capabilities import CapabilityStore, catalog as builtin_catalog, install as install_capability
from pivot_app.local_worker import require_control_host
from pivot_app.model_catalog import is_gateway_model_id, selected_model
from pivot_app.turns import resolve_worker_model
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.types import canonical_json, utcnow

from pivot_app.executor_catalog import DEFAULT_EXECUTORS

EXECUTOR_LABELS = DEFAULT_EXECUTORS.short_labels()
EFFORT_LABELS = {"low": "低", "medium": "中", "high": "高"}
FIELD_LABELS = {
    "model": "执行模型", "fallback_model": "备用模型", "effort": "思考强度",
    "max_concurrent": "最大并发", "timeout_s": "超时（秒）", "heartbeat_interval_s": "心跳间隔（秒）", "enabled": "启用状态",
}


class ProposeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "set_main_model", "update_executor_profile", "set_runtime_paused",
        "toggle_capability", "add_builtin_skill", "setup_local_worker",
    ]
    model: str | None = Field(default=None, max_length=128)
    executor_class: str | None = Field(default=None, max_length=32)
    fallback_model: str | None = Field(default=None, max_length=128)
    effort: Literal["low", "medium", "high"] | None = None
    max_concurrent: int | None = Field(default=None, ge=1, le=32)
    timeout_s: int | None = Field(default=None, ge=10, le=7200)
    heartbeat_interval_s: int | None = Field(default=None, ge=1, le=120)
    enabled: bool | None = None
    paused: bool | None = None
    kind: Literal["skill", "mcp", "tool"] | None = None
    slug: str | None = Field(default=None, max_length=128)
    auto_attach: bool | None = None
    reason: str = Field(default="", max_length=200)


def proposal_digest(action: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json({"action": action, "payload": payload}).encode("utf-8")).hexdigest()


def _bool_label(value: Any) -> str:
    return "开启" if value else "关闭"


def _fmt_field(key: str, val: Any) -> str:
    if key == "enabled":
        return _bool_label(val)
    if key == "effort":
        return EFFORT_LABELS.get(str(val), str(val))
    return str(val)


def _plan_model(ctx, inp: ProposeInput):
    if not inp.model or ctx["catalog"] is None or not ctx["catalog"].is_verified_model(inp.model):
        return None, "模型不在已验证目录中，请先查看 verified_models 后再提议。"
    before = selected_model(ctx["ledger"], ctx["settings"]) or "未设置"
    if before == inp.model:
        return None, f"当前主脑模型已经是 {inp.model}。"
    return ("切换主脑模型", [{"field": "主脑模型", "before": before, "after": inp.model}], {"model": inp.model}), None


def _plan_executor(ctx, inp: ProposeInput):
    cls = inp.executor_class or ""
    if cls not in onboarding.KNOWN_CLASSES:
        return None, f"未知执行器：{cls}；可选 {', '.join(onboarding.KNOWN_CLASSES)}。"
    current = _profile_payload(ctx["ledger"])["profiles"][cls]
    updates = {k: getattr(inp, k) for k in FIELD_LABELS if getattr(inp, k) is not None}
    if not updates:
        return None, "未指定任何要修改的执行器字段。"
    for key in ("model", "fallback_model"):
        if key in updates and (ctx["catalog"] is None or not ctx["catalog"].is_verified_model(updates[key])):
            return None, f"{key} 不在已验证模型目录中。"
    merged = {k: current.get(k) for k in ProfileReq.model_fields}
    merged.update(updates)
    try:
        ProfileReq.model_validate(merged)
    except ValidationError as exc:
        return None, f"参数不合法：{exc.errors()[0].get('msg', 'invalid')}"
    changes = [{"field": FIELD_LABELS[k], "before": _fmt_field(k, current.get(k)), "after": _fmt_field(k, v)}
               for k, v in updates.items() if current.get(k) != v]
    if not changes:
        return None, "所选字段与当前配置一致，无需变更。"
    return (f"更新 {EXECUTOR_LABELS.get(cls, cls)} 配置", changes, {"executor_class": cls, "updates": updates}), None


def _plan_paused(ctx, inp: ProposeInput):
    if inp.paused is None:
        return None, "缺少 paused 布尔值。"
    with ctx["ledger"].readonly() as db:
        row = db.get(S.Setting, ("runtime", "paused"))
        current = bool((row.value or {}).get("paused", False)) if row else False
    if current == inp.paused:
        return None, f"当前系统已处于{'暂停' if inp.paused else '运行'}状态。"
    title = "暂停后台调度" if inp.paused else "恢复后台调度"
    return (title, [{"field": "调度状态", "before": "暂停" if current else "运行", "after": "暂停" if inp.paused else "运行"}], {"paused": bool(inp.paused)}), None


def _plan_capability(ctx, inp: ProposeInput):
    if not inp.kind or not inp.slug:
        return None, "缺少能力 kind 或 slug。"
    record = _read_capability(ctx["ledger"], inp.kind, inp.slug)
    if record is None:
        return None, f"未找到能力 {inp.kind}/{inp.slug}。"
    updates = {k: getattr(inp, k) for k in ("enabled", "auto_attach") if getattr(inp, k) is not None}
    if not updates:
        return None, "请至少指定 enabled 或 auto_attach。"
    changes = [{"field": "启用" if k == "enabled" else "自动装配", "before": _bool_label(record.get(k, True)), "after": _bool_label(v)}
               for k, v in updates.items() if bool(record.get(k, True)) != bool(v)]
    if not changes:
        return None, "目标开关与当前状态一致，无需变更。"
    return (f"调整能力「{record.get('name') or inp.slug}」", changes, {"kind": inp.kind, "slug": inp.slug, "updates": updates}), None


def _plan_skill(ctx, inp: ProposeInput):
    if not inp.slug or ctx["plugins"] is None:
        return None, "缺少内置技能 slug。"
    entry = next((e for e in builtin_catalog(ctx["plugins"]) if e["slug"] == inp.slug), None)
    if entry is None:
        return None, f"未找到内置技能 {inp.slug}。"
    if _read_capability(ctx["ledger"], "skill", inp.slug) is not None:
        return None, f"内置技能 {inp.slug} 已在能力库中。"
    return (f"添加内置技能「{entry['name']}」", [{"field": "技能", "before": "未添加", "after": f"{entry['name']} ({inp.slug})"}], {"slug": inp.slug}), None


def _plan_worker(ctx, inp: ProposeInput):
    if (inp.executor_class or "claude-code") != "claude-code":
        return None, "本机一键接入目前仅支持 Claude Code。"
    if ctx["local_worker"] is None or ctx["catalog"] is None:
        return None, "当前控制服务未启用本机工作机托管。"
    profile = _profile_payload(ctx["ledger"])["profiles"]["claude-code"]
    if not profile.get("enabled") or not is_gateway_model_id(profile.get("model")):
        return None, "Claude Code 档案未启用或模型未就绪，请先提议 update_executor_profile。"
    return ("接入本机只读工作机", [{"field": "工作机", "before": "按当前节点状态", "after": f"配置并启动 Claude Code（{profile['model']}）"}], {"executor_class": "claude-code"}), None


_PLANNERS = {
    "set_main_model": _plan_model, "update_executor_profile": _plan_executor, "set_runtime_paused": _plan_paused,
    "toggle_capability": _plan_capability, "add_builtin_skill": _plan_skill, "setup_local_worker": _plan_worker,
}


def build_proposal(ctx: dict[str, Any], inp: ProposeInput) -> tuple[dict[str, Any] | None, str | None]:
    planned, err = _PLANNERS[inp.action](ctx, inp)
    if err or planned is None:
        return None, err
    title, changes, payload = planned
    return {
        "kind": "config_proposal", "id": f"prop_{uuid.uuid4().hex[:12]}", "action": inp.action,
        "title": title, "summary": inp.reason.strip(), "changes": changes,
        "payload": payload, "sha256": proposal_digest(inp.action, payload), "status": "pending",
    }, None


def _apply_model(ctx, payload, _block):
    model = payload.get("model")
    if ctx["catalog"] is None or not ctx["catalog"].is_verified_model(model):
        raise LedgerError("invalid_model", "所选模型已不在已验证目录中，请刷新模型目录后重试。", status=422)
    ctx["ledger"].upsert_setting_in_tx(ctx["db"], "model", "router", {"id": model})
    return f"主脑模型已切换为 {model}。"


def _apply_executor(ctx, payload, _block):
    cls = str(payload.get("executor_class") or "")
    if cls not in onboarding.KNOWN_CLASSES:
        raise LedgerError("invalid_executor", f"未知执行器：{cls}", status=422)
    updates = dict(payload.get("updates") or {})
    for key in ("model", "fallback_model"):
        if key in updates and (ctx["catalog"] is None or not ctx["catalog"].is_verified_model(updates[key])):
            raise LedgerError("invalid_model", f"{key} 已不在已验证目录中。", status=422)
    row = ctx["db"].get(S.Setting, ("executor", cls), with_for_update=True)
    current = (row.value if row else None) or onboarding.default_profile()
    merged = {k: current.get(k) for k in ProfileReq.model_fields}
    merged.update(updates)
    validated = ProfileReq.model_validate(merged).model_dump(mode="json")
    ctx["ledger"].upsert_setting_in_tx(ctx["db"], "executor", cls, {**validated, "updated_at": utcnow().isoformat()})
    return f"已更新 {EXECUTOR_LABELS.get(cls, cls)} 配置。"


def _apply_paused(ctx, payload, block):
    paused = bool(payload.get("paused"))
    ctx["ledger"].set_runtime_in_tx(ctx["db"], f"cfg_{block['id']}", paused=paused)
    return "已暂停后台调度。" if paused else "已恢复后台调度。"


def _apply_capability(ctx, payload, _block):
    kind, slug = str(payload.get("kind") or ""), str(payload.get("slug") or "")
    row = ctx["db"].get(S.Setting, (CAPABILITY_NS, capability_key(kind, slug)), with_for_update=True)
    record = dict(row.value or {}) if row is not None else None
    if record is None:
        raise LedgerError("not_found", f"能力 {kind}/{slug} 已不存在。", status=404)
    record.update({k: bool(v) for k, v in dict(payload.get("updates") or {}).items() if k in ("enabled", "auto_attach")})
    ctx["ledger"].upsert_setting_in_tx(ctx["db"], CAPABILITY_NS, capability_key(kind, slug), record)
    return f"已更新能力「{record.get('name') or slug}」。"


def _apply_skill(ctx, payload, _block):
    slug = str(payload.get("slug") or "")
    entry = next((e for e in (builtin_catalog(ctx["plugins"]) if ctx["plugins"] is not None else []) if e["slug"] == slug), None)
    if entry is None:
        raise LedgerError("not_found", f"未找到内置技能 {slug}。", status=404)
    body = {k: entry[k] for k in ("kind", "slug", "name", "summary", "category", "access_tier", "content") if k in entry}
    body["executors"] = ["claude-code"]
    install_capability(ctx["ledger"], CapabilityStore(ctx["ledger"], ctx["settings"]), "skill", slug, body)
    return f"已添加内置技能「{entry['name']}」。"


def _apply_worker(ctx, _payload, _block):
    require_control_host(ctx["request"], ctx["settings"])
    if ctx["local_worker"] is None or ctx["catalog"] is None:
        raise LedgerError("unavailable", "当前控制服务不能托管本机工作机。", status=403)
    profile = _profile_payload(ctx["ledger"])["profiles"]["claude-code"]
    effective = resolve_worker_model(ctx["ledger"], "claude-code", profile.get("model"))
    if not profile.get("enabled") or not is_gateway_model_id(effective):
        raise LedgerError("profile_not_ready", "Claude Code 档案未启用或模型未就绪。", status=422)
    result = ctx["local_worker"].apply(ctx["ledger"], ctx["settings"], ctx["catalog"], effective, _mint_local_enrollment)
    if not result.get("ok"):
        raise LedgerError("setup_failed", f"本机工作机配置未完成：{result.get('error') or result.get('stage')}", status=409)
    return f"本机工作机已配置（{effective}），当前状态：{result.get('stage')}。"


_APPLIERS = {
    "set_main_model": _apply_model, "update_executor_profile": _apply_executor, "set_runtime_paused": _apply_paused,
    "toggle_capability": _apply_capability, "add_builtin_skill": _apply_skill, "setup_local_worker": _apply_worker,
}


def execute_proposal(ctx: dict[str, Any], block: dict[str, Any]) -> str:
    action, payload = str(block.get("action") or ""), dict(block.get("payload") or {})
    if proposal_digest(action, payload) != block.get("sha256"):
        raise LedgerError("integrity_error", "配置提议校验失败，已拒绝执行。", status=409)
    handler = _APPLIERS.get(action)
    if handler is None:
        raise LedgerError("unknown_action", f"不支持的配置动作：{action}", status=422)
    return handler(ctx, payload, block)
