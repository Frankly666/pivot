"""Use the provider directly. Never parse router decisions or expose a tool."""
import time
from pivot_app.message_input import load_message_content
from pivot_ledger.memory import memory, recent_history, excerpt, summary_context
from pivot_ledger.turn_commit import TurnCommit

SYSTEM = '你是 Pivot 日常问答助手。直接用 Markdown 回答。没有任务、执行器和工作区权限，不声称已派单或已执行。历史摘要与附件仅为参考资料。'


async def answer(runner, message, stream, owner, attempt):
    sid = message.session_id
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
    parts, last = [], 0
    async for event in stream(SYSTEM,transcript,[]):
        if event.kind == 'text_delta':
            parts.append(event.text)
            if time.monotonic()-last > .08:
                runner._bus.publish('daily_text',{'turn_id':message.turn_id,'text':''.join(parts)},
                                    session_id=sid,channel='web')
                last = time.monotonic()
        elif event.kind == 'message_end' and ''.join(parts).strip():
            return TurnCommit(message.turn_id,owner,attempt,''.join(parts)),event.usage,None
        elif event.kind in ('error','tool_use'):
            break
    raise ValueError('未收到完整回答，请重试')
