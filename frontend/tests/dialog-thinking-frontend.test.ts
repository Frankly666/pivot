/** P0 dialog-orca · real kernel thinking → Orca reasoning rows (self-test only). */
import { describe, expect, it } from 'vitest'
import type { MessageDto, TaskEventDto, WorkItemDto } from '../src/contracts/api'
import type { ConsoleState } from '../src/lib/store'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import {
  orcaEventThinking, orcaGlobalMessages, orcaReasoningHeadlineDuration,
  orcaTaskMessages, orcaTaskThinking, orcaThinking,
} from '../src/features/mission/orcaChatAdapter'

const msg = (id: string, over: Partial<MessageDto> = {}): MessageDto => ({
  id, session_id: 'user:primary', channel: 'web', client_message_id: id, role: 'user',
  text: id, blocks: [], status: 'done', turn_id: null, created_at: '2026-12-12T00:00:00Z', ...over,
})
const event = (id: string, over: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id, kind: 'progress', summary: '', actor: 'wrk_1', occurred_at: '2026-12-12T00:00:00Z', ...over,
})
const item: WorkItemDto = {
  id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly',
  repo: null, priority: 2, goal: '任务', latest_result: null, blocker: null, next_action: null,
  artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null,
  created_at: '2026-12-12T00:00:00Z', updated_at: '2026-12-12T00:00:00Z',
}
const state = (messages: readonly MessageDto[]): ConsoleState => ({ ...INITIAL_STATE, messages })
/** Kernel's real task-bound turn: `task_ref` goes on the USER message's blocks,
 * and `commit_turn` copies that same ref onto the assistant (`turn_commit.py:139`). */
const taskTurn = (turnId: string, text: string, reasoning: Record<string, unknown> | null = BLOCK): MessageDto[] => [
  msg(`u_${turnId}`, { turn_id: turnId, blocks: [{ kind: 'task_ref', task_id: 'tsk_1' }] }),
  msg(`a_${turnId}`, { role: 'assistant', text, turn_id: turnId,
    blocks: [...(reasoning ? [reasoning] : []), { kind: 'task_ref', task_id: 'tsk_1' }] }),
]
const THINK = '先读 notes.txt，再作答。'
const BLOCK = { kind: 'reasoning', text: THINK, duration_ms: 2905 }

describe('kernel reasoning block is the only accepted thinking shape', () => {
  it('reads text + provider duration_ms; null/absent duration never invents a clock', () => {
    expect(orcaThinking(BLOCK)).toEqual({ text: THINK, durationMs: 2905 })
    expect(orcaThinking({ kind: 'reasoning', text: THINK, duration_ms: null })).toEqual({ text: THINK, durationMs: null })
    expect(orcaThinking({ kind: 'reasoning', text: THINK })).toEqual({ text: THINK, durationMs: null })
    expect(orcaThinking({ kind: 'reasoning', text: '  ', duration_ms: 2905 })).toBeNull()
    expect(orcaThinking({ kind: 'text', text: THINK, duration_ms: 2905 })).toBeNull()
    expect(orcaThinking({ kind: 'task_ref', task_id: 'tsk_1' })).toBeNull()
    expect(orcaEventThinking(event('e1', { kind: 'progress', thinking: THINK, thinking_duration_ms: 3989 })))
      .toEqual({ text: THINK, durationMs: 3989 })
    expect(orcaEventThinking(event('e2', { kind: 'progress', thinking: THINK, thinking_duration_ms: null })))
      .toEqual({ text: THINK, durationMs: null })
    expect(orcaEventThinking(event('e3', { kind: 'completed', thinking: THINK }))).toBeNull()
    expect(orcaEventThinking(event('e4', { thinking: null }))).toBeNull()
  })
  it('Orca headline duration comes from the provider span, not Date.now()', () => {
    expect(orcaReasoningHeadlineDuration(2905)).toBe('2s')
    expect(orcaReasoningHeadlineDuration(65000)).toBe('1m 5s')
    expect(orcaReasoningHeadlineDuration(null)).toBeNull()
  })
})

