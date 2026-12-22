from __future__ import annotations
import secrets, uuid
from datetime import datetime, timedelta
from typing import Any
from sqlalchemy import text
from pivot_ledger import schema as S
from pivot_ledger.types import WorkerCredential, LedgerError, sha256_text, utcnow


class WorkerDirectory:
    def create_join_code(self, *, ttl_s: int = 600, uses: int = 1) -> str:
        code = f"jc_{secrets.token_urlsafe(12)}"
        with self._tx() as db:
            db.add(S.Setting(namespace="join_code", key=sha256_text(code), value={"remaining": uses, "expires_at": (utcnow() + timedelta(seconds=ttl_s)).isoformat()}, updated_at=utcnow()))
        return code

    def issue_join_code(self, *, code_id: str, digest: str, ttl_s: int, uses: int, classes: list[str], note: str = "", text_only: bool = False) -> dict[str, Any]:
        """User-side one-shot code: extends the join_code setting row with metadata (ADR §9)."""
        now = utcnow()
        with self._tx() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(18270529)"))
            active = db.query(S.Setting).filter(S.Setting.namespace == "join_code").all()
            pending = [r for r in active if self._join_code_pending(dict(r.value or {}), now)]
            if len(pending) >= 5:
                raise LedgerError("too_many_join_codes", "在途接入码已达上限", status=409)
            row = S.Setting(namespace="join_code", key=digest, value={
                "remaining": uses, "expires_at": (now + timedelta(seconds=ttl_s)).isoformat(),
                "code_id": code_id, "created_at": now.isoformat(), "classes": list(classes),
                "note": note, "revoked": False, "text_only": text_only,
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

    def enroll(self, join_code: str, name: str, labels: dict[str, Any], capacity: int, *, require_text=False) -> WorkerCredential:
        with self._tx() as db:
            jc_row = db.get(S.Setting, ("join_code", sha256_text(join_code)), with_for_update=True)
            if jc_row is None:
                raise LedgerError("invalid_join_code", "无效配对码", status=401)
            meta = dict(jc_row.value or {})
            if require_text and meta.get("text_only") is not True:
                raise LedgerError("invalid_join_code", "需要文本助手接入码", status=401)
            rem = int(meta.get("remaining", 0))
            if rem <= 0 or meta.get("revoked") or utcnow() > datetime.fromisoformat(str(meta.get("expires_at"))):
                raise LedgerError("expired_join_code", "配对码已过期或用尽", status=401)
            jc_row.value, jc_row.updated_at = {**meta, "remaining": rem - 1}, utcnow()
            # This namespace is assigned by the server, never by labels in the enrollment body.
            prefix = "wrk_text_" if meta.get("text_only") is True else "wrk_"
            labels = {} if meta.get("text_only") is True else dict(labels)
            labels.pop("text_review_v1", None)
            wid, secret, now = prefix + uuid.uuid4().hex[:12], secrets.token_urlsafe(24), utcnow()
            db.add(S.Worker(id=wid, name=name[:128], labels=dict(labels), capacity=max(1, capacity), secret_hash=secret, revoked=False, paused=False, last_seen_at=now, created_at=now))
            return WorkerCredential(worker_id=wid, secret=secret, name=name[:128], labels=dict(labels), capacity=max(1, capacity))

    def verify_worker_secret(self, worker_id: str) -> str | None:
        with self.readonly() as db:
            w = db.get(S.Worker, worker_id)
            return None if (w is None or w.revoked) else w.secret_hash

    def check_worker_nonce(self, worker_id: str, nonce: str) -> bool:
        key = f"{worker_id}:{nonce}"
        with self._tx() as db:
            db.info["skip_worker_wake"] = True
            if db.get(S.Idempotency, ("worker_nonce", key)) is not None:
                return False
            db.add(S.Idempotency(scope="worker_nonce", key=key, result={"ok": True}, created_at=utcnow()))
            return True

    def update_worker_presence(self, worker_id: str, labels: dict[str, Any] | None = None) -> None:
        with self._tx() as db:
            db.info["skip_worker_wake"] = True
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
