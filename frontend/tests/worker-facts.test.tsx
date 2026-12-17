import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { GateDto, MessageDto, TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE } from '../src/lib/store'
import { orcaDispatchedTasks, orcaDispatchedTurnKeys, orcaGlobalMessages } from '../src/features/mission/orcaGlobal'
import { groupRunsWithDispatches, OrcaDispatchedRoster } from '../src/features/mission/OrcaRows'
import { OrcaWorkerSheet } from '../src/features/mission/OrcaWorkerSheet'
import { taskPresentation } from '../src/features/mission/workerPresentation'
import { orcaWorkerRows, workerDockChipLabel, workerDockSummary, workerDockGlyph } from '../src/features/mission/orcaWorkers'
import { document, mount } from './interactionHarness'

const now = '2026-12-13T10:00:00Z'
const task: WorkItemDto = {
  id: 't', session_id: 's', plugin: 'research', priority: 1, goal: '整理样本', access: 'readonly',
  state: 'working', iteration: 1, repo: null, parent_task_id: null, after_task_id: null, blocker: null,
  next_action: null, latest_result: null, artifacts: [], created_at: now, updated_at: now,
}
const job = {
  job_id: 'j', job_state: 'leased', worker_id: 'node', worker_name: '核验节点',
  attempts: 1, started_at: now, completed_at: null, fencing_token: 2, executor: 'claude-code',
}
const leased = { ...task, active_job: job }
const event = (id: string, kind: string, props: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id, kind, actor: 'node', job_id: 'j', summary: 'not-for-status', occurred_at: now, ...props,
})
const claim = event('start', 'job_leased')
const progress = event('tick', 'progress')
const gate: GateDto = {
  id: 'decision', session_id: 's', task_id: 't', kind: 'approval', payload: {}, state: 'open',
  created_at: now, resolved_by: null, expires_at: null,
}
const ref = { kind: 'task_ref', task_id: 't' }
const answer: MessageDto = {
  role: 'assistant', blocks: [ref], channel: 'web', id: 'a', turn_id: 'turn', session_id: 's',
  text: '已建卡', client_message_id: 'a', status: 'done', created_at: now,
}
const context = { ...INITIAL_STATE, connected: true, sessionId: 's', messages: [answer], items: [leased] }

