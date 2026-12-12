"""pivot_tools: core read-only lookup tool (CORE_TOOLS <= 2)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from sqlalchemy import select
from pivot_ledger import Ledger, schema as S
from pivot_ledger.views import get_task, search_tasks
from pivot_loop import Tool, ToolCtx, ToolResult


class LookupInput(BaseModel):
    task_id: str | None = None
    query: str | None = None
    limit: int = 10


def make_lookup_tool(ledger: Ledger, session_id: str | None = None) -> Tool:
    def _handle(_ctx: ToolCtx, inp: LookupInput) -> ToolResult:
        with ledger.readonly() as db:
            rows = [db.get(S.Task,inp.task_id)] if inp.task_id else [db.get(S.Task,r.id) for r in
                search_tasks(db,inp.query or '',limit=min(20,max(1,inp.limit)),session_id=session_id)]
            items = []
            for t in rows:
                if t is None or (session_id is not None and t.session_id!=session_id):
                    continue
                active = db.scalars(select(S.Job).where(S.Job.task_id==t.id,S.Job.state.in_(('pending','leased','blocked'))).limit(8))
                items.append({'id':t.id,'goal':t.goal,'state':t.state,'phase':t.phase,'blocker':t.blocker,
                    'progress_summary':t.progress_summary,'latest_result':(t.latest_result or '')[:200],
                    'plan':t.working_state.get('plan',[])[:6], 'workers':[(j.id,j.worker_id,j.state) for j in active],
                    'artifacts':[{k:a.get(k) for k in ('title','sha256','size')} for a in t.artifacts[-3:]]})
            from pivot_ledger.types import canonical_json
            if not items:
                return ToolResult('任务不存在' if inp.task_id else '未找到匹配任务',is_error=bool(inp.task_id))
            return ToolResult(canonical_json(items)[:3800],details={'task':items[0]} if inp.task_id else {'items':items})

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
