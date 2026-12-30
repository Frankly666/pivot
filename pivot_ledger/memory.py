from datetime import datetime, timedelta
from sqlalchemy import or_, select, tuple_
from pivot_ledger import schema as S
from pivot_ledger.types import canonical_json, sha256_text, utcnow
from pivot_ledger.redact import redact_text
def key(sid, tid):
    return sha256_text(canonical_json([sid, tid]))
def mark(db, message, reply, followers=()):
    pair = ('memory', key(message.session_id, message.task_id))
    row = db.get(S.Setting, pair, with_for_update=True)
    if row is None: db.add(row := S.Setting(namespace=pair[0], key=pair[1], value={'sid': message.session_id, 'tid': message.task_id}))
    row.value = {**row.value, 'rounds': row.value.get('rounds', 0) + 1, 'chars': row.value.get('chars', 0) + len(reply) + len(message.text) + sum(len(item.text) for item in followers)}
    row.updated_at = utcnow()
def memory(db, sid, tid=None):
    return getattr(db.get(S.Setting, ('memory', key(sid, tid))), 'value', {})
def leaders(stmt, data):
    stmt = stmt.where(or_(S.Message.consumed_by_turn_id.is_(None), S.Message.consumed_by_turn_id == S.Message.turn_id))
    return stmt.where(tuple_(S.Message.created_at, S.Message.id) > (datetime.fromisoformat(data['cursor'][0]), data['cursor'][1])) if data.get('cursor') and data.get('order') == 'turn' else stmt
def groups(db, rows):
    if not rows: return []
    turns, message = {row.turn_id: [] for row in rows}, S.Message
    stmt = select(message).where(message.session_id == rows[0].session_id, message.task_id == rows[0].task_id)
    stmt = stmt.where(message.status.in_(('done', 'failed', 'aborted')), message.role != 'wake', or_(message.turn_id.in_(turns), message.consumed_by_turn_id.in_(turns)))
    for row in db.scalars(stmt.order_by(message.role == 'assistant', message.created_at, message.id)): turns[row.consumed_by_turn_id or row.turn_id].append(row)
    return list(turns.values())
def completed(db, data, *, recent=False):
    stmt = leaders(select(S.Message).where(S.Message.session_id == data['sid'], S.Message.task_id == data['tid'], S.Message.role.in_(('user', 'wake')), S.Message.status == 'done'), data)
    return list(db.scalars(stmt.order_by(*(S.Message.created_at.desc(), S.Message.id.desc()) if recent else (S.Message.created_at, S.Message.id)).limit(12)))
def recent_history(db, sid, tid, memo, limit=6):
    return [message for group in groups(db, completed(db, {**memo, 'sid': sid, 'tid': tid}, recent=True)[::-1]) for message in group][-limit:]
def excerpt(text, limit):
    return text if len(text) <= limit else text[:limit // 2] + '…' + text[-(limit - limit // 2 - 1):]
def constraints(text):
    import re
    spans = []
    for hit in re.finditer(r'禁止|不能|不得|务必|必须|改为|取消|仅保留|只保留|代号|不再|不要|instead|must|exclude|cancel', text, re.I):
        start, end = max(0, hit.start() - 48), hit.end() + 72
        if spans and spans[-1][1] >= start: start = spans.pop()[0]
        spans.append((start, end))
    if not spans: return ''
    return excerpt(' … '.join([text[:48], *(text[a:b] for a, b in spans), text[-48:]]), 480) if len(text) > 300 else text
def summary_context(memo):
    quotes, pinned = memo.get('user_excerpts', []), memo.get('constraints', [])
    bits = ['按时间先后记录的用户原文（后续变更优先）' + canonical_json(pinned) if pinned else '', memo.get('rolling_summary', ''),
            '历史用户原文节选（以后续修订为准）' + canonical_json(quotes) if quotes else '']
    return ' '.join(filter(None, bits))
def pick(ledger):
    with ledger._tx() as db:
        if not ledger.accepts_new_work: return None
        eligible = (S.Setting.value['rounds'].as_integer() > 8) | (S.Setting.value['chars'].as_integer() >= 5600)
        row = db.scalar(select(S.Setting).where(S.Setting.namespace == 'memory', eligible, S.Setting.updated_at <= utcnow()).order_by(S.Setting.updated_at).limit(1).with_for_update(skip_locked=True))
        if not row: return None
        data, rows, row.updated_at = row.value, completed(db, row.value), utcnow() + timedelta(seconds=90)
        batch, pairs, size, last = (rows[:-2] if len(rows) > 2 else rows[:-1]), [], 0, None
        for leader, group in zip(batch, groups(db, batch)):
            count = sum(len(message.text) for message in group)
            if not group or len(pairs) + len(group) > 20 or pairs and size + count > 6000: break
            size, last = size + count, leader
            pairs.extend((message.role, message.text) for message in group)
        if not pairs: return None
        quotes = [*data.get('user_excerpts', []), *(excerpt(text, 360) for role, text in pairs if role == 'user' and len(text) > 300)]
        pinned = [*data.get('constraints', []), *([message.id, note] for group in groups(db, batch) for message in group if message.role == 'user' and (note := constraints(message.text)) and message.created_at <= last.created_at)]
        return {**data, 'constraints': pinned[-5:], 'user_excerpts': quotes[-3:]}, [last.created_at.isoformat(), last.id], pairs
def save(ledger, data, cursor, text):
    summary = redact_text(excerpt(text.strip(), 900))
    if not summary: return False
    with ledger._tx() as db:
        row = db.get(S.Setting, ('memory', key(data['sid'], data['tid'])), with_for_update=True)
        if not row or row.value.get('cursor') != data.get('cursor'): return False
        updated = {**row.value, 'cursor': cursor, 'order': 'turn', 'rolling_summary': summary,
                   'constraints': data.get('constraints', []), 'user_excerpts': data.get('user_excerpts', [])}
        tail = completed(db, updated)
        row.value = {**updated, 'rounds': len(tail), 'chars': sum(len(message.text) for group in groups(db, tail) for message in group)}
        row.updated_at = utcnow()
        return True
