"""Agent-mode inspection and proposal helpers for Worker templates (ADR-0007)."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from pivot_app.worker_templates import (
    WorkerTemplateWrite,
    _check_text,
    list_template_views,
    upsert_worker_template_in_tx,
)
from pivot_ledger import LedgerError
from pivot_ledger.worker_templates import get_worker_template

_TIER_LABELS = {"readonly": "只读", "worktree": "工作区改代码", "external": "外部操作"}
_EFFORT_LABELS = {"low": "低", "medium": "中", "high": "高"}


def snapshot_worker_templates(ctx: dict[str, Any]) -> dict[str, Any]:
    rows = list_template_views(ctx["ledger"])
    return {
        "worker_templates": [
            {
                "slug": row["slug"],
                "name": row["name"],
                "summary": row["summary"],
                "access_tier": row["access_tier"],
                "enabled": row["enabled"],
                "builtin": row["builtin"],
                "customized": row["customized"],
                "equipment": list(row["equipment"]),
                "inherit_global_auto_attach": row["inherit_global_auto_attach"],
                "executor": row["executor"],
                "model": row["model"],
                "effort": row["effort"],
                "handoff": row["handoff"],
                "ready": row["readiness"]["ready"],
                "issues": list(row["readiness"]["issues"]),
            }
            for row in rows
        ]
    }


def _fmt_handoff(handoff: dict[str, Any] | None) -> str:
    if not handoff:
        return "无"
    rework = "自动返工" if handoff.get("auto_rework_on_findings", True) else "仅报告"
    return f"{handoff.get('review_template')}（{rework}，最多 {handoff.get('max_review_rounds', 2)} 轮）"


def _fmt_field(key: str, val: Any) -> str:
    if key in ("enabled", "inherit_global_auto_attach"):
        return "开启" if val else "关闭"
    if key == "access_tier":
        return _TIER_LABELS.get(str(val), str(val))
    if key == "effort":
        return _EFFORT_LABELS.get(str(val), "默认") if val else "默认"
    if key == "equipment":
        return "、".join(val) if val else "无"
    if key == "handoff":
        return _fmt_handoff(val)
    if key == "instructions":
        return f"已更新（{len(str(val or ''))} 字）"
    return str(val) if val not in (None, "") else "默认"


_FIELD_LABELS = (
    ("name", "名称"),
    ("summary", "简介"),
    ("when_to_use", "适用场景"),
    ("access_tier", "权限档位"),
    ("equipment", "预设技能"),
    ("inherit_global_auto_attach", "继承全局技能"),
    ("executor", "执行器"),
    ("model", "模型"),
    ("effort", "思考强度"),
    ("timeout_s", "超时（秒）"),
    ("handoff", "自动接力"),
    ("enabled", "启用状态"),
    ("instructions", "角色指令"),
)


def _validate_body(slug: str, raw: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if raw.get("slug") is not None and raw["slug"] != slug:
        return None, "模板标识与 slug 不一致。"
    try:
        parsed = WorkerTemplateWrite.model_validate({**raw, "slug": slug})
    except ValidationError as exc:
        err = exc.errors(include_input=False)[0]
        return None, f"模板参数不合法：{'.'.join(map(str, err['loc']))}: {err.get('msg', 'invalid')}"
    data = parsed.model_dump(mode="json")
    if data["handoff"] and data["handoff"]["review_template"] == slug:
        return None, "模板不能复核自身。"
    try:
        for field in ("name", "summary", "when_to_use", "instructions", "model"):
            _check_text(field, data[field] or "")
    except LedgerError as exc:
        return None, exc.message
    return data, None


def _diff_changes(current: dict[str, Any] | None, candidate: dict[str, Any]) -> list[dict[str, str]]:
    changes: list[dict[str, str]] = []
    for key, label in _FIELD_LABELS:
        before_val = current.get(key) if current else None
        after_val = candidate.get(key)
        if before_val == after_val:
            continue
        before = "未创建" if current is None else _fmt_field(key, before_val)
        after = f"已填写（{len(str(after_val or ''))} 字）" if current is None and key == "instructions" else _fmt_field(key, after_val)
        changes.append({"field": label, "before": before, "after": after})
    return changes


def plan_upsert_worker_template(ctx: dict[str, Any], inp: Any) -> tuple[tuple[str, list[dict[str, str]], dict[str, Any]] | None, str | None]:
    raw_input = dict(inp.template) if isinstance(getattr(inp, "template", None), dict) else {}
    slug = str(inp.slug or raw_input.get("slug") or "").strip()
    if not slug:
        return None, "请指定 Worker 模板 slug（如 mr-reviewer 或 custom-helper）。"
    if raw_input.get("slug") is not None and raw_input["slug"] != slug:
        return None, "模板 slug 与 payload 中的 slug 不一致。"
    with ctx["ledger"].readonly() as db:
        current = get_worker_template(db, slug)
    base = {k: current[k] for k in WorkerTemplateWrite.model_fields if current and k in current}
    merged = {**base, **raw_input, "slug": slug}
    if inp.enabled is not None and "enabled" not in raw_input:
        merged["enabled"] = inp.enabled
    candidate, err = _validate_body(slug, merged)
    if err or candidate is None:
        return None, err or "模板参数无效。"
    changes = _diff_changes(current, candidate)
    if not changes:
        return None, "模板内容与当前配置一致，无需变更。"
    action_label = "更新" if current else "创建"
    title = f"{action_label} Worker 模板「{candidate['name']}」"
    return (title, changes, {"slug": slug, "body": candidate}), None


def apply_upsert_worker_template(ctx: dict[str, Any], payload: dict[str, Any], _block: dict[str, Any]) -> str:
    slug = str(payload.get("slug") or "")
    body = payload.get("body")
    if not slug or not isinstance(body, dict):
        raise LedgerError("invalid_template", "模板变更载荷缺失。", status=422)
    saved = upsert_worker_template_in_tx(ctx["db"], slug, body)
    return f"已保存 Worker 模板「{saved['name']}」（{saved['slug']}）。"
