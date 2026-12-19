import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'

import { renderToStaticMarkup } from 'react-dom/server'
import type { WorkItemDto } from '../src/contracts/api'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { MissionComposer } from '../src/features/mission/MissionComposer'
import { MissionCard } from '../src/features/mission/MissionCard'
import { CardSheet } from '../src/features/mission/CardSheet'
import { cardActions } from '../src/features/mission/cardActions'
import { composerStatusLine } from '../src/features/mission/composerStatus'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { classifyBucket, isBlocked, MISSION_FILTERS, countMissionBuckets, endedColumnCount } from '../src/lib/missionCounts'
import { statusOf } from '../src/ui/StatusIcon'
import { MISSION_FILTERS as TOPBAR_FILTERS } from '../src/lib/missionCounts'
import { ConsoleTopbar } from '../src/ui/ConsoleTopbar'
import { INITIAL_STATE } from '../src/lib/store'

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const tokens = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8')
const layoutTokens = readFileSync(new URL('../src/styles/layout-tokens.css', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
const noopComposer: Parameters<typeof MissionComposer>[0] = {
  connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {},
  transport: { attachmentPreview: () => '' }, onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
  onSend: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  onConfigureModel: () => undefined,
}
const stage = (overrides: Record<string, unknown> = {}, mission?: Record<string, unknown>) => renderToStaticMarkup(createElement(MissionControlStage, {
  view: { ...INITIAL_STATE, ...overrides }, dispatch: {} as never, theme: 'light-frost', mission: mission as never,
}))
const sectionsOf = (html: string) => [...html.matchAll(/data-mission-section="([^"]+)"/g)].map((m) => m[1])
const column = (bucket: 'attention' | 'running' | 'completed' | 'archived', items: readonly WorkItemDto[]) => renderToStaticMarkup(createElement(MissionBoardColumn, {
  section: { bucket, title: bucket, items }, gates: [], connected: true, onOpenDetail: () => undefined,
}))

describe('quiet topbar with header entries; counts live in the header filter popover', () => {
  const topbar = (extra: Record<string, unknown> = {}) => renderToStaticMarkup(createElement(ConsoleTopbar, {
    connected: true, paused: false, onlineWorkers: 1, workerTotal: 1, plugins: [],
    counts: countMissionBuckets([]), ...extra,
    onTogglePause: () => undefined, onBrandClick: () => undefined,
  } as never))
  it('keeps wordmark + status pill, drops the motto, and never renders a tablist', () => {
    const html = topbar()
    expect(html).toContain('Pivot')
    expect(html).toContain('在线 · 1 worker')
    expect(html).not.toContain('把注意力，留给重要的决定')
    expect(html).not.toContain('topbar__motto')
    expect(html).not.toContain('role="tablist"')
    expect(html).not.toContain('aria-label="Magpie 工作台"')
    for (const word of ['阻塞', 'T3', 'Orca', 'Stop']) expect(html).not.toContain(word)
    expect(topbar({ connected: false })).toContain('离线 · 无真实数据')
  })
  it('puts four entries after the status pill; counts + ⌘K search live in header-triggered menus', () => {
    const html = topbar({ counts: countMissionBuckets([item({ state: 'working' }), item({ id: 'w', state: 'waiting' }), item({ id: 'd', state: 'done' })]) })
    expect(html).toContain('class="topbar__nav"')
    expect(html).not.toContain('class="topbar__divider"')
    expect(html).not.toContain('class="topbar__filters"')
    expect(html).not.toContain('aria-label="搜索任务"')
    expect(html).not.toContain('class="topbar__search-kbd"')
    for (const word of ['便签', '工作台', '外观', '设置']) expect(html).toContain(`<span class="tool__word">${word}</span>`)
    expect(html).toContain('lucide-sticky-note')
    expect(html).toContain('lucide-layout-panel-left')
    expect(html).toContain('lucide-palette')
    expect(html).toContain('lucide-settings')
    expect(html).not.toContain('lucide-search')
    const stageHtml = stage({ connected: true, items: [item({ state: 'working' }), item({ id: 'w', state: 'waiting' }), item({ id: 'd', state: 'done' })] }, {
      searchQuery: '', onSearchChange: () => undefined,
    })
    // SA-42 D: no permanent count strip; counts live in the header filter popover,
    // search in the rail-triggered palette (both closed in static markup).
    expect(stageHtml).not.toContain('class="board-subbar"')
    expect(stageHtml).not.toContain('data-board-subbar')
    expect(stageHtml).not.toContain('aria-label="搜索任务"')
    expect(stageHtml).not.toContain('placeholder="搜索任务…"')
    expect(stageHtml).not.toContain('⌘K')
    const chrome = readFileSync(new URL('../src/features/shell/MulticaChrome.tsx', import.meta.url), 'utf8')
    for (const label of ['全部', '待你处理', '进行中', '已归档']) expect(chrome).toContain(label)
    expect(chrome).toContain('data-mc="filter-popover"')
    expect(chrome).toContain('data-mc="work-options"')
    const palette = readFileSync(new URL('../src/features/search/SearchCommand.tsx', import.meta.url), 'utf8')
    expect(palette).toContain('aria-label="搜索任务"')
    expect(palette).toContain('placeholder="搜索任务…"')
    expect(stageHtml).toContain('data-mission-board')
    expect(stageHtml).not.toContain('class="tools"')
    expect(stageHtml).not.toContain('aria-label="内容区工具"')
    expect(stageHtml).not.toContain('class="topbar__filters"')
  })
  it('keeps the legacy four-bucket catalogue but never renders it as a filter surface', () => {
    expect(MISSION_FILTERS.map((f) => f.id)).toEqual(['all', 'attention', 'running', 'completed', 'archived'])
    expect(TOPBAR_FILTERS.length).toBe(5)
    expect(MISSION_FILTERS.map((f) => f.id).includes('blocked' as never)).toBe(false)
    expect(Object.keys(countMissionBuckets([]))).toEqual(['all', 'attention', 'running', 'completed', 'archived'])
  })
})

describe('four vertical kanban columns / fluid board', () => {
  const items = [
    item({ id: 'a', state: 'waiting' }),
    item({ id: 'b', state: 'working' }),
    item({ id: 'c', state: 'working', blocker: '缺 staging 凭据' }),
    item({ id: 'd', state: 'done' }),
    item({ id: 'e', state: 'failed' }),
    item({ id: 'f', state: 'cancelled' }),
  ]
  it('renders To Do, active tracks, then completed and archived history groups', () => {
    const html = stage({ connected: true, items })
    expect(sectionsOf(html)).toEqual(['todo', 'running', 'attention', 'completed', 'archived'])
    expect((html.match(/data-mission-column-id=/g) ?? []).length).toBe(4)
    expect(html).toContain('data-mission-column-order="todo,running,attention,completed"')
    expect(html).toContain('col__title">进行中')
    expect(html).toContain('col__title">待你处理')
    expect(html).toContain('col__title">已归档')
    expect(html).not.toContain('col__title">已经结束')
    expect(html).toContain('data-mission-board="true"')
    const proj = buildMissionProjection(items)
    expect(proj.sections.map((s) => s.id)).toEqual(['attention', 'running', 'completed', 'archived'])
    expect(proj.sections[3].items.map((i) => i.id)).toEqual(['e', 'f'])
    expect(proj.archived.items.map((i) => i.id)).toEqual(['e', 'f'])
    expect(proj.counts.archived).toBe(2)
  })
  it('keeps 已完成 and 已归档 counts independent', () => {
    const html = stage({ connected: true, items })
    expect(html).not.toContain('data-mission-column-count="ended"')
    expect(html).toContain('data-mission-column-count="completed">1<')
    expect(html).not.toContain('已归档 3')
    expect(html).toContain('data-mission-column-count="archived">2<')
    expect(html).not.toContain('data-mission-archive-fold')
    expect(html).not.toContain('data-mission-archived-group')
    const history = buildMissionProjection(items).history
    expect(history.count).toBe(3)
    expect(history.completed.map((i) => i.id)).toEqual(['d'])
    expect(endedColumnCount(history.completed.length, history.archived.length)).toBe(3)
  })
  it('SA-41 fills the content area with Multica 280 columns / 256 cards, 46rem cabin, 28px head', () => {
    expect(css).toContain('padding: 0 var(--pivot-board-side-inset, 32px)')
    expect(css).toMatch(/\n\.wall \{[^}]*max-width: none;/)
    expect(css).toMatch(/\n\.board \{[^}]*display: flex;/)
    expect(css).not.toMatch(/\n\.board \{[^}]*grid-template-columns/)
    expect(css).not.toMatch(/\n\.wall \{[^}]*margin: 0 auto/)
    expect(css).toMatch(/\.board \{[^}]*gap: var\(--pivot-board-gutter\)/)
    expect(css).toMatch(/\.col \{[^}]*width: 100%/)
    expect(css).toMatch(/\.col__head \{[^}]*height: var\(--pivot-col-head-h\)/)
    expect(css).toMatch(/\.col__list \{[^}]*display: flex; flex-direction: column; gap: var\(--pivot-card-stack-gap\)/)
    expect(css).toMatch(/\.card \{[^}]*width: var\(--pivot-card-w\)/)
    expect(css).toMatch(/\.dock \{[^}]*width: min\(var\(--pivot-cabin-w\), 100%\)/)
    expect(layoutTokens).toContain('--pivot-board-w: none;')
    expect(layoutTokens).toContain('--pivot-board-side-inset: 32px;')
    expect(layoutTokens).toContain('--pivot-col-w: 280px;')
    expect(layoutTokens).toContain('--pivot-board-gutter: 16px;')
    expect(layoutTokens).toContain('--pivot-cabin-w: 46rem;')
    expect(layoutTokens).toContain('--pivot-page-margin: 388px;')
    expect(layoutTokens).toContain('--pivot-cabin-side-inset-vs-board: 136px;')
    expect(css).not.toContain('.board-subbar')
    expect(css).toMatch(/\.col__hint \{[^}]*justify-content: flex-start/)
    expect(css).not.toMatch(/\.col__list \{[^}]*grid-template-columns: 320px 320px/)
  })
  it('leaves the 656 axis entirely, never locks the wall to 900', () => {
    expect(css).not.toContain('656px')
    expect(css).not.toContain('width: 656px')
    expect(css).not.toContain('grid-template-columns: repeat(var(--cols')
    expect(css).not.toMatch(/\.scroll \{[^}]*height: 900/)
    expect(css).toMatch(/\.scroll \{[^}]*overflow: hidden/)
    expect(column('running', [item({ state: 'working' })])).toContain('class="col__list"><article')
    expect((column('running', [item({ state: 'working' })]).match(/data-mission-card-id=/g) ?? []).length).toBe(1)
    const wrapped = column('running', Array.from({ length: 5 }, (_, i) => item({ id: `w${i}`, state: 'working' })))
    expect((wrapped.match(/data-mission-card-id=/g) ?? []).length).toBe(5)
    expect(wrapped).toContain('class="col__list"')
  })
  it('uses one quiet line for empty columns and no dashed empty-state box', () => {
    const html = stage({ connected: true, sessionId: 'user:primary', initialSnapshot: undefined, items: [] })
    expect(html).not.toContain('data-mission-column-count="archived"')
    expect((html.match(/class="col__hint"/g) ?? []).length).toBe(4)
    expect((html.match(/暂无待处理事项|暂无进行中的任务|完成的任务将显示在这里|暂无待办/g) ?? []).length).toBe(4)
    expect(html).not.toContain('border-style: dashed')
    expect(css).not.toMatch(/\.col__hint \{[^}]*border/)
  })
})

describe('受阻 = card status, placed in 待你处理', () => {
  const blocked = item({ id: 'b', state: 'working', blocker: '缺 staging 凭据' })
  it('maps a non-terminal blocker to attention (待你处理) + blocked, terminal outcomes to archived', () => {
    expect(isBlocked(blocked)).toBe(true)
    expect(classifyBucket(blocked)).toBe('attention')
    expect(statusOf(blocked)).toBe('blocked')
    expect(classifyBucket(item({ state: 'queued', blocker: '凭据' }))).toBe('attention')
    expect(classifyBucket(item({ state: 'waiting', blocker: '需回答' }))).toBe('attention')
    expect(isBlocked(item({ state: 'waiting', blocker: '需回答' }))).toBe(false)
    expect(classifyBucket(item({ state: 'failed', blocker: '失败' }))).toBe('archived')
    expect(classifyBucket(item({ state: 'cancelled' }))).toBe('archived')
    expect(statusOf(item({ state: 'failed' }))).toBe('failed')
    expect(statusOf(item({ state: 'failed', blocker: '失败' }))).toBe('failed')
    const proj = buildMissionProjection([blocked, item({ id: 'x', state: 'working' })])
    expect(proj.sections.find(s => s.id === 'running')!.items.map((i) => i.id)).toEqual(['x'])
    expect(proj.sections.find(s => s.id === 'attention')!.items.map((i) => i.id)).toEqual(['b'])
    expect(proj.counts.running).toBe(1)
    expect(proj.counts.attention).toBe(1)
    expect(tokens).toContain('--status-blocked: #B91C1C;')
    expect(css).toContain(".status-icon[data-status='blocked'] { color: var(--status-blocked); }")
  })
  it('shows 进行中 and 受阻 cards together in the 进行中 section', () => {
    const html = renderToStaticMarkup(createElement(MissionCard, {
      item: blocked, gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('data-status="blocked"')
    expect(html).toContain('受阻')
    expect(html).toContain('circle-alert')
    expect(html).not.toContain('补充说明…')
    const section = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: { bucket: 'running', title: '进行中', items: [blocked, item({ id: 'x', state: 'working' })] },
      gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect(section).toContain('data-mission-section="running"')
    expect(section).toContain('受阻')
    expect(section).toContain('进行中')
    expect(sectionsOf(stage({ connected: true, items: [blocked, item({ id: 'x', state: 'working' })] }))).not.toContain('blocked')
  })
})

describe('E5 silent card and 320×240 confirmation host', () => {
  it('keeps only header / body info shell and no kernel action rows or input capsule', () => {
    const html = renderToStaticMarkup(createElement(MissionCard, {
      item: item({ state: 'done' }), gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('card__head')
    expect(html).toContain('card__line')
    expect(html).not.toContain('card__identifier')
    expect(html).not.toContain('card-action card__entry')
    expect(html).not.toContain('card__input-capsule')
    expect(html).not.toContain('card-action--primary')
    expect(html).not.toContain('decision-bar')
    expect(html).not.toContain('DecisionBar')
  })
  it('uses a 320×240 host, × close and no 取消 copy', () => {
    expect(css).toMatch(/\.card__host \{[^}]*width: 320px/)
    expect(css).toContain(".card__host[data-sheet-open='true'] { height: 240px; }")
    const html = renderToStaticMarkup(createElement(CardSheet, {
      item: item(), gate: undefined, actions: cardActions(item(), []),
      initial: cardActions(item(), [])[0], connected: true, onRun: () => undefined, onClose: () => undefined,
    }))
    expect(html).toContain('aria-label="关闭"')
    expect(html).not.toContain('取消</button>')
  })
})

describe('cabin / disconnect copy', () => {
  const render = (props: Partial<typeof noopComposer> = {}) => renderToStaticMarkup(createElement(MissionComposer, { ...noopComposer, ...props }))
  it('locks the two placeholders and truly disables Send offline', () => {
    expect(render()).toContain('placeholder="下发指令，@ 引用任务，/ 快捷操作…"')
    expect(render({ connected: false })).toContain('placeholder="控制面未连接，暂不可发送"')
    expect(render({ connected: false })).toContain('mission-composer__submit" aria-label="发送" disabled=""')
    expect(render({ connected: false })).not.toContain('textarea disabled=""')
  })
  it('uses official running / queued StatusRow sentences and keeps sending while running', () => {
    expect(render({ activeTurnId: 't1', activeTurnStatus: 'processing', seedText: '继续' })).toContain('运行中·下一条指令将排队')
    expect(render({ activeTurnId: 't1', activeTurnStatus: 'processing', seedText: '继续' })).not.toContain('mission-composer__submit" aria-label="发送" disabled=""')
    const line = composerStatusLine({
      connected: true, sending: false, error: null, hint: null, hasFailedAttachment: false,
      activeTurnId: 't1', activeTurnStatus: 'pending', dispatchedTurnId: null,
      receipt: { message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't1', status: 'processing', duplicate: false },
    })
    expect(line).toBe('已排队·将在当前任务内发送')
    expect(render()).not.toContain('主脑处理中')
  })
  it('has no Stop / 停止 / 中断 and uses ink for Send/CTA', () => {
    for (const html of [render(), render({ connected: false }), stage({ connected: true, items: [item({ state: 'working' })] })]) {
      for (const word of ['>停止</button>', '>中断</button>', 'Stop']) expect(html).not.toContain(word)
    }
    expect(css).toMatch(/\.mission-composer__submit \{[^}]*background: var\(--cta\)/)
    expect(css).toMatch(/\.card-action--primary \{[^}]*background: var\(--cta\)/)
    expect(css).toMatch(/\.capsule__send \{[^}]*background: var\(--cta\)/)
    expect(tokens).toContain('--cta: var(--theme-ink);')
    expect(css).toMatch(/\.dock \{[^}]*width: min\(var\(--pivot-cabin-w\), 100%\)/)
    expect(css).toContain('.turnbar { display: flex; align-items: center; gap: 8px; width: min(var(--pivot-cabin-w), 100%);')
  })
  it('does not show an empty server board or a connection error before the first snapshot', () => {
    const html = stage()
    expect(html).toContain('data-mission-loading')
    expect(html).toContain('正在读取任务')
    expect(html).not.toContain('data-mission-offline')
    expect(html).not.toContain('控制面未连接')
    expect(html).not.toContain('data-mission-column-id="running"')
    expect(html).toContain('aria-label="本机待办"')
    expect(html).not.toContain('To Do')
  })
  it('shows a known empty board on success, and preserves a known task when the link drops', () => {
    const ready = stage({ connected: true, initialSnapshot: undefined, snapshotRevision: 1 })
    expect(sectionsOf(ready)).toEqual(['todo', 'running', 'attention', 'completed'])
    expect(ready).not.toContain('data-mission-loading')
    expect(ready).not.toContain('data-mission-offline')
    const stale = stage({ connected: false, initialSnapshot: undefined, snapshotRevision: 1,
      items: [item({ id: 'known-task', state: 'working', goal: '上次已知的任务' })] })
    expect(stale).toContain('data-mission-offline')
    expect(stale).toContain('data-mission-card-id="known-task"')
  })
  it('does not repeat the offline line below the cabin and keeps just one optional banner', () => {
    const html = stage({ connected: false, initialSnapshot: 'failed', items: [] })
    expect((html.match(/class="offline-bar"/g) ?? []).length).toBe(1)
    expect((html.match(/暂不可发送/g) ?? []).length).toBe(1) // banner only: SA-44 left dispatch composer removed
    expect(html).toContain('<strong>控制面未连接</strong> — 暂不可发送或派发任务')
    expect(html).not.toContain('dock__hint')
  })
})

describe('themes and typography', () => {
  it('offers only three light themes and never implements dark', () => {
    expect(tokens).toContain(":root[data-theme='light-frost']")
    expect(tokens).toContain(":root[data-theme='light-paper']")
    expect(tokens).toContain(":root[data-theme='light-pure']")
    expect(tokens).not.toContain("data-theme='dark")
    expect(tokens).toContain('--theme-muted: #7B8794;')
    expect(tokens).not.toContain('跟随系统')
  })
  it('keeps 13/12/11/10 type scale, 8–10 radii and the official fonts', () => {
    expect(css).toMatch(/font-size: 13px/)
    expect(css).toMatch(/font-size: 12px/)
    expect(css).toMatch(/font-size: 11px/)
    expect(css).toMatch(/font-size: 10px/)
    expect(tokens).toContain('--radius-card: 10px;')
    expect(tokens).toContain('--font-sans: "Noto Sans SC", "Inter"')
    expect(tokens).toContain('--font-mono: "JetBrains Mono"')
  })
})

describe('§A / §B structural assertions', () => {
  it('wires the topbar from AppShell and renders card summaries as one clamped SummaryMarkdown', () => {
    const shell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
    for (const key of ['searchQuery,', 'onOpenAppearance: openAppearance', 'onOpenWorkbench: openWorkbenchTrigger']) expect(shell).toContain(key)
    expect(shell).toContain('onSearchChange: setSearchQuery')
    const topbar = readFileSync(new URL('../src/ui/ConsoleTopbar.tsx', import.meta.url), 'utf8')
    expect(topbar).not.toContain('endedColumnCount(counts.completed, counts.archived)')
    expect(topbar).not.toContain('TOPBAR_MOTTO')
    expect(topbar).not.toContain('topbar__filters')
    const stageSrc = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
    expect(stageSrc).not.toContain('<BoardSubbar')
    expect(stageSrc).toContain('<SearchCommand')
    const palette = readFileSync(new URL('../src/features/search/SearchCommand.tsx', import.meta.url), 'utf8')
    expect(palette).toContain("buildMissionProjection(items, 'all', query)")
    expect(palette).toContain('data-mc="command-palette"')
    const chrome = readFileSync(new URL('../src/features/shell/MulticaChrome.tsx', import.meta.url), 'utf8')
    expect(chrome).toContain('data-mc="work-options"')
    const card = readFileSync(new URL('../src/features/mission/MissionCard.tsx', import.meta.url), 'utf8')
    expect(card).toContain('<SummaryMarkdown text={summary} className="card__line" />')
    expect(css).toMatch(/\.card__line \{[^}]*-webkit-line-clamp: 2/)
  })
  it('transplants the chat/composer presentation without a second shell or interrupt control', () => {
    const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
    expect(stage).not.toContain('BoardTools')
    // SA-33 tighten: the left 「工作」rail is dispatch-only; the global turn log is gone from the stage.
    expect(stage).not.toContain('data-left-dispatch')
    expect(stage).not.toContain('className="chat-content-lane"')
    const composer = readFileSync(new URL('../src/features/mission/MissionComposer.tsx', import.meta.url), 'utf8')
    expect(composer).not.toContain('打开主脑模型工作台')
    expect(composer).toContain("document.addEventListener('pointerdown', onPointerDown, true)")
    expect(composer).toContain("document.addEventListener('keydown', onEscape, true)")
    expect(composer).toContain('data-slot="composer-shell"')
    expect(composer).toContain('is-picker-open')
    for (const word of ['T3', 'Orca', 'Stop', 'WorkBuddy', 'Atom']) {
      expect(stage).not.toContain('>' + word + '<')
      expect(composer).not.toContain(word)
      expect(css).not.toContain(word)
    }
  })
})
