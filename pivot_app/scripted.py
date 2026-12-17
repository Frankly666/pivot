"""Explicit simulated Router for local gates; never a live-model fallback."""
from __future__ import annotations

import re
from typing import Any

from pivot_app.decision import Answer, Calculation, Decision, Dispatch, Lookup, Remember


def _pick_by_access(plugins: list[dict[str, Any]], access: str, text: str = "") -> str:
    candidates = [p for p in plugins if p.get("access") == access] or plugins
    if not candidates:
        return "default"
    if not text:
        return str(candidates[0]["name"])
    scored = [(sum(token in text.lower() for token in ("调研", "搜索", "检查", "分析", "代码", "修改", "修复", "同步", "外部", "发布") if token in f"{p.get('summary', '')} {p.get('when_to_use', '')}".lower()), str(p["name"])) for p in candidates]
    return sorted(scored, key=lambda x: (-x[0], x[1]))[0][1]


def default_heuristic_decision(text: str, plugins: list[dict[str, Any]]) -> Decision:
    low = text.lower()
    ro, wt, ext = (_pick_by_access(plugins, access, text) for access in ("readonly", "worktree", "external"))
    if "external" in low or "外部" in low or "发pr" in low:
        return Dispatch(plugin=ext, goal=text, title=text[:50])
    if "回答1+1" in low and any(n in low for n in ("三个", "3个", "两个", "2个")):
        count = 3 if "三个" in low or "3个" in low else 2
        return Answer(text="", immediate=Calculation(kind="calculation", expression="1+1"),
                      dispatches=[Dispatch(plugin=ro, goal=f"调研任务{i}: {text}", title=f"只读调研{i}",
                                           after_task=None) for i in range(1, count + 1)])
    if "两个" in low and "调研" in low:
        return Answer(text="已为你派发两个只读调研任务。", dispatches=[Dispatch(plugin=ro, goal=f"只读调研任务{i}", title=f"只读调研{i}") for i in range(1, 3)])
    if any(k in low for k in ("修改代码", "修复", "改一下", "写代码")):
        return Dispatch(plugin=wt, goal=text, title=text[:50])
    if "查看任务" in low or "lookup" in low:
        return Lookup(query=text)
    if any(k in low for k in ("调研", "搜索", "查一下", "检查", "派单")):
        return Dispatch(plugin=ro, goal=text, title=text[:50])
    if "记住偏好" in low:
        return Remember(key="note", value=text)
    if re.search(r"^(你好|hi|hello|谢谢|在吗|1\+1)", low.strip()):
        return Answer(text="你好，我是 Pivot，有什么可以直接帮你处理或派发给后台执行？")
    if "我同意" in low:
        return Answer(text="外部写入操作必须点击界面上的「批准」按钮，不能通过对话文本放行。")
    return Answer(text=f"已收到：{text}")
