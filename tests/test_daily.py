"""Real PostgreSQL/HTTP, deterministic provider and independent answer sessions."""
import asyncio
import time
import uuid
from fastapi.testclient import TestClient
from sqlalchemy import select
from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_ledger import schema as S
from tests.test_walker_takeover import _settings


def test_daily_boundary(database,tmp_path):
    seen = []

    async def stream(system,messages,tools):
        seen.append((system,messages,tools))
        yield StreamEvent(kind='text_delta',text='段落'*2500 if '长文' in str(messages[-1]) else '**答复**')
        if '等待' in str(messages[-1]):
            await asyncio.sleep(10)
        yield StreamEvent(kind='message_end')

    def ask(path,text,**kw):
        return client.post(path,json=dict(client_message_id=str(uuid.uuid4()),text=text,**kw))

    def wait(path,n):
        for _ in range(150):
            rows = client.get(path).json()
            if len(rows)>=n and all(r['status'] in ('done','aborted') for r in rows):
                return rows
            time.sleep(.02)
        raise AssertionError(rows)

    cfg = _settings(database,tmp_path)
    api = '/api/v1/user'
    a,b = [api+'/daily/'+str(uuid.uuid4()) for _ in range(2)]
    with TestClient(create_app(cfg,stream_fn=stream)) as client:
        assert ask(a,'不要接受',task_ref='fake').status_code == 422
        doc = client.post(a+'/attachments',content=b'only here',headers={'X-Attachment-Name':'memo.txt'}).json()
        assert ask(b,'禁止跨会话',attachments=[{'handle':doc['handle']}]).status_code >= 400
        assert ask(a,'普通问题',attachments=[{'handle':doc['handle']}]).status_code == 200
        assert ask(a,'立即创建任务并派给执行器').status_code == 200
        rows = wait(a,4)
        assert 'only here' in str(seen[0]) and '普通问题' in str(seen[1])
        assert all(not tools for _,_,tools in seen)
        assert [r['text'] for r in rows if r['role']=='assistant'] == ['**答复**']*2
        pending = ask(b,'等待').json()
        assert client.post(a+'/stop',params={'turn_id':pending['turn_id']}).status_code>=400
        assert client.post(b+'/stop',params={'turn_id':pending['turn_id']}).json()['aborted']
        assert wait(b,1)[0]['status']=='aborted'
        assert not client.get(api+'/snapshot').json()['messages']
        assert len(client.get(api+'/daily').json())==2
        with client.app.state.ledger.readonly() as db:
            for table in [S.Task,S.Job,S.Gate]:
                assert not db.scalar(select(table))
    with TestClient(create_app(cfg,stream_fn=stream)) as client:
        assert wait(a,4)==rows
        assert ask(b,'新问题').status_code==200
        wait(b,3)
        assert ask(b,'长文').status_code == 200
        assert wait(b,5)[-1]['text'] == '段落'*2500
        assert '普通问题' not in str(seen[-1])


def test_local_adapter_inventory_matches_bundled_worker():
    from pivot_app.api.executors import detect_local
    from pivot_worker.executors import discover_executors
    inventory = detect_local()
    assert set(inventory) == {'claude-code', 'codex', 'pi', 'cursor'}
    bundled = discover_executors()
    assert {key for key, row in inventory.items() if row['adapter']} == set(inventory).intersection(bundled)
