"""ADR-0007 Phase 3: AI chat config inspection, proposal, apply and validation for Worker templates."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_app.daily_config import ProposeInput, _config_snapshot, build_proposal
from pivot_ledger import Ledger, schema as S
from pivot_ledger.worker_templates import get_worker_template
from tests.test_walker_takeover import _settings

API = "/api/v1/user"


def _wait_done(client, path, count=2):
    import time

    for _ in range(150):
        rows = client.get(path).json()
        if len(rows) >= count and all(r["status"] in ("done", "failed", "aborted") for r in rows):
            return rows
        time.sleep(0.02)
    raise AssertionError(rows)


def test_snapshot_includes_worker_templates(database, tmp_path):
    cfg = _settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        ctx = {"ledger": ledger, "settings": cfg, "catalog": None, "plugins": None, "local_worker": None}
        only = _config_snapshot(ctx, "worker_templates")
        assert list(only.keys()) == ["worker_templates"]
        slugs = [item["slug"] for item in only["worker_templates"]]
        assert slugs[:2] == ["coder", "mr-reviewer"]
        full = _config_snapshot(ctx, "all")
        assert "worker_templates" in full
        assert "main_model" in full
    finally:
        ledger.dispose()


def test_plan_rejects_invalid_secret_and_noop_template_proposals(database, tmp_path):
    cfg = _settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        ctx = {"ledger": ledger, "settings": cfg, "catalog": None, "plugins": None, "local_worker": None}
        secret_inp = ProposeInput(
            action="upsert_worker_template",
            slug="bad-sec",
            template={"name": "泄漏", "instructions": "API_KEY=sk-1234567890abcdef1234567890"},
        )
        prop, err = build_proposal(ctx, secret_inp)
        assert prop is None and err and "凭据" in err

        self_review = ProposeInput(
            action="upsert_worker_template",
            slug="self-loop",
            template={
                "name": "自检",
                "instructions": "核对代码。",
                "handoff": {"review_template": "self-loop", "auto_rework_on_findings": True, "max_review_rounds": 2},
            },
        )
        prop, err = build_proposal(ctx, self_review)
        assert prop is None and err and "复核自身" in err

        noop = ProposeInput(action="upsert_worker_template", slug="coder", enabled=True)
        prop, err = build_proposal(ctx, noop)
        assert prop is None and err and "无需变更" in err

        missing = ProposeInput(action="upsert_worker_template", template={"name": "无标识", "instructions": "检查。"})
        prop, err = build_proposal(ctx, missing)
        assert prop is None and err and "slug" in err
    finally:
        ledger.dispose()


def test_agent_proposes_and_applies_custom_and_builtin_templates(database, tmp_path):
    steps = []

    async def stream(_system, messages, tools):
        steps.append([t["name"] for t in tools])
        if len(steps) == 1:
            yield StreamEvent(
                kind="tool_use", tool_call_id="tc_1", tool_name="inspect_pivot_config",
                tool_input={"focus": "worker_templates"},
            )
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        elif len(steps) == 2:
            assert "mr-reviewer" in str(messages[-1])
            yield StreamEvent(
                kind="tool_use", tool_call_id="tc_2", tool_name="propose_config_change",
                tool_input={
                    "action": "upsert_worker_template",
                    "slug": "bug-triage",
                    "reason": "新建只读排障预设",
                    "template": {
                        "name": "Bug 排障",
                        "summary": "只读定位根因",
                        "when_to_use": "需要排查故障日志与定位根因时使用",
                        "instructions": "先阅读日志和相关源码，给出根因和修复方案，不直接改文件。",
                        "access_tier": "readonly",
                        "equipment": [],
                        "inherit_global_auto_attach": False,
                    },
                },
            )
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        elif len(steps) == 3:
            yield StreamEvent(
                kind="tool_use", tool_call_id="tc_3", tool_name="propose_config_change",
                tool_input={
                    "action": "upsert_worker_template",
                    "slug": "coder",
                    "reason": "调整内置写代码模板的默认思考强度",
                    "template": {"effort": "high"},
                },
            )
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="已生成模板变更确认卡，请确认后应用。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    cfg = _settings(database, tmp_path)
    tid = str(uuid.uuid4())
    thread = f"{API}/daily/{tid}"
    app = create_app(cfg, stream_fn=stream)
    seen_runtime = []
    orig_publish = app.state.bus.publish

    def capture_publish(kind, payload, **kw):
        if kind == "runtime" and payload.get("worker_templates_refresh") is True:
            seen_runtime.append(payload)
        return orig_publish(kind, payload, **kw)

    app.state.bus.publish = capture_publish
    with TestClient(app) as client:
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "帮我建个排障模板并把写代码设为 high", "mode": "agent"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        proposals = [b for b in rows[-1]["blocks"] if b.get("kind") == "config_proposal"]
        assert len(proposals) == 2

        for prop in proposals:
            applied = client.post(f"{thread}/proposals/{prop['id']}/apply")
            assert applied.status_code == 200
            assert applied.json()["status"] == "applied"

    assert len(seen_runtime) == 2
    ledger = Ledger(database)
    try:
        with ledger.readonly() as db:
            custom = get_worker_template(db, "bug-triage")
            assert custom is not None and custom["name"] == "Bug 排障" and not custom["builtin"]
            coder = get_worker_template(db, "coder")
            assert coder is not None and coder["builtin"] and coder["customized"] and coder["effort"] == "high"
            assert db.scalar(select(S.Setting).where(S.Setting.namespace == "worker_template", S.Setting.key == "bug-triage")) is not None
    finally:
        ledger.dispose()
