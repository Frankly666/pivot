import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CardAction, GateDto, WorkItemDto } from '../src/contracts/api'
import { actionContext, cardActions, entryLabel } from '../src/features/mission/cardActions'
import { MissionCard, twoLines } from '../src/features/mission/MissionCard'
import { CardSheet, sheetTitle } from '../src/features/mission/CardSheet'
import { BoardArchiveFold } from '../src/features/mission/MissionBoardColumn'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { composerEnterIntent, sheetKeyIntent } from '../src/features/mission/keyboardIntent'
import { classifyBucket } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { activeWorkerCount, ConsoleTopbar } from '../src/ui/ConsoleTopbar'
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
  item: it, gates, connected: true, onOpenDetail: () => undefined,
}))

describe('cardActions projection', () => {
  // SA-62 W-A07: `task:cancel` is a peek-internal sheet command (card face
  // still has no action row); these action-id lists are the peek projection.
  const CANCEL = 'task:cancel'
  it('projects approval, review and clarify gates with their own shapes', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(ids(approval)).toEqual(['gate:approve', 'gate:reject', CANCEL, 'quick'])
    expect(approval[0]).toMatchObject({ kind: 'command', tone: 'primary' })
    expect(approval[1].confirm).toBeTruthy()
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('review')]))).toEqual(['gate:accept', 'gate:rework', CANCEL, 'quick'])
    const clarify = cardActions(item({ state: 'waiting' }), [gate('clarify')])
    expect(ids(clarify)).toEqual(['gate:answer', CANCEL, 'quick'])
    expect(clarify[0].input).toMatchObject({ required: true })
  })

  it('opens supplemental sheets while running, links for artifacts, and keeps the quick input', () => {
    expect(ids(cardActions(item({ state: 'working' }), []))).toEqual(['sheet:supplement', CANCEL, 'quick'])
    expect(cardActions(item({ state: 'working' }), [])[0]).toMatchObject({ kind: 'sheet', tone: 'default' })
    expect(ids(cardActions(item({ state: 'queued' }), []))).toEqual(['sheet:supplement', CANCEL, 'quick'])
    const withArtifacts = cardActions(item({ artifacts: [
      { kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '报告' },
      { kind: 'file', uri: '/api/v1/user/artifacts/b', sha256: 'b', title: '附件' },
    ] }), [])
    expect(ids(withArtifacts)).toEqual(['sheet:detail', 'artifact:a', 'artifact:b', 'quick'])
    expect(ids(cardActions(item({ state: 'done' }), []))).toEqual(['sheet:detail', 'quick'])
    expect(cardActions(item({ state: 'done' }), []).find((action) => action.kind === 'followup')?.label).toBe('补充说明')
  })

  it('ignores closed gates and gates of other tasks', () => {
    expect(ids(cardActions(item({ state: 'waiting' }), [{ ...gate('approval'), state: 'resolved' }]))).toEqual([CANCEL, 'quick'])
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('approval', 'tsk_other')]))).toEqual([CANCEL, 'quick'])
  })

  it('binds the execution context from the task and its open gate', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(actionContext(item({ state: 'waiting' }), [gate('approval')], approval[0])).toEqual({ taskId: 'tsk_1', gateId: 'gat_approval', decision: 'approve' })
  })

  it('keeps the official entry wording in cardActions/entryLabel, not on the card face', () => {
    expect(entryLabel(item({ state: 'waiting' }), [gate('approval')])).toBe('打开拍板…')
    expect(entryLabel(item({ state: 'waiting' }), [gate('review')])).toBe('打开验收…')
    expect(entryLabel(item({ state: 'waiting' }), [gate('clarify')])).toBe('补充说明…')
    expect(entryLabel(item({ state: 'working' }), [])).toBe('补充说明…')
    expect(entryLabel(item({ state: 'working', blocker: '缺凭据' }), [])).toBe('补充说明…')
    expect(entryLabel(item({ state: 'done' }), [])).toBe('查看详情…')
    expect(card(item({ state: 'waiting', priority: 0 }), [gate('approval')])).not.toContain('card-action')
    const blocked = card(item({ state: 'working', blocker: '缺凭据' }), [])
    expect(blocked).not.toContain('补充说明…')
    expect(blocked).toContain('受阻')
    expect(card(item({ state: 'waiting', priority: 0 }), [gate('approval')])).toContain('P0')
    expect(card(item({ state: 'done', priority: 2 }), [])).not.toContain('P2')
  })
})

