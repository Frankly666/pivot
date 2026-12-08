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

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')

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
    expect(html).toContain('离开')
    expect(html).toContain('data-takeover-chooser')
    expect((html.match(/class="takeover__choice"/g) ?? []).length).toBe(2)
    expect(html).toContain('claude-code · worker-1 · leased · 第 1 轮')
    expect(html).not.toContain('card-sheet')
  })
  it('uses a large panel in the appended CSS section, not a 320×240 overlay', () => {
    expect(css).toContain('/* ───── walker-takeover phase1')
    expect(css).toContain('.takeover__terminal')
    expect(css).toContain('min-height: 220px')
    expect(css).toContain('.takeover__chooser {')
  })
})

describe('phase1 fix: honest reason + 60s reconnect surface', () => {
  it('shows the ledger reason in the single-walker empty state', () => {
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [{ ...walker(1), takeover_ready: false, reason: '该执行机尚未启用交互接管' }],
      transport, onClose: () => undefined,
    }))
    expect(html).toContain('该执行机尚未启用交互接管')
    expect(html).toContain('该任务暂无可接管的工作机')
    expect(html).not.toContain('data-takeover-chooser')
  })
  it('keeps the bypass PTY copy and Leave wording for the reconnect window', () => {
    const xterm = readFileSync(new URL('../src/features/mission/XtermHost.tsx', import.meta.url), 'utf8')
    expect(xterm).toContain('RECONNECT_WINDOW_MS = 60_000')
    expect(xterm).toContain('transport.openTerminal(taskId, target, current.terminal_id)')
    expect(xterm).toContain('if (sessionRef) sessionRef.current = fresh')
    expect(xterm).toContain('realExit = true')
    expect(xterm).toContain('activeRef !== undefined && !activeRef.current')
    expect(xterm).toContain('连接中断，正在重连…')
    const transportSrc = readFileSync(new URL('../src/lib/transport.ts', import.meta.url), 'utf8')
    expect(transportSrc).toContain('...(reissue ? { reissue } : {})')
    const panel = readFileSync(new URL('../src/features/mission/TakeoverPanel.tsx', import.meta.url), 'utf8')
    expect(panel).toContain('HONEST_COPY')
    expect(panel).toContain('离开')
    expect(panel).toContain('sessionRef={sessionRef} activeRef={activeRef}')
  })
})
