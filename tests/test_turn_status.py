"""Ephemeral turn_status SSE fanout and human-readable activity formatting."""
import asyncio
from types import SimpleNamespace

from pivot_app.live_status import TurnStatusEmitter, describe_tool
from pivot_app.sse import EventBus
from pivot_loop import ToolResult


def test_describe_tool_humanizes_lookup_and_artifact_slice():
    assert describe_tool("lookup", {"query": "qqvipbiz"}) == ("search", "正在搜索历史任务「qqvipbiz」")
    assert describe_tool("lookup", {"query": "qqvipbiz"}, done=True) == ("search", "已搜索历史任务「qqvipbiz」")
    assert describe_tool("lookup", {"task_id": "tsk_123"}, done=True) == ("search", "已查询任务 tsk_123")
    assert describe_tool("lookup", {"queries": ["a", "b"]}) == ("search", "正在搜索历史任务「a、b」")
    assert describe_tool("read_artifact_slice", {"offset": 0, "length": 4096}) == ("read", "正在读取报告片段（0–4 KB）")
    assert describe_tool("read_artifact_slice", {"offset": 4096, "length": 4096}, done=True) == ("read", "已读取报告片段（4–8 KB）")
    assert describe_tool("read_artifact_slice", {"offset": 0, "length": 2048}, failed=True) == ("read", "读取报告片段（0–2 KB）失败")


def test_turn_status_is_ephemeral_and_scoped_by_session():
    async def run():
        bus = EventBus()
        owner = bus.subscribe(after_cursor=0, channel="web", session_id="user:primary", work_activity=False)
        other = bus.subscribe(after_cursor=0, channel="web", session_id="user:other", work_activity=False)
        owner_task = asyncio.create_task(anext(owner))
        other_task = asyncio.create_task(anext(other))
        await asyncio.sleep(0.01)
        emitter = TurnStatusEmitter(bus, "user:primary", "web", "trn_abc123", task_id="tsk_1")
        emitter.publish("connecting", "正在核对任务回执与产物…", force=True)
        emitter.tool_start(SimpleNamespace(tool_call_id="c1", tool_name="read_artifact_slice", tool_input={"offset": 0, "length": 4096}))
        emitter.tool_end(SimpleNamespace(tool_call_id="c1", tool_name="read_artifact_slice", result=ToolResult("ok", is_error=False)))
        frame = await asyncio.wait_for(owner_task, timeout=1.0)
        assert frame.startswith("event: turn_status\n")
        assert "\nid:" not in frame
        assert "正在核对任务回执与产物…" in frame
        assert bus.cursor == 0
        assert bus.after(0) == []
        assert not other_task.done()
        other_task.cancel()
        try:
            await other_task
        except asyncio.CancelledError:
            pass
        await owner.aclose()
        await other.aclose()

    asyncio.run(run())