describe('official E5 silent card', () => {
  it('keeps only the info shell: head / title / body lines, no kernel chrome', () => {
    const html = card(item({ state: 'working', priority: 1 }))
    expect(html).toContain('status-icon')
    expect(html).toContain('执行中')
    expect(html).toContain('P1')
    expect(html).toContain('card__line')
    expect(html).not.toContain('card__identifier')
    for (const word of ['card__entry', 'card__input-capsule', 'capsule__clip', 'capsule__send', 'card-action--primary', 'card__quick-input', '确认批准']) expect(html).not.toContain(word)
  })
  it('splits long body copy evenly without orphan characters', () => {
    const lines = twoLines('将授权工人向 staging 推送鉴权中间件修复，批准后不可自动撤回。')
    expect(lines).toHaveLength(2)
    expect(Math.abs(lines[0].length - lines[1].length)).toBeLessThan(10)
    expect(lines[1].length).toBeGreaterThan(1)
  })
  it('uses official 12px status glyph colours only on the icon', () => {
    expect(card(item({ state: 'failed' }), [])).toContain('data-status="failed"')
    expect(card(item({ state: 'failed' }), [])).toContain('已失败')
    expect(card(item({ state: 'failed' }), [])).not.toContain('受阻')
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
  it('covers approval / reject / accept / rework / answer titles and local supplemental sheets', () => {
    const kinds = ['gate:approve', 'gate:reject', 'gate:accept', 'sheet:detail', 'sheet:supplement', 'gate:rework', 'gate:answer']
    for (const id of kinds.filter((id) => id.startsWith('gate:'))) expect(sheetTitle({ id, kind: 'command', label: '', tone: 'default' })).toMatch(/^确认/)
    expect(sheet(cardActions(item({ state: 'working' }), [])[0])).toContain('发送补充')
  })
  it('uses danger ink only on the CTA, never on the title', () => {
    const html = sheet(cardActions(item({ state: 'waiting' }), [gate('approval')])[1])
    expect(html).toContain('data-sheet-kind="gate:reject"')
    expect(html).toContain('card-action--danger')
    expect(html).toContain('card-sheet__title')
  })
  it('prefers the action input placeholder over the default wording', () => {
    const answer = cardActions(item({ state: 'waiting' }), [gate('clarify')])[0]
    expect(sheet(answer)).toContain('placeholder="回答这个问题…"')
    expect(sheet(answer)).not.toContain('placeholder="补充说明…"')
  })
  it('disables the CTA offline but keeps the supplemental input editable', () => {
    const html = renderToStaticMarkup(createElement(CardSheet, {
      item: item(), gate: undefined, actions: [], initial: cardActions(item({ state: 'working' }), [])[0],
      connected: false, onRun: () => undefined, onClose: () => undefined,
    }))
    expect(html).toContain('card-sheet__cta')
    expect(html).toContain('disabled=""')
    expect(html).not.toContain('<input disabled=""')
  })
})

describe('keyboard intents', () => {
  const key = (overrides: Partial<Parameters<typeof composerEnterIntent>[0]> = {}) => ({ key: 'Enter', shiftKey: false, ctrlKey: false, metaKey: false, repeat: false, ...overrides })
  it('sends on plain desktop Enter and on Ctrl/Cmd+Enter for coarse pointers', () => {
    expect(composerEnterIntent(key(), false)).toEqual({ prevent: true, submit: true })
    expect(composerEnterIntent(key({ ctrlKey: true }), true)).toEqual({ prevent: true, submit: true })
    expect(composerEnterIntent(key({ metaKey: true }), true)).toEqual({ prevent: true, submit: true })
    expect(composerEnterIntent(key(), true)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ ctrlKey: true }), false)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ metaKey: true }), false)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ repeat: true }), false)).toEqual({ prevent: true, submit: false })
    expect(composerEnterIntent(key({ repeat: true, ctrlKey: true }), true)).toEqual({ prevent: true, submit: false })
    expect(composerEnterIntent(key({ shiftKey: true }), false)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ shiftKey: true, ctrlKey: true }), true)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ key: 'Escape' }), false)).toEqual({ prevent: false, submit: false })
  })
  it('guards IME, repeats and offline Enter while keeping Escape close', () => {
    const state = { key: 'Enter', repeat: false, isComposing: false, composing: false, keyCode: 0 }
    const intent = (overrides: Partial<typeof state>, connected = true) => sheetKeyIntent({ ...state, ...overrides }, connected)
    expect(intent({})).toEqual({ prevent: true, submit: true, close: false })
    expect(intent({ isComposing: true })).toEqual({ prevent: false, submit: false, close: false })
    expect(intent({ composing: true })).toEqual({ prevent: false, submit: false, close: false })
    expect(intent({ keyCode: 229 })).toEqual({ prevent: false, submit: false, close: false })
    expect(intent({ repeat: true })).toEqual({ prevent: true, submit: false, close: false })
    expect(intent({}, false)).toEqual({ prevent: true, submit: false, close: false })
    expect(intent({ key: 'Escape' })).toEqual({ prevent: true, submit: false, close: true })
    expect(intent({ key: 'a' })).toEqual({ prevent: false, submit: false, close: false })
  })
})

