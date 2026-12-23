from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


def test_scope_upgrade(database):
    cfg = Config('alembic.ini')
    cfg.set_main_option('sqlalchemy.url', database)
    engine = create_engine(database)
    command.downgrade(cfg, '0002')
    assert 'uq_jobs_active_task' in {i['name'] for i in inspect(engine).get_indexes('jobs')}
    command.upgrade(cfg, 'head')
    with engine.connect() as db:
        assert db.scalar(text('SELECT version_num FROM alembic_version')) == '0005'
        assert {'uq_gates_open_card','uq_gates_open_job'} <= {i['name'] for i in inspect(db).get_indexes('gates')}
        assert 'uq_jobs_active_slot' in {i['name'] for i in inspect(db).get_indexes('jobs')}
        assert {'ix_events_job_id', 'ix_events_ingested_at'} <= {i['name'] for i in inspect(db).get_indexes('events')}
        assert 'ix_jobs_leased_until' in {i['name'] for i in inspect(db).get_indexes('jobs')}
        assert 'ix_gates_open_expires' in {i['name'] for i in inspect(db).get_indexes('gates')}
        assert 'ix_idempotency_scope_created' in {i['name'] for i in inspect(db).get_indexes('idempotency')}
        assert 'ix_messages_task_inflight' in {i['name'] for i in inspect(db).get_indexes('messages')}
    engine.dispose()


async def test_resync_and_thinking():
    from pivot_app.sse import EventBus
    from pivot_loop import run_turn
    bus = EventBus(1)
    bus.publish('task', {})
    bus.publish('task', {})
    for options in ({}, {'after_cursor':2, 'epoch':'old'}):
        assert 'resync_required' in await anext(bus.subscribe(once=True, **options))
    async def stream(*args):
        yield {'kind':'thinking_delta','text':'a'}
        yield {'kind':'thinking_duration','thinking_duration_ms':37}
        yield {'kind':'text_delta','text':'b'}
        yield {'kind':'message_end'}
    events = [e async for e in run_turn('', [], [], stream)]
    assert events[0].text == 'a' and events[1].thinking_duration_ms == 37 and events[-1].text == 'b'


def test_scoped_claim(database):
    from pivot_ledger import Ledger, TaskSpec
    ledger = Ledger(database)
    task = ledger.create_task('one', TaskSpec(title='one',goal='one',plugin='test'))
    def submit(cid, tid=None):
        return ledger.accept_message('user:primary', cid, cid, channel='web', task_ref=tid).turn_id
    a,b,c = submit('a'), submit('b'), submit('c',task.id)
    assert ledger.claim_turn(a, 'x') and ledger.claim_turn(c,'x')
    assert not ledger.claim_turn(b,'x')
    ledger.dispose()


def test_batch_and_wake(database):
    from pivot_ledger import Ledger, TaskSpec, schema as S
    from pivot_ledger.turn_commit import TurnCommit,TurnEffect
    from pivot_ledger.inbox import schedule_wakes
    ledger = Ledger(database)
    a,b,c = [ledger.accept_message('user:primary',str(i),str(i),channel='web',worker_model=model) for i,model in
        enumerate(['workbuddy/hy4std','workbuddy/hy4std','workbuddy/hy4flash'])]
    claim = ledger.claim_turn(a.turn_id,'test')
    assert claim.batch == [b.id] and claim.message.text=='0\n1'
    spec = TaskSpec('test','the goal','test',model='workbuddy/hy4std',coordinated=True)
    pub = ledger.commit_turn(TurnCommit(a.turn_id,'test',1,'ok',batch=claim.batch,effects=[TurnEffect('dispatch',task=spec)]))
    with ledger.readonly() as db:
        assert db.get(S.Message,b.id).consumed_by_turn_id==a.turn_id and db.get(S.Message,c.id).status=='pending'
    sid,_,turn,_,_ = schedule_wakes(ledger)[0]
    claim = ledger.claim_turn(turn,'test')
    assert not schedule_wakes(ledger)
    card = {'action':'run','jobs':[{'step_id':'s','role_label':'test','goal':'do'}]}
    pub = ledger.commit_turn(TurnCommit(turn,'test',1,'run',card=card,version=claim.version))
    assert pub.tasks[0]['state']=='working' and all(m['role']!='wake' for m in pub.messages)
    ledger.dispose()


