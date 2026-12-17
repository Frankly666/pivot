import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { WorkItemDto } from '../src/contracts/api'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { PriorityPicker, TaskPriorityEditor } from '../src/features/mission/PriorityPicker'
import { createSubmission, sameSubmission, submitWithReconciliation } from '../src/lib/submissions'

function task(id: string, priority = 2, day = 1): WorkItemDto {
  return {
    id, session_id: 'user:primary', state: 'working', plugin: 'x', access: 'readonly', repo: null, priority,
    goal: id, latest_result: null, blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '2026-10-0' + day + 'T12:00:00Z',
  }
}
const save = async () => {}
const card = (item: WorkItemDto, connected = true) =>
  renderToStaticMarkup(<TaskPriorityEditor item={item} connected={connected} save={save} />)

describe('board priorities', () => {
  const items = Object.freeze([task('low', 3, 6), task('b', 1, 2), task('urgent', 0), task('normal', 2, 5), task('a', 1, 2), task('newer', 1, 4)])
  function order(bucket: 'running' | 'attention' | 'completed' | 'archived') {
    const html = renderToStaticMarkup(<MissionBoardColumn section={{ bucket, title: bucket, items }}
      gates={[]} connected onOpenDetail={() => {}} onPriority={save} />)
    return [...html.matchAll(/data-mission-card-id="([^"]+)"/g)].map(m => m[1])
  }
  it('ranks active lanes by priority, most recent update, then stable ID, without mutating input', () => {
    for (const lane of ['running', 'attention'] as const) {
      expect(order(lane)).toEqual(['urgent', 'newer', 'a', 'b', 'normal', 'low'])
    }
  })
  it('keeps terminal lanes in their existing time order', () => {
    for (const lane of ['completed', 'archived'] as const) {
      expect(order(lane)).toEqual(['low', 'normal', 'newer', 'b', 'a', 'urgent'])
    }
  })
  it('does not allow terminal, disconnected or synthetic tasks to submit changes', () => {
    for (const state of ['queued', 'working', 'waiting'] as const) {
      const html = card({ ...task('task', 0), state })
      expect(html).toContain('调整优先级：task')
      expect(html).toContain('value="0" selected=""')
      expect(html).not.toContain('自动')
      expect(html.match(/<option/g)).toHaveLength(4)
    }
    for (const state of ['done', 'failed', 'cancelled'] as const) {
      expect(card({ ...task('task'), state })).not.toContain('<select')
    }
    expect(card(task('session:clarify:gate'))).toBe('')
    expect(card(task('task'), false)).toContain('disabled=""')
  })
  it('offers automatic assignment for new messages only', () => {
    const html = renderToStaticMarkup(<PriorityPicker automatic label="本次任务优先级" onChange={() => {}} />)
    expect(html).toContain('value="" selected=""')
    expect(html.match(/<option/g)).toHaveLength(5)
  })
})

describe('per-message priority contract', () => {
  it('preserves an explicit P0, but never adds a default field or a task follow-up override', () => {
    const selected = createSubmission('核对', null, [], 0)
    const auto = createSubmission('核对', null, [])
    expect(selected.priority).toBe(0)
    expect(auto).not.toHaveProperty('priority')
    expect(createSubmission('核对', 'task', [], 0)).not.toHaveProperty('priority')
    expect(sameSubmission(selected, auto)).toBe(false)
    expect(sameSubmission(selected, createSubmission('核对', null, [], 1))).toBe(false)
    expect(sameSubmission(selected, createSubmission('核对', null, [], 0))).toBe(true)
  })

  it('retains the client ID, choice, model and attachments on reconciled retry', async () => {
    const request = { ...createSubmission('调查', null, ['f1'], 3), worker_model: 'worker-demo' }
    const sendMessage = vi.fn().mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({ status: 'pending' })
    await submitWithReconciliation({ sendMessage, fetchSnapshot: async () => ({ messages: [] }) }, request)
    expect(sendMessage.mock.calls).toEqual([[request], [request]])
    expect(request).toMatchObject({ priority: 3, worker_model: 'worker-demo', attachments: [{ handle: 'f1' }] })
  })
})
