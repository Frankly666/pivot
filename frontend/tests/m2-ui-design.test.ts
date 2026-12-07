import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CardAction, GateDto, WorkItemDto } from '../src/contracts/api'
import { actionContext, cardActions, entryLabel } from '../src/features/mission/cardActions'
import { MissionCard, twoLines } from '../src/features/mission/MissionCard'
import { CardSheet, sheetTitle } from '../src/features/mission/CardSheet'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { MissionComposer } from '../src/features/mission/MissionComposer'
import { classifyBucket } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { activeWorkerCount, ConsoleTopbar } from '../src/ui/ConsoleTopbar'
import { CardActionBar } from '../src/ui/CardActionBar'
import { INITIAL_STATE } from '../src/lib/store'

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-05T00:00:00Z', updated_at: '2026-12-05T00:00:00Z',
    ...overrides,
  }
}

function gate(kind: GateDto['kind'], taskId: string | null = 'tsk_1'): GateDto {
  return { id: `gat_${kind}`, session_id: 'user:primary', task_id: taskId, kind, payload: { question: '要回答什么？' }, state: 'open', expires_at: null, resolved_by: null, created_at: '2026-12-05T00:00:00Z' }
}

const ids = (actions: readonly CardAction[]) => actions.map((a) => a.id)
const card = (it: WorkItemDto, gates: readonly GateDto[] = []) => renderToStaticMarkup(createElement(MissionCard, {
  item: it, gates, connected: true, onRunAction: () => undefined, onOpenDetail: () => undefined,
}))
const noopComposer = {
  connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {},
  transport: { attachmentPreview: () => '' }, onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
  onSend: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  onConfigureModel: () => undefined,
}

describe('cardActions projection', () => {
  it('projects approval, review and clarify gates with their own shapes', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(ids(approval)).toEqual(['gate:approve', 'gate:reject', 'quick'])
    expect(approval[0]).toMatchObject({ kind: 'command', tone: 'primary' })
    expect(approval[1].confirm).toBeTruthy()
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('review')]))).toEqual(['gate:accept', 'gate:rework', 'quick'])
    const clarify = cardActions(item({ state: 'waiting' }), [gate('clarify')])
    expect(ids(clarify)).toEqual(['gate:answer', 'quick'])
    expect(clarify[0].input).toMatchObject({ required: true })
  })

  it('projects cancel only while running, links for artifacts, and the quick input only for continuable states', () => {
    expect(ids(cardActions(item({ state: 'working' }), []))).toEqual(['cancel'])
    expect(cardActions(item({ state: 'working' }), [])[0]).toMatchObject({ tone: 'danger' })
    expect(ids(cardActions(item({ state: 'queued' }), []))).toEqual(['cancel'])
    const withArtifacts = cardActions(item({ artifacts: [
      { kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '报告' },
      { kind: 'file', uri: '/api/v1/user/artifacts/b', sha256: 'b', title: '附件' },
    ] }), [])
    expect(ids(withArtifacts)).toEqual(['artifact:a', 'artifact:b', 'quick'])
    expect(ids(cardActions(item({ state: 'done' }), []))).toEqual(['quick'])
    expect(cardActions(item({ state: 'done' }), [])[0].label).toBe('补充说明')
  })

  it('ignores closed gates and gates of other tasks', () => {
    expect(ids(cardActions(item({ state: 'waiting' }), [{ ...gate('approval'), state: 'resolved' }]))).toEqual(['quick'])
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('approval', 'tsk_other')]))).toEqual(['quick'])
  })

  it('binds the execution context from the task and its open gate', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(actionContext(item({ state: 'waiting' }), [gate('approval')], approval[0])).toEqual({ taskId: 'tsk_1', gateId: 'gat_approval', decision: 'approve' })
  })

  it('gives each silent card exactly one short entry capsule', () => {
    expect(entryLabel(item({ state: 'waiting' }), [gate('approval')])).toBe('批准')
    expect(entryLabel(item({ state: 'waiting' }), [gate('review')])).toBe('验收')
    expect(entryLabel(item({ state: 'waiting' }), [gate('clarify')])).toBe('回答')
    expect(entryLabel(item({ state: 'working' }), [])).toBe('中断')
    expect(entryLabel(item({ state: 'done' }), [])).toBeNull()
    expect((card(item({ state: 'waiting', priority: 0 }), [gate('approval')]).match(/class="card-action card-action--default card__entry"/g) ?? []).length).toBe(1)
    expect(card(item({ state: 'waiting', priority: 0 }), [gate('approval')])).toContain('P0')
    expect(card(item({ state: 'done', priority: 2 }), [])).not.toContain('P2')
  })
})

