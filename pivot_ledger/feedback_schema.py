"""Additive, opt-in schema for the feedback plugin. Does not advance the task ledger revision."""
from sqlalchemy import text


def installed(db):
    return db.scalar(text("SELECT to_regclass('feedback_inbox') IS NOT NULL"))


def ensure_inbox(db):
    if installed(db):
        return
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('pivot2.feedback.v1'))"))
    if installed(db):
        return
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS feedback_inbox (
            id uuid PRIMARY KEY, owner varchar(64) NOT NULL, command uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), fingerprint varchar(64) NOT NULL,
            description text NOT NULL, images bytea[] NOT NULL, media text[] NOT NULL,
            status text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','processing','verifying','resolved')),
            analysis jsonb, destination text, issue bigint,
            due timestamptz NOT NULL DEFAULT now(), lease uuid, failures int NOT NULL DEFAULT 0,
            UNIQUE (owner, command), UNIQUE (destination, issue),
            CHECK (cardinality(images)=cardinality(media) AND cardinality(media)<=6)
        )
    """))
    db.execute(text("CREATE INDEX IF NOT EXISTS feedback_owner ON feedback_inbox(owner, created_at DESC, id DESC)"))
    db.execute(text("CREATE INDEX IF NOT EXISTS feedback_due ON feedback_inbox(due)"))
