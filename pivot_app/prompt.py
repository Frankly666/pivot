"""Declarative system prompt builder from agent/*.md + Ledger.project() (03 §3.4)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

from pivot_ledger import Projection
from pivot_ledger.views import protected_projection_floor, trim_projection

FORMAT_LINE = '输出格式：仅输出一个 JSON 对象（无解释、无多余花括号），kind 为 "answer" | "dispatch" | "clarify" | "lookup" | "remember"；字段与约束见上文「输出契约」。'
TAIL_OVERHEAD = 64  # "\n\n## 当前用户消息\n" 及余量
MIN_PROJECTION = 400
EQUIPMENT_LINE_MAX = 200
SHANGHAI = ZoneInfo("Asia/Shanghai")
_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")


def shanghai_now() -> datetime:
    return datetime.now(SHANGHAI)


def current_time_line(now: datetime | None = None) -> str:
    """The one fact the model cannot know: today's date and weekday, in the user's timezone.

    Without it the main brain guesses the date from its training data, so 「今天星期几」 comes back wrong.
    """
    moment = now or shanghai_now()
    return f"当前时间：{moment:%Y-%m-%d} 星期{_WEEKDAYS[moment.weekday()]} {moment:%H:%M}（Asia/Shanghai）"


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


def _attachment_block(attachments: list[dict] | None) -> str:
    """Metadata only: the main brain never gets attachment bodies, so it must not pretend it read them."""
    lines = []
    for a in attachments or []:
        meta = f"类型 {a.get('media_type') or '未知'}，{a.get('size') or 0} 字节"
        if a.get("uri"):
            meta += f"，句柄 {a['uri']}"
        lines.append(f"- {a.get('title') or a.get('name') or 'file'}（{meta}）")
    return ("\n## 附件\n" + "\n".join(lines) + "\n以上只有元信息：没有正文、没有可读路径，读取方式由执行方按句柄下发。") if lines else ""


def equipment_line(labels: list[str]) -> str:
    """One bounded line naming the extension capabilities the task module will attach (ADR-0006 §11).

    It exists so the main brain does not refuse work it can in fact dispatch; it never grows the catalog,
    and it is empty when nothing is installed.
    """
    names = [name.strip() for name in dict.fromkeys(labels) if name and name.strip()]
    if not names:
        return ""
    head = "已装备扩展能力（派单后由任务模块自动装配，无需在 plugin 中填写）："
    line, more = head, 0
    for index, name in enumerate(names):
        candidate = f"{line}{'、' if index else ''}{name}"
        if len(candidate) + (12 if index < len(names) - 1 else 0) > EQUIPMENT_LINE_MAX:
            more = len(names) - index
            break
        line = candidate
    return f"{line}（共 {len(names)} 项）" if not more else f"{line}等（共 {len(names)} 项）"[:EQUIPMENT_LINE_MAX]


def build_router_prompt(
    *,
    agent_dir: Path,
    catalog_lines: Iterable[str],
    preferences: dict[str, str],
    projection: Projection,
    current_text: str,
    attachments: list[dict] | None = None,
    budget: int = 8000,
    now: datetime | None = None,
    target_summary: str = "",
    equipment_labels: list[str] | None = None,
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) strictly without event payload blobs.

    `now` exists so tests can inject a fixed moment; the runner passes the real one.
    `target_summary` (## 本回合明确引用任务) is part of the projection budget: it is
    trimmed as projection text instead of riding after it outside the budget.
    """
    rules_block = _read_agent_docs(agent_dir)
    # Only packaged, reviewed skills are part of the model prompt; never private drafts.
    intent = current_text.lower()
    for skill, hints in (
        ("capability-install", ("安装", "导入", "skill", "技能", "mcp", "添加工具")),
        ("plugin-author", ("插件", "plugin", "做个面板", "开发面板")),
    ):
        path = Path(__file__).parent / "skills" / skill / "SKILL.md"
        if any(hint in intent for hint in hints) and path.is_file():
            rules_block += "\n\n" + path.read_text(encoding="utf-8").strip()
    cat_block = "\n".join(catalog_lines) or "(当前未加载插件)"
    pref_lines = [f"- {k}: {v}" for k, v in sorted(preferences.items())]
    pref_block = "\n".join(pref_lines) or "(无)"

    capability_line = equipment_line(equipment_labels or [])
    system_prompt = "\n\n".join(
        [
            rules_block,
            current_time_line(now),
            f"## 能力目录\n{cat_block}" + (f"\n{capability_line}" if capability_line else ""),
            f"## 用户偏好\n{pref_block}",
            FORMAT_LINE,
        ]
    )

    att_block = _attachment_block(attachments)
    proj_text = projection.text
    # ## 本回合明确引用任务 shares the projection's budget instead of riding after it.
    target_block = (target_summary or "").strip("\n")
    raw_avail = budget - len(system_prompt) - len(current_text) - len(att_block) - TAIL_OVERHEAD - len(target_block) - (2 if target_block else 0)
    # A long current message can squeeze raw_avail below the protected tail (3 newest
    # conversation lines + the last clarify question + the section headers). The floor
    # is whole lines, never a character tail-cut, so a long current message must not
    # buy its own room by cutting the newest context out of the projection.
    avail = max(MIN_PROJECTION, raw_avail, len(protected_projection_floor(proj_text)))
    if len(proj_text) > avail:
        proj_text, _evicted = trim_projection(proj_text, avail)

    target_part = f"\n\n{target_block}" if target_block else ""
    user_prompt = f"{proj_text}{target_part}{att_block}\n\n## 当前用户消息\n{current_text}"
    return system_prompt, user_prompt
