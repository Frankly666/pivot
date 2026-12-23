import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { MissionCard } from '../src/features/mission/MissionCard'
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

describe('SA-38 · card is an info shell; walker jump + actions live in the peek', () => {
  it('keeps walker jump and decision actions off the card face', () => {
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
  it('shows clean agent session cards with inline actions and no radio rings', () => {
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [walker(1), walker(2)], transport, onClose: () => undefined,
    }))
    expect(html).toContain('data-takeover-panel')
    expect(html).toContain('打开与该任务相同工作区的交互会话')
    expect(html).toContain('返回')
    expect(html).toContain('选择执行节点')
    expect(html).not.toContain('type="radio"')
    expect(html).toContain('worker-1')
    expect(html).toContain('第 1 轮 · 执行中')
    expect(html).not.toContain('Claude Code ·')
    expect(html).toContain('aria-label="Claude Code"')
    expect(html).toContain('当前命令行不支持实时接入，这里展示实时执行记录。')
    expect(html).not.toContain('data-takeover-terminal')
  })
  it('hides default worker-local label for a single machine and marks offline sessions', () => {
    const local: WalkerDto = {
      ...walker(1), worker_id: 'wrk_local', worker_name: 'worker-local',
      role_label: '分析状态展示', state: 'done', workspace_path: '/tmp/ws', takeover_ready: false, reason: '执行节点离线',
    }
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [local], transport, onClose: () => undefined,
    }))
    expect(html).toContain('分析状态展示')
    expect(html).toContain('第 1 轮 · 已结束')
    expect(html).not.toContain('worker-local')
    expect(html).not.toContain('Claude Code ·')
    expect(html).toContain('>离线<')
  })
  it('scopes header button title flex rule to direct children so action buttons stay crisp', () => {
    expect(css).toContain('.worker-shell > header > button[title]')
    expect(css).not.toContain('.worker-shell > header button[title]')
  })
  it('shows only real agent sessions and hides unstarted failed or dead retries', () => {
    const first: WalkerDto = {
      ...walker(1), job_id: 'job_abc12345', role_label: '定位翻卡组件', state: 'done',
      goal_hint: '定位收集卡翻转组件源码',
    }
    const second: WalkerDto = {
      ...walker(2), job_id: 'job_def67890', role_label: '核查版本限制', state: 'done',
      parent_job_ids: ['job_abc12345'],
    }
    const unstarted: WalkerDto = {
      ...walker(3), job_id: 'job_fail1234', role_label: '汇总报告', state: 'failed',
      takeover_ready: false, workspace_path: null, reason: '该作业未启动，无工作区会话可接管',
    }
    const stale: WalkerDto = {
      ...walker(4), job_id: 'job_old99999', role_label: '旧版排查', state: 'dead',
    }
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [first, second, unstarted, stale], transport, onClose: () => undefined,
    }))
    expect(html).toContain('定位翻卡组件')
    expect(html).toContain('核查版本限制')
    expect(html).toContain('接力自：定位翻卡组件')
    expect(html).toContain('定位收集卡翻转组件源码')
    expect(html).not.toContain('汇总报告')
    expect(html).not.toContain('旧版排查')
    expect(html).toContain('已隐藏 2 条未启动或已替代记录，详情见流程线')
  })
  it('fills the tab with the terminal and keeps a padded fit surface', () => {
    expect(css).toContain('.terminal-view')
    expect(css).toContain('min-height: 0; flex: 1')
    expect(css).toContain('.terminal-pad')
    expect(css).toContain('padding: 12px')
  })
})

describe('bypass session lifecycle', () => {
  it('shows the calm empty state with the ledger reason when no session started', () => {
    const html = renderToStaticMarkup(createElement(TakeoverPanel, {
      item: item(), walkers: [{ ...walker(1), state: 'failed', workspace_path: null, takeover_ready: false, reason: '该作业未启动，无工作区会话可接管' }],
      transport, onClose: () => undefined,
    }))
    expect(html).toContain('该作业未启动，无工作区会话可接管')
    expect(html).toContain('暂无运行中或已启动的 Agent 会话')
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