describe('CardActionBar renders by kind only', () => {
  const render = (actions: readonly CardAction[]) => renderToStaticMarkup(createElement(CardActionBar, { actions, context: { taskId: 'tsk_1', gateId: null }, onRun: () => undefined }))
  it('shows immediate commands and confirmed ones behind a second step', () => {
    const html = render([{ id: 'a', kind: 'command', label: '甲', tone: 'primary' }, { id: 'b', kind: 'command', label: '乙', tone: 'danger', confirm: '确认吗？' }])
    expect(html).toContain('card-action--primary')
    expect(html).toContain('>乙</button>')
    expect(html).not.toContain('确认吗？')
  })
  it('renders inline and labelled inputs and real anchors', () => {
    const field: CardAction = { id: 'f', kind: 'followup', label: '补充说明', tone: 'default', input: { placeholder: '追加…', required: true } }
    expect(render([field])).not.toContain('placeholder="追加…"')
    expect(renderToStaticMarkup(createElement(CardActionBar, { actions: [field], context: { taskId: 'tsk_1', gateId: null }, inline: true, onRun: () => undefined }))).toContain('card__quick-send')
    const link: CardAction = { id: 'artifact:a', kind: 'link', label: '报告', tone: 'default', href: '/api/v1/user/artifacts/a' }
    const anchor = renderToStaticMarkup(createElement(CardActionBar, { actions: [link], context: { taskId: 'tsk_1', gateId: null }, onRun: () => undefined, resolveHref: (href: string) => `/pivot2${href}` }))
    expect(anchor).toContain('href="/pivot2/api/v1/user/artifacts/a"')
    expect(anchor).toContain('target="_blank"')
  })
})

describe('official E5 silent card', () => {
  it('keeps the fixed structure: head, two body lines, one entry, one input capsule', () => {
    const html = card(item({ state: 'working', priority: 1 }))
    expect(html).toContain('status-icon')
    expect(html).toContain('进行中')
    expect(html).toContain('P1')
    expect(html).toContain('card__line')
    expect(html).toContain('card__entry')
    expect(html).toContain('card__input-capsule')
    expect(html).toContain('capsule__clip')
    expect(html).toContain('capsule__send')
    expect(html).not.toContain('card-action--primary')
    expect(html).not.toContain('确认批准')
  })
  it('splits long body copy evenly without orphan characters', () => {
    const lines = twoLines('将授权工人向 staging 推送鉴权中间件修复，批准后不可自动撤回。')
    expect(lines).toHaveLength(2)
    expect(Math.abs(lines[0].length - lines[1].length)).toBeLessThan(10)
    expect(lines[1].length).toBeGreaterThan(1)
  })
  it('uses official 12px status glyph colours only on the icon', () => {
    expect(card(item({ state: 'failed' }), [])).toContain('data-status="blocked"')
    expect(card(item({ state: 'waiting' }), [gate('review')])).toContain('data-status="review"')
    expect(card(item({ state: 'done' }), [])).toContain('data-status="done"')
  })
})

describe('official confirmation sheet', () => {
  const sheet = (action: CardAction) => renderToStaticMarkup(createElement(CardSheet, {
    item: item({ state: 'waiting', priority: 0 }), gate: gate('approval'), actions: cardActions(item({ state: 'waiting' }), [gate('approval')]).filter((a) => a.kind === 'command'),
    initial: action, connected: true, onRun: () => undefined, onClose: () => undefined,
  }))
  it('has the official title, one close, two balanced lines, an input capsule and a primary CTA', () => {
    const html = sheet(cardActions(item({ state: 'waiting' }), [gate('approval')])[0])
    expect(html).toContain('class="card-sheet"')
    expect(html).toContain('确认批准')
    expect((html.match(/card-sheet__close/g) ?? []).length).toBe(1)
    expect((html.match(/card-sheet__line/g) ?? []).length).toBe(2)
    expect(html).toContain('补充说明…')
    expect(html).toContain('card-action--primary')
    expect(html).not.toContain('取消</button>')
  })
  it('covers approval / reject / accept / interrupt / rework / answer titles', () => {
    const kinds = ['gate:approve', 'gate:reject', 'gate:accept', 'cancel', 'gate:rework', 'gate:answer']
    for (const id of kinds) expect(sheetTitle({ id, kind: 'command', label: '', tone: 'default' })).toMatch(/^确认/)
    expect(sheet(cardActions(item({ state: 'working' }), [])[0])).toContain('确认中断')
  })
  it('uses danger ink only on the CTA, never on the title', () => {
    const html = sheet(cardActions(item({ state: 'waiting' }), [gate('approval')])[1])
    expect(html).toContain('data-sheet-kind="gate:reject"')
    expect(html).toContain('card-action--danger')
    expect(html).toContain('card-sheet__title')
  })
})

