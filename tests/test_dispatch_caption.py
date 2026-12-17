"""Router acknowledgements must not announce a worker result before one exists.

The adapter supplies rows only. Turn planning, task creation, commit, and SSE
publication all use the production code with no database engine or worker.
"""
import json
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from pivot_app.decision import Answer, Dispatch, parse_decision, safe_parse_decision
from pivot_app.plugin import PluginRegistry
from pivot_app.runner import TurnRunner, make_scripted_stream_fn
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan, publish_turn
from pivot_ledger import schema as S
from pivot_ledger.turn_commit import commit_turn
from pivot_ledger.types import utcnow

PLUGINS = PluginRegistry([Path(__file__).resolve().parents[1] / "plugins"])
CHECK = Dispatch(plugin="research", title="入库核实", goal="核实三月入库清单。")
FALSE_RESULT = "已核实三月入库 18 件，全部一致，报告已生成。"


class Rows(list):
    def first(self):
        return self[0] if self else None

    def all(self):
        return self


class Store:
    def __init__(self, *, reject=False):
        self.reject = reject
        self.message = S.Message(id="input", role="user", session_id="s", channel="web",
                                 turn_id="turn", client_message_id="input", text=CHECK.goal,
                                 status="processing", blocks=[], created_at=utcnow())
        self.rows = []

    def scalars(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        if entity is S.Message and "FOR UPDATE" in str(statement):
            return Rows([self.message])
        return Rows()

    def scalar(self, statement):
        params = set(statement.compile().params.values())
        assert self.message.session_id in params
        return next((r.state for r in self.rows if isinstance(r, S.Task)
                     and {r.session_id, r.id} == params), None)

    def get(self, entity, key, **kwargs):
        if entity is S.Setting and key == ("turn_owner", "turn"):
            return S.Setting(value={"owner": "router", "attempt": 1,
                                    "lease_until": (utcnow() + timedelta(minutes=1)).isoformat()})
        if self.reject and entity is S.Setting and key == ("runtime", "policy"):
            return S.Setting(value={"allowed_access": []})
        if entity is S.Task:
            return next(t for t in self.rows if isinstance(t, S.Task) and t.id == key)

    def add(self, row):
        if isinstance(row, S.Task):
            row.wake_version = 0  # Database default on insert.
        self.rows.append(row)

    def flush(self):
        pass

    def commit_turn(self, plan):
        return commit_turn(self, plan)

    def readonly(self):
        return nullcontext(self)


@pytest.mark.parametrize("caption", [FALSE_RESULT, "Report delivered. All 18 verified.", "已安排后台核实。"])
def test_dispatch_acknowledges_only_the_committed_handoff(caption):
    store, bus = Store(), EventBus()
    plan = make_plan("turn", "router", 1, Answer(text=caption, dispatches=[CHECK]), PLUGINS)
    publication = store.commit_turn(plan)
    publish_turn(bus, "s", "web", "turn", publication)
    task, = publication.tasks
    assert task["state"] == "queued" and task["latest_result"] is None
    assistant, = [r for r in store.rows if isinstance(r, S.Message) and r.role == "assistant"]
    recorded, = [r for r in store.rows if isinstance(r, S.Event) and r.kind == "turn_recorded"]
    frame, = [f.data["message"] for f in bus.after(0) if f.event == "message" and f.data["message"]["role"] == "assistant"]
    assert frame["blocks"] == [{"kind": "task_ref", "task_id": task["id"]}]
    assert frame["text"] == assistant.text == recorded.summary
    assert caption not in assistant.text and "已提交" in assistant.text and "结果尚未返回" in assistant.text
    cursor = bus.cursor
    publish_turn(bus, "s", "web", "turn", store.commit_turn(plan))
    assert bus.cursor == cursor and sum(isinstance(r, S.Task) for r in store.rows) == 1


def test_dependent_external_step_needs_approval_and_is_not_already_sent():
    send = Dispatch(plugin="external-publish", title="发布报告", goal="发布报告。", after_task="@1")
    plan = make_plan("turn", "router", 1, Answer(text="已发布。", dispatches=[CHECK, send]), PLUGINS)
    publication = Store().commit_turn(plan)
    primary, dependent = publication.tasks
    assert dependent["after_task_id"] == primary["id"] and dependent["phase"] == "dependency"
    text = publication.messages[-1]["text"]
    assert "批准" in text and "已发布" not in text and "结果尚未返回" in text
    assert [b["task_id"] for b in publication.messages[-1]["blocks"]] == publication.task_ids


def test_direct_answer_is_not_a_handoff_even_when_it_contains_result_language():
    text = "“报告已生成。”的英文是 “The report has been generated.”"
    plan = make_plan("turn", "router", 1, Answer(text=text), PLUGINS)
    publication = Store().commit_turn(plan)
    assert not publication.tasks and publication.messages[-1]["text"] == text


async def test_policy_rejection_cannot_publish_a_success_receipt():
    store, bus = Store(reject=True), EventBus()
    runner = TurnRunner(store, PLUGINS, bus, SimpleNamespace(), catalog=SimpleNamespace())
    plan = make_plan("turn", "router", 1, Answer(text=FALSE_RESULT, dispatches=[CHECK]), PLUGINS)
    publication = await runner._commit_decision(plan, SimpleNamespace(message=store.message, batch=[], version=0))
    publish_turn(bus, "s", "web", "turn", publication)
    assert publication.status == "failed" and not publication.task_ids
    assert not any(e.event == "task" for e in bus.after(0))
    reply = publication.messages[-1]["text"]
    assert FALSE_RESULT not in reply and "已提交" not in reply


async def test_documented_inline_comparison_answers_without_a_handoff():
    from pivot_ai import StreamEvent
    from pivot_app.prompt import build_router_prompt
    from pivot_ledger import Projection

    store, bus = Store(), EventBus()
    store.message.text = "材料 A：到账记录写周二。材料 B：收款人说周四到账。只根据这两段话，哪里不一致？"
    system, user_prompt = build_router_prompt(
        agent_dir=Path(__file__).resolve().parents[1] / "agent",
        catalog_lines=PLUGINS.catalog_lines(), preferences={},
        projection=Projection(session_id="s", text="", active_count=0, done_count=0, message_count=1),
        current_text=store.message.text,
    )
    assert "无需读取附件或外部核实** → `answer`，不派单" in system
    example = system.split("### 已贴正文的对照示例", 1)[1].split("```json\n", 1)[1].split("\n", 1)[0]

    async def documented(actual_system, messages, _tools):
        assert actual_system == system and store.message.text in messages[0]["content"][-1]["text"]
        yield StreamEvent(kind="text_delta", text=example)
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    runner = TurnRunner(store, PLUGINS, bus, SimpleNamespace(use_fake_router=False), catalog=SimpleNamespace())
    decision, _, _ = await runner._model_decision(system, user_prompt, "turn", documented)
    plan = make_plan("turn", "router", 1, decision, PLUGINS, ledger=store, message=store.message)
    publication = store.commit_turn(plan)
    publish_turn(bus, "s", "web", "turn", publication)
    reply = publication.messages[-1]["text"]
    assert reply == json.loads(example)["text"] and "周二" in reply and "周四" in reply and "不能确认" in reply
    assert not publication.tasks and not publication.task_ids and not publication.gates
    assert not any(f.event == "task" for f in bus.after(0))


def mixed(immediate):
    return json.dumps({"kind": "answer", "text": "本轮" + FALSE_RESULT, "immediate": immediate,
                       "dispatches": [CHECK.model_dump(), CHECK.model_copy(update={"title": "调研 B"}).model_dump()]})


def published(store, decision):
    plan = make_plan("turn", "router", 1, decision, PLUGINS, ledger=store, message=store.message)
    publication = store.commit_turn(plan)
    bus = EventBus()
    publish_turn(bus, "s", "web", "turn", publication)
    frame, = [f.data["message"] for f in bus.after(0) if f.event == "message" and f.data["message"]["role"] == "assistant"]
    assert frame["text"] == publication.messages[-1]["text"]
    assert [b["task_id"] for b in frame["blocks"]] == publication.task_ids
    assert all(t["state"] == "queued" and t["latest_result"] is None for t in publication.tasks)
    assert "结果尚未返回" in frame["text"] and FALSE_RESULT not in frame["text"]
    return frame


async def test_documented_mixed_answer_and_scripted_acceptance_reach_the_queue():
    from pivot_ai import StreamEvent

    system = (Path(__file__).resolve().parents[1] / "agent" / "SYSTEM.md").read_text()
    raw = system.split("```json\n", 1)[1].split("\n", 1)[0]

    async def documented(*_args):
        yield StreamEvent(kind="text_delta", text=raw)
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    scripted = make_scripted_stream_fn(PLUGINS)
    for count, stream in [(2, documented), (2, scripted), (3, scripted)]:
        store = Store()
        store.message.text = f"请回答1+1等于几，并同时帮我派{count}个只读调研任务"
        runner = TurnRunner(store, PLUGINS, EventBus(), SimpleNamespace(use_fake_router=True), catalog=SimpleNamespace())
        decision, _, _ = await runner._model_decision(system, store.message.text, "turn", stream)
        frame = published(store, decision)
        assert len(frame["blocks"]) == count
        assert frame["text"].startswith("1+1 = 2。\n\n已提交")


@pytest.mark.parametrize(("prompt", "expression", "expected"), [
    ("What is 47 / 3? Also check inventory.", "47 / 3", "47 / 3 = 47/3。"),
    ("请回答7×9，另派两项调研。", "7×9", "7×9 = 63。"),
    ("请计算110+100，并核实库存。", "10+10", ""),
    ("请计算1e10+10，并核实库存。", "10+10", ""),
    ("请计算1 + 1 + 7，并核实库存。", "1 + 1", ""),
    ("请计算1+1+7，并核实库存。", "1+1", ""),
    ("请计算11 / 0，并核实库存。", "11 / 0", ""),
    ("核实库存。", "1+1", ""),
    ("核实库存。", "本轮" + FALSE_RESULT, ""),
    ("Please verify.", "Report delivered. All 18 verified.", ""),
])
def test_immediate_answers_are_derived_from_the_request_not_the_model(prompt, expression, expected):
    store = Store()
    store.message.text = prompt
    reply = published(store, parse_decision(mixed({"kind": "calculation", "expression": expression})))["text"]
    assert reply.split("已提交")[0].strip() == expected


@pytest.mark.parametrize(("session", "mention", "visible"), [("s", True, True), ("other", True, False), ("s", False, False)])
def test_existing_task_status_is_separate_and_session_scoped(session, mention, visible):
    store = Store()
    tid = "tsk_01abcde2345678"
    store.add(S.Task(id=tid, session_id=session, state="done", latest_result=FALSE_RESULT))
    store.message.text = (f"检查 {tid} 的状态。" if mention else "") + "另派两项核实。"
    reply = published(store, parse_decision(mixed({"kind": "task_status", "task_id": tid})))["text"]
    assert (tid in reply) is visible and ("已完成" in reply) is visible


@pytest.mark.parametrize("invalid", [
    {"kind": "answer", "text": FALSE_RESULT},
    {"kind": "calculation", "expression": "1+1", "result": FALSE_RESULT},
    {"kind": "calculation", "expression": "1" * 1000},
    {"kind": "task_status", "task_id": "tsk_old\n" + FALSE_RESULT},
])
def test_invalid_immediate_cannot_promote_a_nested_answer_or_first_dispatch(invalid):
    raw = mixed(invalid)
    for output in (raw, raw[:-1]):
        decision, error = safe_parse_decision(output)
        assert decision is None and error
