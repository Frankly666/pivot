import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { WorkerNodeDto } from '../src/contracts/api'
import { DesktopStatusBar, onlineWorkerCount } from '../src/features/shell/DesktopStatusBar'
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
    for (const label of ['已连接', '已暂停接收新任务', '0 个 Worker 在线', '未设置']) expect(empty).toContain(label)
  })

  it('routes both shortcuts to executor settings and keeps readouts static in settings', async () => {
    const { mount, fire } = await import('./interactionHarness')
    const open = vi.fn()
    const props = { view: connected, onlineWorkers: 2, model: 'provider/default-model' }
    const { host, rerender, unmount } = await mount(<DesktopStatusBar {...props} onOpenSettingsPane={open} />, { settle: false })
    try {
      const buttons = host.querySelectorAll('button')
      expect(buttons).toHaveLength(2)
      expect(buttons[0].textContent).toContain('2 个 Worker 在线')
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
})
