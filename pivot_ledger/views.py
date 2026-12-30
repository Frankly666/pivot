from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, desc, or_, select
from sqlalchemy.orm import Session, object_session
from pivot_ledger.active_job import active_job_view
from pivot_ledger import read_sql
from pivot_ledger import schema as S
from pivot_ledger.event_fields import (
    event_diff_fields,
    event_payload,
    event_reasoning_fields,
    event_status_fields,
    event_template_fields,
)
from pivot_ledger.git_evidence import STAGED_KIND
from pivot_ledger.memory import excerpt, summary_context
from pivot_ledger.projection import *
from pivot_ledger.projection import _assemble
from pivot_ledger.types import GateView, MessageView, Projection, TaskView, utcnow

ACTIVE_STATES = ("queued", "working", "waiting")
_FINISHED_MSG_STATES = ("done", "failed", "aborted")
PROJECTED_TURNS = 10
PROJECTED_MESSAGES = 10
_STATUS_PREFIX = {"aborted": "已中止", "failed": "已失败"}


def task_to_view(row: S.Task) -> TaskView:
    session = object_session(row)
    return TaskView(
        active_job=active_job_view(session, row.id) if session else None,
        model_policy=row.model_policy or {}, phase=row.phase or "legacy",
        progress_summary=row.progress_summary, created_by_turn=row.created_by_turn,
        id=row.id, session_id=row.session_id, state=row.state, plugin=row.plugin,
        access=row.access, repo=row.repo, priority=row.priority, goal=row.goal,
        latest_result=row.latest_result, blocker=row.blocker, next_action=row.next_action,
        artifacts=list(row.artifacts or []), iteration=row.iteration,
        parent_task_id=row.parent_task_id, after_task_id=row.after_task_id,
        created_at=row.created_at, updated_at=row.updated_at,
    )


def gate_to_view(row: S.Gate) -> GateView:
    return GateView(
        job_id=row.job_id, id=row.id, session_id=row.session_id, task_id=row.task_id,
        kind=row.kind, payload=dict(row.payload or {}), state=row.state,
        expires_at=row.expires_at, resolved_by=row.resolved_by, created_at=row.created_at,
    )


def msg_to_view(row: S.Message) -> MessageView:
    return MessageView(
        task_id=row.task_id, consumed_by_turn_id=row.consumed_by_turn_id,
        id=row.id, session_id=row.session_id, channel=row.channel,
        client_message_id=row.client_message_id, role=row.role, text=row.text,
        blocks=list(row.blocks or []), status=row.status, turn_id=row.turn_id,
        created_at=row.created_at,
    )


def with_card_retry(dto: dict[str, Any], failures: int) -> dict[str, Any]:
    if failures not in (1, 2):
        return dto
    return {**dto, "blocks": [*dto["blocks"], {"kind": "card_retry", "failures": failures}]}


def _orm_rows(db: Session, entity: type[Any]) -> list[Any]:
    return list(db.of(entity)) if hasattr(db, "of") else list(db.scalars(select(entity)).all())


