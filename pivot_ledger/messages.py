from __future__ import annotations
import logging
import re
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any
from sqlalchemy import select, text, tuple_
from sqlalchemy.orm import Session
from pivot_ledger import schema as S
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.types import LedgerError, MessageView, canonical_json, sha256_text, utcnow, validate_priority
from pivot_ledger.views import msg_to_view
from pivot_ledger.repo_pin import valid_pin
from pivot_ledger.worker_templates import TEMPLATE_SLUG_PATTERN
def _ensure(condition, code, message, status=422):
    if not condition:
        raise LedgerError(code, message, status=status)
@dataclass(frozen=True)
class AcceptedMessage:
    view: MessageView
    duplicate: bool
@dataclass(frozen=True)
class ClaimedTurn:
    message: MessageView
    owner: str
    attempt: int
    batch: list[str]
    version: int
def request_hash( text: str, task_ref: str | None, attachments: list[dict[str, Any]], worker_model=None,
    priority: int | None = None, project_key: str | None = None, daily_mode: str | None = None, model: str | None = None,
    worker_executor: str | None = None, worker_template: str | None = None, ) -> str:
    if priority is not None:
        payload = [text, task_ref, attachments, worker_model, priority]
    elif worker_model is not None:
        payload = [text, task_ref, attachments, worker_model]
    else:
        payload = {'text': text, 'task_ref': task_ref, 'attachments': attachments}
    if model is not None:
        payload = [*payload, model] if isinstance(payload, list) else {**payload, 'model': model}
    if project_key is not None:
        payload = {'request': sha256_text(canonical_json(payload)), 'project_key': project_key}
    if daily_mode in ('codex', 'plan', 'agent'):
        payload = {'request': sha256_text(canonical_json(payload)), 'daily_mode': daily_mode}
    if worker_executor is not None:
        payload = {'request': sha256_text(canonical_json(payload)), 'worker_executor': worker_executor}
    if worker_template is not None:
        payload = {'request': sha256_text(canonical_json(payload)), 'worker_template': worker_template}
    return sha256_text(canonical_json(payload))
def _receipt(message: S.Message, duplicate: bool) -> dict[str, Any]:
    return { 'message_id': message.id, 'session_id': message.session_id, 'client_message_id': message.client_message_id, 'turn_id': message.turn_id,
        'status': message.status, 'duplicate': duplicate, }
def _idem(db: Session, key: str) -> dict[str, Any] | None:
    row = db.get(S.Idempotency, ('message_accept', key))
    return dict(row.result) if row else None
def _existing(db: Session, session_id: str, client_id: str, digest: str, check_owner: Callable[[], None] | None=None) -> AcceptedMessage | None:
    row = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.client_message_id == client_id).with_for_update()).first()
    if row is None:
        if check_owner is not None:
            check_owner()
        return None
    saved = _idem(db, f'{session_id}:{client_id}') or {}
    if check_owner is not None:
        check_owner()
    if saved.get('request_hash') != digest:
        raise LedgerError('message_conflict', '同一 client_message_id 已用于不同内容；请保留原提交重试或新建消息。', status=409)
    return AcceptedMessage(msg_to_view(row), True)
def _validate_daily_mode(session_id: str, daily_mode: str | None) -> None:
    _ensure(daily_mode is None or (daily_mode in ('codex', 'chat', 'plan', 'agent') and session_id.startswith('daily:')), 'invalid_daily_mode', '对话模式仅适用于日常对话。')
def _model_blocks(model: str | None, model_override: str | None) -> list[dict[str, Any]]:
    return [] if not model else [{'kind': 'model', 'id': model, **({'override': True} if model_override is not None else {})}]
