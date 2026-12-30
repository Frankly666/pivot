from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from pivot_ledger.event_fields import (
    event_diff_fields,
    event_reasoning_fields,
    event_status_fields,
    event_template_fields,
)
from pivot_ledger.types import ActiveJobView, TaskView

def postgres_available(db: Session) -> bool:
    dialect = getattr(getattr(db, "bind", None), "dialect", None)
    return getattr(dialect, "name", None) == "postgresql" and callable(getattr(db, "connection", None))


def _execute(db: Session, sql: str, params: dict[str, Any]):
    connection = db.connection()
    raw = getattr(connection, "driver_connection", None)
    if raw is not None and hasattr(raw, "cursor"):
        try:
            with raw.cursor() as cursor:
                prepared = re.sub(r"(?<!:):([A-Za-z_]\w*)", r"%(\1)s", sql)
                cursor.execute(prepared, params, prepare=True)
                columns = [item.name for item in cursor.description]
                rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            return rows
        except (AttributeError, TypeError, NotImplementedError):
            pass
    return [dict(row) for row in connection.execute(text(sql), params).mappings()]


_TASK_OBJECT = """
jsonb_build_object(
  'active_job', aj.value,
  'model_policy', coalesce(t.model_policy, '{}'::jsonb),
  'phase', coalesce(t.phase, 'legacy'),
  'progress_summary', t.progress_summary,
  'created_by_turn', t.created_by_turn,
  'id', t.id, 'session_id', t.session_id, 'state', t.state,
  'plugin', t.plugin, 'access', t.access, 'repo', t.repo,
  'priority', t.priority, 'goal', t.goal, 'latest_result', t.latest_result,
  'blocker', t.blocker, 'next_action', t.next_action,
  'artifacts', coalesce(t.artifacts, '[]'::jsonb), 'iteration', t.iteration,
  'parent_task_id', t.parent_task_id, 'after_task_id', t.after_task_id,
  'created_at', to_char(t.created_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM'),
  'updated_at', to_char(t.updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM')
)
"""

_ACTIVE_JOB = """
LEFT JOIN LATERAL (
  SELECT jsonb_build_object(
    'job_id', j.id, 'job_state', j.state, 'worker_id', j.worker_id,
    'worker_name', w.name, 'executor', j.envelope->>'executor',
      'started_at', to_char(j.started_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM'),
    'completed_at', to_char(
      CASE WHEN j.state IN ('done', 'failed', 'dead')
        THEN coalesce(j.completed_at, CASE WHEN j.started_at IS NOT NULL THEN j.updated_at END)
      END, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM'),
    'attempts', j.attempts, 'fencing_token', j.fencing_token
  ) AS value
  FROM (
    SELECT j.id, j.state, j.worker_id, j.envelope, j.updated_at, j.attempts,
           j.fencing_token, j.created_at,
           min(e.occurred_at) FILTER (WHERE e.kind = 'job_leased') AS started_at,
           max(e.occurred_at) FILTER (
             WHERE e.kind IN ('completed', 'terminal_failure', 'transient_error', 'lease_expired')
           ) AS completed_at
    FROM jobs j
    LEFT JOIN events e ON e.task_id = t.id AND e.job_id = j.id
    WHERE j.task_id = t.id
    GROUP BY j.id
  ) j
  LEFT JOIN workers w ON w.id = j.worker_id
  ORDER BY (j.state IN ('pending', 'leased')) DESC, j.created_at DESC, j.id DESC
  LIMIT 1
) aj ON true
"""

_TASK_LIST_SQL = f"""
SELECT coalesce(jsonb_agg({_TASK_OBJECT} ORDER BY t.updated_at DESC, t.id DESC), '[]'::jsonb) AS value
FROM tasks t
{_ACTIVE_JOB}
WHERE __WHERE__
LIMIT :limit
"""

