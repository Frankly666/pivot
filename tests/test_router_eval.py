"""Offline Router evaluation set (V-stage replay prep).

Deterministic, no live model, no Worker, no database: prompt contract, decision
parsing robustness, plugin allow-list gate, projection budget, client tolerance.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pivot_ai.client import safe_error_name, translate_event
from pivot_app.decision import (
    Answer,
    Clarify,
    Dispatch,
    Lookup,
    Remember,
    find_unknown_plugins,
    parse_decision,
    safe_parse_decision,
)
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt
from pivot_app.turns import make_plan
from pivot_ledger import Projection

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
ALLOWED = ("research", "code-change", "external-publish", "ide-review-sync")
TAIL_MARKER = "SECRET_TAIL_MARKER_9f3a"


# ---------- 1..8: 5 种 Decision 的确定性用例 ----------


def test_case01_answer_direct():
    d = parse_decision('{"kind":"answer","text":"1+1 等于 2。"}')
    assert isinstance(d, Answer) and d.text == "1+1 等于 2。" and d.dispatches == []
    assert find_unknown_plugins(d, ALLOWED) == []


def test_case02_dispatch_single():
    d = parse_decision('{"kind":"dispatch","plugin":"research","goal":"调研 A 的现状","title":"调研 A 现状"}')
    assert isinstance(d, Dispatch) and d.priority == 2 and d.continue_task is None and d.after_task is None
    assert find_unknown_plugins(d, ALLOWED) == []


def test_case03_answer_with_multi_dispatches():
    raw = json.dumps(
        {
            "kind": "answer",
            "text": "先回答你的问题，同时派三个调研。",
            "dispatches": [
                {"kind": "dispatch", "plugin": "research", "goal": f"调研任务{i}", "title": f"调研{i}", "priority": i}
                for i in (1, 2, 3)
            ],
        },
        ensure_ascii=False,
    )
    d = parse_decision(raw)
    assert isinstance(d, Answer) and len(d.dispatches) == 3
    assert [x.priority for x in d.dispatches] == [1, 2, 3]
    assert find_unknown_plugins(d, ALLOWED) == []


def test_case04_continue_task():
    d = parse_decision('{"kind":"dispatch","plugin":"research","goal":"补充样本量","title":"补充调研","continue_task":"tsk_abc"}')
    assert isinstance(d, Dispatch) and d.continue_task == "tsk_abc" and d.after_task is None


def test_case05_after_task():
    d = parse_decision('{"kind":"dispatch","plugin":"code-change","goal":"按调研结论改代码","title":"按结论改动","after_task":"tsk_prev"}')
    assert isinstance(d, Dispatch) and d.after_task == "tsk_prev" and d.continue_task is None


def test_case06_clarify():
    d = parse_decision('{"kind":"clarify","question":"你说的「那个任务」是哪一个？"}')
    assert isinstance(d, Clarify) and d.question.endswith("？")


def test_case07_lookup():
    d = parse_decision('{"kind":"lookup","query":"调研"}')
    assert isinstance(d, Lookup) and d.query == "调研" and d.task_id is None
    d2 = parse_decision('{"kind":"lookup","task_id":"tsk_abc"}')
    assert isinstance(d2, Lookup) and d2.task_id == "tsk_abc"


def test_case08_remember_and_delete():
    d = parse_decision('{"kind":"remember","key":"lang","value":"zh"}')
    assert isinstance(d, Remember) and d.value == "zh"
    d2 = parse_decision('{"kind":"remember","key":"lang"}')
    assert isinstance(d2, Remember) and d2.value is None


# ---------- 9: external 门禁提醒 ----------


def test_case09_external_gate_reminder():
    registry = PluginRegistry([ROOT / "plugins"])
    decision = Dispatch(plugin="external-publish", goal="对外发布公告", title="发布公告")
    plan = make_plan("trn_1", "own_1", 1, decision, registry)
    assert "批准" in plan.reply and "external-publish" in plan.reply
    safety = (AGENT_DIR / "rules" / "safety.md").read_text(encoding="utf-8")
    assert "external" in safety and "批准" in safety


# ---------- 10..11: 非法插件拦截（顶层 + 嵌套） ----------


def test_case10_unknown_plugin_top_level():
    d = parse_decision('{"kind":"dispatch","plugin":"ghost-runner","goal":"g","title":"t"}')
    assert find_unknown_plugins(d, ALLOWED) == ["ghost-runner"]
    assert find_unknown_plugins(d, [*ALLOWED, "ghost-runner"]) == []


def test_case11_unknown_plugin_nested_dispatches():
    raw = json.dumps(
        {
            "kind": "answer",
            "text": "好的。",
            "dispatches": [
                {"kind": "dispatch", "plugin": "research", "goal": "g1", "title": "t1"},
                {"kind": "dispatch", "plugin": "ghost-runner", "goal": "g2", "title": "t2"},
                {"kind": "dispatch", "plugin": "ghost-runner", "goal": "g3", "title": "t3"},
            ],
        },
        ensure_ascii=False,
    )
    assert find_unknown_plugins(parse_decision(raw), ALLOWED) == ["ghost-runner"]
    assert find_unknown_plugins(parse_decision('{"kind":"clarify","question":"q"}'), ALLOWED) == []


# ---------- 12..15: 解析鲁棒性 ----------


def test_case12_parse_wrapped_prose():
    raw = '好的，我的决定如下：\n{"kind":"answer","text":"已说明"}\n希望对你有帮助。'
    assert isinstance(parse_decision(raw), Answer)


def test_case13_parse_code_fence():
    raw = '```json\n{"kind":"dispatch","plugin":"research","goal":"g","title":"t"}\n```'
    assert isinstance(parse_decision(raw), Dispatch)


def test_case14_parse_extra_braces_and_decoy():
    assert isinstance(parse_decision('{{"kind":"answer","text":"ok"}}'), Answer)
    decoy = '备注{见下} 决策：{"kind":"lookup","query":"x"}'
    assert isinstance(parse_decision(decoy), Lookup)
    decoy_json = '{"note":"这只是说明"} 真正的决策：{"kind":"clarify","question":"q?"}'
    assert isinstance(parse_decision(decoy_json), Clarify)


def test_case15_parse_malformed_json_rejected():
    for bad in ('{"kind":"answer","text":"ok"', "not json at all", "", '{"kind":"answer","text":"ok","oops":1}'):
        decision, error = safe_parse_decision(bad)
        assert decision is None and error
    assert safe_parse_decision('{"kind":"dispatch","plugin":"research","goal":"g","title":"' + "长" * 61 + '"}')[0] is None
    assert safe_parse_decision('{"kind":"dispatch","plugin":"research","goal":"g","title":"t","priority":9}')[0] is None
    assert safe_parse_decision('{"kind":"unknown","text":"x"}')[0] is None
    with pytest.raises(ValueError):
        parse_decision('{"kind":"answer","text":"ok"')


# ---------- 16..18: 提示词契约与预算 ----------


def _projection(text: str) -> Projection:
    return Projection(session_id="user:primary", text=text, active_count=1, done_count=1, message_count=2)


def test_case16_prompt_declares_full_contract():
    system, _ = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={"lang": "zh"},
        projection=_projection("## 活跃任务\n(无)"), current_text="你好",
    )
    for kind in ("answer", "dispatch", "clarify", "lookup", "remember"):
        assert f'"{kind}"' in system
    for field in ("dispatches", "continue_task", "after_task", "priority", "60"):
        assert field in system
    assert '{"kind":"answer"' in system  # 至少 1 组极简示例


def test_case17_prompt_budget_trims_projection_without_payload_leak():
    body = "## 活跃任务\n" + ("任务行 " * 3000) + TAIL_MARKER
    for budget in (1200, 8000):
        system, user = build_router_prompt(
            agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={},
            projection=_projection(body), current_text="现在怎么样？", budget=budget,
        )
        projected = user.split("\n\n## 当前用户消息\n", 1)[0]
        assert TAIL_MARKER not in user
        assert len(projected) <= max(400, budget - len(system) - len("现在怎么样？") - 64)
    src = (ROOT / "pivot_app" / "prompt.py").read_text(encoding="utf-8")
    assert "detail" not in src  # 零 events 载荷注入


def test_case18_prompt_attachment_and_context_guidance():
    system, user = build_router_prompt(
        agent_dir=AGENT_DIR, catalog_lines=["- research (readonly): 调研"], preferences={},
        projection=_projection("## 活跃任务\n[tsk_1](queued/research/P2) 调研 A"),
        current_text="看下这个文件",
        attachments=[{"title": "report.pdf", "uri": "att://x"}],
    )
    assert "## 附件" in user and "report.pdf" in user and "att://x" in user
    assert "附件" in system and "tsk_1" not in system


# ---------- 19..21: 客户端容错 ----------


def _tool_events(fragments: list[str]):
    start = SimpleNamespace(type="content_block_start", index=0, content_block=SimpleNamespace(type="tool_use", id="toolu_1", name="lookup", input={}))
    deltas = [SimpleNamespace(type="content_block_delta", index=0, delta=SimpleNamespace(type="input_json_delta", partial_json=f)) for f in fragments]
    stop = SimpleNamespace(type="content_block_stop", index=0)
    return [start, *deltas, stop]


def _drive(fragments: list[str]):
    active: dict[int, dict] = {}
    buf: dict[int, list[str]] = {}
    out = []
    for ev in _tool_events(fragments):
        res = translate_event(ev, active, buf)
        if res is not None:
            out.append(res)
    return out


def test_case19_client_malformed_input_json_delta_is_contained():
    for fragments in (['{"task_id":'], ['{"task_id":"a"'], ["not json"], ['{"a":1}trailing']):
        out = _drive(fragments)
        assert len(out) == 1 and out[0].kind == "error"
        assert out[0].error == "JSONDecodeError"
        assert out[0].tool_input == {} and out[0].text == ""


def test_case20_client_valid_and_empty_tool_input():
    out = _drive(['{"task_id":', '"tsk_1"}'])
    assert len(out) == 1 and out[0].kind == "tool_use"
    assert out[0].tool_call_id == "toolu_1" and out[0].tool_name == "lookup"
    assert out[0].tool_input == {"task_id": "tsk_1"}
    assert _drive([])[0].tool_input == {}


def test_case21_client_error_branch_leaks_only_type_name():
    secret = "x-api-key: sk-live-abcdef Authorization: Bearer tok_req_123 body={\"messages\":[]}"
    assert safe_error_name(RuntimeError(secret)) == "RuntimeError"
    assert safe_error_name(json.JSONDecodeError("bad", secret, 0)) == "JSONDecodeError"
    for name in (safe_error_name(RuntimeError(secret)), safe_error_name(json.JSONDecodeError("bad", secret, 0))):
        assert "sk-live" not in name and "tok_req" not in name and "messages" not in name
