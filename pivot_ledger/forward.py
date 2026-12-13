"""Transactional handoff into the existing scoped inbox."""

from pivot_ledger import schema as S
from pivot_ledger.messages import accept_message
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
