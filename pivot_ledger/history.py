"""Session-scoped, per-subject history reads for Super Agent."""
from itertools import zip_longest
import re

from sqlalchemy import or_, select

from pivot_ledger import schema as S


def _subjects(query, queries):
    terms = queries or re.split(r'[,，、;；\n]|\s+(?:and|&)\s+|以及|和|与', query or '')
    return list(dict.fromkeys(t.strip()[:160] for t in terms if t.strip()))[:12]


def _describe(db, t):
    active = db.scalars(select(S.Job).where(S.Job.task_id == t.id,
        S.Job.state.in_(('pending', 'leased', 'blocked'))).limit(8))
    return dict(id=t.id, goal=t.goal, state=t.state, phase=t.phase, blocker=t.blocker,
        progress_summary=t.progress_summary, latest_result=(t.latest_result or '')[:320],
        plan=t.working_state.get('plan', [])[:6], workers=[(j.id, j.worker_id, j.state) for j in active],
        artifacts=[{k:a.get(k) for k in ('title','sha256','size')} for a in t.artifacts[-3:]])


def history(db, session_id, task_id, query, queries, limit):
    stmt = select(S.Task)
    if session_id is not None:
        stmt = stmt.where(S.Task.session_id == session_id)
    if task_id:
        task = db.scalar(stmt.where(S.Task.id == task_id))
        return ([_describe(db, task)] if task else []), []
    stmt = stmt.order_by(S.Task.updated_at.desc(), S.Task.id)
    groups, missing = [], []
    terms = _subjects(query, queries)
    if not queries and query and len(terms) > 1:
        # Preserve intact proper names that happen to contain a conjunction.
        exact = stmt.where(S.Task.goal.icontains(query.strip(), autoescape=True)).limit(limit)
        intact = list(db.scalars(exact))
        if intact:
            return [_describe(db, t) for t in intact], []
    for term in terms or ['']:
        match = stmt
        if term:
            match = stmt.where(or_(S.Task.id == term, *(col.icontains(term, autoescape=True)
                for col in (S.Task.goal, S.Task.latest_result, S.Task.blocker, S.Task.plugin))))
        rows = list(db.scalars(match.limit(limit)))
        if not rows and term and not term.startswith('tsk_'):
            # Match explicit name fragments and titles even when a lookup includes extra qualifiers.
            tokens = re.findall(r'[\w-]{2,}', term)
            candidates = list(db.scalars(stmt.where(or_(*(
                S.Task.goal.icontains(t, autoescape=True) for t in tokens[:8])
            )).limit(limit))) if tokens else []
            if not candidates:
                from sqlalchemy import func, literal
                candidates = list(db.scalars(stmt.where(func.length(S.Task.goal)>=2,
                    func.strpos(func.lower(literal(term)),func.lower(S.Task.goal))>0).limit(limit)))
            rows = candidates
        if not rows and term:
            missing.append(term)
        groups.append(rows)
    # One hit per subject before additional matches, including similarly named cards.
    cards = {}
    for group in zip_longest(*groups):
        for task in group:
            if task and len(cards) < limit:
                cards[task.id] = task
    return [_describe(db, task) for task in cards.values()], missing


def conversation_matches(db, message, cards):
    """Recover explicitly named, prior non-card answers in the same session.

    Match a full leading subject delimited in the original message. The latest
    statement wins, including a later correction or withdrawal.
    """
    from sqlalchemy.orm import aliased
    from pivot_ledger.memory import excerpt
    user, reply = aliased(S.Message), aliased(S.Message)
    stmt = (select(user,reply).join(reply,reply.turn_id==user.turn_id)
            .where(user.session_id==message.session_id,reply.session_id==message.session_id,
                   user.role=='user',reply.role=='assistant',user.status=='done',reply.status=='done',
                   user.task_id.is_(None),reply.task_id.is_(None),user.created_at<message.created_at)
            .order_by(user.created_at.desc(),user.id.desc()).limit(48))
    found = {}
    for question, answer in db.execute(stmt):
        if any(block.get('kind')=='task_ref' for block in answer.blocks):
            continue
        subject = re.split(r'[，。；：,;:\n]', question.text, maxsplit=1)[0].strip()
        if not 4 <= len(subject) <= 40 or subject not in message.text or subject in cards:
            continue
        if subject not in found:
            found[subject] = f'{subject}（此前对话 {question.id}）：{excerpt(answer.text, 240)}'
        if len(found) >= 3:
            break
    return list(found.values())
