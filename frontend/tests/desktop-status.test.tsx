import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { WorkerNodeDto } from '../src/contracts/api'
import {
  DesktopStatusBar, onlineReadyAgents, onlineWorkerCount, summarizeWorkers, workerHeartbeatCount,
  workerReadinessDetail, workerReadinessLabel, workerReadinessTone,
} from '../src/features/shell/DesktopStatusBar'
import { INITIAL_STATE } from '../src/lib/store'

const connected = { connected: true, paused: false }
const now = Date.parse('2026-12-19T12:00:00Z')
const worker: WorkerNodeDto = {
  id: 'node', name: 'Node', capacity: 1, revoked: false, paused: false,
  last_seen_at: new Date(now - 90_000).toISOString(),
  labels: { coordinator_v1: true, 'executor:codex': '1.0' },
}

describe('desktop status bar', () => {
  it('counts recent coordinator reports and checks supported adapters in cloud mode', () => {
    const workers = [
      worker, { ...worker, paused: true }, { ...worker, revoked: true },
      { ...worker, last_seen_at: null }, { ...worker, last_seen_at: new Date(now + 1).toISOString() },
      { ...worker, labels: { 'executor:codex': true } },
      { ...worker, labels: { coordinator_v1: true, 'executor:codex': 'missing' } },
    ]
    expect(onlineWorkerCount(workers, now, false)).toBe(2)
    expect(onlineWorkerCount(workers, now, true)).toBe(1)
    expect(onlineWorkerCount([worker], now + 1, false)).toBe(0)
  })

  it('keeps heartbeat observations separate from readiness for 0.0.6 workers without coordinator_v1', () => {
    const heartbeatOnly: WorkerNodeDto = {
      ...worker,
      id: 'legacy',
      last_seen_at: new Date(now - 10_000).toISOString(),
      labels: { 'executor:codex': '1.0' },
    }
    const workers = [
      heartbeatOnly,
      { ...heartbeatOnly, id: 'revoked', revoked: true },
      { ...heartbeatOnly, id: 'stale', last_seen_at: new Date(now - 91_000).toISOString() },
      { ...heartbeatOnly, id: 'future', last_seen_at: new Date(now + 1).toISOString() },
      { ...heartbeatOnly, id: 'missing-time', last_seen_at: null },
    ]
    expect(onlineWorkerCount([heartbeatOnly], now, false)).toBe(0)
    expect(workerHeartbeatCount(workers, now)).toBe(1)

    const summary = summarizeWorkers(0, 1, 1)
    expect(workerReadinessLabel(summary)).toBe('0 / 1 个节点就绪')
    expect(workerReadinessTone(summary)).toBe('wait')
    expect(workerReadinessDetail(summary)).toContain('心跳')
    expect(workerReadinessDetail(summary)).toContain('尚未就绪')

    const noHeartbeat = summarizeWorkers(0, 1, 0)
    expect(workerReadinessLabel(noHeartbeat)).toBe('0 / 1 个节点就绪')
    expect(workerReadinessTone(noHeartbeat)).toBe('danger')
    expect(workerReadinessDetail(noHeartbeat)).toContain('未收到心跳')
  })

  it('hides cached readings until a snapshot is current', () => {
    for (const [view, label] of [
      [INITIAL_STATE, '正在连接'],
      [{ ...connected, activityResyncing: true }, '正在同步'],
      [{ ...connected, connected: false, activityResyncing: true, paused: true }, '连接已断开'],
    ] as const) {
      const html = renderToStaticMarkup(<DesktopStatusBar view={view} onlineWorkers={1} model="old/model" />)
      expect(html).toContain(label)
      expect(html).not.toMatch(/Worker|old\/model|暂停接收/)
    }
  })

  it('distinguishes missing data, zero workers, unset models and paused scheduling', () => {
    const unknown = renderToStaticMarkup(<DesktopStatusBar view={connected} />)
    expect(unknown).toContain('Worker 状态未知')
    expect(unknown).toContain('暂不可用')
    expect(unknown).not.toMatch(/0 个 Worker|未设置/)
    const empty = renderToStaticMarkup(<DesktopStatusBar view={{ ...connected, paused: true }} onlineWorkers={0} model={null} />)
    for (const label of ['已连接', '已暂停接收新任务', '暂无执行节点', '未设置']) expect(empty).toContain(label)
  })

  it('shows zero-ready nodes with a visible view entry instead of claiming the node is offline', () => {
    const html = renderToStaticMarkup(<DesktopStatusBar view={connected}
      onlineWorkers={0} workerTotal={1} workerHeartbeat={1} model="provider/default-model" onOpenSettingsPane={() => undefined} />)
    expect(html).toContain('0 / 1 个节点就绪')
    expect(html).toContain('查看')
    expect(html).toContain('心跳上报')
    expect(html).not.toContain('0 个 Worker 在线')
    const noHeartbeat = renderToStaticMarkup(<DesktopStatusBar view={connected}
      onlineWorkers={0} workerTotal={1} workerHeartbeat={0} model="provider/default-model" onOpenSettingsPane={() => undefined} />)
    expect(noHeartbeat).toContain('0 / 1 个节点就绪')
    expect(noHeartbeat).toContain('未收到心跳上报')
    expect(noHeartbeat).not.toContain('心跳上报，但')
  })

  it('routes both shortcuts to executor settings and keeps readouts static in settings', async () => {
    const { mount, fire } = await import('./interactionHarness')
    const open = vi.fn()
    const props = { view: connected, onlineWorkers: 2, workerTotal: 3, workerHeartbeat: 3, model: 'provider/default-model' }
    const { host, rerender, unmount } = await mount(<DesktopStatusBar {...props} onOpenSettingsPane={open} />, { settle: false })
    try {
      const buttons = host.querySelectorAll('button')
      expect(buttons).toHaveLength(2)
      expect(buttons[0].textContent).toContain('2 / 3 个节点就绪')
      expect(buttons[0].textContent).toContain('查看')
      expect(buttons[1].textContent).toContain('主脑默认模型')
      expect(buttons[1].textContent).toContain(props.model)
      expect(host.textContent).not.toMatch(/额度|用量|更新/)
      for (const button of buttons) await fire(button, 'click')
      expect(open.mock.calls).toEqual([['executors'], ['executors']])
      await rerender(<DesktopStatusBar {...props} />)
      expect(host.querySelector('button')).toBeNull()
      expect(host.textContent).toContain(props.model)
    } finally { unmount() }
  })

  it('shows ready agents count when readyAgents is provided and keeps priority order', () => {
    const multi: WorkerNodeDto = {
      ...worker,
      id: 'cvm',
      last_seen_at: new Date(now - 5_000).toISOString(),
      labels: { coordinator_v1: true, 'executor:gemini': '0.74.1', 'executor:codex': '0.180.0', 'executor:claude-code': '2.1.358' },
    }
    const agents = onlineReadyAgents([multi], now)
    expect(agents).toEqual(['claude-code', 'codex', 'gemini'])
    const html = renderToStaticMarkup(
      <DesktopStatusBar view={connected} onlineWorkers={1} workerTotal={1} workerHeartbeat={1} readyAgents={agents} model="workbuddy/hy4.1-flash" />,
    )
    expect(html).toContain('3 个 Agent 就绪 · 1 台主机')
    expect(html).not.toContain('1 / 1 个节点就绪')
  })
})
