"""Pure read queries and pure-function context projection (03 §3.3)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.orm import Session, object_session

from pivot_ledger import schema as S
from pivot_ledger.types import ActiveJobView, GateView, MessageView, Projection, TaskView, utcnow

ACTIVE_STATES = ("queued", "working", "waiting")
_REF_PATTERNS = ("那个", "刚才", "上次", "第二个", "它")
_ACTIVE_JOB_STATES = ("pending", "leased")
_TERMINAL_EVENT_KINDS = ("completed", "terminal_failure", "transient_error", "lease_expired")
_FINISHED_MSG_STATES = ("done", "failed", "aborted")
PROTECTED_RECENT_MESSAGES = 3
CLARIFY_LINE_PREFIX = "上一轮 clarify 问句: "
PROJECTED_TURNS = 10
PROJECTED_MESSAGES = 20
_PRIORITY_TAG = re.compile(r"/P(\d+)\)")
_STATUS_PREFIX = {"aborted": "已中止", "failed": "已失败"}


def _active_job_view(db: Session, task_id: str) -> ActiveJobView | None:
    """Pure read projection; no columns are added to jobs.

    Selection: the active job (pending/leased) wins; otherwise the most recently
    created job is the "current" view. Times are derived only when the existing
    data proves them — the job_leased event for start, a terminal event (or
    job.updated_at, when a start is known) for a terminal job's end. Otherwise null.
    """
    jobs = list(db.scalars(select(S.Job).where(S.Job.task_id == task_id).order_by(S.Job.created_at, S.Job.id)).all())
    if not jobs:
        return None
    job = next((j for j in reversed(jobs) if j.state in _ACTIVE_JOB_STATES), jobs[-1])
    evs = list(db.scalars(select(S.Event).where(S.Event.job_id == job.id).order_by(S.Event.occurred_at, S.Event.id)).all())
    terminal = job.state in ("done", "failed", "dead")

    # A leased/terminal job without its lease event has no provable start time.
    started = next((e.occurred_at for e in evs if e.kind == "job_leased"), None)

    completed = None
    if terminal:
        terminal_evs = [e.occurred_at for e in evs if e.kind in _TERMINAL_EVENT_KINDS]
        if terminal_evs:
            completed = max(terminal_evs)
        elif started is not None and job.updated_at >= started:
            completed = job.updated_at
        # No event and no derived safe pair -> leave completed_at null.

    worker = db.get(S.Worker, job.worker_id) if job.worker_id else None
    env = dict(job.envelope or {})
    executor = env.get("executor")
    return ActiveJobView(
        job_id=job.id, job_state=job.state,  # type: ignore[arg-type]
        worker_id=job.worker_id, worker_name=worker.name if worker else None,
        executor=str(executor) if executor is not None else None,
        started_at=started, completed_at=completed,
        attempts=job.attempts, fencing_token=job.fencing_token,
    )


def task_to_view(row: S.Task, db: Session | None = None) -> TaskView:
    session = db if db is not None else object_session(row)
    return TaskView(
        id=row.id, session_id=row.session_id, state=row.state, plugin=row.plugin,  # type: ignore[arg-type]
        access=row.access, repo=row.repo, priority=row.priority, goal=row.goal,  # type: ignore[arg-type]
        latest_result=row.latest_result, blocker=row.blocker, next_action=row.next_action,
        artifacts=list(row.artifacts or []), iteration=row.iteration,
        parent_task_id=row.parent_task_id, after_task_id=row.after_task_id,
        created_by_turn=row.created_by_turn,
        active_job=_active_job_view(session, row.id) if session is not None else None,
        created_at=row.created_at, updated_at=row.updated_at,
    )


def gate_to_view(row: S.Gate) -> GateView:
    return GateView(
        id=row.id, session_id=row.session_id, task_id=row.task_id, kind=row.kind,  # type: ignore[arg-type]
        payload=dict(row.payload or {}), state=row.state, expires_at=row.expires_at,
        resolved_by=row.resolved_by, created_at=row.created_at,
    )


def msg_to_view(row: S.Message) -> MessageView:
    return MessageView(
        id=row.id, session_id=row.session_id, channel=row.channel,
        client_message_id=row.client_message_id, role=row.role, text=row.text,
        blocks=list(row.blocks or []), status=row.status, turn_id=row.turn_id,
        created_at=row.created_at,
    )


def snapshot(db: Session, session_id: str) -> dict[str, Any]:
    msgs = list(db.scalars(select(S.Message).where(S.Message.session_id == session_id).order_by(desc(S.Message.created_at)).limit(40)).all())
    msgs.reverse()
    tasks = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id).order_by(desc(S.Task.updated_at)).limit(50)).all())
    gates = list(db.scalars(select(S.Gate).where(S.Gate.state == "open", S.Gate.session_id == session_id).order_by(desc(S.Gate.created_at))).all())
    active = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.role == "user", S.Message.status.in_(("pending", "processing"))).order_by(S.Message.created_at)).first()
    rt = db.get(S.Setting, ("runtime", "paused"))
    paused = bool((rt.value or {}).get("paused", False)) if rt else False
    prefs = list(db.scalars(select(S.Setting).where(S.Setting.namespace == "preference")).all())
    return {
        "session_id": session_id, "paused": paused,
        "active_turn": {"turn_id": active.turn_id, "status": active.status, "message_id": active.id} if active else None,
        "messages": [msg_to_view(m).model_dump(mode="json") for m in msgs],
        "tasks": [task_to_view(t, db).model_dump(mode="json") for t in tasks],
        "gates": [gate_to_view(g).model_dump(mode="json") for g in gates],
        "preferences": {p.key: (p.value or {}).get("value") for p in prefs},
    }


def list_tasks(db: Session, *, state: str | None = None, limit: int = 50, session_id: str | None = None) -> list[TaskView]:
    stmt = select(S.Task)
    if session_id:
        stmt = stmt.where(S.Task.session_id == session_id)
    if state:
        stmt = stmt.where(S.Task.state == state)
    return [task_to_view(r, db) for r in db.scalars(stmt.order_by(desc(S.Task.updated_at)).limit(limit)).all()]



def event_diff_fields(detail: dict | None) -> dict[str, object]:
    """Pull optional path/+N/−M from event.detail without inventing values.

    Recognized keys: path|file_path|file; additions; deletions.
    `changed_files` (int count) is NOT mapped to additions/deletions.
    """
    d = detail if isinstance(detail, dict) else {}
    out: dict[str, object] = {"path": None, "additions": None, "deletions": None}
    path = d.get("path")
    if path is None:
        path = d.get("file_path")
    if path is None:
        path = d.get("file")
    if isinstance(path, str) and path.strip():
        out["path"] = path.strip()
    for key in ("additions", "deletions"):
        val = d.get(key)
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            out[key] = val
        elif isinstance(val, float) and val == int(val):
            out[key] = int(val)
    return out


def get_task(db: Session, task_id: str, session_id: str | None = None) -> dict[str, Any] | None:
    row = db.get(S.Task, task_id)
    if row is None or session_id is not None and row.session_id != session_id:
        return None
    evs = list(db.scalars(select(S.Event).where(S.Event.task_id == task_id).order_by(S.Event.occurred_at)).all())
    gates = list(db.scalars(select(S.Gate).where(S.Gate.task_id == task_id).order_by(desc(S.Gate.created_at))).all())
    return {
        "task": task_to_view(row, db).model_dump(mode="json"),
        "events": [{**{"id": e.id, "kind": e.kind, "summary": e.summary, "actor": e.actor, "occurred_at": e.occurred_at.isoformat()}, **event_diff_fields(e.detail)} for e in evs],
        "gates": [gate_to_view(g).model_dump(mode="json") for g in gates],
    }


def search_tasks(db: Session, query: str, limit: int = 10, session_id: str | None = None) -> list[TaskView]:
    pat = f"%{query.strip()}%"
    stmt = select(S.Task).where(or_(S.Task.goal.ilike(pat), S.Task.latest_result.ilike(pat), S.Task.blocker.ilike(pat), S.Task.plugin.ilike(pat)))
    if session_id is not None:
        stmt = stmt.where(S.Task.session_id == session_id)
    return [task_to_view(r, db) for r in db.scalars(stmt.order_by(desc(S.Task.updated_at)).limit(limit)).all()]


def events_after(db: Session, cursor: int, limit: int = 50) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(S.Event).order_by(S.Event.ingested_at).offset(max(0, cursor)).limit(limit)).all())
    return [{"id": e.id, "task_id": e.task_id, "job_id": e.job_id, "kind": e.kind, "notify": e.notify, "summary": e.summary, "actor": e.actor, "occurred_at": e.occurred_at.isoformat()} for e in rows]


def list_workers(db: Session) -> list[dict[str, Any]]:
    return [
        {"id": w.id, "name": w.name, "labels": dict(w.labels or {}), "capacity": w.capacity, "revoked": w.revoked, "paused": w.paused, "last_seen_at": w.last_seen_at.isoformat() if w.last_seen_at else None}
        for w in db.scalars(select(S.Worker).order_by(S.Worker.created_at)).all()
    ]


def _format_task_line(t: S.Task) -> str:
    parts = [f"[{t.id}]({t.state}/{t.plugin}/P{t.priority}) {t.goal[:80]}"]
    if t.latest_result:
        parts.append(f"结果:{t.latest_result[:80]}")
    if t.blocker:
        parts.append(f"阻塞:{t.blocker[:80]}")
    if t.next_action:
        parts.append(f"下步:{t.next_action[:80]}")
    return " | ".join(parts)


ACTIVE_SECTION, DONE_SECTION, FOCUS_SECTION, RECENT_SECTION = "## 活跃任务", "## 最近已结束任务", "## 焦点事件", "## 最近对话"
FOCUS_LINE_PREFIX = "focus_event("


def _assemble(active_lines: list[str], done_lines: list[str], msg_lines: list[str], focus_lines: list[str] | None = None) -> str:
    """Focus events get their own section: they never take a 最近对话 protection slot."""
    sections = [ACTIVE_SECTION, *(active_lines or ["(无)"]), DONE_SECTION, *(done_lines or ["(无)"])]
    if focus_lines:
        sections += [FOCUS_SECTION, *focus_lines]
    sections += [RECENT_SECTION, *(msg_lines or ["(无)"])]
    return "\n".join(sections)


def protected_recent_lines(msg_lines: list[str]) -> list[str]:
    """The latest 3 conversation messages, plus the last main-brain clarify question.

    Both the ledger projection and the prompt budget trimmer use this same set, so
    neither can cut the newest context from the tail. Clarify questions are carried
    inside 最近对话 as `上一轮 clarify 问句: ` lines and do not use a real slot.
    """
    clarify = next((line for line in reversed(msg_lines) if line.startswith(CLARIFY_LINE_PREFIX)), None)
    recent = [line for line in msg_lines if not line.startswith((CLARIFY_LINE_PREFIX, FOCUS_LINE_PREFIX))][-PROTECTED_RECENT_MESSAGES:]
    return [*recent, *([clarify] if clarify else [])]


def _sections(text: str) -> list[tuple[str, list[str]]]:
    """Split an assembled projection into (header, data lines) sections, preserving order."""
    sections: list[tuple[str, list[str]]] = []
    for line in text.split("\n"):
        if line.startswith("## ") or not sections:
            sections.append((line, []))
        else:
            sections[-1][1].append(line)
    return sections


def _join_sections(sections: list[tuple[str, list[str]]]) -> str:
    return "\n".join(line for header, lines in sections for line in [header, *lines])


def protected_projection_lines(sections: list[tuple[str, list[str]]]) -> set[int]:
    """Line identities that must survive any trim: newest 3 messages + last clarify question."""
    recent = next((lines for header, lines in sections if header == RECENT_SECTION), [])
    return {id(line) for line in protected_recent_lines(recent)}


def protected_projection_floor(text: str) -> str:
    """The irreducible projection: every section header plus the protected recent lines.

    Whole lines only, so there is never a half-line or a sliced `## ` title. A budget
    smaller than this floor must be allowed to grow to it: the newest 3 conversation
    messages, the last clarify question and the section titles outrank the budget.
    """
    sections = _sections(text)
    protected = protected_projection_lines(sections)
    for _header, lines in sections:
        lines[:] = [line for line in lines if id(line) in protected]
    return _join_sections(sections)


def trim_projection(text: str, budget: int) -> tuple[str, int]:
    """Fit a projection into budget by evicting in a fixed order.

    Eviction order: old conversation lines (oldest first) -> finished tasks
    (oldest first) -> focus events (oldest first) -> active tasks from the lowest
    priority up (P3 -> P0), so a P0 active task is the last line to go.
    Never character-tail-cut: when the protected tail alone exceeds the budget,
    keep whole lines and let the projection exceed that budget. Returns
    (text, evicted_line_count).
    """
    if len(text) <= budget:
        return text, 0
    sections = _sections(text)
    protected = protected_projection_lines(sections)
    evicted = 0

    def pop_first(section_lines: list[str]) -> bool:
        idx = next((i for i, line in enumerate(section_lines) if id(line) not in protected), None)
        if idx is None:
            return False
        section_lines.pop(idx)
        return True

    def pop_last(section_lines: list[str]) -> bool:
        idx = next((i for i in range(len(section_lines) - 1, -1, -1) if id(section_lines[i]) not in protected), None)
        if idx is None:
            return False
        section_lines.pop(idx)
        return True

    def pop_lowest_priority_active(section_lines: list[str]) -> bool:
        victim, victim_key = None, None
        for i, line in enumerate(section_lines):
            if id(line) in protected:
                continue
            found = _PRIORITY_TAG.search(line)
            # Largest priority number (least important) goes first; among equals, the newest line.
            key = (int(found.group(1)) if found else -1, i)
            if victim_key is None or key > victim_key:
                victim, victim_key = i, key
        if victim is None:
            return False
        section_lines.pop(victim)
        return True

    def lines_of(header: str) -> list[str]:
        return next((lines for h, lines in sections if h == header), [])

    # 最近对话 and 焦点事件 are oldest-first; 已结束任务 is newest-first, so its end is the oldest.
    for section_lines, pop in (
        (lines_of(RECENT_SECTION), pop_first),
        (lines_of(DONE_SECTION), pop_last),
        (lines_of(FOCUS_SECTION), pop_first),
        (lines_of(ACTIVE_SECTION), pop_lowest_priority_active),
    ):
        while len(_join_sections(sections)) > budget and pop(section_lines):
            evicted += 1
    out = _join_sections(sections)
    if len(out) > budget:
        # Only reachable when the protected tail alone exceeds the budget. Never slice
        # characters out of the middle of a line: keep whole protected lines and the
        # section headers, even if that means the projection overruns this budget.
        out = protected_projection_floor(text)
    return out, evicted


def _task_ref_ids(m: S.Message) -> list[str]:
    return [str(block["task_id"]) for block in (m.blocks or [])
            if isinstance(block, dict) and block.get("kind") == "task_ref" and isinstance(block.get("task_id"), str) and block["task_id"]]


def _format_msg_line(m: S.Message, turn_status: str | None) -> str:
    """`role[已中止]: ` / `role[任务 tsk_x]: ` so the main brain can tell stopped, failed and task-bound lines apart."""
    marks = [*([_STATUS_PREFIX[turn_status]] if turn_status in _STATUS_PREFIX else []), *(f"任务 {tid}" for tid in _task_ref_ids(m))]
    return f"{m.role}[{', '.join(marks)}]: {m.text[:300]}" if marks else f"{m.role}: {m.text[:300]}"


def project(db: Session, session_id: str, budget: int = 8000, current_text: str = "", *, current_message_id: str | None = None, current_created_at: datetime | None = None) -> Projection:
    """Pure context projection from folded task rows + finished, earlier session window."""
    active_rows = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id, S.Task.state.in_(ACTIVE_STATES)).order_by(S.Task.priority, desc(S.Task.updated_at)).limit(20)).all())
    cutoff = utcnow() - timedelta(days=7)
    done_rows = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id, S.Task.state.notin_(ACTIVE_STATES), S.Task.updated_at >= cutoff).order_by(desc(S.Task.updated_at)).limit(10)).all())
    # Turn order, not assistant write time: a reply and its clarify gate are written when the
    # turn commits, which can be *after* the next message was queued. A turn is "earlier" when
    # its user message precedes the current one; the reply travels with it via turn_id.
    # The current message is already carried by 「## 当前用户消息」, and later queued
    # messages must not be seen early (restart/recover used to include both).
    current = db.get(S.Message, current_message_id) if current_message_id is not None else None
    anchor = current.created_at if current is not None else current_created_at
    user_stmt = select(S.Message).where(S.Message.session_id == session_id, S.Message.role == "user", S.Message.status.in_(_FINISHED_MSG_STATES))
    if current is not None:
        user_stmt = user_stmt.where(or_(S.Message.created_at < current.created_at, and_(S.Message.created_at == current.created_at, S.Message.id < current.id)))
    elif anchor is not None:
        user_stmt = user_stmt.where(S.Message.created_at < anchor)
    user_rows = list(db.scalars(user_stmt.order_by(desc(S.Message.created_at), desc(S.Message.id)).limit(PROJECTED_TURNS)).all())
    user_rows.reverse()
    turn_order = {row.turn_id: (row.created_at, row.id) for row in user_rows if row.turn_id}
    turn_status = {row.turn_id: row.status for row in user_rows if row.turn_id}
    msg_rows: list[S.Message] = []
    if turn_order:
        msg_rows = list(db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.status.in_(_FINISHED_MSG_STATES), S.Message.turn_id.in_(turn_order))).all())
        # Oldest turn first; inside a turn the user message, then its reply.
        msg_rows.sort(key=lambda m: (*turn_order[m.turn_id], 0 if m.role == "user" else 1, m.created_at, m.id))
        msg_rows = msg_rows[-PROJECTED_MESSAGES:]

    active_lines = [_format_task_line(t) for t in active_rows]
    done_lines = [_format_task_line(t) for t in done_rows]
    msg_lines = [_format_msg_line(m, turn_status.get(m.turn_id)) for m in msg_rows]
    focus_lines: list[str] = []
    if any(tok in current_text for tok in _REF_PATTERNS):
        sess = db.get(S.Session, session_id)
        if sess and sess.focus_task_id:
            evs = list(db.scalars(select(S.Event).where(S.Event.task_id == sess.focus_task_id).order_by(desc(S.Event.occurred_at)).limit(3)).all())
            focus_lines = [f"{FOCUS_LINE_PREFIX}{sess.focus_task_id}): {ev.kind} {ev.summary[:120]}" for ev in reversed(evs)]
    # 上一轮 clarify: the latest open main-brain clarify gate belonging to an earlier turn.
    # The gate is written at its turn's commit, so (like the reply) its created_at can be later
    # than the queued current message. "Earlier" follows the asking turn, by turn_id when the
    # gate carries one, else by the question it asked (older gates have no turn_id).
    clarify_stmt = select(S.Gate).where(S.Gate.session_id == session_id, S.Gate.kind == "clarify", S.Gate.state == "open", S.Gate.task_id.is_(None))
    if anchor is not None:
        earlier_turns = set(turn_order)
        asked_earlier = {m.text[:300] for m in msg_rows if m.role == "assistant"}
        latest = list(db.scalars(clarify_stmt.order_by(desc(S.Gate.created_at)).limit(5)).all())

        def _asked_earlier(gate: S.Gate) -> bool:
            payload = gate.payload or {}
            if payload.get("turn_id"):
                return payload["turn_id"] in earlier_turns
            return gate.created_at < anchor or str(payload.get("question") or "")[:300] in asked_earlier

        clarify = next((g for g in latest if _asked_earlier(g)), None)
    else:
        clarify = db.scalars(clarify_stmt.order_by(desc(S.Gate.created_at)).limit(1)).first()
    if clarify and (clarify.payload or {}).get("question"):
        question = str(clarify.payload["question"])[:300]
        if not msg_lines or not msg_lines[-1].endswith(question):
            msg_lines.append(f"{CLARIFY_LINE_PREFIX}{question}")

    full_text = _assemble(active_lines, done_lines, msg_lines, focus_lines)
    text_out, evicted = trim_projection(full_text, budget)
    return Projection(session_id=session_id, text=text_out, active_count=len(active_rows), done_count=len(done_rows), message_count=len(msg_lines), truncated=text_out != full_text, evicted=evicted)