describe('layer 1: global main-brain turn', () => {
  it('no reasoning block and no SSE frame means no reasoning row', () => {
    const rows = orcaGlobalMessages(state([
      msg('m_u', { turn_id: 'trn_1' }),
      msg('m_a', { role: 'assistant', text: '普通正文', turn_id: 'trn_1', blocks: [{ kind: 'task_ref', task_id: 'tsk_1' }] }),
    ]))
    expect(rows.map((r) => r.role).sort()).toEqual(['assistant', 'user'])
    expect(rows.find((r) => r.role === 'assistant')!.text).toBe('普通正文')
  })
  it('snapshot assistant blocks[0].kind=reasoning yields one brain row with the provider duration', () => {
    const rows = orcaGlobalMessages(state([
      msg('m_u', { turn_id: 'trn_1' }),
      msg('m_a', { role: 'assistant', text: '真实回答', turn_id: 'trn_1', blocks: [BLOCK] }),
    ]))
    expect(rows.map((r) => r.role).sort()).toEqual(['assistant', 'reasoning', 'user'])
    const reasoning = rows.find((r) => r.role === 'reasoning')!
    expect(reasoning).toMatchObject({ id: 'reasoning_trn_1', text: THINK, turnId: 'trn_1', state: 'completed' })
    expect(reasoning.completedAt! - reasoning.timestamp).toBe(2905)
    expect(rows.find((r) => r.role === 'assistant')!.text).toBe('真实回答')
  })
  it('SSE role=reasoning + the assistant block are deduped by turn_id (one row)', () => {
    const rows = orcaGlobalMessages(state([
      msg('m_u', { turn_id: 'trn_1' }),
      msg('m_a', { role: 'assistant', text: '真实回答', turn_id: 'trn_1', blocks: [BLOCK] }),
      msg('reasoning_trn_1', { role: 'reasoning', text: THINK, turn_id: 'trn_1', blocks: [BLOCK] }),
    ]))
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    const reasoning = rows.find((r) => r.role === 'reasoning')!
    expect(reasoning.id).toBe('reasoning_trn_1')
    expect(reasoning.completedAt! - reasoning.timestamp).toBe(2905)
  })
  it('no duration_ms leaves completedAt unset so Orca draws 「推理」, no local clock', () => {
    const rows = orcaGlobalMessages(state([
      msg('m_a', { role: 'assistant', text: '回答', turn_id: 'trn_1',
        blocks: [{ kind: 'reasoning', text: THINK }] }),
    ]))
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    expect(rows[0]!.completedAt).toBeUndefined()
    expect(rows[0]!.state).toBe('completed')
  })
  it('store keeps real reasoning frames but drops empty ones', () => {
    const frame = msg('reasoning_trn_1', { role: 'reasoning', text: THINK, turn_id: 'trn_1', blocks: [BLOCK] })
    const after = reduceConsoleState(INITIAL_STATE, { type: 'sse', kind: 'message', payload: { message: frame } })
    expect(after.messages).toEqual([frame])
    const empty = reduceConsoleState(INITIAL_STATE, { type: 'sse', kind: 'message',
      payload: { message: msg('reasoning_trn_2', { role: 'reasoning', text: '', turn_id: 'trn_2', blocks: [] }) } })
    expect(empty.messages).toEqual([])
  })
  it('task-bound worker frames never appear in the global conversation', () => {
    const rows = orcaGlobalMessages(state([
      msg('evt_1', { role: 'reasoning', text: 'worker thought', task_id: 'tsk_1', blocks: [{ kind: 'reasoning', text: 'worker thought' }] }),
    ]))
    expect(rows).toEqual([])
  })
})

