from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from pivot_ledger import schema as S
from pivot_ledger.equipment import EQUIPMENT_NS, library_entries, may_carry, task_overrides
from pivot_ledger.types import utcnow


class Choice(BaseModel):
    key: str = Field(max_length=140)
    op: Literal['add','remove','default']


def routes(router, ledger, session):
    def get(db, tid, sid, lock=False):
        task = db.get(S.Task,tid,with_for_update=lock)
        if not task or task.session_id!=sid:
            raise HTTPException(404,'任务不存在')
        if (task.dispatch_spec or {}).get('input_only_v1'):
            return {}, {}
        executor = task.model_policy.get('executor','claude-code')
        options = {k:v for k,v in library_entries(db).items() if v.get('enabled',True) and
                   may_carry(v,access=task.access,executor=executor)}
        overrides = {i['kind']+':'+i['slug']:i for i in task_overrides(db,tid)}
        return options,overrides

    @router.get('/tasks/{tid}/equipment')
    def read(tid: str, sid: str=Depends(session)):
        with ledger.readonly() as db:
            opts,current = get(db,tid,sid)
            return [{'key':key,'name':v['name'],'op':current.get(key,{}).get('op','default')} for key,v in opts.items()]

    @router.put('/tasks/{tid}/equipment')
    def write(tid: str, choice: Choice, sid: str=Depends(session)):
        with ledger._tx() as db:
            opts,current = get(db,tid,sid,True)
            if choice.key not in opts:
                raise HTTPException(422,'能力不可用')
            entry = opts[choice.key]
            if choice.op=='default':
                current.pop(choice.key,None)
            else:
                current[choice.key] = {'op':choice.op,'kind':entry['kind'],'slug':entry['slug']}
            db.merge(S.Setting(namespace=EQUIPMENT_NS,key=tid,value={'items':list(current.values())},updated_at=utcnow()))
        return read(tid,sid)
