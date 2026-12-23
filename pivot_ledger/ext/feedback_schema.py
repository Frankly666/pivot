"""Additive, opt-in schema for the feedback plugin. Does not advance the task ledger revision."""
from sqlalchemy import text

LOCK = "SELECT pg_advisory_xact_lock(hashtext('pivot2.feedback.v1'))"
MIGRATION_VERSION = 2


def installed(db):
    return db.scalar(text("SELECT to_regclass('feedback_inbox') IS NOT NULL"))


def inbox_columns(db):
    return set(db.execute(text("""
        SELECT attname FROM pg_attribute
        WHERE attrelid = 'feedback_inbox'::regclass AND NOT attisdropped
    """)).scalars())


def _indexes(db):
    db.execute(text("CREATE INDEX IF NOT EXISTS feedback_owner ON feedback_inbox(owner, created_at DESC, id DESC)"))
    db.execute(text("CREATE INDEX IF NOT EXISTS feedback_due ON feedback_inbox(due)"))
    db.execute(text("CREATE INDEX IF NOT EXISTS feedback_migration ON feedback_inbox(migration_version)"))


def _up_to_date(db, columns):
    if not {"reason_code", "post_uncertain", "migration_version"} <= columns:
        return False
    return db.scalar(text("""
        SELECT 1 FROM feedback_inbox
        WHERE migration_version IS NULL OR migration_version < :version
        LIMIT 1
    """), dict(version=MIGRATION_VERSION)) is None


def ensure_inbox(db):
    if not installed(db):
        db.execute(text(LOCK))
        if not installed(db):
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS feedback_inbox (
                    id uuid PRIMARY KEY, owner varchar(64) NOT NULL, command uuid NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now(), fingerprint varchar(64) NOT NULL,
                    description text NOT NULL, images bytea[] NOT NULL, media text[] NOT NULL,
                    status text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','processing','verifying','resolved')),
                    analysis jsonb, destination text, issue bigint,
                    due timestamptz NOT NULL DEFAULT now(), lease uuid, failures int NOT NULL DEFAULT 0,
                    reason_code text, post_uncertain boolean NOT NULL DEFAULT false,
                    migration_version int NOT NULL DEFAULT 2,
                    UNIQUE (owner, command), UNIQUE (destination, issue),
                    CHECK (cardinality(images)=cardinality(media) AND cardinality(media)<=6)
                )
            """))
            _indexes(db)
            return
    columns = inbox_columns(db)
    if _up_to_date(db, columns):
        return
    db.execute(text(LOCK))
    columns = inbox_columns(db)
    if _up_to_date(db, columns):
        return
    db.execute(text("ALTER TABLE feedback_inbox ADD COLUMN IF NOT EXISTS reason_code text"))
    db.execute(text("ALTER TABLE feedback_inbox ADD COLUMN IF NOT EXISTS post_uncertain boolean NOT NULL DEFAULT false"))
    if "migration_version" not in columns:
        db.execute(text(
            "ALTER TABLE feedback_inbox ADD COLUMN IF NOT EXISTS migration_version int NOT NULL DEFAULT 1"
        ))
    db.execute(text("""
        UPDATE feedback_inbox
        SET post_uncertain=true, reason_code='reconcile_pending'
        WHERE (migration_version IS NULL OR migration_version < :version)
          AND issue IS NULL AND destination IS NOT NULL
    """), dict(version=MIGRATION_VERSION))
    db.execute(text("""
        UPDATE feedback_inbox
        SET failures=0, due=now()
        WHERE (migration_version IS NULL OR migration_version < :version)
          AND failures>0 AND status<>'resolved' AND issue IS NULL
          AND lease IS NULL
          AND (analysis IS NULL OR destination IS NOT NULL)
    """), dict(version=MIGRATION_VERSION))
    db.execute(text("""
        UPDATE feedback_inbox SET migration_version=:version
        WHERE migration_version IS NULL OR migration_version < :version
    """), dict(version=MIGRATION_VERSION))
    db.execute(text("ALTER TABLE feedback_inbox ALTER COLUMN migration_version SET DEFAULT 2"))
    _indexes(db)
