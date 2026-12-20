"""Worker wire protocol routes (/api/v1/worker/*) with HMAC+nonce+timestamp auth (03 §5)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from pivot_app.plugin import PluginRegistry
from pivot_app.attachments import AttachmentStore
from pivot_app.settings import AppSettings, WORKER_CLAIM_WAIT_SECONDS, WORKER_TIMESTAMP_SKEW_SECONDS
from pivot_app.sse import EventBus
from pivot_app.actions import ActionProjector, bind
from pivot_ledger import Ledger, LedgerError
from pivot_ledger import schema as S
from pivot_ledger.placement import executor_available
from pivot_ledger.repo_pin import valid_pin
from pivot_ledger.event_fields import is_reasoning_detail


class EnrollReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    join_code: str
    name: str
    labels: dict[str, Any] = Field(default_factory=dict)
    capacity: int = Field(default=1, ge=1, le=32)


class ClaimReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    free_slots: int = Field(ge=0, le=32)
    labels: dict[str, Any] = Field(default_factory=dict)
    executors: list[dict[str, Any]] = Field(default_factory=list)
    capabilities: dict[str, bool] = Field(default_factory=dict)
    pinned_repos: dict[str, str] = Field(default_factory=dict, max_length=16)

    @field_validator("capabilities", mode="before")
    @classmethod
    def strict_capabilities(cls, value):
        if isinstance(value, dict):
            return {key: (entry is True) if key in {"input_only_v1", "pinned_repo_v1", "text_review_v1"} else entry
                    for key, entry in value.items()}
        return value


def _claim_labels(req: ClaimReq) -> dict[str, Any]:
    """The latest probe overrides static labels, including when the binary disappeared."""
    merged = {k: v for k, v in req.labels.items() if not k.startswith("executor:") or executor_available(v)}
    reports = {ex["name"]: ex for ex in req.executors if isinstance(ex.get("name"), str) and ex["name"]}
    for name, report in reports.items():
        key = f"executor:{name}"
        version = report.get("version", "1")  # Legacy name-only inventories did not report versions.
        if not executor_available(version):
            merged.pop(key, None)
            continue
        merged[key] = str(version)
        if report.get("attachment_input") is True:
            merged["attachment_input"] = True
    if req.capabilities.get("readonly_only"):
        merged["readonly_only"] = True
    # Neither a copied static label nor a compatible version alone enables a restricted mode.
    merged.pop("text_review_v1", None)
    if (req.capabilities.get("text_review_v1") is True and req.capabilities.get("readonly_only")
            and merged.get("os") in ("linux", "darwin")
            and executor_available(reports.get("claude-code", {}).get("version"))):
        merged["text_review_v1"] = True
    merged.pop("terminal", None)
    merged.pop("input_only_v1", None)
    merged.pop("pinned_repo_v1", None)
    linux = merged.get("os") == "linux"
    if merged.get("os") in ("linux", "darwin") and req.capabilities.get("terminal"):
        merged["terminal"] = True
    if (linux and req.capabilities.get("input_only_v1") is True
            and reports.get("claude-code", {}).get("version") in ("2.1.332", "2.1.332 (Claude Code)")):
        merged["input_only_v1"] = True
    return merged


def _verify_worker_hmac(ledger: Ledger, *, worker_id: str, nonce: str, timestamp: str, signature: str, method: str, path: str, body: bytes) -> None:
    if not (worker_id and nonce and timestamp and signature):
        raise HTTPException(status_code=401, detail="missing worker auth headers")
    try:
        ts = int(timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="invalid timestamp")
    if abs(int(time.time()) - ts) > WORKER_TIMESTAMP_SKEW_SECONDS:
        raise HTTPException(status_code=401, detail="timestamp skew exceeded")
    secret = ledger.verify_worker_secret(worker_id)
    if not secret:
        raise HTTPException(status_code=401, detail="unknown or revoked worker")
    if not ledger.check_worker_nonce(worker_id, nonce):
        raise HTTPException(status_code=401, detail="replayed nonce")
    body_hash = hashlib.sha256(body).hexdigest()
    msg = f"{method}|{path}|{timestamp}|{nonce}|{body_hash}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=401, detail="invalid signature")


async def _auth_worker(request: Request, ledger: Ledger, *, max_bytes: int | None = None) -> tuple[str, bytes]:
    if max_bytes is None:
        body = await request.body()
    else:
        chunks = bytearray()
        async for chunk in request.stream():
            if len(chunks) + len(chunk) > max_bytes:
                raise HTTPException(413, "request too large")
            chunks.extend(chunk)
        body = bytes(chunks)
    wid = request.headers.get("X-Pivot-Worker", "")
    _verify_worker_hmac(
        ledger, worker_id=wid, nonce=request.headers.get("X-Pivot-Nonce", ""),
        timestamp=request.headers.get("X-Pivot-Timestamp", ""), signature=request.headers.get("X-Pivot-Signature", ""),
        method=request.method.upper(), path=request.url.path, body=body,
    )
    if wid.startswith("wrk_text_") and request.method == "GET":
        raise HTTPException(403, "文本助手不能下载文件")
    return wid, body


def _allowed_repos(req, worker_id, projects):
    if req.capabilities.get("pinned_repo_v1") is not True or req.labels.get("os") != "linux":
        return {}
    return {key: sha for key, sha in req.pinned_repos.items()
            if valid_pin({"key": key, "base_sha": sha}) and key in projects and worker_id in projects[key].worker_ids}


def _register_claim_and_events(router: APIRouter, ledger: Ledger, bus: EventBus, projector: ActionProjector, terminals: Any | None = None, *, projects=None) -> None:
    @router.post("/enroll")
    def enroll(req: EnrollReq, request: Request) -> dict[str, Any]:
        try:
            if request.scope.get("pivot.text_enrollment"):
                return ledger.enroll(req.join_code, "Pivot · 文本助手", {}, 1, require_text=True).model_dump(mode="json")
            return ledger.enroll(req.join_code, req.name, req.labels, req.capacity).model_dump(mode="json")
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)

    @router.post("/claim")
    async def claim(request: Request, wait_s: int = 0) -> Response:
        wid, body = await _auth_worker(request, ledger)
        req = ClaimReq.model_validate_json(body or b"{}")
        labels = _claim_labels(req)
        if wid.startswith("wrk_text_"):
            if labels.get("text_review_v1") is not True:
                await asyncio.to_thread(ledger.update_worker_presence, wid, labels={})
                return Response(status_code=204)
            labels = {k: labels[k] for k in ("os", "executor:claude-code", "text_review_v1", "readonly_only",
                                            "coordinator_v1", "review:workbuddy/hy4std",
                                            "review:workbuddy/hy4flash") if k in labels}
        else:
            labels.pop("text_review_v1", None)
        await asyncio.to_thread(ledger.update_worker_presence, wid, labels=labels)
        input_only = labels.get("input_only_v1") is True
        reported_os = str(labels.get("os") or "")
        repos = _allowed_repos(req, wid, projects or {})
        claim_scope = {"pinned_repos": repos} if repos else {}
        res = await asyncio.to_thread(
            ledger.claim_job, wid, req.free_slots, input_only=input_only, reported_os=reported_os, **claim_scope
        )
        deadline = time.monotonic() + min(max(0, wait_s), WORKER_CLAIM_WAIT_SECONDS)
        wake_state = getattr(request.app.state, "worker_wake", None)
        while res.job_id is None and req.free_slots > 0 and time.monotonic() < deadline:
            remaining = max(0.0, deadline - time.monotonic())
            if wake_state is not None:
                seen_gen = wake_state["gen"]
                event = wake_state["event"]
                if wake_state["gen"] == seen_gen:
                    try:
                        await asyncio.wait_for(event.wait(), timeout=min(remaining, 5.0))
                    except asyncio.TimeoutError:
                        pass
            else:
                await asyncio.sleep(min(remaining, 0.5))
            res = await asyncio.to_thread(
                ledger.claim_job, wid, req.free_slots, input_only=input_only, reported_os=reported_os, **claim_scope
            )
        if res.job_id is None:
            return Response(status_code=204)
        projector.publish(bus, res.task_id or "")
        env = dict(res.envelope or {})
        pin = env.get("repo")
        if env.get("access") == "worktree" and valid_pin(pin):
            project = (projects or {}).get(pin["key"])
            if project and project.git_snapshot_paths and repos.get(pin["key"]) == pin["base_sha"]:
                env["git_snapshot_paths"] = project.git_snapshot_paths
        return Response(content=json.dumps({**env, "lease_token": res.lease_token}, ensure_ascii=False), media_type="application/json")

    @router.post("/events")
    async def ingest_event(request: Request, x_pivot_lease: str = Header(default="")) -> dict[str, Any]:
        wid, body = await _auth_worker(request, ledger)
        payload = json.loads(body.decode("utf-8"))
        if x_pivot_lease:
            payload["lease_token"] = x_pivot_lease
        ack = ledger.ingest_event(wid, payload)
        if ack.status=='accepted' and payload.get('kind')=='progress' and payload.get('summary','').startswith('watchdog:'):
            from pivot_app.probe import inspect_signal
            if await inspect_signal(ledger,request.app.state.runner,payload):
                ack = ack.model_copy(update={'cancel':True})
        if ack.status == "accepted" and (payload.get("kind") != "heartbeat" or payload.get("detail",{}).get("workspace_path")):
            with ledger.readonly() as db:
                j = db.get(S.Job, payload.get("job_id"))
                task = db.get(S.Task, j.task_id) if j is not None else None
            if j is not None:
                # A real `type=thinking` frame is a `progress` event carrying
                # `detail.kind=reasoning`; publish it as a reasoning message right
                # after the ledger accepted the event, before the task card refresh.
                detail = payload.get("detail")
                if is_reasoning_detail(detail):
                    from pivot_app.actions import publish_reasoning
                    publish_reasoning(bus, j.task_id, task.session_id if task is not None else "user:primary")
                projector.publish(bus, j.task_id, gates=True)
        reply = ack.model_dump(mode="json")
        return reply


def _register_blobs(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, settings: AppSettings) -> None:
    @router.get("/attachments/{handle}")
    async def read_attachment(handle: str, request: Request, job_id: str, fencing_token: int, x_pivot_lease: str = Header(default="")) -> Response:
        wid, _ = await _auth_worker(request, ledger)
        try:
            _meta, data = AttachmentStore(ledger, settings).read(handle, worker=(wid, job_id, fencing_token, x_pivot_lease))
            return Response(content=data, media_type="application/octet-stream", headers={"Cache-Control": "private, no-store"})
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)

    @router.put("/artifacts/{sha256}")
    async def upload_artifact(sha256: str, request: Request, x_pivot_job: str = Header(default=""), x_pivot_lease: str = Header(default=""), x_pivot_kind: str = Header(default="file"), x_pivot_title: str = Header(default="artifact")) -> dict[str, Any]:
        from urllib.parse import unquote
        wid, body = await _auth_worker(request, ledger)
        if len(body) > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="artifact too large")
        if hashlib.sha256(body).hexdigest() != sha256:
            raise HTTPException(status_code=422, detail="sha256 mismatch")
        # Called under the current lease, before registration. Readers must
        # never see a partially written copy, even on a repeated upload.
        def persist():
            root = settings.artifacts_dir
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                path = Path(tmp) / sha256
                path.write_bytes(body)
                path.replace(root / sha256)

        try:
            ref = await asyncio.to_thread(ledger.put_artifact, wid, x_pivot_job, sha256, x_pivot_kind,
                                           unquote(x_pivot_title), len(body), lease_token=x_pivot_lease, persist=persist)
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
        return ref.model_dump(mode="json")

    @router.get("/artifacts/{sha256}")
    async def download_artifact(sha256: str, request: Request) -> Response:
        await _auth_worker(request, ledger)
        # A `<digest>.blob` name is a skill's text (ADR-0006), verified by its digest; anything else is an artifact.
        if sha256.endswith(".blob"):
            from pivot_app.capabilities import CapabilityStore

            try:
                return Response(content=CapabilityStore(ledger, settings).read(sha256[:-5]), media_type="application/octet-stream", headers={"Cache-Control": "private, no-store"})
            except LedgerError as exc:
                raise HTTPException(status_code=exc.status, detail=exc.message) from exc
        path = settings.artifacts_dir / Path(sha256).name
        if path.resolve() != path or not path.is_file():
            raise HTTPException(status_code=404, detail="artifact not found")
        return FileResponse(path, media_type="application/octet-stream")

    @router.get("/plugins/{name}/{sha256}.tar")
    async def download_plugin(name: str, sha256: str, request: Request) -> Response:
        await _auth_worker(request, ledger)
        raw = plugins.get_archive(name, sha256)
        if raw is None:
            raise HTTPException(status_code=404, detail="plugin archive not found")
        return Response(content=raw, media_type="application/gzip")


def make_worker_router(ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, terminals: Any | None = None) -> APIRouter:
    from pivot_app.api.takeover import register_worker_sync
    from pivot_app.terminals import TerminalRegistry

    router = APIRouter(prefix="/api/v1/worker", tags=["worker"])
    reg = terminals or TerminalRegistry()
    _register_claim_and_events(router, ledger, bus, bind(bus, ledger, plugins), reg,
                               projects=getattr(settings, "coding_projects", None))
    _register_blobs(router, ledger, plugins, settings)
    from pivot_app.api.git_evidence import register_worker_git_evidence

    register_worker_git_evidence(router, ledger, settings, _auth_worker)
    register_worker_sync(router, ledger, reg)
    return router
from fastapi.responses import FileResponse
