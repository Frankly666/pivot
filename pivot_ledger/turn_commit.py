from __future__ import annotations
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Literal
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session
from pivot_ledger import schema as S
from pivot_ledger.messages import owner_matches
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.tasks import create_task_in_tx
from pivot_ledger.types import LedgerError, TaskSpec, utcnow
from pivot_ledger.views import gate_to_view, msg_to_view, task_to_view, with_card_retry
@dataclass(frozen=True)
class TurnEffect:
    kind: Literal['dispatch', 'clarify', 'remember', 'forward']
    task: TaskSpec | None = None
    question: str = ''
    key: str = ''
    value: str | None = None
@dataclass
class TurnCommit:
    turn_id: str
    owner: str
    attempt: int
    reply: str
    effects: list[TurnEffect] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    batch: list[str] = field(default_factory=list)
    version: int = 0
    card: dict | None = None
    stopped: bool = False
    failed: bool = False
    reasoning: dict[str, Any] | None = None
    daily_blocks: list[dict[str, Any]] = field(default_factory=list)
    failure_kind: str = 'other'
@dataclass
class TurnPublication:
    status: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    gates: list[dict[str, Any]] = field(default_factory=list)
    task_ids: list[str] = field(default_factory=list)
    duplicate: bool = False
    reasoning: dict[str, Any] | None = None
def _remember(db: Session, key: str, value: str | None) -> None:
    clean, row = (redact_text(value, field='preference.value', max_chars=500) if value is not None else None, db.get(S.Setting, ('preference', key)))
    if clean is None and row:
        db.delete(row)
    elif row:
        row.value, row.updated_at = ({'value': clean}, utcnow())
    else:
        db.add(S.Setting(namespace='preference', key=key, value={'value': clean}, updated_at=utcnow()))
def _append_view(out, field, value, convert):
    getattr(out, field).append(convert(value).model_dump(mode='json'))
def _gate_views(out, gates):
    out.gates.extend(gate_to_view(gate).model_dump(mode='json') for gate in gates)
def _apply_effect(db: Session, message: S.Message, effect: TurnEffect, idx: int, out: TurnPublication, opened: list[str]) -> None:
    if effect.kind == 'dispatch' and effect.task:
        from dataclasses import replace
        from pivot_ledger.dependencies import resolve_source
        sources = tuple(dict.fromkeys((resolve_source(s, out.task_ids) for s in (effect.task.after_task, *effect.task.after_tasks) if s)))
        spec = TaskSpec(**{ **replace(effect.task, after_task=sources[0] if sources else None, after_tasks=sources).__dict__,
            'session_id': message.session_id, 'created_by_turn': message.turn_id, })
        view = create_task_in_tx(db, f'{message.turn_id}:d{idx}', spec, spec.title, spec.goal)
        out.task_ids.append(view.id)
        _append_view(out, 'tasks', db.get(S.Task, view.id), task_to_view)
        _gate_views(out, db.scalars(select(S.Gate).where(S.Gate.task_id == view.id, S.Gate.state == 'open')).all())
    elif effect.kind == 'forward':
        from pivot_ledger.messages import forward
        forward(db, message, effect, out)
    elif effect.kind == 'clarify':
        if message.task_id:
            from pivot_ledger.guard import reuse_or_open_gate
            gate = reuse_or_open_gate( db, session_id=message.session_id, task_id=message.task_id, kind='clarify',
                payload={'question': effect.question, 'task_ref': message.task_id, 'turn_id': message.turn_id},
                now=utcnow(), expires_at=utcnow() + timedelta(hours=24), )
            _append_view(out, 'gates', gate, gate_to_view)
            return
        gate = S.Gate( id=f'gat_{uuid.uuid4().hex[:14]}', session_id=message.session_id,
            kind='clarify', payload={'question': effect.question, 'turn_id': message.turn_id}, state='open', created_at=utcnow(),
            expires_at=utcnow() + timedelta(hours=24), )
        db.add(gate)
        db.flush()
        opened.append(gate.id)
        _append_view(out, 'gates', gate, gate_to_view)
    elif effect.kind == 'remember':
        _remember(db, effect.key, effect.value)