_SNAPSHOT_SQL = f"""
WITH selected AS (
  SELECT t.*
  FROM tasks t
  WHERE t.session_id = :sid
  ORDER BY CASE WHEN t.state IN ('queued', 'working', 'waiting') THEN 0 ELSE 1 END,
           t.priority, t.updated_at DESC, t.id DESC
  LIMIT 100
), task_rows AS (
  SELECT coalesce(jsonb_agg({_TASK_OBJECT} ORDER BY
      CASE WHEN t.state IN ('queued', 'working', 'waiting') THEN 0 ELSE 1 END,
      t.priority, t.updated_at DESC, t.id DESC), '[]'::jsonb) AS value
  FROM selected t
  {_ACTIVE_JOB}
), recent_messages AS (
  SELECT m.*, s.value AS owner
  FROM messages m
  LEFT JOIN settings s ON s.namespace = 'turn_owner' AND s.key = m.turn_id
  WHERE m.session_id = :sid AND m.role <> 'wake'
  ORDER BY m.created_at DESC, m.id DESC
  LIMIT 40
), message_rows AS (
  SELECT coalesce(jsonb_agg(jsonb_build_object(
      'task_id', task_id, 'consumed_by_turn_id', consumed_by_turn_id,
      'id', id, 'session_id', session_id, 'channel', channel,
      'client_message_id', client_message_id, 'role', role, 'text', text,
      'blocks', CASE WHEN :with_retries AND coalesce((owner->>'failures')::int, 0) IN (1, 2)
        THEN coalesce(blocks, '[]'::jsonb) || jsonb_build_array(
          jsonb_build_object('kind', 'card_retry', 'failures', (owner->>'failures')::int))
        ELSE coalesce(blocks, '[]'::jsonb) END,
      'status', status, 'turn_id', turn_id,
      'created_at', to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM')
    ) ORDER BY created_at, id), '[]'::jsonb) AS value
  FROM recent_messages
), gate_rows AS (
  SELECT coalesce(jsonb_agg(jsonb_build_object(
      'job_id', job_id, 'id', id, 'session_id', session_id, 'task_id', task_id,
      'kind', kind, 'payload', coalesce(payload, '{{}}'::jsonb), 'state', state,
      'expires_at', to_char(expires_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM'),
      'resolved_by', resolved_by,
      'created_at', to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM')
    ) ORDER BY created_at DESC, id DESC), '[]'::jsonb) AS value
  FROM gates WHERE session_id = :sid AND state = 'open'
), active_turn AS (
  SELECT jsonb_build_object('turn_id', turn_id, 'status', status, 'message_id', id) AS value
  FROM messages
  WHERE session_id = :sid AND role = 'user' AND status IN ('pending', 'processing')
  ORDER BY created_at, id LIMIT 1
), prefs AS (
  SELECT coalesce(jsonb_object_agg(key, value->'value'), '{{}}'::jsonb) AS value
  FROM settings WHERE namespace = 'preference'
), runtime AS (
  SELECT coalesce((value->>'paused')::boolean, false) AS paused
  FROM settings WHERE namespace = 'runtime' AND key = 'paused'
)
SELECT task_rows.value AS tasks, message_rows.value AS messages, gate_rows.value AS gates,
       coalesce((SELECT value FROM active_turn), NULL) AS active_turn,
       prefs.value AS preferences, coalesce((SELECT paused FROM runtime), false) AS paused
FROM task_rows, message_rows, gate_rows, prefs
"""

_GET_TASK_SQL = f"""
SELECT {_TASK_OBJECT} AS task, t.state AS task_state,
  coalesce((SELECT jsonb_agg(jsonb_build_object(
    'id', e.id, 'kind', e.kind, 'summary', e.summary, 'actor', e.actor,
    'occurred_at', to_char(e.occurred_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM'),
    'step_id', e.step_id, 'branch_id', e.branch_id,
    'detail', coalesce(e.detail, '{{}}'::jsonb),
    'job', CASE WHEN j.id IS NULL THEN NULL ELSE jsonb_build_object(
      'id', j.id, 'step_id', j.step_id, 'role_label', j.role_label,
      'envelope', jsonb_build_object('equipment', coalesce(j.envelope->'equipment', '[]'::jsonb),
        'template', jsonb_build_object('slug', j.envelope#>>'{{template,slug}}', 'name', j.envelope#>>'{{template,name}}'))) END
  ) ORDER BY e.occurred_at, e.id)
  FROM events e LEFT JOIN jobs j ON j.id = e.job_id
  WHERE e.task_id = t.id AND e.kind <> 'git_snapshot_staged'), '[]'::jsonb) AS events,
  coalesce((SELECT jsonb_agg(jsonb_build_object(
    'job_id', g.job_id, 'id', g.id, 'session_id', g.session_id, 'task_id', g.task_id,
    'kind', g.kind, 'payload', coalesce(g.payload, '{{}}'::jsonb), 'state', g.state,
    'expires_at', to_char(g.expires_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM'),
    'resolved_by', g.resolved_by,
    'created_at', to_char(g.created_at, 'YYYY-MM-DD"T"HH24:MI:SS.USTZH:TZM')
  ) ORDER BY g.created_at DESC, g.id DESC)
  FROM gates g WHERE g.task_id = t.id), '[]'::jsonb) AS gates
FROM tasks t
{_ACTIVE_JOB}
WHERE t.id = :task_id AND (CAST(:session_id AS text) IS NULL OR t.session_id = :session_id)
"""


