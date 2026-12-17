import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { MessageDto, TaskDetailDto, TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { WorkActivity } from '../src/features/mission/WorkActivity'
import { orcaDispatchedTasks } from '../src/features/mission/orcaGlobal'
import { OrcaDispatchedRoster } from '../src/features/mission/OrcaRows'
import { workActivityFacts } from '../src/features/mission/workActivityFacts'

const now = '2026-12-18T01:00:00Z'
const job = {
  job_id: 'job_1', job_state: 'leased', worker_id: 'worker_1', worker_name: 'Worker 1',
  attempts: 1, started_at: now, completed_at: null, fencing_token: 1, executor: 'test',
}
const item: WorkItemDto = {
  id: 'card_1', session_id: 'owner', created_by_turn: 'new_turn', state: 'working', iteration: 1,
  plugin: 'research', priority: 1, goal: '打开此卡', access: 'readonly', repo: null, parent_task_id: null,
  after_task_id: null, blocker: null, next_action: null, latest_result: null, artifacts: [],
  created_at: now, updated_at: now, active_job: job,
}
const message: MessageDto = {
  role: 'assistant', id: 'answer', session_id: 'owner', channel: 'web', client_message_id: 'a', turn_id: 'new_turn',
  status: 'done', text: '这是一段对话', created_at: now,
  blocks: [{ kind: 'task_ref', task_id: item.id }, { kind: 'task_ref', task_id: item.id }],
}
const occurrence = (id: string, kind: string, extra: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id, kind, actor: job.worker_id, job_id: job.job_id, occurred_at: now,
  summary: '读取 SYNTHETIC_PAYLOAD', path: '/fake/test-only', thinking: 'SYNTHETIC_THOUGHT',
  ...extra,
})
const detail = (task: WorkItemDto, events: TaskEventDto[] = []): TaskDetailDto => ({ task, events, gates: [] })

describe('accepted activity in the Work Orca conversation', () => {
  it('distinguishes a new task from a returned reference; ignores repeats and other owners', () => {
    const state = { ...INITIAL_STATE, sessionId: 'owner', connected: true, messages: [message], items: [item] }
    const calls = orcaDispatchedTasks(state, 'new_turn')
    expect(calls).toHaveLength(1)
    expect(calls[0]).toMatchObject({ referenceFact: 'task-created', workerClaimed: true, task: item })
    const html = renderToStaticMarkup(<OrcaDispatchedRoster calls={calls} onOpenTask={vi.fn()}
      disclosure={{ open: true, setOpen: vi.fn() }} />)
    expect(html).toContain('任务已创建')
    expect(html).toContain('Worker 已领取')
    expect(html).toContain('打开此卡')
    expect(html).not.toContain('执行命令')
    const old = { ...item, created_by_turn: 'other_turn' }
    expect(orcaDispatchedTasks({ ...state, items: [old] }, 'new_turn')[0]).toMatchObject({
      referenceFact: 'task-linked', workerClaimed: false,
    })
    const foreign = { ...item, session_id: 'another_owner' }
    expect(orcaDispatchedTasks({ ...state, items: [foreign] }, 'new_turn')[0]).toMatchObject({
      referenceFact: 'task-linked', workerClaimed: false, task: undefined,
    })
    expect(orcaDispatchedTasks({ ...state, sessionId: undefined }, 'new_turn')[0]).toMatchObject({
      referenceFact: 'task-linked', workerClaimed: false, task: item,
    })
    expect(orcaDispatchedTasks({ ...state, sessionId: undefined,
      items: [{ ...item, session_id: '' }], messages: [{ ...message, session_id: '' }] }, 'new_turn')[0]).toMatchObject({
      referenceFact: 'task-linked', workerClaimed: false, task: undefined,
    })
    expect(orcaDispatchedTasks({ ...state, connected: false }, 'new_turn')[0]?.workerClaimed).toBe(false)
    expect(orcaDispatchedTasks({ ...state, items: [{ ...item, active_job: { ...job, started_at: null } }] },
      'new_turn')[0]?.presentation?.phase).toBe('sync')
  })

  it('hides the remembered claim while the stream recovers without changing send connectivity', () => {
    const state = { ...INITIAL_STATE, sessionId: 'owner', connected: true, messages: [message], items: [item] }
    const resyncing = reduceConsoleState(state, { type: 'activity-resync' })
    expect(resyncing.connected).toBe(true)
    expect(orcaDispatchedTasks(resyncing, 'new_turn')[0]).toMatchObject({
      referenceFact: 'task-created', workerClaimed: false, presentation: { phase: 'sync' },
    })
    const newer = { ...item, updated_at: '2026-12-18T01:00:10Z' }
    const ready = reduceConsoleState(resyncing, {
      type: 'snapshot', snapshot: { sessionId: 'owner', items: [newer], messages: [message],
        paused: false, gates: [], workers: [], plugins: [], preferences: {} },
    })
    expect(orcaDispatchedTasks(ready, 'new_turn')[0]?.workerClaimed).toBe(true)
  })

  it('keeps a lease as a claim only and gives real, accepted receipt and artifact different labels', () => {
    const noise = [occurrence('a', 'progress'), occurrence('b', 'heartbeat'),
      occurrence('c', 'event_rejected'), occurrence('d', 'completed'),
      occurrence('e', 'artifact_registered'), occurrence('f', 'artifact_registered',
        { artifact_sha256: 'a'.repeat(64), actor: 'another_worker' })]
    expect(workActivityFacts('owner', item, detail(item, noise), true)).toEqual(['worker-claimed'])
    const done = { ...item, state: 'done' as const, active_job: { ...job, job_state: 'done' } }
    const registered = occurrence('registered', 'artifact_registered', { artifact_sha256: 'a'.repeat(64) })
    const receipt = occurrence('receipt', 'completed')
    const facts = workActivityFacts('owner', done, detail(done, [registered, registered, receipt, receipt]), true)
    expect(facts).toEqual(['artifact-registered', 'receipt-received'])
    const html = renderToStaticMarkup(<WorkActivity facts={facts} />)
    expect(html.match(/产物已登记/g)).toHaveLength(1)
    expect(html.match(/收到回执/g)).toHaveLength(1)
    expect(html).not.toMatch(/SYNTHETIC_|fake\/test-only|已验收|正在执行/)
  })

  it('does not carry receipts across an obsolete reply, claim, iteration, source, or reconnect', () => {
    const finished = { ...item, state: 'done' as const, active_job: { ...job, job_state: 'done' } }
    const events = [occurrence('old', 'completed'), occurrence('file', 'artifact_registered',
      { artifact_sha256: 'b'.repeat(64) })]
    const known = detail(finished, events)
    const wrong = [
      { ...finished, session_id: 'other' },
      { ...finished, iteration: 2 },
      { ...finished, id: 'other_card' },
      { ...finished, updated_at: '2026-12-18T01:00:10Z' },
      { ...finished, active_job: { ...finished.active_job, attempts: 2, fencing_token: 2 } },
    ]
    for (const old of wrong) expect(workActivityFacts('owner', finished, detail(old, events), true)).toEqual([])
    expect(workActivityFacts('owner', wrong.at(-1)!, detail(wrong.at(-1)!, events), true)).toEqual([])
    expect(workActivityFacts('other', finished, known, true)).toEqual([])
    expect(workActivityFacts('owner', finished, known, false)).toEqual([])
    expect(workActivityFacts('owner', finished, null, true)).toEqual([])
    expect(workActivityFacts('owner', finished, detail(finished, [
      occurrence('cross-job', 'completed', { job_id: 'another_job' }),
    ]), true)).toEqual([])
  })
})
