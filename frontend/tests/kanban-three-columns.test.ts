/** spec-lib-25-kanban · projection / column order / archive count / no-656 / no competitor strings. */
import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { WorkItemDto } from '../src/contracts/api'
import MissionControlStage, { dropIndexAt, orderColumns } from '../src/features/mission/MissionControlStage'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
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
  it('maps queued/working → running, waiting + blocked → attention (待你处理), failed/cancelled → 已归档 column, done → 已完成 fold', () => {
    for (const id of ['queued', 'working']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('running')
    for (const id of ['waiting', 'blocked']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('attention')
    expect(classifyBucket(items.find((i) => i.id === 'done')!)).toBe('completed')
    for (const id of ['failed', 'cancelled']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('archived')
    const proj = buildMissionProjection(items)
    expect(proj.sections.map((s) => s.id)).toEqual(['running', 'attention', 'archived'])
    expect(proj.sections.map((s) => s.title)).toEqual(['进行中', '待你处理', '已归档'])
    expect(proj.sections[0].items.map((i) => i.id)).toEqual(['queued', 'working'])
    expect(proj.history.archived.map((i) => i.id)).toEqual(['failed', 'cancelled'])
    expect(proj.sections[1].items.map((i) => i.id)).toEqual(['blocked', 'waiting'])
    // The third column carries failed/cancelled only — never a 已完成 card.
    expect(proj.sections[2].items.map((i) => i.id)).toEqual(['failed', 'cancelled'])
    expect(proj.sections[2].count).toBe(2)
    expect(proj.history.completed.map((i) => i.id)).toEqual(['done'])
    expect(proj.archived.items.map((i) => i.id)).toEqual(['failed', 'cancelled'])
  })
  it('keeps the 已归档 column behind the two active ones and leaves 已完成 in the fold only', () => {
    const four = [...items, item({ id: 'done2', state: 'done' })]
    const proj = buildMissionProjection(four)
    expect(proj.history.count).toBe(4)
    expect(endedColumnCount(2, 2)).toBe(4)
    const html = stage(four)
    // Fold head now counts 已完成 only (2); the 2 archived cards live in the column.
    expect(html).toContain('已完成 2')
    expect(html).not.toContain('已归档 4')
    expect(html).toContain('data-archive-open="false"')
    // Three column wrappers / heads, 已归档 last.
    expect((html.match(/data-mission-column-id=/g) ?? []).length).toBe(3)
    expect((html.match(/class="col__grip"/g) ?? []).length).toBe(3)
    expect(html).toContain('data-mission-column-order="running,attention,archived"')
    // 已归档 is folded to its column head by default: the count stays, the cards are not mounted.
    expect(html).toContain('data-mission-column-count="archived">2<')
    expect(html).not.toContain('data-mission-card-id="failed"')
    expect(html).not.toContain('data-mission-card-id="cancelled"')
    // Unfolded, each archived card sits in its column exactly once and is never duplicated in the fold.
    const open = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: proj.sections[2], gates: [], connected: true, collapsed: false, onOpenDetail: () => undefined,
    }))
    expect((open.match(/data-mission-card-id="failed"/g) ?? []).length).toBe(1)
    expect((open.match(/data-mission-card-id="cancelled"/g) ?? []).length).toBe(1)
    expect(html).not.toContain('data-mission-archived-group')
  })
  it('search filters cards but never hides a column', () => {
    const proj = buildMissionProjection(items, '任务目标')
    expect(proj.sections).toHaveLength(3)
    const html = stage(items, { searchQuery: 'zzz-not-found' })
    expect((html.match(/data-mission-column-id=/g) ?? []).length).toBe(3)
    // The folded 已归档 column keeps its head (count 0) and shows no empty hint.
    expect(html).toContain('data-mission-column-count="archived">0<')
    expect((html.match(/此列暂无任务/g) ?? []).length).toBe(2)
    expect(html).not.toContain('border-style: dashed')
  })
})

