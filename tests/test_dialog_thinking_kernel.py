"""Real thinking text must survive every hop from the model stream to the reader.

The fixtures were captured from the real Claude Code CLI through Magpie on 2026-12-04
(see docs/m1-loop-verification.md). No model or network is called here. Tests with the
`database` fixture use an isolated pgserver database, not the in-service 8441 database.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_ai.client import translate_event
from pivot_app import AppSettings, create_app
from pivot_app.sse import EventBus
from pivot_app.turns import publish_turn
from pivot_ledger import Ledger
from pivot_ledger.views import event_reasoning_fields, reasoning_text
from pivot_ledger.turn_commit import TurnPublication
from pivot_worker.executors import ClaudeCodeExecutor
from tests.test_m1loop_executor import _RecordingClient, _host, _job

FIXTURES = Path(__file__).resolve().parent / "fixtures"
THINKING_FIXTURE = "m1_claude_stream_write_denied.jsonl"


def _fixture(name: str = THINKING_FIXTURE) -> list[str]:
    return [ln for ln in (FIXTURES / name).read_text(encoding="utf-8").splitlines() if ln.strip()]


def _upstream_thinking(name: str = THINKING_FIXTURE) -> tuple[str, int]:
    """The exact `type=thinking` text and its provider span from the recorded stream."""
    for line in _fixture(name):
        obj = json.loads(line)
        if obj.get("type") != "assistant":
            continue
        for block in (obj.get("message") or {}).get("content") or []:
            if block.get("type") == "thinking":
                return str(block["thinking"]), int(obj["thinking_duration_ms"])
    raise AssertionError("fixture has no thinking block")


# ---------------------------------------------------------------- ① Anthropic Messages stream
def test_translate_event_forwards_thinking_delta_and_not_signature_or_text():
    active, buf = {}, {}

    class D:
        type = "thinking_delta"
        thinking = "I should read notes.txt first."

    class E:
        type = "content_block_delta"
        index = 0
        delta = D()

    out = translate_event(E(), active, buf)
    assert out is not None and out.kind == "thinking_delta" and out.text == D.thinking

    class Sig:
        type = "signature_delta"
        signature = "abc"

    class E2(E):
        delta = Sig()

    assert translate_event(E2(), active, buf) is None  # signature is not thinking text

    class Empty:
        type = "thinking_delta"
        thinking = ""

    class E3(E):
        delta = Empty()

    assert translate_event(E3(), active, buf) is None  # no placeholder on an empty delta


# ---------------------------------------------------------------- ② main-brain turn → MessageDto
def _thinking_stream(reply: str) -> Any:
    async def stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind="thinking_delta", text="I should read ")
        yield StreamEvent(kind="thinking_delta", text="notes.txt first.")
        yield StreamEvent(kind="thinking_duration", thinking_duration_ms=2905)
        yield StreamEvent(kind="text_delta", text=reply)
        yield StreamEvent(kind="message_end", usage={"input_tokens": 1, "output_tokens": 2})
    return stream


def _settings(database: str) -> AppSettings:
    root = Path(__file__).resolve().parents[1]
    return replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=False)


def _await_terminal(cli: TestClient, client_id: str):
    for _ in range(120):
        snap = cli.get("/api/v1/user/snapshot").json()
        msg = next((m for m in snap["messages"] if m["client_message_id"] == client_id), None)
        if msg and msg["status"] in ("done", "failed", "aborted"):
            return snap
        import time
        time.sleep(0.05)
    raise AssertionError("turn did not settle")


def test_real_thinking_from_model_stream_reaches_snapshot_and_sse(database: str):
    reply = json.dumps({"kind": "answer", "text": "真实回答"}, ensure_ascii=False)
    with TestClient(create_app(_settings(database), stream_fn=_thinking_stream(reply))) as cli:
        bus: EventBus = cli.app.state.bus
        cli.post("/api/v1/user/messages", json={"client_message_id": "think-1", "text": "请回答"})
        snap = _await_terminal(cli, "think-1")
        events = [e for e in bus.after(0) if e.event == "message"]
        frames = [e.data["message"] for e in events]
    reasoning = [m for m in frames if m["role"] == "reasoning"]
    assert len(reasoning) == 1, [m["role"] for m in frames]
    assert reasoning[0]["text"] == "I should read notes.txt first."
    assert reasoning[0]["blocks"] == [{"kind": "reasoning", "text": "I should read notes.txt first.", "duration_ms": 2905}]
    assert reasoning[0]["turn_id"] == "think-1" or reasoning[0]["turn_id"]
    assistant = next(m for m in snap["messages"] if m["role"] == "assistant")
    assert assistant["text"] == "真实回答"
    assert reasoning_text(assistant["blocks"]) == ("I should read notes.txt first.", 2905)
    assert reasoning_text([{"kind": "model", "id": "x"}]) is None
    assert reasoning_text([{"kind": "reasoning", "text": ""}]) is None


def test_no_thinking_delta_means_no_reasoning_row_and_no_reasoning_block(database: str):
    async def stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind="text_delta", text=json.dumps({"kind": "answer", "text": "普通正文"}, ensure_ascii=False))
        yield StreamEvent(kind="message_end", usage={"input_tokens": 1, "output_tokens": 2})

    with TestClient(create_app(_settings(database), stream_fn=stream)) as cli:
        bus: EventBus = cli.app.state.bus
        cli.post("/api/v1/user/messages", json={"client_message_id": "plain-1", "text": "请回答"})
        snap = _await_terminal(cli, "plain-1")
        frames = [e.data["message"] for e in bus.after(0) if e.event == "message"]
    assert not [m for m in frames if m["role"] == "reasoning"]
    assistant = next(m for m in snap["messages"] if m["role"] == "assistant")
    assert assistant["text"] == "普通正文"
    assert reasoning_text(assistant["blocks"]) is None


def test_publish_turn_does_not_publish_a_reasoning_row_without_real_text():
    bus = EventBus()
    publish_turn(bus, "user:primary", "web", "trn_x", TurnPublication(status="done"))
    assert bus.after(0) and [e.event for e in bus.after(0)] == ["turn"]


# ---------------------------------------------------------------- ③ worker CLI stream → task data
def test_recorded_cli_thinking_frame_survives_parser_host_and_ledger(database: str, tmp_path):
    text, duration = _upstream_thinking()
    ex = ClaudeCodeExecutor()
    out = list(ex.parse(iter(_fixture())))
    reasoning = [p for p in out if p.detail.get("kind") == "reasoning"]
    assert len(reasoning) == 1
    assert reasoning[0].summary == ""
    assert reasoning[0].detail["text"] == text
    assert reasoning[0].detail["duration_ms"] == duration
    assert event_reasoning_fields(reasoning[0].detail) == {"thinking": text, "thinking_duration_ms": duration}

    client = _RecordingClient()
    host = _host(tmp_path, client, _fixture())
    assert host.execute_job(_job())["status"] == "accepted"
    sent = [e for e in client.events if e["detail"].get("kind") == "reasoning"]
    assert len(sent) == 1 and sent[0]["detail"]["text"] == text
    assert sent[0]["kind"] == "progress"

    ledger = Ledger(database)
    try:
        from tests.test_kernel_hardening import _ev, _ledger_worker
        from pivot_ledger import TaskSpec, WorkerEventKind
        wid = _ledger_worker(ledger)
        task = ledger.create_task("thinking_probe", TaskSpec(title="思考探针", goal="读取资料", plugin="research"))
        claim = ledger.claim_job(wid, 1)
        assert claim.job_id is not None
        raw = _ev(claim, WorkerEventKind.PROGRESS, "e_thinking", summary="").model_dump(mode="json", by_alias=True)
        raw["detail"] = reasoning[0].detail
        ack = ledger.ingest_event(wid, raw)
        assert ack.status == "accepted"
        with ledger.readonly() as db:
            from pivot_ledger import schema as S
            from sqlalchemy import select
            row = db.scalars(select(S.Event).where(S.Event.id == "e_thinking")).first()
            assert row is not None and row.task_id == task.id
            stored = dict(row.detail)
        assert event_reasoning_fields(stored) == {"thinking": text, "thinking_duration_ms": duration}
        assert event_reasoning_fields({"headline": "读取 notes.txt"}) == {"thinking": None, "thinking_duration_ms": None}
        with TestClient(create_app(replace(_settings(database), use_fake_router=True))) as cli:
            detail = cli.get("/api/v1/user/tasks/" + task.id).json()
            ev = next(e for e in detail["events"] if e["id"] == "e_thinking")
            assert ev["kind"] == "progress" and ev["thinking"] == text and ev["thinking_duration_ms"] == duration
            plain = [e for e in detail["events"] if e["id"] != "e_thinking"]
            assert all(e["thinking"] is None and e["thinking_duration_ms"] is None for e in plain)
    finally:
        ledger.dispose()
