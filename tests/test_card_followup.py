"""Scope, retry and revision boundaries; synthetic SQL rows and coordinator stream."""
from copy import deepcopy
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from pivot_ai import StreamEvent
from pivot_app.runner import TurnRunner
from pivot_ledger import schema as S
from pivot_ledger.presentation import NO_SOURCE, accepted_source, reply, request_mode
from pivot_ledger.requirements import manifest
from pivot_ledger.turn_commit import TurnCommit, _unchanged_delivery
from pivot_ledger.types import utcnow
from tests.test_card_presentation import MIXED, R04_ID, R04_SOURCE, snapshot
from tests.test_turn_priority import API, REGISTRY, SID, Rows, task, user_api


def finished(store):
    card = task(R04_ID, state="done")
    card.model_policy, card.working_state, card.artifacts = {}, {}, []
    card.dispatch_spec = {"goal":card.goal, "requirements":manifest("", card.goal)}
    card.handled_version, card.wake_round, card.phase, card.latest_result = 0, 0, "done", R04_SOURCE
    job = S.Job(id="job_final", step_id="report", task_id=card.id, iteration=1, state="done",
                brief_result=R04_SOURCE, artifact_refs=[], envelope={"revision":1})
    store.add(card)
    store.add(job)

    # The row adapter returns all jobs by default. Honor the reducer's active-only filter.
    scalars = store.scalars
    def selected(stmt):
        rows = scalars(stmt)
        entity, params = stmt.column_descriptions[0]["entity"], stmt.compile().params
        if entity is S.Job and ".state IN" in str(stmt):
            states = next(x for x in params.values() if isinstance(x, list))
            return Rows(r for r in rows if r.state in states)
        if entity is S.Message and ".id IN" in str(stmt):
            ids = next(x for x in params.values() if isinstance(x, list))
            return Rows(m for m in store.of(S.Message) if m.id in ids and m.status == "pending")
        return rows
    store.scalars = selected
    store.scalar = lambda stmt: selected(stmt).first()
    return card, job


@pytest.mark.parametrize("evidence", ["single", "multiple", "unavailable_report", "long_receipt"])
@pytest.mark.parametrize("failure_kind", ["timeout", "ledger"])
async def test_uncommitted_followup_exhausts_retries_without_retracting_delivery(evidence, failure_kind):
    store, bus, client = user_api()
    card, job = finished(store)
    if evidence == "multiple":
        store.add(S.Job(id="job_final_b", task_id=card.id, iteration=1, step_id="second", state="done",
                        brief_result="核对乙批记录，流水一致。", artifact_refs=[], envelope={"revision":1}))
    elif evidence == "unavailable_report":
        store.info = {}
        job.artifact_refs = [{"kind":"report", "sha256":"0"*64}]
    elif evidence == "long_receipt":
        job.brief_result = R04_SOURCE * 12
    assert bool(accepted_source(store, card)) == (evidence == "single")
    display_input = SimpleNamespace(session_id=card.session_id)
    if evidence != "single":
        assert reply(store, card, display_input, "three") == NO_SOURCE
    before = deepcopy(snapshot(store, card.id))
    calls = []

    async def stream(system, messages, *_):
        assert system.startswith("你是单卡协调代理")
        calls.append(messages)
        if len(calls) <= 3:
            if failure_kind == "timeout":
                raise TimeoutError("private detail")
            yield StreamEvent(kind="text_delta", text='{"action":"lookup","reply":"private detail","commitments":[{"id":"c1","text":"x","done":false}]}')
            yield StreamEvent(kind="message_end", stop_reason="end_turn")
            return
        yield StreamEvent(kind="text_delta", text='{"action":"run","reply":"重新核对甲批。",'
                          '"jobs":[{"goal":"核对退回记录","step_id":"return"}]}')
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    runner = TurnRunner(store, REGISTRY, bus, SimpleNamespace(), stream_fn=stream, catalog=SimpleNamespace())
    runner.claim_next = lambda _: None
    request = {"client_message_id":"follow", "task_ref":card.id, "text":MIXED}
    async with client:
        receipt = (await client.post(API+"/messages", json=request)).json()
        turn = receipt["turn_id"]
        for i in range(3):
            if i:
                owner = store.get(S.Setting, ("turn_owner", turn))
                owner.value["lease_until"] = (utcnow() - timedelta(seconds=1)).isoformat()
            result = await runner.process(turn)
            assert snapshot(store, card.id) == before
            assert not result.tasks and not result.gates
            assert result.status == ("pending" if i < 2 else "failed")
        assert len(calls) == 3
        assert result.messages[0]["status"] == "failed"
        assert "未生效" in result.messages[-1]["text"] and "请重新发送" in result.messages[-1]["text"]
        events = [e for e in store.of(S.Event) if e.kind == "coordination_failed"]
        assert [e.detail["retry"] for e in events] == [True, True, False]
        assert [e.detail["failure_kind"] for e in events] == [failure_kind] * 3
        assert "private detail" not in str(result.messages)
        assert (await client.post(API+"/messages", json=request)).json()["duplicate"]
        assert await runner.process(turn) is None

        # A fresh, successful instruction still advances the real revision and schedules work.
        request["client_message_id"] = "retry"
        again = (await client.post(API+"/messages", json=request)).json()
        applied = await runner.process(again["turn_id"])
        assert applied.status == "done" and card.state == "working"
        assert card.dispatch_spec["requirements"]["revision"] == 2
        assert store.of(S.Job)[-1].envelope["revision"] == 2 and job.envelope["revision"] == 1


