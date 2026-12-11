"""Ledger facade: single write entry point for Pivot2 (03 §2)."""

from __future__ import annotations

import secrets
import uuid
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Callable, Iterator, Literal

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from pivot_ledger import schema as S
from pivot_ledger.guard import _cascade_upstream_failure, ingest_event_in_tx, register_artifact, release_or_fail_job, reuse_or_open_gate
from pivot_ledger.messages import ClaimedTurn, accept_message as accept_message_in_tx, claim_turn as claim_turn_in_tx, next_pending_turn, owner_matches, recoverable_turns, renew_turn_lease, request_hash
from pivot_ledger.attachments import attachment_meta, authorize_worker_attachment, expire_attachments, register_attachment
from pivot_ledger.placement import claim_job as claim_job_in_tx
from pivot_ledger.placement import mark_lease_commands, supersede_job
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.tasks import cancel_task_in_tx, create_task_in_tx, resolve_gate_in_tx
from pivot_ledger.turn_commit import TurnCommit, TurnPublication, commit_turn as commit_turn_in_tx
from pivot_ledger.types import (
    ArtifactRef,
    ClaimResult,
    EventAck,
    ExpireReport,
    GateKind,
    GateResolution,
    GateView,
    LedgerError,
    MessageView,
    Projection,
    TaskSpec,
    TaskView,
    WorkerCredential,
    WorkerEventV2,
    canonical_json,
    sha256_text,
    utcnow,
)
from pivot_ledger.views import gate_to_view, msg_to_view, project as project_view, task_to_view

CLARIFY_TTL_HOURS = 24


