"""Codex-style Daily plan/agent config modes and confirm-before-apply proposals."""
import time
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_ledger import schema as S
from tests.test_walker_takeover import _settings

API = "/api/v1/user"


def _wait_done(client, path, count=2):
    for _ in range(150):
        rows = client.get(path).json()
        if len(rows) >= count and all(r["status"] in ("done", "failed", "aborted") for r in rows):
            return rows
        time.sleep(0.02)
    raise AssertionError(rows)


def test_daily_plan_mode_only_exposes_read_tool_and_never_proposes(database, tmp_path):
    seen_tools = []

    async def stream(_system, messages, tools):
        seen_tools.append([t["name"] for t in tools])
        if len(seen_tools) == 1:
            yield StreamEvent(kind="tool_use", tool_call_id="tc_1", tool_name="inspect_pivot_config", tool_input={"focus": "executors"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            assert "claude-code" in str(messages[-1])
            yield StreamEvent(kind="text_delta", text="已完成只读规划。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    cfg = _settings(database, tmp_path)
    thread = f"{API}/daily/{uuid.uuid4()}"
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "规划执行器配置", "mode": "plan"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        assert seen_tools[0] == ["inspect_pivot_config"]
        blocks = rows[-1]["blocks"]
        assert any(b.get("kind") == "config_trace" for b in blocks)
        assert not any(b.get("kind") == "config_proposal" for b in blocks)
        with client.app.state.ledger.readonly() as db:
            assert not db.scalar(select(S.Task))
            assert not db.scalar(select(S.Job))


def test_daily_agent_mode_proposes_and_applies_only_after_confirm(database, tmp_path):
    seen_tools = []
    round_idx = 0

    async def stream(_system, _messages, tools):
        nonlocal round_idx
        seen_tools.append([t["name"] for t in tools])
        round_idx += 1
        if round_idx == 1:
            yield StreamEvent(kind="tool_use", tool_call_id="tc_i", tool_name="inspect_pivot_config", tool_input={"focus": "all"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        elif round_idx == 2:
            yield StreamEvent(kind="tool_use", tool_call_id="tc_p", tool_name="propose_config_change",
                              tool_input={"action": "update_executor_profile", "executor_class": "claude-code", "effort": "high", "reason": "提高分析深度"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="已生成变更卡，请确认后应用。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    cfg = _settings(database, tmp_path)
    thread = f"{API}/daily/{uuid.uuid4()}"
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        assert client.get(f"{API}/executor-profiles").json()["profiles"]["claude-code"]["effort"] != "high"
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "把 claude-code 思考强度改为 high", "mode": "agent"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        assert set(seen_tools[0]) == {"inspect_pivot_config", "propose_config_change"}
        proposals = [b for b in rows[-1]["blocks"] if b.get("kind") == "config_proposal"]
        assert len(proposals) == 1 and proposals[0]["status"] == "pending"
        pid = proposals[0]["id"]
        assert client.get(f"{API}/executor-profiles").json()["profiles"]["claude-code"]["effort"] != "high"

        applied = client.post(f"{thread}/proposals/{pid}/apply")
        assert applied.status_code == 200 and applied.json()["status"] == "applied"
        assert client.get(f"{API}/executor-profiles").json()["profiles"]["claude-code"]["effort"] == "high"
        again = client.post(f"{thread}/proposals/{pid}/apply")
        assert again.status_code == 200 and again.json()["status"] == "applied"
        assert client.post(f"{thread}/proposals/{pid}/dismiss").status_code == 409
        with client.app.state.ledger.readonly() as db:
            assert not db.scalar(select(S.Task))
            assert not db.scalar(select(S.Job))


def test_daily_agent_dismiss_keeps_state_unchanged(database, tmp_path):
    round_idx = 0

    async def stream(_system, _messages, _tools):
        nonlocal round_idx
        round_idx += 1
        if round_idx == 1:
            yield StreamEvent(kind="tool_use", tool_call_id="tc_p", tool_name="propose_config_change",
                              tool_input={"action": "set_runtime_paused", "paused": True, "reason": "临时暂停"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="请确认是否暂停。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    cfg = _settings(database, tmp_path)
    thread = f"{API}/daily/{uuid.uuid4()}"
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "暂停调度", "mode": "agent"})
        rows = _wait_done(client, thread)
        pid = next(b["id"] for b in rows[-1]["blocks"] if b.get("kind") == "config_proposal")
        dismissed = client.post(f"{thread}/proposals/{pid}/dismiss")
        assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"
        assert client.post(f"{thread}/proposals/{pid}/apply").status_code == 409
        assert client.get(f"{API}/settings").json()["paused"] is False


def test_daily_agent_emits_live_status_and_streams_before_message_end(database, tmp_path):
    round_idx = 0
    seen_before_end = []
    bus_ref = {}

    async def stream(_system, _messages, _tools):
        nonlocal round_idx
        round_idx += 1
        if round_idx == 1:
            yield StreamEvent(kind="thinking_delta", text="先检查当前执行器。")
            yield StreamEvent(kind="tool_use", tool_call_id="tc_live", tool_name="inspect_pivot_config", tool_input={"focus": "executors"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="实时回答片段")
            bus = bus_ref["app"].state.bus
            seen_before_end.extend(ev.event for ev in bus.after(0) if ev.event in {"daily_status", "daily_text"})
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    cfg = _settings(database, tmp_path)
    thread = f"{API}/daily/{uuid.uuid4()}"
    app = create_app(cfg, stream_fn=stream)
    bus_ref["app"] = app
    with TestClient(app) as client:
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "检查执行器", "mode": "agent"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        assert rows[-1]["text"] == "实时回答片段"
        assert "daily_text" in seen_before_end and "daily_status" in seen_before_end
        phases = [ev.data.get("phase") for ev in app.state.bus.after(0) if ev.event == "daily_status"]
        assert "connecting" in phases and "thinking" in phases and "tool_running" in phases and "responding" in phases
        assert any(b.get("kind") == "reasoning" and "先检查当前执行器" in b.get("text", "") for b in rows[-1]["blocks"])


def test_daily_proposal_claim_is_durable_and_preserves_siblings(database):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from types import SimpleNamespace
    import pytest
    from pivot_app import daily_config
    from pivot_app.sse import EventBus
    from pivot_ledger import Ledger, LedgerError
    from pivot_ledger.types import utcnow

    ledger, bus = Ledger(database), EventBus()
    sid = "daily:" + str(uuid.uuid4())
    started, resume = Event(), Event()
    calls = []
    ctx = {"ledger": ledger, "bus": bus}
    blocks = [dict(kind="config_proposal", action="setup_local_worker", id=pid, status="pending",
                   summary="原提议", sha256="test") for pid in ("a", "b", "c")]

    def execute(ctx, block):
        calls.append(block["id"])
        if block["id"] == "c":
            raise TimeoutError("lost setup response")
        started.set()
        assert resume.wait(5)
        return "已接入"

    def apply(pid):
        return daily_config._apply_once(ctx, sid, pid, execute=execute)

    try:
        with ledger._tx() as db:
            db.add(S.Message(id="proposals", role="assistant", session_id=sid, channel="web",
                             client_message_id="agent", status="done", created_at=utcnow(), blocks=blocks))
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(apply, "a")
            try:
                assert started.wait(5)
                with pytest.raises(LedgerError, match="核对"):
                    apply("a")
                with pytest.raises(LedgerError, match="核对"):
                    daily_config.dismiss_proposal(ledger, bus, SimpleNamespace(), sid, "a")
                daily_config.dismiss_proposal(ledger, bus, SimpleNamespace(), sid, "b")
            finally:
                resume.set()
            completed = future.result()
            assert apply("a") == completed
        with pytest.raises(TimeoutError):
            apply("c")
        with pytest.raises(LedgerError, match="核对"):
            apply("c")
        with ledger.readonly() as db:
            stored = db.get(S.Message, "proposals").blocks
        assert [item["status"] for item in stored] == ["applied", "dismissed", "uncertain"]
        assert calls == ["a", "c"] and stored[0]["summary"] == "原提议"
    finally:
        ledger.dispose()
