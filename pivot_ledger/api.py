"""Ledger facade: single write entry point for Pivot2 (03 §2)."""

from __future__ import annotations

import secrets
import uuid
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Callable, Collection, Iterator, Literal, Mapping

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from pivot_ledger import schema as S
from pivot_ledger.guard import current_lease, ingest_event_in_tx, lock_job, register_artifact, release_or_fail_job, reuse_or_open_gate
from pivot_ledger.messages import AcceptedMessage, ClaimedTurn, accept_message as accept_message_in_tx, claim_turn as claim_turn_in_tx, lock_scope, next_pending_turn, owner_matches, recoverable_turns, renew_turn_lease, request_hash
from pivot_ledger.attachments import attachment_meta, authorize_worker_attachment, expire_attachments, register_attachment
from pivot_ledger.placement import claim_job as claim_job_in_tx
from pivot_ledger.placement import mark_lease_commands, supersede_job
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.repo_pin import valid_pin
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
    TERMINAL_TASK_STATES,
    WorkerEventV2,
    canonical_json,
    sha256_text,
    utcnow,
    validate_priority,
)
from pivot_ledger.views import gate_to_view, msg_to_view, project as project_view, task_to_view

CLARIFY_TTL_HOURS = 24


from pivot_ledger.workers import WorkerDirectory


