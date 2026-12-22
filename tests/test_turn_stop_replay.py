"""Exercise the real abort route, ledger transition and SSE over a locked in-memory row."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from threading import Lock
from types import SimpleNamespace as NS
from unittest.mock import Mock

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from pivot_app.api.user import _register_chat_routes
from pivot_app.runner import TurnRunner
from pivot_app.sse import EventBus
from pivot_app.turns import publish_turn
from pivot_ledger import Ledger, schema as S
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import utcnow


class RowLedger(Ledger):
    def __init__(self, status):
        self.lock = Lock()
        self.added = []
        self.row = S.Message(
            id="m",
            turn_id="t",
            session_id="user:primary",
            role="user",
            channel="web",
            client_message_id="c",
            status=status,
            blocks=[],
            text="核对",
            created_at=utcnow(),
        )

    @contextmanager
    def _tx(self):
        with self.lock:
            yield self

    def scalars(self, stmt):
        # The real query must still select the user's row under the existing lock.
        assert "FOR UPDATE" in str(stmt)
        params = stmt.compile().params
        same_session = params.get("session_id_1", self.row.session_id) == self.row.session_id
        return NS(
            first=lambda: self.row if same_session and params["turn_id_1"] == self.row.turn_id else None
        )

    def add(self, row):
        self.added.append(row)


def _app(store):
    bus = EventBus()
    runner = TurnRunner(store, NS(), bus, NS(), catalog=NS())
    runner.claim_next = Mock()
    runner.request_stop = Mock(wraps=runner.request_stop)
    router = APIRouter()
    _register_chat_routes(router, store, NS(), runner, bus, NS())
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/user")
    return (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.invalid"),
        runner,
        bus,
    )


URL = "/api/v1/user/turns/abort?turn_id=t"


@pytest.mark.parametrize("status", ["pending", "processing"])
async def test_concurrent_abort_and_late_commit_publish_exactly_once(status):
    store = RowLedger(status)
    client, runner, bus = _app(store)
    async with client:
        replies = await asyncio.gather(client.post(URL), client.post(URL))
        replies.append(await client.post(URL))
    for reply in replies:
        assert reply.status_code == 200 and reply.json() == {
            "turn_id": "t",
            "status": "aborted",
            "aborted": True,
            "session_id": "user:primary",
        }
    runner.request_stop.assert_called_once_with("t")
    runner.claim_next.assert_called_once_with("user:primary")
    assert runner._aborts == {}
    assert [event.kind for event in store.added] == ["turn_stop_requested"]
    # An older caller still receives a MessageView, not a tuple.
    assert store.request_turn_stop("t", "user:primary").status == "aborted"
    for stopped in [False, True]:
        pub = store.commit_turn(TurnCommit("t", "late", 1, "迟到", stopped=stopped))
        assert pub.status == "aborted" and pub.duplicate
        publish_turn(bus, "user:primary", "web", "t", pub)
    frames = bus.after(0)
    assert [e.event for e in frames] == ["message", "turn"]
    assert frames[0].data["message"]["status"] == "aborted"
    assert frames[1].data["phase"] == "end" and frames[1].data["status"] == "aborted"


@pytest.mark.parametrize("status", ["done", "failed", "aborted"])
async def test_older_stop_does_not_cancel_a_terminal_turn_or_replay_it(status):
    store = RowLedger(status)
    client, runner, bus = _app(store)
    async with client:
        response = await client.post(URL)
        assert response.json()["status"] == status
        assert response.json()["aborted"] is (status == "aborted")
    runner.request_stop.assert_not_called()
    assert store.commit_stopped_turn("t", "old", 1) is None
    assert store.row.status == status and not store.added and not bus.after(0)


async def test_abort_requires_the_owning_session():
    store = RowLedger("processing")
    client, runner, bus = _app(store)
    async with client:
        response = await client.post(URL + "&channel=other&peer_id=elsewhere")
    assert response.status_code == 404 and store.row.status == "processing"
    runner.request_stop.assert_not_called()
    assert not bus.after(0) and not store.added


async def test_abort_interrupts_scheduled_work_without_a_second_publication():
    store = RowLedger("processing")
    client, runner, bus = _app(store)
    started = asyncio.Event()
    store.claim_turn = lambda *_: NS(message=store.row, attempt=1, batch=[], version=0)
    runner._stream_fn = Mock()

    async def hold(*_):
        started.set()
        await asyncio.Event().wait()

    runner._execute_message = hold
    runner.schedule("t")
    active = runner._active["t"]
    async with client:
        await asyncio.wait_for(started.wait(), 2)
        assert (await client.post(URL)).json()["aborted"]
        await asyncio.wait_for(active, 2)
        assert (await client.post(URL)).json()["aborted"]
    assert not runner._active and not runner._aborts
    assert [(e.event, e.data.get("phase")) for e in bus.after(0)] == [
        ("turn", "start"),
        ("message", None),
        ("turn", "end"),
    ]
    assert store.row.status == "aborted" and len(store.added) == 1


async def test_shutdown_and_lost_lease_do_not_synthesize_user_stop():
    for losing_lease in (False, True):
        store = RowLedger("processing")
        client, runner, bus = _app(store)
        store.claim_turn = lambda *_: NS(message=store.row, attempt=1, batch=[], version=0)
        store.commit_stopped_turn = Mock()
        runner._stream_fn = Mock()
        started = asyncio.Event()

        async def wait_for_stop(*_):
            started.set()
            await asyncio.Event().wait()

        runner._execute_message = wait_for_stop
        async with client:
            runner.schedule("t")
            active = runner._active["t"]
            await asyncio.wait_for(started.wait(), 2)
            if losing_lease:
                from unittest.mock import AsyncMock, patch
                store.renew_turn_lease = Mock(return_value=False)
                with patch("pivot_app.runner.asyncio.sleep", AsyncMock()):
                    await runner._renew_while_running("t", runner._owner, 1, active)
            else:
                await runner.close()
            await asyncio.wait_for(active, 2)
        assert store.row.status == "processing" and not store.added
        store.commit_stopped_turn.assert_not_called()
        assert not runner._active and not runner._aborts
        assert [(e.event, e.data.get("phase")) for e in bus.after(0)] == [("turn", "start")]
