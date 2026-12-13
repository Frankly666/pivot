import pytest

from pivot_ledger.receipts import problem


@pytest.mark.parametrize("summary", [
    "无需操作。尚未开始核查。", "无需操作。没有任何证据。", "尚未开始核查",
    "No action needed. No checks performed.", "No evidence. Verified 4/9.",
    "未核查，4/9。无需再操作", "已完成", "准备核查",
])
def test_absent_or_contradictory_basis(summary):
    assert problem(summary, {})


@pytest.mark.parametrize("summary", [
    "已核对报名24人到场18人，出席率75%，无需额外资料。",
    "Verified 7 of 14 records (50%). No action required.",
    "12件中9件を確認、75%。追加不要です。",
    "无需操作：已比对两份清单，数量一致",
])
def test_conclusion_with_scope(summary):
    assert not problem(summary, {})
