"""An opt-in loopback API, not a proxy to any control-plane router."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import socket
import unicodedata
from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from pivot_app.actions import publish_task
from pivot_app.decision import Dispatch
from pivot_app.turns import make_plan
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.placement import PORTABLE_OS
from pivot_ledger.redact import redact_text
from pivot_ledger.tasks import create_task_in_tx
from pivot_ledger.types import sha256_text, utcnow

HOST = "127.0.0.1"
SESSION = "user:primary"
SCOPE = "super_dispatch_v1"
REQUEST_ID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}")
STATES = {"queued", "working", "waiting", "done", "failed", "cancelled"}
PHASES = STATES | {"planning", "dependency", "approval", "clarify", "review", "rework",
                   "retrying", "suspended", "probe"}
logger = logging.getLogger(__name__)


def _fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


async def _checked_request(request, config):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415)
    lengths = request.headers.getlist("content-length")
    if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0]) or int(lengths[0]) > 24576:
        raise HTTPException(413)
    try:
        body = await request.body()
        if len(body) != int(lengths[0]):
            raise ValueError
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_fields)
        if (not isinstance(obj, dict) or set(obj) != {"request_id", "goal", "confirm_sha256"}
                or not all(isinstance(v, str) for v in obj.values())):
            raise ValueError
        goal = obj["goal"]
        if (not REQUEST_ID.fullmatch(obj["request_id"]) or not goal.strip() or len(goal) > 4000
                or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c not in "\n\t" for c in goal)
                or any(token in goal for token in (config.query_token, config.dispatch_token))
                or redact_text(goal) != goal or sha256_text(goal) != obj["confirm_sha256"]):
            raise ValueError
    except (ValueError, RecursionError):
        raise HTTPException(422) from None
    return obj


def _builtin(state):
    """Only the single packaged template; never an extra search path or a private import."""
    directory = state.settings.root_dir / "plugins"
    policy = directory / "input-only.json"
    if directory.is_symlink() or policy.is_symlink() or not policy.is_file():
        raise HTTPException(409)
    try:
        data = json.loads(policy.read_text(encoding="utf-8"), object_pairs_hook=_fields)
        if (not isinstance(data, dict) or set(data) != {"plugin"}
                or not re.fullmatch("[a-z][a-z0-9-]{0,47}", data["plugin"])):
            raise ValueError
    except (OSError, ValueError, TypeError, RecursionError):
        raise HTTPException(409) from None
    name = data["plugin"]
    plugin = state.plugins.get(name)
    root = directory / name
    if (not plugin or plugin.root_dir != root or root.is_symlink()
            or plugin.manifest.name != name or plugin.manifest.access != "readonly"
            or plugin.manifest.outputs != ["report"] or plugin.manifest.runner.executor != "claude-code"):
        raise HTTPException(409)
    return plugin


def _create(db, state, key, goal):
    pause = db.get(S.Setting, ("runtime", "paused"))
    if pause and pause.value.get("paused"):
        raise HTTPException(409)
    plugin = _builtin(state)
    # Compile through the same structured handoff as a trusted, built-in result action.
    # Never send the text to the general conversational command/remember router.
    decision = Dispatch(plugin=plugin.manifest.name, title="只读分析 · " + key[-12:], goal=goal)
    plan = make_plan(key, "super-agent", 1, decision, state.plugins, ledger=state.ledger)
    effect, = plan.effects
    spec = effect.task
    if (not spec or not spec.coordinated or spec.access != "readonly" or spec.plugin != plugin.manifest.name
            or spec.plugin_sha256 != plugin.sha256 or spec.executor != "claude-code" or spec.repo
            or spec.attachments or spec.references or spec.after_task or spec.after_tasks or spec.continue_task):
        raise HTTPException(409)
    # The Web template is portable. The isolated CLI contract is still Linux-only.
    requirements = tuple(req for req in spec.requires if req not in (PORTABLE_OS, "os=linux"))
    spec = replace(spec, session_id=SESSION, request=goal, requires=(*requirements, "os=linux", "input_only_v1=True"))
    view = create_task_in_tx(db, key, spec, spec.title, goal)
    task = db.get(S.Task, view.id)
    task.dispatch_spec = {**task.dispatch_spec, "input_only_v1": True}
    return view


def _status(db, saved, request_id):
    # Returning the task's unfiltered detail would disclose messages, equipment,
    # model-generated strings, artifacts and subsequent iterations.
    task = db.get(S.Task, saved["task_id"])
    if not task or task.session_id != SESSION:
        raise HTTPException(404)
    result = {"request_id": request_id, "task_id": task.id}
    spec = task.dispatch_spec
    if (task.iteration != saved["iteration"] or not spec or spec.get("input_only_v1") is not True or task.access != "readonly"
            or task.plugin != spec.get("plugin") or spec.get("requirements", {}).get("revision", 1) != 1
            or sha256_text(spec.get("request", "")) != saved["digest"]):
        return dict(result, state="superseded", phase=None, updated_at=None, needs_attention=None)
    if task.state not in STATES:
        raise HTTPException(409)
    phase = task.phase if task.phase in PHASES else None
    if task.state in {"queued", "working"}:
        jobs = set(db.scalars(select(S.Job.state).where(S.Job.task_id == task.id,
                   S.Job.iteration == task.iteration, S.Job.state.in_(("pending", "leased")))))
        if jobs == {"pending"}:
            phase = "waiting"
    return dict(result, state=task.state, phase=phase, updated_at=task.updated_at.isoformat(),
                needs_attention=task.state in {"waiting", "failed"})


def _request(state, request_id, submission=None):
    key = state.settings.super_agent.caller + ":" + request_id
    created = None
    with (state.ledger._tx() if submission else state.ledger.readonly()) as db:
        if submission:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": SCOPE + ":" + key})
        receipt = db.get(S.Idempotency, (SCOPE, key))
        if receipt:
            if submission and receipt.result["digest"] != submission["confirm_sha256"]:
                raise HTTPException(409)
        elif submission:
            created = _create(db, state, key, submission["goal"])
            receipt = S.Idempotency(scope=SCOPE, key=key, created_at=utcnow(), result={
                "digest": submission["confirm_sha256"], "task_id": created.id, "iteration": created.iteration})
            db.add(receipt)
        else:
            raise HTTPException(404)
        result = _status(db, receipt.result, request_id)
    if created:
        publish_task(state.bus, created)
    if submission:
        result["duplicate"] = created is None
    return JSONResponse(result, status_code=201 if created else 200)


def create_api(state):
    """Only this application is bound to the extra port; shared ledger, bus and runtime."""
    config = state.settings.super_agent
    if not config:
        raise ValueError("listener not enabled")
    api = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    @api.middleware("http")
    async def authorize(request: Request, call_next):
        headers = request.headers
        if (not request.client or request.client.host != HOST or request.scope.get("query_string")
                or headers.getlist("host") != [f"{HOST}:{config.port}"]
                or any(k in {"cookie", "origin", "referer", "forwarded", "x-real-ip", "transfer-encoding"}
                       or k.startswith(("x-forwarded-", "sec-fetch-")) for k in headers)):
            return JSONResponse({"error": "forbidden"}, 403)
        expected = config.dispatch_token if request.method == "POST" else config.query_token
        auth = headers.getlist("authorization")
        if len(auth) != 1 or not secrets.compare_digest(auth[0].encode(), b"Bearer " + expected.encode()):
            return JSONResponse({"error": "unauthorized"}, 401)
        try:
            response = await call_next(request)
        except Exception:
            response = JSONResponse({"error": "unavailable"}, 503)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @api.get("/v1/requests/{request_id}")
    def status(request_id: str):
        if not REQUEST_ID.fullmatch(request_id):
            raise HTTPException(404)
        return _request(state, request_id)

    @api.post("/v1/dispatch")
    async def dispatch(request: Request):
        submission = await _checked_request(request, config)
        try:
            return await asyncio.to_thread(_request, state, submission["request_id"], submission)
        except LedgerError as exc:
            raise HTTPException(exc.status) from None

    return api


class _LocalServer(uvicorn.Server):
    # The enclosing control plane owns process signals.
    def capture_signals(self):
        return nullcontext()


@asynccontextmanager
async def listen(app):
    cfg = app.state.settings.super_agent
    server = _LocalServer(uvicorn.Config(create_api(app.state), host=HOST, port=cfg.port,
        proxy_headers=False, access_log=False, log_config=None, lifespan="off", ws="none",
        limit_concurrency=32, timeout_graceful_shutdown=5))
    # Pre-bind: a conflict must not invoke uvicorn's standalone sys.exit or
    # redirect the client to another port.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((HOST, cfg.port))
        except OSError:
            logger.error("Super Agent port unavailable; listener disabled")
            yield
            return
        running = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started and not running.done():
                await asyncio.sleep(.01)
            if not server.started:
                logger.error("Super Agent listener did not start")
            yield
        finally:
            server.should_exit = True
            await asyncio.gather(running, return_exceptions=True)
