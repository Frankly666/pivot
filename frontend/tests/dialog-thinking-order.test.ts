/** P0 dialog-orca rework · C3/G2 order projection on the real kernel payload
 * (self-test only; the isolated kernel/probe behind this URL is not shipped). */
import { describe, expect, it } from 'vitest'
import type { MessageDto } from '../src/contracts/api'
import type { ConsoleState } from '../src/lib/store'
import { INITIAL_STATE } from '../src/lib/store'
import { orcaGlobalMessages, orcaTaskMessages, orcaTaskThinking, orcaTurnTimings } from '../src/features/mission/orcaChatAdapter'
import { buildOrcaTurnSlots } from '../src/features/mission/orcaTurnSlots'

const msg = (id: string, over: Partial<MessageDto> = {}): MessageDto => ({
  id, session_id: 'user:primary', channel: 'web', client_message_id: id, role: 'user',
  text: id, blocks: [], status: 'done', turn_id: null, created_at: '2026-12-12T00:00:00Z', ...over,
})
const BLOCK = { kind: 'reasoning', text: '真实思考：先读 notes.txt，再作答。', duration_ms: 2905 }

/** Orca `compareNativeChatMessagesByTime`: a main-brain turn's split reasoning
 * row shares its assistant provider row's key and draws BEFORE the answer. The
 * SSE frame's `created_at` is a few ms later than the assistant's; both must
 * still land above. Exactly one brain row per turn (no duplicated thinking). */
describe('C3 global order (real kernel shape)', () => {
  const assistant = msg('msg_a', { role: 'assistant', text: '答复', turn_id: 'trn_1',
    blocks: [BLOCK], created_at: '2026-12-12T00:00:01.000Z' })
  const sse = msg('reasoning_trn_1', { role: 'reasoning', text: BLOCK.text, turn_id: 'trn_1',
    blocks: [BLOCK], created_at: '2026-12-12T00:00:01.005Z' })
  const user = msg('msg_u', { turn_id: 'trn_1', created_at: '2026-12-12T00:00:00Z' })

  const rowsFor = (messages: readonly MessageDto[]) =>
    orcaGlobalMessages({ ...INITIAL_STATE, messages } as ConsoleState)

  it('assistant block alone: user → reasoning → assistant', () => {
    expect(rowsFor([user, assistant]).map((r) => r.role)).toEqual(['user', 'reasoning', 'assistant'])
  })
  it('assistant block + the same turn\'s SSE frame: still one brain row above the answer', () => {
    const rows = rowsFor([user, assistant, sse])
    expect(rows.map((r) => r.role)).toEqual(['user', 'reasoning', 'assistant'])
    expect(rows.find((r) => r.role === 'reasoning')!.id).toBe('reasoning_trn_1')
    expect(rows.find((r) => r.role === 'reasoning')!.text).toBe(BLOCK.text)
  })
  it('the settled turn hides the thought when collapsed and shows it above the answer when expanded', () => {
    const rows = rowsFor([user, assistant, sse])
    const state = { ...INITIAL_STATE, messages: [user, assistant, sse] } as ConsoleState
    const toRows = (ms: ReturnType<typeof orcaGlobalMessages>) =>
      ms.map((m) => ({ kind: 'message' as const, message: m, id: m.id, turnKey: m.turnId ?? undefined }))
    const slotsFor = (expanded: boolean) => buildOrcaTurnSlots({
      rows: toRows(rows), timings: orcaTurnTimings(state),
      expandedTurnKeys: expanded ? new Set(['trn_1']) : new Set<string>(),
    })
    // C7: a settled, unexpanded turn keeps only its answer (and roster rows).
    const collapsed = slotsFor(false)
    expect(collapsed.filter((s) => s.drawsRow).map((s) => s.row.id)).toEqual(['msg_u', 'msg_a'])
    // A folded row draws nothing of its own and leaves no empty gap (Orca's slot).
    expect(collapsed.some((s) => s.row.id === 'reasoning_trn_1')).toBe(false)
    expect(collapsed.find((s) => s.row.id === 'msg_u')?.turnFolds).toBe(true)
    // Expanded: the thought draws in Orca's split order, before the answer.
    expect(slotsFor(true).filter((s) => s.drawsRow).map((s) => s.row.id))
      .toEqual(['msg_u', 'reasoning_trn_1', 'msg_a'])
  })
  it('a turn still sending draws its thinking row between the status and the answer', () => {
    const rows = rowsFor([user, assistant, sse])
    const state = { ...INITIAL_STATE, messages: [user, assistant, sse],
      activeTurnId: 'trn_1' } as ConsoleState
    const toRows = (ms: ReturnType<typeof orcaGlobalMessages>) =>
      ms.map((m) => ({ kind: 'message' as const, message: m, id: m.id, turnKey: m.turnId ?? undefined }))
    const slots = buildOrcaTurnSlots({ rows: toRows(rows), timings: orcaTurnTimings(state),
      expandedTurnKeys: new Set<string>() })
    expect(slots.filter((s) => s.drawsRow).map((s) => s.row.id))
      .toEqual(['msg_u', 'reasoning_trn_1', 'msg_a'])
    expect(slots.find((s) => s.row.id === 'msg_u')?.status?.workedSeconds).toBeNull()
  })
  it('no thinking block: no reasoning row, no placeholder', () => {
    expect(rowsFor([user, msg('msg_a2', { role: 'assistant', text: '答复', turn_id: 'trn_1', created_at: '2026-12-12T00:00:01Z' })]).map((r) => r.role))
      .toEqual(['user', 'assistant'])
  })
})

