"""SA-86 P0: claim the same session's next turn immediately, and protect recent context."""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_app.prompt import build_router_prompt
from pivot_ledger import Ledger, Projection
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow
from pivot_ledger.views import trim_projection
from tests.test_app_router import _await_terminal

ROOT = Path(__file__).resolve().parents[1]


def _settings(database: str, tmp_path: Path, *, fake: bool = True) -> AppSettings:
    base = AppSettings.from_env(root_dir=ROOT, database_url=database)
    return replace(base, use_fake_router=fake, router_model="test-model", model_api_key="test",
                   artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


def _status(cli: TestClient, client_id: str) -> str:
    snap = cli.get("/api/v1/user/snapshot").json()
    return next(m["status"] for m in snap["messages"] if m["client_message_id"] == client_id)


# ---------- 1: 回合提交后立刻领同会话下一条，不必等 15 秒 ----------


def test_next_pending_turn_is_claimed_right_after_commit(database: str, tmp_path: Path):
    started = threading.Event()
    release = threading.Event()
    seen: list[str] = []

    async def slow_then_fast(_system, messages, _tools):
        text = "\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict))
        seen.append(text.split("## 当前用户消息\n", 1)[-1].split("\n")[0])
        if len(seen) == 1:
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"收到"}')
        yield StreamEvent(kind="message_end")

    app = create_app(_settings(database, tmp_path), stream_fn=slow_then_fast)
    with TestClient(app) as cli:
        first = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-a", "text": "第一句"}).json()
        assert started.wait(3)
        second = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-b", "text": "第二句"}).json()
        assert second["status"] == "pending"
        assert _status(cli, "sa86-b") == "pending"
        release.set()
        # No 15s expire loop involved: second turn must be claimed by the first one's commit.
        t0 = time.monotonic()
        _await_terminal(cli, "sa86-b")
        assert time.monotonic() - t0 < 3
        assert seen == ["第一句", "第二句"]
        assert cli.get("/api/v1/user/snapshot").json()["active_turn"] is None
        assert _status(cli, first["client_message_id"] if "client_message_id" in first else "sa86-a") == "done"


def test_second_turn_after_format_error_still_runs(database: str, tmp_path: Path):
    entered = threading.Event()
    release = threading.Event()
    calls = 0

    async def flaky(_system, messages, _tools):
        nonlocal calls
        calls += 1
        text = "\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict))
        if "坏回合" in text:
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            yield StreamEvent(kind="text_delta", text="not json at all")
        else:
            yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"ok"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=flaky)) as cli:
        # A format-retry round ends the first turn; claim-next must wake the queued second.
        first = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-fail", "text": "坏回合"}).json()
        assert entered.wait(3)
        second = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-after-fail", "text": "继续"}).json()
        assert second["status"] == "pending"
        release.set()
        t0 = time.monotonic()
        _await_terminal(cli, "sa86-after-fail")
        assert time.monotonic() - t0 < 3
        snap = cli.get("/api/v1/user/snapshot").json()
        assert next(m for m in snap["messages"] if m["client_message_id"] == "sa86-fail")["status"] in {"done", "failed"}
        assert next(m for m in snap["messages"] if m["client_message_id"] == "sa86-after-fail")["status"] == "done"
        assert first["turn_id"] != second["turn_id"]
        assert calls >= 2


# ---------- 2: abort 停止后也领一次，且从同步路由线程池安全调度 ----------


