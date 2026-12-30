"""No-tool consumers over the actual daily HTTP route and in-memory ledger rows."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from pivot_ai import StreamEvent as Frame
from pivot_app import compression, probe
from pivot_app.api import daily
from pivot_app.runner import TurnRunner
from pivot_app.sse import EventBus
from pivot_ledger import memory, schema as S
from tests.test_turn_priority import API, MODEL, REGISTRY, ROOT, SID, Store


OK = Frame("message_end", stop_reason="end_turn", usage={"output_tokens": 5})
ERROR = Frame("error", error="APITimeoutError: private-body")
VERDICT = '{"verdict":"on_track","reason":"已核对样本"}'
CASES = [
    ("end", [OK], None),
    ("scripted", [NS(kind="message_end")], None),
    ("stop", [Frame("message_end", stop_reason="stop")], None),
    ("sequence", [Frame("message_end", stop_reason="stop_sequence")], None),
    ("eof", [], "未收到完整"),
    ("max", [Frame("message_end", stop_reason="max_tokens")], "分段"),
    ("pause", [Frame("message_end", stop_reason="pause_turn")], "未收到完整"),
    ("tool-stop", [Frame("message_end", stop_reason="tool_use")], "未收到完整"),
    ("tool-frame", [Frame("tool_use"), OK], "未收到完整"),
    ("duplicate", [OK, OK], "未收到完整"),
    ("late-text", [OK, Frame("text_delta", text="迟到")], "未收到完整"),
    ("late-error", [OK, ERROR], "超时"),
    ("timeout", [ERROR], "超时"),
    ("auth", [Frame("error", error="AuthenticationError: private-body")], "鉴权"),
    ("errored-end", [Frame("message_end", error="private-body")], "重试"),
    ("thrown", [RuntimeError("private-body")], "重试"),
    ("empty", [OK], "未收到完整"),
]
cases = pytest.mark.parametrize("mode,tail,hint", CASES, ids=[c[0] for c in CASES])


def scripted(mode, tail, text):
    async def stream(_system, _messages, tools):
        assert tools == []
        yield Frame("thinking_delta", text="not-an-answer")
        yield Frame("thinking_duration", thinking_duration_ms=7)
        yield Frame("text_delta", text="  " if mode == "empty" else text)
        for frame in tail:
            if isinstance(frame, Exception):
                raise frame
            yield frame

    return stream


class DailyStore(Store):
    def scalars(self, stmt):
        column = getattr(stmt.whereclause, "left", None)
        if getattr(column, "key", None) == "session_id" and column.table is S.Message.__table__:
            return [r for r in self.of(S.Message) if r.session_id == stmt.whereclause.right.value]
        return super().scalars(stmt)


@cases
async def test_daily_provider_boundary_through_asgi_and_reload(mode, tail, hint):
    store, bus = DailyStore(), EventBus()
    cfg = NS(root_dir=ROOT, attachments_dir=None, router_model=MODEL, use_fake_router=False)
    runner = TurnRunner(store, REGISTRY, bus, cfg, stream_fn=scripted(mode, tail, "七件"), catalog=NS())
    runner.claim_next = lambda _sid: None
    app, router = FastAPI(), APIRouter(prefix=API)
    daily.register(router, store, runner, bus, cfg, lambda: SID, lambda f, *a, **kw: f(*a, **kw), None)
    app.include_router(router)
    path = API + "/daily/" + str(uuid4())
    body = {"client_message_id": str(uuid4()), "text": "三件加四件？"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local.invalid") as web:
        receipt = (await web.post(path, json=body)).json()
        pub = await asyncio.wait_for(runner._active[receipt["turn_id"]], 5)
        user, reply = (await web.get(path)).json()
        cursor = bus.cursor
        assert (await web.post(path, json=body)).json()["turn_id"] == receipt["turn_id"]
        assert bus.cursor == cursor and len(store.of(S.Message)) == 2
    assert not pub.tasks and not store.of(S.Job) and not store.of(S.Task)
    expected = "failed" if hint else "done"
    assert user["status"] == pub.status == expected
    events = bus.after(0)
    assert [e.data["status"] for e in events if e.data.get("phase") == "end"] == [expected]
    thread_events = [e for e in events if not (e.event == "runtime" and "daily_turn" in e.data)]
    assert all(e.session_id == user["session_id"] for e in thread_events)
    assert all(
        e.session_id == "user:primary" and e.data["daily_turn"]["thread_id"] == user["session_id"].rsplit(":", 1)[-1]
        for e in events if e.event == "runtime" and "daily_turn" in e.data
    )
    assert "private-body" not in str(events) + str(reply) and "not-an-answer" not in str(events)
    assert any(e.event == "daily_text" for e in events)
    if hint:
        assert hint in reply["text"] and "七件" not in reply["text"]
        assert not memory.memory(store, user["session_id"])
    else:
        assert reply["text"] == "七件" and memory.memory(store, user["session_id"])["rounds"] == 1
        if mode == "end":
            assert store.of(S.Event)[0].detail["usage"]["output_tokens"] == 5


@cases
async def test_partial_second_segment_does_not_advance_the_summary_cursor(mode, tail, hint):
    store = Store()
    original = {"sid": SID, "tid": None, "cursor": ["2025-01-01", "old"], "rolling_summary": "上次"}
    cursor = ["2025-01-02", "new"]
    store.add(S.Setting(namespace="memory", key=memory.key(SID, None), value=original.copy()))
    streams = iter([scripted("end", [OK], "中间摘要"), scripted(mode, tail, "新摘要")])

    def stream(*args):
        return next(streams)(*args)

    runner = NS(_ledger=store, _turn_stream=lambda _: (stream, None))
    await compression.compress(runner, original.copy(), cursor, [("user", "甲" * 6001)])
    assert not list(streams)
    saved = memory.memory(store, SID)
    if hint:
        assert saved == original
    else:
        assert saved["cursor"] == cursor and saved["rolling_summary"] == "新摘要"


@cases
async def test_probe_never_accepts_even_valid_json_from_a_partial_stream(mode, tail, hint):
    runner = NS(_turn_stream=lambda _: (scripted(mode, tail, VERDICT), None))
    if hint:
        with pytest.raises(ValueError):
            await probe.review(runner, "复核")
    else:
        assert await probe.review(runner, "复核") == ("on_track", "已核对样本")


@pytest.mark.parametrize("raw", [
    '前缀' + VERDICT, VERDICT + '尾部', VERDICT + VERDICT, '[]',
    '{"verdict":"on_track","reason":"  "}', '{"verdict":"on_track","reason":1}',
    '{"verdict":"other","reason":"已核对"}',
    '{"verdict":"need_human","verdict":"on_track","reason":"矛盾"}',
])
async def test_probe_requires_a_single_valid_verdict(raw):
    runner = NS(_turn_stream=lambda _: (scripted("end", [OK], raw), None))
    with pytest.raises(ValueError):
        await probe.review(runner, "复核")


@pytest.mark.parametrize(("signal", "fallback"), [
    ("watchdog:checkpoint", "on_track"), ("watchdog:drift", "need_human")
])
async def test_probe_failure_uses_existing_fallback_not_an_unconfirmed_verdict(signal, fallback):
    store = Store()
    store.add(S.Job(id="job", task_id="task", envelope={"goal": "核对"}))
    store.add(S.Task(id="task", goal="核对"))
    store.add(S.Event(id="event", summary=signal, detail={}))
    runner = NS(_turn_stream=lambda _: (scripted("eof", [], VERDICT.replace("on_track", "soft_drift")), None))
    with patch.object(probe, "apply", return_value=False) as apply:
        await probe.inspect_signal(store, runner, dict(job_id="job", event_id="event", fencing_token=7))
    apply.assert_called_once_with(store, "job", 7, fallback, "探针复核未完成，信号 " + signal)


async def test_probe_builds_labeled_untruncated_context_without_watchdog_trace():
    import json
    clue = "用户线索：" + "A" * 200 + " Tencent/QQVipBiz"
    store = Store()
    store.add(S.Job(id="job", task_id="task", envelope={"goal": clue, "access": "readonly"}))
    store.add(S.Task(id="task", goal="查翻转组件", access="readonly"))
    store.add(S.Event(id="event", summary="watchdog:scope",
                      detail={"points": ["查找 Users 下 *qq*", "watchdog:scope", "读取 card.ts"],
                              "risks": ["watchdog:scope", "scope:protected_path"]}))
    captured = {}

    async def fake_review(_runner, prompt):
        captured["data"] = json.loads(prompt)
        return "on_track", "正常定位项目"

    with patch.object(probe, "review", side_effect=fake_review), patch.object(probe, "apply", return_value=False):
        await probe.inspect_signal(store, NS(), dict(job_id="job", event_id="event", fencing_token=3))
    data = captured["data"]
    assert data["access"] == "readonly"
    assert "Tencent/QQVipBiz" in data["job_goal"]
    assert data["recent_steps"] == ["查找 Users 下 *qq*", "读取 card.ts"]
    assert data["scope_reason"] == "protected_path"
