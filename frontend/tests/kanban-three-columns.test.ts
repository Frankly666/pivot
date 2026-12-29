/** spec-lib-25-kanban · projection / column order / archive count / no-656 / no competitor strings. */
import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { GateDto, WorkItemDto } from '../src/contracts/api'
import MissionControlStage, { dropIndexAt, orderColumns } from '../src/features/mission/MissionControlStage'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { COLUMN_ORDER_KEY, loadColumnOrder, moveColumn, parseColumnOrder, persistColumnOrder } from '../src/features/mission/columnOrder'
import { TRACK_ORDER, boardTracks, laneMap } from '../src/features/mission/boardTracks'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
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
  view: { ...INITIAL_STATE, connected: true, items }, dispatch: {} as never, theme: 'light', mission: mission as never,
}))

describe('state → four-column projection', () => {
  const items = [
    item({ id: 'queued', state: 'queued' }),
    item({ id: 'working', state: 'working' }),
    item({ id: 'blocked', state: 'working', blocker: '缺预发凭证' }),
    item({ id: 'waiting', state: 'waiting' }),
    item({ id: 'done', state: 'done' }),
    item({ id: 'failed', state: 'failed' }),
    item({ id: 'cancelled', state: 'cancelled' }),
  ]
  it('maps queued/working → running, waiting + blocked → attention (待你处理), failed/cancelled → 已归档 column, done → 已完成 column', () => {
    for (const id of ['queued', 'working']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('running')
    for (const id of ['waiting', 'blocked']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('attention')
    expect(classifyBucket(items.find((i) => i.id === 'done')!)).toBe('completed')
    for (const id of ['failed', 'cancelled']) expect(classifyBucket(items.find((i) => i.id === id)!)).toBe('archived')
    const proj = buildMissionProjection(items)
    expect(proj.sections.map(s => s.id)).toEqual(['attention', 'running', 'completed', 'archived'])
    expect(proj.sections.map(s => s.title)).toEqual(['待你处理', '进行中', '已完成', '已归档'])
    expect(proj.sections.map(s => s.items.map(i => i.id))).toEqual([
      ['blocked', 'waiting'], ['queued', 'working'], ['done'], ['failed', 'cancelled'],
    ])
    expect(proj.history.completed.map(i => i.id)).toEqual(['done'])
    expect(proj.archived.items.map(i => i.id)).toEqual(['failed', 'cancelled'])
  })
  it('shows all pending input in the short jump label without counting archive as completed', () => {
    const jumps = stage(items).split('<nav class="board-shortcuts')[1]?.split('</nav>')[0]
    expect(jumps).toContain('data-board-jump="attention">待处理<span>2</span>')
    expect(jumps).toContain('data-board-jump="completed">已完成<span>1</span>')
    expect(jumps).toContain('class="board-danger">失败 1</span>')
  })
  it('renders completed and archived tasks exactly once in their respective columns', () => {
    const four = [...items, item({ id: 'done2', state: 'done' })]
    const proj = buildMissionProjection(four)
    expect(proj.history.count).toBe(4)
    expect(endedColumnCount(2, 2)).toBe(4)
    const html = stage(four)
    expect(html.match(/data-mission-column-id=/g)).toHaveLength(4)
    expect(html.match(/class="col__grip"/g)).toHaveLength(4)
    expect(html).toContain('data-mission-column-order="todo,running,attention,completed"')
    expect(html).toContain('data-mission-column-count="completed">2<')
    expect(html).toContain('data-mission-column-count="archived">2<')
    expect(html.match(/data-mission-card-id="done"/g)).toHaveLength(1)
    expect(html.match(/data-mission-card-id="failed"/g)).toHaveLength(1)
    const folded = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: proj.sections[3], gates: [], connected: true, collapsed: true, onOpenDetail: () => undefined,
    }))
    expect(folded).not.toContain('data-mission-card-id="cancelled"')
    expect(html).not.toContain('data-mission-archived-group')
  })
  it('search filters cards but never hides a column', () => {
    expect(buildMissionProjection(items, '任务目标').sections).toHaveLength(4)
    const html = stage(items, { searchQuery: 'zzz-not-found' })
    expect(html.match(/data-mission-column-id=/g)).toHaveLength(4)
    expect(html).not.toContain('data-mission-column-count="archived"')
    expect(html.match(/暂无待处理事项|暂无进行中的任务|完成的任务将显示在这里/g)).toHaveLength(3)
    expect(html).toContain('data-board-action="create-todo"')
    expect(html).not.toContain('暂无待办') // Local storage must be read before a search can claim an empty result.
    expect(html).not.toContain('border-style: dashed')
  })
})

