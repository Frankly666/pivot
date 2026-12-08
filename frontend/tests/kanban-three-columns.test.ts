/** spec-lib-25-kanban · projection / column order / archive count / no-656 / no competitor strings. */
import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { WorkItemDto } from '../src/contracts/api'
import MissionControlStage, { dropIndexAt, orderColumns } from '../src/features/mission/MissionControlStage'
import { COLUMN_ORDER_KEY, loadColumnOrder, moveColumn, parseColumnOrder, persistColumnOrder } from '../src/features/mission/columnOrder'
import { buildMissionProjection, DEFAULT_COLUMN_ORDER } from '../src/features/mission/missionProjection'
import { classifyBucket, endedColumnCount } from '../src/lib/missionCounts'
import { ConsoleTopbar } from '../src/ui/ConsoleTopbar'
import { INITIAL_STATE } from '../src/lib/store'

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const shellCss = readFileSync(new URL('../src/styles/shell.css', import.meta.url), 'utf8')
const boardMotionCss = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const layoutTokens = readFileSync(new URL('../src/styles/layout-tokens.css', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
const stage = (items: readonly WorkItemDto[], mission?: Record<string, unknown>) => renderToStaticMarkup(createElement(MissionControlStage, {
  view: { ...INITIAL_STATE, connected: true, items }, dispatch: {} as never, theme: 'light-frost', mission: mission as never,
}))

describe('state → three-column projection', () => {
  const items = [
    item({ id: 'queued', state: 'queued' }),
    item({ id: 'working', state: 'working' }),
    item({ id: 'blocked', state: 'working', blocker: '缺预发凭证' }),
    item({ id: 'waiting', state: 'waiting' }),
    item({ id: 'done', state: 'done' }),
    item({ id: 'failed', state: 'failed' }),
    item({ id: 'cancelled', state: 'cancelled' }),
  ]
  it('maps queued/working (incl. blocker) → running, waiting → attention, done → ended, failed/cancelled → ended·archived', () => {
    for (const id of ['queued', 'working', 'blocked']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('running')
    expect(classifyBucket(items.find((i) => i.id === 'waiting')!)).toBe('attention')
    expect(classifyBucket(items.find((i) => i.id === 'done')!)).toBe('completed')
    for (const id of ['failed', 'cancelled']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('archived')
    const proj = buildMissionProjection(items)
    expect(proj.sections.map((s) => s.id)).toEqual(['running', 'attention', 'ended'])
    expect(proj.sections.map((s) => s.title)).toEqual(['进行中', '需要审批', '已经结束'])
    expect(proj.sections[0].items.map((i) => i.id)).toEqual(['queued', 'working', 'blocked'])
    expect(proj.sections[2].archived.items.map((i) => i.id)).toEqual(['failed', 'cancelled'])
    expect(proj.sections[1].items.map((i) => i.id)).toEqual(['waiting'])
    expect(proj.sections[2].items.map((i) => i.id)).toEqual(['done'])
    expect(proj.archived.items.map((i) => i.id)).toEqual(['failed', 'cancelled'])
  })
  it('counts the ended head including the collapsed archive (2 + 2 = 4 example)', () => {
    const four = [...items, item({ id: 'done2', state: 'done' })]
    const proj = buildMissionProjection(four)
    expect(proj.sections[2].count).toBe(4)
    expect(endedColumnCount(2, 2)).toBe(4)
    const html = stage(four)
    expect(html).toContain('data-mission-column-count="ended">4<')
    expect(html).toContain('已归档 2')
    expect(html).toContain('展开')
    // No fourth column: exactly three column wrappers / heads.
    expect((html.match(/data-mission-column-id=/g) ?? []).length).toBe(3)
    expect((html.match(/class="col__grip"/g) ?? []).length).toBe(3)
  })
  it('search filters cards but never hides a column', () => {
    const proj = buildMissionProjection(items, '任务目标')
    expect(proj.sections).toHaveLength(3)
    const html = stage(items, { searchQuery: 'zzz-not-found' })
    expect((html.match(/data-mission-column-id=/g) ?? []).length).toBe(3)
    expect((html.match(/此列暂无任务/g) ?? []).length).toBe(3)
    expect(html).not.toContain('border-style: dashed')
  })
})

describe('column order persistence (localStorage only, no task-state change)', () => {
  it('uses the recommended key and falls back to the default order', () => {
    expect(COLUMN_ORDER_KEY).toBe('pivot2:board-column-order:v1')
    expect(DEFAULT_COLUMN_ORDER).toEqual(['running', 'attention', 'ended'])
    expect(parseColumnOrder(null)).toBeNull()
    expect(parseColumnOrder('not json')).toBeNull()
    expect(parseColumnOrder('["running","attention"]')).toBeNull()
    expect(parseColumnOrder('["running","running","ended"]')).toBeNull()
    expect(parseColumnOrder('["attention","running","ended"]')).toEqual(['attention', 'running', 'ended'])
  })
  it('round-trips through localStorage and swaps only display order', () => {
    const values = new Map<string, string>()
    const storage = {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => { values.set(key, value) },
    }
    vi.stubGlobal('window', { localStorage: storage })
    try {
      expect(loadColumnOrder()).toEqual(DEFAULT_COLUMN_ORDER)
      persistColumnOrder(['ended', 'running', 'attention'])
      expect(values.get(COLUMN_ORDER_KEY)).toBe('["ended","running","attention"]')
      expect(loadColumnOrder()).toEqual(['ended', 'running', 'attention'])
    } finally { vi.unstubAllGlobals() }
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'running', 2)).toEqual(['attention', 'ended', 'running'])
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'ended', 0)).toEqual(['ended', 'running', 'attention'])
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'running', 0)).toEqual(DEFAULT_COLUMN_ORDER)
    const proj = buildMissionProjection([item({ id: 'w', state: 'working' }), item({ id: 'a', state: 'waiting' })])
    const reordered = orderColumns(proj.sections, ['attention', 'running', 'ended'])
    expect(reordered.map((s) => s.id)).toEqual(['attention', 'running', 'ended'])
    expect(reordered[0].items.map((i) => i.state)).toEqual(['waiting'])
    expect(reordered[1].items.map((i) => i.state)).toEqual(['working'])
  })
  it('divides the drop index by the three column midlines', () => {
    const centers = [160, 504, 848] // 320 wide, 24 gutter, board starting at x=0
    expect(dropIndexAt(centers, 100, 0)).toBe(0)
    expect(dropIndexAt(centers, 520, 0)).toBe(1)
    expect(dropIndexAt(centers, 900, 0)).toBe(2)
    expect(dropIndexAt(centers, 100, 2)).toBe(0)
    expect(dropIndexAt(centers, 900, 2)).toBe(2)
  })
})

