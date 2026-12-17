import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { mount } from './interactionHarness'
import type { CardAction, TaskDetailDto, WorkItemDto } from '../src/contracts/api'
import { researchShortcut, resultAction } from '../src/registry/contributions'
import { createAttempts, ResultAction } from '../src/features/mission/ResultAction'
import { CardActionError, executeCardAction, executeResultAction } from '../src/lib/cardActionRunner'
import { KernelTransport, TransportError } from '../src/lib/transport'

const action: CardAction = {
  kind: 'followup', id: 'followup:dig-deeper:' + 'f'.repeat(64), label: '据此再深挖', tone: 'default',
  confirm: '将基于本次结果新建一个只读研究任务。确认继续？',
}
const task: WorkItemDto = {
  id: 'parent', session_id: 's', plugin: 'research', state: 'done', access: 'readonly', repo: null, priority: 2,
  goal: '校对', latest_result: '已核实', next_action: null, blocker: null, artifacts: [], iteration: 1,
  parent_task_id: null, after_task_id: null, created_at: 'a', updated_at: 'b',
  actions: [{ ...action, id: 'followup:0' }],
}
const detail: TaskDetailDto = { task, result_actions: [action], events: [], gates: [] }
const child: WorkItemDto = { ...task, id: 'child', after_task_id: task.id, state: 'queued', latest_result: null }
const plugin = { name: 'research', version: '1.0.0', access: 'readonly', outputs: ['report'], summary: '', when_to_use: '',
  executor: 'claude-code', requires: [], renderer: 'report' }

describe('trusted contributions', () => {
  it('targets one registered detail only, never ambiguous or writable candidates', () => {
    expect(researchShortcut([plugin])).toMatchObject({ plugin: 'research', slot: 'sidebar.plugins' })
    for (const list of [[], [plugin, plugin], [{ ...plugin, name: 'other' }], [{ ...plugin, access: 'worktree' }]]) {
      expect(researchShortcut(list)).toBeUndefined()
    }
  })
  it('requires the exact current GET detail, separate from legacy numbered actions', () => {
    expect(resultAction(task, detail)).toBe(action)
    expect(resultAction(task, null)).toBeUndefined()
    expect(resultAction(task, { ...detail, result_actions: undefined })).toBeUndefined()
    expect(resultAction(task, { ...detail, result_actions: [action, action] })).toBeUndefined()
    const changes: Partial<WorkItemDto>[] = [{ state: 'working' }, { state: 'cancelled' }, { access: 'external' },
      { session_id: 'other' }, { id: 'other' }, { iteration: 2 }, { plugin: 'other' }, { updated_at: 'c' }]
    for (const patch of changes) {
      expect(resultAction({ ...task, ...patch }, detail)).toBeUndefined()
      expect(resultAction(task, { ...detail, task: { ...task, ...patch } })).toBeUndefined()
    }
  })
  it('does not treat unsupported actions as free-form messages or arbitrary commands', async () => {
    const t = { sendMessage: vi.fn(), runTaskAction: vi.fn(), cancelWorkItem: vi.fn() }
    const transport = t as unknown as KernelTransport
    for (const patch of [{ id: 'followup:0' }, { id: 'followup:new' }, { id: action.id + 'a' }, { href: '/ignored' },
      { kind: 'link' as const }, { confirm: '' }, { label: '设置' }]) {
      const candidate = { ...action, ...patch }
      const changed = { ...detail, result_actions: [candidate] }
      await expect(executeResultAction(transport, task, changed, candidate.id, 'cmd')).rejects.toBeInstanceOf(CardActionError)
    }
    for (const id of [action.id, 'followup:new']) {
      await expect(executeCardAction(transport, { action: { ...action, id }, commandId: 'x',
        context: { taskId: task.id, gateId: null } })).rejects.toBeInstanceOf(CardActionError)
    }
    for (const mock of Object.values(t)) expect(mock).not.toHaveBeenCalled()
  })
  it('posts only the stable action and command id and requires the correct session and parent receipt', async () => {
    const api = new KernelTransport('/api/v1')
    const post = vi.fn(async (_url: string, _init: RequestInit) => new Response(JSON.stringify({ task, created_task: child })))
    vi.stubGlobal('fetch', post)
    try {
      expect(await executeResultAction(api, task, detail, action.id, 'cmd')).toEqual(child)
      expect(post).toHaveBeenCalledExactlyOnceWith('/api/v1/user/tasks/parent/actions/' + encodeURIComponent(action.id),
        expect.objectContaining({ method: 'POST', mode: 'same-origin', redirect: 'error', body: '{"command_id":"cmd"}' }))
    } finally { vi.unstubAllGlobals() }
    for (const created of [undefined, { ...child, after_task_id: 'other' }, { ...child, session_id: 'other' },
      { ...child, access: 'external' }, { ...child, plugin: 'other' }, { ...child, id: task.id }]) {
      const fake = { runTaskAction: async () => ({ task, created_task: created }) } as unknown as KernelTransport
      await expect(executeResultAction(fake, task, detail, action.id, 'cmd')).rejects.toBeInstanceOf(CardActionError)
    }
  })
})