describe('wall rendering', () => {
  it('caps the 已完成 group inside the archive fold at 20 cards and says how many are hidden', () => {
    const many = Array.from({ length: 31 }, (_, index) => item({ id: `tsk_${index}`, updated_at: `2026-12-05T00:${String(index).padStart(2, '0')}:00Z` }))
    const html = renderToStaticMarkup(createElement(BoardArchiveFold, {
      history: { completed: many, archived: [], count: many.length }, open: true, onToggle: () => undefined, gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect((html.match(/data-mission-card-id=/g) ?? []).length).toBe(20)
    expect(html).toContain('还有 11 条已完成任务')
  })
  it('separates local drafts from four kernel groups in four tracks and preserves the offline banner', () => {
    const view = { ...INITIAL_STATE, connected: true, items: [item(), item({ id: 'previous', state: 'cancelled' })], gates: [gate('clarify', null)] }
    const html = renderToStaticMarkup(createElement(MissionControlStage, { view, dispatch: {} as never, theme: 'light-frost' }))
    expect(html).not.toContain('data-clarify-gate')
    expect(html).not.toContain('mission-clarify')
    expect(html).not.toContain('等待回答')
    const tracks = [...html.matchAll(/data-mission-column-id="([^"]+)"/g)].map(match => match[1])
    const groups = [...html.matchAll(/data-mission-section="([^"]+)"/g)].map(match => match[1])
    expect(tracks).toEqual(['todo', 'running', 'attention', 'completed'])
    expect(groups).toEqual(['todo', 'running', 'attention', 'completed', 'archived'])
    expect(html).toContain('data-board-action="create-todo"')
    expect(html).toContain('data-board-group="archived"')
    const offline = renderToStaticMarkup(createElement(MissionControlStage, { view: { ...view, connected: false, initialSnapshot: undefined }, dispatch: {} as never, theme: 'light-frost' }))
    expect(offline).toContain('data-mission-offline')
    expect(offline).toContain('data-mission-section="archived"')
    expect(offline).toContain('<strong>控制面未连接</strong> — 暂不可发送或派发任务')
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
    expect(renderToStaticMarkup(createElement(ConsoleTopbar, base))).toContain('在线 · 2 worker')
    expect(renderToStaticMarkup(createElement(ConsoleTopbar, { ...base, connected: false }))).toContain('离线 · 无真实数据')
  })
  it('counts only workers usable and seen in the last 10 minutes', () => {
    const now = Date.parse('2026-12-05T00:00:00Z')
    const worker = (lastSeen: string | null, extra: Partial<{ paused: boolean; revoked: boolean }> = {}) => ({ id: 'w', name: 'w', labels: {}, capacity: 1, revoked: false, paused: false, last_seen_at: lastSeen, ...extra })
    expect(activeWorkerCount([worker('2026-12-04T23:55:00Z'), worker('2026-12-04T23:40:00Z'), worker('2026-12-04T23:58:00Z', { paused: true }), worker(null)], now)).toBe(1)
  })
})
