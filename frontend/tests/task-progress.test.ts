import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup as render } from 'react-dom/server'
import { createElement } from 'react'
import type { TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { TaskProgressStrip } from '../src/features/mission/TaskProgressStrip'
import { taskProgress } from '../src/features/mission/taskFlowModel'

const base: WorkItemDto = {
  id: 'task-1', session_id: 'session-1', state: 'working', plugin: 'brief-check', access: 'readonly', repo: null,
  priority: 1, goal: '核对交付结果', latest_result: null, blocker: null, next_action: '读取报告', artifacts: [], iteration: 1,
  parent_task_id: null, after_task_id: null, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:01:00Z',
  phase: 'execution', progress_summary: '正在读取报告',
  active_job: { job_id: 'job-1', job_state: 'leased', worker_id: 'wrk-1', worker_name: '只读执行机', executor: 'shell', started_at: '2026-01-01T00:00:00Z', completed_at: null, attempts: 1, fencing_token: 1 },
}

const event = (overrides: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id: 'event-1', kind: 'progress', summary: '扫描报告目录', actor: 'wrk-1', occurred_at: '2026-01-01T00:00:30Z',
  equipment: [{ kind: 'tool', slug: 'read_artifact_slice' }], ...overrides,
})

describe('taskProgress', () => {
  it('keeps the current action, node, tool and elapsed duration together', () => {
    expect(taskProgress(base, [event()], { now: Date.parse('2026-01-01T00:01:05Z') })).toMatchObject({
      state: 'running', label: '已领取', stage: '执行进度', action: '正在读取报告', duration: '1m05s', node: '只读执行机', tool: 'read_artifact_slice',
    })
  })

  it('uses distinct waiting, disconnected and failure states', () => {
    expect(taskProgress({ ...base, state: 'queued', active_job: null }, [], { connected: true }).state).toBe('waiting')
    expect(taskProgress(base, [], { connected: false }).state).toBe('disconnected')
    expect(taskProgress({ ...base, state: 'failed', blocker: '执行机拒绝访问' }, [event({ kind: 'terminal_failure' })])).toMatchObject({ state: 'failed', failure: '执行机拒绝访问' })
  })

  it('keeps gates, dependencies and blockers in waiting instead of failure', () => {
    const gate = {
      id: 'gate-1', task_id: base.id, session_id: base.session_id, kind: 'approval' as const,
      payload: { headline: '外部发布需要批准' }, state: 'open', expires_at: null, resolved_by: null,
      created_at: base.created_at,
    }
    expect(taskProgress({ ...base, state: 'waiting', phase: 'approval', blocker: '外部发布需要批准' }, [], { gates: [gate] }))
      .toMatchObject({ state: 'waiting', label: '待审批', action: '外部发布需要批准' })
    expect(taskProgress({ ...base, state: 'waiting', phase: 'dependency', blocker: '等待前序任务 tsk-0 完成' }, [], {}))
      .toMatchObject({ state: 'waiting', label: '等待前序', action: '等待前序任务 tsk-0 完成' })
    expect(taskProgress({ ...base, state: 'waiting', phase: 'blocked', blocker: '缺少用户回答' }, [], {}))
      .toMatchObject({ state: 'waiting', label: '受阻', action: '缺少用户回答' })
  })

  it('distinguishes an unclaimed queue from a retry wait', () => {
    const queued = { ...base, state: 'queued' as const, phase: 'queue', active_job: null }
    expect(taskProgress(queued, []).label).toBe('已排队')
    expect(taskProgress({ ...queued, phase: 'pending', active_job: {
      ...base.active_job!, job_state: 'pending', worker_id: null, attempts: 0,
    } }, [])).toMatchObject({ state: 'waiting', label: '待领取', action: '等待节点领取' })
    expect(taskProgress({ ...queued, phase: 'retry', active_job: {
      ...base.active_job!, job_state: 'pending', worker_id: null, attempts: 2,
    } }, [])).toMatchObject({ state: 'waiting', label: '等待重试', action: '等待重试' })
  })

  it('does not turn a historical job or offline detail into live execution', () => {
    const historical = { ...base, state: 'working' as const, phase: 'working',
      active_job: { ...base.active_job!, job_state: 'done', completed_at: '2026-01-01T00:01:00Z' } }
    expect(taskProgress(historical, [event({ kind: 'completed' })])).toMatchObject({ state: 'waiting', label: '等待协调' })
    expect(taskProgress(base, [], { connected: false })).toMatchObject({ state: 'disconnected', label: '已断线' })
    expect(taskProgress(base, [], { detailState: 'failed' })).toMatchObject({ state: 'unavailable', label: '记录读取失败' })
  })

  it('only marks a confirmed current lease as live and does not make the whole strip a live region', () => {
    const html = render(createElement(TaskProgressStrip, { item: base, events: [event()], now: Date.parse('2026-01-01T00:01:05Z') }))
    expect(html).toContain('data-progress-state="running"')
    expect(html).toContain('data-live="true"')
    expect(html).not.toContain('aria-live')
    expect(html).not.toContain('实时')
    const stale = render(createElement(TaskProgressStrip, { item: { ...base, active_job: { ...base.active_job!, job_state: 'done', completed_at: '2026-01-01T00:01:00Z' } }, events: [event({ kind: 'completed' })] }))
    expect(stale).not.toContain('data-live="true"')
    expect(stale).not.toContain('>实时<')
  })
})
