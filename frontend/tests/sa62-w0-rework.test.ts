/** SA-62 W0 rework · session gates, neutral header copy, stale SSE upsert. No PASS claim. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { GateDto, WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { classifyBucket } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import {
  gateForSessionCard, isSessionGateCard, openSessionGate, openSessionGates,
  sessionActionContext, sessionCardActions,
  sessionGateCard, sessionGateCardId, sessionGateId, withSessionGate,
} from '../src/features/mission/sessionGates'
import { cardActions, actionContext } from '../src/features/mission/cardActions'
import { SessionGatePeek } from '../src/features/mission/SessionGatePeek'
import { FeedWorkingChip, FEED_ACTORS_KERNEL_WORKER } from '../src/features/mission/MulticaActivityFeed'
import { PeekWorkingChip } from '../src/features/mission/MissionTaskModal'
import { executeCardAction } from '../src/lib/cardActionRunner'
import type { KernelTransport } from '../src/lib/transport'

const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const peek = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const drawer = readFileSync(new URL('../src/features/mission/GlobalSuperAgentDrawer.tsx', import.meta.url), 'utf8')
const store = readFileSync(new URL('../src/lib/store.ts', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}
/** Live-shape fixture: the two real gates are session clarifies (task_id:null). */
const sessionGate = (id: string): GateDto => ({
  id, session_id: 'user:primary', task_id: null, kind: 'clarify',
  payload: { question: '请说明这次要派发什么具体任务（读什么、改什么或发布什么）？' },
  state: 'open', expires_at: null, resolved_by: null, created_at: '2026-12-08T11:48:00Z',
})
const gates = [sessionGate('gat_de6d7083b7094d'), sessionGate('gat_77cfb42c424d43')]

