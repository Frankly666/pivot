from pivot_app.decision import Answer, Dispatch
from pivot_app.routing import check_plan
from pivot_ledger.requirements import manifest, check_documents


def test_requested_titles_are_not_instructions():
    text = '请把物流月报和场馆简报分别交付给我，互不相关。物流共11件。场馆共34人。'
    rule = manifest(text,'')
    assert rule['subjects']==['物流','场馆']
    assert rule['documents']==2
    rows = [Dispatch(goal=x, plugin='research',title=x) for x in ('物流11件','场馆34人')]
    assert not check_plan(Answer(text='分别办',dispatches=rows),text)
    rows[1].goal=rows[1].title='计数34人'
    assert check_plan(Answer(text='分别办',dispatches=rows),text)


def test_denied_scope_cannot_serve_as_proof():
    rule = manifest('提交南区、北区两份独立报告','')
    assert check_documents(rule,{'a':'南区5人','b':'南区5人，未包含北区'})
    assert not check_documents(rule,{'a':'南区5人','b':'北区8人'})


def test_explicit_merge_requires_one_joint_document():
    rule = manifest('甲区、乙区各一份报告。随后同意合并交付','')
    assert rule['merged']
    assert check_documents(rule,{'a':'甲区5人','b':'乙区8人'})
    assert not check_documents(rule,{'c':'甲区5人、乙区8人，共13人'})