def test_abort_claims_next_pending_turn(database: str, tmp_path: Path):
    entered = threading.Event()
    release = threading.Event()
    seen: list[str] = []

    async def slow_then_fast(_system, messages, _tools):
        text = "\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict))
        current = text.split("## 当前用户消息\n", 1)[-1].split("\n")[0]
        seen.append(current)
        if current == "待停止":
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"收到"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=slow_then_fast)) as cli:
        pending = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-pending", "text": "待停止"}).json()
        second = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-after-abort", "text": "停止后继续"}).json()
        assert _status(cli, "sa86-after-abort") == "pending"
        # abort_turn must no longer be a threadpool sync def: _claim_next schedules on the main loop.
        r = cli.post("/api/v1/user/turns/abort", params={"turn_id": pending["turn_id"]})
        assert r.status_code == 200 and r.json()["aborted"] is True
        t0 = time.monotonic()
        _await_terminal(cli, "sa86-after-abort")
        assert time.monotonic() - t0 < 3
        assert "停止后继续" in seen
        assert second["turn_id"] != pending["turn_id"]
        release.set()


def test_abort_of_inflight_turn_claims_next(database: str, tmp_path: Path):
    entered = threading.Event()
    seen: list[str] = []

    async def stream(_system, messages, _tools):
        text = "\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict))
        current = text.split("## 当前用户消息\n", 1)[-1].split("\n")[0]
        seen.append(current)
        if current == "在途":
            entered.set()
            while True:
                await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"收到"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        first = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-inflight", "text": "在途"}).json()
        assert entered.wait(3)
        second = cli.post("/api/v1/user/messages", json={"client_message_id": "sa86-after-inflight", "text": "插话"}).json()
        assert _status(cli, "sa86-after-inflight") == "pending"
        r = cli.post("/api/v1/user/turns/abort", params={"turn_id": first["turn_id"]})
        assert r.status_code == 200
        # The cancelled task's commit_stopped_turn path also claims next; no 15s wait.
        t0 = time.monotonic()
        _await_terminal(cli, "sa86-after-inflight")
        assert time.monotonic() - t0 < 3
        assert "插话" in seen
        assert second["turn_id"] != first["turn_id"]


def _im_message(cli: TestClient, client_id: str, text: str) -> dict[str, Any]:
    return cli.post("/api/v1/user/messages", json={"client_message_id": client_id, "text": text,
                                                   "channel": "wecom", "peer_id": "sa86"}).json()


def test_im_channel_next_turn_keeps_its_own_channel(database: str, tmp_path: Path):
    """Claim-next and the abort route must carry the next turn's own session/channel."""
    entered = threading.Event()
    release = threading.Event()
    seen: list[str] = []

    async def stream(_system, messages, _tools):
        text = "\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict))
        current = text.split("## 当前用户消息\n", 1)[-1].split("\n")[0]
        seen.append(current)
        if current == "IM第一句":
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"ok"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        first = _im_message(cli, "im-a", "IM第一句")
        assert entered.wait(3)
        second = _im_message(cli, "im-b", "IM第二句")
        assert _status_im(cli, "im-b") == "pending"
        release.set()
        t0 = time.monotonic()
        for _ in range(300):
            if _status_im(cli, "im-b") in {"done", "failed", "aborted"}:
                break
            time.sleep(0.01)
        assert time.monotonic() - t0 < 3
        assert seen == ["IM第一句", "IM第二句"]
        # SSE for the IM session must carry the second turn: no silent web-only publish.
        sse = cli.get("/api/v1/user/stream?after=0&channel=wecom&peer_id=sa86&once=1").text
        assert "IM第二句" in sse
        # A later queued turn stopped via the abort route claims the next same-session one.
        third = _im_message(cli, "im-c", "IM第三句")
        fourth = _im_message(cli, "im-d", "IM第四句")
        assert _status_im(cli, "im-c") in {"pending", "processing"}
        assert _status_im(cli, "im-d") in {"pending", "processing"}
        r = cli.post("/api/v1/user/turns/abort", params={"turn_id": third["turn_id"], "channel": "wecom", "peer_id": "sa86"})
        assert r.status_code == 200
        for _ in range(300):
            if _status_im(cli, "im-d") == "done":
                break
            time.sleep(0.01)
        assert "IM第四句" in seen
        assert first["turn_id"] != second["turn_id"] != fourth["turn_id"]
    ledger = Ledger(database)
    try:
        with ledger.readonly() as db:
            rows = db.scalars(select(S.Message).where(S.Message.session_id == "im:wecom:sa86", S.Message.role == "assistant")).all()
        # Depending on timing, the stopped third turn may have reached the model too;
        # what matters is that every reply stays on the IM channel.
        assert 3 <= len(rows) <= 4 and all(r.channel == "wecom" for r in rows)
    finally:
        ledger.dispose()