class Ledger(WorkerDirectory):
    """Single write entry point owning all DB transactions and redaction."""

    def __init__(self, dsn: str, *, plugin_exists: Callable[[str], bool] | None = None, pool_size: int = 5, verify_blob=None, release_fence=None, receipt_policy=None) -> None:
        self._release_fence = release_fence
        self._engine = create_engine(dsn, pool_size=pool_size, pool_pre_ping=True, future=True)
        self._Session = sessionmaker(bind=self._engine, info={"verify_blob": verify_blob, "receipt_policy": receipt_policy}, autoflush=False, expire_on_commit=False)
        self._plugin_exists = plugin_exists or (lambda _name: True)
        self._turn_scheduler: Callable[[str, str, str], None] | None = None
        self._worker_wakeup: Callable[[], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def accepts_new_work(self) -> bool:
        return self._release_fence is None or self._release_fence.claims_enabled

    def dispose(self) -> None:
        self._engine.dispose()

    @contextmanager
    def _tx(self) -> Iterator[Session]:
        db = self._Session()
        try:
            if self._release_fence is not None:
                self._release_fence.guard(db)
            yield db
            db.commit()
            if not db.info.get("skip_worker_wake"):
                self._notify_workers()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @contextmanager
    def readonly(self) -> Iterator[Session]:
        db = self._Session()
        try:
            if self._release_fence is not None:
                db.execute(text("SET TRANSACTION READ ONLY"))
            yield db
        finally:
            db.close()

    def _idem_get(self, db: Session, scope: str, key: str) -> dict[str, Any] | None:
        row = db.get(S.Idempotency, (scope, key))
        return dict(row.result) if row is not None else None

    def _idem_put(self, db: Session, scope: str, key: str, result: dict[str, Any]) -> None:
        db.add(S.Idempotency(scope=scope, key=key, result=result, created_at=utcnow()))

    def accept_message_with_receipt(self, session_id: str, client_message_id: str, text_body: str, *, channel: str, peer_id: str | None = None, task_ref: str | None = None, attachments: list[dict[str, Any]] | None = None, model: str | None = None, model_override: str | None = None, worker_model=None, priority: int | None = None,
                                    project_key: str | None = None, repo_pin=None, check_owner: Callable[[], None] | None = None,
                                    allowed_media_types: Collection[str] | None = None, daily_mode: str | None = None) -> AcceptedMessage:
        from sqlalchemy.exc import IntegrityError
        try:
            with self._tx() as db:
                return accept_message_in_tx(db, session_id, client_message_id, text_body, channel=channel, peer_id=peer_id, task_ref=task_ref, attachments=attachments, model=model, model_override=model_override, worker_model=worker_model, priority=priority, project_key=project_key, repo_pin=repo_pin, check_owner=check_owner, allowed_media_types=allowed_media_types, daily_mode=daily_mode)
        except IntegrityError:
            with self._tx() as db:
                lock_scope(db, session_id, task_ref)
                if check_owner is not None:
                    check_owner()
                clean = redact_text(text_body, field="message.text").strip()
                digest = request_hash(clean, task_ref, attachments or [], worker_model, priority, project_key, daily_mode, model=model_override)
                found = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.client_message_id == client_message_id).with_for_update()).first()
                saved = self._idem_get(db, "message_accept", f"{session_id}:{client_message_id}") or {}
                if check_owner is not None:
                    check_owner()
                if found is None or saved.get("request_hash") != digest:
                    raise LedgerError("message_conflict", "消息标识冲突，请核对原提交。", status=409)
                return AcceptedMessage(msg_to_view(found), True)

    def accept_message(self, session_id: str, client_message_id: str, text_body: str, *, channel: str, peer_id: str | None = None, task_ref: str | None = None, attachments: list[dict[str, Any]] | None = None, model: str | None = None, model_override: str | None = None, worker_model=None, priority: int | None = None,
                       project_key: str | None = None, repo_pin=None, check_owner: Callable[[], None] | None = None,
                       allowed_media_types: Collection[str] | None = None) -> MessageView:
        return self.accept_message_with_receipt(
            session_id, client_message_id, text_body, channel=channel, peer_id=peer_id,
            task_ref=task_ref, attachments=attachments, model=model, model_override=model_override, worker_model=worker_model,
            priority=priority, project_key=project_key, repo_pin=repo_pin, check_owner=check_owner,
            allowed_media_types=allowed_media_types,
        ).view

    def recoverable_turns(self, session_id: str | None = None) -> list[str]:
        """All recoverable turns, or only the ones that belong to `session_id`."""
        with self.readonly() as db:
            return recoverable_turns(db, session_id)

    def recoverable_entries(self, session_id: str | None = None) -> list[tuple[str, str, str]]:
        from pivot_ledger.messages import recoverable_entries
        with self.readonly() as db:
            return recoverable_entries(db, session_id)

    def register_attachment(self, session_id: str, handle: str, *, check_owner: Callable[[], None] | None = None,
                            **meta: Any) -> None:
        with self._tx() as db:
            if check_owner is not None:
                check_owner()
            register_attachment(db, session_id, handle, check_owner=check_owner, **meta)
            # The production transaction is a SQLAlchemy Session.  A small
            # in-memory ledger used by the abort route tests intentionally
            # implements only the row-locking surface, so flushing is
            # optional there.  The surrounding transaction still commits the
            # event atomically in production.
            flush = getattr(db, "flush", None)
            if flush is not None:
                flush()
            if check_owner is not None:
                check_owner()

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
            if not self.accepts_new_work:
                return None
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
        return self.request_turn_stop_once(turn_id, session_id)[0]

    def request_turn_stop_once(self, turn_id: str, session_id: str, *,
                               check_owner: Callable[[], None] | None = None) -> tuple[MessageView, bool]:
        """Check and transition under the same lock. Only the winner publishes the stop."""
        with self._tx() as db:
            row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.session_id == session_id, S.Message.role == "user").with_for_update()).first()
            if check_owner is not None:
                check_owner()
            if row is None:
                raise LedgerError("turn_not_found", "回合不存在或无权停止。", status=404)
            if row.status not in {"pending", "processing"}:
                return msg_to_view(row), False
            row.status = "aborted"
            db.add(S.Event(id=f"evt_stop_{uuid.uuid4().hex[:12]}", kind="turn_stop_requested", notify=False, summary="停止指定回合", detail={"turn_id": turn_id}, actor="user", occurred_at=utcnow(), ingested_at=utcnow()))
            flush = getattr(db, "flush", None)
            if flush is not None:
                flush()
            if check_owner is not None:
                check_owner()
            return msg_to_view(row), True

    def turn_stop_requested(self, turn_id: str, session_id: str) -> bool:
        with self.readonly() as db:
            message = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.session_id == session_id, S.Message.role == "user")).first()
            if message is None:
                return False
            return db.scalars(select(S.Event).where(S.Event.kind == "turn_stop_requested", S.Event.detail["turn_id"].as_string() == turn_id)).first() is not None

    def commit_stopped_turn(self, turn_id: str, owner: str, attempt: int) -> MessageView | None:
        with self._tx() as db:
            row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == "user").with_for_update()).first()
            if row is None or row.status != "processing" or not owner_matches(db, row, owner, attempt):
                return None
            row.status = "aborted"
            return msg_to_view(row)

    def create_task(self, key: str, spec: TaskSpec, *, require_repo_pin: bool = False) -> TaskView:
        if not self._plugin_exists(spec.plugin):
            raise LedgerError("plugin_not_found", f"未知插件: {spec.plugin}", status=422)
        clean_goal, clean_title = redact_text(spec.goal, field="task.goal"), redact_text(spec.title, field="task.title", max_chars=200)
        with self._tx() as db:
            cached = self._idem_get(db, "create_task", key)
            if cached is not None:
                return TaskView.model_validate(cached)
            if require_repo_pin and spec.access == "worktree":
                pin = spec.repo_pin or {}
                if not valid_pin(pin) or spec.repo != pin.get("key"):
                    raise LedgerError("project_required", "请从已授权项目新建代码任务，未创建任务。", status=409)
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

    def resolve_gate(self, decision_id: str, gate_id: str, actor: str, decision: Literal["approve", "reject", "answer", "accept", "rework"], text_note: str | None = None, session_id: str | None = None, *, project_pins: Mapping[str, str] | None = None) -> GateResolution:
        clean_note = redact_text(text_note, field="gate.text") if text_note else None
        with self._tx() as db:
            gate = db.get(S.Gate, gate_id)
            if gate is None or session_id is not None and gate.session_id != session_id:
                raise LedgerError("not_found", "门禁不存在或无权操作。", status=404)
            # Serialize a private session answer before resolving or reading its replay.
            if project_pins is not None and session_id == "user:primary" and gate.kind == "clarify" and gate.task_id is None:
                lock_scope(db, session_id, None)
            # Two requests with the same ID may target different task locks.
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 1))"),
                       {"key": "resolve_gate:" + decision_id})
            cached = self._idem_get(db, "resolve_gate", decision_id)
            res = None if cached is None else GateResolution.model_validate(cached)
            if res is None:
                res = resolve_gate_in_tx(db, gate_id, actor, decision, clean_note, project_pins=project_pins)
                self._idem_put(db, "resolve_gate", decision_id, res.model_dump(mode="json"))
            elif res.gate.id != gate_id or res.gate.session_id != gate.session_id:
                raise LedgerError("decision_conflict", "该操作编号已用于其他门禁，请刷新后重试。", status=409)
            elif res.status == "resolved" and (res.gate.payload.get("decision") != decision
                                               or res.gate.payload.get("text") != clean_note):
                raise LedgerError("decision_conflict", "该操作编号已用于不同的回答。", status=409)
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

    def bind_worker_wakeup(self, callback: Callable[[], None], loop: asyncio.AbstractEventLoop) -> None:
        """Wake long-polling workers immediately after ledger writes commit."""
        self._worker_wakeup, self._loop = callback, loop

    def _notify_workers(self) -> None:
        callback, loop = self._worker_wakeup, self._loop
        if callback is None or loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(callback)
        except RuntimeError:
            return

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
        return self.set_priority_once(command_id, task_id, priority)[0]

    def set_priority_once(self, command_id: str, task_id: str, priority: int,
                          session_id: str | None = None) -> tuple[TaskView, bool]:
        validate_priority(priority)
        if not command_id or len(command_id) > 192:
            raise LedgerError("invalid_command_id", "优先级操作标识无效。", status=422)
        with self._tx() as db:
            # Different cards may receive the same command concurrently; a
            # task row lock alone would not serialize that idempotency key.
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 1))"),
                       {"key": f"set_priority:{command_id}"})
            task = db.get(S.Task, task_id, with_for_update=True)
            if task is None or (session_id is not None and task.session_id != session_id):
                raise LedgerError("not_found", "任务不存在或无权操作。", status=404)
            cached = self._idem_get(db, "set_priority", command_id)
            if cached is not None:
                if cached["id"] != task.id or cached["priority"] != priority:
                    raise LedgerError("command_conflict", "同一操作标识不能更改任务或优先级。", status=409)
                return task_to_view(task), False
            task.priority, task.updated_at = priority, utcnow()
            db.flush()
            view = task_to_view(task)
            self._idem_put(db, "set_priority", command_id, view.model_dump(mode="json"))
            return view, True

    def set_runtime(self, command_id: str, *, paused: bool) -> None:
        with self._tx() as db:
            self.set_runtime_in_tx(db, command_id, paused=paused)

    def set_runtime_in_tx(self, db: Session, command_id: str, *, paused: bool) -> None:
        if self._idem_get(db, "set_runtime", command_id) is None:
            self.upsert_setting_in_tx(db, "runtime", "paused", {"paused": paused})
            self._idem_put(db, "set_runtime", command_id, {"paused": paused})

    def set_focus(self, session_id: str, task_id: str | None) -> None:
        with self._tx() as db:
            sess = db.get(S.Session, session_id)
            if sess is not None:
                sess.focus_task_id, sess.updated_at = task_id, utcnow()

    def claim_job(self, worker_id: str, free_slots: int, *, now: datetime | None = None,
                  input_only: bool = False, reported_os: str | None = None,
                  pinned_repos: dict[str, str] | None = None) -> ClaimResult:
        with self._tx() as db:
            # Claiming consumes capacity. A rejected/empty claim must not wake peers either.
            db.info["skip_worker_wake"] = True
            if not self.accepts_new_work:
                return ClaimResult()
            return claim_job_in_tx(db, worker_id, free_slots, now=now, input_only=input_only,
                                   reported_os=reported_os, pinned_repos=pinned_repos)

    def ingest_event(self, worker_id: str, event: WorkerEventV2 | dict[str, Any], *, now: datetime | None = None) -> EventAck:
        with self._tx() as db:
            ack = ingest_event_in_tx(db, worker_id, event, now=now)
            kind = event.kind.value if isinstance(event, WorkerEventV2) else event.get("kind")
            if ack.status != "accepted" or kind in ("heartbeat", "progress"):
                db.info["skip_worker_wake"] = True
            if ack.status == "accepted":
                jid = event.job_id if isinstance(event, WorkerEventV2) else event.get("job_id")
                job = db.get(S.Job, jid) if jid else None
                if job is not None:
                    cmds = mark_lease_commands(db, job.task_id, job.id)
                    ack.commands, ack.cancel = cmds, any(c["kind"] == "cancel" for c in cmds)
            return ack

    def stage_git_snapshot(self, worker_id, job_id, digest, capture, projects, lease, fence, persist):
        from pivot_ledger.git_evidence import context, stage_id, stage_snapshot

        with self._tx() as db:
            task, job = lock_job(db, job_id)
            worker = db.get(S.Worker, worker_id)
            paused = db.get(S.Setting, ("runtime", "paused"))
            policy = db.get(S.Setting, ("runtime", "policy"))
            scope = context(projects, task, job, worker_id)
            if (not scope or not worker or worker.revoked or worker.paused
                    or (paused and (paused.value or {}).get("paused"))
                    or (policy and "worktree" not in (policy.value or {}).get("allowed_access", ["worktree"]))
                    or task.state in TERMINAL_TASK_STATES or not current_lease(job, utcnow())
                    or job.fencing_token != fence or job.iteration != task.iteration
                    or job.envelope.get("revision") != task.dispatch_spec.get("requirements", {}).get("revision")
                    or not lease or not secrets.compare_digest(sha256_text(lease), job.lease_token_hash)
                    or capture.base_sha != scope[0]["base_sha"] or not capture.paths.issubset(scope[1])):
                raise LedgerError("forbidden", "此任务不允许接收该次代码证据。", status=403)
            prior = db.get(S.Event, stage_id(job.id, fence))
            if prior:
                if prior.detail.get("digest") != digest:
                    raise LedgerError("git_evidence_conflict", "本次执行的证据已锁定。", status=409)
            else:
                db.add(stage_snapshot(task, job, digest, capture))
            persist()

    def put_artifact(self, worker_id: str, job_id: str, sha256_val: str, kind: str, title: str, size: int, *,
                     lease_token: str | None = None, persist: Callable[[], None] | None = None) -> ArtifactRef:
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
        # Use the same task -> gate lock order as resolve and cancel. Busy cards
        # are left for the next sweep. Session-only gates need no task lock.
        overdue = (S.Gate.state == "open", S.Gate.expires_at <= cur)
        due_tasks = select(S.Gate.task_id).where(*overdue)
        locked = {t.id: t for t in db.scalars(select(S.Task).where(S.Task.id.in_(due_tasks))
                  .order_by(S.Task.id).with_for_update(skip_locked=True))}
        gates = select(S.Gate).where(*overdue, S.Gate.task_id.is_(None) | S.Gate.task_id.in_(list(locked)))
        rows = db.scalars(gates.order_by(S.Gate.id).with_for_update(skip_locked=True)
                          .execution_options(populate_existing=True)).all()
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
                    job.state, job.fencing_token = 'dead', job.fencing_token + 1
                    task.state, task.blocker, task.next_action = finish_job(db, task, job, '门禁过期', [])
            elif g.task_id:
                supersede_job(db, g.task_id, "gate_expired")
                db.execute(text("UPDATE tasks SET state = :st, blocker = :bl, next_action = NULL, updated_at = :now WHERE id = :tid"), {"st": "failed" if g.kind == "clarify" else "cancelled", "bl": "等待回答超时，请重发" if g.kind == "clarify" else "审批超时已取消", "now": cur, "tid": g.task_id})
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
            channels = dict(db.execute(select(S.Session.session_id, S.Session.channel)
                            .where(S.Session.session_id.in_(set(changed.values())))).all()) if changed else {}
        return ExpireReport(expired_leases=exp_leases, expired_gates=exp_gates,
                            changed_cards=[(tid, channels.get(sid, "web")) for tid, sid in changed.items()])

    def project(self, session_id: str, budget: int = 8000, current_text: str = "", *, current_message_id: str | None = None, current_created_at: datetime | None = None) -> Projection:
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
