"""Dispatch topology regressions, not live model or Worker acceptance."""
import json
from types import SimpleNamespace

import pytest

from pivot_ai import StreamEvent
from pivot_app.decision import Answer, Clarify, Dispatch
from pivot_app.routing import RULES, check_plan
from pivot_app.runner import ModelCallError, TurnRunner
from pivot_app.sse import EventBus


REQUEST = (
    '请拆成前后依赖的两个只读任务。先根据「上游数字=42」写一份短报告，列原始输入并给一句上游结论；'
    '下游等上游报告验收后，只取报告里的数字乘以 2，注明来源。'
)
FIRST = Dispatch(plugin='research', title='上游短报告', goal='原始输入为上游数字=42，写短报告。')
SECOND = Dispatch(plugin='research', title='据上游计算', goal='从验收报告取数乘以 2，注明来源。')


@pytest.mark.parametrize('link', [
    {'after_task': '@1'}, {'after_tasks': ['@1']},
    {'after_task': '@1', 'after_tasks': ['@1', '@1']},
])
def test_a_report_at_one_stage_does_not_collapse_a_valid_ordered_pair(link):
    assert check_plan(Answer(text='', dispatches=[FIRST, SECOND.model_copy(update=link)]), REQUEST) is None


@pytest.mark.parametrize('text', [
    REQUEST + ' 改口：只做上游，不要派下游。',
    '请在同一张卡先核对清单再写一份短报告。',
    '“请拆成前后依赖的两个只读任务。”是错误示例，请只派一个任务。',
])
def test_one_card_remains_valid_for_both_decision_shapes(text):
    assert check_plan(FIRST, text) is None
    assert check_plan(Answer(text='', dispatches=[FIRST]), text) is None


def test_checking_the_graph_does_not_force_any_dispatch():
    assert check_plan(Answer(text='缺少正式上游证据，不派单。'), REQUEST) is None
    assert check_plan(Clarify(question='以上游哪一份验收报告为准？'), REQUEST) is None


def test_merged_report_keep_all_sources_and_input_constraints():
    request = '请分别核对物流和场馆，最后合并为一份报告。物流11件，场馆34人。'
    logistics = Dispatch(plugin='research', title='物流分项', goal='核对物流11件。')
    venues = Dispatch(plugin='research', title='场馆分项', goal='核对场馆34人。', after_task=None)
    merged = Dispatch(plugin='research', title='合并报告', goal='根据两份分项作汇总。', after_task='@1', after_tasks=['@2'])
    assert check_plan(Answer(text='', dispatches=[logistics, venues, merged]), request) is None
    error = check_plan(Answer(text='', dispatches=[logistics, venues]), request)
    assert '汇总' in error and '保留' in error and '一张卡' not in error
    assert check_plan(Answer(text='', dispatches=[
        logistics, venues, merged.model_copy(update={'after_tasks': ['@3']}),
    ]), request)
    assert check_plan(Answer(text='', dispatches=[
        logistics, venues.model_copy(update={'goal': '核对场馆。'}), merged,
    ]), request)
    assert check_plan(Answer(text='', dispatches=[logistics, venues]), '同时派物流和场馆各自独立核对。') is None


def test_requested_join_of_both_outputs_is_valid():
    ending = Dispatch(plugin='research', title='最终报告', goal='并列展示两项结果，标注来源。', after_tasks=['@1', '@2'])
    assert check_plan(Answer(text='', dispatches=[
        FIRST, SECOND.model_copy(update={'after_task': '@1'}), ending,
    ]), REQUEST + ' 最后再派第三项，把两项产物合并成一份报告。') is None


@pytest.mark.parametrize('mode', ['correct_first', 'correct_second', 'no_correction'])
async def test_runner_does_not_retry_valid_scalar_edge_or_commit_a_broken_graph(mode):
    broken = Answer(text='', dispatches=[FIRST, SECOND.model_copy(update={'after_task': None})])
    valid = Answer(text='', dispatches=[FIRST, SECOND.model_copy(update={'after_task': '@1'})])
    replies = iter({
        'correct_first': [valid], 'correct_second': [broken, valid], 'no_correction': [broken, broken],
    }[mode])
    calls = 0

    async def stream(system, messages, _tools):
        nonlocal calls
        calls += 1
        assert '以用户最后明确的范围为准' in system and '不要加旧卡或额外来源' in system
        if calls > 1:
            feedback = json.dumps(messages[-1], ensure_ascii=False)
            assert '保留' in feedback and '一张卡' not in feedback
        yield StreamEvent(kind='text_delta', text=next(replies).model_dump_json())
        yield StreamEvent(kind='message_end', stop_reason='end_turn')

    plugins = SimpleNamespace(names=lambda: ['research'], catalog_lines=lambda: [])
    runner = TurnRunner(None, plugins, EventBus(), SimpleNamespace(use_fake_router=False), catalog=SimpleNamespace())
    if mode == 'no_correction':
        with pytest.raises(ModelCallError, match='InvalidModelOutput'):
            await runner._model_decision(RULES, REQUEST, 'turn', stream)
    else:
        plan, _, _ = await runner._model_decision(RULES, REQUEST, 'turn', stream)
        assert plan == valid
    assert calls == (1 if mode == 'correct_first' else 2)


def test_duplicate_intent_is_local_to_one_plan_and_preserves_parallel_work():
    row = Dispatch(plugin="research", title="核对库存", goal="核对库存", after_task=None)
    def check(other):
        return check_plan(Answer(kind="answer", text="", dispatches=[row, other]), "核对库存")
    assert "重复" in check(row.model_copy())
    assert check(row.model_copy(update={"title": "独立复核库存"})) is None
    assert check(row.model_copy(update={"after_task": "@1"})) is None
    assert check_plan(Answer(kind="answer", text="", dispatches=[row]), "核对库存") is None
