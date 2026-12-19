"""Explicit owner opt-in to a single text-only handoff on the intranet edition."""
from __future__ import annotations

import io
import secrets
import zipfile

from fastapi import HTTPException, Request, Response
from sqlalchemy import select

from pivot_app.coordinator import MODELS
from pivot_app.decision import Dispatch
from pivot_cloud.auth import require_cloud_owner
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_ledger.types import TaskSpec, sha256_text, utcnow

BASE = "/api/v1/user/cloud/"
ROUTES = (("GET", BASE + "setup"), ("POST", BASE + "pair-worker"), ("GET", BASE + "companion"))
EXAMPLE = "请核对读书会的报名清单：周一 12 人，周三 15 人，周五 18 人。共多少人次？哪天最多？列出算式和结论。"
PROMPT = """你是 Pivot 主脑。将用户需求提炼为一条独立的纯文本分析任务，保留给定素材。
只输出 JSON，格式 {"kind":"dispatch","plugin":"research","title":"简短标题","goal":"分析要求与材料"}。
执行方没有文件、工具或网络访问权限。如需操作外部资源，只输出 {"kind":"answer","text":"原因"}。"""


def ready(ledger, model):
    from pivot_app.cloud_business import _node_state
    now = utcnow()
    with ledger.readonly() as db:
        paused = db.get(S.Setting, ("runtime", "paused"))
        if paused and paused.value.get("paused"):
            return False
        return any((w.labels or {}).get("text_review_v1") is True
                   and w.id.startswith("wrk_text_") and _node_state(w, w.labels, now) == "online"
                   and (model not in MODELS or w.labels.get("review:" + model) is True) for w in db.scalars(select(S.Worker)))


def review_plan(runner, decision, message, owner, attempt):
    # The model supplies two strings. No caller or model can select permissions,
    # an executor, repository, equipment, context or a different plugin here.
    model, proof = runner._catalog.cloud_selection(runner._ledger)
    plugin = runner._plugins.get("research")
    if (not proof or model not in MODELS or not ready(runner._ledger, model)
            or not isinstance(decision, Dispatch) or decision.plugin != "research"
            or not decision.goal.strip() or not plugin or plugin.manifest.access != "readonly"
            or not any(b.get("kind") == "model" and b.get("id") == model for b in message.blocks)):
        return TurnCommit(message.turn_id, owner, attempt, "未派发。请确认只读执行机在线，使用已验证的混元模型并提供纯文本材料。",
                          failed=True, failure_kind="config")
    spec = TaskSpec(title=decision.title, goal=decision.goal + "\n请先给出结论，再简要列出算式和比较依据。", plugin="research", model=model,
                    plugin_sha256=plugin.sha256, timeout_s=180, text_review=True,
                    requires=("os=linux|darwin", "text_review_v1=True", f"review:{model}=True"))
    return TurnCommit(message.turn_id, owner, attempt, "已派给文本助手，打开任务卡可查看进度和报告。",
                      effects=[TurnEffect(kind="dispatch", task=spec)])


def register(app, settings, instance):
    ledger = app.state.ledger

    @app.get(BASE + "setup")
    def setup(request: Request):
        require_cloud_owner(request, settings)
        with ledger.readonly() as db:
            existing = db.scalar(select(S.Message.id).limit(1)) is not None
        selected, proof = app.state.model_catalog.cloud_selection(ledger)
        return {"port": settings.port, "ready": ready(ledger, selected if proof else None),
                "existing": existing, "example": EXAMPLE}

    @app.post(BASE + "pair-worker")
    async def pair(request: Request):
        require_cloud_owner(request, settings)
        try:
            data = await request.json()
        except (ValueError, RecursionError):
            raise HTTPException(400) from None
        if (request.headers.getlist("x-pivot-intent") != ["cloud"]
                or not isinstance(data, dict) or data.get("confirm") is not True):
            raise HTTPException(403)
        require_cloud_owner(request, settings)
        code = secrets.token_urlsafe(18)
        try:
            ledger.issue_join_code(code_id=secrets.token_hex(12), digest=sha256_text(code),
                                   ttl_s=600, uses=1, classes=["claude-code"], note="text-review", text_only=True)
        except LedgerError as exc:
            raise HTTPException(exc.status, "请等待接入码到期再试。") from None
        return {"code": code}

    @app.get(BASE + "companion")
    def download(request: Request):
        require_cloud_owner(request, settings)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted((settings.root_dir / "pivot_worker").glob("*.py")):
                archive.write(path, "pivot_worker/" + path.name)
            archive.writestr("__main__.py", f"from pivot_worker.companion import run\nrun({settings.port!r}, {instance!r})\n")
        return Response(buf.getvalue(), media_type="application/octet-stream",
                        headers={"Content-Disposition": 'attachment; filename="pivot-worker.pyz"'})
