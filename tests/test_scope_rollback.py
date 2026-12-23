from sqlalchemy import text,create_engine
from alembic import command
from alembic.config import Config
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.inbox import schedule_wakes
from sqlalchemy.exc import IntegrityError
import hashlib,json,pytest
@pytest.mark.parametrize('parallel',[False,True])
def test_scope_rollback_preserves_all_fields(database,parallel):
 l=Ledger(database)
 a=l.accept_message('user:primary','scope','实测历史数据',channel='web')
 c=l.claim_turn(a.turn_id,'a');l.commit_turn(TurnCommit(a.turn_id,'a',c.attempt,'确认'))
 t=l.create_task('stored', TaskSpec('复核','只读复核','research',coordinated=True))
 turn=schedule_wakes(l)[0][2]; c=l.claim_turn(turn,'a')
 l.commit_turn(TurnCommit(turn,'a',c.attempt,'安排',version=c.version,card=dict(action='run',jobs=[dict(goal='核对'+i,step_id=i,role_label='复核') for i in ('A','B')[:1+int(parallel)]],commitments=[dict(id='p',text='提交报告',done=False)])))
 l.dispose()
 eng=create_engine(database)
 cfg=Config('alembic.ini');cfg.set_main_option('sqlalchemy.url',database)
 def snap():
  with eng.connect() as db:
   v=db.scalar(text('select version_num from alembic_version'))
   rows={k:[dict(r) for r in db.execute(text('select * from '+k+' order by '+('id' if k in ('messages','tasks','jobs','gates','events') else '1,2'))).mappings()] for k in ['sessions','messages','tasks','jobs','gates','events','settings','idempotency']}
   print('version',v,{k:len(r) for k,r in rows.items()},'digest',hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest())
   if v=='0005': print('task',rows['tasks'][0]['working_state'],'jobs',[j['step_id'] for j in rows['jobs']])
   return rows
 before=snap()
 with pytest.raises(IntegrityError,match='0003'):
  command.downgrade(cfg,'0002')
 assert before==snap()
 with eng.connect() as db:
  assert db.scalar(text('select version_num from alembic_version'))=='0005'
 eng.dispose()


def test_empty_downgrade_upgrade(database):
    cfg = Config('alembic.ini')
    cfg.set_main_option('sqlalchemy.url',database)
    eng = create_engine(database)
    for target in ('0002','0003','0004','0005'):
        (command.downgrade if target == '0002' else command.upgrade)(cfg,target)
        with eng.connect() as conn:
            assert conn.scalar(text('select version_num from alembic_version')) == target
    eng.dispose()
