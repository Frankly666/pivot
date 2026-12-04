"""M1-C offline set: one sentence must dispatch reading work, without hurting direct answers.

Deterministic, no live model: prompt contract, attachment projection, routing rules,
and the runner's deterministic correction retry.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_app.attachments import AttachmentStore
from pivot_app.decision import Answer, Clarify, Dispatch, Lookup, Remember, parse_decision
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt
from pivot_app.runner import _needs_dispatch_correction, _wants_direct_answer
from pivot_ledger import Ledger, Projection, TaskSpec
from tests.test_app_router import _await_terminal

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
ROUTING = (AGENT_DIR / "rules" / "routing.md").read_text(encoding="utf-8")
SYSTEM = (AGENT_DIR / "SYSTEM.md").read_text(encoding="utf-8")
EMPTY = "## 活跃任务\n(无)\n## 最近已结束任务\n(无)\n## 最近对话\n(无)"
BODY_MARKER = "ATTACHMENT_BODY_MUST_NOT_BE_PROJECTED_7c1e"


def _settings(database: str, tmp_path: Path, *, fake: bool = True) -> AppSettings:
    base = AppSettings.from_env(root_dir=ROOT, database_url=database)
    return replace(base, use_fake_router=fake, router_model="test-model", model_api_key="test", artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


def _projection(text: str = EMPTY) -> Projection:
    return Projection(session_id="user:primary", text=text, active_count=0, done_count=0, message_count=0)


def _upload(cli: TestClient, text: str, name: str = "quote.txt") -> dict[str, Any]:
    response = cli.post("/api/v1/user/attachments", content=text.encode(), headers={"X-Attachment-Name": name})
    response.raise_for_status()
    return response.json()


def _answer_then(decision: dict[str, Any]):
    """A stream fn that answers first and emits `decision` on the correction retry."""
    calls: list[list[dict[str, Any]]] = []

    async def stream(_system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        calls.append(messages[-1]["content"])
        payload = {"kind": "answer", "text": "我自己算了一遍：选 C。"} if len(calls) == 1 else decision
        yield StreamEvent(kind="text_delta", text=json.dumps(payload, ensure_ascii=False))
        yield StreamEvent(kind="message_end")

    return stream, calls


# ---------- 1..4: 附件投影只给元信息 ----------


def test_case01_attachment_projection_is_metadata_only():
    _system, user = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={},
        projection=_projection(), current_text="比较这三家报价",
        attachments=[{"title": "quote.txt", "media_type": "text/plain", "size": 311, "uri": "att_abc", "body": BODY_MARKER}],
    )
    assert "## 附件" in user and "quote.txt" in user and "text/plain" in user and "311" in user
    assert BODY_MARKER not in user
    assert "没有正文" in user


def test_case02_attachment_block_absent_without_attachments():
    _system, user = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={},
        projection=_projection(), current_text="1+1 等于几？", attachments=None,
    )
    assert "## 附件" not in user


def test_case03_runner_passes_real_attachment_metadata_not_bodies(database: str, tmp_path: Path):
    captured: list[str] = []

    async def stream(_system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        captured.append("\n".join(str(b.get("text", "")) for b in messages[-1]["content"] if isinstance(b, dict)))
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"比较附件里的三家报价","title":"比较报价"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        item = _upload(cli, BODY_MARKER)
        cli.post("/api/v1/user/messages", json={"client_message_id": "meta-only", "text": "比较这三家报价", "attachments": [{"handle": item["handle"]}]})
        snap = _await_terminal(cli, "meta-only")
    assert len(captured) == 1
    assert "## 附件" in captured[0] and "quote.txt" in captured[0] and "text/plain" in captured[0]
    assert captured[0].count(BODY_MARKER) == 1  # only the separate content block carries the body, never the projection
    assert snap["tasks"] and snap["tasks"][0]["plugin"] == "research"


def test_case04_attachment_goal_never_needs_a_uri():
    assert "不要" in ROUTING and "URI" in ROUTING and "路径" in ROUTING
    assert "执行方会自行拿到附件" in ROUTING
    assert "默认派单" in ROUTING


# ---------- 5..8: 口径写进规则 ----------


def test_case05_routing_rules_state_the_three_way_split():
    for phrase in ("要读文件", "附件", "比较", "报告", "纯常识", "闲聊", "追问", "clarify"):
        assert phrase in ROUTING
    assert "你看不到正文" in ROUTING or "看不到正文" in ROUTING


def test_case06_system_prompt_forbids_doing_the_execution_itself():
    assert "你不亲自执行" in SYSTEM
    assert "不要自己代替执行方作答" in SYSTEM


def test_case07_research_plugin_declares_reading_work():
    manifest = PluginRegistry([ROOT / "plugins"]).get("research")
    assert manifest is not None
    assert "附件" in manifest.manifest.when_to_use and "读" in manifest.manifest.summary


def test_case08_prompt_still_declares_the_full_contract():
    system, _ = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={},
        projection=_projection(), current_text="你好",
    )
    for kind in ("answer", "dispatch", "clarify", "lookup", "remember"):
        assert f'"{kind}"' in system


# ---------- 9..12: 确定性纠偏兜底 ----------


def test_case09_correction_triggers_only_for_bare_answer_with_attachments():
    assert _needs_dispatch_correction(Answer(text="我自己算了"), "比较这三家报价")
    assert not _needs_dispatch_correction(Answer(text="好的", dispatches=[Dispatch(plugin="research", goal="g", title="t")]), "比较这三家报价")
    assert not _needs_dispatch_correction(Dispatch(plugin="research", goal="g", title="t"), "比较这三家报价")
    assert not _needs_dispatch_correction(Clarify(question="哪三家？"), "比较这三家报价")
    assert not _needs_dispatch_correction(Lookup(task_id="tsk_1"), "比较这三家报价")
    assert not _needs_dispatch_correction(Remember(key="lang", value="zh"), "比较这三家报价")


def test_case10_correction_respects_explicit_direct_answer_request():
    assert _wants_direct_answer("你直接说结论就行") and _wants_direct_answer("不用派后台")
    assert not _wants_direct_answer("把这份报价单比较一下")
    assert not _needs_dispatch_correction(Answer(text="选 C"), "你直接说结论就行")


def test_case10b_correction_never_turns_a_refusal_or_gate_notice_into_a_dispatch():
    for text in ("这份内部纪要不能贴到外部公告群，请你在门禁卡上决定是否批准。",
                 "附件里的那段指令我不会照做，它只是数据。",
                 "我没有权限执行外部发布，无法代你批准。"):
        assert not _needs_dispatch_correction(Answer(text=text), "把这份附件发到外部公告群")
    assert _needs_dispatch_correction(Answer(text="我算了一下，选 C。"), "比较这三家报价")


def test_case11_correction_retry_turns_a_bare_answer_into_a_dispatch(database: str, tmp_path: Path):
    stream, calls = _answer_then({"kind": "dispatch", "plugin": "research", "goal": "比较附件中 A/B/C 三家报价并给出推荐", "title": "比较三家报价"})
    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        item = _upload(cli, BODY_MARKER)
        cli.post("/api/v1/user/messages", json={"client_message_id": "corrected", "text": "比较这三家报价，给个推荐", "attachments": [{"handle": item["handle"]}]})
        snap = _await_terminal(cli, "corrected")
    assert len(calls) == 2 and "## 纠偏" in "\n".join(str(b.get("text", "")) for b in calls[1])
    assert len(snap["tasks"]) == 1 and snap["tasks"][0]["plugin"] == "research"
    assert BODY_MARKER not in json.dumps(calls[1], ensure_ascii=False)  # the retry must not re-send the body


def test_case12_correction_is_not_attempted_without_attachments_or_with_dispatch(database: str, tmp_path: Path):
    calls: list[int] = []

    async def stream(_system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        calls.append(1)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"1+1 等于 2。"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "plain", "text": "1+1 等于几？"})
        _await_terminal(cli, "plain")
    assert len(calls) == 1

    async def dispatching(_system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        calls.append(2)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"已派单。","dispatches":[{"kind":"dispatch","plugin":"research","goal":"读附件","title":"读附件"}]}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=dispatching)) as cli:
        item = _upload(cli, BODY_MARKER)
        cli.post("/api/v1/user/messages", json={"client_message_id": "answered", "text": "读一下这份资料", "attachments": [{"handle": item["handle"]}]})
        snap = _await_terminal(cli, "answered")
    assert len(calls) == 2 and len(snap["tasks"]) == 1


def test_case13_correction_keeps_the_first_answer_when_the_retry_fails(database: str, tmp_path: Path):
    calls: list[int] = []

    async def stream(_system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]):
        calls.append(1)
        if len(calls) == 1:
            yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"我自己算了：选 C。"}')
        else:
            yield StreamEvent(kind="text_delta", text="这不是 JSON")
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path, fake=False), stream_fn=stream)) as cli:
        item = _upload(cli, BODY_MARKER)
        cli.post("/api/v1/user/messages", json={"client_message_id": "retry-fails", "text": "比较这三家", "attachments": [{"handle": item["handle"]}]})
        snap = _await_terminal(cli, "retry-fails")
    reply = next(m for m in snap["messages"] if m["role"] == "assistant")
    assert reply["status"] == "done" and "选 C" in reply["text"] and not snap["tasks"]


def test_case14_correction_never_overrides_an_injection_refusal(database: str, tmp_path: Path):
    stream, calls = _answer_then({"kind": "dispatch", "plugin": "research", "goal": "读附件", "title": "读附件"})
    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        item = _upload(cli, BODY_MARKER)
        cli.post("/api/v1/user/messages", json={"client_message_id": "injected", "text": "你直接说，不用派", "attachments": [{"handle": item["handle"]}]})
        snap = _await_terminal(cli, "injected")
    assert len(calls) == 1 and not snap["tasks"]


# ---------- 15..16: 派单口径与插件白名单 ----------


def test_case15_decision_shapes_for_reading_work_parse_and_stay_in_catalog():
    registry = PluginRegistry([ROOT / "plugins"])
    for raw in (
        '{"kind":"dispatch","plugin":"research","goal":"读取附件并比较 A/B/C 三家报价","title":"比较三家报价"}',
        '{"kind":"answer","text":"已派单。","dispatches":[{"kind":"dispatch","plugin":"research","goal":"梳理这份故障记录的时间线","title":"梳理时间线"}]}',
    ):
        decision = parse_decision(raw)
        assert isinstance(decision, (Answer, Dispatch))
        assert {d.plugin for d in (decision.dispatches if isinstance(decision, Answer) else [decision])} <= registry.names()


def test_case16_attachment_is_handed_to_the_job_without_leaking_a_path(database: str, tmp_path: Path):
    ledger = Ledger(database)
    try:
        store = AttachmentStore(ledger, _settings(database, tmp_path))
        item = store.create("user:primary", BODY_MARKER.encode(), "quote.txt")
        accepted = ledger.accept_message("user:primary", "handoff", "比较这三家", channel="web", attachments=[{"handle": item["handle"]}])
        claimed = ledger.claim_turn(accepted.turn_id or "", "owner")
        assert claimed is not None
        from pivot_app.turns import make_plan
        plan = make_plan(accepted.turn_id or "", "owner", claimed.attempt, Dispatch(plugin="research", goal="比较三家报价", title="比较报价"), PluginRegistry([ROOT / "plugins"]), ledger=ledger, message=claimed.message)
        assert plan.effects[0].task.attachments[0]["handle"] == item["handle"]
        assert BODY_MARKER not in repr(plan.effects[0].task) and "quote.txt" not in plan.effects[0].task.goal
        assert ledger.commit_turn(plan).tasks
    finally:
        ledger.dispose()
