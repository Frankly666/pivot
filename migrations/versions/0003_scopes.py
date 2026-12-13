"""PostgreSQL scope inbox, durable coordination and parallel leases."""
from alembic import op

revision = '0003'
down_revision = '0002'

# 0001 imports current metadata. Keep this historical DDL independent of it.
fields = {
    'tasks': {
        'model_policy': "jsonb NOT NULL DEFAULT '{}'", 'phase': "varchar(48) NOT NULL DEFAULT 'legacy'",
        'progress_summary': 'text', 'working_state': "jsonb NOT NULL DEFAULT '{}'",
        'dispatch_spec': "jsonb NOT NULL DEFAULT '{}'", 'wake_version': 'integer NOT NULL DEFAULT 0',
        'handled_version': 'integer NOT NULL DEFAULT 0', 'wake_round': 'integer NOT NULL DEFAULT 0',
    },
    'jobs': {
        'step_id': "varchar(64) NOT NULL DEFAULT 'initial'", 'slot_key': "varchar(64) NOT NULL DEFAULT 'default'",
        'role_label': 'varchar(80)', 'parent_job_id': 'varchar(64)', 'brief_result': 'text',
        'artifact_refs': "jsonb NOT NULL DEFAULT '[]'", 'workspace_path': 'text',
    },
    'messages': {'task_id': 'varchar(64)', 'consumed_by_turn_id': 'varchar(64)'},
    'gates': {'job_id': 'varchar(64)'},
    'events': {'step_id': 'varchar(64)', 'branch_id': 'varchar(64)'},
}
indexes = {
    'uq_jobs_active_slot': "UNIQUE INDEX ON jobs(task_id,step_id,slot_key) WHERE state IN ('pending','leased')",
    'uq_gates_open_job': "UNIQUE INDEX ON gates(task_id,job_id,kind) WHERE state='open' AND job_id IS NOT NULL",
    'uq_gates_open_card': "UNIQUE INDEX ON gates(task_id,kind) WHERE state='open' AND job_id IS NULL",
    'ix_messages_scope': 'INDEX ON messages(session_id,task_id,status,created_at,id)',
    'ix_tasks_wake': 'INDEX ON tasks(updated_at) WHERE wake_version > handled_version',
}
legacy = {
    'uq_jobs_active_task': "jobs(task_id) WHERE state IN ('pending','leased')",
    'uq_gates_open_task': "gates(task_id) WHERE state='open' AND kind IN ('approval','review')",
    'uq_gates_open_clarify': "gates(task_id) WHERE state='open' AND kind='clarify'",
}


def upgrade():
    for table, columns in fields.items():
        for name, ddl in columns.items():
            op.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {ddl}')
    # Dispatch receipts carry task_ref blocks too, but belong to the global turn.
    op.execute("""UPDATE messages m SET task_id=t.id FROM tasks t
        WHERE m.role='user' AND m.session_id=t.session_id AND m.task_id IS NULL
        AND t.id=(SELECT b->>'task_id' FROM jsonb_array_elements(m.blocks) b WHERE b->>'kind'='task_ref' LIMIT 1)""")
    op.execute("""UPDATE messages a SET task_id=u.task_id FROM messages u WHERE u.role='user'
        AND a.role='assistant' AND a.turn_id=u.turn_id AND a.session_id=u.session_id AND u.task_id IS NOT NULL""")
    op.execute("UPDATE messages SET consumed_by_turn_id=turn_id WHERE status='done' AND role='user'")
    op.execute("UPDATE gates g SET job_id=j.id FROM jobs j WHERE g.task_id=j.task_id AND g.payload->>'job_id'=j.id")
    for name in legacy:
        op.execute(f'DROP INDEX IF EXISTS {name}')
    for name, ddl in indexes.items():
        op.execute('CREATE '+ddl.replace('INDEX ON', f'INDEX IF NOT EXISTS {name} ON'))


def downgrade():
    # Lock before the preflight, so no writer can introduce scoped state after it.
    op.execute('LOCK TABLE tasks, jobs, messages, gates, events IN ACCESS EXCLUSIVE MODE')
    for table, columns in fields.items():
        checks = []
        for name, ddl in columns.items():
            default = ddl.split(' DEFAULT ')[1] if ' DEFAULT ' in ddl else 'NULL'
            checks.append(f'{name} IS DISTINCT FROM {default}')
        condition = ' OR '.join(checks)
        op.execute(f"""DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM {table} WHERE {condition}) THEN
                RAISE EXCEPTION '0003 downgrade refused: {table} has scoped state. Export and verify before rollback.'
                    USING ERRCODE = '23514';
            END IF;
        END $$""")
    for name, ddl in legacy.items():
        op.execute(f'CREATE UNIQUE INDEX {name} ON {ddl}')
    for name in indexes:
        op.execute(f'DROP INDEX {name}')
    for table, columns in fields.items():
        for name in columns:
            op.execute(f'ALTER TABLE {table} DROP COLUMN {name}')
