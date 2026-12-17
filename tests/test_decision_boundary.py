"""A model reply is one decision, not a list from which to salvage a task."""
import json
from types import SimpleNamespace

import pytest

from pivot_ai import StreamEvent
from pivot_app.decision import Answer, parse_decision, safe_parse_decision
from pivot_app.runner import ModelCallError, TurnRunner
from pivot_app.sse import EventBus

TASK = '{"kind":"dispatch","plugin":"research","title":"清点","goal":"核实清单"}'
ANSWER = '{"kind":"answer","text":"收到"}'


@pytest.mark.parametrize("raw", [
    f"[{TASK}]", f"[{TASK},{TASK}]", f"[[{TASK}]]", f"[{TASK},",
    f"决策如下：\n```json\n[{TASK}]\n```", f"\n[\n{TASK}\n",
    TASK + ANSWER, TASK + "\n" + TASK, ANSWER + "\n[" + TASK + "]",
    TASK + '\n{"kind":"answer",', TASK + "]", TASK + "\n{}",
    '{"kind":"answer"}\n' + TASK,
    '{"note":"说明"}' + TASK,
    '{"preview":' + TASK + "}", '{"preview":' + TASK,
])
def test_malformed_or_competing_envelopes_do_not_dispatch(raw):
    decision, error = safe_parse_decision(raw)
    assert decision is None and error


def test_nested_arrays_and_delimiters_in_one_decision_are_data():
    text = '结果见 [1, 2]，示例：{} "quoted"'
    payload = {"kind": "answer", "text": text, "dispatches": [json.loads(TASK)]}
    raw = json.dumps(payload, ensure_ascii=False)
    for wrapped in (raw, "决策：\n" + raw, "```json\n" + raw + "\n```", "{" + raw + "}"):
        decision = parse_decision(wrapped)
        assert isinstance(decision, Answer) and decision.text == text
        assert [item.title for item in decision.dispatches] == ["清点"]


@pytest.mark.parametrize("corrected", [False, True])
async def test_only_a_fresh_complete_decision_can_survive_a_retry(corrected):
    replies = iter([f"[{TASK},{TASK}]", ANSWER if corrected else TASK + TASK])

    async def stream(*_args):
        yield StreamEvent(kind="text_delta", text=next(replies))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    plugins = SimpleNamespace(names=lambda: ["research"], catalog_lines=lambda: [])
    runner = TurnRunner(None, plugins, EventBus(), SimpleNamespace(use_fake_router=False), catalog=SimpleNamespace())
    if not corrected:
        with pytest.raises(ModelCallError, match="InvalidModelOutput"):
            await runner._model_decision("test", "核实清单", "turn", stream)
    else:
        decision, _, _ = await runner._model_decision("test", "核实清单", "turn", stream)
        assert isinstance(decision, Answer) and not decision.dispatches
