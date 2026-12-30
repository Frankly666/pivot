"""An opt-in loopback API, not a proxy to any control-plane router."""
from __future__ import annotations
import asyncio, json, logging, re, secrets, socket, unicodedata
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
HOST, SESSION, SCOPE = "127.0.0.1", "user:primary", "super_dispatch_v1"
REQUEST_ID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}")
STATES = {"queued", "working", "waiting", "done", "failed", "cancelled"}
PHASES = STATES | {"planning", "dependency", "approval", "clarify", "review", "rework", "retrying", "suspended", "probe"}
logger = logging.getLogger(__name__)
def _fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj
def _checked_headers(request, config):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415)
    lengths = request.headers.getlist("content-length")
    valid = len(lengths) == 1 and re.fullmatch(r"[0-9]{1,5}", lengths[0] if lengths else "") is not None
    valid &= int(lengths[0]) <= 24576 if lengths else False
    if not valid:
        raise HTTPException(413)
    return int(lengths[0])
async def _checked_request(request, config):
    size = _checked_headers(request, config)
    try:
        body = await request.body()
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_fields)
        goal = obj.get("goal", "")
        valid = len(body) == size and isinstance(obj, dict) and set(obj) == {"request_id", "goal", "confirm_sha256"}
        valid &= all(isinstance(v, str) for v in obj.values()) and REQUEST_ID.fullmatch(obj["request_id"]) is not None
        valid &= bool(goal.strip()) and len(goal) <= 4000
        valid &= not any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c not in "\n\t" for c in goal)
        valid &= not any(token in goal for token in (config.query_token, config.dispatch_token))
        valid &= redact_text(goal) == goal and sha256_text(goal) == obj["confirm_sha256"]
        if not valid:
            raise ValueError
    except (ValueError, KeyError, RecursionError, UnicodeError):
        raise HTTPException(422) from None
    return obj
def _builtin(state):
    directory, policy = state.settings.root_dir / "plugins", state.settings.root_dir / "plugins" / "input-only.json"
    if directory.is_symlink() or policy.is_symlink() or not policy.is_file():
        raise HTTPException(409)
    try:
        data = json.loads(policy.read_text(encoding="utf-8"), object_pairs_hook=_fields)
        if not isinstance(data, dict) or set(data) != {"plugin"} or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", data["plugin"]):
            raise ValueError
    except (OSError, ValueError, TypeError, RecursionError):
        raise HTTPException(409) from None
    name, plugin, root = data["plugin"], state.plugins.get(data["plugin"]), directory / data["plugin"]
    valid = bool(plugin and plugin.root_dir == root and not root.is_symlink())
    valid = valid and plugin.manifest.name == name and plugin.manifest.access == "readonly" and plugin.manifest.outputs == ["report"]
    if not valid or plugin.manifest.runner.executor != "claude-code":
        raise HTTPException(409)
    return plugin
def _create(db, state, key, goal):
    pause = db.get(S.Setting, ("runtime", "paused"))
    if pause and pause.value.get("paused"):
        raise HTTPException(409)
    plugin = _builtin(state)
    decision = Dispatch(plugin=plugin.manifest.name, title="只读分析 · " + key[-12:], goal=goal)
    effect, = make_plan(key, "super-agent", 1, decision, state.plugins, ledger=state.ledger).effects
    spec = effect.task
    checks = (spec and spec.coordinated and spec.access == "readonly" and spec.plugin == plugin.manifest.name
              and spec.plugin_sha256 == plugin.sha256 and spec.executor == "claude-code" and not spec.repo
              and not any((spec.attachments, spec.references, spec.after_task, spec.after_tasks, spec.continue_task)))
    if not checks:
        raise HTTPException(409)
    reqs = tuple(req for req in spec.requires if req not in (PORTABLE_OS, "os=linux"))
    spec = replace(spec, session_id=SESSION, request=goal, requires=(*reqs, "os=linux", "input_only_v1=True"))
    view = create_task_in_tx(db, key, spec, spec.title, goal)
    task = db.get(S.Task, view.id)
    task.dispatch_spec = {**task.dispatch_spec, "input_only_v1": True}
    return view
def _status(db, saved, request_id):
    task = db.get(S.Task, saved["task_id"])
    if not task or task.session_id != SESSION:
        raise HTTPException(404)
    result, spec = {"request_id": request_id, "task_id": task.id}, task.dispatch_spec
    valid = (task.iteration == saved["iteration"] and spec and spec.get("input_only_v1") is True and task.access == "readonly"
             and task.plugin == spec.get("plugin") and spec.get("requirements", {}).get("revision", 1) == 1
             and sha256_text(spec.get("request", "")) == saved["digest"])
    if not valid:
        return dict(result, state="superseded", phase=None, updated_at=None, needs_attention=None)
    if task.state not in STATES:
        raise HTTPException(409)
    phase = task.phase if task.phase in PHASES else None
    jobs = select(S.Job.state).where(S.Job.task_id == task.id, S.Job.iteration == task.iteration, S.Job.state.in_(("pending", "leased")))
    if task.state in {"queued", "working"} and set(db.scalars(jobs)) == {"pending"}:
        phase = "waiting"
    return dict(result, state=task.state, phase=phase, updated_at=task.updated_at.isoformat(), needs_attention=task.state in {"waiting", "failed"})
def _request(state, request_id, submission=None):
    key, created = state.settings.super_agent.caller + ":" + request_id, None
    with (state.ledger._tx() if submission else state.ledger.readonly()) as db:
        if submission:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": SCOPE + ":" + key})
        receipt = db.get(S.Idempotency, (SCOPE, key))
        if receipt and submission and receipt.result["digest"] != submission["confirm_sha256"]:
            raise HTTPException(409)
        if not receipt and submission:
            created = _create(db, state, key, submission["goal"])
            receipt = S.Idempotency(scope=SCOPE, key=key, created_at=utcnow(), result={ "digest": submission["confirm_sha256"], "task_id": created.id,
                "iteration": created.iteration})
            db.add(receipt)
        elif not receipt:
            raise HTTPException(404)
        result = _status(db, receipt.result, request_id)
    if created:
        publish_task(state.bus, created)
    if submission:
        result["duplicate"] = created is None
    return JSONResponse(result, status_code=201 if created else 200)
def create_api(state):
    config = state.settings.super_agent
    if not config:
        raise ValueError("listener not enabled")
    api = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    @api.middleware("http")
    async def authorize(request: Request, call_next):
        headers = request.headers
        forbidden = (not request.client or request.client.host != HOST or request.scope.get("query_string")
                     or headers.getlist("host") != [f"{HOST}:{config.port}"]
                     or any(k in {"cookie", "origin", "referer", "forwarded", "x-real-ip", "transfer-encoding"}
                            or k.startswith(("x-forwarded-", "sec-fetch-")) for k in headers))
        if forbidden:
            return JSONResponse({"error": "forbidden"}, 403)
        expected, auth = (config.dispatch_token if request.method == "POST" else config.query_token), headers.getlist("authorization")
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
    def capture_signals(self):
        return nullcontext()
@asynccontextmanager
async def listen(app):
    cfg = app.state.settings.super_agent
    server = _LocalServer(uvicorn.Config(create_api(app.state), host=HOST, port=cfg.port,
        proxy_headers=False, access_log=False, log_config=None, lifespan="off", ws="none", limit_concurrency=32, timeout_graceful_shutdown=5))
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
