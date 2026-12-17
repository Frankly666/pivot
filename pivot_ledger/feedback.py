"""Transactional feedback inbox and leased outbox. No task, chat or event dependencies."""
from __future__ import annotations

import hashlib
import json
from uuid import UUID, uuid4

from sqlalchemy import text
from .feedback_schema import installed, ensure_inbox


class CommandConflict(Exception):
    pass


class FeedbackStore:
    def __init__(self, ledger):
        self.ledger = ledger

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
            return db.execute(text("""
                SELECT id, created_at, description, cardinality(media) AS count, status,
                    analysis->>'title' AS title, failures>0 AS retrying, issue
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

    def claim(self, repo: str | None):
        # Persist the destination before attempting any publication. Never redirect an in-flight issue.
        with self.ledger._tx() as db:
            if not self.ledger.accepts_new_work or not installed(db):
                return None
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=:lease, due=now()+interval '5 minutes',
                    destination=CASE WHEN analysis IS NULL THEN NULL ELSE coalesce(destination,:repo) END
                WHERE id=(
                    SELECT id FROM feedback_inbox WHERE due<=now() AND
                        (analysis IS NULL OR (:enabled AND (destination IS NULL OR destination=:repo)))
                    ORDER BY due, id FOR UPDATE SKIP LOCKED LIMIT 1
                )
                RETURNING id, lease, description, created_at, analysis, failures, issue,
                    media, CASE WHEN analysis IS NULL THEN images END AS images, destination
            """), dict(lease=uuid4(), enabled=bool(repo), repo=repo)).mappings().first()

    def finish(self, job, *, analysis=None, issue=None, status=None, failed=False):
        # Only this generation may acknowledge. A crash leaves a reclaimable row.
        delay = min(3600, 15 * 2 ** min(8, job["failures"])) if failed else (
            0 if analysis else 3600 if status == "resolved" else 300
        )
        with self.ledger._tx() as db:
            return db.execute(text("""
                UPDATE feedback_inbox SET lease=NULL,
                    analysis=coalesce(CAST(:analysis AS jsonb), analysis),
                    issue=coalesce(:issue, issue), status=coalesce(:status, status),
                    failures=CASE WHEN :failed THEN failures+1 ELSE 0 END,
                    due=now()+:delay*interval '1 second'
                WHERE id=:id AND lease=:lease
            """), dict(id=job["id"], lease=job["lease"], delay=delay, failed=failed,
                       analysis=json.dumps(analysis) if analysis else None, issue=issue, status=status)).rowcount
