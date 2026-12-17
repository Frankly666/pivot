from __future__ import annotations

import asyncio
from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from pivot_ledger.feedback import CommandConflict, FeedbackStore
from .contracts import LIMIT, HistoryItem, Receipt, Submission


def owner(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        device = UUID(request.headers.get("X-Feedback-Device", ""))
        if device.version != 4:
            raise ValueError
    except ValueError:
        raise HTTPException(403, "需要本机反馈标识。") from None
    return sha256(b"user:primary/feedback/" + device.bytes).hexdigest()


def save(store, device, data):
    try:
        submission = Submission.model_validate_json(data)
        images, types = submission.unpack()
    except ValueError as exc:
        if str(exc) == "sensitive":
            raise HTTPException(422, "描述中可能包含凭据，请移除敏感内容后再提交。") from None
        raise HTTPException(422, "请填写描述或添加有效的 PNG、JPEG 截图，单张不超过 8 MB。") from None
    try:
        return Receipt(id=store.accept(device, submission.command, submission.description, images, types))
    except CommandConflict:
        raise HTTPException(409, "该提交编号已使用。") from None
    except Exception:
        # Driver errors may carry bound parameters, including original screenshots.
        raise HTTPException(503, "暂时无法保存，请稍后重试。") from None


def router(store: FeedbackStore, wake: asyncio.Event):
    api = APIRouter(prefix="/api/v1/user/feedback", tags=["feedback"])

    @api.post("", response_model=Receipt)
    async def submit(request: Request, device=Depends(owner)):
        # Bound the encoded request before JSON validation. Never echo invalid user data.
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > LIMIT * 4 // 3 + 65536:
                raise HTTPException(413, "截图合计不能超过 12 MB。")
            data.extend(chunk)
        receipt = await asyncio.to_thread(save, store, device, data)
        wake.set()
        return receipt

    @api.get("", response_model=list[HistoryItem])
    def history(offset: int = Query(0, ge=0), device=Depends(owner)):
        return store.history(device, offset)

    @api.get("/{item}/images/{index}", response_class=Response, responses={
        200: {"content": {
            "image/png": {"schema": {"type": "string", "format": "binary"}},
            "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
        }},
    })
    def original(item: UUID, index: int, device=Depends(owner)):
        row = store.image(device, item, index) if 0 <= index < 6 else None
        if not row:
            raise HTTPException(404, "未找到截图。")
        return Response(row.data, media_type=row.mime, headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        })

    return api