describe('official bottom composer', () => {
  const render = (props: Partial<typeof noopComposer> = {}) => renderToStaticMarkup(createElement(MissionComposer, { ...noopComposer, ...props }))
  it('is one capsule with the [+][主脑][工作机] toolbar and a round send button', () => {
    const html = render()
    expect(html).toContain('mission-composer__toolbar')
    expect(html).toContain('主脑')
    expect(html).toContain('工作机')
    expect(html).toContain('mission-composer__submit')
    expect(html).not.toContain('停止')
    expect(html).not.toContain('mission-composer__stop')
    expect(html).toContain('mission-composer__status')
    expect(html).toContain('下发指令，可添加资料或 @ 引用任务…')
  })
  it('has no product-word labels and lets both model pickers select', () => {
    const html = render({ preferences: { 'model.available.a': '模型甲', 'model.main': '模型甲' } })
    for (const word of ['Cursor', 'Codex', 'OpenAI', 'Multica']) expect(html).not.toContain(word)
    const picker = renderToStaticMarkup(createElement(MissionComposer, {
      ...noopComposer, preferences: { 'model.available.a': '模型甲' },
    }))
    expect(picker).toContain('aria-expanded="false"')
  })
  it('silently disables send and changes the placeholder when offline', () => {
    const html = render({ connected: false })
    expect(html).toContain('控制面未连接，暂不可发送')
    expect(html).toContain('disabled=""')
  })
})

describe('wall rendering', () => {
  it('caps the completed column at 20 cards and says how many are hidden', () => {
    const many = Array.from({ length: 31 }, (_, index) => item({ id: `tsk_${index}`, updated_at: `2026-12-05T00:${String(index).padStart(2, '0')}:00Z` }))
    const html = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: { bucket: 'completed', title: '已完成', items: many }, gates: [], connected: true, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect((html.match(/data-mission-card-id=/g) ?? []).length).toBe(20)
    expect(html).toContain('还有 11 条已完成任务')
  })
  it('keeps the homepage free of banners and the two columns when disconnected', () => {
    const view = { ...INITIAL_STATE, connected: true, items: [item()], gates: [gate('clarify', null)] }
    const html = renderToStaticMarkup(createElement(MissionControlStage, { view, dispatch: {} as never, theme: 'light-frost' }))
    expect(html).not.toContain('data-clarify-gate')
    expect(html).not.toContain('mission-clarify')
    expect(html).not.toContain('等待回答')
    expect((html.match(/data-mission-section=/g) ?? []).length).toBe(2)
    const offline = renderToStaticMarkup(createElement(MissionControlStage, { view: { ...view, connected: false }, dispatch: {} as never, theme: 'light-frost' }))
    expect(offline).toContain('data-mission-offline')
    expect(offline).toContain('archive-fold')
    expect(offline).toContain('data-mission-board="true"')
  })
})

describe('terminal outcomes are not done', () => {
  it('puts cancelled and failed tasks in their own bucket', () => {
    const proj = buildMissionProjection([item({ id: 'a', state: 'done' }), item({ id: 'b', state: 'cancelled' }), item({ id: 'c', state: 'failed' })], 'all', '')
    expect(proj.counts).toEqual({ all: 3, attention: 0, running: 0, completed: 1, archived: 2 })
    expect(classifyBucket(item({ state: 'failed' }))).toBe('archived')
  })
})

describe('topbar', () => {
  const base = {
    connected: true, paused: false, onlineWorkers: 2, workerTotal: 3, plugins: [], filter: 'all' as const,
    counts: { all: 5, attention: 1, running: 2, completed: 1, archived: 1 }, searchQuery: '', notesOpen: false, notesText: '', theme: 'light-frost' as const,
    onSelectFilter: () => undefined, onSearchChange: () => undefined, onToggleNotes: () => undefined, onNotesTextChange: () => undefined,
    onSendNotesToComposer: () => undefined, onTogglePause: () => undefined, onToggleTheme: () => undefined, onOpenWorkbench: () => undefined,
    onOpenSettings: () => undefined, onBrandClick: () => undefined,
  }
  it('keeps the offline label and five filter pills', () => {
    expect(renderToStaticMarkup(createElement(ConsoleTopbar, base))).toContain('在线 · 2 执行机')
    expect(renderToStaticMarkup(createElement(ConsoleTopbar, { ...base, connected: false }))).toContain('离线 · 无真实数据')
  })
  it('counts only workers usable and seen in the last 10 minutes', () => {
    const now = Date.parse('2026-12-05T00:00:00Z')
    const worker = (lastSeen: string | null, extra: Partial<{ paused: boolean; revoked: boolean }> = {}) => ({ id: 'w', name: 'w', labels: {}, capacity: 1, revoked: false, paused: false, last_seen_at: lastSeen, ...extra })
    expect(activeWorkerCount([worker('2026-12-04T23:55:00Z'), worker('2026-12-04T23:40:00Z'), worker('2026-12-04T23:58:00Z', { paused: true }), worker(null)], now)).toBe(1)
  })
})
