"""Real stream parser and turn runner over synthetic frames. No engine or sockets."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from pivot_ai import StreamEvent, make_anthropic_stream_fn
from pivot_app import runner as rr
from pivot_app.sse import EventBus
from pivot_ledger.turn_commit import TurnPublication
from pivot_loop import Tool, run_turn


DISPATCH = '{"kind":"dispatch","plugin":"research","title":"核对","goal":"核对三月入库的样品。"}'


async def collect(frames):
    async def stream(*_):
        for frame in frames:
            yield frame

    return [event async for event in run_turn("test", [], [], stream)]


@pytest.mark.parametrize("reason", ["", "end_turn", "stop_sequence", "stop"])
async def test_explicit_completion_keeps_gateway_and_scripted_conventions(reason):
    result = await collect(
        [
            {"kind": "text_delta", "text": DISPATCH},
            {"kind": "message_end", "stop_reason": reason, "usage": {"output_tokens": 9}},
        ]
    )
    assert result[-1].kind == "turn_end" and result[-1].text == DISPATCH
    assert result[-1].usage["output_tokens"] == 9


@pytest.mark.parametrize(
    "tail",
    [
        [],
        [{"kind": "message_end", "stop_reason": "max_tokens"}],
        [{"kind": "message_end", "stop_reason": "pause_turn"}],
        [{"kind": "message_end", "stop_reason": "tool_use"}],
        [{"kind": "message_end"}, {"kind": "text_delta", "text": "late"}],
        [{"kind": "message_end"}, {"kind": "message_end"}],
        [{"kind": "error", "error": "APIConnectionError"}],
    ],
)
async def test_json_is_not_itself_a_completion(tail):
    events = await collect([{"kind": "text_delta", "text": DISPATCH}, *tail])
    assert events[-1].kind == "error"
    assert not any(e.kind == "turn_end" for e in events)


@pytest.mark.parametrize("mode", ["no-end", "cancel-on-eof", "cancel-before-tool", "max_tokens"])
async def test_partial_or_cancelled_tool_round_never_executes(mode):
    class Empty(BaseModel):
        pass

    cancel = asyncio.Event()
    handler = AsyncMock(return_value="unexpected")
    tool = Tool("probe", "read", Empty, handler)

    async def stream(*_):
        yield StreamEvent(kind="tool_use", tool_name="probe", tool_call_id="call")
        if mode != "no-end":
            yield StreamEvent(
                kind="message_end", stop_reason="max_tokens" if mode == "max_tokens" else "tool_use"
            )
        if mode == "cancel-on-eof":
            cancel.set()

    async for event in run_turn("test", [], [tool], stream, cancel_event=cancel):
        if mode == "cancel-before-tool" and event.kind == "tool_start":
            cancel.set()
    assert event.kind == "error"
    assert event.error == ("aborted" if mode.startswith("cancel") else "IncompleteModelStream")
    handler.assert_not_called()


def _sse(mode):
    frames = [
        {
            "type": "message_start",
            "message": dict(
                id="test",
                model="demo",
                role="assistant",
                type="message",
                content=[],
                stop_reason=None,
                stop_sequence=None,
                usage={"input_tokens": 3, "output_tokens": 0},
            ),
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": DISPATCH}},
    ]
    if mode not in {"eof-text", "unclosed"}:
        frames.append({"type": "content_block_stop", "index": 0})
    if mode != "eof-text":
        frames.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 11},
            }
        )
    if not mode.startswith("eof"):
        frames.append({"type": "message_stop"})
    return "".join(f"event: {f['type']}\ndata: {json.dumps(f)}\n\n" for f in frames)


@pytest.mark.parametrize("mode", ["full", "eof-text", "eof-delta", "unclosed"])
async def test_sdk_snapshot_is_not_a_stop_frame(monkeypatch, mode):
    # Anthropic SDK generations support either httpx or its renamed successor.
    transport = httpx
    if not issubclass(anthropic.DefaultAsyncHttpxClient, httpx.AsyncClient):
        import httpx2 as transport

    def handler(_request):
        return transport.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(mode))

    async with transport.AsyncClient(transport=transport.MockTransport(handler), trust_env=False) as client:
        monkeypatch.setattr(
            anthropic, "AsyncAnthropic", partial(anthropic.AsyncAnthropic, http_client=client, max_retries=0)
        )
        stream = make_anthropic_stream_fn(base_url="https://test.invalid", model="demo", api_key="fake")
        events = [e async for e in run_turn("test", [{"role": "user", "content": "check"}], [], stream)]
    if mode == "full":
        assert events[-1].kind == "turn_end" and events[-1].text == DISPATCH
        assert events[-1].usage == {"input_tokens": 3, "output_tokens": 11}
    else:
        assert events[-1].kind == "error" and events[-1].error == "IncompleteModelStream"
        assert not any(e.kind == "turn_end" for e in events)


@pytest.mark.parametrize(
    ("mode", "calls", "hint"),
    [
        ("eof", 1, "未收到完整"),
        ("fake-eof", 1, "未收到完整"),
        ("timeout", 1, "超时"),
        ("APITimeoutError", 2, "超时"),
        ("AuthenticationError: timeout private-body", 1, "鉴权"),
        ("APIConnectionError", 2, "主脑调用失败"),
        ("timeout-then-ok", 2, None),
    ],
)
async def test_turn_runner_only_commits_completed_decisions(monkeypatch, mode, calls, hint):
    attempts = []
    commits = []
    bus = EventBus()
    msg = NS(role="user", id="msg", text="核对入库样品", blocks=[], task_id=None, session_id="user:primary")

    def commit(plan):
        commits.append(plan)
        return TurnPublication(status="failed" if plan.failed else "done")

    async def stream(*_):
        attempts.append(1)
        if mode == "timeout":
            raise TimeoutError("private-body")
        if mode in {"eof", "fake-eof"} or (mode == "timeout-then-ok" and len(attempts) == 2):
            yield StreamEvent(kind="text_delta", text=DISPATCH)
            if mode == "timeout-then-ok":
                yield StreamEvent(kind="message_end")
        else:
            yield StreamEvent(kind="error", error="APITimeoutError" if mode == "timeout-then-ok" else mode)

    store = NS(
        readonly=partial(nullcontext, NS(get=Mock(return_value=None), scalars=Mock(return_value=[]))),
        commit_turn=commit,
        project=lambda *_args, **_kw: NS(),
        claim_turn=lambda *_: NS(message=msg, batch=[], version=0, attempt=1),
    )
    manifest = NS(
        name="research",
        access="readonly",
        requires=[],
        runner=NS(executor="codex", timeout_s=60, model="demo"),
    )
    plugins = NS(
        names=lambda: ["research"],
        catalog_lines=lambda: [],
        get=lambda _: NS(manifest=manifest, sha256="a" * 64),
    )
    runner = rr.TurnRunner(
        store,
        plugins,
        bus,
        NS(root_dir=Path.cwd(), router_model=None, use_fake_router=mode == "fake-eof", attachments_dir=None),
        stream_fn=stream,
        catalog=NS(),
    )
    runner.claim_next = lambda _sid: None
    monkeypatch.setattr(rr, "build_router_prompt", lambda **_: ("test", msg.text))
    monkeypatch.setattr(rr, "preferences", lambda *_: {})
    monkeypatch.setattr(rr, "equipment_labels", lambda *_: [])
    monkeypatch.setattr(runner, "_renew_while_running", AsyncMock())
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    publication = await runner.process("turn")
    assert len(attempts) == calls and len(commits) == 1
    plan = commits[0]
    assert "private-body" not in plan.reply
    if hint is None:
        assert [effect.kind for effect in plan.effects] == ["dispatch"]
    else:
        assert hint in plan.reply and not plan.effects
    assert publication.status == ("done" if plan.effects else "failed")
    assert [e.data["status"] for e in bus.after(0) if e.data.get("phase") == "end"] == [publication.status]
