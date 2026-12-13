import pytest
from pivot_ledger.receipts import problem


@pytest.mark.parametrize('scope',[
    '仅依据原始数据，未执行任何磁盘写入、文件创建或修改操作。',
    '全程未执行外部操作。',
    '没有执行任何写入操作。',
    '未进行文件修改。',
    '未执行写操作，全部以报告正文交付。',
])
def test_denial_of_side_effects(scope):
    assert not problem('已核对归还8件，发出16件，回收率为50%。'+scope, {})
    assert problem(scope,{})


@pytest.mark.parametrize('scope',[
    '未执行任何核查。','没有执行核对。','没有任何依据。','未执行。','尚未开始核算。'
])
def test_denial_of_work(scope):
    assert problem('已核对归还8件，发出16件，回收率为50%。'+scope,{})