describe('column order persistence (localStorage only, no task-state change)', () => {
  it('uses the recommended key and falls back to the default order', () => {
    expect(COLUMN_ORDER_KEY).toBe('pivot2:board-column-order:v1')
    expect(DEFAULT_COLUMN_ORDER).toEqual(['running', 'attention', 'archived'])
    expect(parseColumnOrder(null)).toBeNull()
    expect(parseColumnOrder('not json')).toBeNull()
    expect(parseColumnOrder('[]')).toBeNull()
    // An unknown column id is still rejected → default three-column order.
    expect(parseColumnOrder('["running","attention","ended"]')).toBeNull()
    expect(parseColumnOrder('["running","running"]')).toBeNull()
    expect(parseColumnOrder('["running","attention","archived"]')).toEqual(['running', 'attention', 'archived'])
    // A legacy two-column local order is NOT dropped: 已归档 is appended, the old order kept.
    expect(parseColumnOrder('["attention","running"]')).toEqual(['attention', 'running', 'archived'])
    expect(parseColumnOrder('["running","attention"]')).toEqual(['running', 'attention', 'archived'])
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
      // A pre-existing two-column value keeps its order and gains the new column.
      values.set(COLUMN_ORDER_KEY, '["attention","running"]')
      expect(loadColumnOrder()).toEqual(['attention', 'running', 'archived'])
      persistColumnOrder(['attention', 'running', 'archived'])
      expect(values.get(COLUMN_ORDER_KEY)).toBe('["attention","running","archived"]')
      expect(loadColumnOrder()).toEqual(['attention', 'running', 'archived'])
    } finally { vi.unstubAllGlobals() }
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'running', 1)).toEqual(['attention', 'running', 'archived'])
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'attention', 0)).toEqual(['attention', 'running', 'archived'])
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'running', 0)).toEqual(DEFAULT_COLUMN_ORDER)
    expect(moveColumn(DEFAULT_COLUMN_ORDER, 'archived', 0)).toEqual(['archived', 'running', 'attention'])
    const proj = buildMissionProjection([item({ id: 'w', state: 'working' }), item({ id: 'a', state: 'waiting' })])
    const reordered = orderColumns(proj.sections, ['attention', 'running', 'archived'])
    expect(reordered.map((s) => s.id)).toEqual(['attention', 'running', 'archived'])
    expect(reordered[0].items.map((i) => i.state)).toEqual(['waiting'])
    expect(reordered[1].items.map((i) => i.state)).toEqual(['working'])
    expect(reordered[2].items.map((i) => i.state)).toEqual([])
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

describe('quiet topbar + four entries; counts live in the header filter popover', () => {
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
  it('never renders the content-area toolbar or a permanent count strip', () => {
    const html = stage([item({ state: 'working' }), item({ id: 'w', state: 'waiting' })], {
      searchQuery: '', onSearchChange: () => undefined,
    })
    expect(html).not.toContain('class="tools"')
    expect(html).not.toContain('aria-label="内容区工具"')
    expect(html).toContain('data-mission-board="true"')
    expect(html).not.toContain('class="board-subbar"')
    expect(html).not.toContain('class="board-subbar__filters"')
    expect(html).not.toContain('aria-label="搜索任务"')
    expect(html).not.toContain('class="board-subbar__search-kbd">⌘K')
    const chrome = readFileSync(new URL('../src/features/shell/MulticaChrome.tsx', import.meta.url), 'utf8')
    for (const label of ['全部', '待你处理', '进行中', '已归档']) expect(chrome).toContain(label)
    expect(chrome).toContain('data-mc="filter-popover"')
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
  it('SA-41 keeps Multica fluid board (280×2 + 16) geometry and leaves the 656 axis behind', () => {
    expect(layoutTokens).toContain('--pivot-board-w: none;')
    expect(layoutTokens).toContain('--pivot-board-side-inset: 32px;')
    expect(layoutTokens).toContain('--pivot-board-gutter: 16px;')
    expect(layoutTokens).toContain('--pivot-col-w: 280px;')
    expect(layoutTokens).toContain('--pivot-cabin-w: 46rem;')
    expect(layoutTokens).toContain('--pivot-page-margin: 388px;')
    expect(layoutTokens).toContain('--pivot-cabin-side-inset-vs-board: 136px;')
    expect(main).toContain("import './styles/layout-tokens.css'")
    expect(css).not.toContain('656')
    expect(boardMotionCss).not.toContain('656')
    expect(css).toMatch(/\.dock \{[^}]*width: min\(var\(--pivot-cabin-w\), 100%\)/)
    expect(css).toMatch(/\n\.board \{[^}]*display: flex;/)
    expect(css).toMatch(/\n\.wall \{[^}]*max-width: none;/)
    expect(css).toContain('--pivot-board-side-inset')
  })
  it('introduces no competitor wording or Stop anywhere in the product source', () => {
    const sources = [stage([item({ state: 'working' })]), topbar(), css, shellCss, boardMotionCss, layoutTokens]
    for (const word of ['T3', 'Orca', 'Stop', '停止', '中断']) {
      for (const source of sources) expect(source).not.toContain(word)
    }
  })
})