/** Layer 2: a worker's `type=thinking` progress event and its SSE copy draw
 * ONE brain row above that event's own ordinary progress row. The main-brain
 * turn's split reasoning shares its task-bound assistant reply's key. */
describe('C3 task order (real kernel shape)', () => {
  const item = { id: 'tsk_1' } as Parameters<typeof orcaTaskMessages>[0]['item']
  const event = (id: string, over: Record<string, unknown> = {}) => ({
    id, kind: 'progress', summary: '执行进度', actor: 'wrk_1', occurred_at: '2026-12-12T00:00:02Z', ...over,
  }) as Parameters<typeof orcaTaskMessages>[0]['events'][number]

  it('worker thinking: reasoning → progress event; SSE copy deduped to one row', () => {
    const sse = msg('evt_1', { role: 'reasoning', text: BLOCK.text, task_id: 'tsk_1',
      blocks: [BLOCK], created_at: '2026-12-12T00:00:02.002Z' })
    const rows = orcaTaskMessages({ item,
      events: [event('evt_1', { thinking: BLOCK.text, thinking_duration_ms: 2905 })],
      messages: [sse], thinkingSse: orcaTaskThinking([sse], 'tsk_1') })
    expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    const at = rows.findIndex((r) => r.role === 'reasoning')
    expect(rows[at + 1]!.id).toBe('evt_1')
    expect(rows.find((r) => r.role === 'reasoning')!.timestamp).toBe(rows[at + 1]!.timestamp)
  })
  it('task-bound main-brain turn: reasoning above its assistant answer', () => {
    const u = msg('u_1', { turn_id: 'trn_2', created_at: '2026-12-12T00:00:03Z',
      blocks: [{ kind: 'task_ref', task_id: 'tsk_1' }] })
    const a = msg('a_1', { role: 'assistant', text: '任务答复', turn_id: 'trn_2',
      created_at: '2026-12-12T00:00:04Z', blocks: [BLOCK] })
    const sse = msg('reasoning_trn_2', { role: 'reasoning', text: BLOCK.text,
      turn_id: 'trn_2', blocks: [BLOCK], created_at: '2026-12-12T00:00:04.005Z' })
    for (const messages of [[u, a], [u, a, sse]] as const) {
      const rows = orcaTaskMessages({ item, events: [], messages })
      expect(rows.map((r) => r.role)).toEqual(['user', 'reasoning', 'assistant'])
      expect(rows.filter((r) => r.role === 'reasoning')).toHaveLength(1)
    }
  })
})