describe('dispatch is a reference, not worker completion', () => {
  it('keeps only distinct assistant references in this session; task follow-ups never dispatch again', () => {
    const messages = [{ ...answer, blocks: [ref, ref, { kind: 'task_ref' }] },
      { ...answer, id: 'foreign', session_id: 'elsewhere', turn_id: 'foreign' },
      { ...answer, id: 'followup', task_id: 't', turn_id: 'followup' },
      { ...answer, id: 'r', role: 'reasoning' as const, turn_id: 'r' }]
    const state = { ...context, messages }
    expect([...orcaDispatchedTurnKeys(state)]).toEqual(['turn'])
    const dispatch = (turn: string) => orcaDispatchedTasks(state, turn)
    expect(dispatch('turn')).toHaveLength(1)
    expect(dispatch('turn')[0]?.presentation?.phase).toBe('claimed')
    const slots = groupRunsWithDispatches(orcaGlobalMessages(context), dispatch, orcaDispatchedTurnKeys(state))
    expect(slots.map(s => s.kind)).toEqual(['message', 'roster'])
  })
  it('keeps multiple task outcomes visible on the collapsed dispatch', () => {
    const calls = orcaDispatchedTasks({ ...context, messages: [{ ...answer, blocks: [ref, { ...ref, task_id: 'b' }] }],
      items: [{ ...task, state: 'waiting' }, { ...task, state: 'failed', id: 'b' }] }, 'turn')
    const html = renderToStaticMarkup(<OrcaDispatchedRoster calls={calls} onOpenTask={vi.fn()}
      disclosure={{ open: false, setOpen: vi.fn() }} />)
    expect(html).toContain('2 项任务')
    expect(html).toContain('1 待处理')
    expect(html).toContain('1 失败')
  })
  it('references delivered before task SSE (or outside this window) show sync, not a false task result', () => {
    const calls = orcaDispatchedTasks({ ...context, items: [{ ...leased, goal: 'wrong-session', session_id: 'other' }] }, 'turn')
    const html = renderToStaticMarkup(<OrcaDispatchedRoster calls={calls} onOpenTask={vi.fn()}
      disclosure={{ open: false, setOpen: vi.fn() }} />)
    expect(html).toContain('等待同步')
    expect(html).toContain('disabled')
    expect(html).not.toContain('wrong-session')
    expect(html).not.toContain('完成')
  })
  it.each([
    ['queued', 'planning', 'planning'], ['working', 'dependency', 'dependency'],
    ['waiting', 'suspended', 'waiting'], ['working', 'working', 'coordinating'], ['queued', '', 'queue'],
  ] as const)('no lease: %s / %s', (state, phase, expected) => {
    const item = { ...task, state, phase }
    expect(taskPresentation(item).phase).toBe(expected)
    expect(orcaWorkerRows({ item })).toEqual([])
  })
  it.each(['queued', 'working'] as const)('pending in %s never invents a worker, even with a stale retry identity', state => {
    const item = { ...task, state, active_job: { ...job, job_state: 'pending', attempts: 0, worker_id: null } }
    expect(orcaWorkerRows({ item })).toEqual([])
    expect(taskPresentation(item).phase).toBe('pending')
    const retry = { ...task, state, active_job: { ...job, job_state: 'pending' } }
    expect(orcaWorkerRows({ item: retry })).toEqual([])
    expect(taskPresentation(retry).phase).toBe('retry')
  })
  it.each(['approval', 'clarify', 'review'] as const)('only a matching open gate can say %s', kind => {
    const own = { ...gate, kind }
    expect(taskPresentation(leased, { gates: [own] }).phase).toBe(kind)
    expect(taskPresentation(leased, { gates: [{ ...own, state: 'resolved' }, { ...own, task_id: null },
      { ...own, task_id: 'elsewhere' }, { ...own, session_id: 'other' }] }).phase).toBe('claimed')
  })
  it('paused, stale and blocked facts override a lease; a release is not completion', () => {
    expect(taskPresentation(leased, { connected: false }).phase).toBe('sync')
    expect(taskPresentation(leased, { paused: true }).phase).toBe('paused')
    expect(taskPresentation({ ...leased, state: 'waiting', blocker: 'blocked' }).phase).toBe('blocked')
    expect(taskPresentation({ ...leased, active_job: { ...job, job_state: 'done' } }).phase).toBe('coordinating')
    expect(taskPresentation({ ...leased, active_job: { ...job, job_state: 'failed' } }).phase).toBe('coordinating')
  })
  it.each(['done', 'failed', 'cancelled'] as const)('the task verdict wins: %s', state => {
    const item = { ...leased, state }
    expect(taskPresentation(item, { connected: false, gates: [gate] }).phase).toBe(state)
    const groups = orcaWorkerRows({ item })
    const t = (_: string, fallback: string) => fallback
    const label = workerDockChipLabel(t, workerDockSummary(t, groups))
    expect(label).toContain(taskPresentation(item).label)
    expect(workerDockGlyph(groups[0]!.rows[0]!)).toBe(state === 'cancelled' ? 'history' : state)
  })
  it('requires attributed progress after this lease; old receipts do not prove current progress', () => {
    const other = event('wrong', 'progress', { job_id: 'other' })
    const hidden = event('secret', 'progress', { thinking: 'private' })
    const events = [claim, progress, event('retry', 'job_leased'), other, hidden, event('beat', 'heartbeat')]
    expect(taskPresentation(leased, { events }).phase).toBe('claimed')
    expect(taskPresentation(leased, { events: [...events, progress] }).phase).toBe('progress')
    expect(taskPresentation({ ...leased, active_job: { ...job, attempts: 2 } }, {
      events: [claim, progress],
    }).phase).toBe('claimed')
    const rows = orcaWorkerRows({ item: task, events: [...events, event('old', 'job_leased', { actor: 'other' })] })
    expect(rows[0]!.rows.map(row => row.state)).toEqual(['recorded', 'recorded'])
  })
  it('the sheet contains only bounded, typed receipts for this worker and step', async () => {
    const events = [claim, progress, event('secret', 'progress', { thinking: 'private' }),
      event('other', 'completed', { job_id: 'different' }), event('noise', 'heartbeat')]
    const groups = orcaWorkerRows({ item: leased, events })
    const row = { ...groups[0]!.rows[0]!, transcript: orcaGlobalMessages(context) }
    const portal = document.body.appendChild(document.createElement('div'))
    const { unmount } = await mount(<OrcaWorkerSheet scheme="light" groups={groups} row={row} onClose={vi.fn()}
      onSwitch={vi.fn()} host={portal as unknown as HTMLDivElement} />)
    try {
      expect(portal.querySelectorAll('[data-worker-receipt]')).toHaveLength(2)
      expect(portal.textContent).toContain('领取步骤')
      expect(portal.textContent).toContain('上报进展')
      expect(portal.textContent).not.toMatch(/已建卡|private|not-for-status|提交步骤结果/)
    } finally { await unmount(); document.body.removeChild(portal) }
  })
})
