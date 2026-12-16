"""Opt-in Web confirmation gate for a source update. Never starts an update."""

import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

_SHA = re.compile(r"[0-9a-f]{40}")
_TAG = re.compile(r"v(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
_ID = re.compile(r"[A-Za-z0-9_-]{43}")
_TTL = 60
_MAX_PENDING = 64
_MAX_BODY = 128


@dataclass(frozen=True)
class SourceUpdatePreview:
    instance_id: str
    current_tag: str
    current_commit: str
    target_tag: str
    target_commit: str
    notes: str
    risk: str


@dataclass(frozen=True)
class _Ticket:
    owner_session: str
    preview: SourceUpdatePreview
    expires: float


def _valid(preview):
    if type(preview) is not SourceUpdatePreview or preview.risk != "non_breaking":
        return False
    if any(type(value) is not str for value in (
        preview.instance_id, preview.current_tag, preview.current_commit,
        preview.target_tag, preview.target_commit, preview.notes,
    )):
        return False
    current, target = _TAG.fullmatch(preview.current_tag), _TAG.fullmatch(preview.target_tag)
    return bool(
        re.fullmatch(r"[A-Za-z0-9_-]{1,128}", preview.instance_id)
        and current and target and tuple(map(int, target.groups())) > tuple(map(int, current.groups()))
        and _SHA.fullmatch(preview.current_commit) and _SHA.fullmatch(preview.target_commit)
        and preview.current_commit != preview.target_commit
        and 0 < len(preview.notes) <= 4096 and preview.notes.strip()
        and not any(0xD800 <= ord(c) <= 0xDFFF for c in preview.notes)
    )


def _origin(origin):
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError as exc:
        raise ValueError("Expected the fixed deployment origin") from exc
    if (
        parts.scheme not in {"http", "https"} or not parts.hostname
        or parts.username is not None or parts.password is not None
        or port == 0 or any(c.isspace() or ord(c) < 32 for c in origin)
        or origin != f"{parts.scheme}://{parts.netloc}" or "\\" in origin
    ):
        raise ValueError("Expected the fixed deployment origin")
    return origin


def _reply(state, code=200, **data):
    return JSONResponse({"state": state, "update_started": False, **data},
                        status_code=code, headers={"Cache-Control": "no-store"})


async def _request_body(request):
    if request.url.query or request.headers.getlist("content-type") != ["application/json"]:
        raise ValueError("Expected small JSON and no query")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > _MAX_BODY:
            raise ValueError("Body too large")
        raw.extend(chunk)

    def no_duplicates(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate fields")
        return result

    # The body is a JSON object even when preparing a ticket; IDs are never in URLs.
    return json.loads(raw, object_pairs_hook=no_duplicates)


def source_update_router(
    *,
    deployment_origin: str,
    verify_owner: Callable[[Request], str | None],
    preview: Callable[[], SourceUpdatePreview | None],
    revalidate: Callable[[], SourceUpdatePreview | None],
) -> APIRouter:
    """Opt in only with existing trusted deployment authentication and read-only state.

    verify_owner returns a stable non-secret authenticated owner/session ID, not
    an unverified header or the user's credential. preview returns a verified
    snapshot; revalidate independently rechecks the installed identity, the
    same-repository immutable tag and verified notes/risk. No callbacks execute
    actions. Tickets are single-process, memory-only and lost on restart.
    """
    expected_origin = _origin(deployment_origin)
    router = APIRouter(prefix="/api/v1/user/source-update")
    tickets: dict[str, _Ticket] = {}
    lock = threading.Lock()

    def prune(now):
        for key in [key for key, ticket in tickets.items() if ticket.expires <= now]:
            del tickets[key]

    async def owner(request):
        if (
            request.headers.getlist("origin") != [expected_origin]
            or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
        ):
            return None, _reply("forbidden", 403)
        try:
            session_id = await run_in_threadpool(verify_owner, request)
        except Exception:
            return None, _reply("unavailable", 503)
        if type(session_id) is not str or not 0 < len(session_id) <= 128:
            return None, _reply("unauthorized", 401)
        return session_id, None

    @router.post("/prepare")
    async def prepare(request: Request):
        session_id, rejection = await owner(request)
        if rejection is not None:
            return rejection
        try:
            if await _request_body(request) != {}:
                raise ValueError("Expected empty object")
        except (ValueError, UnicodeError):
            return _reply("invalid_request", 400)
        try:
            update = await run_in_threadpool(preview)
        except Exception:
            return _reply("unavailable", 503)
        if not _valid(update):
            return _reply("unavailable", 503)
        with lock:
            now = time.monotonic()
            prune(now)
            if len(tickets) >= _MAX_PENDING:
                return _reply("busy", 429)
            key = secrets.token_urlsafe(32)
            tickets[key] = _Ticket(session_id, update, now + _TTL)
        return _reply("awaiting_confirmation", id=key, expires_in=_TTL, preview=asdict(update))

    @router.post("/confirm")
    async def confirm(request: Request):
        session_id, rejection = await owner(request)
        if rejection is not None:
            return rejection
        try:
            body = await _request_body(request)
            if type(body) is not dict or set(body) != {"id"}:
                raise ValueError("Expected confirmation ID")
            key = body["id"]
            if type(key) is not str or _ID.fullmatch(key) is None:
                raise ValueError("Invalid confirmation ID")
        except (ValueError, UnicodeError):
            return _reply("invalid_request", 400)
        with lock:
            prune(time.monotonic())
            ticket = tickets.get(key)
            if ticket is None or ticket.owner_session != session_id:
                return _reply("invalid_confirmation", 409)
        try:
            fresh = await run_in_threadpool(revalidate)
        except Exception:
            fresh = None
        with lock:
            prune(time.monotonic())
            if tickets.get(key) is not ticket:
                return _reply("invalid_confirmation", 409)
            del tickets[key]
            if not _valid(fresh) or fresh != ticket.preview:
                return _reply("unavailable", 503)
        return _reply("verified")

    return router