def _status_im(cli: TestClient, client_id: str) -> str:
    snap = cli.get("/api/v1/user/snapshot", params={"channel": "wecom", "peer_id": "sa86"}).json()
    return next(m["status"] for m in snap["messages"] if m["client_message_id"] == client_id)


# ---------- 3: recover() 不再串行 await 每个 process ----------


def test_recover_schedules_each_turn_without_awaiting_process(database: str, tmp_path: Path):
    ledger = Ledger(database)
    try:
        a = ledger.accept_message("user:primary", "rec-a", "恢复A", channel="web")
        b = ledger.accept_message("im:wecom:r", "rec-b", "恢复B", channel="wecom", peer_id="r")
        assert ledger.recoverable_turns() == [a.turn_id, b.turn_id]
        bus = type("Bus", (), {"publish": lambda *a, **k: None})()
        settings = _settings(database, tmp_path)
        from pivot_app.runner import TurnRunner
        from pivot_app.plugin import PluginRegistry
        runner = TurnRunner(ledger, PluginRegistry([ROOT / "plugins"]), bus, settings)
        processed: list[str] = []
        processed_kwargs: list[str] = []

        async def fake_process(turn_id: str, *, session_id: str = "user:primary", channel: str = "web"):
            processed.append(turn_id)
            processed_kwargs.extend([session_id, channel])
            await asyncio.sleep(0.2)
            return None

        runner.process = fake_process  # type: ignore[method-assign]
        t0 = time.monotonic()
        async def check():
            await runner.recover()
            assert time.monotonic()-t0 < .1
            assert set(runner._active) == {a.turn_id,b.turn_id}
            await asyncio.gather(*runner._active.values())
            assert not runner._active
            assert "im:wecom:r" in processed_kwargs and "wecom" in processed_kwargs
        asyncio.run(check())
    finally:
        ledger.dispose()


# ---------- 4: 投影只看早于当前消息、已结束的消息 ----------


def test_projection_excludes_current_and_later_pending_messages(database: str, tmp_path: Path):
    ledger = Ledger(database)
    try:
        earlier = ledger.accept_message("user:primary", "hist-a", "同样的一句", channel="web")
        first = ledger.claim_turn(earlier.turn_id or "", "owner-1")
        assert first is not None
        ledger.commit_turn(type("Plan", (), {"turn_id": earlier.turn_id, "owner": "owner-1", "attempt": first.attempt,
                                            "reply": "旧回答", "effects": [], "tool_calls": [], "usage": {},
                                            "batch": [], "stopped": False, "failed": False})())
        # Same text twice: identity (id), not text equality, decides what is "earlier".
        current = ledger.accept_message("user:primary", "hist-b", "同样的一句", channel="web")
        later = ledger.accept_message("user:primary", "hist-c", "排队中的后续消息", channel="web")
        claimed_current = ledger.claim_turn(current.turn_id or "", "owner-2")
        assert claimed_current is not None
        p = ledger.project("user:primary", current_text=current.text, current_message_id=current.id)
        assert "排队中的后续消息" not in p.text
        assert p.text.count("user: 同样的一句") == 1  # only the earlier finished one
        assert "user: 排队中的后续消息" not in p.text
        assert "旧回答" in p.text
        # A later queued message that is already processing is also invisible.
        assert later.turn_id is not None
        assert ledger.claim_turn(later.turn_id, "owner-3") is None  # predecessor check keeps serial
    finally:
        ledger.dispose()


