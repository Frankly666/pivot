"""The only browser inputs to the release controller are action and one-use token."""
from collections.abc import Callable
import json
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .discovery import ReleasePreview
from .manifest import UpdateError, strict_object

CONTROL_PREFIX = "/api/v1/user/cloud/release"
CONTROL_ROUTES = frozenset(("POST", CONTROL_PREFIX + "/" + action) for action in ("check", "confirm", "cancel"))
HEADERS = {"Cache-Control": "no-store"}


async def _parse_control_nonce(request: Request, action: str) -> str | None:
    headers = request.headers
    formats = headers.getlist("content-type")
    if (request.url.query or len(formats) != 1 or formats[0].split(";", 1)[0] != "application/json"
            or headers.getlist("x-pivot-intent") != ["cloud"]):
        raise HTTPException(403, "更新动作仅限同源工作台", headers=HEADERS)
    sizes = headers.getlist("content-length")
    if (len(sizes) != 1 or not re.fullmatch(r"[1-9][0-9]{0,2}", sizes[0])
            or int(sizes[0]) > 512 or "transfer-encoding" in headers):
        raise HTTPException(413, "更新动作体量异常", headers=HEADERS)
    raw = await request.body()
    try:
        data = json.loads(raw, object_pairs_hook=strict_object)
        key = "confirmation" if action == "confirm" else "operation_id" if action == "cancel" else None
        if not isinstance(data, dict) or len(raw) != int(sizes[0]) or set(data) != ({key} if key else set()):
            raise ValueError
        nonce = data[key] if key else None
        if key and (not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,100}", nonce)):
            raise ValueError
    except (ValueError, UpdateError, UnicodeError, RecursionError) as error:
        raise HTTPException(422, "更新确认无效", headers=HEADERS) from error
    return nonce


def register_release_status(app: FastAPI, *, authorize: Callable[[Request], None],
                            read: Callable[[], ReleasePreview] | None = None,
                            control=None, authorized_binding=None):
    @app.get("/api/v1/user/release-status", include_in_schema=False)
    def release_status(request: Request):
        try:
            authorize(request)
            if control is not None and authorized_binding is not None:
                authorized_binding(request)
                return JSONResponse(control.read(), headers=HEADERS)
        except HTTPException as error:
            raise HTTPException(403, "需要主人会话", headers=HEADERS) from error
        except (OSError, UpdateError):
            data = ReleasePreview(None, "unchecked").dto()
            return JSONResponse({**data, "controller_unavailable": True}, status_code=503, headers=HEADERS)
        view = read() if read is not None else ReleasePreview(None, "unconfigured")
        return JSONResponse(view.dto(), headers=HEADERS)

    if control is None or authorized_binding is None:
        return

    def route(action):
        async def endpoint(request: Request):
            try:
                binding = authorized_binding(request)
            except HTTPException as error:
                raise HTTPException(403, "需要主人会话", headers=HEADERS) from error
            nonce = await _parse_control_nonce(request, action)
            try:
                if action == "check":
                    result = await run_in_threadpool(control.check, binding)
                elif action == "confirm":
                    result = await run_in_threadpool(control.confirm, nonce, binding)
                else:
                    result = await run_in_threadpool(control.cancel, nonce, binding)
            except (OSError, UpdateError) as error:
                raise HTTPException(409, "更新动作未被接受，请刷新状态", headers=HEADERS) from error
            return JSONResponse(result, status_code=202 if action == "confirm" else 200, headers=HEADERS)
        return endpoint

    for action in ("check", "confirm", "cancel"):
        app.add_api_route(CONTROL_PREFIX + "/" + action, route(action), methods=["POST"], include_in_schema=False)
