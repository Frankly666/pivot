import { act, createElement, type ComponentType } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { isRestrictedCloud } from '../src/lib/cloud'
import { KernelTransport } from '../src/lib/transport'
import { INITIAL_STATE } from '../src/lib/store'
import type { ScreenProps } from '../src/registry/types'
import { IntranetAgentHub } from '../src/features/settings/IntranetAgentHub'
import { ToolRunsRow } from '../src/plugins/daily/DailyToolCards'
import { DailyTurnView, groupDailyThreads } from '../src/plugins/daily/DailyTurnView'
import { DailyHistorySidebar, formatThreadTime } from '../src/plugins/daily/DailyHistorySidebar'
import { getSlashOptions } from '../src/features/mission/ComposerSlashMenu'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { PageHeader, WorkPanel } from '../src/features/shell/MulticaChrome'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { fire, mount } from './interactionHarness'

const { default: Daily } = await import('../src/plugins/daily/Daily')

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 25))
  })
}

class FakeEventSource {
  static last: FakeEventSource | null = null
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(public url: string) {
    FakeEventSource.last = this
  }
  addEventListener() {}
  close() {}
}

function stubIntranetMeta() {
  const real = document.querySelector.bind(document)
  return vi.spyOn(document, 'querySelector').mockImplementation((selector: string) => {
    if (selector === 'meta[name="pivot-cloud"][content="1"]') return {} as Element
    if (selector === 'meta[name="pivot-intranet-http"][content="1"]') return {} as Element
    return real(selector)
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  try {
    sessionStorage.clear()
  } catch {
    // ignore
  }
})

describe('Intranet Codex Daily & Quick Config', () => {
  it('treats intranet-http as unrestricted and routes Daily writes with JSON body', async () => {
    const meta = stubIntranetMeta()
    const fetch = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetch)
    try {
      expect(isRestrictedCloud()).toBe(false)
      const transport = new KernelTransport('/pivot2/api/v1')
      const threadId = '11111111-1111-4111-8111-111111111111'
      const clientId = '22222222-2222-4222-8222-222222222222'
      await transport.ask(threadId, { client_message_id: clientId, text: 'hello', attachments: [], mode: 'codex' })
      await transport.stopDaily(threadId, 'trn_9')
      await transport.applyDailyProposal(threadId, 'prop_1')
      await transport.uploadAttachment(new Blob(['hi']), 'note.txt', undefined, threadId)

      expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
        `/pivot2/api/v1/user/daily/${threadId}`,
        `/pivot2/api/v1/user/daily/${threadId}/stop?turn_id=trn_9`,
        `/pivot2/api/v1/user/daily/${threadId}/proposals/prop_1/apply`,
        `/pivot2/api/v1/user/daily/${threadId}/attachments`,
      ])
      expect(JSON.parse(String(fetch.mock.calls[0]?.[1]?.body))).toMatchObject({ mode: 'codex' })
      expect(fetch.mock.calls[1]?.[1]?.body).toBe('{}')
      expect(fetch.mock.calls[2]?.[1]?.body).toBe('{}')
    } finally {
      meta.mockRestore()
    }
  })

  it('unlocks Codex mode, model picker, starter chips, and quick config button on intranet Daily', async () => {
    const meta = stubIntranetMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', vi.fn(async () => new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } })))
    const onOpenDailyConfig = vi.fn()
    const DailyComp = Daily as ComponentType<Partial<ScreenProps>>
    const { host, unmount } = await mount(createElement(DailyComp, {
      mission: { onOpenDailyConfig } as unknown as ScreenProps['mission'],
    }))
    try {
      await flush()
      expect(host.textContent).not.toContain('仅用于问答，不会创建任务或读取工作内容')
      expect(host.textContent).toContain('工作执行')
      expect(host.textContent).toContain('一键诊断并配置环境')
      const quickBtn = Array.from(host.querySelectorAll('button')).find(btn => btn.textContent?.includes('一键配置'))
      expect(quickBtn).toBeTruthy()
      await fire(quickBtn!, 'click')
      expect(onOpenDailyConfig).toHaveBeenCalledWith(undefined, 'codex')
    } finally {
      unmount()
      meta.mockRestore()
    }
  })

  it('renders ToolRunsRow command output cards cleanly', async () => {
    const { host, unmount } = await mount(createElement(ToolRunsRow, {
      block: {
        kind: 'tool_runs',
        items: [{
          id: 'tr_1',
          kind: 'command',
          label: '命令退出码 0',
          ok: true,
          command: 'node -v',
          cwd: '/srv/workspace',
          exit_code: 0,
          duration_ms: 42,
          output: 'v22.14.0',
        }],
      },
    }))
    try {
      expect(host.textContent).toContain('运行 1 条命令')
      expect(host.textContent).toContain('$ node -v')
      expect(host.textContent).toContain('exit 0')
      const toggle = Array.from(host.querySelectorAll('button')).find(btn => btn.textContent?.includes('查看输出'))
      expect(toggle).toBeTruthy()
      await fire(toggle!, 'click')
      expect(host.textContent).toContain('v22.14.0')
    } finally {
      unmount()
    }
  })

  it('renders 对话微调 button in IntranetAgentHub and jumps to Codex mode', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      catalog_state: 'verified', selected: 'workbuddy/hy4std', verified_at: '2026-12-28T12:00:00Z',
      models: ['workbuddy/hy4std'], worker: 'unavailable',
    }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
    const onOpenDailyConfig = vi.fn()
    const transport = {
      fetchExecutorProfiles: vi.fn(async () => ({ known_classes: ['claude-code'], profiles: {} })),
      fetchWorkers: vi.fn(async () => []),
    } as unknown as KernelTransport
    const { host, unmount } = await mount(createElement(IntranetAgentHub, {
      view: INITIAL_STATE,
      dispatch: { refreshModels: vi.fn(), observeWorkers: vi.fn(), toggleWorker: vi.fn() },
      transport,
      onOpenDailyConfig,
    }))
    try {
      await flush()
      const btn = Array.from(host.querySelectorAll('button')).find(item => item.textContent?.includes('对话微调'))
      expect(btn).toBeTruthy()
      await fire(btn!, 'click')
      expect(onOpenDailyConfig).toHaveBeenCalledWith(undefined, 'codex')
    } finally {
      unmount()
    }
  })

  it('supports collapsible Work sidebar controls and expand button in PageHeader', async () => {
    const onToggleCollapse = vi.fn()
    const onToggleSidebar = vi.fn()
    const proj = buildMissionProjection([], 'all', '', [])
    const counts = { all: 0, attention: 0, running: 0, working: 0, completed: 0, archived: 0 }
    const panel = await mount(createElement(WorkPanel, {
      items: [], counts, projection: proj, activeView: 'all_issues',
      onSelectView: vi.fn(), activeProjectId: null, onSelectProject: vi.fn(), onOpenDetail: vi.fn(),
      peekedId: null, collapsed: true, onToggleCollapse,
    }))
    try {
      const aside = panel.host.querySelector('[data-mc="sidebar"]')!
      expect(aside.getAttribute('data-state')).toBe('collapsed')
      const collapseBtn = panel.host.querySelector('[data-work-sidebar-toggle="collapse"]')!
      expect(collapseBtn).toBeTruthy()
      await fire(collapseBtn, 'click')
      expect(onToggleCollapse).toHaveBeenCalledOnce()
    } finally {
      panel.unmount()
    }
    const header = await mount(createElement(PageHeader, {
      title: '全部任务', counts, connected: true, paused: false, onlineWorkers: 1, workerTotal: 1,
      sidebarVisible: false, sidebarCollapsed: true, onToggleSidebar,
    }))
    try {
      const expandBtn = header.host.querySelector('[data-work-sidebar-toggle="expand"]')!
      expect(expandBtn).toBeTruthy()
      await fire(expandBtn, 'click')
      expect(onToggleSidebar).toHaveBeenCalledOnce()
    } finally {
      header.unmount()
    }
  })

  it('folds settled DailyTurnView process rows, keeps proposals visible, and wires retry/copy', async () => {
    const onRetry = vi.fn()
    const onApply = vi.fn()
    const { host, unmount } = await mount(createElement(DailyTurnView, {
      threadId: '11111111-1111-4111-8111-111111111111',
      cloud: false,
      proposalBusy: {},
      proposalError: {},
      onApplyProposal: onApply,
      onDismissProposal: vi.fn(),
      onReconcileProposal: vi.fn(),
      onEditMessage: vi.fn(async () => {}),
      onRetry,
      turn: {
        id: 'msg_u1',
        user: {
          id: 'msg_u1', role: 'user', text: '优化配置', status: 'done', turn_id: 'trn_1',
          session_id: 'daily:t', channel: 'web', client_message_id: 'c1', created_at: '2026-12-29T10:00:00Z', blocks: [],
        },
        assistant: {
          id: 'msg_a1', role: 'assistant', text: '已给出建议', status: 'done', turn_id: 'trn_1',
          session_id: 'daily:t', channel: 'web', client_message_id: 'c2', created_at: '2026-12-29T10:00:05Z',
          blocks: [
            { kind: 'turn_meta', worked_seconds: 5 },
            { kind: 'reasoning', text: '先查看档案。', duration_ms: 800 },
            { kind: 'tool_runs', items: [{ id: 'tr_1', kind: 'command', label: '命令退出码 0', ok: true, command: 'node -v', exit_code: 0, output: 'v22.14.0' }] },
            {
              kind: 'config_proposal', id: 'prop_1', action: 'update_executor_profile',
              title: '更新 Claude Code 配置', changes: [{ field: '思考强度', before: 'low', after: 'high' }],
              sha256: 'abc', status: 'pending',
            },
          ],
        },
      },
    }))
    try {
      expect(host.textContent).toContain('已工作 5 秒')
      expect(host.textContent).toContain('更新 Claude Code 配置')
      expect(host.textContent).not.toContain('先查看档案。')
      expect(host.querySelector('.orca-message__copy')).toBeNull()
      expect(host.querySelector('[data-assistant-actions]')!.querySelectorAll('button').length).toBe(2)
      await fire(host.querySelector('[data-daily-turn-fold]')!, 'click')
      expect(host.textContent).toContain('已思考')
      expect(host.textContent).toContain('运行 1 条命令')
      const regen = Array.from(host.querySelectorAll('button')).find(btn => btn.textContent?.includes('重新生成'))!
      await fire(regen, 'click')
      expect(onRetry).toHaveBeenCalledWith('优化配置')
    } finally {
      unmount()
    }
    const grouped = groupDailyThreads([
      { id: '1', title: '今日对话', updated_at: new Date('2026-12-29T10:00:00').toISOString() },
      { id: '2', title: '昨日对话', updated_at: new Date('2026-12-28T10:00:00').toISOString() },
      { id: '3', title: '早期对话', updated_at: new Date('2026-12-20T10:00:00').toISOString() },
    ], new Date('2026-12-29T12:00:00').getTime())
    expect(grouped.map(g => g.label)).toEqual(['今天', '昨天', '更早'])
    const baseNow = new Date('2026-12-29T14:00:00').getTime()
    expect(formatThreadTime(new Date('2026-12-29T09:05:00').toISOString(), baseNow)).toBe('09:05')
    expect(formatThreadTime(new Date('2026-12-28T23:59:00').toISOString(), baseNow)).toBe('23:59')
    expect(formatThreadTime(new Date('2026-12-03T10:00:00').toISOString(), baseNow)).toBe('12/03')
    expect(formatThreadTime('invalid-date', baseNow)).toBe('')

    const sidebar = await mount(createElement(DailyHistorySidebar, {
      threads: [
        { id: 't1', title: '帮我检查并安装 Cursor CLI', updated_at: new Date().toISOString() },
        { id: 't2', title: '帮我检查并安装 Pi', updated_at: new Date(Date.now() - 3600_000).toISOString() },
      ],
      activeId: 't1',
      threadsReady: true,
      error: false,
      onReload: vi.fn(),
      onSelect: vi.fn(),
      onNew: vi.fn(),
    }))
    try {
      expect(sidebar.host.querySelector('.daily-history__head')?.textContent).toContain('对话')
      expect(sidebar.host.querySelector('.daily-history__count')?.textContent).toBe('2')
      expect(sidebar.host.querySelector('.daily-search')).toBeNull()
      expect(sidebar.host.querySelector('.daily-history__scroll')?.textContent).not.toContain('历史对话')
      expect(sidebar.host.querySelectorAll('.daily-thread')[0]?.getAttribute('data-time')).toMatch(/^\d{2}:\d{2}$/)

      const prevGetSel = (window as unknown as { getSelection?: unknown }).getSelection
      Object.assign(window, { getSelection: () => ({ anchorNode: null, anchorOffset: 0, focusNode: null, focusOffset: 0, rangeCount: 0 }) })
      try {
        await fire(sidebar.host.querySelector('[aria-label="搜索对话"]')!, 'click')
        const input = sidebar.host.querySelector('input')!
        expect(input).toBeTruthy()
        const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value')!.set!
        setter.call(input, 'Cursor')
        await fire(input, 'input')
        expect(sidebar.host.querySelectorAll('.daily-thread').length).toBe(1)
        expect(sidebar.host.textContent).toContain('Cursor CLI')

        await fire(input, 'keydown', { key: 'Escape' })
        expect(sidebar.host.querySelector('.daily-search')).toBeNull()
        expect(sidebar.host.querySelectorAll('.daily-thread').length).toBe(2)
      } finally {
        Object.assign(window, { getSelection: prevGetSel })
      }
    } finally {
      sidebar.unmount()
    }

    const onUpdateThread = vi.fn()
    const onDeleteThread = vi.fn()
    const managed = await mount(createElement(DailyHistorySidebar, {
      threads: [
        { id: 't1', title: '普通对话', updated_at: new Date().toISOString() },
        { id: 't2', title: '置顶对话', updated_at: new Date().toISOString(), pinned: true },
        { id: 't3', title: '已归档对话', updated_at: new Date().toISOString(), archived: true },
      ],
      activeId: 't1',
      threadsReady: true,
      error: false,
      onReload: vi.fn(),
      onSelect: vi.fn(),
      onNew: vi.fn(),
      canManage: true,
      onUpdateThread,
      onDeleteThread,
    }))
    try {
      expect(managed.host.querySelector('.daily-history__count')?.textContent).toBe('2')
      expect(managed.host.querySelector('[data-group-label="已置顶"]')?.textContent).toContain('置顶对话')
      expect(managed.host.querySelector('.daily-archived__list')).toBeNull()

      await fire(managed.host.querySelector('.daily-archived__toggle')!, 'click')
      expect(managed.host.querySelector('.daily-archived__list')?.textContent).toContain('已归档对话')

      const t1Row = managed.host.querySelector('[data-thread-id="t1"]')!
      await fire(t1Row.querySelector('[aria-label="归档对话"]')!, 'click')
      expect(onUpdateThread).toHaveBeenCalledWith('t1', { archived: true })

      await fire(t1Row, 'contextmenu', { clientX: 120, clientY: 160 } as never)
      const menu = managed.host.querySelector('[data-daily-thread-menu="t1"]')!
      expect(menu).toBeTruthy()
      const delBtn = Array.from(menu.querySelectorAll('button')).find(b => b.textContent?.includes('删除对话'))!
      await fire(delBtn, 'click')
      expect(delBtn.textContent).toContain('确认删除？')
      expect(onDeleteThread).not.toHaveBeenCalled()
      await fire(delBtn, 'click')
      expect(onDeleteThread).toHaveBeenCalledWith('t1')

      await fire(t1Row.querySelector('[aria-label="更多操作"]')!, 'click')
      const menu2 = managed.host.querySelector('[data-daily-thread-menu="t1"]')!
      const renameBtn = Array.from(menu2.querySelectorAll('button')).find(b => b.textContent?.includes('重命名'))!
      const prevSel = (window as unknown as { getSelection?: unknown }).getSelection
      Object.assign(window, { getSelection: () => ({ anchorNode: null, anchorOffset: 0, focusNode: null, focusOffset: 0, rangeCount: 0 }) })
      try {
        await fire(renameBtn, 'click')
        const rInput = managed.host.querySelector('.daily-thread-rename')!
        const rSetter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(rInput), 'value')!.set!
        rSetter.call(rInput, '新名称')
        await fire(rInput, 'input')
        await fire(rInput, 'keydown', { key: 'Enter' })
        expect(onUpdateThread).toHaveBeenCalledWith('t1', { title: '新名称' })
      } finally {
        Object.assign(window, { getSelection: prevSel })
      }
    } finally {
      managed.unmount()
    }
  })

  it('provides Daily Codex slash options and shows only Stop when working with empty draft', async () => {
    const opts = getSlashOptions('/', false, false, true)
    expect(opts.map(o => o.command)).toEqual(['/config', '/status', '/tasks', '/install'])
    const drafts = createChatDrafts()
    const { host, unmount } = await mount(createElement(OrcaComposer, {
      composer: { drafts, connected: true, transport: new KernelTransport('/pivot2/api/v1'), scope: 'daily-1', daily: 'daily-1' },
      working: true,
      onStop: vi.fn(),
      onSend: vi.fn(),
    }))
    try {
      expect(host.querySelector('[aria-label="停止当前回合"]')).toBeTruthy()
      expect(host.querySelector('[aria-label="发送"]')).toBeNull()
    } finally {
      unmount()
    }
  })
})
