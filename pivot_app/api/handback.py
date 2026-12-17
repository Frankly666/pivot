"""Owner-only terminal access and fenced, idempotent worker hand-back."""
import asyncio
import secrets
from urllib.parse import urlsplit
from fastapi import HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.coordination import event
from pivot_ledger.redact import redact_text
from pivot_ledger.types import utcnow
from pivot_ledger.wakes import wake


class ReturnRequest(BaseModel):
    note: str = Field(default='',max_length=200)


def local_owner(request, settings):
    """Shared loopback owner check, independent of whether a terminal is enabled."""
    from pivot_app.api.takeover import local_only

    local_only(settings, request.headers)
    cookie = request.cookies.get("pivot_owner", "")
    if not settings.terminal_cookie or not secrets.compare_digest(cookie.encode(), settings.terminal_cookie.encode()):
        raise HTTPException(403, "请从本机工作台重新进入")


def owner(request,settings):
    if not settings.terminal_enabled:
        raise HTTPException(404,'终端未启用')
    if settings.public_origin:
        origin = urlsplit(settings.public_origin)
        if (origin.scheme!='https' or request.headers.get('host')!=origin.netloc or
            request.headers.get('origin',settings.public_origin)!=settings.public_origin or
            request.scope.get('pivot.owner') is not True):
            raise HTTPException(403,'需要受信任的主人会话')
    else:
        local_owner(request, settings)


def record(ledger,terminals,wid,frame):
    tid = frame.get('terminal_id')
    sess = terminals.get(tid)
    if not sess or sess.worker_id!=wid or sess.note is None:
        return
    with ledger._tx() as db:
        task = db.get(S.Task,sess.task_id,with_for_update=True)
        job = db.get(S.Job,sess.job_id,with_for_update=True)
        if (not task or task.session_id!=sess.session_id or task.state=='cancelled' or not job or
            job.worker_id!=wid or job.fencing_token!=sess.fencing_token or job.state=='dead'):
            return
        if db.get(S.Idempotency,('handback',tid)):
            return
        files = [redact_text(str(path)[:140]) for path in frame.get('paths',[])[:32]]
        summary = '已交还工作区 '+sess.note
        event(db,task,'terminal_returned',summary,job,paths=files,note=sess.note)
        gate = db.scalar(select(S.Gate).where(S.Gate.job_id==job.id,S.Gate.state=='open',S.Gate.kind=='clarify'))
        if gate and gate.payload.get('probe'):
            gate.state,gate.resolved_at,gate.resolved_by = 'resolved',utcnow(),'owner'
            gate.payload = {**gate.payload,'decision':'answer','text':summary}
            job.state = 'dead'
            job.brief_result = summary
        task.state, task.phase = 'working','working'
        task.blocker,task.next_action = None,None
        wake(task,summary+' '+', '.join(files[:8]),human=True)
        from pivot_ledger.wakes import sync_gates
        sync_gates(db,task)
        db.add(S.Idempotency(scope='handback',key=tid,result={'count':len(files)},created_at=utcnow()))
    sess.returned = True
    terminals.close(tid)


async def request_return(terminals,tid,sid,body):
    sess = terminals.get(tid)
    if not sess or sess.session_id!=sid or sess.mode!='pause':
        raise HTTPException(409,'接管会话不可用')
    sess.note = redact_text(body.note)
    terminals.request_return(sess)
    for _ in range(100):
        await asyncio.sleep(0.08)
        if sess.returned:
            return {'returned':True}
    raise HTTPException(504,'尚未收到执行机确认，请检查节点连接')
