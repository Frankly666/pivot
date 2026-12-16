"""Real HTTP/ledger turns; injected streams simulate transport outcomes only."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from pivot_ai import StreamEvent, make_anthropic_stream_fn
from pivot_app import create_app
from pivot_app.decision import safe_parse_decision
from pivot_loop import run_turn
from tests.test_app_router import _await_terminal
from tests.test_composer import _settings

DISPATCH = '{"kind":"dispatch","plugin":"research","title":"A","goal":"release notes"}'


@pytest.mark.parametrize("tail", ["", "]}"])
def test_invalid_outer_decision_never_promotes_nested_dispatch(tail):
    decision, error = safe_parse_decision('{"kind":"answer","unknown":true,"dispatches":[' + DISPATCH + tail)
    assert decision is None and error


@pytest.mark.parametrize("reason", [None, "max_tokens", "pause_turn", "end_turn"])
async def test_no_tool_execution_from_incomplete_response(reason):
    async def stream(*args):
        yield StreamEvent(kind="tool_use", tool_name="lookup", tool_call_id="call")
        if reason is not None:
            yield StreamEvent(kind="message_end", stop_reason=reason)

    events = [e async for e in run_turn("test", [], [], stream)]
    assert [e.kind for e in events] == ["error"]


@pytest.mark.parametrize(("stopped", "reason", "expected"), [
    (False, "end_turn", "error"), (True, None, "error"), (True, "end_turn", "message_end"),
])
async def test_sdk_completion_requires_provider_stop(monkeypatch, stopped, reason, expected):
    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def __aiter__(self):
            if stopped:
                yield SimpleNamespace(type="message_stop")

        async def get_final_message(self):
            return SimpleNamespace(stop_reason=reason)

    client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **_: Stream()))
    monkeypatch.setattr("pivot_ai.client.anthropic.AsyncAnthropic", lambda **_: client)
    events = [e async for e in make_anthropic_stream_fn()("", [], [])]
    assert [e.kind for e in events] == [expected]


def test_incomplete_replies_never_publish_actions_and_session_survives(database, tmp_path, monkeypatch):
    monkeypatch.setattr("pivot_app.runner._ROUTER_IDLE_SECONDS", 0.1)
    cases = ["truncated", "missing", "blank", "empty", "error", "raw", "idle", "normal"]
    responses = iter(cases)

    async def stream(*_):
        case = next(responses)
        if case == "idle":
            await asyncio.sleep(3)
        if case == "error":
            raise RuntimeError("secret upstream body")
        if case == "raw":
            yield StreamEvent(kind="error", error="secret upstream body")
            return
        if case != "empty":
            payload = {"blank": '{"kind":"answer","text":" "}', "normal": '{"kind":"answer","text":"OK"}'}
            yield StreamEvent(kind="text_delta", text=payload.get(case, DISPATCH))
        if case != "missing":
            yield StreamEvent(kind="message_end", stop_reason="max_tokens" if case == "truncated" else "end_turn")

    with TestClient(create_app(_settings(database, tmp_path, fake=False), stream_fn=stream)) as cli:
        for case in cases:
            receipt = cli.post("/api/v1/user/messages", json={"client_message_id": case, "text": "请调研"})
            receipt.raise_for_status()
            snapshot = _await_terminal(cli, case)
            msgs = [m for m in snapshot["messages"] if m["turn_id"] == receipt.json()["turn_id"]]
            assert len(msgs) == 2
            assert msgs[0]["status"] == ("done" if case == "normal" else "failed")
            assert msgs[1]["text"] and "secret upstream body" not in msgs[1]["text"]
            if case == "idle":
                assert "ModelIdleTimeout" in msgs[1]["text"]
            assert not snapshot["tasks"]
        assert msgs[1]["text"] == "OK"


def test_unrelated_wrapper_cannot_promote_nested_job():
    decision, error = safe_parse_decision('{"example":' + DISPATCH + '}')
    assert decision is None and error


async def test_failed_round_exposes_neither_partial_text_nor_raw_provider_error():
    async def stream(*_):
        yield StreamEvent(kind="text_delta", text="untrusted partial result")
        yield StreamEvent(kind="error", error="secret upstream body")

    events = [event async for event in run_turn("test", [], [], stream)]
    assert [(e.kind, e.error) for e in events] == [("error", "stream_error")]


def test_failing_stream_factory_and_gateway_cannot_block_next_turn(database, tmp_path):
    cases = iter(["init", "call", "stop", "ok"])

    def factory(_model):
        case = next(cases)
        if case == "init":
            raise RuntimeError("secret upstream body")

        def broken(*_):
            raise ValueError("secret upstream body")

        async def stream(*_):
            if case == "stop":
                yield StreamEvent(kind="error", error="turn_stopped")
                return
            yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"OK"}')
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

        return broken if case == "call" else stream

    app = create_app(_settings(database, tmp_path, fake=False), stream_for_model=factory)
    with TestClient(app) as cli:
        for cid in ("init", "call", "stop", "ok"):
            cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "请核实"}).raise_for_status()
        snap = _await_terminal(cli, "ok")
        assert [m["status"] for m in snap["messages"] if m["role"] == "user"] == ["failed"] * 3 + ["done"]
        assert len(snap["messages"]) == 8 and snap["messages"][-1]["text"] == "OK"
        assert "secret upstream body" not in str(snap["messages"])
