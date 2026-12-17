import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { MissionCard } from '../src/features/mission/MissionCard'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { KernelTransport } from '../src/lib/transport'
import { TakeoverPanel } from '../src/features/mission/TakeoverPanel'
import type { WalkerDto, WorkItemDto } from '../src/contracts/api'

const css = readFileSync(new URL('../src/features/mission/terminal.css', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null,
    priority: 2, goal: '核查卡片状态', latest_result: null, blocker: null, next_action: null, artifacts: [],
    iteration: 1, parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
function walker(n: number): WalkerDto {
  return { job_id: `job_${n}`, worker_id: `wrk_${n}`, worker_name: `worker-${n}`, executor: 'claude-code',
    state: 'leased', iteration: n, access: 'readonly', readonly_only: true, takeover_ready: true }
}
const transport = { closeTerminal: async () => undefined, openTerminal: async () => ({ terminal_id: 't', ws_url: '', expires_at: '' }), terminalSocket: () => null } as never

const card = () => renderToStaticMarkup(createElement(MissionCard, {
  item: item(), gates: [], connected: true, onOpenDetail: () => undefined,
}))
const peek = (onEnterWalker: (i: WorkItemDto) => void = () => undefined) => renderToStaticMarkup(createElement(MissionTaskModal, {
  variant: 'peek', item: item(), gates: [], connected: true, onClose: () => undefined,
  onContinue: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  transport: new KernelTransport('/api/v1'), tasks: [], preferences: {}, activeTurnId: null, activeTurnStatus: null,
  dispatchedTurnId: null, onConfigureModel: () => undefined, onRunAction: () => undefined, onEnterWalker,
}))

describe('SA-38 · card is an info shell; walker jump + actions live in the peek', () => {
  it('has 「进入工作机…」 in the peek action strip, never on the card', () => {
    const html = peek()
    expect(html).toContain('进入工作机…')
    expect(html).toContain('data-mission-walker-jump')
    expect(html).toContain('data-peek-kernel-actions')
    expect(html).toContain('title="打开与该任务相同工作区的交互会话"')
    const face = card()
    expect(face).not.toContain('进入工作机')
    expect(face).not.toContain('data-mission-walker-jump')
    expect(face).not.toContain('card__input-capsule')
    expect(face).not.toContain('card__entry')
    expect(face).toContain('card__goal')
    for (const word of ['批准执行', '采纳', '确认批准', '驳回', '返工', 'decision-bar', 'card-action--primary']) expect(face).not.toContain(word)
  })
  it('never claims a live -p attach', () => {
    expect(card()).not.toContain('已附加')
    expect(card()).not.toContain('attach')
  })
})

describe('takeover panel is a main-area surface with a walker chooser', () => {
  it('shows the honest copy and one choice per walker when length > 1', () => {
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [walker(1), walker(2)], transport, onClose: () => undefined,
    }))
    expect(html).toContain('data-takeover-panel')
    expect(html).toContain('打开与该任务相同工作区的交互会话')
    expect(html).toContain('返回')
    expect(html).toContain('选择执行节点')
    expect((html.match(/type="radio"/g) ?? []).length).toBe(2)
    expect(html).toContain('worker-1')
    expect(html).toContain('Claude Code · 第 1 轮 · 执行中')
    expect(html).toContain('当前命令行不支持实时接入')
    expect(html).not.toContain('data-takeover-terminal')
  })
  it('fills the tab with the terminal and keeps a padded fit surface', () => {
    expect(css).toContain('.terminal-view')
    expect(css).toContain('min-height: 0; flex: 1')
    expect(css).toContain('.terminal-pad')
    expect(css).toContain('padding: 12px')
  })
})

describe('bypass session lifecycle', () => {
  it('shows the ledger reason in the single-walker empty state', () => {
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [{ ...walker(1), takeover_ready: false, reason: '该执行机尚未启用交互接管' }],
      transport, onClose: () => undefined,
    }))
    expect(html).toContain('该执行机尚未启用交互接管')
    expect(html).toContain('该任务暂无可接管的工作机')
    expect(html).not.toContain('data-takeover-chooser')
  })
  it('reissues the current terminal with bounded retries and stops after close', () => {
    const source = readFileSync(new URL('../src/features/mission/XtermHost.tsx', import.meta.url), 'utf8')
    expect(source).toContain('transport.openTerminal(taskId, target, ticket.terminal_id)')
    expect(source).toContain('sessionRef.current = next')
    expect(source).toContain('disposed || exited')
    expect(source).toContain('retry >= 3')
    expect(source).toContain('window.clearTimeout(timer)')
    expect(source).toContain('onContextLoss')
    const panel = readFileSync(new URL('../src/features/mission/TakeoverPanel.tsx', import.meta.url), 'utf8')
    expect(panel).toContain('transport.closeTerminal(opened.terminal_id)')
    expect(panel).toContain('transport.closeTerminal(active.terminal_id)')
  })
})
