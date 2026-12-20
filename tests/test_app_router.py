"""Tests for pivot_tools, Router decision parsing, prompt purity, and User API (T3)."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_app.decision import Answer, Clarify, Dispatch, Lookup, Remember, fallback_clarify, parse_decision
from pivot_ledger import Ledger, TaskSpec
from pivot_tools import CORE_TOOLS, build_core_tools


def test_core_tools_budget_and_lookup(database: str):
    assert len(CORE_TOOLS) <= 2
    ledger = Ledger(database)
    try:
        t = ledger.create_task("k_lu", TaskSpec(title="验证查询", goal="查一下状态", plugin="research", access="readonly"))
        tools = build_core_tools(ledger)
        assert len(tools) == 1 and tools[0].read_only is True
        res = tools[0].handler(type("Ctx", (), {"turn_id": "t1", "call_id": "c1"})(), tools[0].input_model(task_id=t.id))
        assert t.id in res.content
        res_q = tools[0].handler(type("Ctx", (), {"turn_id": "t1", "call_id": "c2"})(), tools[0].input_model(query="验证"))
        assert t.id in res_q.content
    finally:
        ledger.dispose()


def test_decision_union_and_fallback():
    assert isinstance(parse_decision('{"kind":"answer","text":"ok"}'), Answer)
    assert isinstance(parse_decision('```json\n{"kind":"dispatch","plugin":"research","goal":"g","title":"t"}\n```'), Dispatch)
    assert isinstance(parse_decision('{"kind":"clarify","question":"q?"}'), Clarify)
    assert isinstance(parse_decision('{"kind":"lookup","query":"abc"}'), Lookup)
    assert isinstance(parse_decision('{"kind":"remember","key":"lang","value":"zh"}'), Remember)
    assert isinstance(fallback_clarify("bad"), Clarify)


def _await_terminal(cli: TestClient, client_id: str):
    for _ in range(200):
        snapshot = cli.get("/api/v1/user/snapshot").json()
        match = next((m for m in snapshot["messages"] if m["client_message_id"] == client_id), None)
        if match and match["status"] in {"done", "failed", "aborted"}:
            return snapshot
        time.sleep(0.01)
    raise AssertionError(f"turn not terminal: {client_id}: {snapshot['messages']}")


def test_user_api_turns_retry_fallback_and_sse(database: str):
    calls = 0

    async def scripted_invalid_then_ok(system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield StreamEvent(kind="text_delta", text="not valid json")
            yield StreamEvent(kind="message_end")
        elif calls == 2:
            yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"nonexistent","goal":"g","title":"t"}')
            yield StreamEvent(kind="message_end")
        else:
            yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"已回答"}')
            yield StreamEvent(kind="message_end")

    root = Path(__file__).resolve().parents[1]
    settings = replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=True)
    app = create_app(settings, stream_fn=scripted_invalid_then_ok)
    with TestClient(app) as cli:
        # Every extra route must be accounted for, including the worker and
        # admin surfaces that are deliberately absent from the UI contract.
        published = json.loads((root / "docs/contracts/openapi.json").read_text())["paths"]
        assert set(app.openapi()["paths"]) == set(published) | {
            "/api/health", "/api/v1/worker/enroll", "/api/v1/worker/claim", "/api/v1/worker/events",
            "/api/v1/worker/attachments/{handle}", "/api/v1/worker/artifacts/{sha256}",
            "/api/v1/worker/plugins/{name}/{sha256}.tar", "/api/v1/worker/terminals/sync",
            "/api/v1/admin/channels", "/api/v1/admin/plugins/reload", "/api/v1/admin/join-codes",
            "/api/v1/admin/workers/{worker_id}/revoke",
        }
        r = cli.post("/api/v1/user/messages", json={"client_message_id": "m_bad", "text": "模糊提问"})
        assert r.status_code == 200
        # Duplicate client_message_id returns same message id
        r_dup = cli.post("/api/v1/user/messages", json={"client_message_id": "m_bad", "text": "模糊提问"})
        assert r_dup.json()["message_id"] == r.json()["message_id"]
        # After 2 failures -> clarify gate opened
        snap = _await_terminal(cli, "m_bad")
        assert any(g["kind"] == "clarify" and g["state"] == "open" for g in snap["gates"])
        # Next call succeeds with answer
        r2 = cli.post("/api/v1/user/messages", json={"client_message_id": "m_ok", "text": "你好"})
        assert r2.status_code == 200
        # SSE once stream
        sse = cli.get("/api/v1/user/stream?after=0&once=1")
        assert sse.status_code == 200 and "event: " in sse.text
        # Channel isolation check
        im_r = cli.post("/api/v1/user/messages", json={"client_message_id": "im_1", "text": "你好", "channel": "wecom", "peer_id": "u1"})
        assert im_r.json()["session_id"] == "im:wecom:u1"
        im_sse = cli.get("/api/v1/user/stream?after=0&channel=wecom&peer_id=u1&once=1")
        assert "im:wecom:u1" in im_sse.text
        assert "im:wecom:u1" not in sse.text
