from pivot_ledger.receipts import problem
from pivot_ledger.requirements import manifest,check_documents
from pivot_ledger.withdrawal import authorized

def test_distinct_area():
    assert not authorized('取消东城分析','取消',{'j':('east','东库核查')},{'j'},{},set())

def test_separate_oral():
    assert manifest('东岸需要一份报告，西岸仅口头核对','')['documents']==1

def test_combined_scope():
    req=manifest('甲组和乙组合并提交一份报告','')
    assert check_documents(req,{'a':'甲组合计12人'})

def test_report_scope_heading():
    req=manifest('南站和北站各交一份报告','')
    assert check_documents(req,{'a':'南站合计12人','b':'北站报告\n南站合计12人'})

def test_unsupported():
    assert problem('已核查，通过。',{})

def test_future():
    assert problem('将核对到场12人，报名15人。',{})
