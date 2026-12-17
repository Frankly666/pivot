"""The cursor always names a completed turn leader, never an assistant write."""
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
    if not row:
        row = S.Setting(namespace=pair[0], key=pair[1], value={'sid':message.session_id,'tid':message.task_id})
        db.add(row)
    old = row.value
    size = len(reply) + len(message.text) + sum(len(m.text) for m in followers)
    row.value = {**old, 'rounds':old.get('rounds',0)+1, 'chars':old.get('chars',0)+size}
    row.updated_at = utcnow()


def memory(db, sid, tid=None):
    row = db.get(S.Setting, ('memory',key(sid,tid)))
    return row.value if row else {}


def leaders(stmt, data):
    m = S.Message
    stmt = stmt.where(or_(m.consumed_by_turn_id.is_(None), m.consumed_by_turn_id == m.turn_id))
    # v1 used wall-clock ordering and could split queued turns. Replay from source.
    if data.get('cursor') and data.get('order') == 'turn':
        stamp, mid = data['cursor']
        stmt = stmt.where(tuple_(m.created_at,m.id) > (datetime.fromisoformat(stamp),mid))
    return stmt


def groups(db, rows):
    if not rows:
        return []
    turns = {r.turn_id: [] for r in rows}
    m = S.Message
    stmt = select(m).where(m.session_id == rows[0].session_id, m.task_id == rows[0].task_id,
        m.status.in_(('done','failed','aborted')), m.role != 'wake',
        or_(m.turn_id.in_(turns), m.consumed_by_turn_id.in_(turns)))
    for row in db.scalars(stmt.order_by(m.role == 'assistant',m.created_at,m.id)):
        turns[row.consumed_by_turn_id or row.turn_id].append(row)
    return list(turns.values())


def completed(db, data, *, recent=False):
    m = S.Message
    stmt = leaders(select(m).where(m.session_id == data['sid'], m.task_id == data['tid'],
                   m.role.in_(('user','wake')), m.status == 'done'), data)
    order = (m.created_at.desc(),m.id.desc()) if recent else (m.created_at,m.id)
    return list(db.scalars(stmt.order_by(*order).limit(12)))


def recent_history(db, sid, tid, memo, limit=6):
    data = {**memo,'sid':sid,'tid':tid}
    rows = completed(db,data,recent=True)
    return [m for group in groups(db,rows[::-1]) for m in group][-limit:]


def excerpt(text, limit):
    if len(text) <= limit:
        return text
    head = limit // 2
    return text[:head] + '…' + text[-(limit-head-1):]


def constraints(text):
    """Retain bounded verbatim spans, independent of lossy generated summaries."""
    import re
    spans = []
    for hit in re.finditer(r'禁止|不能|不得|务必|必须|改为|取消|仅保留|只保留|代号|不再|不要|instead|must|exclude|cancel', text, re.I):
        start, end = max(0, hit.start()-48), hit.end()+72
        if spans and spans[-1][1] >= start:
            start = spans.pop()[0]
        spans.append((start, end))
    if not spans:
        return ''
    return excerpt(' … '.join([text[:48], *(text[a:b] for a,b in spans), text[-48:]])
                   if len(text)>300 else text, 480)


def summary_context(memo):
    # Keep a bounded verbatim channel independent of generative summaries.
    quotes = memo.get('user_excerpts', [])
    pinned = memo.get('constraints', [])
    return ' '.join(filter(None, ['按时间先后记录的用户原文（后续变更优先）' + canonical_json(pinned) if pinned else '',
        memo.get('rolling_summary', ''),
        '历史用户原文节选（以后续修订为准）' + canonical_json(quotes) if quotes else '']))


def pick(ledger):
    with ledger._tx() as db:
        if not ledger.accepts_new_work:
            return None
        eligible = (S.Setting.value['rounds'].as_integer()>8) | (S.Setting.value['chars'].as_integer()>=5600)
        q = select(S.Setting).where(S.Setting.namespace=='memory',eligible,
            S.Setting.updated_at<=utcnow()).order_by(S.Setting.updated_at).limit(1).with_for_update(skip_locked=True)
        row = db.scalar(q)
        if not row:
            return None
        data = row.value
        row.updated_at = utcnow()+timedelta(seconds=90)
        rows = completed(db,data)
        batch = rows[:-2] if len(rows)>2 else rows[:-1]
        pairs, size = [], 0
        for leader, group in zip(batch, groups(db,batch)):
            if not group or len(pairs)+len(group)>20:
                break
            count = sum(len(m.text) for m in group)
            if pairs and size + count > 6000:
                break
            size += count
            pairs.extend((m.role, m.text) for m in group)
            last = leader
        if pairs:
            quotes = [*data.get('user_excerpts', []),
                      *(excerpt(t, 360) for role, t in pairs if role == 'user' and len(t) > 300)]
            pinned = [*data.get('constraints', []), *(
                [m.id, note] for group in groups(db,batch) for m in group
                if m.role == 'user' and (note := constraints(m.text)) and m.created_at <= last.created_at)]
            return {**data, 'constraints':pinned[-5:], 'user_excerpts': quotes[-3:]}, [last.created_at.isoformat(), last.id], pairs


def save(ledger,data,cursor,text):
    summary = redact_text(excerpt(text.strip(), 900))
    if not summary:
        return False
    with ledger._tx() as db:
        row = db.get(S.Setting,('memory',key(data['sid'],data['tid'])),with_for_update=True)
        if not row or row.value.get('cursor')!=data.get('cursor'):
            return False
        updated = {**row.value,'cursor':cursor,'order':'turn','rolling_summary':summary,
                   'constraints':data.get('constraints', []), 'user_excerpts':data.get('user_excerpts', [])}
        tail = completed(db,updated)
        row.value = {**updated,'rounds':len(tail),
                     'chars':sum(len(m.text) for g in groups(db,tail) for m in g)}
        row.updated_at = utcnow()
        return True