describe('dialogue result slot', () => {
  const props = () => ({ item: task, detail, action, attempts: createAttempts(), connected: true,
    run: vi.fn(async (_parent: WorkItemDto, _detail: TaskDetailDto, _id: string, _cmd: string) => child),
    onRefresh: vi.fn(), onOpen: vi.fn() })
  it('does not dispatch on view or first click, dedupes confirmed presses and reuses the failed id across reopen', async () => {
    const ui = props()
    ui.run.mockRejectedValueOnce(new TransportError('offline', 503))
    const mounted = await mount(<ResultAction {...ui} />)
    try {
      await act(async () => { mounted.host.querySelector('button')!.dispatch('click') })
      expect(ui.run).not.toHaveBeenCalled()
      await act(async () => {
        const confirm = mounted.host.querySelector('[data-result-confirm]')!
        confirm.dispatch('click')
        confirm.dispatch('click')
      })
      expect(ui.run).toHaveBeenCalledTimes(1)
      expect(mounted.host.querySelector('[data-result-open]')).toBeNull()
    } finally { mounted.unmount() }
    const next = await mount(<ResultAction {...ui} />)
    try {
      await act(async () => { next.host.querySelector('[data-result-retry]')!.dispatch('click') })
      expect(ui.run).toHaveBeenCalledTimes(2)
      expect(ui.run.mock.calls[1]).toEqual(ui.run.mock.calls[0])
      expect(ui.onOpen).not.toHaveBeenCalled()
      await act(async () => { next.host.querySelector('[data-result-open]')!.dispatch('click') })
      expect(ui.onOpen).toHaveBeenCalledExactlyOnceWith(child)
      expect(next.host.textContent).not.toContain('已完成')
    } finally { next.unmount() }
  })
  it('disables writes offline and only allows refreshing a stale projection', async () => {
    const ui = props()
    ui.run.mockRejectedValueOnce(new TransportError('expired', 409))
    const { host, unmount, rerender } = await mount(<ResultAction {...ui} connected={false} />, { settle: false })
    try {
      await act(async () => { host.querySelector('button')!.dispatch('click') })
      expect(ui.run).not.toHaveBeenCalled()
      await rerender(<ResultAction {...ui} />)
      await act(async () => { host.querySelector('button')!.dispatch('click') })
      await act(async () => { host.querySelector('[data-result-confirm]')!.dispatch('click') })
      expect(host.textContent).toContain('刷新详情')
      await act(async () => { host.querySelector('button')!.dispatch('click') })
      expect(ui.onRefresh).toHaveBeenCalledOnce()
      expect(ui.run).toHaveBeenCalledOnce()
    } finally { unmount() }
  })
})