describe('W-A03 / W-B03 · EVERY session-level clarify gate is reachable AT ONCE', () => {
  it('both snapshot gates reach the attention column, each with its own card id', () => {
    const board = withSessionGate([item()], gates)
    const cards = board.filter((i) => isSessionGateCard(i.id))
    expect(cards.map((i) => i.id)).toEqual([
      'session:clarify:gat_de6d7083b7094d', 'session:clarify:gat_77cfb42c424d43',
    ])
    expect(cards.every((card) => card.goal === String(gates[0].payload.question))).toBe(true)
    expect(cards.every((card) => classifyBucket(card) === 'attention')).toBe(true)
    const attention = buildMissionProjection(board).sections.find((s) => s.id === 'attention')!
    expect(attention.items.map((i) => i.id)).toEqual(expect.arrayContaining(cards.map((c) => c.id)))
    expect(attention.count).toBe(2)
    expect(openSessionGates(gates).map((g) => g.id)).toEqual(['gat_de6d7083b7094d', 'gat_77cfb42c424d43'])
    expect(openSessionGate(gates)?.id).toBe('gat_de6d7083b7094d')
    expect(sessionGateId(cards[1].id)).toBe('gat_77cfb42c424d43')
    expect(sessionGateCardId('gat_77cfb42c424d43')).toBe(cards[1].id)
    expect(isSessionGateCard('tsk_1')).toBe(false)
    expect(isSessionGateCard('session:clarify')).toBe(false) // dead single-gate id
    expect(stage).toContain('withSessionGate(view.items, view.gates)')
  })
  it('each pseudo card projects ONLY a gate decide action bound to ITS OWN gate id', () => {
    const contexts = openSessionGates(gates).map((gate) => {
      const card = sessionGateCard(gate)
      expect(gateForSessionCard(card, gates)?.id).toBe(gate.id)
      const actions = sessionCardActions(card, gates)
      expect(actions.map((a) => a.id)).toEqual(['gate:answer'])
      return sessionActionContext(card, gates, actions[0])
    })
    expect(contexts).toEqual([
      { taskId: null, gateId: 'gat_de6d7083b7094d', decision: 'answer' },
      { taskId: null, gateId: 'gat_77cfb42c424d43', decision: 'answer' },
    ])
    // Real cards keep the original projection (cancel / supplement / gate).
    expect(actionContext(item(), gates, cardActions(item(), gates)[0])).toEqual({ taskId: 'tsk_1', gateId: null })
    expect(gateForSessionCard(item(), gates)).toBeUndefined()
    // A resolved gate's card stops projecting an answer action (no stale target).
    const resolved = gates.map((g) => ({ ...g, state: 'resolved' }))
    expect(sessionCardActions(sessionGateCard(gates[1]), resolved)).toEqual([])
  })
  it('each CardSheet → cardActionRunner → transport.resolveGate targets its own gate', async () => {
    const calls: string[] = []
    const fake = {
      resolveGate: (id: string, decisionId: string, decision: string, text?: string) => {
        calls.push(`${id}|${decision}|${decisionId}|${text ?? ''}`)
        return Promise.resolve({})
      },
    } as unknown as KernelTransport
    for (const gate of gates) {
      const card = sessionGateCard(gate)
      const action = sessionCardActions(card, gates)[0]
      await executeCardAction(fake, { action, context: sessionActionContext(card, gates, action), commandId: `dec_${gate.id}`, text: '只读调研' })
    }
    expect(calls).toEqual([
      'gat_de6d7083b7094d|answer|dec_gat_de6d7083b7094d|只读调研',
      'gat_77cfb42c424d43|answer|dec_gat_77cfb42c424d43|只读调研',
    ])
  })
  it('each session peek renders the donor shell + CardSheet for the clicked gate', () => {
    const htmls = gates.map((gate) => renderToStaticMarkup(createElement(SessionGatePeek, {
      item: sessionGateCard(gate), gate, connected: true, onClose: () => undefined, onRunAction: () => undefined,
    })))
    expect(htmls[0]).toContain('data-mission-session-gate-peek="gat_de6d7083b7094d"')
    expect(htmls[1]).toContain('data-mission-session-gate-peek="gat_77cfb42c424d43"')
    expect(htmls[0]).toContain('data-kernel-gate-id="gat_de6d7083b7094d"')
    expect(htmls[1]).toContain('data-kernel-gate-id="gat_77cfb42c424d43"')
    for (const html of htmls) {
      expect(html).toContain('data-peek-card-sheet')
      expect(html).toContain('确认回答')
      expect(html).toContain('等你回答')
      expect(html).not.toContain('<textarea')
    }
    const source = readFileSync(new URL('../src/features/mission/SessionGatePeek.tsx', import.meta.url), 'utf8')
    expect(source).not.toContain('fetchTaskDetail')
    expect(source).toContain('mission-peek')
    expect(stage).toContain('<SessionGatePeek')
    expect(stage).toContain('gateForSessionCard(selectedItem, view.gates)')
  })
})

