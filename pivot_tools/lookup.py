"""pivot_tools: core read-only lookup tool (CORE_TOOLS <= 2)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from pivot_ledger import Ledger
from pivot_ledger.views import get_task, search_tasks
from pivot_loop import Tool, ToolCtx, ToolResult


class LookupInput(BaseModel):
    task_id: str | None = None
    query: str | None = None
    limit: int = 10


def make_lookup_tool(ledger: Ledger, session_id: str | None = None) -> Tool:
    def _handle(_ctx: ToolCtx, inp: LookupInput) -> ToolResult:
        with ledger.readonly() as db:
            if inp.task_id:
                data = get_task(db, inp.task_id, session_id)
                if data is None:
                    return ToolResult(content=f"任务不存在: {inp.task_id}", is_error=True)
                t = data["task"]
                evs = data["events"][-5:]
                lines = [f"[{t['id']}]({t['state']}/{t['plugin']}) {t['goal']} | 结果:{t.get('latest_result') or '-'}"]
                lines.extend(f"- {e['occurred_at']} {e['kind']}: {e['summary']}" for e in evs)
                return ToolResult(content="\n".join(lines), details={"task": t, "events": evs})
            q = (inp.query or "").strip()
            rows = search_tasks(db, q, limit=min(20, max(1, inp.limit)), session_id=session_id) if q else []
            if not rows:
                return ToolResult(content="未找到匹配任务", details={"items": []})
            lines = [f"[{r.id}]({r.state}/{r.plugin}) {r.goal} | {r.latest_result or r.blocker or ''}" for r in rows]
            return ToolResult(content="\n".join(lines), details={"items": [r.model_dump(mode="json") for r in rows]})

    return Tool(
        name="lookup",
        description="只读查询任务状态与近期事件，不修改账本。",
        input_model=LookupInput,
        handler=_handle,
        read_only=True,
    )


def build_core_tools(ledger: Ledger) -> list[Tool]:
    return [make_lookup_tool(ledger)]


CORE_TOOLS = ("lookup",)


def lookup_payload(ledger: Ledger, *, task_id: str | None = None, query: str | None = None, session_id: str | None = None) -> dict[str, Any]:
    res = make_lookup_tool(ledger, session_id).handler(ToolCtx(turn_id="direct", call_id="lookup"), LookupInput(task_id=task_id, query=query))
    return {"content": res.content, "details": res.details or {}, "is_error": res.is_error}