def _worker_blocks(db, worker_model, worker_executor, worker_template, priority):
    pref = db.get(S.Setting, ('preference', 'model.worker'))
    chosen = worker_model if worker_model is not None else pref.value.get('value') if pref else ''
    blocks = [{'kind': 'worker_model', 'id': chosen or ''}]
    if chosen and worker_model is None:
        blocks[0]['inherited'] = True
    if worker_executor:
        blocks.append({'kind': 'worker_executor', 'id': worker_executor})
    if worker_template:
        blocks.append({'kind': 'worker_template', 'slug': worker_template})
    if priority is not None:
        blocks.append({'kind': 'priority', 'value': priority})
    return blocks

def accept_message( db: Session, session_id: str, client_id: str, text: str, *, channel: str, peer_id: str | None, task_ref: str | None,
    attachments: list[dict[str, Any]] | None, model: str | None = None, model_override: str | None = None, worker_model=None, worker_executor: str | None = None, priority: int | None = None,
    project_key: str | None = None, repo_pin=None, worker_template: str | None = None, check_owner: Callable[[], None] | None = None,
    allowed_media_types: Collection[str] | None = None, daily_mode: str | None = None, ) -> AcceptedMessage:
    lock_scope(db, session_id, task_ref)
    if check_owner is not None:
        check_owner()
    _validate_daily_mode(session_id, daily_mode)
    if priority is not None:
        validate_priority(priority)
        _ensure(not session_id.startswith('daily:') and task_ref is None, 'priority_scope', '仅可为本轮新建任务指定优先级。')
    if worker_template is not None:
        _ensure(isinstance(worker_template, str) and re.fullmatch(TEMPLATE_SLUG_PATTERN, worker_template),
                'invalid_template', 'Worker 模板标识无效。')
        _ensure(not task_ref and not session_id.startswith('daily:'), 'template_scope', '仅可为本轮新建任务指定 Worker 模板。')
    if worker_executor is not None:
        _ensure(not session_id.startswith('daily:'), 'daily_only', '日常对话不可派单')
        _ensure(task_ref is None, 'executor_scope', '仅可为本轮新建任务指定执行 Agent。')
    _ensure(not session_id.startswith('daily:') or not (task_ref or worker_model), 'daily_only', '日常对话不可派单')
    clean = redact_text(text, field='message.text')
    _ensure(clean.strip() or attachments, 'empty_message', '请输入指令或添加资料。')
    clean, refs = (clean.strip(), redact_payload(attachments or [], field='message.attachments'))
    _ensure(len(refs) <= 4 and not any(set(ref) != {'handle'} or not isinstance(ref.get('handle'), str) for ref in refs), 'invalid_attachments', '附件引用格式或数量无效。')
    digest = request_hash(clean, task_ref, refs, worker_model, priority, project_key, daily_mode, model=model_override, worker_executor=worker_executor, worker_template=worker_template)
    found = _existing(db, session_id, client_id, digest, check_owner=check_owner)
    if found:
        return found
    _ensure(project_key is None or (session_id == 'user:primary' and channel == 'web' and not task_ref
                                    and valid_pin(repo_pin) and repo_pin['key'] == project_key), 'project_unavailable', '未找到可选的编程项目，请核对本机登记。')
    if task_ref:
        target = db.get(S.Task, task_ref, with_for_update=True)
        _ensure(target is not None and target.session_id == session_id, 'invalid_task_ref', '任务不存在或无权引用。', status=404)
    from pivot_ledger.attachments import bind_attachments
    bound, now, session = (bind_attachments(db, session_id, client_id, refs, allowed_media_types=allowed_media_types), utcnow(), db.get(S.Session, session_id))
    if session is None:
        db.add(S.Session(session_id=session_id, channel=channel, peer_id=peer_id, created_at=now, updated_at=now))
    else:
        session.updated_at = now
    mid = f'msg_{uuid.uuid4().hex[:16]}'
    tid, blocks = ( f"trn_{mid.removeprefix('msg_')}", ([{'kind': 'task_ref', 'task_id': task_ref}] if task_ref else [])
        + ([{'kind': 'attachments', 'items': bound}] if bound else []) + _model_blocks(model, model_override), )
    if daily_mode in ('codex', 'plan', 'agent'):
        blocks.append({'kind': 'daily_mode', 'mode': daily_mode})
    if not task_ref and (not session_id.startswith('daily:')):
        blocks.extend(_worker_blocks(db, worker_model, worker_executor, worker_template, priority))
    if project_key is not None:
        blocks.append({'kind': 'repo_pin', 'repo': dict(repo_pin)})
    message = S.Message( id=mid, task_id=task_ref, session_id=session_id, channel=channel, client_message_id=client_id, role='user', text=clean, blocks=blocks,
        status='pending', turn_id=tid, created_at=now, )
    db.add(message)
    db.flush()
    db.add(S.Idempotency(scope='message_accept', key=f'{session_id}:{client_id}', result={'request_hash': digest, **_receipt(message, False)}, created_at=now))
    db.flush()
    if check_owner is not None:
        check_owner()
    return AcceptedMessage(msg_to_view(message), False)