class Ledger:
    """Single write entry point owning all DB transactions and redaction."""

    def __init__(self, dsn: str, *, plugin_exists: Callable[[str], bool] | None = None, pool_size: int = 5) -> None:
        self._engine = create_engine(dsn, pool_size=pool_size, pool_pre_ping=True, future=True)
        self._Session = sessionmaker(bind=self._engine, autoflush=False, expire_on_commit=False)
        self._plugin_exists = plugin_exists or (lambda _name: True)
        self._turn_scheduler: Callable[[str, str, str], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def dispose(self) -> None:
        self._engine.dispose()

    @contextmanager
    def _tx(self) -> Iterator[Session]:
        db = self._Session()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @contextmanager
    def readonly(self) -> Iterator[Session]:
        db = self._Session()
        try:
            yield db
        finally:
            db.close()

    def _idem_get(self, db: Session, scope: str, key: str) -> dict[str, Any] | None:
        row = db.get(S.Idempotency, (scope, key))
        return dict(row.result) if row is not None else None

    def _idem_put(self, db: Session, scope: str, key: str, result: dict[str, Any]) -> None:
        db.add(S.Idempotency(scope=scope, key=key, result=result, created_at=utcnow()))

    def accept_message(self, session_id: str, client_message_id: str, text_body: str, *, channel: str, peer_id: str | None = None, task_ref: str | None = None, attachments: list[dict[str, Any]] | None = None, model: str | None = None) -> MessageView:
        from sqlalchemy.exc import IntegrityError
        try:
            with self._tx() as db:
                return accept_message_in_tx(db, session_id, client_message_id, text_body, channel=channel, peer_id=peer_id, task_ref=task_ref, attachments=attachments, model=model).view
        except IntegrityError:
            with self._tx() as db:
                clean = redact_text(text_body, field="message.text").strip()
                digest = request_hash(clean, task_ref, attachments or [])
                found = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.client_message_id == client_message_id).with_for_update()).first()
                saved = self._idem_get(db, "message_accept", f"{session_id}:{client_message_id}") or {}
                if found is None or saved.get("request_hash") != digest:
                    raise LedgerError("message_conflict", "消息标识冲突，请核对原提交。", status=409)
                return msg_to_view(found)

    def recoverable_turns(self, session_id: str | None = None) -> list[str]:
        """All recoverable turns, or only the ones that belong to `session_id`."""
        with self.readonly() as db:
            return recoverable_turns(db, session_id)

    def register_attachment(self, session_id: str, handle: str, **meta: Any) -> None:
        with self._tx() as db:
            register_attachment(db, session_id, handle, **meta)

    def attachment_meta(self, handle: str, *, session_id: str | None = None) -> dict[str, Any] | None:
        with self.readonly() as db:
            return attachment_meta(db, handle, session_id=session_id)

    def expire_attachments(self) -> list[str]:
        with self._tx() as db:
            return expire_attachments(db)

    def authorize_worker_attachment(self, worker_id: str, job_id: str, handle: str, fencing_token: int, lease: str) -> dict[str, Any]:
        with self.readonly() as db:
            return authorize_worker_attachment(db, worker_id, job_id, handle, fencing_token, lease)

    def claim_turn(self, turn_id: str, owner: str) -> ClaimedTurn | None:
        with self._tx() as db:
            return claim_turn_in_tx(db, turn_id, owner)

    def renew_turn_lease(self, turn_id: str, owner: str, attempt: int) -> bool:
        with self._tx() as db:
            return renew_turn_lease(db, turn_id, owner, attempt)

    def next_pending_turn(self, session_id: str) -> str | None:
        with self.readonly() as db:
            return next_pending_turn(db, session_id)

    def commit_turn(self, plan: TurnCommit) -> TurnPublication:
        with self._tx() as db:
            return commit_turn_in_tx(db, plan)

    def request_turn_stop(self, turn_id: str, session_id: str) -> MessageView:
        with self._tx() as db:
            row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.session_id == session_id, S.Message.role == "user").with_for_update()).first()
            if row is None:
                raise LedgerError("turn_not_found", "回合不存在或无权停止。", status=404)
            if row.status in {"done", "failed", "aborted"}:
                return msg_to_view(row)
            if row.status in {"pending", "processing"}:
                row.status = "aborted"
            db.add(S.Event(id=f"evt_stop_{uuid.uuid4().hex[:12]}", kind="turn_stop_requested", notify=False, summary="停止指定回合", detail={"turn_id": turn_id}, actor="user", occurred_at=utcnow(), ingested_at=utcnow()))
            return msg_to_view(row)

    def turn_stop_requested(self, turn_id: str, session_id: str) -> bool:
        with self.readonly() as db:
            message = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.session_id == session_id, S.Message.role == "user")).first()
            if message is None:
                return False
            return db.scalars(select(S.Event).where(S.Event.kind == "turn_stop_requested", S.Event.detail["turn_id"].as_string() == turn_id)).first() is not None

    def commit_stopped_turn(self, turn_id: str, owner: str, attempt: int) -> MessageView | None:
        with self._tx() as db:
            row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == "user").with_for_update()).first()
            if row is None or not owner_matches(db, row, owner, attempt):
                return None
            row.status = "aborted"
            return msg_to_view(row)

    def create_task(self, key: str, spec: TaskSpec) -> TaskView:
        if not self._plugin_exists(spec.plugin):
            raise LedgerError("plugin_not_found", f"未知插件: {spec.plugin}", status=422)
        clean_goal, clean_title = redact_text(spec.goal, field="task.goal"), redact_text(spec.title, field="task.title", max_chars=200)
        with self._tx() as db:
            cached = self._idem_get(db, "create_task", key)
            if cached is not None:
                return TaskView.model_validate(cached)
            view = create_task_in_tx(db, key, spec, clean_title, clean_goal)
            self._idem_put(db, "create_task", key, view.model_dump(mode="json"))
            return view

    def open_gate(self, task_id: str | None, kind: GateKind, payload: dict[str, Any], *, key: str, session_id: str = "user:primary", expires_at: datetime | None = None) -> GateView:
        clean_payload = redact_payload(payload, field="gate.payload")
        with self._tx() as db:
            cached = self._idem_get(db, "open_gate", key)
            if cached is not None:
                return GateView.model_validate(cached)
            now = utcnow()
            row = reuse_or_open_gate(db, session_id=session_id, task_id=task_id, kind=kind, payload=clean_payload, now=now, expires_at=expires_at or (now + timedelta(hours=CLARIFY_TTL_HOURS if kind == "clarify" else 1)))
            view = gate_to_view(row)
            self._idem_put(db, "open_gate", key, view.model_dump(mode="json"))
            return view

    def remember(self, key: str, pref_key: str, value: str | None) -> None:
        clean_val = redact_text(value, field="preference.value", max_chars=500) if value is not None else None
        with self._tx() as db:
            if self._idem_get(db, "remember", key) is not None:
                return
            existing = db.get(S.Setting, ("preference", pref_key))
            if clean_val is None and existing is not None:
                db.delete(existing)
            elif clean_val is not None:
                if existing is None:
                    db.add(S.Setting(namespace="preference", key=pref_key, value={"value": clean_val}, updated_at=utcnow()))
                else:
                    existing.value, existing.updated_at = {"value": clean_val}, utcnow()
            self._idem_put(db, "remember", key, {"pref_key": pref_key, "value": clean_val})

    def resolve_gate(self, decision_id: str, gate_id: str, actor: str, decision: Literal["approve", "reject", "answer", "accept", "rework"], text_note: str | None = None, session_id: str | None = None) -> GateResolution:
        clean_note = redact_text(text_note, field="gate.text") if text_note else None
        with self._tx() as db:
            gate = db.get(S.Gate, gate_id)
            if gate is None or session_id is not None and gate.session_id != session_id:
                raise LedgerError("not_found", "门禁不存在或无权操作。", status=404)
            cached = self._idem_get(db, "resolve_gate", decision_id)
            res = None if cached is None else GateResolution.model_validate(cached)
            if res is None:
                res = resolve_gate_in_tx(db, gate_id, actor, decision, clean_note)
                self._idem_put(db, "resolve_gate", decision_id, res.model_dump(mode="json"))
            # An already-resolved gate is replayed as-is: the answer turn is never created twice.
            retry = None
            if res.turn:
                row = db.scalars(select(S.Message).where(S.Message.session_id == res.gate.session_id, S.Message.client_message_id == f"clarify_answer:{res.gate.id}")).first()
                if row is not None and row.status == "pending" and row.turn_id:
                    retry = (row.turn_id, row.session_id, row.channel)
        # After the resolve transaction committed, so the runner's claim can see the answer.
        if retry is not None:
            self._schedule_turn(*retry)
        return res

    def _schedule_turn(self, turn_id: str, session_id: str, channel: str) -> None:
        """Hand a turn to the runner from any thread via the app's own loop; never a new loop."""
        callback, loop = self._turn_scheduler, self._loop
        if not turn_id or callback is None or loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(callback, turn_id, session_id, channel)
        except RuntimeError:
            # Loop stopped between the check and the post; the 15s recover loop is the safety net.
            return

    def bind_turn_scheduler(self, callback: Callable[[str, str, str], None], loop: asyncio.AbstractEventLoop) -> None:
        """The composition root attaches the runner here; the 15s recover loop remains the safety net."""
        self._turn_scheduler, self._loop = callback, loop

    def clarify_answer_message(self, gate_id: str, session_id: str) -> dict[str, Any] | None:
        """The message a session clarify answer became, for publishing its receipt."""
        with self.readonly() as db:
            row = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.client_message_id == f"clarify_answer:{gate_id}")).first()
            return msg_to_view(row).model_dump(mode="json") if row is not None else None

    def cancel_task(self, command_id: str, task_id: str, actor: str, session_id: str | None = None) -> TaskView:
        with self._tx() as db:
            task = db.get(S.Task, task_id)
            if task is None or session_id is not None and task.session_id != session_id:
                raise LedgerError("not_found", "任务不存在或无权操作。", status=404)
            cached = self._idem_get(db, "cancel_task", command_id)
            if cached is not None:
                return TaskView.model_validate(cached)
            view = cancel_task_in_tx(db, task_id, actor)
            self._idem_put(db, "cancel_task", command_id, view.model_dump(mode="json"))
            return view

    def set_priority(self, command_id: str, task_id: str, priority: int) -> TaskView:
        prio = max(0, min(3, int(priority)))
        with self._tx() as db:
            cached = self._idem_get(db, "set_priority", command_id)
            if cached is not None:
                return TaskView.model_validate(cached)
            task = db.scalars(select(S.Task).where(S.Task.id == task_id).with_for_update()).first()
            if task is None:
                raise LedgerError("not_found", f"任务不存在: {task_id}", status=404)
            db.execute(text("UPDATE tasks SET priority = :p, updated_at = :now WHERE id = :tid"), {"p": prio, "now": utcnow(), "tid": task.id})
            db.refresh(task)
            view = task_to_view(task)
            self._idem_put(db, "set_priority", command_id, view.model_dump(mode="json"))
            return view

    def set_runtime(self, command_id: str, *, paused: bool) -> None:
        with self._tx() as db:
            if self._idem_get(db, "set_runtime", command_id) is not None:
                return
            row = db.get(S.Setting, ("runtime", "paused"))
            if row is None:
                db.add(S.Setting(namespace="runtime", key="paused", value={"paused": paused}, updated_at=utcnow()))
            else:
                row.value, row.updated_at = {"paused": paused}, utcnow()
            self._idem_put(db, "set_runtime", command_id, {"paused": paused})

    def set_focus(self, session_id: str, task_id: str | None) -> None:
        with self._tx() as db:
            sess = db.get(S.Session, session_id)
            if sess is not None:
                sess.focus_task_id, sess.updated_at = task_id, utcnow()

    def create_join_code(self, *, ttl_s: int = 600, uses: int = 1) -> str:
        code = f"jc_{secrets.token_urlsafe(12)}"
        with self._tx() as db:
            db.add(S.Setting(namespace="join_code", key=sha256_text(code), value={"remaining": uses, "expires_at": (utcnow() + timedelta(seconds=ttl_s)).isoformat()}, updated_at=utcnow()))
        return code

    def issue_join_code(self, *, code_id: str, digest: str, ttl_s: int, uses: int, classes: list[str], note: str = "") -> dict[str, Any]:
        """User-side one-shot code: extends the join_code setting row with metadata (ADR §9)."""
        now = utcnow()
        with self._tx() as db:
            active = db.query(S.Setting).filter(S.Setting.namespace == "join_code").all()
            pending = [r for r in active if self._join_code_pending(dict(r.value or {}), now)]
            if len(pending) >= 5:
                raise LedgerError("too_many_join_codes", "在途接入码已达上限", status=409)
            row = S.Setting(namespace="join_code", key=digest, value={
                "remaining": uses, "expires_at": (now + timedelta(seconds=ttl_s)).isoformat(),
                "code_id": code_id, "created_at": now.isoformat(), "classes": list(classes),
                "note": note, "revoked": False,
            }, updated_at=now)
            db.add(row)
        return {"code_id": code_id, "expires_at": row.value["expires_at"], "created_at": row.value["created_at"]}

    @staticmethod
    def _join_code_pending(meta: dict[str, Any], now: datetime) -> bool:
        return bool(not meta.get("revoked") and int(meta.get("remaining", 0)) > 0
                    and now <= datetime.fromisoformat(str(meta.get("expires_at"))))

    def join_code_meta(self, digest: str) -> dict[str, Any]:
        with self.readonly() as db:
            row = db.get(S.Setting, ("join_code", digest))
            return dict(row.value or {}) if row is not None else {}

    def revoke_join_code(self, code_id: str) -> bool:
        with self._tx() as db:
            rows = db.query(S.Setting).filter(S.Setting.namespace == "join_code").all()
            for row in rows:
                meta = dict(row.value or {})
                if str(meta.get("code_id")) == code_id and not meta.get("revoked"):
                    row.value, row.updated_at = {**meta, "remaining": 0, "revoked": True}, utcnow()
                    return True
        return False

    def enroll(self, join_code: str, name: str, labels: dict[str, Any], capacity: int) -> WorkerCredential:
        with self._tx() as db:
            jc_row = db.get(S.Setting, ("join_code", sha256_text(join_code)))
            if jc_row is None:
                raise LedgerError("invalid_join_code", "无效配对码", status=401)
            meta = dict(jc_row.value or {})
            rem = int(meta.get("remaining", 0))
            if rem <= 0 or meta.get("revoked") or utcnow() > datetime.fromisoformat(str(meta.get("expires_at"))):
                raise LedgerError("expired_join_code", "配对码已过期或用尽", status=401)
            jc_row.value, jc_row.updated_at = {**meta, "remaining": rem - 1}, utcnow()
            wid, secret, now = f"wrk_{uuid.uuid4().hex[:12]}", secrets.token_urlsafe(24), utcnow()
            db.add(S.Worker(id=wid, name=name[:128], labels=dict(labels), capacity=max(1, capacity), secret_hash=secret, revoked=False, paused=False, last_seen_at=now, created_at=now))
            return WorkerCredential(worker_id=wid, secret=secret, name=name[:128], labels=dict(labels), capacity=max(1, capacity))

    def verify_worker_secret(self, worker_id: str) -> str | None:
        with self.readonly() as db:
            w = db.get(S.Worker, worker_id)
            return None if (w is None or w.revoked) else w.secret_hash

    def check_worker_nonce(self, worker_id: str, nonce: str) -> bool:
        key = f"{worker_id}:{nonce}"
        with self._tx() as db:
            if db.get(S.Idempotency, ("worker_nonce", key)) is not None:
                return False
            db.add(S.Idempotency(scope="worker_nonce", key=key, result={"ok": True}, created_at=utcnow()))
            return True

    def update_worker_presence(self, worker_id: str, labels: dict[str, Any] | None = None) -> None:
        with self._tx() as db:
            w = db.get(S.Worker, worker_id)
            if w is not None:
                w.last_seen_at = utcnow()
                if labels is not None:
                    w.labels = dict(labels)

    def set_worker_paused(self, worker_id: str, paused: bool) -> dict[str, Any]:
        with self._tx() as db:
            w = db.get(S.Worker, worker_id)
            if w is None:
                raise LedgerError("not_found", f"Worker 不存在: {worker_id}", status=404)
            w.paused = paused
            return {"id": w.id, "paused": w.paused, "revoked": w.revoked}

    def revoke_worker(self, worker_id: str) -> dict[str, Any]:
        with self._tx() as db:
            w = db.get(S.Worker, worker_id)
            if w is None:
                raise LedgerError("not_found", f"Worker 不存在: {worker_id}", status=404)
            w.revoked = True
            return {"id": w.id, "revoked": True}

    def claim_job(self, worker_id: str, free_slots: int, *, now: datetime | None = None) -> ClaimResult:
        with self._tx() as db:
            return claim_job_in_tx(db, worker_id, free_slots, now=now)

    def ingest_event(self, worker_id: str, event: WorkerEventV2 | dict[str, Any], *, now: datetime | None = None) -> EventAck:
        with self._tx() as db:
            ack = ingest_event_in_tx(db, worker_id, event, now=now)
            if ack.status == "accepted":
                jid = event.job_id if isinstance(event, WorkerEventV2) else event.get("job_id")
                job = db.get(S.Job, jid) if jid else None
                if job is not None:
                    cmds = mark_lease_commands(db, job.task_id, job.id)
                    ack.commands, ack.cancel = cmds, any(c["kind"] == "cancel" for c in cmds)
            return ack

    def put_artifact(self, worker_id: str, job_id: str, sha256_val: str, kind: str, title: str, size: int, *, lease_token: str | None = None) -> ArtifactRef:
        clean_title = redact_text(title or kind, field="artifact.title", max_chars=200)
        with self._tx() as db:
            job = db.get(S.Job, job_id)
            if job is None or job.worker_id != worker_id:
                raise LedgerError("forbidden", "Job 与 Worker 不匹配", status=403)
            if job.lease_token_hash and (not lease_token or sha256_text(lease_token) != job.lease_token_hash):
                raise LedgerError("forbidden", "无效租约令牌", status=403)
            register_artifact(db, job, sha256_val, kind, clean_title, size)
            return ArtifactRef(sha256=sha256_val, kind=kind, title=clean_title, size=size, uri=f"/api/v1/user/artifacts/{sha256_val}")

    def expire(self, now: datetime | None = None) -> ExpireReport:
        cur, exp_leases, exp_gates = now or utcnow(), 0, 0
        with self._tx() as db:
            for job in db.scalars(select(S.Job).where(S.Job.state == "leased", S.Job.lease_until < cur).with_for_update()).all():
                task = db.get(S.Task, job.task_id)
                if task and task.state == "waiting":
                    continue
                exp_leases += 1
                if task is None:
                    job.state, job.fencing_token, job.lease_token_hash, job.lease_until, job.updated_at = "failed", job.fencing_token + 1, None, None, cur
                    continue
                st, bl, na, requeued = release_or_fail_job(db, task, job, cur, headline="执行租约超时", reason="lease_expired")
                if requeued:
                    db.execute(text("UPDATE tasks SET state = :st, blocker = :bl, next_action = :na, updated_at = :now WHERE id = :tid"), {"st": st, "bl": bl, "na": na, "now": cur, "tid": task.id})
                else:
                    db.execute(text("UPDATE tasks SET state = 'failed', blocker = :bl, next_action = NULL, updated_at = :now WHERE id = :tid"), {"bl": bl, "now": cur, "tid": task.id})
                    db.execute(
                        text(
                            "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
                            "VALUES (:id, :tid, :jid, 'lease_expired', true, :sum, CAST(:det AS jsonb), 'ledger', :occ, :ing)"
                        ),
                        {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "jid": job.id, "sum": f"租约超时且不再重试: {bl}", "det": canonical_json({"job_id": job.id, "attempts": job.attempts}), "occ": cur, "ing": cur},
                    )
            for g in db.scalars(select(S.Gate).where(S.Gate.state == "open", S.Gate.expires_at < cur).with_for_update()).all():
                exp_gates += 1
                g.state, g.resolved_at = "cancelled", cur
                if g.task_id:
                    supersede_job(db, g.task_id, "gate_expired")
                    db.execute(text("UPDATE tasks SET state = :st, blocker = :bl, next_action = NULL, updated_at = :now WHERE id = :tid"), {"st": "failed" if g.kind == "clarify" else "cancelled", "bl": "等待回答超时，请重发" if g.kind == "clarify" else "审批超时已取消", "now": cur, "tid": g.task_id})
                    _cascade_upstream_failure(db, g.task_id, cur)
        return ExpireReport(expired_leases=exp_leases, expired_gates=exp_gates)

    def project(self, session_id: str, budget: int = 8000, current_text: str = "", *, current_message_id: str | None = None, current_created_at: datetime | None = None) -> Projection:
        with self.readonly() as db:
            return project_view(db, session_id, budget=budget, current_text=current_text, current_message_id=current_message_id, current_created_at=current_created_at)

    def upsert_setting(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        with self._tx() as db:
            row = db.get(S.Setting, (namespace, key))
            if row is None:
                db.add(S.Setting(namespace=namespace, key=key, value=dict(value), updated_at=utcnow()))
            else:
                row.value, row.updated_at = dict(value), utcnow()

    def delete_setting(self, namespace: str, key: str) -> bool:
        """Remove one settings row through the single write entry point; False when it was already gone."""
        with self._tx() as db:
            row = db.get(S.Setting, (namespace, key))
            if row is None:
                return False
            db.delete(row)
            return True