describe('quiet topbar + four entries; board-subbar owns counts/search', () => {
  const topbar = (extra: Record<string, unknown> = {}) => renderToStaticMarkup(createElement(ConsoleTopbar, {
    connected: true, paused: false, onlineWorkers: 2, workerTotal: 2, plugins: [],
    counts: { all: 0, attention: 0, running: 0, completed: 0, archived: 0 },
    onTogglePause: () => undefined, onBrandClick: () => undefined, ...extra,
  } as never))
  it('renders one Lucide + one short Chinese word for each topbar entry', () => {
    const html = topbar()
    expect(html).toContain('class="topbar__nav"')
    for (const word of ['便签', '工作台', '外观', '设置']) expect(html).toContain(`<span class="tool__word">${word}</span>`)
    expect((html.match(/class="tool__word"/g) ?? []).length).toBe(4)
    for (const icon of ['lucide-sticky-note', 'lucide-layout-panel-left', 'lucide-palette', 'lucide-settings']) expect(html).toContain(icon)
    expect(html).not.toContain('lucide-search')
    expect(html).not.toContain('aria-label="搜索任务"')
    expect(html).not.toContain('class="topbar__search-kbd"')
    expect(shellCss).toContain('height: var(--pivot-topbar-h)')
    expect(shellCss).toContain('@media (max-width: 1100px)')
  })
  it('never renders the content-area toolbar; read-only counts live in board-subbar', () => {
    const html = stage([item({ state: 'working' }), item({ id: 'w', state: 'waiting' })], {
      searchQuery: '', onSearchChange: () => undefined,
    })
    expect(html).not.toContain('class="tools"')
    expect(html).not.toContain('aria-label="内容区工具"')
    expect(html).toContain('data-mission-board="true"')
    expect(html).toContain('class="board-subbar"')
    expect(html).toContain('class="board-subbar__filters"')
    expect(html).toContain('aria-label="搜索任务"')
    expect(html).toContain('class="board-subbar__search-kbd">⌘K')
    for (const label of ['全部', '需要审批', '进行中', '已经结束']) expect(html).toContain(label)
    expect(html).not.toContain('role="tablist"')
    expect(html).not.toContain('class="icon-btn"')
    expect(html).not.toContain('把注意力，留给重要的决定')
    const head = topbar({ counts: { all: 2, attention: 1, running: 1, completed: 0, archived: 0 } })
    expect(head).not.toContain('class="topbar__filters"')
  })
  it('pins the four entries in a far-right cluster; brand + status stay left', () => {
    const html = topbar()
    const left = html.indexOf('class="topbar__left"')
    const right = html.indexOf('class="topbar__right"')
    const nav = html.indexOf('class="topbar__nav"')
    expect(left).toBeGreaterThan(-1)
    expect(right).toBeGreaterThan(left)
    expect(nav).toBeGreaterThan(right)
    expect(html.indexOf('class="status-pill"')).toBeLessThan(right)
    expect(html.indexOf('class="status-pill"')).toBeGreaterThan(left)
    expect(shellCss).toMatch(/\.topbar__right \{[^}]*margin-left: auto/)
    expect(shellCss).not.toMatch(/\.topbar__right \{ display: none; \}/)
  })
  it('keeps centred 1008 board + 320/24/46rem geometry and leaves the 656 axis behind', () => {
    expect(layoutTokens).toContain('--pivot-board-w: 1008px;')
    expect(layoutTokens).toContain('--pivot-board-side-inset: 32px;')
    expect(layoutTokens).toContain('--pivot-board-gutter: 24px;')
    expect(layoutTokens).toContain('--pivot-col-w: 320px;')
    expect(layoutTokens).toContain('--pivot-cabin-w: 46rem;')
    expect(layoutTokens).toContain('--pivot-page-margin: 216px;')
    expect(layoutTokens).toContain('--pivot-cabin-side-inset-vs-board: 136px;')
    expect(main).toContain("import './styles/layout-tokens.css'")
    expect(css).not.toContain('656')
    expect(boardMotionCss).not.toContain('656')
    expect(css).toMatch(/\.dock \{[^}]*width: min\(var\(--pivot-cabin-w\), 100%\)/)
    expect(css).toMatch(/\n\.board \{[^}]*grid-template-columns: repeat\(3, minmax\(0, var\(--pivot-col-w\)\)\)/)
    expect(css).toMatch(/\n\.wall \{[^}]*max-width: var\(--pivot-board-w\);[^}]*margin: 0 auto;/)
    expect(css).toContain('--pivot-board-side-inset')
  })
  it('introduces no competitor wording or Stop anywhere in the product source', () => {
    const sources = [stage([item({ state: 'working' })]), topbar(), css, shellCss, boardMotionCss, layoutTokens]
    for (const word of ['T3', 'Orca', 'Stop', '停止', '中断']) {
      for (const source of sources) expect(source).not.toContain(word)
    }
  })
})
