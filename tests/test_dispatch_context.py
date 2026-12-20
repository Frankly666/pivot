"""Owner-Web routing contract with scripted model decisions, not a live intent evaluation."""
import json

import pytest

from pivot_ai import StreamEvent
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_ledger import schema as S
from tests.test_turn_priority import API, MODEL, REGISTRY, ROOT, SID, task, user_api

OLD = "tsk_01abcde2345678"
FIELDS = f"不要新建任务。只回答：任务卡 {OLD} 的 state 和 phase 各是什么。"
FACTS = "甲批已经签收。乙批等待复核。丙批尚未发出。"
REQUEST = "请派一个只读任务，只回复这三句，不要标题、列表、引号、代码或链接：" + FACTS
DISPATCH = dict(kind="dispatch", plugin="research", title="核对三批进度", goal=REQUEST)


@pytest.mark.parametrize("text, decision", [
    (REQUEST, DISPATCH),
    (f"给原任务 {OLD} 继续补查乙批。", dict(DISPATCH, goal="继续补查乙批", continue_task=OLD)),
    (f"任务 {OLD} 进度如何？", dict(kind="lookup", task_id=OLD)),
    (FIELDS, dict(kind="lookup", task_id=OLD)),
    ("刚才那个也弄一下。", dict(kind="clarify", question="要调整什么？")),
])
async def test_web_instructions_and_effects_with_matching_waiting_card(text, decision, monkeypatch):
    store, bus, client = user_api()
    old = task(OLD, state="waiting")
    old.goal, old.phase, old.latest_result = REQUEST, "clarify", FACTS
    old.dispatch_spec, old.working_state, old.artifacts = {"goal": REQUEST}, {}, []
    store.add(old)
    # One active card, no finished cards or earlier global replies in this row adapter.
    store.ordered = lambda rows, query: type(rows)() if "NOT IN" in query else rows
    store.scalar = lambda stmt: old if set(stmt.compile().params.values()) == {SID, OLD} else None
    monkeypatch.setattr("pivot_ledger.history.conversation_matches", lambda *_: [])

    async def scripted(system, messages, _tools):
        assert "独立派单不填 `continue_task`" in system
        assert "不能仅凭相似或状态转交" in system
        context, current = messages[0]["content"][-1]["text"].split("## 当前用户消息\n")
        assert f"[{OLD}](waiting/research/" in context and REQUEST in context
        assert current == text and "## 本回合明确引用任务" not in context
        yield StreamEvent(kind="text_delta", text=json.dumps(decision))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    settings = AppSettings(ROOT, "", "", "", "", MODEL, False)
    runner = TurnRunner(store, REGISTRY, bus, settings, stream_fn=scripted)
    runner.claim_next = lambda _sid: None  # Inspect the handoff before any scoped turn.
    body = {"client_message_id": "quick", "text": text, "channel": "web", "task_ref": None}
    async with client:
        first = (await client.post(API + "/messages", json=body)).json()
        publication = await runner.process(first["turn_id"])
        replay = (await client.post(API + "/messages", json=body)).json()
    assert replay["duplicate"] and replay["message_id"] == first["message_id"]
    assert publication.status == "done"
    assert (old.state, old.phase, old.latest_result) == ("waiting", "clarify", FACTS)
    forwarded = [m.task_id for m in store.of(S.Message) if m.client_message_id == "forward:" + first["turn_id"]]
    assert forwarded == ([OLD] if "continue_task" in decision else [])
    reply = publication.messages[-1]["text"]
    if decision == DISPATCH:
        new_id, = publication.task_ids
        assert new_id != OLD and len(store.of(S.Task)) == 2
        assert store.get(S.Task, new_id).dispatch_spec["goal"] == REQUEST
        assert "已提交" in reply and OLD not in reply
    else:
        assert len(store.of(S.Task)) == 1
        if decision["kind"] == "lookup":
            assert "state=waiting" in reply and "phase=clarify" in reply
            if text == FIELDS:
                assert reply == "state=waiting，phase=clarify"
            else:
                assert OLD in reply
        if decision["kind"] == "clarify":
            assert reply == decision["question"] and publication.gates[0]["task_id"] is None


def test_projection_keeps_240_chars_of_latest_result_and_follow_up_rule():
    from pivot_ledger.views import _format_task_line
    from types import SimpleNamespace
    long_result = "已完成只读排查。" + "a" * 100 + "CollectCardFlipContainer.kt" + "b" * 200
    row = SimpleNamespace(
        id=OLD, state="done", plugin="research", priority=2,
        goal="查翻卡组件", latest_result=long_result, blocker=None, next_action=None,
    )
    line = _format_task_line(row)
    assert "CollectCardFlipContainer.kt" in line
    assert len(line.split("结果:", 1)[1]) == 240
    from pivot_app.routing import RULES
    assert "done 任务" in RULES and "另开孤立新卡" in RULES
