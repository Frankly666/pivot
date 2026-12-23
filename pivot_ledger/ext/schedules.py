"""Owner-scoped, database-only checks. No synthetic chat messages or dispatched jobs."""
from datetime import UTC
from uuid import uuid4

from sqlalchemy import exists, func, or_, select, text

from .. import schema as S
from .schedule_clock import ScheduleDraft, due_slot, preview, upcoming
from .schedule_schema import Plan, Run, ensure_installed, installed
from ..types import LedgerError, canonical_json, sha256_text, utcnow

_MISSING = "巡检对象不可用，请重新选择工作区内的卡片或项目。"
_STATES = {"failed": "失败", "working": "执行中", "queued": "排队中",
           "waiting": "待处理", "cancelled": "已取消", "done": "已完成"}


def _scope(owner, draft):
    filters = [S.Task.session_id == owner]
    if draft.task_id:
        filters.append(S.Task.id == draft.task_id)
    if draft.repo:
        filters.append(S.Task.repo == draft.repo)
    return filters


def _check_scope(db, owner, draft):
    if draft.task_id or draft.repo:
        if not db.scalar(select(exists().where(*_scope(owner, draft)))):
            raise LedgerError("missing_target", _MISSING, status=422)


def _sample(db, owner, draft):
    _check_scope(db, owner, draft)
    task = S.Task
    query = select(task.id, task.state, task.iteration).where(*_scope(owner, draft))
    if draft.watch == "failed":
        query = query.where(task.state == "failed")
    if draft.watch == "waiting":
        # Same projection as missionCounts.classifyBucket, not only approvals.
        open_gate = exists().where(S.Gate.task_id == task.id, S.Gate.session_id == task.session_id,
                                   S.Gate.state == "open")
        query = query.where(task.state.in_(("queued", "working", "waiting")),
                            or_(open_gate, task.state == "waiting", func.length(task.blocker) > 0))
    rows = db.execute(query.order_by(task.id))
    current = {key: state if draft.watch == "status" else iteration for key, state, iteration in rows}
    if draft.watch == "status" and not current:
        raise LedgerError("missing_target", _MISSING)
    return current


def _check(db, plan, draft):
    if draft.kind == "reminder":
        return "reminded", draft.body, [], True
    try:
        current = _sample(db, plan.owner, draft)
    except LedgerError as err:
        if err.code != "missing_target":
            raise
        notify = not plan.fault
        plan.fault = True
        return "failed", err.message, [], notify

    baseline = plan.checkpoint
    plan.checkpoint, plan.fault = current, False
    if draft.watch == "status":
        value = _STATES[current[draft.task_id]]
        if baseline is None:
            return "unchanged", "已建立基线：" + value, [], False
        if baseline != current:
            return "changed", f"任务状态：{_STATES[baseline[draft.task_id]]} → {value}", [draft.task_id], True
        return "unchanged", "状态未变化：" + value, [], False
    label = "失败" if draft.watch == "failed" else "待你处理"
    if baseline is None:
        return "unchanged", f"已建立基线：{len(current)} 个{label}任务", [], False
    added = [key for key, version in current.items() if baseline.get(key) != version]
    if added:
        return "changed", f"新增 {len(added)} 个{label}任务", added, True
    return "unchanged", f"无新增{label}任务", [], False


def _record(db, plan, trigger, slot, now, result):
    status, summary, ids, notified = result
    detail = dict(trigger=trigger, status=status, summary=summary, task_ids=ids, notified=notified,
                  scheduled_at=slot.astimezone(UTC).isoformat(), ran_at=now.astimezone(UTC).isoformat(), version=plan.version)
    run = Run(plan_id=plan.id, automatic_slot=slot if trigger == "scheduled" else None,
              notified=notified, detail=detail)
    db.add(run)
    db.flush()
    plan.last_run = dict(id=str(run.id), **detail)


def _advance(plan, following):
    plan.next_run_at = following
    if following is None:
        plan.state = "completed"


def _unread():
    return select(func.count()).select_from(Run).where(
        Run.plan_id == Plan.id, Run.id > Plan.read_through, Run.notified)


def _plans(owner):
    unread = _unread().scalar_subquery()
    return select(Plan.id, Plan.version, Plan.draft, Plan.state, Plan.next_run_at,
                  Plan.last_run, unread.label("unread_count")).where(Plan.owner == owner)


def _paused(db):
    row = db.get(S.Setting, ("runtime", "paused"))
    return row and row.value.get("paused")


def _first(db, owner, draft, now, checkpoint=None):
    _check_scope(db, owner, draft)
    slots = preview(draft, now)
    if draft.kind == "inspect" and checkpoint is None and len(slots) < 2:
        raise LedgerError("short", "首次巡检仅建立基线，请至少保留两次执行。", status=422)
    return slots[0]


