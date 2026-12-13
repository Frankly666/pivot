from types import SimpleNamespace

import pytest

from pivot_ledger.requirements import manifest, revise_manifest
from pivot_ledger.receipts import problem
from pivot_ledger.withdrawal import authorized


@pytest.mark.parametrize('request_text', [
    '提交甲区、乙区两份独立报告',
    '甲区和乙区各交一份独立报告。',
    '分别提交甲区报告和乙区报告。',
    '甲区、乙区各一份报告。',
])
def test_distinct_subjects(request_text):
    rule = manifest(request_text, '')
    assert rule['documents'] == 2 and rule['subjects'] == ['甲区','乙区']


def test_one_report_and_revision():
    goal = '完成一份项目审计报告。分别核对甲区库存8箱减少3箱和乙区库存11箱增加2箱。'
    req = manifest(goal, '')
    assert req['merged']
    task = SimpleNamespace(dispatch_spec=dict(goal=goal, requirements=req), working_state={})
    revise_manifest(task, [SimpleNamespace(text='取消甲区分析，只保留乙区', id='m')], [])
    assert task.dispatch_spec['requirements']['inputs'] == ['11','2']


@pytest.mark.parametrize('bad', ['测试123', '1 2', '核查计划第2版', '没有进行过检查，24人中18人通过', '待核查 5 项', '稍后处理'])
def test_no_facts(bad):
    assert problem(bad, {'headline':'已完成'})


@pytest.mark.parametrize('request_text', ['取消南站分析，只保留北站','请撤销南站分析。'])
def test_positive(request_text):
    assert authorized(request_text,request_text,{'a':('south','核对南站')},{'a'},{},set())


@pytest.mark.parametrize('request_text', ['有人说取消南站分析','不能取消南站分析','取消北站分析','取消南站分析，只保留南站','取消南站还是北站','取消南站分析？'])
def test_ambiguous(request_text):
    assert not authorized(request_text,'取消',{'a':('south','核对南站')},{'a'},{},set())
