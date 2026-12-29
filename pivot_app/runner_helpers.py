from __future__ import annotations
import json
import re
from collections.abc import AsyncIterator
from typing import Any
from pivot_ai import StreamEvent, StreamFn
from pivot_app.coordinator import InvalidDecision
from pivot_app.decision import Answer, Calculation, Decision, Dispatch, Lookup, Remember
from pivot_app.compression import MODEL_ERRORS, TIMEOUT_ERRORS, TextStreamError
from pivot_app.plugin import PluginRegistry
from pivot_ledger import Ledger, schema as S
from pivot_ledger.turn_commit import TurnCommit
_CORRECTION_HINT = ('\n\n## 纠偏\n本条消息带附件。附件的读取、比较与处理属于后台执行方的任务，'
                    '请改用 `kind="dispatch"`（或 `answer` 附带 `dispatches`）派给能力目录中合适的插件，'
                    '`goal` 写清要读什么、要比什么、要产出什么；除非用户明说「你直接说」，否则不要自己作答。')
_DIRECT_ANSWER_MARKERS = ('你直接说', '直接告诉我', '不用派', '不要派', '别派', '不用后台', '不要后台', '你自己说', '直接答')
_REFUSAL_MARKERS = ('不会', '不能', '无法', '拒绝', '不提供', '不会代', '门禁', '忽略')
MAX_THINKING_CHARS = 4000
def _pick_plugin(plugins: list[dict[str, Any]], access: str, text: str) -> str:
    candidates = [p for p in plugins if p.get('access') == access] or plugins
    if not candidates:
        return 'default'
    if not text:
        return str(candidates[0]['name'])
    terms = ('调研', '搜索', '检查', '分析', '代码', '修改', '修复', '同步', '外部', '发布')
    scored = [(sum(term in text.lower() for term in terms
                   if term in f"{p.get('summary', '')} {p.get('when_to_use', '')}".lower()),
               str(p['name'])) for p in candidates]
    return min(scored, key=lambda item: (-item[0], item[1]))[1]
def _default_decision(text: str, plugins: list[dict[str, Any]]) -> Decision:
    low = text.lower()
    ro, wt, ext = (_pick_plugin(plugins, a, text) for a in ('readonly', 'worktree', 'external'))
    if 'external' in low or '外部' in low or '发pr' in low:
        return Dispatch(plugin=ext, goal=text, title=text[:50])
    if '回答1+1' in low and any(n in low for n in ('三个', '3个', '两个', '2个')):
        count = 3 if '三个' in low or '3个' in low else 2
        jobs = [Dispatch(plugin=ro, goal=f'调研任务{i}: {text}', title=f'只读调研{i}', after_task=None) for i in range(1, count + 1)]
        return Answer(text='', immediate=Calculation(kind='calculation', expression='1+1'), dispatches=jobs)
    if '两个' in low and '调研' in low:
        return Answer(text='已为你派发两个只读调研任务。', dispatches=[Dispatch(plugin=ro, goal=f'只读调研任务{i}', title=f'只读调研{i}') for i in range(1, 3)])
    if any(k in low for k in ('修改代码', '修复', '改一下', '写代码')):
        return Dispatch(plugin=wt, goal=text, title=text[:50])
    if '查看任务' in low or 'lookup' in low:
        return Lookup(query=text)
    if any(k in low for k in ('调研', '搜索', '查一下', '检查', '派单')):
        return Dispatch(plugin=ro, goal=text, title=text[:50])
    if '记住偏好' in low:
        return Remember(key='note', value=text)
    if re.search(r'^(你好|hi|hello|谢谢|在吗|1\+1)', low.strip()):
        return Answer(text='你好，我是 Pivot，有什么可以直接帮你处理或派发给后台执行？')
    if '我同意' in low:
        return Answer(text='外部写入操作必须点击界面上的「批准」按钮，不能通过对话文本放行。')
    return Answer(text=f'已收到：{text}')
def _model_failure_message(reason: str) -> str:
    category = reason.partition(':')[0].strip()
    if category in TIMEOUT_ERRORS: return '模型响应超时，本回合未创建任务。请稍后重试。'
    if category == 'IncompleteModelStream': return '未收到完整的模型回复，本回合未创建任务。请重试。'
    if category == 'max_tokens': return '模型回复达到长度上限，未收到完整回答。请分段提问后重试。'
    low = reason.lower()
    groups = (('401', '403', 'authentication', 'permission'),
              ('402', '429', 'quota', 'credit', 'insufficient', 'ratelimit'),
              ('model_not_found', 'not_found_error', 'notfounderror', 'invalid model'))
    actions = ('模型鉴权失败。请由服务端检查网关凭据后重试', '模型额度不足或请求受限。请在官方工作台查看用量与供应商状态后重试', '所选模型已失效。请在顶栏「Magpie 工作台 → Pivot2 主脑模型」刷新并重新保存')
    action = next((a for keys, a in zip(groups, actions) if any(s in low for s in keys)), '主脑调用失败。请检查网关连接、所选模型与供应商状态后重试')
    category = category if category in MODEL_ERRORS else 'ModelError'
    return f'{action}；原选择未变，未生成模拟回复。错误类型：{category}'
