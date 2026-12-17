"""No authority for receipts in a bare answer or a newly queued heading."""
import pytest

from pivot_app.decision import Answer, Calculation, TaskStatus
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan, publish_turn
from pivot_ledger import schema as S
from tests.test_dispatch_caption import CHECK, PLUGINS, Store

REQUEST = "请派一个只读任务，核对合成清单的数量。"
CLAIM = "已核实三月入库 18 件，报告已生成。"


def commit(store, decision):
    bus = EventBus()
    plan = make_plan("turn", "router", 1, decision, PLUGINS, ledger=store, message=store.message)
    pub = store.commit_turn(plan)
    publish_turn(bus, "s", "web", "turn", pub)
    cursor = bus.cursor
    publish_turn(bus, "s", "web", "turn", store.commit_turn(plan))
    assert bus.cursor == cursor
    frame, = [e.data["message"] for e in bus.after(0) if e.event == "message"
              and e.data["message"]["role"] == "assistant"]
    assistant, = [r for r in store.rows if isinstance(r, S.Message) and r.role == "assistant"]
    event, = [r for r in store.rows if isinstance(r, S.Event) and r.kind == "turn_recorded"]
    assert event.summary == assistant.text == frame["text"] == pub.messages[-1]["text"]
    assert [b["task_id"] for b in frame["blocks"]] == pub.task_ids
    return pub, bus


@pytest.mark.parametrize("request_text", [
    REQUEST, "请帮我新建一个后台任务：核对数量", "麻烦给我派单，核对数量。",
    "安排一个只读调研任务。", "Please create a task to check the list.",
    "请回答 1+1 等于几，并同时帮我派两个只读调研任务。",
])
def test_bare_answer_cannot_serve_as_a_dispatch_receipt(request_text):
    store = Store()
    store.message.text = request_text
    pub, bus = commit(store, Answer(text="已提交后台任务，" + CLAIM))
    assert not pub.tasks and not any(e.event == "task" for e in bus.after(0))
    reply = pub.messages[-1]["text"]
    assert "未创建任务" in reply and "已提交" not in reply and CLAIM not in reply


@pytest.mark.parametrize(("request_text", "answer"), [
    ("你好！", "你好，有什么可以帮忙的？"),
    ("35 个橘子减去 8 个，还剩几个？", "27个"),
    ("把“请派一个只读任务，核实数量”翻译成英文。", "Please assign a read-only task."),
    ("请把这句话翻译成英文：‘已提交后台任务。’", "A background task has been submitted."),
    ("请不要派任务，只引用证据。", "原文：“" + CLAIM + "”"),
    ("如何创建一个任务？", "点新建任务。"),
    ("创建任务按钮在哪里？", "在主页。"),
    ("上个任务的核实结果是什么？", CLAIM),
    ("请解释下面的示例：\n```\n请派一个任务，核实数量。\n```", "这是建单请求。"),
])
def test_ordinary_answers_and_quoted_requests_unchanged(request_text, answer):
    store = Store()
    store.message.text = request_text
    pub, _ = commit(store, Answer(text=answer))
    assert pub.messages[-1]["text"] == answer


def test_missing_handoff_keeps_only_verifiable_immediate_answer():
    store = Store()
    store.message.text = "请计算 1+1，并派一个任务核对库存。"
    pub, _ = commit(store, Answer(text=CLAIM, immediate=Calculation(kind="calculation", expression="1+1")))
    assert pub.messages[-1]["text"].startswith("1+1 = 2。")
    assert "未创建任务" in pub.messages[-1]["text"]


@pytest.mark.parametrize("session", ["s", "other"])
def test_prior_task_status_must_be_in_the_same_session(session):
    store = Store()
    tid = "tsk_01abcde2345678"
    store.add(S.Task(id=tid, session_id=session, state="done", latest_result=CLAIM))
    store.message.text = f"检查 {tid} 的状态。另派一个任务核对数量。"
    pub, _ = commit(store, Answer(text=CLAIM, immediate=TaskStatus(kind="task_status", task_id=tid)))
    text = pub.messages[-1]["text"]
    assert "未创建任务" in text and CLAIM not in text
    assert ("已完成" in text) is (session == "s")


@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("title", [CLAIM, "核实完成，全部一致", "Report generated. All items verified.", "已提交后台任务 9 个"])
def test_new_task_heading_and_receipt_cannot_announce_a_result(mixed, title):
    store = Store()
    store.message.text = REQUEST
    goal = "核对合成清单的数量。"
    dispatch = CHECK.model_copy(update={"title": title, "goal": goal})
    pub, bus = commit(store, Answer(text=CLAIM, dispatches=[dispatch]) if mixed else dispatch)
    task, = pub.tasks
    assert task["state"] == "queued" and task["latest_result"] is None
    assert "核对合成清单" in task["goal"]
    row, = [r for r in store.rows if isinstance(r, S.Task)]
    assert row.dispatch_spec["goal"] == goal
    assert row.dispatch_spec["title"] == row.goal
    assert title not in str(row.dispatch_spec)
    assert title not in str([e.data for e in bus.after(0)])
    assert title not in str([r.summary for r in store.rows if isinstance(r, S.Event)])


def test_empty_heading_cannot_fall_through_to_an_untrusted_goal():
    store = Store()
    store.message.text = REQUEST
    pub, _ = commit(store, CHECK.model_copy(update={"title": "", "goal": CLAIM}))
    assert CLAIM not in pub.tasks[0]["goal"]
    assert CLAIM not in pub.messages[-1]["text"]


@pytest.mark.parametrize("title", ["样本清点", "核对已完成的订单", "复查“报告已生成”的提示语"])
def test_ordinary_work_headings_remain_unchanged(title):
    store = Store()
    store.message.text = "请派一个任务，" + title + "。"
    pub, _ = commit(store, CHECK.model_copy(update={"title": title, "goal": title + "。"}))
    assert pub.tasks[0]["goal"] == title


def test_quote_in_user_instructions_is_not_evidence_of_a_completed_task():
    store = Store()
    store.message.text = REQUEST + f"不要说“{CLAIM}”。"
    pub, _ = commit(store, CHECK.model_copy(update={"title": CLAIM}))
    assert CLAIM not in pub.tasks[0]["goal"]
    assert CLAIM not in pub.messages[-1]["text"]