@pytest.mark.parametrize("exception", [
    "batch", "attachment", "pending", "leased", "blocked", "gate", "other", "stale", "review_pending",
    "intent_pending", "commitment", "effect", "decision", "wake", "worktree", "missing_result",
    "not_failed", "wrong_card", "routed_tool", "bad_follower",
])
def test_terminal_protection_never_shortcuts_pending_or_unverified_work(exception):
    from tests.test_turn_priority import Store
    store = Store()
    card, _ = finished(store)
    message = store.accept_message(SID, "failed", MIXED, channel="web", task_ref=card.id)
    plan = TurnCommit(message.turn_id, "owner", 1, "", failed=True)
    assert _unchanged_delivery(store, card, message, plan)
    if exception in ("pending", "leased", "blocked"):
        store.add(S.Job(id="active", task_id=card.id, state=exception, step_id="other"))
    elif exception == "gate":
        store.add(S.Gate(id="gate", task_id=card.id, state="open"))
    elif exception == "not_failed":
        plan.failed = False
    elif exception == "wrong_card":
        card.id = "tsk_other"
    elif exception == "missing_result":
        card.latest_result = None
    elif exception == "routed_tool":
        plan.tool_calls = [{"kind":"other"}]
    elif exception == "bad_follower":
        plan.batch = ["follower"]
        follower = message.model_copy(update={"id":"follower", "role":"wake"})
        assert not _unchanged_delivery(store, card, message, plan, (follower,))
        return
    elif exception == "other":
        card.session_id = "other"
    elif exception == "batch":
        plan.batch = ["follower"]
    elif exception == "attachment":
        message.blocks.append({"kind":"attachments", "items":[]})
    elif exception in ("review_pending", "intent_pending"):
        card.dispatch_spec[exception] = True
    elif exception == "stale":
        card.wake_version += 1
    elif exception == "commitment":
        card.working_state["commitments"] = [{"id":"a", "done":False}]
    elif exception == "decision":
        plan.card = {"action":"run"}
    elif exception == "effect":
        plan.effects = [object()]
    elif exception == "wake":
        message = message.model_copy(update={"role":"wake"})
    else:
        card.access = "worktree"
    assert not _unchanged_delivery(store, card, message, plan)


async def test_reassembled_batch_only_marks_messages_in_the_failed_attempt():
    store, bus, client = user_api()
    card, _ = finished(store)
    before = deepcopy(snapshot(store, card.id))
    requests = ["继续查甲批原始单据。", "只查签收记录。", "再和回执比对。", "另查乙批入库记录。"]
    calls = []
    receipts = []

    async def send(i):
        res = await client.post(API+"/messages", json={
            "client_message_id":f"batch{i}", "task_ref":card.id, "text":requests[i]})
        assert res.status_code == 200
        return res.json()

    async def stream(_system, messages, *_):
        calls.append(json.loads(messages[0]["content"])["user"])
        if len(calls) == 1:
            receipts.append(await send(2))  # Enters the retried batch, not the first model call.
        if len(calls) == 3:
            receipts.append(await send(3))  # Arrived after the last attempt was claimed.
        yield StreamEvent(kind="error", error="InvalidModel")

    runner = TurnRunner(store, REGISTRY, bus, SimpleNamespace(), stream_fn=stream, catalog=SimpleNamespace())
    runner.claim_next = lambda _: None
    async with client:
        receipts.extend([await send(0), await send(1)])
        turn = receipts[0]["turn_id"]
        for i in range(3):
            if i:
                owner = store.get(S.Setting, ("turn_owner", turn))
                owner.value["lease_until"] = (utcnow() - timedelta(seconds=1)).isoformat()
            pub = await runner.process(turn)
            assert snapshot(store, card.id) == before
            assert not pub.gates and not pub.tasks
            expected = ["pending"] * len(receipts) if i < 2 else ["failed"] * 3 + ["pending"]
            assert [store.get(S.Message, r["message_id"]).status for r in receipts] == expected
        assert calls == ["\n".join(requests[:2]), "\n".join(requests[:3]), "\n".join(requests[:3])]
        assert [m["text"] for m in pub.messages if m["role"] == "user"] == requests[:3]
        assert "本批 3 条追问处理失败" in pub.messages[-1]["text"] and "未生效" in pub.messages[-1]["text"]
        assert all(store.get(S.Message, r["message_id"]).consumed_by_turn_id == turn for r in receipts[:3])
        pending = store.get(S.Message, receipts[-1]["message_id"])
        assert pending.consumed_by_turn_id is None and pending.text == requests[-1]


@pytest.mark.parametrize("state,phase", [("failed","failed"), ("waiting","clarify"), ("done","done")])
async def test_fields_are_current_not_the_blocker_or_an_old_summary(state, phase):
    store, bus, client = user_api()
    card, _ = finished(store)
    card.state, card.phase, card.blocker = state, phase, "上轮协调失败，请确认后再试。"
    before = deepcopy(snapshot(store, card.id))
    text = f"不要新建任务。只回答：任务卡 {card.id} 的 state 和 phase 各是什么。"
    async with client:
        receipt = (await client.post(API+"/messages", json={
            "client_message_id":"state", "task_ref":card.id, "text":text})).json()
        runner = TurnRunner(store, REGISTRY, bus, SimpleNamespace(), stream_fn=None, catalog=SimpleNamespace())
        runner.claim_next = lambda _: None
        pub = await runner.process(receipt["turn_id"])
        assert pub.messages[-1]["text"] == f"state={state}，phase={phase}"
        assert snapshot(store, card.id) == before
        for mixed in (text + "另外重新派单。", text.replace(card.id, "tsk_other")):
            assert not request_mode(SimpleNamespace(role="user", task_id=card.id, blocks=[], text=mixed))