describe('layer 2: task dialog + worker sheet', () => {
  it('events[].thinking on a progress event draws one row; the event kind stays progress', () => {
    const rows = orcaTaskMessages({ item, events: [
      event('evt_1', { thinking: THINK, thinking_duration_ms: 3989 }),
      event('evt_2', { summary: '读取 notes.txt' }),
    ] })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    const reasoning = rows.find((r) => r.role === 'reasoning')!
    expect(reasoning).toMatchObject({ role: 'reasoning', text: THINK, id: 'thinking:evt_1' })
    expect(reasoning.completedAt! - reasoning.timestamp).toBe(3989)
    expect(rows.some((r) => r.id === 'evt_2' && r.text.includes('读取 notes.txt'))).toBe(true)
  })
  it('SSE worker frame and GET thinking are deduped by id / task_id', () => {
    const sse = msg('evt_1', { role: 'reasoning', text: THINK, task_id: 'tsk_1',
      blocks: [{ kind: 'reasoning', text: THINK, duration_ms: 3989 }], created_at: '2026-12-12T00:00:01Z' })
    const rows = orcaTaskMessages({ item,
      events: [event('evt_1', { thinking: THINK, thinking_duration_ms: 3989 })],
      messages: [sse], thinkingSse: orcaTaskThinking([sse], 'tsk_1') })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    expect(rows.find((r) => r.role === 'reasoning')!.id).toBe('thinking:evt_1')
    // Only frames with this task_id are picked up by this task.
    expect(orcaTaskThinking([sse], 'tsk_other').size).toBe(0)
    expect(orcaTaskThinking([sse], 'tsk_1').get('evt_1')).toEqual({ text: THINK, durationMs: 3989 })
  })
  it('SSE-only worker thinking draws once with the kernel-stamped timestamp', () => {
    const sse = msg('evt_9', { role: 'reasoning', text: THINK, task_id: 'tsk_1',
      blocks: [{ kind: 'reasoning', text: THINK, duration_ms: 3989 }], created_at: '2026-12-12T00:00:07Z' })
    const rows = orcaTaskMessages({ item, events: [], messages: [sse],
      thinkingSse: orcaTaskThinking([sse], 'tsk_1') })
    const reasoning = rows.find((r) => r.role === 'reasoning')!
    expect(reasoning).toBeDefined()
    expect(reasoning.timestamp).toBe(new Date('2026-12-12T00:00:07Z').getTime())
    expect(reasoning.completedAt! - reasoning.timestamp).toBe(3989)
  })
  it('task-bound main-brain turn thinking comes from the assistant reasoning block', () => {
    const rows = orcaTaskMessages({ item, events: [], messages: taskTurn('trn_2', '任务答复') })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    expect(rows.find((r) => r.role === 'reasoning')).toMatchObject({ id: 'reasoning_trn_2', text: THINK, turnId: 'trn_2' })
    expect(rows.find((r) => r.role === 'assistant')?.text).toBe('任务答复')
  })
  it('main-brain SSE frame + assistant block do not draw twice in the task dialog', () => {
    const sse = msg('reasoning_trn_2', { role: 'reasoning', text: THINK, turn_id: 'trn_2', blocks: [BLOCK] })
    const rows = orcaTaskMessages({ item, events: [], messages: [...taskTurn('trn_2', '任务答复'), sse],
      thinkingSse: orcaTaskThinking([sse], 'tsk_1') })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    expect(rows.filter((r) => r.role === 'assistant')).toHaveLength(1)
  })
  it('no thinking anywhere: no reasoning row, no placeholder', () => {
    const rows = orcaTaskMessages({ item, events: [event('evt_1', { summary: '读取 SKILL.md' })],
      messages: taskTurn('trn_3', '普通正文', null) })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(0)
    expect(rows.some((r) => r.text === '普通正文')).toBe(true) // ordinary prose stays prose
    expect(rows.some((r) => /思考|推理/.test(r.text))).toBe(false)
  })
  it('a task-bound assistant with a task_ref block is still task-bound (kernel shape)', () => {
    const rows = orcaTaskMessages({ item, events: [], messages: taskTurn('trn_2', '任务答复') })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    expect(rows.find((r) => r.role === 'reasoning')).toMatchObject({ id: 'reasoning_trn_2', text: THINK })
    expect(rows.find((r) => r.role === 'assistant')?.text).toBe('任务答复')
  })
})

/** Rendering path: the vendored Orca `nativeChatReasoningHeadline` consumes
 * the same `state/completedAt/timestamp` triple `orcaReasoning()` produces. */
describe('Orca headline from the provider span (self-test only)', () => {
  it('uses brain + 「思考了 {duration}」 only when duration_ms exists, else 「已思考」', async () => {
    const { nativeChatReasoningHeadline } = await import('../src/vendor/orca/src/shared/native-chat/transcript/row-content/native-chat-reasoning-row')
    const withSpan = orcaGlobalMessages(state([msg('m_a', { role: 'assistant', text: '回答', turn_id: 'trn_1', blocks: [BLOCK] })]))
      .find((r) => r.role === 'reasoning')!
    expect(nativeChatReasoningHeadline({ state: withSpan.state, completedAt: withSpan.completedAt, timestamp: withSpan.timestamp }, { live: false }))
      .toEqual({ kind: 'thoughtFor', duration: '2s' })
    const noSpan = orcaGlobalMessages(state([msg('m_b', { role: 'assistant', text: '回答', turn_id: 'trn_2',
      blocks: [{ kind: 'reasoning', text: THINK, duration_ms: null }] })]))
      .find((r) => r.role === 'reasoning')!
    expect(nativeChatReasoningHeadline({ state: noSpan.state, completedAt: noSpan.completedAt, timestamp: noSpan.timestamp }, { live: false }))
      .toEqual({ kind: 'thought' })
  })
})
