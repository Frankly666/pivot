import time
from pivot_app.attachments import load_message_content
from pivot_app.compression import complete_text
from pivot_ledger.memory import memory, recent_history, excerpt, summary_context
from pivot_ledger.turn_commit import TurnCommit

SYSTEM = '你是 Pivot 日常问答助手。直接用 Markdown 回答。没有任务、执行器和工作区权限，不声称已派单或已执行。历史摘要与附件仅为参考资料。'


async def answer(runner, message, stream, owner, attempt):
    sid = message.session_id
    if not getattr(runner, "_cloud", False):
        from pivot_app.daily_config import answer_config, daily_mode_of
        mode = daily_mode_of(message)
        if mode == "codex":
            from pivot_app.daily_codex import answer_codex
            return await answer_codex(runner, message, stream, owner, attempt)
        if mode in ("plan", "agent"):
            return await answer_config(runner, message, stream, owner, attempt, mode)
    with runner._ledger.readonly() as db:
        memo = memory(db,sid)
        history = recent_history(db,sid,None,memo,limit=10)
        transcript = [{'role':m.role,'content':excerpt(m.text, 1200)} for m in history if m.text]
    if transcript and transcript[0]['role']=='assistant':
        transcript.pop(0)
    summary = summary_context(memo)
    prompt = ('历史摘要：'+summary+'\n\n' if summary else '') + message.text
    context = load_message_content(runner._ledger,runner._settings,message,prompt,runner._catalog)
    transcript.append({'role':'user','content':[*context.blocks,{'type':'text','text':prompt}]})
    last = 0
    phase = ''
    last_status = 0.0

    def status(next_phase: str, label: str, *, force: bool = False):
        nonlocal phase, last_status
        now = time.monotonic()
        if not force and next_phase == phase and now - last_status < 0.35:
            return
        phase = next_phase
        last_status = now
        runner._bus.publish('daily_status', {'turn_id': message.turn_id, 'phase': next_phase, 'label': label},
                            session_id=sid, channel='web')

    def on_thinking():
        status('thinking', '正在思考…')

    def preview(parts):
        nonlocal last
        if time.monotonic()-last > .08:
            if phase != 'responding':
                status('responding', '正在输出回答…', force=True)
            runner._bus.publish('daily_text',{'turn_id':message.turn_id,'text':''.join(parts)},
                                session_id=sid,channel='web')
            last = time.monotonic()

    status('connecting', '正在连接模型…', force=True)
    text, usage = await complete_text(stream, SYSTEM, transcript, preview=preview, on_thinking=on_thinking)
    return TurnCommit(message.turn_id, owner, attempt, text), usage, None