def _close_earlier_session_clarify(db: Session, message: S.Message, opened: list[str], out: TurnPublication) -> None:
    if _user_task_ref_ids(message):
        return
    earlier_rows = db.scalars(select(S.Message).where( S.Message.session_id == message.session_id, or_(S.Message.created_at < message.created_at,
            and_(S.Message.created_at == message.created_at, S.Message.id < message.id)), )).all()
    earlier_turns = {row.turn_id for row in earlier_rows if row.role == 'user'}
    asked_earlier = {row.text[:300] for row in earlier_rows if row.role == 'assistant'}
    for gate in db.scalars(select(S.Gate).where( S.Gate.session_id == message.session_id, S.Gate.kind == 'clarify',
        S.Gate.state == 'open', S.Gate.task_id.is_(None), S.Gate.id.notin_(opened), ).order_by(S.Gate.created_at).with_for_update()).all():
        payload = gate.payload or {}
        asked = payload.get('turn_id') in earlier_turns if payload.get('turn_id') else str(payload.get('question') or '')[:300] in asked_earlier
        if not asked:
            continue
        gate.state, gate.resolved_by, gate.resolved_at = ('cancelled', 'superseded', utcnow())
        gate.payload = {**dict(gate.payload or {}), 'closed_by_turn': message.turn_id}
        _append_view(out, 'gates', gate, gate_to_view)
def _stop_requested(db: Session, turn_id: str) -> bool:
    return db.scalars(select(S.Event).where(S.Event.kind == 'turn_stop_requested', S.Event.detail['turn_id'].as_string() == turn_id)).first() is not None
def _stopped(message: S.Message) -> TurnPublication:
    return TurnPublication(status='aborted', messages=[msg_to_view(message).model_dump(mode='json')])
def _user_task_ref_ids(message: S.Message) -> list[str]:
    return [ block['task_id'] for block in message.blocks or [] if isinstance(block, dict) and block.get('kind') == 'task_ref'
        and isinstance(block.get('task_id'), str) and block['task_id'] ]
def _assistant_task_ref_blocks(message: S.Message, dispatched: list[str]) -> list[dict[str, str]]:
    ids = _user_task_ref_ids(message)
    for tid in dispatched:
        if tid not in ids:
            ids.append(tid)
    return [{'kind': 'task_ref', 'task_id': tid} for tid in ids]
def _bind_card_attachments(db, card, message):
    if message.role != 'user':
        return
    from pivot_ledger.attachments import attachment_meta
    items = [item for block in message.blocks if block.get('kind') == 'attachments' for item in block['items']]
    attachments = [{**item, 'digest': meta['digest']} for item in items if (meta := attachment_meta(db, item['handle'], session_id=message.session_id))]
    if attachments:
        card.dispatch_spec = {**card.dispatch_spec, 'attachments': attachments}
def _unchanged_delivery(db, card, message, plan, followers=()):
    from pivot_ledger.coordination import pending
    from pivot_ledger.presentation import plain_card_input
    if ( not plan.failed or card.state != 'done' or card.access != 'readonly' or not card.latest_result or not card.dispatch_spec
        or card.handled_version != card.wake_version or plan.card or plan.effects or plan.tool_calls or len(followers) != len(plan.batch)
        or card.dispatch_spec.get('review_pending') or card.dispatch_spec.get('intent_pending') or pending(card) ):
        return False
    if any((m.task_id != card.id or m.session_id != card.session_id or (not plain_card_input(m)) for m in (message, *followers))):
        return False
    active, gates = ( select(S.Job.id).where(S.Job.task_id == card.id, S.Job.state.in_(('pending', 'leased', 'blocked'))),
        select(S.Gate.id).where(S.Gate.task_id == card.id, S.Gate.state == 'open'), )
    return not (db.scalar(active.limit(1)) or db.scalar(gates.limit(1)))