def _amend(db, plan, action, now, draft):
    if plan.state == "archived" or (plan.state == "completed" and action != "archive"):
        raise LedgerError("finished", "计划已结束或已归档。")
    if action == "archive":
        plan.state, plan.next_run_at = "archived", None
    elif action == "edit":
        old = ScheduleDraft.model_validate(plan.draft)
        if (old.kind, old.task_id, old.repo, old.watch) != (draft.kind, draft.task_id, draft.repo, draft.watch):
            plan.checkpoint, plan.fault = None, False
        first = _first(db, plan.owner, draft, now, plan.checkpoint)
        if plan.state == "active" and (old.schedule, old.timezone, old.end_at) != (
                draft.schedule, draft.timezone, draft.end_at):
            plan.next_run_at = first
        plan.draft = draft.model_dump(mode="json", exclude_none=True)
    elif action == "pause" and plan.state == "active":
        plan.state, plan.next_run_at = "paused", None
    elif action == "resume" and plan.state == "paused":
        plan.next_run_at = _first(db, plan.owner, ScheduleDraft.model_validate(plan.draft), now, plan.checkpoint)
        plan.state = "active"
    elif action == "skip" and plan.state == "active":
        rule = ScheduleDraft.model_validate(plan.draft)
        target = plan.next_run_at.astimezone(UTC)
        slot, following, _ = due_slot(rule, target, now) if target <= now else (
            target, upcoming(rule, target), False)
        _record(db, plan, "manual", slot, now, ("skipped", "已跳过本次", [], False))
        _advance(plan, following)
    elif action == "run":
        if _paused(db):
            raise LedgerError("paused", "工作台已暂停。")
        rule = ScheduleDraft.model_validate(plan.draft)
        if rule.end_at and rule.end_at < now:
            raise LedgerError("expired", "已过截止时间，请先编辑计划。")
        _record(db, plan, "manual", now, now, _check(db, plan, rule))
    else:
        raise LedgerError("state_conflict", "计划状态已变化，请刷新。")
    plan.version += 1


class ScheduleStore:
    def __init__(self, ledger, owner, clock=utcnow):
        self.ledger, self.owner, self.clock = ledger, owner, clock

    def list(self):
        with self.ledger.readonly() as db:
            query = _plans(self.owner).order_by(Plan.next_run_at.asc().nulls_last(), Plan.id)
            return [dict(row) for row in db.execute(query).mappings()] if installed(db) else []

    def unread(self):
        with self.ledger.readonly() as db:
            return db.scalar(_unread().where(Plan.owner == self.owner)) if installed(db) else 0

    def preview(self, draft):
        with self.ledger.readonly() as db:
            _check_scope(db, self.owner, draft)
            return preview(draft, self.clock())

    def history(self, plan_id, before=None):
        with self.ledger.readonly() as db:
            query = select(Run).join(Plan).where(Plan.owner == self.owner, Plan.id == plan_id)
            if not installed(db) or not db.scalar(select(Plan.id).where(Plan.owner == self.owner, Plan.id == plan_id)):
                raise LedgerError("missing", "未找到该计划。", status=404)
            if before:
                query = query.where(Run.id < before)
            rows = db.scalars(query.order_by(Run.id.desc()).limit(51)).all()
            return dict(items=[dict(id=str(row.id), **row.detail) for row in rows[:50]], has_more=len(rows) > 50)

    def command(self, action, request_id, *, plan_id=None, version=None, draft=None, through_run_id=None):
        key = f"{self.owner}:{request_id}"
        digest = sha256_text(canonical_json([action, plan_id, version, through_run_id,
                                            draft.model_dump(mode="json") if draft else None]))
        with self.ledger._tx() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "schedule:" + key})
            saved = db.get(S.Idempotency, ("schedule_v1", key))
            if saved:
                if saved.result["digest"] != digest:
                    raise LedgerError("request_conflict", "此请求编号已用于不同操作。")
                plan_id = saved.result["id"]
            elif action == "create":
                first = _first(db, self.owner, draft, self.clock())
                ensure_installed(db)
                plan_id = str(uuid4())
                db.add(Plan(id=plan_id, owner=self.owner, state="active", next_run_at=first,
                            draft=draft.model_dump(mode="json", exclude_none=True)))
            else:
                query = select(Plan).where(Plan.owner == self.owner, Plan.id == plan_id).with_for_update()
                plan = db.scalar(query) if installed(db) else None
                if not plan:
                    raise LedgerError("missing", "未找到该计划。", status=404)
                if action == "read":
                    run = db.scalar(select(Run).where(Run.id == through_run_id, Run.plan_id == plan.id))
                    if not run:
                        raise LedgerError("watermark", "未找到对应的运行记录。", status=422)
                    plan.read_through = max(plan.read_through, run.id)
                elif version != plan.version:
                    raise LedgerError("revision", "计划已更新，请刷新后再操作。")
                else:
                    _amend(db, plan, action, self.clock(), draft)
            if not saved:
                db.add(S.Idempotency(scope="schedule_v1", key=key, result={"digest": digest, "id": plan_id},
                                     created_at=self.clock()))
            db.flush()
            return dict(db.execute(_plans(self.owner).where(Plan.id == plan_id)).mappings().one())

    def tick(self):
        """At most one rule per transaction. Overlapping scanners cannot claim the same slot."""
        with self.ledger._tx() as db:
            if not self.ledger.accepts_new_work:
                return False
            now = self.clock()
            if not installed(db) or _paused(db):
                return False
            plan = db.scalar(select(Plan).where(
                Plan.owner == self.owner, Plan.state == "active", Plan.next_run_at <= now
            ).order_by(Plan.next_run_at, Plan.id).limit(1).with_for_update(skip_locked=True))
            if not plan:
                return False
            draft = ScheduleDraft.model_validate(plan.draft)
            due, following, stale = due_slot(draft, plan.next_run_at.astimezone(UTC), now)
            result = ("skipped", "错过有效执行时间", [], False) if stale else _check(db, plan, draft)
            _record(db, plan, "scheduled", due, now, result)
            _advance(plan, following)
            plan.version += 1
            return True
