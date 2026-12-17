import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { MessageDto, WorkItemDto } from '../src/contracts/api'
import { mergeChatMessages } from '../src/features/mission/chatLifecycle'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'
import { orcaTaskMessages } from '../src/features/mission/orcaTask'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'

const user: MessageDto = {
  id: 'row', role: 'user', text: '新要求', status: 'pending', turn_id: 'turn', client_message_id: 'client',
  channel: 'web', session_id: 'primary', task_id: 'task', created_at: '2026-12-13T08:00:00Z',
  blocks: [{ kind: 'task_ref', task_id: 'task' }],
}
const retry = (failures: number, status: MessageDto['status'] = 'pending'): MessageDto => ({
  ...user, status, blocks: [...user.blocks, { kind: 'card_retry', failures }],
})
const message = (row: MessageDto) => ({ type: 'sse', kind: 'message', payload: { message: row } } as const)
const turn = (phase: string, status?: string) => ({ type: 'sse', kind: 'turn', payload: { phase, turn_id: 'turn', status } } as const)
const initial = reduceConsoleState(INITIAL_STATE, message(user))
const snapshot = (row: MessageDto) => ({ type: 'snapshot', snapshot: { ...INITIAL_STATE, messages: [row],
  active_turn: { turn_id: 'turn', status: 'pending' } } } as const)
function render(messages: readonly MessageDto[], taskId = 'task') {
  return orcaTaskMessages({ item: { id: taskId } as WorkItemDto, events: [], messages })
    .map(row => renderToStaticMarkup(<OrcaMessageRow message={row} />)).join('')
}

describe('same-card retry, only until final delivery', () => {
  it('distinguishes an actual retry from a queued follow-up and keeps it scoped', () => {
    expect(render(initial.messages)).toContain('已排队')
    const running = reduceConsoleState(initial, turn('start'))
    expect(render(running.messages)).not.toContain('重试')
    const deferred = reduceConsoleState(reduceConsoleState(running, message(retry(1))), turn('end','pending'))
    expect(deferred.activeTurnId).toBeNull()
    expect(deferred.messages).toHaveLength(1)
    expect(render(deferred.messages)).toContain('已安排第 1 次重试')
    expect(render(deferred.messages,'other')).toBe('')
    const resumed = reduceConsoleState(deferred,turn('start'))
    expect(render(resumed.messages)).toContain('正在第 1 次重试')
    expect(render(reduceConsoleState(resumed, message(retry(1))).messages)).toContain('正在第 1 次重试')
    const delayed = reduceConsoleState(reduceConsoleState(resumed, message(retry(2))), turn('end','pending'))
    expect(render(delayed.messages)).toContain('已安排第 2 次重试')
    expect(mergeChatMessages(resumed.messages, delayed.messages)).toEqual(delayed.messages)
    expect(mergeChatMessages(delayed.messages, resumed.messages)).toEqual(delayed.messages)
    expect(render(reduceConsoleState(INITIAL_STATE,snapshot(retry(2))).messages)).toContain('已安排第 2 次重试')
  })

  it.each(['aborted','failed','done'] as const)('does not revive a %s turn from delayed rows or turn starts', status => {
    const pending = reduceConsoleState(initial, message(retry(1)))
    const ended = reduceConsoleState(pending, turn('end',status))
    const late = reduceConsoleState(reduceConsoleState(ended, message(retry(2))), turn('start'))
    const reloaded = reduceConsoleState(late, snapshot(retry(1)))
    const replay = reduceConsoleState(reloaded, turn('start'))
    for (const state of [ended, late, reloaded, replay]) {
      expect(state.activeTurnId).toBeNull()
      expect(state.messages[0]?.status).toBe(status)
      expect(render(mergeChatMessages(state.messages, [retry(2,'processing')]))).not.toContain('重试')
    }
  })

  it('renders the durable failure reply only once if a matching audit event is present', () => {
    const answer: MessageDto = { ...user, id:'a', role:'assistant', status:'done', text:'新要求未生效。' }
    const rows = orcaTaskMessages({ item: { id:'task' } as WorkItemDto, messages:[{ ...user, status:'failed' }, answer],
      events:[{ id:'err', kind:'coordination_failed', actor:'router', occurred_at:user.created_at, summary:answer.text }] })
    expect(rows.filter(row => row.text === answer.text)).toHaveLength(1)
  })
})
