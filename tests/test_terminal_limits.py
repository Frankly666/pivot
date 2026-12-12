"""Walker takeover Phase 1: API/ticket/WS/registry, PTY env and lifecycle."""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text

from pivot_app import AppSettings, create_app
from pivot_app.api.takeover import local_only
from pivot_app.terminals import TerminalRegistry, ticket_hash
from pivot_ledger import Ledger, TaskSpec
from pivot_worker.guardrails import strip_control_plane_secrets
from pivot_worker.procguard import ChildGroupRegistry, ChildRecordStore
from pivot_worker.terminal import TerminalPTY, TerminalManager, build_interactive_cmd, read_session_id, terminal_env
from tests.test_worker import _TestClientAdapter

ROOT = Path(__file__).resolve().parents[1]


from tests.test_walker_takeover import _fixture, _settings, _SAME_ORIGIN

def test_quotas_acks_and_buffer_caps():
    """Finding 6: per-task/per-worker quotas, ack consumption and bounded frame buffers."""
    from pivot_app.terminals import (MAX_FRAMES_IN, MAX_FRAMES_OUT, MAX_SESSIONS_PER_TASK,
                                     MAX_SESSIONS_PER_WORKER)

    reg = TerminalRegistry()
    def new(task="t", worker="w", fencing=1, quotas=True):
        return reg.create(session_id="user:primary", task_id=task, job_id="j", worker_id=worker,
                          access="readonly", readonly_only=True, claude_session_id=None,
                          fencing_token=fencing, now=1000.0, quotas=quotas)
    assert MAX_SESSIONS_PER_TASK == 2 and MAX_SESSIONS_PER_WORKER == 2
    a, b = new()[0], new()[0]  # type: ignore[index]
    assert new() is None  # task + worker quota reached
    assert new(task="t2", worker="w2") is not None  # different task and worker
    # Outbound acks: a frame for a gone session is queued once, and an ack drops
    # the re-delivery of that same frame on a later push.
    gone = {"terminal_id": "trm_gone", "type": "output", "data": "x"}
    reg.push_frames("ghost", [gone], fencing={})
    out = reg.pop_frames_out("ghost")
    assert out and out[0]["type"] == "close" and out[0]["ack"]
    reg.apply_acks("ghost", [{"terminal_id": out[0]["terminal_id"], "ack": out[0]["ack"], "seq": out[0]["seq"]}])
    reg.push_frames("ghost", [gone], fencing={})
    assert reg.pop_frames_out("ghost") == []
    # Key strokes are capped per session.
    for _ in range(MAX_FRAMES_IN + 40):
        reg.accept_input(a, "x")
    assert len(reg.pop_frames_in("w")) <= MAX_FRAMES_IN * 2  # two sessions on worker w
    # Outbound close frames are capped globally for one worker.
    for i in range(MAX_FRAMES_OUT + 40):
        reg.push_frames("flood", [{"terminal_id": f"trm_miss_{i}", "type": "output", "data": "x"}], fencing={})
    assert len(reg.pop_frames_out("flood", limit=MAX_FRAMES_OUT * 2)) <= MAX_FRAMES_OUT


def test_fencing_closes_stale_sessions_on_sync(database: str, tmp_path: Path):
    """Finding 3: session bound to Job fencing; advanced token/job dead drops frames and closes."""
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, sec = _fixture(cli, settings)
        adapter = _TestClientAdapter(cli, worker_id=wid, secret=sec)
        reg: TerminalRegistry = cli.app.state.terminals  # type: ignore[union-attr]
        body = cli.post(f"/api/v1/user/tasks/{tid}/terminals", json={"job_id": jid}, headers=_SAME_ORIGIN).json()
        sess = reg.get(body["terminal_id"])
        assert sess is not None and sess.fencing_token >= 1
        with ledger_tx(cli) as db:
            token = db.execute(text("SELECT fencing_token FROM jobs WHERE id = :j"), {"j": jid}).scalar_one()
        assert sess.fencing_token == token
        url = "/api/v1/worker/terminals/sync"
        def sync(frames_out=None):
            raw = json.dumps({"frames_out": frames_out or [], "acks": []}).encode()
            signed = adapter._signed_headers("POST", url, raw, {"Content-Type": "application/json"})  # noqa: SLF001
            return cli.post(url, content=raw, headers=signed)
        with cli.websocket_connect(body["ws_url"], headers=_SAME_ORIGIN) as ws:
            assert sync([{"terminal_id": body["terminal_id"], "type": "output", "data": "ok"}]).status_code == 200
            assert json.loads(ws.receive_text())["data"] == "ok"
            # A new lease advances fencing: frames are dropped and the PTY is closed.
            with ledger_tx(cli) as db:
                db.execute(text("UPDATE jobs SET fencing_token = fencing_token + 1 WHERE id = :j"), {"j": jid})
            out = sync([{"terminal_id": body["terminal_id"], "type": "output", "data": "stale"}]).json()
            assert "close_terminal" in [c["kind"] for c in out["commands"]]
            assert reg.get(body["terminal_id"]) is None


def ledger_tx(cli: TestClient):
    return cli.app.state.ledger._tx()  # type: ignore[union-attr]  # noqa: SLF001


def test_runtime_pause_and_cancel_close_bypass_pty(database: str, tmp_path: Path):
    """Nice-to-have: runtime pause and cancel_task -> job dead -> sync -> session gone."""
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, sec = _fixture(cli, settings)
        adapter = _TestClientAdapter(cli, worker_id=wid, secret=sec)
        reg: TerminalRegistry = cli.app.state.terminals  # type: ignore[union-attr]
        url = "/api/v1/worker/terminals/sync"
        def sync():
            raw = b'{"frames_out":[],"acks":[]}'
            signed = adapter._signed_headers("POST", url, raw, {"Content-Type": "application/json"})  # noqa: SLF001
            return cli.post(url, content=raw, headers=signed).json()
        for paused in (True, False):
            assert cli.put("/api/v1/user/settings", json={"paused": paused}, headers={"X-Command-Id": f"cmd_{paused}"}).status_code == 200
            body = cli.post(f"/api/v1/user/tasks/{tid}/terminals", json={"job_id": jid}, headers=_SAME_ORIGIN).json()
            if paused:
                # create still works (it is a browser path), but the next worker sync closes it.
                assert "close_terminal" in [c["kind"] for c in sync()["commands"]]
                assert reg.get(body["terminal_id"]) is None
            else:
                sync()
                assert reg.get(body["terminal_id"]) is not None
                # cancel_task -> job dead -> sync -> close_terminal / session gone
                assert cli.post(f"/api/v1/user/tasks/{tid}/cancel", headers={"X-Command-Id": "cmd_cancel"}).status_code == 200
                assert "close_terminal" in [c["kind"] for c in sync()["commands"]]
                assert reg.get(body["terminal_id"]) is None


def test_terminal_explicit_switch_and_owner(database,tmp_path):
    settings = _settings(database,tmp_path)
    for enabled,expected in [(False,404),(True,403)]:
        with TestClient(create_app(replace(settings,terminal_enabled=enabled))) as cli:
            assert cli.get('/api/v1/user/tasks/example/walkers').status_code == expected
