"""Tests for Codex-grade Daily mode: shell, workspace files, tasks, ACP config, and security boundaries."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import time
import uuid

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_app.daily_codex import (
    ReadFileInput,
    RunCommandInput,
    WriteFileInput,
    _exec_shell,
    _is_forbidden_path,
    _read_file_lines,
    _sanitized_env,
    _write_file_content,
)
from pivot_cloud.routes import browser_route, workbench_route
from tests.test_walker_takeover import _settings

API = "/api/v1/user"


def _wait_done(client, path, count=2):
    rows = []
    for _ in range(180):
        rows = client.get(path).json()
        if len(rows) >= count and all(r["status"] in ("done", "failed", "aborted") for r in rows):
            return rows
        time.sleep(0.02)
    raise AssertionError(rows)


def _tool_stream(calls):
    idx = 0

    async def stream(_system, _messages, _tools):
        nonlocal idx
        idx += 1
        if idx <= len(calls):
            name, payload = calls[idx - 1]
            yield StreamEvent(kind="tool_use", tool_call_id=f"tc_{idx}", tool_name=name, tool_input=payload)
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="Codex 操作已完成。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    return stream


def test_codex_mode_runs_command_files_and_tasks_with_tool_runs_block(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    thread = f"{API}/daily/{uuid.uuid4()}"
    stream = _tool_stream([
        ("write_file", {"path": "notes/brief.md", "content": "Pivot 办公清单\n第一项：部署验证\n", "mode": "overwrite"}),
        ("read_file", {"path": "notes/brief.md", "start_line": 1, "end_line": 10}),
        ("list_files", {"path": "notes"}),
        ("search_files", {"query": "部署验证", "path": "notes"}),
        ("run_command", {"command": "echo hello-codex && cat notes/brief.md"}),
        ("manage_tasks", {"action": "create", "title": "核对部署", "goal": "检查线上状态并汇报"}),
        ("manage_tasks", {"action": "list", "limit": 5}),
    ])
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        res = client.post(thread, json={
            "client_message_id": str(uuid.uuid4()),
            "text": "帮我创建办公清单、运行命令并建一个跟进任务",
            "mode": "codex",
        })
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        assistant = rows[-1]
        assert assistant["text"] == "Codex 操作已完成。"
        runs = [b for b in assistant["blocks"] if b.get("kind") == "tool_runs"]
        assert len(runs) == 1
        items = runs[0]["items"]
        assert [item["kind"] for item in items] == [
            "write_file", "read_file", "list_files", "search", "command", "tasks", "tasks",
        ]
        assert all(item["ok"] for item in items), [(item["kind"], item.get("summary"), item.get("output")) for item in items if not item["ok"]]
        cmd = items[4]
        assert cmd["exit_code"] == 0 and "hello-codex" in cmd["output"]
        assert (tmp_path / "notes" / "brief.md").read_text(encoding="utf-8").startswith("Pivot 办公清单")


def test_codex_mode_proposes_and_applies_acp_executor_config(database, tmp_path):
    cfg = _settings(database, tmp_path)
    thread = f"{API}/daily/{uuid.uuid4()}"
    stream = _tool_stream([
        ("inspect_pivot_config", {"focus": "executors"}),
        ("propose_config_change", {
            "action": "update_executor_profile",
            "executor_class": "gemini",
            "effort": "high",
            "reason": "提升 Gemini ACP 推理质量",
        }),
    ])
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        res = client.post(thread, json={
            "client_message_id": str(uuid.uuid4()),
            "text": "把 gemini 思考强度改为 high",
            "mode": "codex",
        })
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        blocks = rows[-1]["blocks"]
        assert any(b.get("kind") == "config_trace" for b in blocks)
        proposal = next(b for b in blocks if b.get("kind") == "config_proposal")
        applied = client.post(f"{thread}/proposals/{proposal['id']}/apply")
        assert applied.status_code == 200 and applied.json()["status"] == "applied"
        profiles = client.get(f"{API}/executor-profiles?include_acp=1").json()["profiles"]
        assert profiles["gemini"]["effort"] == "high"


def test_codex_security_boundaries_and_sanitized_env(tmp_path):
    ok_rm, code_rm, _, msg_rm = _exec_shell(tmp_path, RunCommandInput(command="rm -rf /"), asyncio.Event())
    assert not ok_rm and code_rm is None and "拦截" in msg_rm
    ok_key, _, _, msg_key = _exec_shell(tmp_path, RunCommandInput(command="cat /srv/pivot-prod/state/owner.key"), asyncio.Event())
    assert not ok_key and "拦截" in msg_key
    assert _is_forbidden_path(tmp_path / "owner.key")
    assert _is_forbidden_path(tmp_path / "state" / "postgres.key")
    try:
        _write_file_content(tmp_path, WriteFileInput(path="../outside.txt", content="nope"))
        raise AssertionError("expected workspace escape rejection")
    except ValueError:
        pass
    try:
        _read_file_lines(tmp_path, ReadFileInput(path="/srv/pivot-prod/state/owner.key"))
        raise AssertionError("expected forbidden read rejection")
    except ValueError:
        pass
    env = _sanitized_env(tmp_path)
    assert not any(k.startswith("PIVOT_") and k != "PIVOT_WORKSPACE" for k in env)
    assert env["HOME"] == str(tmp_path)


def test_codex_overflow_gracefully_finalizes_and_strips_pre_tool_filler(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    thread = f"{API}/daily/{uuid.uuid4()}"
    calls = 0

    async def stream(_system, _messages, tools):
        nonlocal calls
        calls += 1
        if not tools:
            yield StreamEvent(kind="text_delta", text="已根据执行记录汇总变更建议。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")
            return
        if calls == 1:
            yield StreamEvent(kind="text_delta", text="I'll inspect the config first")
            yield StreamEvent(kind="tool_use", tool_call_id="tc_1", tool_name="inspect_pivot_config", tool_input={"focus": "executors"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        elif calls == 2:
            yield StreamEvent(kind="tool_use", tool_call_id="tc_2", tool_name="propose_config_change", tool_input={
                "action": "update_executor_profile",
                "executor_class": "claude-code",
                "effort": "high",
                "reason": "提高分析质量",
            })
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="tool_use", tool_call_id=f"tc_{calls}", tool_name="list_files", tool_input={"path": "."})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")

    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        res = client.post(thread, json={
            "client_message_id": str(uuid.uuid4()),
            "text": "优化 claude-code 配置",
            "mode": "codex",
        })
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        user_row, assistant = rows[0], rows[-1]
        assert user_row["status"] == "done" and assistant["status"] == "done"
        assert "I'll inspect" not in assistant["text"]
        assert "已根据执行记录汇总变更建议" in assistant["text"]
        kinds = [b.get("kind") for b in assistant["blocks"]]
        assert "turn_meta" in kinds and "tool_runs" in kinds and "config_trace" in kinds and "config_proposal" in kinds
        meta = next(b for b in assistant["blocks"] if b.get("kind") == "turn_meta")
        assert isinstance(meta.get("worked_seconds"), int) and meta["worked_seconds"] >= 0


def test_cloud_routes_allow_daily_write_only_on_owner_workbench():
    tid = str(uuid.uuid4())
    for path in (f"/api/v1/user/daily/{tid}", f"/api/v1/user/daily/{tid}/stop", f"/api/v1/user/daily/{tid}/attachments"):
        assert workbench_route("POST", path) is True
        assert browser_route("POST", path) is False


def test_codex_parallel_six_tool_batch_and_batch_limit_recovery(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    thread_ok = f"{API}/daily/{uuid.uuid4()}"
    calls = 0

    async def six_parallel(_system, _messages, _tools):
        nonlocal calls
        calls += 1
        if calls == 1:
            for i in range(6):
                yield StreamEvent(kind="tool_use", tool_call_id=f"p_{i}", tool_name="inspect_pivot_config", tool_input={"focus": "all"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="已并发完成 6 项检查。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(cfg, stream_fn=six_parallel)) as client:
        res = client.post(thread_ok, json={"client_message_id": str(uuid.uuid4()), "text": "一键检查", "mode": "codex"})
        assert res.status_code == 200
        rows = _wait_done(client, thread_ok)
        assert rows[-1]["status"] == "done" and rows[-1]["text"] == "已并发完成 6 项检查。"

    thread_cap = f"{API}/daily/{uuid.uuid4()}"
    cap_calls = 0

    async def overflow_batch(_system, _messages, tools):
        nonlocal cap_calls
        cap_calls += 1
        if not tools:
            yield StreamEvent(kind="text_delta", text="已收束并汇总检查结果。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")
            return
        for i in range(25):
            yield StreamEvent(kind="tool_use", tool_call_id=f"b_{i}", tool_name="inspect_pivot_config", tool_input={"focus": "all"})
        yield StreamEvent(kind="message_end", stop_reason="tool_use")

    with TestClient(create_app(cfg, stream_fn=overflow_batch)) as client:
        res = client.post(thread_cap, json={"client_message_id": str(uuid.uuid4()), "text": "一键检查", "mode": "codex"})
        assert res.status_code == 200
        rows = _wait_done(client, thread_cap)
        assert rows[0]["status"] == "done" and rows[-1]["status"] == "done"
        assert "tool_batch_limit" not in rows[-1]["text"]
        assert "已收束并汇总检查结果" in rows[-1]["text"]


def test_codex_commits_env_block_source_code_and_large_outputs_with_redaction(database, tmp_path):
    from pivot_app.daily_codex import _clip

    assert len(_clip("x" * 5000, 4000)) <= 4000
    assert len(_clip("x" * 500, 20)) <= 20

    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    (tmp_path / "demo.py").write_text("import os\ndef demo():\n    return 42\n", encoding="utf-8")

    # 1. Multi-line env block + secret token + python source file + large output
    thread = f"{API}/daily/{uuid.uuid4()}"
    calls = 0

    async def env_and_code_stream(_system, _messages, _tools):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield StreamEvent(kind="tool_use", tool_call_id="e1", tool_name="run_command", tool_input={
                "command": "printf 'NAME=TencentOS\\nVERSION=4\\nID=tencentos\\nAPI_SECRET_KEY=sk-1234567890abcdef1234\\n'"
            })
            yield StreamEvent(kind="tool_use", tool_call_id="e2", tool_name="read_file", tool_input={"path": "demo.py"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        elif calls == 2:
            for i in range(8):
                yield StreamEvent(kind="tool_use", tool_call_id=f"big_{i}", tool_name="run_command", tool_input={
                    "command": f"python3 -c \"print('LINE_{i}_' + 'a'*3800)\""
                })
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="检查完成：\n```python\nimport os\ndef demo():\n    return 42\n```")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(cfg, stream_fn=env_and_code_stream)) as client:
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "检查系统信息与代码", "mode": "codex"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        user_row, assistant = rows[0], rows[-1]
        assert user_row["status"] == "done" and assistant["status"] == "done"
        assert "def demo():" in assistant["text"]
        runs = next(b for b in assistant["blocks"] if b.get("kind") == "tool_runs")["items"]
        env_run = next(r for r in runs if "NAME=TencentOS" in r.get("command", ""))
        assert "NAME=TencentOS" in env_run["output"]
        assert "sk-1234567890abcdef1234" not in env_run["output"]
        assert "[REDACTED]" in env_run["output"]
        read_run = next(r for r in runs if r.get("kind") == "read_file")
        assert read_run["ok"] is True


def test_codex_timeout_preserves_partial_tool_runs_and_daily_copy(database, tmp_path):
    import logging
    from pivot_app.runner_helpers import apply_turn_exception
    from pivot_ledger.turn_commit import TurnCommit

    plan = TurnCommit("trn_t", "own", 1, "")
    apply_turn_exception(plan, "trn_t", TimeoutError(), logging.getLogger("test"), daily=True)
    assert plan.failed and plan.failure_kind == "timeout"
    assert "未丢失" in plan.reply and "本回合未创建任务" not in plan.reply

    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    thread = f"{API}/daily/{uuid.uuid4()}"
    step = 0

    async def timeout_after_tool(_system, _messages, _tools):
        nonlocal step
        step += 1
        if step == 1:
            yield StreamEvent(kind="tool_use", tool_call_id="c1", tool_name="run_command", tool_input={"command": "echo partial-ok"})
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        elif step == 2:
            yield StreamEvent(kind="error", error="APITimeoutError")
        else:
            yield StreamEvent(kind="text_delta", text="已保留诊断结果：partial-ok。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(cfg, stream_fn=timeout_after_tool)) as client:
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "检查并配置 pi", "mode": "codex"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        assistant = rows[-1]
        assert assistant["status"] == "done" and "partial-ok" in assistant["text"]
        runs = next(b for b in assistant["blocks"] if b.get("kind") == "tool_runs")["items"]
        assert runs[0]["ok"] is True and "partial-ok" in runs[0]["output"]


def test_daily_thread_rename_pin_archive_and_delete(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    tid = str(uuid.uuid4())
    thread = f"{API}/daily/{tid}"

    async def echo(_system, _messages, _tools):
        yield StreamEvent(kind="text_delta", text="收到。")
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(cfg, stream_fn=echo)) as client:
        assert client.put(f"{API}/daily/{uuid.uuid4()}", json={"title": "x"}).status_code == 404
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "初始问题", "mode": "chat"})
        assert res.status_code == 200
        _wait_done(client, thread)

        meta = client.put(thread, json={"title": "自定义标题", "pinned": True})
        assert meta.status_code == 200
        assert meta.json()["title"] == "自定义标题"
        assert meta.json()["pinned"] is True and meta.json()["archived"] is False

        listed = client.get(f"{API}/daily").json()
        assert listed[0]["id"] == tid and listed[0]["title"] == "自定义标题" and listed[0]["pinned"] is True

        arch = client.put(thread, json={"archived": True})
        assert arch.status_code == 200 and arch.json()["archived"] is True and arch.json()["pinned"] is False

        restored = client.put(thread, json={"archived": False})
        assert restored.status_code == 200 and restored.json()["archived"] is False

        deleted = client.delete(thread)
        assert deleted.status_code == 200 and deleted.json() == {"id": tid, "deleted": True}
        assert all(item["id"] != tid for item in client.get(f"{API}/daily").json())


def test_daily_attachment_preview_and_rewind_on_edit(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    tid = str(uuid.uuid4())
    other_tid = str(uuid.uuid4())
    thread = f"{API}/daily/{tid}"
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    replies = []

    async def reply(_system, messages, _tools):
        replies.append(messages[-1]["content"] if messages else "")
        yield StreamEvent(kind="text_delta", text=f"回答 #{len(replies)}")
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(cfg, stream_fn=reply)) as client:
        up = client.post(f"{thread}/attachments", content=png, headers={"X-Attachment-Name": "shot.png"})
        assert up.status_code == 200
        handle = up.json()["handle"]

        ok = client.get(f"{API}/attachments/{handle}?thread={tid}")
        assert ok.status_code == 200 and ok.content == png and ok.headers["content-type"] == "image/png"
        assert client.get(f"{API}/attachments/{handle}?thread={other_tid}").status_code == 404
        assert client.get(f"{API}/attachments/{handle}").status_code == 404

        txt_up = client.post(f"{thread}/attachments", content=b"hello-rewind", headers={"X-Attachment-Name": "note.txt"})
        assert txt_up.status_code == 200
        txt_handle = txt_up.json()["handle"]

        m1 = client.post(thread, json={
            "client_message_id": str(uuid.uuid4()),
            "text": "第一问",
            "attachments": [{"handle": txt_handle}],
            "mode": "chat",
        })
        assert m1.status_code == 200
        first_id = m1.json()["id"]
        _wait_done(client, thread)

        m2 = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "第二问", "mode": "chat"})
        assert m2.status_code == 200
        _wait_done(client, thread)
        assert len(client.get(thread).json()) == 4

        edit_cid = str(uuid.uuid4())
        edited = client.post(thread, json={
            "client_message_id": edit_cid,
            "text": "第一问（已修改）",
            "attachments": [{"handle": txt_handle}],
            "mode": "chat",
            "replace_from_message_id": first_id,
        })
        assert edited.status_code == 200
        rows = _wait_done(client, thread)
        assert len(rows) == 2
        assert rows[0]["text"] == "第一问（已修改）"
        assert rows[0]["blocks"][0]["items"][0]["handle"] == txt_handle
        assert rows[1]["status"] == "done" and "回答 #3" in rows[1]["text"]

        dup = client.post(thread, json={
            "client_message_id": edit_cid,
            "text": "第一问（已修改）",
            "attachments": [{"handle": txt_handle}],
            "mode": "chat",
            "replace_from_message_id": first_id,
        })
        assert dup.status_code == 200 and dup.json()["id"] == edited.json()["id"]
        assert len(client.get(thread).json()) == 2


