import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { mount } from './interactionHarness'
import type { TaskEventDto, WalkerDto, WorkItemDto } from '../src/contracts/api'
import { TakeoverPanel } from '../src/features/mission/TakeoverPanel'
import { TaskPanel } from '../src/features/mission/TaskPanel'
import { terminalTarget, workerActivity, workerKey } from '../src/features/mission/terminalTarget'
import { TransportError, type KernelTransport } from '../src/lib/transport'

const task: WorkItemDto = {
  id: 't', session_id: 's', state: 'done', goal: '测试', plugin: 'sample', access: 'worktree', priority: 2,
  repo: null, iteration: 2, latest_result: null, next_action: null, blocker: null, artifacts: [],
  parent_task_id: null, after_task_id: null, created_at: '', updated_at: '',
}
const worker: WalkerDto = {
  job_id: 'job', worker_id: 'wrk_1', worker_name: '测试节点', executor: 'claude-code',
  state: 'done', iteration: 2, access: 'worktree', readonly_only: false, takeover_ready: true,
  workspace_path: '/example',
}
const render = (transport: Partial<KernelTransport>, visible = true) =>
  <TakeoverPanel item={task} walkers={[worker]} visible={visible} transport={transport as KernelTransport} onClose={vi.fn()} />

describe('task-bound terminal actions', () => {
  it('offers native conversation recovery only for the current eligible completed Claude job', () => {
    expect(terminalTarget(task, worker, 'resume')).toEqual({ mode: 'resume', job_id: 'job', worker_id: 'wrk_1' })
    const invalid: Partial<WalkerDto>[] = [
      { executor: 'codex' }, { executor: '' }, { worker_id: null }, { job_id: '' }, { iteration: 1 },
      { state: 'leased' }, { state: 'blocked' }, { state: 'cancelled' }, { state: 'failed' },
      { access: 'readonly' }, { access: 'external' }, { readonly_only: true }, { takeover_ready: false },
    ]
    for (const patch of invalid) expect(terminalTarget(task, { ...worker, ...patch }, 'resume')).toBeNull()
    expect(terminalTarget({ ...task, state: 'cancelled' }, worker, 'resume')).toBeNull()
    expect(terminalTarget({ ...task, access: 'readonly' }, worker, 'resume')).toBeNull()
  })

  it('keeps workspace actions explicit and never turns a failed resume into view or pause', () => {
    expect(terminalTarget(task, worker, 'pause')).toBeNull()
    const running = { ...worker, state: 'leased' }
    expect(terminalTarget(task, running, 'view')?.mode).toBe('view')
    expect(terminalTarget(task, running, 'pause')?.mode).toBe('pause')
    expect(terminalTarget(task, running, 'resume')).toBeNull()
    expect(terminalTarget(task, { ...running, readonly_only: true }, 'view')).toBeNull()
    expect(workerKey(worker)).not.toBe(workerKey({ ...worker, worker_id: 'wrk_2' }))
  })

  it('shows only events for the chosen job, excluding heartbeats and other workers', () => {
    const event: TaskEventDto = { id: 'e', job_id: 'job', actor: 'wrk_1', kind: 'progress', summary: '记录', occurred_at: '' }
    expect(workerActivity([
      event, { ...event, actor: 'wrk_2' }, { ...event, kind: 'heartbeat' },
      { ...event, job_id: undefined }, { ...event, job_id: 'other' },
    ], worker)).toEqual([event])
  })

  it('makes no automatic connection and revalidates the same target on an explicit click', async () => {
    const openTerminal = vi.fn()
    const fetchWalkers = vi.fn(async () => [{ ...worker, worker_id: 'wrk_2' }])
    const { host, unmount } = await mount(render({ openTerminal, fetchWalkers }))
    try {
      expect(fetchWalkers).not.toHaveBeenCalled()
      expect(openTerminal).not.toHaveBeenCalled()
      await act(async () => { host.querySelector('[data-terminal-action="resume"]')!.dispatch('click') })
      expect(fetchWalkers).toHaveBeenCalledWith('t')
      expect(openTerminal).not.toHaveBeenCalled()
      expect(host.textContent).toContain('工作机或作业状态已变化')
    } finally { unmount() }
  })

  it('requests only the exact mode/worker/job, suppresses double clicks and shows a rejected recovery', async () => {
    const openTerminal = vi.fn().mockRejectedValue(new TransportError('原会话已结束', 409))
    const { host, unmount } = await mount(render({ openTerminal, fetchWalkers: async () => [worker] }))
    try {
      await act(async () => {
        const button = host.querySelector('[data-terminal-action="resume"]')!
        button.dispatch('click')
        button.dispatch('click')
      })
      expect(openTerminal).toHaveBeenCalledExactlyOnceWith('t', { mode: 'resume', job_id: 'job', worker_id: 'wrk_1' })
      expect(host.textContent).toContain('原会话已结束')
    } finally { unmount() }
  })

  it('drops an unconfirmed request when the reader has left the terminal before preflight finished', async () => {
    let resolve!: (rows: WalkerDto[]) => void
    const openTerminal = vi.fn()
    const api = { openTerminal, fetchWalkers: () => new Promise<WalkerDto[]>(done => { resolve = done }) }
    const { host, rerender, unmount } = await mount(render(api), { settle: false })
    try {
      await act(async () => { host.querySelector('[data-terminal-action="resume"]')!.dispatch('click') })
      await rerender(render(api, false))
      await act(async () => resolve([worker]))
      expect(openTerminal).not.toHaveBeenCalled()
    } finally { unmount() }
  })

  it('closes a ticket issued after the user left and never attaches the socket', async () => {
    let release!: () => void
    const wait = new Promise<void>(resolve => { release = resolve })
    const terminalSocket = vi.fn(), closeTerminal = vi.fn(async () => undefined)
    const api = {
      terminalSocket, closeTerminal, fetchWalkers: async () => [worker],
      openTerminal: async () => { await wait; return { terminal_id: 't1', ws_url: '', expires_at: '' } },
    }
    const { host, rerender, unmount } = await mount(render(api), { settle: false })
    try {
      await act(async () => { host.querySelector('[data-terminal-action="resume"]')!.dispatch('click') })
      await rerender(render(api, false))
      await act(async () => release())
      expect(closeTerminal).toHaveBeenCalledExactlyOnceWith('t1')
      expect(terminalSocket).not.toHaveBeenCalled()
    } finally { unmount() }
  })

  it('treats 404 from fetchWalkers as calm unavailable state instead of an alert error', async () => {
    const api404 = { fetchWalkers: vi.fn().mockRejectedValue(new TransportError('终端未启用', 404)) }
    const { host: h404, unmount: u404 } = await mount(
      <TaskPanel item={task} events={[]} workers={[]} connected sidePane="terminal" onSidePane={vi.fn()}
        transport={api404 as unknown as KernelTransport} onClose={vi.fn()}><p>对话</p></TaskPanel>,
    )
    try {
      expect(h404.textContent).not.toContain('节点状态读取失败')
      expect(h404.querySelector('[role="alert"]')).toBeNull()
      expect(h404.textContent).not.toContain('重试')
    } finally { u404() }

    const { host: hPanel, unmount: uPanel } = await mount(
      <TakeoverPanel item={task} walkers={[]} unavailable="当前环境未启用在线终端"
        transport={api404 as unknown as KernelTransport} onRefresh={vi.fn()} onClose={vi.fn()} />,
    )
    try {
      expect(hPanel.textContent).toContain('当前环境未启用在线终端')
      expect(hPanel.querySelector('[role="alert"]')).toBeNull()
      expect(hPanel.textContent).not.toContain('刷新')
      expect(hPanel.textContent).not.toContain('该任务暂无可接管的工作机')
    } finally { uPanel() }

    const api500 = { fetchWalkers: vi.fn().mockRejectedValue(new TransportError('boom', 500)) }
    const { host: h500, unmount: u500 } = await mount(
      <TaskPanel item={task} events={[]} workers={[]} connected sidePane="terminal" onSidePane={vi.fn()}
        transport={api500 as unknown as KernelTransport} onClose={vi.fn()}><p>对话</p></TaskPanel>,
    )
    try {
      expect(h500.querySelector('[role="alert"]')?.textContent).toContain('节点状态读取失败')
      expect(h500.textContent).toContain('重试')
    } finally { u500() }
  })

  it('does not refetch walkers on updated_at ticks or flash loading chrome once loaded', async () => {
    const readonlyWorker: WalkerDto = { ...worker, state: 'leased', access: 'readonly', readonly_only: true, shell_ready: false, resume_ready: false }
    const fetchWalkers = vi.fn().mockResolvedValue([readonlyWorker])
    const transport = { fetchWalkers } as unknown as KernelTransport
    const renderPanel = (updatedAt: string, state: WorkItemDto['state'] = 'working') => (
      <TaskPanel item={{ ...task, state, updated_at: updatedAt }} events={[]} workers={[]} connected sidePane="terminal"
        onSidePane={vi.fn()} transport={transport} onClose={vi.fn()}><p>对话</p></TaskPanel>
    )
    const { host, rerender, unmount } = await mount(renderPanel('2026-12-21T00:00:01Z'))
    try {
      expect(fetchWalkers).toHaveBeenCalledTimes(1)
      await rerender(renderPanel('2026-12-21T00:00:05Z'))
      expect(fetchWalkers).toHaveBeenCalledTimes(1)
      await rerender(renderPanel('2026-12-21T00:00:10Z', 'done'))
      expect(fetchWalkers).toHaveBeenCalledTimes(2)
      expect(host.textContent).not.toContain('刷新中…')
    } finally { unmount() }

    const { host: hKeep, unmount: uKeep } = await mount(
      <TakeoverPanel item={{ ...task, state: 'working' }} walkers={[readonlyWorker]} loading
        transport={{ fetchWalkers } as unknown as KernelTransport} onClose={vi.fn()} />,
    )
    try {
      expect(hKeep.textContent).not.toContain('刷新中…')
      expect(hKeep.textContent).not.toContain('该任务暂无可接管的工作机')
      expect(hKeep.textContent).toContain('运行中 · 仅查看记录')
      expect(hKeep.textContent).not.toContain('不具备工作区交互权限')
    } finally { uKeep() }
  })

  it('refreshes walkers on job completion events without refetching on progress ticks', async () => {
    const fetchWalkers = vi.fn().mockResolvedValue([worker])
    const transport = { fetchWalkers } as unknown as KernelTransport
    const renderPanel = (events: TaskEventDto[]) => (
      <TaskPanel item={task} events={events} workers={[]} connected sidePane="terminal"
        onSidePane={vi.fn()} transport={transport} onClose={vi.fn()}><p>对话</p></TaskPanel>
    )
    const { rerender, unmount } = await mount(renderPanel([]))
    try {
      expect(fetchWalkers).toHaveBeenCalledTimes(1)
      await rerender(renderPanel([{ id: 'e1', kind: 'progress', actor: 'wrk_1', summary: '读取', occurred_at: '' }]))
      expect(fetchWalkers).toHaveBeenCalledTimes(1)
      await rerender(renderPanel([
        { id: 'e1', kind: 'progress', actor: 'wrk_1', summary: '读取', occurred_at: '' },
        { id: 'e2', kind: 'completed', actor: 'wrk_1', summary: '完成', occurred_at: '' },
      ]))
      expect(fetchWalkers).toHaveBeenCalledTimes(2)
    } finally { unmount() }
  })

  it('lets users return to the session list or explicitly close an open terminal', async () => {
    const closeTerminal = vi.fn(async () => undefined)
    const onClose = vi.fn()
    const onRefresh = vi.fn()
    const api = {
      fetchWalkers: async () => [worker],
      openTerminal: async () => ({ terminal_id: 'trm_1', ws_url: '', expires_at: '' }),
      closeTerminal,
      terminalSocket: () => null,
    } as unknown as KernelTransport
    const { host, unmount } = await mount(
      <TakeoverPanel item={task} walkers={[worker]} visible transport={api} onRefresh={onRefresh} onClose={onClose} />,
    )
    try {
      await act(async () => { host.querySelector('[data-terminal-action="resume"]')!.dispatch('click') })
      expect(host.textContent).toContain('返回列表')
      expect(host.textContent).toContain('关闭终端')
      expect(host.textContent).not.toContain('断开')
      await act(async () => { host.querySelector('.terminal-back')!.dispatch('click') })
      expect(closeTerminal).toHaveBeenCalledExactlyOnceWith('trm_1')
      expect(onRefresh).toHaveBeenCalledTimes(1)
      expect(onClose).not.toHaveBeenCalled()
      expect(host.querySelector('.terminal-chooser')).not.toBeNull()
      await act(async () => { host.querySelector('.terminal-leave')!.dispatch('click') })
      expect(onClose).toHaveBeenCalledTimes(1)
    } finally { unmount() }
  })
})
