"""SA-86 P0-fix: abort SSE is not double-fired, recover is session-scoped, usage is recorded."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient
from pivot_ai import StreamEvent
from sqlalchemy import select

from pivot_app import create_app
from pivot_app.plugin import PluginRegistry
from pivot_app.runner import TurnRunner
from pivot_ledger import Ledger
from pivot_ledger import schema as S
from tests.test_sa86_p0_fix_clarify import _prompt_text, _settings

ROOT = Path(__file__).resolve().parents[1]
ANSWER = '{"kind":"answer","text":"ok"}'


def _status(cli: TestClient, client_id: str) -> str:
    snap = cli.get("/api/v1/user/snapshot").json()
    return next(m["status"] for m in snap["messages"] if m["client_message_id"] == client_id)


def _await_terminal(cli: TestClient, client_id: str, limit: float = 5.0) -> str:
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        status = _status(cli, client_id)
        if status in {"done", "failed", "aborted"}:
            return status
        time.sleep(0.01)
    raise AssertionError(f"{client_id} did not finish")


def _sse(cli: TestClient) -> list[tuple[str, dict]]:
    """Everything published since the last `once=1` read, as (event, data)."""
    events: list[tuple[str, dict]] = []
    for block in cli.get("/api/v1/user/stream", params={"once": "1"}).text.split("\n\n"):
        lines = [line for line in block.split("\n") if line.strip()]
        kinds = {line.split(":", 1)[0] for line in lines}
        if "event" in kinds and "data" in kinds:
            name = next(line for line in lines if line.startswith("event:"))[6:].strip()
            data = next(line for line in lines if line.startswith("data:"))[5:].strip()
            events.append((name, json.loads(data)))
    return events


def _ledger(cli: TestClient) -> Ledger:
    return cli.app.state.ledger


def _answering(seen: list[str]):
    async def stream(_system, messages, _tools):
        seen.append(_prompt_text(messages).split("## 当前用户消息\n", 1)[-1])
        yield StreamEvent(kind="text_delta", text=ANSWER)
        yield StreamEvent(kind="message_end")

    return stream


def test_inflight_abort_publishes_the_aborted_pair_once(database: str, tmp_path: Path):
    """Stopping a turn in flight: message(aborted)+turn(end) once, not once by the route and again by process()."""
    entered = threading.Event()

    async def stream(_system, _messages, _tools):
        entered.set()
        while True:
            await asyncio.sleep(0.01)
        yield  # unreachable; keeps this an async generator

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        _sse(cli)
        first = cli.post("/api/v1/user/messages", json={"client_message_id": "ab-1", "text": "在途"}).json()
        assert entered.wait(3)
        time.sleep(0.05)
        _sse(cli)  # keep only what the stop itself publishes
        assert cli.post("/api/v1/user/turns/abort", params={"turn_id": first["turn_id"]}).json()["aborted"] is True
        assert _await_terminal(cli, "ab-1") == "aborted"
        time.sleep(0.2)  # let the cancelled process() task run its commit path
        events = _sse(cli)
        aborted = [d for kind, d in events if kind == "message" and d["message"]["id"] == first["message_id"] and d["message"]["status"] == "aborted"]
        ended = [d for kind, d in events if kind == "turn" and d.get("phase") == "end" and d.get("turn_id") == first["turn_id"]]
        assert len(aborted) == 1, events
        assert len(ended) == 1 and ended[0]["status"] == "aborted", events
        with _ledger(cli).readonly() as db:
            assert db.scalars(select(S.Message).where(S.Message.turn_id == first["turn_id"], S.Message.role == "assistant")).first() is None


def _blocking_stream(entered: threading.Event, release: threading.Event, seen: list[str]):
    """Answers at once unless the message is the one being held, which waits for `release`."""
    async def stream(_system, messages, _tools):
        current = _prompt_text(messages).split("## 当前用户消息\n", 1)[-1]
        seen.append(current)
        if current == HELD:
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text=ANSWER)
        yield StreamEvent(kind="message_end")

    return stream


HELD = "占着会话的那句"


def test_stopped_queued_turn_publishes_once_and_never_starts(database: str, tmp_path: Path):
    """Aborting a turn queued behind a running one: one turn(end), and the stopped turn never reaches the model."""
    entered, release, seen = threading.Event(), threading.Event(), []
    with TestClient(create_app(_settings(database, tmp_path), stream_fn=_blocking_stream(entered, release, seen))) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "ab-hold", "text": HELD})
        assert entered.wait(3)
        queued = cli.post("/api/v1/user/messages", json={"client_message_id": "ab-p2", "text": "排队中被停"}).json()
        assert _status(cli, "ab-p2") == "pending"
        _sse(cli)
        assert cli.post("/api/v1/user/turns/abort", params={"turn_id": queued["turn_id"]}).json()["aborted"] is True
        time.sleep(0.2)
        events = _sse(cli)
        ended = [d for kind, d in events if kind == "turn" and d.get("turn_id") == queued["turn_id"] and d.get("phase") == "end"]
        assert len(ended) == 1 and ended[0]["status"] == "aborted", events
        assert "排队中被停" not in seen  # a stopped turn never reaches the model
        assert _status(cli, "ab-p2") == "aborted"
        release.set()
        assert _await_terminal(cli, "ab-hold") == "done"


def test_abort_route_still_claims_the_next_turn(database: str, tmp_path: Path):
    """d95f21c's claim-after-abort is not undone by moving the reads off the loop."""
    entered, release, seen = threading.Event(), threading.Event(), []
    with TestClient(create_app(_settings(database, tmp_path), stream_fn=_blocking_stream(entered, release, seen))) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "ab-hold", "text": HELD})
        assert entered.wait(3)
        stopped = cli.post("/api/v1/user/messages", json={"client_message_id": "ab-q1", "text": "被停的那句"}).json()
        cli.post("/api/v1/user/messages", json={"client_message_id": "ab-q2", "text": "停止后继续"})
        assert cli.post("/api/v1/user/turns/abort", params={"turn_id": stopped["turn_id"]}).json()["aborted"] is True
        release.set()  # the held turn finishes; the next claimable one is the third, not the stopped one
        t0 = time.monotonic()
        assert _await_terminal(cli, "ab-q2") == "done"
        assert time.monotonic() - t0 < 3  # claimed right after the predecessor's commit, not by the 15s loop
        assert _status(cli, "ab-q1") == "aborted"
        assert seen == [HELD, "停止后继续"]


