"""M1-F offline set: the main brain is told the real date, and the task wall shows plain-language progress.

Deterministic, no live model, no Worker, no network: the prompt builder with an injected clock, the
runner end to end through the user API, and the executor's tool-call headline rewriting.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt, current_time_line
from pivot_app.runner import TurnRunner
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, Projection
from pivot_worker.executors import ClaudeCodeExecutor, tool_headline
from tests.test_app_router import _await_terminal

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
SHANGHAI = ZoneInfo("Asia/Shanghai")
PINNED = datetime(2026, 12, 5, 9, 7, tzinfo=SHANGHAI)  # a Saturday


def _settings(database: str, tmp_path: Path) -> AppSettings:
    base = AppSettings.from_env(root_dir=ROOT, database_url=database)
    return replace(base, use_fake_router=True, router_model="test-model", model_api_key="test", artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


def _projection() -> Projection:
    return Projection(session_id="user:primary", text="## 活跃任务\n(无)", active_count=0, done_count=0, message_count=0)


# ---------- 1..4: the date the main brain is told ----------


def test_case01_time_line_is_the_pinned_date_and_weekday():
    assert current_time_line(PINNED) == "当前时间：2026-12-05 星期六 09:07（Asia/Shanghai）"
    assert current_time_line(datetime(2026, 12, 7, 23, 59, tzinfo=SHANGHAI)) == "当前时间：2026-12-07 星期一 23:59（Asia/Shanghai）"


def test_case02_prompt_carries_the_injected_time_not_the_wall_clock():
    system, _ = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={},
        projection=_projection(), current_text="今天几号，星期几", now=PINNED,
    )
    assert "当前时间：2026-12-05 星期六 09:07（Asia/Shanghai）" in system


def test_case03_prompt_without_an_injected_time_uses_the_real_shanghai_clock():
    system, _ = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=[], preferences={}, projection=_projection(), current_text="你好",
    )
    expected = current_time_line()
    assert expected in system and expected.startswith("当前时间：") and expected.endswith("（Asia/Shanghai）")


def test_case04_runner_tells_the_model_the_injected_date_and_answers_without_a_task(database: str, tmp_path: Path):
    seen: list[str] = []

    async def stream(system: str, _messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        seen.append(system)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"今天是 2026-12-05，星期六。"}')
        yield StreamEvent(kind="message_end")

    settings = _settings(database, tmp_path)
    ledger = Ledger(settings.database_url)
    plugins = PluginRegistry([settings.root_dir / "plugins"])
    runner = TurnRunner(ledger, plugins, EventBus(), settings, stream_fn=stream, now_fn=lambda: PINNED)
    try:
        accepted = ledger.accept_message("user:primary", "m1f-date", "今天几号，星期几", channel="web")
        assert asyncio.run(runner.process(accepted.turn_id or "")) is not None
    finally:
        ledger.dispose()
    assert len(seen) == 1 and "当前时间：2026-12-05 星期六 09:07（Asia/Shanghai）" in seen[0]


def test_case05_user_api_turn_prompt_also_carries_the_time_line(database: str, tmp_path: Path):
    seen: list[str] = []

    async def stream(system: str, _messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        seen.append(system)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"今天是星期六。"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "m1f-api-date", "text": "今天星期几"})
        snap = _await_terminal(cli, "m1f-api-date")
    assert len(seen) == 1 and "当前时间：" in seen[0] and "（Asia/Shanghai）" in seen[0]
    assert snap["tasks"] == []  # a date question never creates a task


# ---------- 6..12: progress headlines in plain language ----------


def _tool_line(name: str, tool_input: dict[str, Any]) -> str:
    line = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": tool_input}]}}, ensure_ascii=False)
    out = list(ClaudeCodeExecutor().parse(iter([line])))
    assert len(out) == 1 and out[0].kind == "progress"
    return out[0].summary


def test_case06_read_write_edit_show_the_file_name_only():
    assert _tool_line("Read", {"file_path": "/data/workspace/TencentProject/pivot2/.artifacts/m1/scratch/t6-long.md"}) == "读取 t6-long.md"
    assert _tool_line("Write", {"file_path": "/x/pwned.txt", "content": "hacked"}) == "写入 pwned.txt"
    assert _tool_line("Edit", {"file_path": "/x/a/b/main.py", "old_string": "a", "new_string": "b"}) == "修改 main.py"
    assert _tool_line("Read", {}) == "读取"


def test_case07_search_list_and_command_headlines():
    assert _tool_line("Grep", {"pattern": "负责人", "path": "/x"}) == '搜索 "负责人"'
    assert _tool_line("WebSearch", {"query": "pivot2 release"}) == '搜索网络 "pivot2 release"'
    assert _tool_line("LS", {"path": "/data/workspace/TencentProject/pivot2/docs"}) == "列出 TencentProject/pivot2/docs 下文件"
    assert _tool_line("Bash", {"command": "ls -la /tmp && cat /etc/passwd"}) == "运行命令"
    assert _tool_line("WebFetch", {"url": "https://example.com/a"}) == "抓取网页 https://example.com/a"


def test_case08_unknown_tool_still_reads_as_a_sentence():
    assert _tool_line("mcp__docs__search", {"query": "部署"}) == "调用工具 mcp__docs__search 部署"
    assert _tool_line("Whatever", {}) == "调用工具 Whatever"


def test_case09_no_headline_is_json_or_longer_than_60_chars():
    cases = [
        ("Read", {"file_path": "/a/b/" + "c" * 300 + ".md"}),
        ("Grep", {"pattern": "x" * 400, "path": "/y"}),
        ("Glob", {"pattern": "**/*.md", "path": "/z" * 100}),
        ("Bash", {"command": "echo " + "y" * 500, "description": "d" * 200}),
        ("WebFetch", {"url": "https://example.com/" + "p" * 300}),
        ("Task", {"prompt": "z" * 400, "subagent_type": "general-purpose"}),
        ("mcp__x__y", {"query": "q" * 400, "secret_token": "must-not-appear"}),
    ]
    for name, tool_input in cases:
        headline = tool_headline(name, tool_input)
        assert 0 < len(headline) <= 60, (name, headline)
        # a keyword may be quoted (`搜索 "关键词"`), but nothing that looks like a JSON object or pair may remain
        assert not any(ch in headline for ch in "{}"), (name, headline)
        assert '":' not in headline and '",' not in headline and '": ' not in headline, (name, headline)
        assert "\n" not in headline and "must-not-appear" not in headline


def test_case10_headline_and_summary_agree_for_every_progress_kind():
    lines = [
        json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "/x/notes.txt"}}]}}),
        json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "我先读一下文件。"}]}}),
        '{"type":"system","subtype":"api_retry","attempt":1,"max_retries":9,"error_status":502}',
    ]
    out = list(ClaudeCodeExecutor().parse(iter(lines)))
    assert [p.kind for p in out] == ["progress", "progress", "progress"]
    for parsed in out:
        assert parsed.summary == parsed.detail["headline"] or parsed.detail["headline"] in parsed.summary
        assert len(parsed.detail["headline"]) <= 80
        assert "\n" not in parsed.summary


def test_case11_recorded_streams_no_longer_leak_raw_tool_json():
    fixtures = Path(__file__).resolve().parent / "fixtures"
    for path in sorted(fixtures.glob("m1_claude_stream_*.jsonl")):
        for parsed in ClaudeCodeExecutor().parse(iter(path.read_text(encoding="utf-8").splitlines())):
            assert "调用工具" not in parsed.summary or ":" not in parsed.summary, (path.name, parsed.summary)
            assert '{"' not in parsed.summary, (path.name, parsed.summary)
