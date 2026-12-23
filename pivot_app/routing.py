"""Resolve same-card messages separately from creation and source handoff."""

from pivot_app.decision import Answer, Dispatch
from pivot_ledger import schema as S
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_ledger.requirements import manifest, values

RULES = """
任务卡以真实 ID 定位。仅查询一张卡须 lookup 带 task_id，不要只写在回答中。
跨卡查询用 lookup 工具，queries 按简称逐项检索，逐卡列出结果和报告依据，单列缺项。
混合查询对话与任务时用工具查询卡片再用 answer 分别作答，不能只返回一张卡的 lookup。查询历史对话还要看用户原文和后续改口。单说序号、指代不明用 clarify，不凭展示顺序猜。
总控收到目标完整的独立派单，未要求续办、改口或补充时，新建任务，不填 continue_task。即使旧卡目标相同或仍在 waiting，也不能仅凭相似或状态转交。
仅当用户要修改、继续原任务，或未要求新建而基于已有任务结论继续追问深挖时，才用 dispatch.continue_task 指向唯一对应的原 ID（含 done 任务），保持原插件；摘要截断或多卡同题难以区分时先 lookup 或 clarify，避免另开孤立新卡。
若同条消息已合批，尚无卡则只建一次，目标包含最新约束。无关请求独立处理。
暂停或取消整卡只用 lookup 指定 task_id 和 operation=pause 或 cancel，由界面确认，不得派单。
以用户最后明确的范围为准；后来取消、缩小范围、只分析或条件未满足时，不要照原方案派单。
仍需分开派发两个前后依赖的任务时，用 answer.dispatches 表达，第二项用 after_task="@1"。某一步要一份报告不等于全局合并。
下游以验收后的前序报告取证，不预填结果；如果用户指定只用前序报告，不要加旧卡或额外来源。没有要求汇总不用另派汇总卡。
未要求分卡而只要一份总报告时，优先在同一张卡拆作业。分卡且明确要求合并交付时，末项依赖全部分项。逐项保留原始目标、数字和交付形式。
派单保留原始数据。每个后续派单声明 after_task，独立填 null；依赖一份填前项序号如 @1，
依赖多份填 after_tasks 数组如 ["@1","@2"]。已有来源填真实任务ID或 references 数组 [[任务ID,sha256]]。
"""


def check_plan(decision, text):
    """Reject incomplete splits before writing any of their effects."""
    rows = decision.dispatches if isinstance(decision, Answer) else []
    if len(rows) < 2:
        return None
    # Only reject exact duplicates inside one plan. Distinct roles, inputs,
    # dependencies and requests may intentionally share a goal.
    seen = set()
    for row in rows:
        key = (row.plugin, row.title.strip(), row.goal.strip(), row.continue_task,
               row.after_task, tuple(row.after_tasks), tuple(row.references), row.priority)
        if key in seen:
            return '同一计划出现完全重复的派单。请移除重复项并校正依赖。若确需两份，请明确各自的用途。'
        seen.add(key)
    req = manifest(text, '')
    combined = '\n'.join(d.title + ' ' + d.goal for d in rows)
    if req['documents'] and values(text) - values('\n'.join(d.goal for d in rows)):
        return '派单漏掉原始数据，请核对每项原文再输出完整计划。'
    if req['subjects'] and any(s not in combined for s in req['subjects']):
        return '应逐项明确原请求中的交付范围，不能遗漏。'
    final = rows[-1]
    sources = {s for s in (final.after_task, *final.after_tasks) if s}
    if req['merged'] and req['documents'] and sources != {f'@{n}' for n in range(1, len(rows))}:
        return '汇总缺少对全部分项的依赖。请保留用户要求分别派发的任务，为汇总项补齐来源。'
    return None


def same_card(turn, owner, attempt, decision, ledger, message, target):
    """Return a scoped plan, or None for normal dispatch / explicit legacy work."""
    rows = decision.dispatches if isinstance(decision, Answer) else [decision] if isinstance(decision, Dispatch) else []
    follow = [d for d in rows if d.continue_task]
    if not follow or not ledger or not message:
        return None
    d = follow[0]
    tid = d.continue_task
    if len(rows) != 1 or (target and target != tid) or d.after_task or d.after_tasks or d.references:
        raise ValueError('续办必须单独指定同一张卡，不能混合新派单或增加来源')
    with ledger.readonly() as db:
        row = db.get(S.Task, tid)
        if not row or row.session_id != message.session_id:
            raise ValueError('无权引用该任务')
        if target and not row.dispatch_spec:
            return None
        plan = TurnCommit(turn, owner, attempt, '', tool_calls=[dict(kind='dispatch', continue_task=tid)])
        if row.state == 'cancelled':
            plan.reply = f'任务 {tid} 已取消，未恢复或重新派发。'
        elif not row.dispatch_spec:
            plan.reply = f'已定位旧任务 {tid}，请在原卡查看状态或明确续作。未重新派发。'
        elif row.plugin != d.plugin:
            plan.reply = f'任务 {tid} 的工作流不同，未更换权限或执行，请在原卡确认。'
        else:
            plan.effects = [TurnEffect('forward', key=tid, value=message.text)]
            plan.reply = f'已把最新要求转交给原任务 {tid}，等待本卡处理。'
        return plan


def lookup_reply(ledger, decision, message, target):
    session = message.session_id
    from pivot_tools.lookup import lookup_payload
    tid = decision.task_id or target
    if target and tid != target:
        raise ValueError("本次查询与引用的任务不一致")
    if decision.operation:
        verb = '暂停' if decision.operation == 'pause' else '取消'
        with ledger.readonly() as db:
            row = db.get(S.Task, tid) if tid else None
            if not row or row.session_id != session:
                return f'未定位到可用任务，未执行{verb}。请指定原任务。'
        return f'已定位 {tid}。未执行{verb}，请在任务卡查看可用操作并确认。'
    payload = lookup_payload(ledger, task_id=tid, query=decision.query,
                             queries=decision.queries, session_id=session)
    from pivot_ledger.presentation import fields_only, status_fields
    row = payload["details"].get("task")
    if row and fields_only(message.text, row["id"]):
        return status_fields(row["state"], row["phase"])
    content = str(payload["content"])
    if target or payload['is_error'] or not getattr(message, 'created_at', None):
        return content
    from pivot_ledger.history import conversation_matches
    with ledger.readonly() as db:
        prior = conversation_matches(db, message, content)
    return '\n'.join([content, *prior])[:4000]


def original_task(ledger, message, target, dispatches):
    if not target or not ledger:
        return None
    with ledger.readonly() as db:
        row = db.get(S.Task, target)
        if not row or row.session_id != message.session_id:
            raise ValueError("task reference is not accessible")
        for dispatch in dispatches:
            if dispatch.continue_task and (
                row.state not in {"done", "waiting", "failed"} or row.plugin != dispatch.plugin
            ):
                raise ValueError("目标任务当前不可按该插件续作；请查看原任务状态与门禁。")
        return {"coordinated": bool(row.dispatch_spec), "access": row.access, "plugin": row.plugin}