def _snapshot_orm(db: Session, session_id: str, *, include_retries: bool) -> dict[str, Any]:
    active = set(ACTIVE_STATES)
    rows = [r for r in _orm_rows(db, S.Task) if r.session_id == session_id]
    live = sorted((r for r in rows if r.state in active),
                  key=lambda r: (r.priority, -r.updated_at.timestamp(), r.id))[:50]
    past = sorted((r for r in rows if r.state not in active),
                  key=lambda r: (-r.updated_at.timestamp(), r.id))[:50]
    tasks = live + past
    msgs = [r for r in _orm_rows(db, S.Message) if r.session_id == session_id and r.role != "wake"]
    msgs.sort(key=lambda r: (r.created_at, r.id), reverse=True)
    msgs = list(reversed(msgs[:40]))
    retry = {r.key: (r.value or {}).get("failures", 0) for r in _orm_rows(db, S.Setting)
             if r.namespace == "turn_owner"}
    message_data = []
    for row in msgs:
        dto = msg_to_view(row).model_dump(mode="json")
        message_data.append(with_card_retry(dto, retry.get(row.turn_id, 0)) if include_retries else dto)
    gates = [gate_to_view(r).model_dump(mode="json") for r in _orm_rows(db, S.Gate)
             if r.session_id == session_id and r.state == "open"]
    turns = [r for r in msgs if r.role == "user" and r.status in ("pending", "processing")]
    turns.sort(key=lambda r: (r.created_at, r.id))
    settings = _orm_rows(db, S.Setting)
    prefs = {r.key: (r.value or {}).get("value") for r in settings if r.namespace == "preference"}
    paused = next((bool((r.value or {}).get("paused", False)) for r in settings
                   if r.namespace == "runtime" and r.key == "paused"), False)
    active_turn = None if not turns else {
        "turn_id": turns[0].turn_id, "status": turns[0].status, "message_id": turns[0].id
    }
    return {
        "session_id": session_id, "paused": paused, "active_turn": active_turn,
        "messages": message_data, "tasks": [task_to_view(r).model_dump(mode="json") for r in tasks[:100]],
        "gates": gates, "preferences": prefs,
    }


def user_snapshot(db: Session, session_id: str) -> dict[str, Any]:
    if read_sql.postgres_available(db):
        return read_sql.snapshot(db, session_id)
    snap = _snapshot_orm(db, session_id, include_retries=True)
    return snap


def card_messages(db: Session, session_id: str, task_id: str) -> list[dict[str, Any]]:
    query = select(S.Message).where(
        S.Message.session_id == session_id, S.Message.task_id == task_id,
        S.Message.role != "wake",
    ).order_by(S.Message.created_at.desc(), S.Message.id.desc()).limit(40)
    rows = [msg_to_view(m).model_dump(mode="json") for m in db.scalars(query)]
    rows.reverse()
    _project_retries(db, session_id, rows)
    return rows


def _project_retries(db: Session, session_id: str, rows: list[dict[str, Any]]) -> None:
    turns = {m["turn_id"]: i for i, m in enumerate(rows)
             if m["role"] == "user" and m["session_id"] == session_id and m["task_id"]
             and m["turn_id"] and m["status"] in ("pending", "processing")}
    if not turns:
        return
    query = select(S.Setting).where(S.Setting.namespace == "turn_owner", S.Setting.key.in_(turns))
    for setting in db.scalars(query):
        rows[turns[setting.key]] = with_card_retry(
            rows[turns[setting.key]], (setting.value or {}).get("failures", 0)
        )


def recent_messages(db: Session, session_id: str) -> list[dict[str, Any]]:
    query = select(S.Message).where(
        S.Message.session_id == session_id, S.Message.role != "wake"
    ).order_by(desc(S.Message.created_at)).limit(40)
    return [msg_to_view(m).model_dump(mode="json") for m in reversed(db.scalars(query).all())]


def preferences(db: Session) -> dict[str, Any]:
    rows = db.scalars(select(S.Setting).where(S.Setting.namespace == "preference"))
    return {row.key: (row.value or {}).get("value") for row in rows}


def user_messages(db: Session, session_id: str) -> list[dict[str, Any]]:
    rows = recent_messages(db, session_id)
    _project_retries(db, session_id, rows)
    return rows


def snapshot(db: Session, session_id: str) -> dict[str, Any]:
    if read_sql.postgres_available(db):
        return read_sql.snapshot(db, session_id, include_retries=False)
    return _snapshot_orm(db, session_id, include_retries=False)


