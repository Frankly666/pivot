"""Build reviewable plugin drafts. No file writes, module loading or registration."""

from __future__ import annotations

import re

import yaml

from pivot_app.plugin import PluginManifest
from pivot_ledger.redact import redact_text

# Only aggregate projections exposed by ScreenProps.view, never an expression provided by the user.
_PANEL_METRICS = {"items": "view.items.length", "workers": "view.workers.length", "plugins": "view.plugins.length"}


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= limit or not value.strip():
        raise ValueError("请检查插件说明及其长度")
    if not value.isprintable() or redact_text(value) != value or re.search(r"[<>\x60]|://", value):
        raise ValueError("插件草稿只接受不含凭据或链接的单行纯文本")
    return value.strip()


def build_plugin_draft(name: str, spec: dict) -> dict:
    """Render an inert, owner-reviewed design; the caller owns persistence and confirmation."""
    # The plugin loader has a narrower name contract than the general capability catalog.
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,39}", name):
        raise ValueError("插件名限 2–40 位小写字母、数字或连字符，且以字母开头")
    if not isinstance(spec, dict):
        raise ValueError("插件草稿须为对象")
    summary = _text(spec.get("summary"), 40)
    target = spec.get("target", "workflow")
    if target == "panel":
        metric = spec.get("metric")
        if set(spec) != {"target", "summary", "metric"} or not isinstance(metric, str) or metric not in _PANEL_METRICS:
            raise ValueError("面板仅支持 items、workers 或 plugins 数量")
        return {"target": "panel", "panel": {"id": name, "title": summary, "binding": _PANEL_METRICS[metric]}}
    if target != "workflow" or spec.keys() - {"target", "summary", "when_to_use", "instructions"}:
        raise ValueError("只接受工作流或面板说明，不允许自定义权限或执行器")
    when = _text(spec.get("when_to_use"), 60)
    instructions = _text(spec.get("instructions"), 1000)
    manifest = PluginManifest(
        apiVersion="pivot.plugin/v1", name=name, version="0.1.0", summary=summary, when_to_use=when,
        inputs={"goal": {"type": "string", "required": True}},
        outputs=["report"], requires=["os=linux"], access="readonly",
        runner={"executor": "claude-code", "model": "", "timeout_s": 300},
        skills=[name], ui={"renderer": "report"},
    )
    # Use a real serializer: punctuation in natural language must never add manifest keys.
    content = yaml.safe_dump(manifest.model_dump(mode="json", exclude_unset=True), allow_unicode=True, sort_keys=False)
    skill = (
        f"# {summary}\n\n适用场景：{when}\n\n任务：{instructions}\n\n"
        "仅限只读，禁止写入或对外发送。交付报告需列出依据与结论，缺少证据时说明限制。\n"
    )
    return {"target": "workflow", "files": {"plugin.yaml": content, f"skills/{name}/SKILL.md": skill}}
