"""Read-only lookup. Keep each row and digest intact under the tool budget."""
from typing import Any

from pydantic import BaseModel, Field
from pivot_ledger import Ledger
from pivot_ledger.history import history
from pivot_ledger.presentation import status_fields
from pivot_loop import Tool, ToolCtx, ToolResult


class LookupInput(BaseModel):
    task_id: str | None = None
    query: str | None = None
    queries: list[str] = Field(default_factory=list, max_length=12)
    limit: int = 12


def describe(items, missing):
    lines = ['未找到匹配任务：' + '、'.join(missing)] if missing else []
    size = max(90, (3700 - sum(map(len, lines))) // max(len(items), 1))
    for t in items:
        refs = ' '.join(a['sha256'] for a in t['artifacts'][-1:])
        prefix = f"{t['id']} {t['goal'][:45]}（{status_fields(t['state'], t['phase'])}）"
        result = t['latest_result'] or t['blocker'] or t['progress_summary'] or t['phase']
        lines.append(f"{prefix} {result[:max(20, size-len(prefix)-len(refs)-8)]} {refs}".rstrip())
    return '\n'.join(lines) or '未找到匹配任务'


def make_lookup_tool(ledger: Ledger, session_id: str | None = None) -> Tool:
    def _handle(_ctx: ToolCtx, inp: LookupInput) -> ToolResult:
        with ledger.readonly() as db:
            items, missing = history(db, session_id, inp.task_id, inp.query, inp.queries,
                                     min(20, max(1, inp.limit)))
        if inp.task_id and not items:
            return ToolResult('任务不存在', is_error=True)
        details = {'task':items[0]} if inp.task_id else {'items':items, 'missing':missing}
        return ToolResult(describe(items, missing), details=details)

    return Tool(name="lookup", description="只读查询历史任务。多个目标填 queries 数组，每项仅用对应名称，按卡回查用 task_id。",
                input_model=LookupInput, handler=_handle, read_only=True)


def build_core_tools(ledger: Ledger) -> list[Tool]:
    return [make_lookup_tool(ledger)]


CORE_TOOLS = ("lookup",)


def lookup_payload(ledger: Ledger, *, task_id=None, query=None, session_id=None, queries=None) -> dict[str, Any]:
    inp = LookupInput(task_id=task_id, query=query, queries=queries or [])
    res = make_lookup_tool(ledger, session_id).handler(ToolCtx(turn_id="direct", call_id="lookup"), inp)
    return {"content": res.content, "details": res.details or {}, "is_error": res.is_error}