def _snapshot_tasks(db: Session, session_id: str) -> list[S.Task]:
    ids = select(S.Task.id).where(S.Task.session_id == session_id)
    active = S.Task.state.in_(ACTIVE_STATES)
    latest = (desc(S.Task.updated_at), S.Task.id)
    live = ids.where(active).order_by(S.Task.priority, *latest).limit(50)
    history = ids.where(~active).order_by(*latest).limit(50)
    stmt = select(S.Task).where(S.Task.session_id == session_id, or_(S.Task.id.in_(live), S.Task.id.in_(history)))
    return list(db.scalars(stmt.order_by(case((active, S.Task.priority), else_=4), *latest)).all())


def list_tasks(db: Session, *, state: str | None = None, limit: int = 50,
               session_id: str | None = None) -> list[TaskView]:
    if not read_sql.postgres_available(db):
        stmt = select(S.Task)
        if session_id:
            stmt = stmt.where(S.Task.session_id == session_id)
        if state:
            stmt = stmt.where(S.Task.state == state)
        return [task_to_view(r) for r in db.scalars(stmt.order_by(desc(S.Task.updated_at)).limit(limit)).all()]
    clauses, params = [], {"limit": limit}
    if session_id:
        clauses.append("t.session_id = :session_id")
        params["session_id"] = session_id
    if state:
        clauses.append("t.state = :state")
        params["state"] = state
    return read_sql.task_views(db, where_clause=" AND ".join(clauses) or "TRUE", params=params)[:limit]


def _orm_task_result(db: Session, row: S.Task) -> dict[str, Any]:
    jobs = {j.id: j for j in _orm_rows(db, S.Job) if j.task_id == row.id}
    gates = [g for g in _orm_rows(db, S.Gate) if g.task_id == row.id]
    opened = {g.id for g in gates if g.state == "open"}
    events = []
    rows = sorted((e for e in _orm_rows(db, S.Event)
                   if e.task_id == row.id and e.kind != STAGED_KIND),
                  key=lambda e: (e.occurred_at, e.id))
    for event in rows:
        payload = event_payload(event)
        job = jobs.get(event.job_id)
        branch = {}
        if job:
            env = dict(job.envelope or {})
            branch = {
                "gate_id": payload.get("gate_id") if payload.get("gate_id") in opened else None,
                "job_id": job.id, "step_id": event.step_id or job.step_id,
                "branch_id": event.branch_id or job.id,
                "equipment": [{"kind": x.get("kind"), "slug": x.get("slug")}
                               for x in env.get("equipment", [])] if event.kind == "job_leased" else [],
                "role_label": job.role_label, "artifact_sha256": payload.get("sha256"),
            }
        raw = {"id": event.id, "kind": event.kind, "summary": event.summary,
               "actor": event.actor, "occurred_at": event.occurred_at.isoformat()}
        events.append({**raw, **branch, **event_diff_fields(payload),
                       **event_template_fields(payload, job.envelope if job else None),
                       **event_reasoning_fields(payload), **event_status_fields(payload, row.state)})
    return {
        "task": task_to_view(row).model_dump(mode="json"), "events": events,
        "gates": [gate_to_view(g).model_dump(mode="json") for g in gates],
    }


def get_task(db: Session, task_id: str, session_id: str | None = None) -> dict[str, Any] | None:
    if read_sql.postgres_available(db):
        return read_sql.get_task(db, task_id, session_id)
    row = db.get(S.Task, task_id)
    if row is None or (session_id is not None and row.session_id != session_id):
        return None
    return _orm_task_result(db, row)


def search_tasks(db: Session, query: str, limit: int = 10,
                 session_id: str | None = None) -> list[TaskView]:
    if not read_sql.postgres_available(db):
        pat = f"%{query.strip()}%"
        stmt = select(S.Task).where(or_(S.Task.goal.ilike(pat), S.Task.latest_result.ilike(pat),
                                        S.Task.blocker.ilike(pat), S.Task.plugin.ilike(pat)))
        if session_id is not None:
            stmt = stmt.where(S.Task.session_id == session_id)
        return [task_to_view(r) for r in db.scalars(stmt.order_by(desc(S.Task.updated_at)).limit(limit)).all()]
    clauses = ["(t.goal ILIKE :pattern OR t.latest_result ILIKE :pattern OR t.blocker ILIKE :pattern OR t.plugin ILIKE :pattern)"]
    params: dict[str, Any] = {"pattern": f"%{query.strip()}%", "limit": limit}
    if session_id is not None:
        clauses.append("t.session_id = :session_id")
        params["session_id"] = session_id
    return read_sql.task_views(db, where_clause=" AND ".join(clauses), params=params)[:limit]