def test_parallel_cancel(database):
    from pivot_ledger import Ledger, TaskSpec, schema as S
    from pivot_ledger.jobs import spawn
    from sqlalchemy import select
    ledger = Ledger(database)
    task = ledger.create_task('one', TaskSpec('task','goal','plugin',coordinated=True,model='workbuddy/hy4std'))
    with ledger._tx() as db:
        for i in range(2):
            spawn(db,db.get(S.Task,task.id),dict(goal='work',step_id='s',role_label='R'),'turn',i)
    ledger.cancel_task('cancel',task.id,'user')
    with ledger.readonly() as db:
        assert [(j.state,j.fencing_token) for j in db.scalars(select(S.Job))]==[('dead',2)]*2
    ledger.dispose()


def test_rolling_cursor(database):
    from pivot_ledger import Ledger
    from pivot_ledger.turn_commit import TurnCommit
    from pivot_ledger.memory import pick, save
    ledger = Ledger(database)
    saved = 0
    for i in range(100):
        msg = ledger.accept_message('s',str(i),'记录'+str(i),channel='web')
        ledger.claim_turn(msg.turn_id,'x')
        ledger.commit_turn(TurnCommit(msg.turn_id,'x',1,'记录已收'))
        batch = pick(ledger)
        if batch:
            data,cursor,items = batch
            assert len(items)<=20 and save(ledger,data,cursor,'摘要'+str(i))
            assert not save(ledger,data,cursor,'迟到')
            saved += 1
    assert saved>9 and len(ledger.project('s').text)<8000
    ledger.dispose()


def test_probe_fuse(database):
    from datetime import timedelta
    from pivot_ledger import Ledger, TaskSpec, schema as S
    from pivot_ledger.jobs import spawn
    from pivot_ledger.types import sha256_text, utcnow
    from pivot_app.probe import apply
    from pivot_worker.watchdog import WatchdogMonitor
    from pivot_ledger.inbox import schedule_wakes
    from sqlalchemy import select
    watch = WatchdogMonitor()
    assert [watch.record_output(x) for x in 'ababab'][-1]=='watchdog:oscillation'
    assert not WatchdogMonitor().record_output('build',{'path':'here'})
    assert WatchdogMonitor().record_output('change',{'path':'../out'})=='watchdog:scope'
    ledger = Ledger(database)
    task = ledger.create_task('one',TaskSpec('card','goal','test',coordinated=True))
    with ledger._tx() as db:
        row = db.get(S.Task,task.id)
        first = spawn(db,row,dict(step_id='s',role_label='a',goal='do'),'turn',0)
        first.state = 'leased'
        first.lease_token_hash = sha256_text('lease-1')
        first.lease_until = utcnow() - timedelta(seconds=5)
    # Expired lease must be ignored without mutating job state or opening a gate.
    assert apply(ledger, first.id, 1, 'soft_drift', 'stale-expired')
    with ledger.readonly() as db:
        assert db.get(S.Job, first.id).state == 'leased'
        assert db.scalar(select(S.Gate)) is None
    with ledger._tx() as db:
        row = db.get(S.Job, first.id)
        row.lease_until = utcnow() + timedelta(seconds=120)
    # Wrong fencing token must also be ignored.
    assert apply(ledger, first.id, 99, 'soft_drift', 'stale-fence')
    with ledger.readonly() as db:
        assert db.get(S.Job, first.id).state == 'leased'
    assert apply(ledger,first.id,1,'soft_drift','retry')
    with ledger._tx() as db:
        second = db.scalar(select(S.Job).where(S.Job.state=='pending'))
        second.state = 'leased'
        second.lease_token_hash = sha256_text('lease-2')
        second.lease_until = utcnow() + timedelta(seconds=120)
    assert apply(ledger,second.id,1,'soft_drift','stop')
    with ledger.readonly() as db:
        assert db.scalar(select(S.Gate)).job_id==second.id
    other = ledger.create_task('two',TaskSpec('card','goal','test',coordinated=True))
    with ledger._tx() as db:
        db.get(S.Task,other.id).wake_round = 8
    assert schedule_wakes(ledger)[0][3]['state']=='waiting'
    with ledger.readonly() as db:
        gate_id = db.scalar(select(S.Gate)).id
    ledger.resolve_gate('dec_probe_reset', gate_id, 'user', 'answer', 'Tencent/QQVipBiz')
    with ledger.readonly() as db:
        assert not db.get(S.Task, task.id).working_state.get('corrected')
    ledger.dispose()
