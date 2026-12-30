"""Worker template defaults and read-only settings resolution (ADR-0007)."""

from __future__ import annotations

from copy import deepcopy
from types import MappingProxyType
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.equipment import capability_key
from pivot_ledger.types import sha256_text

WORKER_TEMPLATE_NS = "worker_template"
TEMPLATE_SLUG_PATTERN = r"^[a-z][a-z0-9-]{1,39}$"
MAX_REVIEW_ROUNDS = 3


def _builtin_skill(*words: str) -> str:
    """The catalog prefixes a built-in skill with its parent plugin's slug."""
    slug = "-".join(words)
    return capability_key("skill", f"{slug}--{slug}")


BUILTIN_WORKER_TEMPLATES = MappingProxyType(
    {
        "coder": MappingProxyType(
            {
                "slug": "coder",
                "name": "写代码",
                "summary": "在隔离工作区按需求实现改动并运行测试",
                "when_to_use": "用户要求编写代码、修复缺陷、重构实现或补充测试时使用",
                "instructions": (
                    "先阅读需求、仓库规范、相关实现和测试，再动手修改。遵循仓库约定，在隔离工作区只做满足需求的最小改动。\n"
                    "补充必要的测试，运行相关单元测试和仓库快检。逐项说明改动的文件、行为和验证结果，如实列出失败或未运行的检查及原因。\n"
                    "未经用户明确审批，禁止推送代码、创建或更新 MR 等对外操作。"
                ),
                "equipment": (_builtin_skill("code", "change"),),
                "inherit_global_auto_attach": False,
                "access_tier": "worktree",
                "executor": None,
                "model": None,
                "effort": None,
                "timeout_s": None,
                "handoff": MappingProxyType(
                    {
                        "review_template": "mr-reviewer",
                        "auto_rework_on_findings": True,
                        "max_review_rounds": 2,
                    }
                ),
                "enabled": True,
            }
        ),
        "mr-reviewer": MappingProxyType(
            {
                "slug": "mr-reviewer",
                "name": "检查 MR",
                "summary": "只读审查代码变更或 MR diff，输出分级审查报告",
                "when_to_use": "需要审查代码改动、检查 MR diff、复核写代码结果或识别风险缺陷时使用",
                "instructions": (
                    "只读审查代码变更或 MR diff，结合需求和上下文检查正确性、边界条件、安全性、回归风险及测试覆盖。禁止修改文件或对外发表评论。\n"
                    "按「阻塞问题」「潜在风险」「优化建议」分节报告，逐项给出文件与行号、触发条件、影响和修复建议，无发现时写明「无」。\n"
                    "最后单独一行给出结论。有阻塞问题写「结论：需要返工」，否则写「结论：通过」。"
                ),
                "equipment": (),
                "inherit_global_auto_attach": False,
                "access_tier": "readonly",
                "executor": None,
                "model": None,
                "effort": None,
                "timeout_s": None,
                "handoff": None,
                "enabled": True,
            }
        ),
    }
)


def template_instructions_sha256(instructions: str) -> str:
    return sha256_text(instructions)


def builtin_worker_template(slug: str) -> dict[str, Any] | None:
    factory = BUILTIN_WORKER_TEMPLATES.get(slug)
    if factory is None:
        return None
    return {
        **factory,
        "equipment": list(factory["equipment"]),
        "handoff": dict(factory["handoff"]) if factory["handoff"] else None,
        "builtin": True,
        "customized": False,
        "updated_at": None,
    }


def _resolve(slug: str, row: S.Setting | None) -> dict[str, Any] | None:
    factory = builtin_worker_template(slug)
    if row is None:
        return factory
    value = deepcopy(row.value or {})
    return {
        **(factory or {}),
        **value,
        "slug": slug,
        "builtin": factory is not None,
        "customized": factory is not None,
        "updated_at": value.get("updated_at") or row.updated_at.isoformat(),
    }


def get_worker_template(db: Session, slug: str) -> dict[str, Any] | None:
    return _resolve(slug, db.get(S.Setting, (WORKER_TEMPLATE_NS, slug)))


def list_worker_templates(db: Session, *, enabled_only: bool = False) -> list[dict[str, Any]]:
    query = select(S.Setting).where(S.Setting.namespace == WORKER_TEMPLATE_NS)
    rows = {row.key: row for row in db.scalars(query)}
    slugs = [*BUILTIN_WORKER_TEMPLATES, *sorted(rows.keys() - BUILTIN_WORKER_TEMPLATES.keys())]
    templates = (_resolve(slug, rows.get(slug)) for slug in slugs)
    return [tpl for tpl in templates if tpl is not None and (not enabled_only or tpl.get("enabled", True))]


def require_enabled_template(db: Session, slug: str) -> dict[str, Any]:
    tpl = get_worker_template(db, slug)
    if not tpl or not tpl.get('enabled', True):
        raise ValueError(f'Worker 模板「{slug}」不存在或已停用，请选择已启用的模板。')
    return tpl


def template_mention(text: str, templates: list[dict[str, Any]]) -> str | None:
    text = text.strip()
    if not text.startswith('@'):
        return None
    value = text[1:]
    matches = [(len(label), label == tpl['slug'], tpl['slug']) for tpl in templates
               for label in (tpl['slug'], tpl['name']) if value.startswith(label)
               and (len(value) == len(label) or value[len(label)].isspace())]
    return max(matches)[2] if matches else None