def _owner(db: Session, turn_id: str) -> S.Setting | None:
    return db.get(S.Setting, ('turn_owner', turn_id))
def lock_scope(db, session_id, task_id):
    db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))'), {'scope': canonical_json([session_id, task_id])})
def claim_turn(db: Session, turn_id: str, owner: str, ttl_s: int=300) -> ClaimedTurn | None:
    scope = db.execute(select(S.Message.session_id, S.Message.task_id).where(S.Message.turn_id == turn_id, S.Message.role.in_(('user', 'wake')))).first()
    lock_scope(db, *scope) if scope else None
    row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role.in_(('user', 'wake'))).with_for_update()).first()
    _ensure(row is not None, 'turn_not_found', '回合不存在。', status=404)
    if row.status in {'done', 'failed', 'aborted'}:
        return None
    now, meta = (utcnow(), _owner(db, row.turn_id or ''))
    if row.status != 'processing':
        if meta is not None and datetime.fromisoformat(str((meta.value or {})['lease_until'])) > now:
            return None
        predecessor = db.scalars(select(S.Message).where( S.Message.session_id == row.session_id,
            S.Message.role.in_(('user', 'wake')), S.Message.task_id == row.task_id, (S.Message.status == 'processing') | (S.Message.status == 'pending')
            & (tuple_(S.Message.created_at, S.Message.id) < (row.created_at, row.id)), )).first()
        if predecessor is not None:
            return None
    if row.status == 'processing' and meta is None:
        return None
    if row.status == 'processing' and meta:
        values = dict(meta.value or {})
        if values.get('owner') != owner and datetime.fromisoformat(str(values['lease_until'])) > now:
            return None
        if datetime.fromisoformat(str(values['lease_until'])) > now:
            return None
        attempt = int(values.get('attempt', 0)) + 1
    else:
        attempt = int((meta.value or {}).get('attempt', 0)) + 1 if meta else 1
    values = { 'failures': meta.value.get('failures', 0) if meta else 0, 'owner': owner, 'attempt': attempt,
        'lease_until': (now + timedelta(seconds=ttl_s)).isoformat(), }
    if meta:
        meta.value, meta.updated_at = (values, now)
    else:
        db.add(S.Setting(namespace='turn_owner', key=row.turn_id or '', value=values, updated_at=now))
    row.status = 'processing'
    db.flush()
    from pivot_ledger.inbox import take_batch
    view, batch = take_batch(db, row, msg_to_view(row))
    task = db.get(S.Task, row.task_id) if row.task_id else None
    if task:
        view = view.model_copy(update={ 'blocks': [b for b in view.blocks if b.get('kind') != 'model']
            + [{'kind': 'model', 'id': task.model_policy.get('model') or 'workbuddy/hy4std'}], })
    return ClaimedTurn(view, owner, attempt, batch, task.wake_version if task else 0)