def _defer_card_failure(db, card, message, plan, followers):
    from pivot_ledger.coordination import event
    from pivot_ledger.delivery import successful
    stage, meta = ('汇总' if successful(db, card) else '协调', db.get(S.Setting, ('turn_owner', plan.turn_id)))
    count = int(meta.value.get('failures', 0)) + 1
    retry = count < 3
    plan.reply = f'任务 {card.id} {stage}失败，已保留现有记录。' + ('将自动重试。' if retry else '请在本卡确认后继续，勿重复派单。')
    keep_delivery = _unchanged_delivery(db, card, message, plan, followers)
    if keep_delivery:
        scope = f'本批 {len(followers) + 1} 条追问' if followers else '本次追问'
        plan.reply = scope + '处理失败，新要求未生效。上次交付保持不变。' + ('将自动重试。' if retry else '请重新发送本次要求。')
    kind = plan.failure_kind if plan.failure_kind in ('config', 'timeout', 'model', 'schema', 'ledger') else 'other'
    detail = dict(turn=plan.turn_id, stage=stage, failures=count, retry=retry, failure_kind=kind)
    detail.update(preserved=True) if keep_delivery else None
    event(db, card, 'coordination_failed', plan.reply, **detail)
    if keep_delivery and (not retry):
        return _publish_commit(db, message, followers, plan, TurnPublication(status='failed'), card, plan.reply)
    if retry:
        message.status = 'pending'
        meta.value = {**meta.value, 'failures': count, 'lease_until': (utcnow() + timedelta(seconds=2 ** count)).isoformat()}
        retrying = TurnPublication(status='pending')
        if message.role == 'user' and message.session_id == card.session_id:
            retrying.messages.append(with_card_retry(msg_to_view(message).model_dump(mode='json'), count))
        if keep_delivery:
            return retrying
        if card.state in ('done', 'failed'):
            card.state = 'working'
            plan.reply = '前版结果已保留，本次要求尚未完成。' + plan.reply
            card.latest_result = None
        card.phase, card.progress_summary = ('retrying', plan.reply)
        retrying.tasks.append(task_to_view(card).model_dump(mode='json'))
        return retrying
def _validate_daily(message, plan):
    daily = message.session_id.startswith('daily:')
    mode = next((b.get('mode') for b in message.blocks or () if isinstance(b, dict) and b.get('kind') == 'daily_mode'), 'chat')
    invalid = (plan.effects or plan.card or plan.batch) if daily else plan.daily_blocks
    invalid = invalid or (daily and mode not in ('codex', 'plan', 'agent') and (plan.tool_calls or plan.daily_blocks))
    proposal = daily and mode not in ('codex', 'agent') and any(isinstance(b, dict) and b.get('kind') == 'config_proposal' for b in plan.daily_blocks)
    invalid = invalid or proposal
    if invalid:
        msg = '规划模式不可提交配置变更卡' if proposal else ('日常对话只可提交回答' if daily else '配置块仅适用于日常对话')
        raise LedgerError('daily_only', msg, status=422)