def events_after(db: Session, cursor: int, limit: int = 50) -> list[dict[str, Any]]:
    if read_sql.postgres_available(db):
        return read_sql.events_after(db, cursor, limit)
    rows = db.scalars(select(S.Event).where(S.Event.kind != STAGED_KIND)
                      .order_by(S.Event.ingested_at).offset(max(0, cursor)).limit(limit)).all()
    ids = {e.job_id for e in rows if e.job_id}
    jobs = {(j.task_id, j.id): j.envelope for j in db.scalars(select(S.Job).where(S.Job.id.in_(ids)))} if ids else {}
    return [{"id": e.id, "task_id": e.task_id, "job_id": e.job_id, "kind": e.kind,
             **event_template_fields(event_payload(e), jobs.get((e.task_id, e.job_id))),
             "notify": e.notify, "summary": e.summary, "actor": e.actor,
             "occurred_at": e.occurred_at.isoformat()} for e in rows]


def list_workers(db: Session) -> list[dict[str, Any]]:
    return [{"id": w.id, "name": w.name, "labels": dict(w.labels or {}), "capacity": w.capacity,
             "revoked": w.revoked, "paused": w.paused,
             "last_seen_at": w.last_seen_at.isoformat() if w.last_seen_at else None}
            for w in db.scalars(select(S.Worker).order_by(S.Worker.created_at)).all()]


def _format_task_line(t: S.Task) -> str:
    parts = [f"[{t.id}]({t.state}/{t.plugin}/P{t.priority}) {t.goal[:80]}"]
    if t.latest_result:
        parts.append(f"结果:{t.latest_result[:240]}")
    if t.blocker:
        parts.append(f"阻塞:{t.blocker[:80]}")
    if t.next_action:
        parts.append(f"下步:{t.next_action[:80]}")
    return " | ".join(parts)


def _task_ref_ids(m: S.Message) -> list[str]:
    return [str(b["task_id"]) for b in (m.blocks or [])
            if isinstance(b, dict) and b.get("kind") == "task_ref"
            and isinstance(b.get("task_id"), str) and b["task_id"]]


def _format_msg_line(m: S.Message, turn_status: str | None) -> str:
    marks = [*([_STATUS_PREFIX[turn_status]] if turn_status in _STATUS_PREFIX else []),
             *(f"任务 {tid}" for tid in _task_ref_ids(m))]
    return f"{m.role}[{', '.join(marks)}]: {excerpt(m.text, 300)}" if marks else f"{m.role}: {excerpt(m.text, 300)}"


def reasoning_text(blocks: Any) -> tuple[str, int | None] | None:
    if not isinstance(blocks, list):
        return None
    for block in blocks:
        if not isinstance(block, dict) or block.get("kind") != "reasoning":
            continue
        value = block.get("text")
        if not isinstance(value, str) or not value.strip():
            return None
        duration = block.get("duration_ms")
        return value, duration if isinstance(duration, int) and not isinstance(duration, bool) and duration >= 0 else None
    return None


