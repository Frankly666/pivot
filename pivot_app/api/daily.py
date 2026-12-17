"""Owner-scoped, answer-only conversations. No work session id is accepted here."""
import asyncio
from urllib.parse import unquote
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app.api.contracts import AttachmentDto, AttachmentRefReq
from pivot_app.attachments import AttachmentStore, MAX_ATTACHMENT_BYTES
from pivot_app.model_catalog import selected_model
from pivot_ledger import schema as S
from pivot_ledger.types import MessageView, sha256_text
from pivot_ledger.views import msg_to_view


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: UUID
    text: str = Field(max_length=4000)
    attachments: list[AttachmentRefReq] = Field(default_factory=list, max_length=4)


def register(router, ledger, runner, bus, settings, owner, call, abort):
    def prefix(sid=Depends(owner)):
        return 'daily:' + sha256_text(sid) + ':'

    def scope(thread: UUID, base=Depends(prefix)):
        return base + str(thread)

    @router.get('/daily')
    def history(base=Depends(prefix)):
        with ledger.readonly() as db:
            first = (select(S.Message.text).where(S.Message.session_id == S.Session.session_id,
                     S.Message.role == 'user').order_by(S.Message.created_at, S.Message.id).limit(1).scalar_subquery())
            sessions = select(S.Session, first).where(S.Session.session_id.startswith(base))
            return [dict(id=row.session_id[len(base):], title=(title or '附件对话')[:56],
                         updated_at=row.updated_at) for row,title in db.execute(sessions.order_by(S.Session.updated_at.desc()))]

    @router.get('/daily/{thread}', response_model=list[MessageView])
    def read(sid=Depends(scope)):
        with ledger.readonly() as db:
            query = select(S.Message).where(S.Message.session_id==sid).order_by(S.Message.created_at,S.Message.id)
            return [msg_to_view(row) for row in db.scalars(query)]

    @router.post('/daily/{thread}', response_model=MessageView)
    async def ask(req: Question, sid=Depends(scope)):
        if req.text.lstrip().startswith(("/安装", "/确认安装")):
            raise HTTPException(422, "请使用工作台的私有能力预览入口。")
        row = await asyncio.to_thread(call, ledger.accept_message, sid, str(req.client_message_id),
            req.text, channel='web', attachments=[a.model_dump() for a in req.attachments],
            model=selected_model(ledger,settings))
        if row.status in ('pending','processing'):
            bus.publish('message', {'message':row.model_dump(mode='json')}, session_id=sid)
            runner.schedule(row.turn_id, session_id=sid, channel='web')
        return row

    @router.post('/daily/{thread}/attachments', response_model=AttachmentDto)
    async def upload(request: Request, x_attachment_name: str = Header(default=''), sid=Depends(scope)):
        body = await request.body()
        if len(body)>MAX_ATTACHMENT_BYTES:
            raise HTTPException(413,'附件超过 8 MiB')
        return call(AttachmentStore(ledger,settings).create,sid,body,unquote(x_attachment_name))

    @router.post('/daily/{thread}/stop')
    async def stop(turn_id: str, sid=Depends(scope)):
        return await abort(turn_id, sid)

    @router.get('/daily/{thread}/stream', response_class=StreamingResponse,
                responses={200:{'content':{'text/event-stream':{}}}})
    async def stream(sid=Depends(scope), once: bool=False):
        return StreamingResponse(bus.subscribe(after_cursor=bus.cursor, epoch=bus.epoch, channel='web',
            session_id=sid, once=once),media_type='text/event-stream')
