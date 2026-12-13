from types import SimpleNamespace
from pivot_ledger.requirements import check_documents, manifest, revise_manifest


def test_raw_inputs_do_not_substitute_for_results():
    spec = manifest('请交付核算报告，计算回收率，发出20件，回收15件。','')
    assert check_documents(spec, {'a':'发出20件，回收15件。'})
    assert not check_documents(spec, {'a':'发出20件，回收15件。回收率75%。'})


def test_revised_precision_and_reference():
    text = '请提交签收率核对报告，收回9份，发出11份。'
    task = SimpleNamespace(dispatch_spec={'goal':text},working_state={})
    revise_manifest(task,[SimpleNamespace(text='改成百分比保留两位小数，复核代号 TR-71。',id='u')],[])
    req = task.dispatch_spec['requirements']
    assert check_documents(req,{'a':'收回9份，发出11份，签收率82%，TR-71'})
    assert check_documents(req,{'a':'收回9份，发出11份，签收率81.82%，XX-71'})
    assert not check_documents(req,{'a':'收回9份，发出11份，签收率81.82%，TR-71'})