def _history_window(db, session_id, current_message_id, current_created_at):
    current = db.get(S.Message, current_message_id) if current_message_id is not None else None
    anchor = current.created_at if current is not None else current_created_at
    stmt = select(S.Message).where(S.Message.task_id.is_(None), S.Message.session_id == session_id,
                                   S.Message.role == "user", S.Message.status.in_(_FINISHED_MSG_STATES))
    if current is not None:
        stmt = stmt.where(or_(S.Message.created_at < current.created_at,
                              and_(S.Message.created_at == current.created_at, S.Message.id < current.id)))
    elif anchor is not None:
        stmt = stmt.where(S.Message.created_at < anchor)
    from pivot_ledger.memory import groups, leaders, memory
    memo = memory(db, session_id)
    rows = list(db.scalars(leaders(stmt, memo).order_by(desc(S.Message.created_at),
                                                        desc(S.Message.id)).limit(PROJECTED_TURNS)).all())
    rows.reverse()
    turn_order = {r.turn_id: (r.created_at, r.id) for r in rows if r.turn_id}
    status = {r.turn_id: r.status for r in rows if r.turn_id}
    return anchor, memo, turn_order, status, [m for group in groups(db, rows) for m in group][-PROJECTED_MESSAGES:]


def _clarify_line(db: Session, session_id: str, anchor: datetime | None,
                  turn_order: dict[str, tuple[datetime, str]], msg_rows: list[S.Message]) -> str | None:
    stmt = select(S.Gate).where(S.Gate.session_id == session_id, S.Gate.kind == "clarify",
                                S.Gate.state == "open", S.Gate.task_id.is_(None))
    if anchor is None:
        gate = db.scalars(stmt.order_by(desc(S.Gate.created_at)).limit(1)).first()
    else:
        earlier = set(turn_order)
        asked = {m.text[:300] for m in msg_rows if m.role == "assistant"}
        gates = db.scalars(stmt.order_by(desc(S.Gate.created_at)).limit(5)).all()
        gate = next((g for g in gates if ((g.payload or {}).get("turn_id") in earlier
                      if (g.payload or {}).get("turn_id") else g.created_at < anchor
                      or str((g.payload or {}).get("question") or "")[:300] in asked)), None)
    question = str((gate.payload or {}).get("question") or "")[:300] if gate else ""
    return f"{CLARIFY_LINE_PREFIX}{question}" if question else None


def project(db: Session, session_id: str, budget: int = 8000, current_text: str = "",
            *, current_message_id: str | None = None,
            current_created_at: datetime | None = None) -> Projection:
    if read_sql.postgres_available(db):
        sql_projection = read_sql.project_sql(db, session_id, budget)
        if sql_projection is not None:
            return sql_projection
    active = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id,
        S.Task.state.in_(ACTIVE_STATES)).order_by(S.Task.priority, desc(S.Task.updated_at)).limit(20)).all())
    cutoff = utcnow() - timedelta(days=7)
    done = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id,
        S.Task.state.notin_(ACTIVE_STATES), S.Task.updated_at >= cutoff)
        .order_by(desc(S.Task.updated_at)).limit(10)).all())
    anchor, memo, order, status, msg_rows = _history_window(db, session_id, current_message_id, current_created_at)
    active_lines = [_format_task_line(t) for t in active]
    done_lines = [_format_task_line(t) for t in done]
    msg_lines = [_format_msg_line(m, status.get(m.turn_id)) for m in msg_rows]
    from pivot_ledger.memory import constraints
    focus = [constraints(m.text) for m in msg_rows if m.role == "user" and len(m.text) > 300]
    focus = [x for x in focus if x]
    if memo.get("rolling_summary"):
        msg_lines.insert(0, "历史摘要 " + summary_context(memo).replace("\n", " "))
    clarify = _clarify_line(db, session_id, anchor, order, msg_rows)
    if clarify and (not msg_lines or not msg_lines[-1].endswith(clarify.removeprefix(CLARIFY_LINE_PREFIX))):
        msg_lines.append(clarify)
    full = _assemble(active_lines, done_lines, msg_lines, focus)
    text_out, evicted = trim_projection(full, budget)
    return Projection(session_id=session_id, text=text_out, active_count=len(active), done_count=len(done),
                      message_count=len(msg_lines), truncated=text_out != full, evicted=evicted)
