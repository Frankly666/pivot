"""Pure read queries and pure-function context projection (03 §3.3)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.types import GateView, MessageView, Projection, TaskView, utcnow

ACTIVE_STATES = ("queued", "working", "waiting")
_REF_PATTERNS = ("那个", "刚才", "上次", "第二个", "它")
_FINISHED_MSG_STATES = ("done", "failed", "aborted")
PROTECTED_RECENT_MESSAGES = 3
CLARIFY_LINE_PREFIX = "上一轮 clarify 问句: "


def task_to_view(row: S.Task) -> TaskView:
    return TaskView(
        id=row.id, session_id=row.session_id, state=row.state, plugin=row.plugin,  # type: ignore[arg-type]
        access=row.access, repo=row.repo, priority=row.priority, goal=row.goal,  # type: ignore[arg-type]
        latest_result=row.latest_result, blocker=row.blocker, next_action=row.next_action,
        artifacts=list(row.artifacts or []), iteration=row.iteration,
        parent_task_id=row.parent_task_id, after_task_id=row.after_task_id,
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
        "tasks": [task_to_view(t).model_dump(mode="json") for t in tasks],
        "gates": [gate_to_view(g).model_dump(mode="json") for g in gates],
        "preferences": {p.key: (p.value or {}).get("value") for p in prefs},
    }


def list_tasks(db: Session, *, state: str | None = None, limit: int = 50, session_id: str | None = None) -> list[TaskView]:
    stmt = select(S.Task)
    if session_id:
        stmt = stmt.where(S.Task.session_id == session_id)
    if state:
        stmt = stmt.where(S.Task.state == state)
    return [task_to_view(r) for r in db.scalars(stmt.order_by(desc(S.Task.updated_at)).limit(limit)).all()]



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
        "task": task_to_view(row).model_dump(mode="json"),
        "events": [{**{"id": e.id, "kind": e.kind, "summary": e.summary, "actor": e.actor, "occurred_at": e.occurred_at.isoformat()}, **event_diff_fields(e.detail)} for e in evs],
        "gates": [gate_to_view(g).model_dump(mode="json") for g in gates],
    }


def search_tasks(db: Session, query: str, limit: int = 10, session_id: str | None = None) -> list[TaskView]:
    pat = f"%{query.strip()}%"
    stmt = select(S.Task).where(or_(S.Task.goal.ilike(pat), S.Task.latest_result.ilike(pat), S.Task.blocker.ilike(pat), S.Task.plugin.ilike(pat)))
    if session_id is not None:
        stmt = stmt.where(S.Task.session_id == session_id)
    return [task_to_view(r) for r in db.scalars(stmt.order_by(desc(S.Task.updated_at)).limit(limit)).all()]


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


def _assemble(active_lines: list[str], done_lines: list[str], msg_lines: list[str]) -> str:
    sections = ["## 活跃任务", *(active_lines or ["(无)"]), "## 最近已结束任务", *(done_lines or ["(无)"]), "## 最近对话", *(msg_lines or ["(无)"])]
    return "\n".join(sections)


def protected_recent_lines(msg_lines: list[str]) -> list[str]:
    """The latest 3 conversation messages, plus the last main-brain clarify question.

    Both the ledger projection and the prompt budget trimmer use this same set, so
    neither can cut the newest context from the tail. Clarify questions are carried
    inside 最近对话 as `上一轮 clarify 问句: ` lines.
    """
    clarify = next((line for line in reversed(msg_lines) if line.startswith(CLARIFY_LINE_PREFIX)), None)
    recent = [line for line in msg_lines if not line.startswith(CLARIFY_LINE_PREFIX)][-PROTECTED_RECENT_MESSAGES:]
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


def trim_projection(text: str, budget: int) -> tuple[str, int]:
    """Fit a projection into budget by dropping the *earlier* unprotected lines first.

    Never tail-cut: the latest 3 conversation messages and the last clarify question
    in 最近对话 are protected. Earlier conversation lines go first, then other
    sections' data lines (oldest first). Returns (text, evicted_line_count).
    """
    if len(text) <= budget:
        return text, 0
    sections = _sections(text)
    recent = next((lines for header, lines in sections if header == "## 最近对话"), [])
    protected = {id(line) for line in protected_recent_lines(recent)}
    evicted = 0

    def pop_from(section_lines: list[str]) -> bool:
        idx = next((i for i, line in enumerate(section_lines) if id(line) not in protected), None)
        if idx is None:
            return False
        section_lines.pop(idx)
        return True

    # 最近对话's older lines first, then the other sections from oldest line to newest.
    ordered = [lines for header, lines in sections if header == "## 最近对话"]
    ordered += [lines for header, lines in sections if header != "## 最近对话"]
    for lines in ordered:
        while len(_join_sections(sections)) > budget and pop_from(lines):
            evicted += 1
    out = _join_sections(sections)
    if len(out) > budget:
        # Only reachable when the protected tail alone exceeds the budget: keep its tail.
        out = out[-budget:]
    return out, evicted


def project(db: Session, session_id: str, budget: int = 8000, current_text: str = "", *, current_message_id: str | None = None, current_created_at: datetime | None = None) -> Projection:
    """Pure context projection from folded task rows + finished, earlier session window."""
    active_rows = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id, S.Task.state.in_(ACTIVE_STATES)).order_by(S.Task.priority, desc(S.Task.updated_at)).limit(20)).all())
    cutoff = utcnow() - timedelta(days=7)
    done_rows = list(db.scalars(select(S.Task).where(S.Task.session_id == session_id, S.Task.state.notin_(ACTIVE_STATES), S.Task.updated_at >= cutoff).order_by(desc(S.Task.updated_at)).limit(10)).all())
    # Only finished messages that strictly precede the current message by identity:
    # the current message is already carried by 「## 当前用户消息」, and later queued
    # messages must not be seen early (restart/recover used to include both).
    msg_stmt = select(S.Message).where(S.Message.session_id == session_id, S.Message.status.in_(_FINISHED_MSG_STATES))
    current = db.get(S.Message, current_message_id) if current_message_id is not None else None
    if current is not None:
        msg_stmt = msg_stmt.where(S.Message.created_at <= current.created_at, S.Message.id != current.id)
    elif current_created_at is not None:
        msg_stmt = msg_stmt.where(S.Message.created_at < current_created_at)
    anchor = current.created_at if current is not None else current_created_at
    msg_rows = list(db.scalars(msg_stmt.order_by(desc(S.Message.created_at), desc(S.Message.id)).limit(20)).all())
    msg_rows.reverse()

    active_lines = [_format_task_line(t) for t in active_rows]
    done_lines = [_format_task_line(t) for t in done_rows]
    msg_lines = [f"{m.role}: {m.text[:300]}" for m in msg_rows]
    if any(tok in current_text for tok in _REF_PATTERNS):
        sess = db.get(S.Session, session_id)
        if sess and sess.focus_task_id:
            evs = list(db.scalars(select(S.Event).where(S.Event.task_id == sess.focus_task_id).order_by(desc(S.Event.occurred_at)).limit(3)).all())
            msg_lines.extend(f"focus_event({sess.focus_task_id}): {ev.kind} {ev.summary[:120]}" for ev in reversed(evs))
    # 上一轮 clarify: the latest open main-brain clarify gate before the current message.
    clarify_stmt = select(S.Gate).where(S.Gate.session_id == session_id, S.Gate.kind == "clarify", S.Gate.state == "open", S.Gate.task_id.is_(None))
    if anchor is not None:
        clarify_stmt = clarify_stmt.where(S.Gate.created_at < anchor)
    clarify = db.scalars(clarify_stmt.order_by(desc(S.Gate.created_at)).limit(1)).first()
    if clarify and (clarify.payload or {}).get("question"):
        question = str(clarify.payload["question"])[:300]
        if not msg_lines or not msg_lines[-1].endswith(question):
            msg_lines.append(f"{CLARIFY_LINE_PREFIX}{question}")

    full_text = _assemble(active_lines, done_lines, msg_lines)
    text_out, evicted = trim_projection(full_text, budget)
    return Projection(session_id=session_id, text=text_out, active_count=len(active_rows), done_count=len(done_rows), message_count=len(msg_lines), truncated=text_out != full_text, evicted=evicted)