def renew_turn_lease(db: Session, turn_id: str, owner: str, attempt: int, ttl_s: int=300) -> bool:
    row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role.in_(('user', 'wake'))).with_for_update()).first()
    if row is None or row.status != 'processing':
        return False
    meta = _owner(db, turn_id)
    if meta is None or not owner_matches(db, row, owner, attempt):
        return False
    meta.value = {**dict(meta.value or {}), 'lease_until': (utcnow() + timedelta(seconds=ttl_s)).isoformat()}
    meta.updated_at = utcnow()
    return True
def next_pending_turn(db: Session, session_id: str) -> str | None:
    row = db.scalars(select(S.Message).where( S.Message.session_id == session_id, S.Message.role.in_(('user', 'wake')), S.Message.status == 'pending',
    ).order_by(S.Message.created_at).limit(1)).first()
    return row.turn_id if row else None
@lru_cache(maxsize=128)
def _warn_skipped_leases(first_turn_hash: str, count: int, hour: int) -> None:
    logging.getLogger(__name__).warning( 'Recovery skipped %d missing or invalid leases; inspect manually '
        '(first turn SHA-256 prefix: %s)', count, first_turn_hash, )
def recoverable_turns(db: Session, session_id: str | None=None) -> list[str]:
    return [turn_id for turn_id, _, _ in recoverable_entries(db, session_id)]
def recoverable_entries(db: Session, session_id: str | None=None) -> list[tuple[str, str, str]]:
    stmt = select(S.Message).where(S.Message.role.in_(('user', 'wake')), S.Message.status.in_(('pending', 'processing')))
    if session_id is not None:
        stmt = stmt.where(S.Message.session_id == session_id)
    rows = db.scalars(stmt.order_by(S.Message.created_at, S.Message.id)).all()
    turn_ids = [row.turn_id for row in rows if row.turn_id]
    owners: dict[str, S.Setting] = {}
    if turn_ids:
        for setting in db.scalars(select(S.Setting).where(S.Setting.namespace == 'turn_owner', S.Setting.key.in_(turn_ids))):
            owners[setting.key] = setting
    now = utcnow()
    result, skipped = ([], [])
    for row in rows:
        if not row.turn_id:
            continue
        owner = owners.get(row.turn_id)
        if row.status == 'pending' and owner is None:
            result.append((row.turn_id, row.session_id, row.channel))
            continue
        meta = owner.value if owner is not None else None
        raw = meta.get('lease_until') if isinstance(meta, dict) else None
        try:
            deadline = datetime.fromisoformat(raw) if isinstance(raw, str) else None
        except ValueError:
            deadline = None
        if deadline is None or deadline.tzinfo is None:
            skipped.append(row.turn_id)
        elif deadline <= now:
            result.append((row.turn_id, row.session_id, row.channel))
    if skipped:
        _warn_skipped_leases(sha256_text(skipped[0])[:12], len(skipped), int(now.timestamp() // 3600))
    return result
def owner_matches(db: Session, message: S.Message, owner: str, attempt: int) -> bool:
    meta = _owner(db, message.turn_id or '')
    return bool( meta and meta.value.get('owner') == owner and meta.value.get('attempt') == attempt
        and datetime.fromisoformat(str(meta.value['lease_until'])) > utcnow() )
# Inlined from pivot_ledger/forward.py
from pivot_ledger.views import task_to_view
def forward(db, message, effect, out):
    from pivot_ledger.messages import lock_scope
    lock_scope(db, message.session_id, effect.key)
    task = db.get(S.Task, effect.key, with_for_update=True)
    if not task or task.session_id != message.session_id or not task.dispatch_spec or task.state == 'cancelled':
        raise ValueError('原任务不可续办')
    if any(b.get('kind') == 'attachments' for b in message.blocks):
        raise ValueError('请在原任务附上资料')
    item = accept_message(db, message.session_id, 'forward:' + message.turn_id,
        effect.value, channel=message.channel, peer_id=None, task_ref=task.id, attachments=[])
    out.messages.append(item.view.model_dump(mode='json'))
    out.task_ids.append(task.id)
    out.tasks.append(task_to_view(task).model_dump(mode='json'))