describe('real approval and waiting are separate decisions', () => {
  const gate: GateDto = {
    id: 'g1', task_id: 'tsk_1', session_id: 'user:primary', kind: 'approval', state: 'open',
    payload: {}, expires_at: null, resolved_by: null, created_at: '2026-12-10T10:00:00Z',
  }
  const command = { id: 'gate:g1:approve', kind: 'command', tone: 'primary', label: '批准' } as const
  function project(task: WorkItemDto, gates: readonly GateDto[]) {
    const source = buildMissionProjection([task], 'all', '', gates)
    const tracks = boardTracks(source, gates, 3)
    expect(tracks[0]).toMatchObject({ count: 3, items: [] })
    expect(source.counts.all).toBe(1)
    return laneMap(tracks, false).get(task.id)
  }
  it('requires a matching open gate and decision, not just a waiting label or the first gate', () => {
    const task = item({ state: 'waiting', actions: [command] })
    expect(project(task, [gate])).toBe('attention')
    expect(project(task, [{ ...gate, kind: 'clarify', id: 'other' }, gate])).toBe('attention')
    expect(project({ ...task, actions: undefined }, [gate])).toBe('attention')
    expect(project({ ...task, actions: [] }, [gate])).toBe('other')
    expect(project({ ...task, actions: [{ ...command, id: 'gate:g2:approve' }] }, [gate])).toBe('other')
    for (const invalid of [{ ...gate, state: 'closed' }, { ...gate, task_id: 'other' }, { ...gate, session_id: 'other' },
      { ...gate, kind: 'review' as const }, { ...gate, kind: 'clarify' as const }]) {
      expect(project(task, [invalid])).toBe('other')
    }
    expect(project(task, [])).toBe('other')
  })
  it('does not let a late gate revive history or turn blocked/queued work into approvals', () => {
    const task = item({ state: 'working', actions: [command] })
    expect(project(task, [gate])).toBe('attention')
    expect(project({ ...task, state: 'done' }, [gate])).toBe('completed')
    expect(project({ ...task, state: 'failed' }, [gate])).toBe('archived')
    expect(project({ ...task, state: 'queued' }, [])).toBe('running')
    expect(project({ ...task, blocker: '缺少路径' }, [])).toBe('other')
  })
  it('surfaces one local add control, real progress and an operational next step', () => {
    const html = stage([item({ state: 'working', progress_summary: '已校验两条', next_action: '核对第三条' })])
    expect(html.match(/data-board-action="create-todo"/g)).toHaveLength(1)
    expect(html).toContain('新建待办')
    expect(html).toContain('仍需手动发送')
    expect(html).toContain('已校验两条')
    expect(html).toContain('下一步 · 核对第三条')
  })
})

describe('column order persistence (localStorage only, no task-state change)', () => {
  it('restores To Do before legacy v2 tracks and puts archive inside history', () => {
    expect(COLUMN_ORDER_KEY).toBe('pivot2:board-column-order:v3')
    expect(TRACK_ORDER).toEqual(['todo', 'running', 'attention', 'completed'])
    for (const bad of [null, 'not json', '[]', '["running","attention","ended"]', '["running","running"]']) {
      expect(parseColumnOrder(bad)).toBeNull()
    }
    expect(parseColumnOrder('["running","archived","attention","completed"]')).toEqual(TRACK_ORDER)
    expect(parseColumnOrder('["attention","running"]')).toEqual(['todo', 'attention', 'running', 'completed'])
    expect(parseColumnOrder('["running","attention"]')).toEqual(TRACK_ORDER)
  })
  it('round-trips an explicitly arranged display order without touching task state', () => {
    const values = new Map<string, string>()
    vi.stubGlobal('window', { localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => { values.set(key, value) },
    } })
    const moved = moveColumn(TRACK_ORDER, 'attention', 1)
    try {
      expect(loadColumnOrder()).toEqual(TRACK_ORDER)
      values.set('pivot2:board-column-order:v2', '["attention","running","archived"]')
      expect(loadColumnOrder()).toEqual(moved)
      persistColumnOrder(TRACK_ORDER)
      expect(loadColumnOrder()).toEqual(TRACK_ORDER)
    } finally { vi.unstubAllGlobals() }
    expect(moveColumn(TRACK_ORDER, 'todo', 0)).toBe(TRACK_ORDER)
    expect(moveColumn(TRACK_ORDER, 'running', 0)).toEqual(['running', 'todo', 'attention', 'completed'])
    const proj = buildMissionProjection([item({ id: 'w', state: 'working' }), item({ id: 'a', state: 'waiting' })])
    const reordered = orderColumns(boardTracks(proj, [], 0), moved)
    expect(reordered.map(s => s.items.map(i => i.state))).toEqual([[], [], ['working'], []])
    expect(reordered[1].other?.map(row => row.state)).toEqual(['waiting'])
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
    const chrome = [
      '../src/features/shell/MulticaChrome.tsx',
      '../src/features/shell/MulticaChromeRail.tsx',
      '../src/features/shell/MulticaChromeWorkPanel.tsx',
      '../src/features/shell/MulticaChromeWorkOptions.tsx',
      '../src/features/shell/MulticaChromePageHeader.tsx',
      '../src/features/shell/multicaChromeTypes.ts',
    ].map(path => readFileSync(new URL(path, import.meta.url), 'utf8')).join('\n')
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
