/** Focused checks for cross-column identity, sheet presence and running loader. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { WorkItemDto } from '../src/contracts/api'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { MissionCard } from '../src/features/mission/MissionCard'
import { CardSheet } from '../src/features/mission/CardSheet'
import { cardActions } from '../src/features/mission/cardActions'
import { MOTION_DUR, MOTION_EASE, cardLayout, sheetMotion, sheetPresence } from '../src/features/mission/boardMotion'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { statusOf } from '../src/ui/StatusIcon'

const css = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const missionCss = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const tokens = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
const column = (bucket: 'attention' | 'running' | 'completed' | 'archived', items: readonly WorkItemDto[]) => renderToStaticMarkup(createElement(MissionBoardColumn, {
  section: { bucket, title: bucket, items }, gates: [], connected: true, onOpenDetail: () => undefined,
}))
const card = (it: WorkItemDto) => renderToStaticMarkup(createElement(MissionCard, {
  item: it, gates: [], connected: true, onOpenDetail: () => undefined,
}))
/** The section an item's stable data-mission-card-id is projected into. */
function bucketOf(html: string, id: string): string | null {
  const sections = html.split('data-mission-section="').slice(1)
  const hit = sections.find((section) => section.includes(`data-mission-card-id="${id}"`))
  return hit ? hit.slice(0, hit.indexOf('"')) : null
}

describe('cross-column FLIP keeps a stable card identity', () => {
  it('projects one item from 进行中 to 待拍板 without changing its id, and keeps siblings reflowable', () => {
    const running = item({ id: 'tsk_move', state: 'working' })
    const sibling = item({ id: 'tsk_sibling', state: 'working' })
    const before = buildMissionProjection([running, sibling])
    const after = buildMissionProjection([item({ id: 'tsk_move', state: 'waiting' }), sibling])
    expect(before.sections.find(s => s.id === 'running')!.items.map((i) => i.id)).toEqual(['tsk_move', 'tsk_sibling'])
    expect(after.sections.find(s => s.id === 'attention')!.items.map((i) => i.id)).toEqual(['tsk_move'])
    expect(after.sections.find(s => s.id === 'running')!.items.map((i) => i.id)).toEqual(['tsk_sibling'])

    const initial = column('running', before.sections.find(s => s.id === 'running')!.items)
    const moved = column('attention', after.sections.find(s => s.id === 'attention')!.items)
    expect(initial).toContain('data-mission-card-id="tsk_move"')
    expect(moved).toContain('data-mission-card-id="tsk_move"')
    expect(bucketOf(initial, 'tsk_move')).toBe('running')
    expect(bucketOf(moved, 'tsk_move')).toBe('attention')
    expect(cardLayout('tsk_move', false).layoutId).toBe('mission-card:tsk_move')
    expect(cardLayout('tsk_move', false).layout).toBe(true)
    expect(cardLayout('tsk_move', true)).toEqual({ layout: false })
    expect(cardLayout('tsk_sibling', false).layoutId).not.toBe(cardLayout('tsk_move', false).layoutId)
    expect(initial.match(/data-mission-card-id=/g)).toHaveLength(2)
  })
  it('keeps 受阻 as a card status and places it in 待你处理 (four columns)', () => {
    const blocked = item({ id: 'tsk_blocked', state: 'working', blocker: '缺凭据' })
    const proj = buildMissionProjection([blocked], 'all', '')
    expect(proj.sections.map((s) => s.id)).toEqual(['attention', 'running', 'completed', 'archived'])
    expect(proj.sections.find(s => s.id === 'attention')!.items.map((i) => i.id)).toEqual(['tsk_blocked'])
    expect(statusOf(blocked)).toBe('blocked')
    expect(column('running', [blocked])).toContain('data-status="blocked"')
    expect(bucketOf(column('running', [blocked]), 'tsk_blocked')).toBe('running')
  })
})

describe('sheet enter + exit and the official running loader', () => {
  it('uses CSS sheet-in for enter and a Motion exit with the same 180ms/ease rhythm', () => {
    expect(missionCss).toContain('animation: sheet-in var(--dur-med) var(--ease-out)')
    expect(sheetPresence(false).initial).toEqual(sheetMotion.initial)
    expect(sheetPresence(false).exit).toEqual(sheetMotion.exit)
    expect(sheetPresence(false).transition).toEqual({ duration: MOTION_DUR.med, ease: MOTION_EASE })
    expect(sheetPresence(true).initial).toBe(false)
    expect(sheetPresence(true).transition).toEqual({ duration: 0 })
    expect(css).toContain('sheet-in')
    expect(tokens).toContain('--dur-med: 180ms;')
    expect(main.indexOf('board-motion.css')).toBeGreaterThan(main.indexOf('mission.css'))
    const sheet = renderToStaticMarkup(createElement(CardSheet, {
      item: item(), gate: undefined, actions: cardActions(item(), []),
      initial: cardActions(item(), [])[0], connected: true, onRun: () => undefined, onClose: () => undefined,
    }))
    expect(sheet).toContain('class="card-sheet"')
    expect(sheet).toContain('aria-label="关闭"')
    expect(sheet).not.toContain('取消</button>')
  })
  it('keeps the 12px loader-circle + status-spin + #1F8A65, with no second spinner', () => {
    const html = card(item({ state: 'working' }))
    expect(statusOf(item({ state: 'working' }))).toBe('running')
    expect(html).toContain('data-status="running"')
    expect(html).toContain('status-icon')
    expect(html).toContain('loader-circle')
    expect(html.indexOf('data-status="running"')).toBeLessThan(html.indexOf('card__goal'))
    expect(missionCss).toContain(".status-icon[data-status='running'] { color: var(--status-running); animation: status-spin 1s linear infinite; }")
    expect(tokens).toContain('--status-running: #1F8A65;')
    expect(missionCss).toContain('.status-icon { flex: none; width: 12px; height: 12px;')
    expect(html).not.toContain('class="spinner"')
  })
  it('does not change geometry, the four official columns or the reduced-motion rules', () => {
    expect(missionCss).toMatch(/\.col__list \{[^}]*display: flex; flex-direction: column; gap: var\(--pivot-card-stack-gap\)/)
    expect(missionCss).not.toContain('656px')
    expect(missionCss).toContain(".card__host[data-sheet-open='true'] { height: 240px; }")
    expect(missionCss).toMatch(/\.card \{[^}]*width: var\(--pivot-card-w\)/)
    expect(css).not.toContain('grid-template-columns')
    expect(css).toContain('@media (prefers-reduced-motion: reduce)')
    expect(css).toContain('var(--dur-fast) var(--ease-out)')
    expect(card(item({ state: 'working' }))).not.toContain('Stop')
  })
})
