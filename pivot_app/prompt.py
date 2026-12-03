"""Declarative system prompt builder from agent/*.md + Ledger.project() (03 §3.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from pivot_ledger import Projection


def _read_agent_docs(agent_dir: Path) -> str:
    parts: list[str] = []
    sys_md = agent_dir / "SYSTEM.md"
    if sys_md.is_file():
        parts.append(sys_md.read_text(encoding="utf-8").strip())
    rules_dir = agent_dir / "rules"
    if rules_dir.is_dir():
        for p in sorted(rules_dir.glob("*.md")):
            parts.append(p.read_text(encoding="utf-8").strip())
    return "\n\n".join(p for p in parts if p)


def build_router_prompt(
    *,
    agent_dir: Path,
    catalog_lines: Iterable[str],
    preferences: dict[str, str],
    projection: Projection,
    current_text: str,
    attachments: list[dict] | None = None,
    budget: int = 8000,
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) strictly without event payload blobs."""
    rules_block = _read_agent_docs(agent_dir)
    cat_block = "\n".join(catalog_lines) or "(当前未加载插件)"
    pref_lines = [f"- {k}: {v}" for k, v in sorted(preferences.items())]
    pref_block = "\n".join(pref_lines) or "(无)"

    system_prompt = "\n\n".join(
        [
            rules_block,
            f"## 能力目录\n{cat_block}",
            f"## 用户偏好\n{pref_block}",
            '输出格式：仅输出一个 JSON 对象，kind 为 "answer" | "dispatch" | "clarify" | "lookup" | "remember"。',
        ]
    )

    att_lines = [f"- 附件: {a.get('title') or a.get('name') or 'file'} ({a.get('uri') or ''})" for a in (attachments or [])]
    att_block = ("\n## 附件\n" + "\n".join(att_lines)) if att_lines else ""
    proj_text = projection.text
    avail = max(400, budget - len(system_prompt) - len(current_text) - len(att_block) - 64)
    if len(proj_text) > avail:
        proj_text = proj_text[:avail]

    user_prompt = f"{proj_text}{att_block}\n\n## 当前用户消息\n{current_text}"
    return system_prompt, user_prompt
