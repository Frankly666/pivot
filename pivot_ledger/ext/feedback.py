"""Transactional feedback inbox and leased outbox. No task, chat or event dependencies."""
from __future__ import annotations

import hashlib
import json
from uuid import UUID, uuid4

from sqlalchemy import text
from .feedback_schema import inbox_columns, installed, ensure_inbox


class CommandConflict(Exception):
    pass


class FeedbackStore:
    def __init__(self, ledger):
        self.ledger = ledger

    @staticmethod
    def _lock_claim_token(db, token):
        # One fixed namespace/key per token, held until the enclosing transaction ends.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                   {"key": f"pivot2.feedback.claim:{token}"})

    def accept(self, owner: str, command: UUID, description: str, images: list[bytes], types: list[str]):
        digest = hashlib.sha256(description.encode())
        for image in images:
            digest.update(hashlib.sha256(image).digest())
        fingerprint = digest.hexdigest()
        with self.ledger._tx() as db:
            ensure_inbox(db)
            params = dict(id=uuid4(), owner=owner, command=command, description=description,
                          images=images, types=types, fingerprint=fingerprint)
            inserted = db.scalar(text("""
                INSERT INTO feedback_inbox (id, owner, command, description, images, media, fingerprint)
                VALUES (:id, :owner, :command, :description, :images, :types, :fingerprint)
                ON CONFLICT (owner, command) DO NOTHING RETURNING id
            """), params)
            if inserted:
                return inserted
            found = db.execute(text("""
                SELECT id, fingerprint FROM feedback_inbox WHERE owner=:owner AND command=:command
            """), params).one()
            if found.fingerprint != fingerprint:
                raise CommandConflict
            return found.id

    def history(self, owner, offset):
        with self.ledger.readonly() as db:
            if not installed(db):
                return []
            upgraded = {"reason_code", "post_uncertain"} <= inbox_columns(db)
            reason = "reason_code" if upgraded else "NULL::text"
            uncertain = "post_uncertain" if upgraded else "false"
            stage = ("CASE WHEN issue IS NOT NULL THEN 'published' WHEN analysis IS NULL THEN 'analysis' "
                     + ("WHEN post_uncertain THEN 'reconcile' " if upgraded else "")
                     + "ELSE 'local' END")
            return db.execute(text(f"""
                SELECT id, created_at, description, cardinality(media) AS count, status,
                    analysis->>'title' AS title, failures>0 AS retrying, issue,
                    {reason} AS reason_code, {uncertain} AS post_uncertain, {stage} AS publish_stage
                FROM feedback_inbox WHERE owner=:owner
                ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET :offset
            """), dict(owner=owner, offset=offset)).mappings().all()

    def image(self, owner, item, index):
        with self.ledger.readonly() as db:
            if not installed(db):
                return None
            return db.execute(text("""
                SELECT images[:pos] AS data, media[:pos] AS mime FROM feedback_inbox
                WHERE owner=:owner AND id=:item AND cardinality(media)>=:pos
            """), dict(owner=owner, item=item, pos=index + 1)).first()

    def claim(self, repo: str | None, token: UUID | None = None):
        # One claim for both analysis and publication; analysis never depends on repo binding.
        lease = token if token is not None else uuid4()
        with self.ledger._tx() as db:
            if not self.ledger.accepts_new_work:
                return None
            self._lock_claim_token(db, lease)
            ensure_inbox(db)
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=:lease, due=now()+interval '5 minutes',
                    destination=CASE
                        WHEN :enabled AND analysis IS NOT NULL AND destination IS NULL AND issue IS NULL
                            THEN :repo
                        ELSE destination
                    END
                WHERE id=(
                    SELECT id FROM feedback_inbox WHERE lease IS NULL AND due<=now() AND (
                        analysis IS NULL
                        OR (:enabled AND (
                            destination=:repo
                            OR (destination IS NULL AND issue IS NULL)
                        ))
                    )
                    ORDER BY due, id FOR UPDATE SKIP LOCKED LIMIT 1
                )
                RETURNING id, lease, description, created_at, analysis, failures, issue,
                    media, CASE WHEN analysis IS NULL THEN images END AS images, destination,
                    reason_code, post_uncertain, status
            """), dict(lease=lease, enabled=bool(repo), repo=repo)).mappings().first()

    def find_claim(self, token: UUID):
        # Locate the original row only by its lease token.
        with self.ledger._tx() as db:
            return db.scalar(text("""
                SELECT id FROM feedback_inbox WHERE lease=:lease
            """), dict(lease=token))

    def release_claim(self, token: UUID) -> int:
        # Atomic token cleanup: the advisory lock proves the original claim transaction ended.
        with self.ledger._tx() as db:
            self._lock_claim_token(db, token)
            if not installed(db):
                return 0
            found = db.execute(text("""
                SELECT id FROM feedback_inbox WHERE lease=:lease FOR UPDATE
            """), dict(lease=token)).first()
            if found is None:
                return 0
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=NULL
                WHERE id=:id AND lease=:lease AND lease IS NOT NULL
            """), dict(id=found.id, lease=token)).rowcount

    def mark_uncertain(self, job):
        # Persist uncertainty only for the live generation and an active release phase.
        with self.ledger._tx() as db:
            if not self.ledger.accepts_new_work:
                return False
            updated = db.execute(text("""
                UPDATE feedback_inbox SET post_uncertain=true, reason_code=NULL
                WHERE id=:id AND lease=:lease AND destination=:destination
                    AND lease IS NOT NULL AND issue IS NULL
                    AND analysis IS NOT NULL AND post_uncertain=false
            """), dict(id=job["id"], lease=job["lease"],
                       destination=job.get("destination"))).rowcount
        return updated == 1

    def finish(self, job, *, analysis=None, issue=None, status=None, failed=False,
               reason_code=None, post_uncertain=None, delay=None):
        # Only this generation may acknowledge; expiry alone never transfers ownership.
        if delay is None:
            delay = min(3600, 15 * 2 ** min(8, job["failures"])) if failed else (
                0 if analysis else 3600 if status == "resolved" else 300
            )
        with self.ledger._tx() as db:
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=NULL,
                    analysis=coalesce(CAST(:analysis AS jsonb), analysis),
                    issue=coalesce(:issue, issue),
                    status=CASE
                        WHEN CAST(:status AS text) IS NOT NULL THEN CAST(:status AS text)
                        WHEN CAST(:analysis AS jsonb) IS NOT NULL AND issue IS NULL AND status='pending'
                            THEN 'processing'
                        ELSE status
                    END,
                    failures=CASE WHEN :failed THEN failures+1 ELSE 0 END,
                    reason_code=CASE
                        WHEN CAST(:reason_code AS text) IS NOT NULL THEN CAST(:reason_code AS text)
                        WHEN CAST(:analysis AS jsonb) IS NOT NULL OR :failed THEN reason_code
                        ELSE NULL
                    END,
                    post_uncertain=CASE
                        WHEN CAST(:post_uncertain AS boolean) IS TRUE THEN true
                        WHEN CAST(:post_uncertain AS boolean) IS FALSE
                            AND CAST(:issue AS bigint) IS NOT NULL THEN false
                        ELSE post_uncertain
                    END,
                    due=now()+:delay*interval '1 second'
                WHERE id=:id AND lease=:lease AND lease IS NOT NULL
            """), dict(id=job["id"], lease=job["lease"], delay=delay, failed=failed,
                       analysis=json.dumps(analysis) if analysis else None, issue=issue, status=status,
                       reason_code=reason_code, post_uncertain=post_uncertain)).rowcount

    def release(self, job):
        # Local proof only ends this generation's lease; every business field stays untouched.
        with self.ledger._tx() as db:
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=NULL
                WHERE id=:id AND lease=:lease AND lease IS NOT NULL
            """), dict(id=job["id"], lease=job["lease"])).rowcount
