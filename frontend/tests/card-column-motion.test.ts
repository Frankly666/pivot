import { createTiles, flight } from '../src/features/mission/CardExitParticles'
import { parseWaveStops, waveAt, waveGeometry } from '../src/features/mission/ShockwaveLayer'
import { transitions } from '../src/features/mission/BoardTransitions'
/** Focused checks for cross-column identity, sheet presence and running loader. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { GateDto, WorkItemDto } from '../src/contracts/api'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { MissionCard } from '../src/features/mission/MissionCard'
import { sessionGateCard } from '../src/features/mission/sessionGates'
import { CardSheet } from '../src/features/mission/CardSheet'
import { cardActions } from '../src/features/mission/cardActions'
import { MOTION_DUR, MOTION_EASE, sheetMotion, sheetPresence } from '../src/features/mission/boardMotion'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { statusOf } from '../src/ui/StatusIcon'
import { conciseSummary } from '../src/features/mission/summaryText'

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
const card = (it: WorkItemDto, gates: readonly GateDto[] = []) => renderToStaticMarkup(createElement(MissionCard, {
  item: it, gates, connected: true, onOpenDetail: () => undefined,
}))

describe('board card metadata identifies the source, not an inferred outcome', () => {
  const active_job = {
    worker_name: '校验节点', worker_id: 'w1', job_id: 'job1', job_state: 'leased', executor: 'codex',
    started_at: null, completed_at: null, attempts: 1, fencing_token: 1,
  }
  it('renders a queued card with a clock, not a spinning worker or a guessed node', () => {
    const html = card(item({ state: 'queued' }))
    expect(html).toContain('排队中')
    expect(html).toContain('data-status="queued"')
    expect(html).toContain('lucide-clock-3')
    expect(html).not.toContain('执行中')
    expect(html).not.toContain('执行节点：')
  })
  it('keeps progress, status and update time separate from the node', () => {
    const html = card(item({ state: 'working', priority: 1, goal: '抽查移动端适配结果',
      latest_result: '已汇总 12 项样本，当前无差异。', updated_at: '2026-12-14T09:20:00Z', active_job }))
    expect(html).toContain('执行节点：校验节点 · 插件：x')
    expect(html).toContain('card__avatar--agent')
    expect(html).toContain('aria-label="Codex"')
    expect(html).toContain('>校验节点<')
    expect(html).not.toContain('>Codex · 校验节点<')
    expect(html).not.toContain('>校</span>')
    expect(html).toContain('执行中')
    expect(html).toContain('已汇总 12 项样本，当前无差异。')
    expect(html).toContain('aria-label="更新于 ')
    expect(card(item({ active_job: { ...active_job, job_state: 'done' } }))).toContain('最近节点：校验节点')
    expect(card(item({ state: 'queued', active_job: { ...active_job, job_state: 'pending' } }))).toContain('关联节点：校验节点')
  })
  it('shows real agent marks and models instead of identical worker-local labels', () => {
    const localJob = { ...active_job, worker_name: 'worker-local', executor: 'claude-code', job_state: 'done' }
    const std = card(item({ active_job: localJob, model_policy: { executor: 'claude-code', model: 'workbuddy/hy4std' } }))
    const flash = card(item({ active_job: localJob, model_policy: { executor: 'claude-code', model: 'workbuddy/hy4flash' } }))
    const iconOnly = card(item({ active_job: localJob, model_policy: { executor: 'claude-code' } }))
    expect(std).toContain('aria-label="Claude Code"')
    expect(std).toContain('<span class="card__agent-name">hy4std</span>')
    expect(std).not.toContain('<span class="card__agent-name">Claude Code')
    expect(std).toContain('最近节点：worker-local')
    expect(flash).toContain('<span class="card__agent-name">hy4flash</span>')
    expect(iconOnly).toContain('aria-label="Claude Code"')
    expect(iconOnly).not.toContain('card__agent-name')
    const unknown = card(item({ active_job: { ...localJob, executor: 'shell' } }))
    expect(unknown).toContain('lucide-monitor')
    expect(unknown).toContain('>worker-local<')
  })
  it('extracts a concise one-line conclusion while keeping full detail behind hover/tap triggers', () => {
    expect(conciseSummary('已完成只读核查并交付完整正文报告（全程只读，未改动任何文件）。项目根限定为 /repo；结论：收集卡翻转用的是项目自研「Direct Flip」方案——业务容器 CollectCardFlipContainer。'))
      .toBe('收集卡翻转用的是项目自研「Direct Flip」方案')
    expect(conciseSummary('只读核查报告已交付（产物 27883 字节），正文含原始输入与业务问题。'))
      .toBe('只读核查报告已交付')
    expect(conciseSummary('已完成只读排查。结论：打卡主页“收集卡翻转”实际使用的是 /repo/View.kt。'))
      .toBe('打卡主页“收集卡翻转”实际使用的是 /repo/View.kt。')
    expect(conciseSummary('只读核对报告已由执行方交付（全程只读、未修改任何文件），同一份正文完整包含：原始输入。'))
      .toBe('只读核对报告已由执行方交付')
    expect(conciseSummary('## 结论\n打卡主页使用 **Direct Flip** 方案。\n- 细节 1'))
      .toBe('打卡主页使用 **Direct Flip** 方案。')
    const long = '已完成只读核查并交付完整正文报告（全程只读，未改动任何文件）。结论：收集卡翻转用的是项目自研「Direct Flip」方案——业务容器调用自研组件完成 3D 翻面。'
    const html = card(item({ active_job: { ...active_job, worker_name: 'worker-local', executor: 'claude-code', job_state: 'done' }, latest_result: long }))
    expect(html).toContain('data-has-detail="true"')
    expect(html).toContain('class="card__summary-more"')
    expect(html).toContain('aria-label="查看详细结论"')
    expect(html).toContain('收集卡翻转用的是项目自研「Direct Flip」方案')
    expect(html).not.toContain('完成 3D 翻面')
    const brief = card(item({ latest_result: '已处理完成。' }))
    expect(brief).not.toContain('data-has-detail="true"')
    expect(brief).not.toContain('card__summary-more')
  })
  it('names an access scope or session without assigning a fictitious node', () => {
    const html = card(item({ active_job: { ...active_job, worker_name: null } }))
    expect(html).toContain('任务权限：只读任务')
    expect(html).toContain('lucide-eye')
    expect(html).not.toContain('>只</span>')
    expect(html).not.toContain('更新于')
    expect(card(item({ access: 'worktree' }))).toContain('任务权限：工作区任务')
    expect(card(item({ access: 'external' }))).toContain('任务权限：外部操作')
    const gate: GateDto = { id: 'ask', session_id: 'user:primary', task_id: null, kind: 'clarify',
      payload: { question: '选择哪一周？' }, state: 'open', expires_at: null, resolved_by: null, created_at: '' }
    const session = card(sessionGateCard(gate), [gate])
    expect(session).toContain('会话澄清 · Super Agent')
    expect(session).not.toContain('只读任务')
  })
})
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
    const previous = { lanes: new Map([['tsk_move', 'running'], ['tsk_sibling', 'running']]), connected: true, dragging: false, scope: 'session:1' }
    const current = { ...previous, lanes: new Map([['tsk_move', 'attention'], ['tsk_sibling', 'running']]) }
    expect(transitions(previous, current)).toEqual(['tsk_move'])
    expect(transitions(current, current)).toEqual([])
    expect(transitions(previous, { ...current, scope: 'session:2' })).toEqual([])
    expect(transitions(previous, { ...current, dragging: true })).toEqual([])
    expect(transitions(previous, { ...current, connected: false })).toEqual([])
    expect(transitions({ ...previous, lanes: new Map() }, current)).toEqual([])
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

describe('calibre surface motion', () => {
  it('parses minified hex and rgb wave stops', () => {
    const hex = parseWaveStops(['#6e96ff', '#b482ff', '#69f', 'rgb(255 180 120)'])
    expect(hex).not.toBeNull()
    expect(Array.from(hex!)).toEqual(Array.from(Float32Array.from([
      0x6e / 255, 0x96 / 255, 1,
      0xb4 / 255, 0x82 / 255, 1,
      0x66 / 255, 0x99 / 255, 1,
      1, 180 / 255, 120 / 255,
    ])))
    expect(parseWaveStops(['rgb(110, 150, 255)', 'rgb(180, 130, 255)', 'rgb(255, 130, 190)', 'rgba(255, 180, 120, 0.8)'])?.length).toBe(12)
    expect(parseWaveStops(['#6e96ff', 'invalid', '#fff', '#000'])).toBeNull()
    expect(parseWaveStops(['#6e96ff'])).toBeNull()
  })

  it('moves the wave fast but preserves the 1s optical tail', () => {
    expect(waveAt(-10).energy).toBe(0)
    expect(waveAt(100).travel).toBeCloseTo(0.463,2)
    expect(waveAt(200).travel).toBeCloseTo(0.713,2)
    expect(waveAt(500).energy).toBeGreaterThan(0.75)
    expect(waveAt(1000)).toEqual({travel:1,energy:0})
    expect(waveAt(1040)).toEqual({travel:1,energy:0})
  })

  it('sweeps the far edge of the rail while there is still visible energy', () => {
    for (const [width, height, cx] of [[390, 844, 258], [1440, 900, 856], [3440, 1440, 3370]]) {
      for (const top of [true, false]) {
        const { x, y, aspect, radiusAt } = waveGeometry(width, height, cx, top)
        const { travel, energy } = waveAt(750)
        expect(energy).toBeGreaterThan(0.4)
        for (const edge of [0, width]) {
          const corner = Math.hypot((edge - x) * aspect, (top ? height : 0) - y)
          expect(radiusAt(travel)).toBeGreaterThan(corner)
        }
      }
    }
  })

  it('covers the complete card texture without discarding the last pixel', () => {
    const w=217, h=199
    let i=0
    const tiles=createTiles(w,h,()=>[0.91,0.21,0.62,0.58,0.12][i++%5])
    expect(new Set(tiles.map(t=>t.tier))).toEqual(new Set([36,18,9]))
    const pixels=new Uint8Array(w*h)
    for (const tile of tiles) {
      for(let y=tile.y;y<tile.y+tile.height;y++) {
        for(let x=tile.x;x<tile.x+tile.width;x++) pixels[y*w+x]++
      }
    }
    expect(pixels.every(n=>n===1)).toBe(true)
  })

  it('reflects velocity by .42 exactly once, independent of the render cadence', () => {
    const path=flight(20,-126,260)
    expect(path.hit).toBeGreaterThan(0.45)
    expect(path.at(0)).toBe(20)
    expect(path.at(path.hit)).toBeCloseTo(260)
    const dt=0.00001
    const incoming=(260-path.at(path.hit-dt))/dt
    const outgoing=(path.at(path.hit+dt)-260)/dt
    expect(outgoing/incoming).toBeCloseTo(-0.42,4)
    expect(path.at((path.hit+path.rest)/2)).toBeLessThan(260)
    expect(path.at(5)).toBeCloseTo(260)
  })
})
