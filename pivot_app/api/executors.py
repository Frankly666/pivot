"""Class-centric executor presets + one-click join codes (/api/v1/user/*, ADR-0005 §9)."""

from __future__ import annotations

import secrets
import sys
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app import onboarding
from pivot_app.local_worker import LocalWorkerSetup, require_control_host
from pivot_ledger import Ledger, LedgerError
from pivot_ledger import schema as S
from pivot_ledger.types import sha256_text, utcnow


class ProfileReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=128)
    fallback_model: str = Field(min_length=1, max_length=128)
    allowed_access: list[str] = Field(min_length=1, max_length=3)
    max_concurrent: int = Field(ge=1, le=32)
    timeout_s: int = Field(ge=10, le=7200)
    effort: str = Field(pattern=r"^(low|medium|high)$")
    heartbeat_interval_s: int = Field(ge=1, le=120)
    enabled: bool


class JoinCodeReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    classes: list[str] | None = None
    note: str = Field(default="", max_length=140)


class JoinCodeCreated(BaseModel):
    code_id: str
    join_code: str
    expires_at: str
    uses: int
    ttl_s: int
    command: str
    prompt: str
    package_sha256: str
    classes: list[str]


class JoinCodeView(BaseModel):
    code_id: str
    created_at: str
    expires_at: str
    remaining: int
    note: str
    classes: list[str]


class RevokeResult(BaseModel):
    code_id: str
    revoked: bool


class ProfilesView(BaseModel):
    known_classes: list[str]
    profiles: dict[str, dict[str, Any]]


class ProfileView(BaseModel):
    model: str
    fallback_model: str
    allowed_access: list[str]
    max_concurrent: int
    timeout_s: int
    effort: str
    heartbeat_interval_s: int
    enabled: bool
    updated_at: str


class LocalSetupReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    classes: list[str] = Field(min_length=1, max_length=len(onboarding.KNOWN_CLASSES))
    also_enroll_worker: Literal[True] = True
    target: Literal["control-host"]


class LocalSetupResult(BaseModel):
    """Same-host Magpie + worker setup (ADR-0005 §2 loopback exception)."""
    ok: bool
    classes: list[str]
    models: dict[str, str]
    steps: list[dict[str, Any]]
    error: str | None = None
    stage: str
    worker_id: str | None = None
    observation_since: str | None = None


def _seed_profiles(ledger: Ledger) -> dict[str, dict[str, Any]]:
    """Seed missing settings(namespace="executor", key=<class>) rows (ADR §1)."""
    with ledger.readonly() as db:
        rows = {r.key: dict(r.value or {}) for r in db.query(S.Setting).filter(S.Setting.namespace == "executor").all()}
    out: dict[str, dict[str, Any]] = {}
    for cls in onboarding.KNOWN_CLASSES:
        if rows.get(cls):
            out[cls] = rows[cls]
        else:
            ledger.upsert_setting("executor", cls, onboarding.default_profile())
            out[cls] = onboarding.default_profile()
    return out


def _profile_payload(ledger: Ledger) -> dict[str, Any]:
    return {"known_classes": list(onboarding.KNOWN_CLASSES), "profiles": _seed_profiles(ledger)}


def _join_rows(ledger: Ledger) -> list[S.Setting]:
    with ledger.readonly() as db:
        return list(db.scalars(select(S.Setting).where(S.Setting.namespace == "join_code")))


def _active_count(rows: list[S.Setting]) -> int:
    now = utcnow()
    return sum(1 for r in rows if int((r.value or {}).get("remaining", 0)) > 0
               and not (r.value or {}).get("revoked")
               and datetime.fromisoformat(str((r.value or {}).get("expires_at"))) > now)


