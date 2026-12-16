"""Burst intake, ordering, and same-card amendments at the public API."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_ledger import Ledger
from tests.test_app_router import _await_terminal
from tests.test_composer import _settings


def test_fresh_session_concurrent_intake_is_idempotent(database):
    ledger = Ledger(database)
    try:
        def accept(i):
            return ledger.accept_message_receipt(
                "user:primary", str(i % 3), "issue " + str(i % 3), channel="web",
            )
        with ThreadPoolExecutor(max_workers=6) as pool:
            receipts = list(pool.map(accept, range(12)))
        assert len({r.view.turn_id for r in receipts}) == 3
        assert sum(not r.duplicate for r in receipts) == 3
    finally:
        ledger.dispose()


def test_burst_drain_in_order_without_expiry_or_future_instruction(database, tmp_path):
    started, release = Event(), Event()
    prompts = []

    async def stream(_, messages, _tools):
        prompt = messages[0]["content"][-1]["text"]
        prompts.append(prompt)
        if len(prompts) == 1:
            started.set()
            while not release.is_set():
                await asyncio.sleep(.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"确认"}')
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        payloads = [{"client_message_id": cid, "text": "request-" + cid} for cid in "ABC"]
        try:
            for index, body in enumerate(payloads):
                response = cli.post("/api/v1/user/messages", json=body).json()
                assert not response["duplicate"]
                if index == 0:
                    assert started.wait(2)
                again = cli.post("/api/v1/user/messages", json=body).json()
                assert again["duplicate"] and again["turn_id"] == response["turn_id"]
            assert len(prompts) == 1
        finally:
            release.set()
        snap = _await_terminal(cli, "C")
        assert [p.split("## 当前用户消息\n")[-1] for p in prompts] == [p["text"] for p in payloads]
        assert "request-C" not in prompts[1]
        assert "request-A" in prompts[1]
        assert all(prompts[i].count(payload["text"]) == 1 for i, payload in enumerate(payloads))
        assert len(snap["messages"]) == 6 and all(m["status"] == "done" for m in snap["messages"])
        assert cli.post("/api/v1/user/messages", json={**payloads[1], "text":"different"}).status_code == 409
