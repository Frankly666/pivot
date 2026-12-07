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
import { classifyBucket, isBlocked, MISSION_FILTERS, countMissionBuckets } from '../src/lib/missionCounts'
import { statusOf } from '../src/ui/StatusIcon'
import { MISSION_FILTERS as TOPBAR_FILTERS } from '../src/lib/missionCounts'
import { ConsoleTopbar } from '../src/ui/ConsoleTopbar'
import { INITIAL_STATE } from '../src/lib/store'

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const tokens = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8')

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
  section: { bucket, title: bucket, items }, gates: [], connected: true, onRunAction: () => undefined, onOpenDetail: () => undefined,
}))

describe('official four filters, no fifth blocked bucket', () => {
  it('keeps exactly 全部 / 待拍板 / 进行中 / 已完成 / 已归档', () => {
    expect(MISSION_FILTERS.map((f) => f.label)).toEqual(['全部', '待拍板', '进行中', '已完成', '已归档'])
    expect(TOPBAR_FILTERS.length).toBe(5)
    expect(MISSION_FILTERS.map((f) => f.id).includes('blocked' as never)).toBe(false)
    expect(Object.keys(countMissionBuckets([]))).toEqual(['all', 'attention', 'running', 'completed', 'archived'])
    for (const word of ['阻塞', 'T3', 'Orca', 'Stop']) expect(renderToStaticMarkup(createElement(ConsoleTopbar, {
      connected: true, paused: false, onlineWorkers: 1, workerTotal: 1, plugins: [], filter: 'all',
      counts: countMissionBuckets([]), searchQuery: '', notesOpen: false, notesText: '', theme: 'light-frost',
      onSelectFilter: () => undefined, onSearchChange: () => undefined, onToggleNotes: () => undefined,
      onNotesTextChange: () => undefined, onSendNotesToComposer: () => undefined, onTogglePause: () => undefined,
      onToggleTheme: () => undefined, onOpenWorkbench: () => undefined, onOpenSettings: () => undefined, onBrandClick: () => undefined,
    }))).not.toContain(word)
  })
  it('keeps the search field and icon buttons in the topbar', () => {
    const html = renderToStaticMarkup(createElement(ConsoleTopbar, {
      connected: true, paused: false, onlineWorkers: 1, workerTotal: 1, plugins: [], filter: 'all',
      counts: countMissionBuckets([]), searchQuery: '', notesOpen: false, notesText: '', theme: 'light-frost',
      onSelectFilter: () => undefined, onSearchChange: () => undefined, onToggleNotes: () => undefined,
      onNotesTextChange: () => undefined, onSendNotesToComposer: () => undefined, onTogglePause: () => undefined,
      onToggleTheme: () => undefined, onOpenWorkbench: () => undefined, onOpenSettings: () => undefined, onBrandClick: () => undefined,
    }))
    expect(html).toContain('aria-label="搜索任务"')
    expect(html).toContain('aria-label="随手便签"')
    expect(html).toContain('aria-label="Magpie 工作台"')
    expect(html).toContain('aria-label="设置"')
    expect(html).toContain('aria-label="外观"')
  })
})

describe('vertical category board / 656 double grid', () => {
  const items = [
    item({ id: 'a', state: 'waiting' }),
    item({ id: 'b', state: 'working' }),
    item({ id: 'c', state: 'working', blocker: '缺 staging 凭据' }),
    item({ id: 'd', state: 'done' }),
    item({ id: 'e', state: 'failed' }),
    item({ id: 'f', state: 'cancelled' }),
  ]
  it('renders 待拍板 → 进行中 → 已完成 vertically, with archived only in the fold', () => {
    const html = stage({ connected: true, items })
    expect(sectionsOf(html)).toEqual(['attention', 'running', 'completed'])
    expect(html).toContain('data-mission-archive-fold')
    expect(html).toContain('归档')
    expect(html).toContain('data-mission-board="true"')
    const proj = buildMissionProjection(items, 'all', '')
    expect(proj.sections.map((s) => s.bucket)).toEqual(['attention', 'running', 'completed'])
    expect(proj.archived.items.map((i) => i.id)).toEqual(['e', 'f'])
    expect(proj.counts.archived).toBe(2)
    expect(html).toContain('class="archive-fold__count">2<')
  })
  it('locks the 656 = 320 + 16 + 320 grid, vertical stack, 656 section head, 28 spacing', () => {
    expect(css).toMatch(/\.wall \{[^}]*width: min\(656px, 100% - 48px\)/)
    expect(css).toMatch(/\.board \{[^}]*display: flex; flex-direction: column; gap: 28px;[^}]*width: 656px/)
    expect(css).toMatch(/\.col \{[^}]*width: 656px/)
    expect(css).toMatch(/\.col__head \{[^}]*height: 28px/)
    expect(css).toMatch(/\.col__list \{[^}]*display: grid; grid-template-columns: 320px 320px; gap: 16px; justify-content: start;/)
    expect(css).toMatch(/\.card \{[^}]*width: 320px;/)
    expect(css).toContain('.archive-fold { width: 656px;')
  })
  it('never stretches a single card and never locks the wall to 900', () => {
    expect(css).not.toMatch(/\.col__list \{[^}]*1fr/)
    expect(css).not.toContain('grid-template-columns: repeat(var(--cols')
    expect(css).not.toMatch(/\.board\.is-filtered \{[^}]*320px;/)
    expect(css).not.toMatch(/\.scroll \{[^}]*height: 900/)
    expect(css).toMatch(/\.scroll \{[^}]*overflow: auto/)
    expect(column('running', [item({ state: 'working' })])).toContain('class="col__list"><article')
    expect((column('running', [item({ state: 'working' })]).match(/data-mission-card-id=/g) ?? []).length).toBe(1)
    const wrapped = column('running', Array.from({ length: 5 }, (_, i) => item({ id: `w${i}`, state: 'working' })))
    expect((wrapped.match(/data-mission-card-id=/g) ?? []).length).toBe(5)
    expect(wrapped).toContain('class="col__list"')
  })
  it('keeps one 656 two-column section when filtered to a single category', () => {
    for (const filter of ['attention', 'running', 'completed', 'archived'] as const) {
      const proj = buildMissionProjection(items, filter, '')
      expect(proj.sections).toHaveLength(1)
      expect(proj.sections[0].bucket).toBe(filter)
      const html = stage({ connected: true, items }, { filter })
      expect(sectionsOf(html)).toEqual([filter])
      expect(html).toContain('class="col__list"')
      expect(html).toContain(`data-mission-filter="${filter}"`)
      expect((html.match(/class="board"/g) ?? []).length).toBe(1)
    }
    expect(css).not.toMatch(/\.board\.is-filtered/)
  })
  it('uses one quiet line for empty sections and no dashed empty-state box', () => {
    const html = stage({ connected: true, items: [] })
    expect((html.match(/class="col__hint"/g) ?? []).length).toBe(3)
    expect(html).toContain('没有需要你拍板的任务')
    expect(html).not.toContain('border-style: dashed')
    expect(css).not.toMatch(/\.col__hint \{[^}]*border/)
  })
})