def commit_turn(db: Session, plan: TurnCommit) -> TurnPublication:
    message = db.scalars(select(S.Message).where(S.Message.turn_id == plan.turn_id, S.Message.role.in_(('user', 'wake'))).with_for_update()).first()
    if message is None:
        raise LedgerError('turn_not_found', '回合不存在。', status=404)
    if message.status in {'done', 'failed', 'aborted'}:
        return TurnPublication(status=message.status, duplicate=True)
    if not owner_matches(db, message, plan.owner, plan.attempt):
        raise LedgerError('stale_turn_owner', '回合执行租约已失效，未提交迟到结果。', status=409)
    if plan.stopped or _stop_requested(db, plan.turn_id):
        message.status = 'aborted'
        return _stopped(message)
    _validate_daily(message, plan)
    is_daily = message.session_id.startswith('daily:')
    reply, out, followers, card = ( redact_text(plan.reply or '(已处理)', field='turn.text', max_chars=32000 if is_daily else 4000, allow_code=is_daily),
        TurnPublication(status='failed' if plan.failed else 'done', messages=[]), list(db.scalars(select(S.Message).where(
            S.Message.id.in_(plan.batch), S.Message.session_id == message.session_id, S.Message.task_id == message.task_id, S.Message.status == 'pending',
        ).order_by(S.Message.created_at, S.Message.id).with_for_update())) if plan.batch else [],
        db.get(S.Task, message.task_id, with_for_update=True) if message.task_id else None, )
    if card and card.state == 'cancelled':
        message.status = 'aborted'
        return _stopped(message)
    if len(followers) != len(plan.batch) or (card and plan.version != card.wake_version):
        message.status = 'pending'
        meta = db.get(S.Setting, ('turn_owner', plan.turn_id))
        meta.value = {**meta.value, 'lease_until': utcnow().isoformat()}
        return TurnPublication(status='pending', duplicate=True)
    from pivot_ledger.presentation import eligible, reply as present, request_mode
    if eligible(card) and (not followers) and (mode := request_mode(message)):
        text = present(db, card, message, mode)
        display = TurnCommit(plan.turn_id, plan.owner, plan.attempt, text, tool_calls=[{'kind': 'presentation'}])
        return _publish_commit(db, message, (), display, TurnPublication(status='done'), card, text)
    if card and (card.dispatch_spec or plan.card is not None):
        if plan.failed:
            deferred = _defer_card_failure(db, card, message, plan, followers)
            if deferred:
                return deferred
        _bind_card_attachments(db, card, message)
        from pivot_ledger.coordination import reduce_card
        reduce_card(db, card, message, plan, out, followers)
        reply = redact_text(plan.reply, field='turn.text')
    return _publish_commit(db, message, followers, plan, out, card, reply)
def _publish_commit(db, message, followers, plan, out, card, reply):
    for other in followers:
        other.status, other.consumed_by_turn_id = out.status, plan.turn_id
    opened: list[str] = []
    request = '\n'.join((m.text for m in [message, *followers]))
    for idx, effect in enumerate(plan.effects):
        if effect.task and effect.task.coordinated and (len(plan.effects) == 1 or len(effect.task.after_tasks) > 1):
            from dataclasses import replace
            effect = replace(effect, task=replace(effect.task, request=request))
        _apply_effect(db, message, effect, idx, out, opened)
    if not plan.failed and (not card) and (not message.session_id.startswith('daily:')):
        _close_earlier_session_clarify(db, message, opened, out)
    blocks = _assistant_task_ref_blocks(message, out.task_ids)
    is_daily = message.session_id.startswith('daily:')
    blocks = [*blocks, *redact_payload(plan.daily_blocks, field='turn.daily_blocks', max_chars=64000 if is_daily else 16000, allow_code=is_daily, max_text_chars=8000 if is_daily else 4000)] if plan.daily_blocks else blocks
    blocks = [dict(plan.reasoning), *blocks] if getattr(plan, 'reasoning', None) is not None else blocks
    message.consumed_by_turn_id = plan.turn_id
    assistant = S.Message( task_id=message.task_id, id=f'msg_{uuid.uuid4().hex[:16]}', session_id=message.session_id, channel=message.channel,
        client_message_id=f'asst_{plan.turn_id}', role='assistant', text=reply, blocks=blocks, status='done', turn_id=plan.turn_id, created_at=utcnow(), )
    db.add(assistant)
    from pivot_ledger.memory import mark
    if not plan.failed:
        mark(db, message, reply, followers)
    message.status = 'failed' if plan.failed else 'done'
    db.add(S.Event( id=f'evt_trn_{uuid.uuid4().hex[:12]}', kind='turn_recorded', notify=False, summary=reply[:180], detail={'turn_id': plan.turn_id,
        'tool_calls': redact_payload(plan.tool_calls), 'usage': redact_payload(plan.usage)}, actor='router', occurred_at=utcnow(), ingested_at=utcnow(), ))
    db.add(S.Idempotency(scope='record_turn', key=plan.turn_id, result={'status': out.status, 'task_ids': out.task_ids}, created_at=utcnow()))
    db.flush()
    incoming = [msg_to_view(m).model_dump(mode='json') for m in [message, *followers] if m.role != 'wake']
    out.messages = [*incoming, *out.messages, msg_to_view(assistant).model_dump(mode='json')]
    out.reasoning = dict(plan.reasoning) if getattr(plan, 'reasoning', None) is not None else None
    return out
