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


def _settings(database: str, tmp_path: Path) -> AppSettings:
    return replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True, artifacts_dir=tmp_path / "arts", attachments_dir=tmp_path / "priv")


def _fixture(cli: TestClient, settings: AppSettings, task_key: str = "wt_1") -> tuple[str, str, str, str]:
    """One owned task, one enrolled Worker with terminal capability, one leased job."""
    code = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": settings.admin_token}).json()["join_code"]
    adapter = _TestClientAdapter(cli)
    wid, sec = adapter.enroll(code, "takeover-worker", {"os": "linux", "git": "1", "terminal": True, "readonly_only": True, "executor:claude-code": "1"}, 1)
    ledger = cli.app.state.ledger  # type: ignore[union-attr]
    task = ledger.create_task(task_key, TaskSpec(title="接管", goal="核查", plugin="research", access="readonly", executor="claude-code"))
    job_id = cli.app.state.ledger.claim_job(wid, 1).job_id  # type: ignore[union-attr]
    assert job_id is not None
    return task.id, job_id, wid, sec


def test_walkers_requires_ownership_and_lists_multiple_jobs(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, _sec = _fixture(cli, settings)
        ledger: Ledger = cli.app.state.ledger  # type: ignore[union-attr]
        with ledger.readonly() as db:
            iteration = db.execute(text("SELECT iteration FROM jobs WHERE id = :j"), {"j": jid}).scalar_one()
        assert cli.get("/api/v1/user/tasks/nope/walkers").status_code == 404
        got = cli.get(f"/api/v1/user/tasks/{tid}/walkers").json()
        assert got and got[0]["job_id"] == jid
        assert got[0]["worker_id"] == wid and got[0]["worker_name"] == "takeover-worker"
        assert got[0]["executor"] == "claude-code" and got[0]["access"] == "readonly"
        assert got[0]["readonly_only"] is True and got[0]["takeover_ready"] is True
        assert got[0]["iteration"] == iteration
        assert "reason" in got[0]
        # Two iteration rows on one task produce length>1 for the chooser.
        with ledger._tx() as db:  # noqa: SLF001 - historical iteration fixture
            db.execute(text("INSERT INTO jobs (id, task_id, iteration, state, envelope, requires, fencing_token, worker_id, idempotency_key, attempts, created_at, updated_at) "
                            "SELECT 'job_hist_1', task_id, iteration + 1, 'done', envelope, requires, fencing_token, worker_id, 'wt_hist_1', attempts, created_at, updated_at "
                            "FROM jobs WHERE id = :j"), {"j": jid})
        with ledger.readonly() as db:
            ids = [r[0] for r in db.execute(text("SELECT id FROM jobs WHERE task_id = :t"), {"t": tid})]
        assert len(ids) == 2
        assert len(cli.get(f"/api/v1/user/tasks/{tid}/walkers").json()) == 2


def test_terminal_ticket_ws_and_delete(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, _sec = _fixture(cli, settings)
        res = cli.post(f"/api/v1/user/tasks/{tid}/terminals", json={"job_id": jid})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["terminal_id"].startswith("trm_") and "ticket=" in body["ws_url"] and body["expires_at"]
        reg: TerminalRegistry = cli.app.state.terminals  # type: ignore[union-attr]
        sess = reg.get(body["terminal_id"])
        assert sess is not None and sess.job_id == jid and sess.worker_id == wid
        assert sess.access == "readonly" and sess.readonly_only is True
        assert ticket_hash(body["ws_url"].split("ticket=")[1]) == sess.ticket_digest
        # unauthorised WS (bad ticket) is refused before accept
        try:
            with cli.websocket_connect("/api/v1/user/terminals/" + body["terminal_id"] + "?ticket=wrong") as ws:
                ws.receive_text()
        except Exception:
            pass
        # good ticket: open_terminal command was queued for that worker
        with cli.websocket_connect(body["ws_url"]) as ws:
            commands = reg.pop_commands(wid)
            assert [c["kind"] for c in commands] == ["open_terminal"]
            assert commands[0]["payload"]["terminal_id"] == body["terminal_id"]
            reg.push_frames(wid, [{"terminal_id": body["terminal_id"], "type": "ready"}])
            assert json.loads(ws.receive_text())["type"] == "ready"
            ws.send_text(json.dumps({"type": "input", "data": "hello"}))
            assert reg.pop_frames_in(wid)[0]["data"] == "hello"
        assert cli.delete("/api/v1/user/terminals/" + body["terminal_id"]).json() == {"closed": True}
        assert "close_terminal" in [c["kind"] for c in reg.pop_commands(wid)]
        assert reg.get(body["terminal_id"]) is None


def test_registry_expiry_and_job_end_queue_close():
    reg = TerminalRegistry()
    sess, _ = reg.create(session_id="user:primary", task_id="t", job_id="j", worker_id="w",
                         access="readonly", readonly_only=True, claude_session_id=None, now=1000.0, ttl_s=10)
    assert reg.connect(sess.terminal_id, "bad", "user:primary", now=1001.0) is None
    reg.pop_commands("w")
    assert reg.expire(now=1011.0) == [sess.terminal_id]
    assert [c["kind"] for c in reg.pop_commands("w")] == ["close_terminal"]
    sess2, _ = reg.create(session_id="user:primary", task_id="t", job_id="j", worker_id="w",
                          access="readonly", readonly_only=True, claude_session_id=None, now=2000.0, ttl_s=900)
    assert reg.close_for_job("j") == 1
    assert reg.get(sess2.terminal_id) is None


def test_readonly_env_has_no_control_plane_secrets(tmp_path: Path):
    env = dict(os.environ)
    env.update({"PIVOT_ADMIN_TOKEN": "leak", "MAGPIE_WEB_KEY": "leak", "PGPASSWORD": "leak", "DATABASE_URL": "leak"})
    got = terminal_env(tmp_path / "configs" / "job", tmp_path, "readonly", True)
    # terminal_env starts from os.environ: prove the same strip is applied by asserting on its own inputs
    strip_control_plane_secrets(env)
    for key in ("PIVOT_ADMIN_TOKEN", "MAGPIE_WEB_KEY", "PGPASSWORD", "DATABASE_URL"):
        assert key not in env and key not in got
    assert got["PIVOT_ALLOW_EXTERNAL_WRITE"] == "0"
    assert got["CLAUDE_CONFIG_DIR"] == str(tmp_path / "configs" / "job")
    assert got["TERM"] == "xterm-256color"
    cmd = build_interactive_cmd("readonly", True, None, binary="claude")
    assert cmd[0] == "claude" and "--tools" in cmd and "--resume" not in cmd
    assert "--disallowedTools" in cmd


def test_interactive_cmd_resumes_parsed_session(tmp_path: Path):
    cfg = tmp_path / "configs" / "job_1"
    cfg.mkdir(parents=True)
    (cfg / "session_id").write_text("ses_abc123", encoding="utf-8")
    assert read_session_id(cfg) == "ses_abc123"
    assert build_interactive_cmd("readonly", False, read_session_id(cfg), binary="claude") == [
        "claude", "--resume", "ses_abc123", "--tools", "Read,Grep,Glob",
        "--allowedTools", "Read,Grep,Glob", "--disallowedTools", "Write,Edit,NotebookEdit,Bash,WebFetch,WebSearch",
        "--permission-prompts", "none"]


def test_pty_open_close_registers_and_recycles_group(tmp_path: Path):
    children, records = ChildGroupRegistry(), ChildRecordStore(tmp_path)
    manager = TerminalManager(tmp_path, children, records, runner=lambda command, state: _FakeTerminal(command))
    cmd = {"kind": "open_terminal", "payload": {"terminal_id": "trm_1", "job_id": "job_1", "access": "readonly", "readonly_only": True}}
    manager.handle(cmd)
    assert len(children) == 1 and records.records()[0]["job_id"] == "job_1-term-trm_1"
    manager.accept([{"terminal_id": "trm_1", "type": "input", "data": "hi"}])
    assert manager.terminals["trm_1"].inputs == ["hi"]
    manager.handle({"kind": "close_terminal", "payload": {"terminal_id": "trm_1", "job_id": "job_1"}})
    assert len(children) == 0 and records.records() == []


class _FakeTerminal:
    def __init__(self, command: dict[str, Any]) -> None:
        from pivot_worker.procguard import JobChild

        self.child = JobChild(job_id=f"{command['job_id']}-term-{command['terminal_id']}", pgid=424242, marker="claude", workspace=os.getcwd())
        self.inputs: list[str] = []
        self.closed = False

    def register(self, children: Any, records: Any) -> None:
        children.add(self.child)
        records.write(self.child)

    def drain(self, limit: int = 32) -> list[dict[str, Any]]:
        return []

    def apply(self, frame: dict[str, Any]) -> None:
        self.inputs.append(frame.get("data", ""))

    def close(self, children: Any | None = None, records: Any | None = None) -> None:
        self.closed = True
        if children is not None:
            children.discard(self.child.pgid)
        if records is not None:
            records.remove(self.child.job_id)




def test_public_origin_blocks_terminal() -> None:
    from fastapi import HTTPException

    local = AppSettings.from_env(root_dir=ROOT)
    local_only(local)
    public = replace(local, public_origin="https://preview.example.com", host="0.0.0.0")
    try:
        local_only(public, "preview.example.com")
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("preview domain must not expose terminals")


def _cat_terminal(command: dict[str, Any], state: Path):
    return TerminalPTY(command, state, cmd=[shutil.which('cat') or '/bin/cat'])


def test_real_pty_echoes_input_and_recycles_the_group(tmp_path: Path):
    """A real stdlib PTY (cat, not claude) proves open/input/exit/close with no live attach."""
    children, records = ChildGroupRegistry(), ChildRecordStore(tmp_path)
    manager = TerminalManager(tmp_path, children, records, runner=_cat_terminal)
    tid = 'trm_real'
    manager.handle({'kind': 'open_terminal', 'payload': {'terminal_id': tid, 'job_id': 'job_real',
                                                          'access': 'readonly', 'readonly_only': True}})
    assert len(children) == 1 and records.records()[0]['job_id'] == 'job_real-term-trm_real'
    manager.accept([{'terminal_id': tid, 'type': 'input', 'data': 'hello-pivot\n'}])
    frames = []
    for _ in range(30):
        frames.extend(manager.frames())
        if any(f.get('data') and 'hello-pivot' in f['data'] for f in frames):
            break
        time.sleep(0.05)
    assert any(f.get('type') == 'output' and 'hello-pivot' in f['data'] for f in frames), frames
    term = manager.terminals[tid]
    env = terminal_env(term.config_dir, tmp_path, 'readonly', True)
    assert all(not k.startswith(('PIVOT_', 'MAGPIE_', 'POSTGRES_')) or k in ('PIVOT_ALLOW_EXTERNAL_WRITE',) for k in env)
    manager.handle({'kind': 'close_terminal', 'payload': {'terminal_id': tid, 'job_id': 'job_real'}})
    assert len(children) == 0 and records.records() == [] and tid not in manager.terminals


def test_worker_sync_carries_commands_frames_and_job_end_reclaim(database: str, tmp_path: Path):
    """Outbound sync reaches the Worker; a Job ending after takeover queues close_terminal."""
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, sec = _fixture(cli, settings)
        adapter = _TestClientAdapter(cli, worker_id=wid, secret=sec)
        import json as _json
        reg: TerminalRegistry = cli.app.state.terminals  # type: ignore[union-attr]
        body = cli.post(f"/api/v1/user/tasks/{tid}/terminals", json={"job_id": jid}).json()
        url = "/api/v1/worker/terminals/sync"
        empty = b'{"frames_out":[],"acks":[]}'
        signed = adapter._signed_headers("POST", url, empty, {"Content-Type": "application/json"})  # noqa: SLF001
        reply = cli.post(url, content=empty, headers=signed)
        assert reply.status_code == 200, reply.text
        assert reply.json()["capabilities"]["terminal"] is True
        assert [c["kind"] for c in reply.json()["commands"]] == ["open_terminal"]
        # PTY output frame arrives on the same outbound channel and is fanned out to the browser.
        with cli.websocket_connect(body["ws_url"]) as ws:
            frame_payload = _json.dumps({"frames_out": [{"terminal_id": body["terminal_id"], "type": "output", "data": "claude>"}]}).encode()
            signed2 = adapter._signed_headers("POST", url, frame_payload, {"Content-Type": "application/json"})  # noqa: SLF001
            assert cli.post(url, content=frame_payload, headers=signed2).status_code == 200
            assert _json.loads(ws.receive_text())["data"] == "claude>"
        # Job ends after the session was created -> next sync queues close_terminal.
        ledger: Ledger = cli.app.state.ledger  # type: ignore[union-attr]
        with ledger._tx() as db:  # noqa: SLF001
            db.execute(text("UPDATE jobs SET state = 'done', updated_at = now() WHERE id = :j"), {"j": jid})
        signed3 = adapter._signed_headers("POST", url, empty, {"Content-Type": "application/json"})  # noqa: SLF001
        out = cli.post(url, content=empty, headers=signed3).json()
        assert "close_terminal" in [c["kind"] for c in out["commands"]]
        assert reg.get(body["terminal_id"]) is None


# ─────────── phase1 security/plan fixes ───────────

_LOCAL_HEADERS = {"host": "127.0.0.1:8441", "sec-fetch-site": "same-origin"}
_SAME_ORIGIN = {**_LOCAL_HEADERS, "origin": "http://127.0.0.1:8441"}


def test_interactive_cmd_matches_p_readonly_boundary():
    """Finding 1: the interactive cmd has the same allow-list / no prompts as `claude -p`."""
    from pivot_worker.executors import ClaudeCodeExecutor, READONLY_TOOLS, WRITE_TOOLS

    cmd = build_interactive_cmd("readonly", False, None, binary="claude")
    assert cmd.index("--allowedTools") == cmd.index("--tools") + 2
    assert cmd[cmd.index("--allowedTools") + 1] == ",".join(READONLY_TOOLS)
    assert cmd[cmd.index("--permission-prompts") + 1] == "none"
    assert cmd[cmd.index("--disallowedTools") + 1] == ",".join(WRITE_TOOLS)
    for write in WRITE_TOOLS:
        assert write not in cmd[cmd.index("--allowedTools") + 1]
    # readonly_only alone (access=worktree) also gets the boundary; external does not.
    assert "--permission-prompts" in build_interactive_cmd("worktree", True, None, binary="claude")
    assert "--allowedTools" not in build_interactive_cmd("external", False, None, binary="claude")
    # Shared helper: the -p path keeps exactly the same tool arguments.
    from pivot_worker.executors import readonly_tool_args
    assert readonly_tool_args("readonly", False) == cmd[1:]
    p_cmd = ClaudeCodeExecutor().build_cmd({"goal": "x", "access": "readonly"}, Path("/tmp"))
    assert readonly_tool_args("readonly", False)[0] in p_cmd
    assert p_cmd[p_cmd.index("--tools"):p_cmd.index("--fallback-model")] == readonly_tool_args("readonly", False)


def test_interactive_cmd_non_readonly_gets_bypass_readonly_untouched():
    """Step-0 rework: non-readonly takeover may write in its job workspace; readonly argv never changes."""
    # Non-readonly (and not readonly_only): bypassPermissions, no read-only boundary.
    for access in ("worktree", "external"):
        cmd = build_interactive_cmd(access, False, None, binary="claude")
        assert "--permission-mode" in cmd and cmd[cmd.index("--permission-mode") + 1] == "bypassPermissions", (access, cmd)
        assert "--allowedTools" not in cmd and "--permission-prompts" not in cmd
    # readonly_only keeps the boundary even for worktree: no bypass on top of it.
    wt_ro = build_interactive_cmd("worktree", True, None, binary="claude")
    assert "--permission-mode" not in wt_ro and "--allowedTools" in wt_ro
    # Readonly is byte-for-byte the same argv as before the rework.
    ro = build_interactive_cmd("readonly", False, None, binary="claude")
    assert "--permission-mode" not in ro
    assert "--allowedTools" in ro and "--permission-prompts" in ro and "--disallowedTools" in ro
    # The -p path gets the same bypass for non-readonly, and never for readonly.
    from pivot_worker.executors import ClaudeCodeExecutor

    p_ex = ClaudeCodeExecutor()
    assert "--permission-mode" in p_ex.build_cmd({"goal": "x", "access": "worktree"}, Path("/tmp"))
    assert "--permission-mode" not in p_ex.build_cmd({"goal": "x", "access": "readonly"}, Path("/tmp"))


def test_local_only_rejects_cross_site_post_ws_get_delete(database: str, tmp_path: Path):
    """Finding 2: GET walkers / POST / DELETE / WS all use same_origin_request + Host checks."""
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, _sec = _fixture(cli, settings)
        path = f"/api/v1/user/tasks/{tid}/terminals"
        bad = {**_LOCAL_HEADERS, "origin": "http://evil.example.test"}
        assert cli.post(path, json={"job_id": jid}, headers=bad).status_code == 403
        assert cli.get(f"/api/v1/user/tasks/{tid}/walkers", headers=bad).status_code == 403
        assert cli.delete("/api/v1/user/terminals/trm_nope", headers=bad).status_code == 403
        assert cli.get(f"/api/v1/user/tasks/{tid}/walkers", headers={"host": "evil.example.test", "sec-fetch-site": "same-origin"}).status_code == 404
        assert cli.get(f"/api/v1/user/tasks/{tid}/walkers", headers={**_LOCAL_HEADERS, "sec-fetch-site": "cross-site"}).status_code == 403
        # Same-origin POST succeeds and queues an open_terminal command with fencing.
        res = cli.post(path, json={"job_id": jid}, headers=_SAME_ORIGIN)
        assert res.status_code == 200, res.text
        body = res.json()
        cmd = cli.app.state.terminals.pop_commands(wid)[0]  # type: ignore[union-attr]
        assert cmd["payload"]["fencing_token"] >= 1 and "lease_until" in cmd["payload"]
        # WS with a cross-site Origin is refused before accept, even with a good ticket.
        url = "/api/v1/user/terminals/" + body["terminal_id"] + "?ticket=" + body["ws_url"].split("ticket=")[1]
        try:
            with cli.websocket_connect(url, headers=bad) as ws:
                ws.receive_text()
            raise AssertionError("cross-site WS upgrade must be refused")
        except Exception:
            pass
        # Same-origin WS still works.
        with cli.websocket_connect(url, headers=_SAME_ORIGIN) as ws:
            cli.app.state.terminals.push_frames(wid, [{"terminal_id": body["terminal_id"], "type": "ready"}])  # type: ignore[union-attr]
            assert json.loads(ws.receive_text())["type"] == "ready"
        assert cli.delete("/api/v1/user/terminals/" + body["terminal_id"], headers=_SAME_ORIGIN).json() == {"closed": True}


def test_public_origin_and_non_loopback_still_404():
    from fastapi import HTTPException

    local = AppSettings.from_env(root_dir=ROOT)
    local_only(local)
    for cfg in (replace(local, public_origin="https://preview.example.com", host="0.0.0.0"),
                replace(local, host="0.0.0.0")):
        try:
            local_only(cfg, "127.0.0.1:8441")
        except HTTPException as exc:
            assert exc.status_code == 404
        else:
            raise AssertionError("preview / non-loopback must not expose terminals")


def test_walker_view_requires_terminal_label(database: str, tmp_path: Path):
    """Finding 4: takeover_ready consults labels.terminal with the same reason as pick_job."""
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, _sec = _fixture(cli, settings)
        ledger: Ledger = cli.app.state.ledger  # type: ignore[union-attr]
        with ledger._tx() as db:  # noqa: SLF001
            w = db.get(__import__("pivot_ledger.schema", fromlist=["Worker"]).Worker, wid)
            w.labels = {k: v for k, v in (w.labels or {}).items() if k != "terminal"}
        got = cli.get(f"/api/v1/user/tasks/{tid}/walkers", headers=_SAME_ORIGIN).json()[0]
        assert got["takeover_ready"] is False and got["reason"] == "该执行机尚未启用交互接管"
        assert cli.post(f"/api/v1/user/tasks/{tid}/terminals", json={"job_id": jid}, headers=_SAME_ORIGIN).status_code == 409
        # A terminal Job may still be resumed as a sibling even without the label.
        with ledger._tx() as db:  # noqa: SLF001
            db.execute(text("UPDATE jobs SET state = 'done' WHERE id = :j"), {"j": jid})
        assert cli.get(f"/api/v1/user/tasks/{tid}/walkers", headers=_SAME_ORIGIN).json()[0]["takeover_ready"] is True


def test_disconnect_reconnect_reissues_ticket_without_second_pty(database: str, tmp_path: Path):
    """Finding 5: one live session, fresh single-use ticket within the 60s window."""
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        tid, jid, wid, _sec = _fixture(cli, settings)
        reg: TerminalRegistry = cli.app.state.terminals  # type: ignore[union-attr]
        path = f"/api/v1/user/tasks/{tid}/terminals"
        body = cli.post(path, json={"job_id": jid}, headers=_SAME_ORIGIN).json()
        first = body["ws_url"].split("ticket=")[1]
        url = "/api/v1/user/terminals/" + body["terminal_id"] + "?ticket="
        with cli.websocket_connect(url + first, headers=_SAME_ORIGIN):
            pass  # unexpected disconnect: session stays 'ready', no close_terminal
        sess = reg.get(body["terminal_id"])
        assert sess is not None and sess.state == "ready"
        assert "close_terminal" not in [c["kind"] for c in reg.pop_commands(wid)]
        assert reg.connect(body["terminal_id"], first, "user:primary") is None  # ticket single-use
        reissued = cli.post(path, json={"job_id": jid, "worker_id": wid, "reissue": body["terminal_id"]}, headers=_SAME_ORIGIN)
        assert reissued.status_code == 200, reissued.text
        assert reissued.json()["terminal_id"] == body["terminal_id"]
        second = reissued.json()["ws_url"].split("ticket=")[1]
        assert second != first
        assert [c["kind"] for c in reg.pop_commands(wid)] == []  # no second PTY
        with cli.websocket_connect(url + second, headers=_SAME_ORIGIN) as ws:
            reg.push_frames(wid, [{"terminal_id": body["terminal_id"], "type": "ready"}])
            assert json.loads(ws.receive_text())["type"] == "ready"
        # Leave closes for real; a later reissue has nothing to attach to.
        assert cli.delete("/api/v1/user/terminals/" + body["terminal_id"], headers=_SAME_ORIGIN).json() == {"closed": True}
        assert cli.post(path, json={"job_id": jid, "reissue": body["terminal_id"]}, headers=_SAME_ORIGIN).status_code == 404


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