def _server_of(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    scheme = forwarded or request.url.scheme
    return onboarding.validate_server(f"{scheme}://{request.url.netloc}")


def _mint_local_enrollment(ledger: Ledger, classes: list[str]) -> tuple[str, str]:
    """Issue a one-shot join code and enroll a local worker; join_code never returned to the client."""
    if sys.platform not in ("linux", "darwin"):
        raise HTTPException(status_code=409, detail="本机 Worker 仅支持 macOS 或 Linux。")
    code = f"jc_{secrets.token_urlsafe(12)}"
    code_id = f"jcd_{uuid.uuid4().hex[:12]}"
    ledger.issue_join_code(
        code_id=code_id, digest=sha256_text(code), ttl_s=onboarding.JOIN_CODE_TTL_S,
        uses=1, classes=classes, note="executor-local-setup",
    )
    cred = ledger.enroll(code, "worker-local", {"os": sys.platform, "source": "executor-local-setup"}, 1)
    return cred.worker_id, cred.secret


def detect_local() -> dict[str, dict[str, bool | None]]:
    """PATH presence in the control service. No credential or login inference."""
    import shutil
    # Only the bundled adapter is known here. Remote adapters come from node reports.
    result = {}
    for name,command in onboarding.CLASS_VERSION_CHECKS.items():
        try:
            installed = shutil.which(command.split()[0]) is not None
        except OSError:
            installed = None
        result[name] = {'installed':installed, 'adapter':name == 'claude-code'}
    return result

def _register_profile_routes(router: APIRouter, ledger: Ledger, settings=None, catalog=None,
                             local_worker: LocalWorkerSetup | None = None) -> None:
    @router.get("/executor-detection")
    def detection(request: Request):
        result = detect_local()
        try:
            require_control_host(request, settings)
        except HTTPException:
            result["claude-code"]["managed_setup"] = False
        else:
            result["claude-code"]["managed_setup"] = local_worker is not None and catalog is not None
        return result

    @router.get("/executor-profiles", response_model=ProfilesView)
    def get_executor_profiles() -> dict[str, Any]:
        return _profile_payload(ledger)

    @router.put("/executor-profiles/{executor_class}", response_model=ProfileView)
    def put_executor_profile(executor_class: str, body: ProfileReq, x_command_id: str = Header(default="")) -> dict[str, Any]:
        if executor_class not in onboarding.KNOWN_CLASSES:
            raise HTTPException(status_code=404, detail=f"未知工具类：{executor_class}")
        if not x_command_id.strip():
            raise HTTPException(status_code=422, detail="缺少 X-Command-Id")
        profile = {**body.model_dump(mode="json"), "updated_at": utcnow().isoformat()}
        ledger.upsert_setting("executor", executor_class, profile)
        return profile

    @router.post("/executor-local-setup", response_model=LocalSetupResult)
    def executor_local_setup(
        request: Request,
        body: LocalSetupReq,
        x_command_id: str = Header(default=""),
    ) -> dict[str, Any]:
        require_control_host(request, settings)
        if local_worker is None or catalog is None:
            raise HTTPException(status_code=403, detail="此控制服务不能托管本机工作机。")
        if not x_command_id.strip() or len(x_command_id) > 128:
            raise HTTPException(status_code=422, detail="缺少有效的 X-Command-Id")
        if body.classes != ["claude-code"]:
            raise HTTPException(status_code=422, detail="本机一键仅支持已安装的 Claude Code。")
        with ledger.readonly() as db:
            row = db.get(S.Setting, ("executor", "claude-code"))
            profile = dict(row.value or {}) if row is not None else {}
        model = profile.get("model")
        from pivot_app.model_catalog import is_gateway_model_id
        if (not profile.get("enabled") or "readonly" not in profile.get("allowed_access", [])
                or not is_gateway_model_id(model)):
            return local_worker.result("failed", error="PROFILE_NOT_READY")
        from pivot_app.turns import resolve_worker_model
        effective_model = resolve_worker_model(ledger, "claude-code", model)
        if not is_gateway_model_id(effective_model):
            return local_worker.result("failed", error="PROFILE_NOT_READY")
        return local_worker.apply(ledger, settings, catalog, effective_model, _mint_local_enrollment)


def _register_join_code_routes(router: APIRouter, ledger: Ledger) -> None:
    @router.post("/join-codes", response_model=JoinCodeCreated)
    def create_join_code(req: JoinCodeReq, request: Request) -> dict[str, Any]:
        try:
            classes = onboarding.validate_classes(list(onboarding.KNOWN_CLASSES) if req.classes is None else req.classes)
            server = _server_of(request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        code = f"jc_{secrets.token_urlsafe(12)}"
        code_id = f"jcd_{uuid.uuid4().hex[:12]}"
        try:
            created = ledger.issue_join_code(
                code_id=code_id, digest=sha256_text(code), ttl_s=onboarding.JOIN_CODE_TTL_S,
                uses=1, classes=classes, note=req.note,
            )
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
        # Keep the one-click「按工具类一键接入 Magpie」wiring on the same model ids that
        # dispatch writes into job envelopes (executor profiles), so command and real job agree.
        with ledger.readonly() as db:
            rows = db.scalars(select(S.Setting).where(S.Setting.namespace == "executor")).all()
        models = {r.key: str((r.value or {}).get("model") or "") for r in rows}
        return {
            **created, "join_code": code, "uses": 1, "ttl_s": onboarding.JOIN_CODE_TTL_S,
            "command": onboarding.render_local_command(server, code, classes, models),
            "prompt": onboarding.render_remote_prompt(server, code, classes, models),
            "package_sha256": onboarding.package_sha256(), "classes": classes,
        }

    @router.get("/join-codes", response_model=list[JoinCodeView])
    def list_join_codes() -> list[dict[str, Any]]:
        return [
            {"code_id": str(meta.get("code_id") or ""), "created_at": str(meta.get("created_at") or ""),
             "expires_at": str(meta.get("expires_at") or ""), "remaining": int(meta.get("remaining") or 0),
             "note": str(meta.get("note") or ""), "classes": list(meta.get("classes") or [])}
            for meta in (dict(r.value or {}) for r in _join_rows(ledger)) if meta.get("code_id")
        ]

    @router.delete("/join-codes/{code_id}", response_model=RevokeResult)
    def revoke_join_code(code_id: str) -> dict[str, Any]:
        if not ledger.revoke_join_code(code_id):
            raise HTTPException(status_code=404, detail="接入码不存在或已撤销")
        return {"code_id": code_id, "revoked": True}


def _register_bootstrap_routes(router: APIRouter) -> None:
    @router.get("/worker-bootstrap.sh", response_class=Response, responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}})
    def get_worker_bootstrap() -> Response:
        return Response(content=onboarding.render_bootstrap_script(), media_type="text/plain",
                        headers={"Cache-Control": "no-store"})

    @router.get("/worker-package", response_class=Response, responses={200: {"content": {"application/gzip": {"schema": {"type": "string", "format": "binary"}}}}})
    def get_worker_package() -> Response:
        return Response(content=onboarding.package_bytes(), media_type="application/gzip",
                        headers={"X-Pivot-Sha256": onboarding.package_sha256(), "Cache-Control": "no-store"})


def register_executor_routes(router: APIRouter, ledger: Ledger, settings=None, catalog=None,
                             local_worker: LocalWorkerSetup | None = None) -> None:
    """Include the routes on the existing user router, keeping user.py small."""
    _register_profile_routes(router, ledger, settings, catalog, local_worker)
    _register_join_code_routes(router, ledger)
    _register_bootstrap_routes(router)


def make_executor_router(ledger: Ledger) -> APIRouter:
    router = APIRouter(prefix="/api/v1/user", tags=["user"])
    register_executor_routes(router, ledger)
    return router
