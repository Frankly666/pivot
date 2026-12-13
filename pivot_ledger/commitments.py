"""Model updates are patches. Omission and empty arrays cannot discharge a promise."""


def merge(previous, updates):
    by_id = {row['id']: row for row in previous}
    seen = set()
    for row in updates or ():
        key = row.get('id')
        if (not isinstance(key, str) or not key.strip() or key in seen
                or not isinstance(row.get('text'), str) or not row['text'].strip()
                or type(row.get('done')) is not bool):
            raise ValueError('承诺需要唯一编号、内容和明确完成状态')
        seen.add(key)
        old = by_id.get(key)
        if old and old['text'] != row['text']:
            raise ValueError('变更承诺请先由用户确认取消原项')
        by_id[key] = dict(id=key, text=row['text'], done=row['done'])
    return list(by_id.values())


def pending(task):
    return [r for r in task.working_state.get('commitments', []) if r.get('done') is not True]


def cancel_confirmed(task, gate, note):
    """Retire only the exact ids confirmed by the owner. Gate payload keeps the audit."""
    requested = gate.payload.get('outstanding', [])
    if requested and note == '取消未完成承诺':
        if requested != pending(task) or gate.payload.get('revision', 1) != task.dispatch_spec.get('requirements', {}).get('revision', 1):
            raise ValueError('交付要求已变化，请重新确认')
        from pivot_ledger.requirements import retire
        req = dict(task.dispatch_spec.get('requirements') or {})
        if req:
            retire(req, requested)
            task.dispatch_spec = {**task.dispatch_spec, 'requirements':req}
        keep = [c for c in task.working_state['commitments'] if c not in requested]
        task.working_state = {**task.working_state, 'commitments':keep}