describe('must-fix 3 · kernel headers are product-neutral', () => {
  it('chip keeps donor classes but shows no competitor demo actor', () => {
    const html = renderToStaticMarkup(createElement(FeedWorkingChip, { actor: FEED_ACTORS_KERNEL_WORKER, label: 'Worker 在工作' }))
    expect(html).toContain('data-mc="issue-working-chip"')
    expect(html).toContain('Worker 在工作')
    expect(html).not.toContain('Triage Agent')
    expect(html).not.toContain('OpenCode')
    expect(html).toContain('inline-flex shrink-0 items-center justify-center rounded-full border border-border bg-background text-foreground')
  })
  it('kernel peek + global drawer use the neutral actor only', () => {
    // Step3 cut4: the peek no longer hardcodes the chip; it is status-driven
    // (PeekWorkingChip) and names the task's own worker, never a demo actor.
    expect(peek).toContain('<PeekWorkingChip item={item} tasks={tasks} />')
    expect(peek).not.toContain('FeedWorkingChip')
    expect(peek).not.toContain('Worker 在工作')
    const chat = readFileSync(new URL('../src/features/mission/OrcaChatHost.tsx',import.meta.url),'utf8')
    expect(chat).toContain('orcaWorkerRows({ item: selectedItem')
    expect(chat).toContain('timings.some((timing) => timing.workedSeconds === null)')
    expect(chat).toContain('working={working}')
    expect(peek).not.toContain('FEED_ACTORS.TRIAGE')
    expect(drawer).not.toContain('FEED_ACTORS.TRIAGE')
    // the chip body itself (PeekWorkingChip .. end of that function) never says 小组长
    const chipBody = peek.slice(peek.indexOf('function PeekWorkingChip'), peek.indexOf('/* SA-38 · Multica vendor copy'))
    expect(chipBody).not.toContain('小组长')
  })
  it('peek working chip follows task state (working / queued / none)', () => {
    const child = (id: string, state: WorkItemDto['state'], extra: Record<string, unknown> = {}) => item({ id, state, parent_task_id: 'tsk_1', ...extra })
    // working parent, no worker_name → falls back to `worker`
    let html = renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state: 'working' }), tasks: [] }))
    expect(html).toContain('worker 在工作')
    expect(html).toContain('data-type="agent"')
    expect(html).toContain('data-chip-state="running"')
    // queued only → queued copy, no "在工作"
    html = renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state: 'queued', worker_name: 'alpha' } as Partial<WorkItemDto>), tasks: [] }))
    expect(html).toContain('alpha 排队中')
    expect(html).not.toContain('在工作')
    expect(html).toContain('data-chip-state="queued"')
    // parent done, one working sub-task → named after the sub-task's executor
    html = renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state: 'done' }), tasks: [child('tsk_2', 'working', { executor: 'beta' }), child('tsk_3', 'done')] }))
    expect(html).toContain('beta 在工作')
    // two distinct names → count copy
    html = renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state: 'working', worker_name: 'alpha' } as Partial<WorkItemDto>), tasks: [child('tsk_2', 'working', { worker_name: 'beta' })] }))
    expect(html).toContain('2 个智能体工作中')
    // same name twice → still one executor
    html = renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state: 'working', worker_name: 'alpha' } as Partial<WorkItemDto>), tasks: [child('tsk_2', 'queued', { worker_name: 'alpha' })] }))
    expect(html).toContain('alpha 在工作')
    // not in progress (waiting / done / failed / cancelled) → nothing
    for (const state of ['waiting', 'done', 'failed', 'cancelled'] as const) {
      expect(renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state }), tasks: [child('tsk_2', 'done')] }))).toBe('')
    }
    // out of scope: the parent task and a sibling are never counted
    html = renderToStaticMarkup(createElement(PeekWorkingChip, { item: item({ state: 'done' }), tasks: [item({ id: 'tsk_0', state: 'working' }), item({ id: 'tsk_9', state: 'working', parent_task_id: 'tsk_other' })] }))
    expect(html).toBe('')
  })
})

describe('W-B01 · stale SSE replay cannot roll a task back', () => {
  const failed = item({ id: 'tsk_9d453faa9edf46', state: 'failed', updated_at: '2026-12-08T15:50:37.841059+08:00' })
  const working = item({ id: 'tsk_9d453faa9edf46', state: 'working', updated_at: '2026-12-08T15:48:29.870235+08:00' })
  it('snapshot(failed) then SSE replay(working, older) keeps failed', () => {
    const snap = reduceConsoleState(INITIAL_STATE, { type: 'snapshot', snapshot: { ...INITIAL_STATE, items: [failed] } as never })
    const after = reduceConsoleState(snap, { type: 'sse', kind: 'task', payload: { task: working } })
    expect(after.items[0].state).toBe('failed')
    expect(classifyBucket(after.items[0])).toBe('archived')
    expect(store).toContain('upsertTask')
  })
  it('a genuinely newer SSE row still wins, and a new id is inserted', () => {
    const newer = item({ id: 'tsk_9d453faa9edf46', state: 'done', updated_at: '2026-12-08T16:00:00+08:00' })
    const snap = reduceConsoleState(INITIAL_STATE, { type: 'snapshot', snapshot: { ...INITIAL_STATE, items: [failed] } as never })
    const after = reduceConsoleState(snap, { type: 'sse', kind: 'task', payload: { task: newer } })
    expect(after.items[0].state).toBe('done')
    const added = reduceConsoleState(snap, { type: 'sse', kind: 'task', payload: { task: item({ id: 'tsk_new' }) } })
    expect(added.items.map((i) => i.id)).toContain('tsk_new')
  })
})