describe('受阻 = card status inside 进行中', () => {
  const blocked = item({ id: 'b', state: 'working', blocker: '缺 staging 凭据' })
  it('maps a non-terminal blocker to running + blocked, terminal outcomes to archived', () => {
    expect(isBlocked(blocked)).toBe(true)
    expect(classifyBucket(blocked)).toBe('running')
    expect(statusOf(blocked)).toBe('blocked')
    expect(classifyBucket(item({ state: 'queued', blocker: '凭据' }))).toBe('running')
    expect(classifyBucket(item({ state: 'waiting', blocker: '需回答' }))).toBe('attention')
    expect(isBlocked(item({ state: 'waiting', blocker: '需回答' }))).toBe(false)
    expect(classifyBucket(item({ state: 'failed', blocker: '失败' }))).toBe('archived')
    expect(classifyBucket(item({ state: 'cancelled' }))).toBe('archived')
    expect(statusOf(item({ state: 'failed' }))).toBe('blocked')
    const proj = buildMissionProjection([blocked, item({ id: 'x', state: 'working' })], 'all', '')
    expect(proj.sections[1].items.map((i) => i.id)).toEqual(['b', 'x'])
    expect(proj.counts.running).toBe(2)
    expect(tokens).toContain('--status-blocked: #B91C1C;')
    expect(css).toContain(".status-icon[data-status='blocked'] { color: var(--status-blocked); }")
  })
  it('shows 进行中 and 受阻 cards together in the 进行中 section', () => {
    const html = renderToStaticMarkup(createElement(MissionCard, {
      item: blocked, gates: [], connected: true, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('data-status="blocked"')
    expect(html).toContain('受阻')
    expect(html).toContain('circle-alert')
    expect(html).toContain('补充说明…')
    const section = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: { bucket: 'running', title: '进行中', items: [blocked, item({ id: 'x', state: 'working' })] },
      gates: [], connected: true, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(section).toContain('data-mission-section="running"')
    expect(section).toContain('受阻')
    expect(section).toContain('进行中')
    expect(sectionsOf(stage({ connected: true, items: [blocked, item({ id: 'x', state: 'working' })] }))).not.toContain('blocked')
  })
})

describe('E5 silent card and 320×240 confirmation host', () => {
  it('keeps header / body / one EntryCapsule / InputCapsule and no DecisionBar or solid approval CTA', () => {
    const html = renderToStaticMarkup(createElement(MissionCard, {
      item: item({ state: 'done' }), gates: [], connected: true, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('card__head')
    expect(html).toContain('card__line')
    expect((html.match(/class="card-action card__entry/g) ?? []).length).toBe(1)
    expect(html).toContain('card__input-capsule')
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
    expect(css).toMatch(/\.dock \{[^}]*width: min\(640px, 100%\)/)
    expect(css).toContain('.turnbar { display: flex; align-items: center; gap: 8px; width: min(640px, 100%);')
  })
  it('does not repeat the offline line below the cabin and keeps just one optional banner', () => {
    const html = stage({ connected: false, items: [] })
    expect((html.match(/class="offline-bar"/g) ?? []).length).toBe(1)
    expect((html.match(/暂不可发送/g) ?? []).length).toBe(4) // banner + placeholder + status text/title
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