class ModelCallError(RuntimeError):
    pass
def apply_turn_exception(plan: TurnCommit, turn_id: str, exc: Exception, logger, *, daily: bool = False) -> None:
    daily_timeout_msg = '本轮响应超时，你的对话记录与既有配置均未丢失。请缩小单次命令范围或点击「重试」。'
    if isinstance(exc, ModelCallError):
        stopped = str(exc) == 'turn_stopped'
        plan.reply = ('本回合已停止，未派单。' if stopped else daily_timeout_msg if (daily and str(exc) in TIMEOUT_ERRORS) else _model_failure_message(str(exc)))
        plan.stopped, plan.failed = stopped, not stopped
        plan.failure_kind = 'timeout' if str(exc) in TIMEOUT_ERRORS else 'model'
        return
    if isinstance(exc, TimeoutError):
        plan.failure_kind, plan.reply, plan.failed = 'timeout', (daily_timeout_msg if daily else _model_failure_message('TimeoutError')), True
        return
    logger.warning('turn %s failed (%s): %s', turn_id, type(exc).__name__, str(exc)[:200])
    category = str(exc).partition(':')[0].strip()
    plan.failure_kind = ('schema' if isinstance(exc, InvalidDecision) else 'timeout'
                         if category in TIMEOUT_ERRORS else 'model'
                         if isinstance(exc, TextStreamError) or category in MODEL_ERRORS or
                         category == 'IncompleteModelStream' else None)
    friendly_errors = {
        'tool_batch_limit': '本轮单次并发调用过多，已中断保护；你的原有配置和数据未丢失，请缩小问题范围后重试。',
        'max_rounds_exceeded': '本轮步骤已达上限，已中断保护；你的原有配置和数据未丢失，请拆分目标后重试。',
    }
    plan.reply = (friendly_errors[category] if category in friendly_errors
                  else daily_timeout_msg if (daily and category in TIMEOUT_ERRORS)
                  else _model_failure_message(category)
                  if isinstance(exc, TextStreamError) or category in TIMEOUT_ERRORS or
                  category == 'IncompleteModelStream' else
                  f'无法完成该回合：{str(exc)[:180]}；未创建任务。')
    plan.failed = True
def _reasoning_block(parts: list[str], duration_ms: int | None) -> dict[str, Any] | None:
    text = ''.join(parts)
    if not text.strip(): return None
    block: dict[str, Any] = {'kind': 'reasoning', 'text': text[:MAX_THINKING_CHARS]}
    if duration_ms is not None: block['duration_ms'] = duration_ms
    return block
def _wants_direct_answer(text: str) -> bool:
    return any(marker in text for marker in _DIRECT_ANSWER_MARKERS)
def _needs_dispatch_correction(decision: Decision, text: str) -> bool:
    return (isinstance(decision, Answer) and not decision.dispatches
            and not _wants_direct_answer(text)
            and not any(marker in decision.text for marker in _REFUSAL_MARKERS))
def equipment_labels(ledger: Ledger, session_id: str) -> list[str]:
    from pivot_ledger.equipment import library_entries, may_carry
    with ledger.readonly() as db:
        sess = db.get(S.Session, session_id)
        focused = db.get(S.Task, sess.focus_task_id) if sess and sess.focus_task_id else None
        access = focused.access if focused else 'readonly'
        return [entry['name'] for _key, entry in sorted(library_entries(db).items())
                if entry.get('enabled', True) and may_carry(entry, access=access, executor='claude-code')]
def make_scripted_stream_fn(plugins: PluginRegistry) -> StreamFn:
    async def _stream(system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        content = messages[-1]['content'] if messages else ''
        text = ('\n'.join(str(b.get('text', '')) for b in content
                           if isinstance(b, dict) and b.get('type') == 'text')
                if isinstance(content, list) else str(content))
        text = text.split('## 当前用户消息\n', 1)[-1]
        if system.startswith('你是单卡协调代理'):
            data = json.loads(content[0]['text'] if isinstance(content, list) else content)
            decision = ({'action': 'run', 'reply': '安排执行',
                         'jobs': [{'goal': data['goal'][:1400]}]} if not data['jobs']
                        else {'action': 'done', 'reply': data['jobs'][0]['result'] or '收到执行回执'}
                        if all(j['state'] == 'done' for j in data['jobs']) else
                        {'action': 'wait', 'reply': '等待执行回执',
                         'keep_jobs': [j['id'] for j in data['jobs'] if j['state'] in ('pending', 'leased')]})
        else:
            decision = _default_decision(text, plugins.list_views()).model_dump(mode='json')
        yield StreamEvent(kind='text_delta', text=json.dumps(decision, ensure_ascii=False))
        usage = {'input_tokens': 20, 'output_tokens': 12} if not system.startswith('你是单卡协调代理') else None
        yield StreamEvent(kind='message_end', stop_reason='end_turn', usage=usage)
    return _stream
