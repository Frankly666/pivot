from __future__ import annotations
from datetime import datetime
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo
from pivot_ledger import Ledger, Projection
from pivot_ledger.views import protected_projection_floor, trim_projection
FORMAT_LINE = ('输出格式：仅输出一个 JSON 对象（无解释、无多余花括号），kind 为 "answer" | "dispatch" | '
               '"clarify" | "lookup" | "remember"；字段与约束见上文「输出契约」。')
TAIL_OVERHEAD, MIN_PROJECTION, EQUIPMENT_LINE_MAX = 64, 400, 200
SHANGHAI = ZoneInfo("Asia/Shanghai")
_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")
def shanghai_now() -> datetime:
    return datetime.now(SHANGHAI)
def current_time_line(now: datetime | None = None) -> str:
    moment = now or shanghai_now()
    return f"当前时间：{moment:%Y-%m-%d} 星期{_WEEKDAYS[moment.weekday()]} {moment:%H:%M}（Asia/Shanghai）"
def _read_agent_docs(agent_dir: Path) -> str:
    parts: list[str] = []
    sys_md = agent_dir / "SYSTEM.md"
    if sys_md.is_file(): parts.append(sys_md.read_text(encoding="utf-8").strip())
    rules_dir = agent_dir / "rules"
    if rules_dir.is_dir():
        parts.extend(p.read_text(encoding="utf-8").strip() for p in sorted(rules_dir.glob("*.md")))
    return "\n\n".join(p for p in parts if p)
def _attachment_block(attachments: list[dict] | None) -> str:
    lines = []
    for item in attachments or []:
        meta = f"类型 {item.get('media_type') or '未知'}，{item.get('size') or 0} 字节"
        if item.get("uri"):
            meta += f"，句柄 {item['uri']}"
        lines.append(f"- {item.get('title') or item.get('name') or 'file'}（{meta}）")
    if not lines:
        return ""
    return "\n## 附件\n" + "\n".join(lines) + "\n以上只有元信息：没有正文、没有可读路径，读取方式由执行方按句柄下发。"
def equipment_line(labels: list[str]) -> str:
    names = [name.strip() for name in dict.fromkeys(labels) if name and name.strip()]
    if not names: return ""
    line, more = "已装备扩展能力（派单后由任务模块自动装配，无需在 plugin 中填写）：", 0
    for index, name in enumerate(names):
        candidate = f"{line}{'、' if index else ''}{name}"
        if len(candidate) + (12 if index < len(names) - 1 else 0) > EQUIPMENT_LINE_MAX:
            more = len(names) - index
            break
        line = candidate
    suffix = f"（共 {len(names)} 项）" if not more else f"等（共 {len(names)} 项）"
    return f"{line}{suffix}"[:EQUIPMENT_LINE_MAX]
def template_catalog_lines(ledger: Ledger, message=None) -> list[str]:
    from pivot_ledger.worker_templates import list_worker_templates
    with ledger.readonly() as db:
        templates = list_worker_templates(db, enabled_only=True)
    lines = []
    for tpl in templates:
        review = (tpl.get('handoff') or {}).get('review_template')
        suffix = f' 自动接力:{review}' if review else ''
        lines.append(f"- {tpl['slug']} ({tpl['name']}, {tpl['access_tier']}): {tpl.get('when_to_use', '')}{suffix}")
    if message and (chosen := next((b['slug'] for b in message.blocks if b.get('kind') == 'worker_template'), None)):
        lines.append(f'本次用户指定模板 {chosen}，请按其权限派单。')
    return lines


def build_router_prompt(*, agent_dir: Path, catalog_lines: Iterable[str], preferences: dict[str, str],
                        projection: Projection, current_text: str, attachments: list[dict] | None = None,
                        budget: int = 8000, now: datetime | None = None, target_summary: str = "",
                        equipment_labels: list[str] | None = None, template_lines: Iterable[str] = ()) -> tuple[str, str]:
    rules_block = _read_agent_docs(agent_dir)
    intent = current_text.lower()
    skills = (("capability-install", ("安装", "导入", "skill", "技能", "mcp", "添加工具")),
              ("plugin-author", ("插件", "plugin", "做个面板", "开发面板")))
    for skill, hints in skills:
        path = Path(__file__).parent / "skills" / skill / "SKILL.md"
        if any(hint in intent for hint in hints) and path.is_file():
            rules_block += "\n\n" + path.read_text(encoding="utf-8").strip()
    cat_block = "\n".join(catalog_lines) or "(当前未加载插件)"
    pref_block = "\n".join(f"- {key}: {value}" for key, value in sorted(preferences.items())) or "(无)"
    capability = equipment_line(equipment_labels or [])
    capability_block = f"## 能力目录\n{cat_block}" + (f"\n{capability}" if capability else "")
    if templates := "\n".join(template_lines):
        capability_block += "\n\n## Worker 模板预设\n" + templates
    system_prompt = "\n\n".join((rules_block, current_time_line(now), capability_block,
                                     f"## 用户偏好\n{pref_block}", FORMAT_LINE))
    att_block, proj_text = _attachment_block(attachments), projection.text
    target = (target_summary or "").strip("\n")
    raw = budget - len(system_prompt) - len(current_text) - len(att_block) - TAIL_OVERHEAD - len(target) - (2 if target else 0)
    avail = max(MIN_PROJECTION, raw, len(protected_projection_floor(proj_text)))
    if len(proj_text) > avail: proj_text, _ = trim_projection(proj_text, avail)
    target_part = f"\n\n{target}" if target else ""
    return system_prompt, f"{proj_text}{target_part}{att_block}\n\n## 当前用户消息\n{current_text}"