def _datetime(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _active_job(value: Any) -> ActiveJobView | None:
    if not value:
        return None
    value = dict(value)
    for key in ("started_at", "completed_at"):
        value[key] = _datetime(value.get(key))
    return ActiveJobView.model_construct(**value)


def task_view(value: dict[str, Any]) -> TaskView:
    data = dict(value)
    data["active_job"] = _active_job(data.get("active_job"))
    for key in ("created_at", "updated_at"):
        data[key] = _datetime(data[key])
    return TaskView.model_construct(**data)


def task_views(
    db: Session, *, where_clause: str = "TRUE", params: dict[str, Any] | None = None
) -> list[TaskView]:
    bound = {"limit": 100, **(params or {})}
    rows = _execute(db, _TASK_LIST_SQL.replace("__WHERE__", where_clause), bound)
    values = rows[0].get("value", rows[0].get("jsonb_agg")) if rows else []
    return [task_view(row) for row in (values or [])]


def snapshot(db: Session, session_id: str, *, include_retries: bool = True) -> dict[str, Any]:
    rows = _execute(db, _SNAPSHOT_SQL, {"sid": session_id, "with_retries": include_retries})
    result = rows[0]
    return {
        "session_id": session_id,
        "paused": result["paused"],
        "active_turn": result["active_turn"],
        "messages": result["messages"],
        "tasks": result["tasks"],
        "gates": result["gates"],
        "preferences": result["preferences"],
    }


def get_task(db: Session, task_id: str, session_id: str | None = None) -> dict[str, Any] | None:
    rows = _execute(db, _GET_TASK_SQL, {"task_id": task_id, "session_id": session_id})
    row = rows[0] if rows else None
    if row is None:
        return None
    task = task_view(row["task"])
    gates = row["gates"]
    opened = {gate["id"] for gate in gates if gate["state"] == "open"}
    events = []
    for raw in row["events"]:
        payload = raw.pop("detail") or {}
        job = raw.pop("job")
        branch: dict[str, Any] = {}
        if job is not None:
            envelope = job.get("envelope") or {}
            equipment = [
                {"kind": item.get("kind"), "slug": item.get("slug")} for item in envelope.get("equipment", [])
            ]
            branch = {
                "gate_id": payload.get("gate_id") if payload.get("gate_id") in opened else None,
                "job_id": job["id"],
                "step_id": raw.pop("step_id") or job["step_id"],
                "branch_id": raw.pop("branch_id") or job["id"],
                "equipment": equipment if raw["kind"] == "job_leased" else [],
                "role_label": job["role_label"],
                "artifact_sha256": payload.get("sha256"),
            }
        else:
            raw.pop("step_id")
            raw.pop("branch_id")
        raw["occurred_at"] = _datetime(raw["occurred_at"]).isoformat()
        events.append(
            {
                **raw,
                **branch,
                **event_diff_fields(payload),
                **event_template_fields(payload, job.get('envelope') if job else None),
                **event_reasoning_fields(payload),
                **event_status_fields(payload, row["task_state"]),
            }
        )
    value = {"task": task.model_dump(mode="json"), "events": events, "gates": gates}
    return value


def project_sql(db: Session, session_id: str, budget: int = 8000) -> None:
    """Reserved SQL projection hook for PostgreSQL callers."""
    return None


def events_after(db: Session, cursor: int, limit: int) -> list[dict[str, Any]]:
    sql = """
    SELECT e.id, e.task_id, e.job_id, e.kind, e.notify, e.summary, e.actor, e.occurred_at,
           coalesce(j.envelope#>>'{template,slug}', e.detail->>'template_slug') AS template_slug,
           coalesce(j.envelope#>>'{template,name}', e.detail->>'template_name') AS template_name
    FROM events e LEFT JOIN jobs j ON j.id = e.job_id AND j.task_id = e.task_id
    WHERE e.kind <> 'git_snapshot_staged'
    ORDER BY e.ingested_at OFFSET :cursor LIMIT :limit
    """
    rows = _execute(db, sql, {"cursor": max(0, cursor), "limit": limit})
    return [{**dict(row), "occurred_at": row["occurred_at"].isoformat()} for row in rows]