def test_usage_and_duration_are_recorded_on_the_turn_event(database: str, tmp_path: Path):
    async def stream(_system, _messages, _tools):
        await asyncio.sleep(0.05)
        yield StreamEvent(kind="text_delta", text=ANSWER)
        yield StreamEvent(kind="message_end", stop_reason="end_turn", usage={"input_tokens": 321, "output_tokens": 12})

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        done = cli.post("/api/v1/user/messages", json={"client_message_id": "us-1", "text": "用量"}).json()
        assert _await_terminal(cli, "us-1") == "done"
        with _ledger(cli).readonly() as db:
            event = db.scalars(select(S.Event).where(S.Event.kind == "turn_recorded", S.Event.detail["turn_id"].as_string() == done["turn_id"])).first()
        assert event is not None
        assert event.detail["usage"]["input_tokens"] == 321 and event.detail["usage"]["output_tokens"] == 12
        assert 40 <= event.detail["usage"]["duration_ms"] <= 10_000


def _quiet_runner(database: str, tmp_path: Path) -> TurnRunner:
    bus = type("Bus", (), {"publish": lambda *a, **k: None})()
    return TurnRunner(Ledger(database), PluginRegistry([ROOT / "plugins"]), bus, _settings(database, tmp_path))


def test_recover_with_session_id_only_schedules_that_sessions_turns(database: str, tmp_path: Path):
    ledger = Ledger(database)
    try:
        a = ledger.accept_message("user:primary", "rc-a", "主会话待处理", channel="web")
        b = ledger.accept_message("im:wecom:r", "rc-b", "别的会话待处理", channel="wecom", peer_id="r")
        assert ledger.recoverable_turns() == ledger.recoverable_turns(None) == [a.turn_id, b.turn_id]
        assert ledger.recoverable_turns("user:primary") == [a.turn_id]
        assert ledger.recoverable_turns("im:wecom:r") == [b.turn_id]
    finally:
        ledger.dispose()
    runner = _quiet_runner(database, tmp_path)
    scheduled: list[tuple[str, str, str]] = []
    runner.schedule = lambda turn_id, *, session_id, channel: scheduled.append((turn_id, session_id, channel))  # type: ignore[method-assign]
    asyncio.run(runner.recover("user:primary"))
    # Only the given session's turn, under its own name: never the other session's turn.
    assert scheduled == [(a.turn_id, "user:primary", "web")]
    scheduled.clear()
    asyncio.run(runner.recover("im:wecom:r"))
    assert scheduled == [(b.turn_id, "im:wecom:r", "wecom")]
    # Without a session id every recoverable turn is handed to its own session and channel.
    scheduled.clear()
    asyncio.run(runner.recover())
    assert sorted(scheduled) == sorted([(a.turn_id, "user:primary", "web"), (b.turn_id, "im:wecom:r", "wecom")])


def test_claim_and_recover_reads_run_off_the_event_loop(database: str, tmp_path: Path):
    """next_pending_turn / recoverable_turns / the owner lookup are blocking DB reads: never on the loop."""
    ledger = Ledger(database)
    ledger.accept_message("user:primary", "off-1", "待处理", channel="web")
    ledger.dispose()
    runner = _quiet_runner(database, tmp_path)
    threads: set[int] = set()
    reader, real_owner = runner._ledger, TurnRunner._pending_owner

    def off_loop(fn):
        def wrapper(*args, **kwargs):
            threads.add(threading.get_ident())
            return fn(*args, **kwargs)
        return wrapper

    runner._ledger.next_pending_turn, runner._ledger.recoverable_turns = off_loop(reader.next_pending_turn), off_loop(reader.recoverable_turns)
    runner._pending_owner = off_loop(real_owner.__get__(runner))  # type: ignore[attr-defined]
    runner.schedule = lambda *a, **k: None  # type: ignore[method-assign]

    async def scenario() -> None:
        await runner._claim_next("user:primary")
        await runner.recover("user:primary")

    asyncio.run(scenario())
    assert threads and threading.get_ident() not in threads


def test_claim_next_from_a_thread_without_a_loop_is_not_lost(database: str, tmp_path: Path):
    """A sync thread-pool caller has no running loop: the claim is posted to the app's loop, never dropped."""
    seen: list[str] = []
    with TestClient(create_app(_settings(database, tmp_path), stream_fn=_answering(seen))) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "tp-1", "text": "线程池里领"})
        assert _await_terminal(cli, "tp-1") == "done"
        queued = cli.post("/api/v1/user/messages", json={"client_message_id": "tp-2", "text": "下一句"})
        assert queued.json()["status"] == "pending"  # left for a sync caller to hand over
        worker = threading.Thread(target=cli.app.state.runner.claim_next, args=("user:primary",))
        worker.start()
        worker.join(3)
        assert not worker.is_alive()
        assert _await_terminal(cli, "tp-2") == "done"
        assert seen == ["线程池里领", "下一句"]