def test_runner_projection_does_not_repeat_current_message(database: str, tmp_path: Path):
    seen: list[str] = []

    async def stream(_system, messages, _tools):
        seen.append("\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict)))
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"ok"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "dup-a", "text": "重复文本"})
        _await_terminal(cli, "dup-a")
        cli.post("/api/v1/user/messages", json={"client_message_id": "dup-b", "text": "重复文本"})
        _await_terminal(cli, "dup-b")
    assert len(seen) == 2
    assert seen[0].count("重复文本") == 1  # first turn: only 当前用户消息
    assert seen[1].count("user: 重复文本") == 1  # earlier finished turn, not its own line twice
    assert seen[1].count("重复文本") == 2


# ---------- 5: 预算不足时最新 3 条与上一轮 clarify 问句仍在 ----------


def test_budget_keeps_latest_three_messages_and_last_clarify(database: str, tmp_path: Path):
    ledger = Ledger(database)
    try:
        now = utcnow()
        with ledger._tx() as db:
            db.add(S.Session(session_id="user:primary", channel="web", created_at=now, updated_at=now))
            for i in range(8):
                t = now - timedelta(minutes=20 - i)
                db.add(S.Message(id=f"msg_hist_{i}", session_id="user:primary", channel="web",
                                 client_message_id=f"hist_{i}", role="user", text=f"对话{i}",
                                 blocks=[], status="done", turn_id=f"trn_hist_{i}", created_at=t))
            db.add(S.Message(id="msg_cur", session_id="user:primary", channel="web", client_message_id="cur",
                             role="user", text="现在这句", blocks=[], status="processing", turn_id="trn_cur", created_at=now))
            db.add(S.Gate(id="gat_clarify", session_id="user:primary", kind="clarify", state="open",
                          payload={"question": "上一轮澄清问题?"}, created_at=now - timedelta(minutes=1),
                          expires_at=now + timedelta(hours=1)))
            db.add(S.Task(id="tsk_noise", session_id="user:primary", state="queued", plugin="research",
                          access="readonly", priority=2, goal="很长的活跃任务行" * 30, artifacts=[], iteration=1,
                          created_at=now, updated_at=now))
        p = ledger.project("user:primary", budget=700, current_text="现在这句", current_message_id="msg_cur")
        assert "上一轮 clarify 问句: 上一轮澄清问题?" in p.text
        for i in (5, 6, 7):
            assert f"user: 对话{i}" in p.text
        assert len(p.text) <= 700
        assert len(p.text) <= 700
        system, user = build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=["- research (readonly): 调研"],
                                           preferences={}, projection=p, current_text="现在这句", budget=800)
        assert "上一轮 clarify 问句: 上一轮澄清问题?" in user
        for i in (5, 6, 7):
            assert f"user: 对话{i}" in user
        assert "## 当前用户消息" in user
    finally:
        ledger.dispose()


def test_prompt_trim_keeps_protected_tail_even_with_huge_earlier_sections():
    body = "## 活跃任务\n" + ("任务行 " * 3000) + "\n## 最近已结束任务\n(无)\n## 最近对话\nuser: 老对话\nassistant: 旧回答\nuser: 倒数第三\nuser: 倒数第二\nuser: 最新一条\n上一轮 clarify 问句: 请确认目标?"
    projection = Projection(session_id="user:primary", text=body, active_count=1, done_count=0, message_count=6)
    _system, user = build_router_prompt(agent_dir=ROOT / "agent", catalog_lines=[], preferences={},
                                        projection=projection, current_text="现在呢", budget=1200)
    for phrase in ("user: 倒数第三", "user: 倒数第二", "user: 最新一条", "上一轮 clarify 问句: 请确认目标?"):
        assert phrase in user
    assert "user: 老对话" not in user
    trimmed, evicted = trim_projection(body, 1200)
    assert evicted > 0 and len(trimmed) <= 1200
    assert "user: 最新一条" in trimmed and "上一轮 clarify 问句: 请确认目标?" in trimmed
