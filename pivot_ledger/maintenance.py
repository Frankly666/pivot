"""Ledger maintenance & worker-evidence mixin (expiration sweeps, artifacts, git snapshots, settings)."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.guard import current_lease, lock_job, register_artifact, release_or_fail_job
from pivot_ledger.placement import supersede_job
from pivot_ledger.redact import redact_text
from pivot_ledger.types import (
    ArtifactRef,
    ExpireReport,
    LedgerError,
    Projection,
    TERMINAL_TASK_STATES,
    canonical_json,
    sha256_text,
    utcnow,
)
from pivot_ledger.views import project as project_view


class LedgerMaintenanceMixin:
    """Expiration sweeps, artifact registration, projections, and settings KV."""

    def put_artifact(
        self,
        worker_id: str,
        job_id: str,
        sha256_val: str,
        kind: str,
        title: str,
        size: int,
        *,
        lease_token: str | None = None,
        persist: Callable[[], None] | None = None,
    ) -> ArtifactRef:
        clean_title = redact_text(title or kind, field="artifact.title", max_chars=200)
        with self._tx() as db:
            task, job = lock_job(db, job_id)
            worker = db.get(S.Worker, worker_id)
            if (not worker or worker.revoked or not task or task.state in TERMINAL_TASK_STATES
                    or not job or job.worker_id != worker_id or not current_lease(job, utcnow())
                    or not lease_token or not secrets.compare_digest(sha256_text(lease_token), job.lease_token_hash)):
                raise LedgerError("forbidden", "执行租约无效，未登记产物", status=403)
            if persist:
                persist()
            register_artifact(db, job, sha256_val, kind, clean_title, size)
            return ArtifactRef(sha256=sha256_val, kind=kind, title=clean_title, size=size, uri=f"/api/v1/user/artifacts/{sha256_val}")

    @staticmethod
    def _expire_leases_in_tx(db: Session, cur: datetime, changed: dict[str, str]) -> int:
        expired_rows = db.execute(
            select(S.Job, S.Task)
            .join(S.Task, S.Job.task_id == S.Task.id)
            .where(S.Job.state == "leased", S.Job.lease_until < cur)
            .with_for_update(skip_locked=True)
        ).all()
        for job, task in expired_rows:
            if task is None:
                job.state, job.fencing_token, job.lease_token_hash, job.lease_until, job.updated_at = "failed", job.fencing_token + 1, None, None, cur
                continue
            changed[task.id] = task.session_id
            st, bl, na, requeued = release_or_fail_job(db, task, job, cur, headline="执行租约超时", reason="lease_expired")
            db.execute(
                text("UPDATE tasks SET state = :st, blocker = :bl, next_action = :na, updated_at = :now WHERE id = :tid"),
                {"st": st, "bl": bl, "na": na, "now": cur, "tid": task.id},
            )
            if not requeued:
                db.execute(
                    text(
                        "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
                        "VALUES (:id, :tid, :jid, 'lease_expired', true, :sum, CAST(:det AS jsonb), 'ledger', :occ, :ing)"
                    ),
                    {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "jid": job.id, "sum": f"租约超时且不再重试: {bl}", "det": canonical_json({"job_id": job.id, "attempts": job.attempts}), "occ": cur, "ing": cur},
                )
        return len(expired_rows)

    @staticmethod
    def _expire_gates_in_tx(db: Session, cur: datetime, changed: dict[str, str]) -> int:
        overdue = (S.Gate.state == "open", S.Gate.expires_at <= cur)
        due_tasks = select(S.Gate.task_id).where(*overdue)
        locked = {
            t.id: t
            for t in db.scalars(select(S.Task).where(S.Task.id.in_(due_tasks)).order_by(S.Task.id).with_for_update(skip_locked=True))
        }
        gates = select(S.Gate).where(*overdue, S.Gate.task_id.is_(None) | S.Gate.task_id.in_(list(locked)))
        rows = db.scalars(gates.order_by(S.Gate.id).with_for_update(skip_locked=True).execution_options(populate_existing=True)).all()
        for g in rows:
            g.state, g.resolved_at = "cancelled", cur
            if g.task_id:
                changed[g.task_id] = g.session_id
            if g.job_id and g.task_id:
                from pivot_ledger.wakes import finish_job
                task = locked[g.task_id]
                db.flush()
                job = db.get(S.Job, g.job_id, with_for_update=True)
                if job is not None and task is not None:
                    job.state, job.fencing_token = "dead", job.fencing_token + 1
                    task.state, task.blocker, task.next_action = finish_job(db, task, job, "门禁过期", [])
            elif g.task_id:
                supersede_job(db, g.task_id, "gate_expired")
                db.execute(
                    text("UPDATE tasks SET state = :st, blocker = :bl, next_action = NULL, updated_at = :now WHERE id = :tid"),
                    {"st": "failed" if g.kind == "clarify" else "cancelled", "bl": "等待回答超时，请重发" if g.kind == "clarify" else "审批超时已取消", "now": cur, "tid": g.task_id},
                )
        return len(rows)

    def expire(self, now: datetime | None = None) -> ExpireReport:
        cur, changed = now or utcnow(), {}
        with self._tx() as db:
            from pivot_ledger.jobs import recover_unplaced
            recover_unplaced(db)
            db.execute(text("DELETE FROM idempotency WHERE scope='worker_nonce' AND created_at < now() - interval '10 minutes'"))
            exp_leases = self._expire_leases_in_tx(db, cur, changed)
            exp_gates = self._expire_gates_in_tx(db, cur, changed)
            if exp_leases == 0 and exp_gates == 0:
                db.info["skip_worker_wake"] = True
            channels = dict(
                db.execute(select(S.Session.session_id, S.Session.channel).where(S.Session.session_id.in_(set(changed.values())))).all()
            ) if changed else {}
        return ExpireReport(
            expired_leases=exp_leases,
            expired_gates=exp_gates,
            changed_cards=[(tid, channels.get(sid, "web")) for tid, sid in changed.items()],
        )

    def project(
        self,
        session_id: str,
        budget: int = 8000,
        current_text: str = "",
        *,
        current_message_id: str | None = None,
        current_created_at: datetime | None = None,
    ) -> Projection:
        with self.readonly() as db:
            return project_view(db, session_id, budget=budget, current_text=current_text, current_message_id=current_message_id, current_created_at=current_created_at)

    def get_setting(self, namespace: str, key: str) -> dict[str, Any] | None:
        with self.readonly() as db:
            row = db.get(S.Setting, (namespace, key))
            return dict(row.value or {}) if row is not None else None

    def list_settings(self, namespace: str) -> dict[str, dict[str, Any]]:
        with self.readonly() as db:
            rows = db.query(S.Setting).filter(S.Setting.namespace == namespace).all()
            return {row.key: dict(row.value or {}) for row in rows}

    def upsert_setting(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        with self._tx() as db:
            self.upsert_setting_in_tx(db, namespace, key, value)

    @staticmethod
    def upsert_setting_in_tx(db: Session, namespace: str, key: str, value: dict[str, Any]) -> None:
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
