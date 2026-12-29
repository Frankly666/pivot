/** SA-41 · Multica shell 1:1 re-copy: chrome structure, fluid geometry, kernel hooks. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { WorkItemDto } from '../src/contracts/api'
import { AppRail, WorkPanel, PageHeader, workProjects, WORK_VIEW_KEYS } from '../src/features/shell/MulticaChrome'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { SearchCommand, searchRows } from '../src/features/search/SearchCommand'
import { MissionCard } from '../src/features/mission/MissionCard'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { countMissionBuckets } from '../src/lib/missionCounts'
import { INITIAL_STATE } from '../src/lib/store'

const shellCss = readFileSync(new URL('../src/styles/multica-shell.css', import.meta.url), 'utf8')
const missionCss = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const designSystem = readFileSync(new URL('../src/styles/design-system.css', import.meta.url), 'utf8')
const layoutTokens = readFileSync(new URL('../src/styles/layout-tokens.css', import.meta.url), 'utf8')
const chrome = [
  '../src/features/shell/MulticaChrome.tsx',
  '../src/features/shell/MulticaChromeRail.tsx',
  '../src/features/shell/MulticaChromeWorkPanel.tsx',
  '../src/features/shell/MulticaChromeWorkOptions.tsx',
  '../src/features/shell/MulticaChromePageHeader.tsx',
  '../src/features/shell/multicaChromeTypes.ts',
].map(path => readFileSync(new URL(path, import.meta.url), 'utf8')).join('\n')
const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const appShell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
const contributions = readFileSync(new URL('../src/registry/contributions.ts', import.meta.url), 'utf8')
const pluginRegistry = readFileSync(new URL('../src/registry/plugins.ts', import.meta.url), 'utf8')
const pluginLibrary = readFileSync(new URL('../src/plugins/library/PluginLibrary.tsx', import.meta.url), 'utf8')
const resultAction = readFileSync(new URL('../src/features/mission/ResultAction.tsx', import.meta.url), 'utf8')
const railActions = readFileSync(new URL('../src/registry/RailActions.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}

describe('SA-41 · Multica app-rail / Work tree / page header chrome', () => {
  it('copies the rail spaces and the compose / help / settings footer (user 19:44: three tabs only)', () => {
    const html = renderToStaticMarkup(createElement(AppRail, {}))
    for (const space of ['work', 'chat']) expect(html).toContain(`data-space="${space}"`)
    for (const gone of ['inbox', 'team', 'autopilots']) expect(html).not.toContain(`data-space="${gone}"`)
    expect(html).not.toContain('mc-rail__badge')
    expect(html).not.toContain('mc-rail__workspace')
    expect(html).not.toContain('data-action="search"')
    // User 20:19 / HY4 D: the narrow rail has no compose input or new-issue button.
    // The input lives at the bottom of the 工作 sidebar (shared MulticaCommentComposer).
    expect(html).not.toContain('data-action="new-issue"')
    expect(html).not.toContain('mc-rail__compose-input')
    expect(html).toContain('data-rail-magpie')
    expect(html).toContain('mc-rail__footer')
    expect(html).toContain('aria-current="page"')
    expect(chrome).toContain('<QuickDispatch')
    expect(shellCss).toContain('--mc-rail-w: 56px;')
    expect(shellCss).toContain('--mc-space-panel-w: 280px;')
  })
  it('renders a real 视图 tree and 项目 tree as a reserved shell (no composer)', () => {
    const items = [item({ id: 'a', repo: 'API 平台' }), item({ id: 'b', repo: '用户反馈' }), item({ id: 'c', repo: 'API 平台' })]
    const html = renderToStaticMarkup(createElement(WorkPanel, {
      items, counts: countMissionBuckets(items), projection: buildMissionProjection(items),
      activeView: 'all_issues', onSelectView: () => undefined, activeProjectId: null,
      onSelectProject: () => undefined, onOpenDetail: () => undefined, peekedId: null,
    }))
    for (const label of ['待你处理', '进行中', '全部任务', '已完成', '已归档', '项目', '全部 2 个项目', 'API 平台', '用户反馈']) expect(html).toContain(label)
    expect(WORK_VIEW_KEYS).toEqual(['all_issues', 'my_issues', 'my_agents', 'completed', 'archived'])
    // SA-44: left dispatch removed; global Super Agent dispatch lives in the right drawer.
    expect(html).not.toContain('data-left-dispatch')
    expect(html).not.toContain('mc-panel__dispatch')
    const projects = workProjects(items)
    expect(projects.map((p) => p.title)).toEqual(['API 平台', '用户反馈'])
    expect(projects[0].count).toBe(2)
    expect(stage).toContain('<WorkPanel')
    expect(stage).toContain('data-right-drawer')
  })
  it('mounts Multica shell in AppShell, maps tokens into --ds-* without a Tailwind stack', () => {
    expect(appShell).toContain('<AppRail')
    expect(appShell).toContain('sa41-shell')
    expect(appShell).toContain('sa41-card')
    expect(main).toContain("import './styles/multica-shell.css'")
    expect(chrome).toContain('packages/views/layout/app-rail.tsx')
    expect(shellCss).toContain('var(--ds-app-shell)')
    expect(shellCss).not.toContain('@apply')
    expect(chrome).not.toContain('from "tailwindcss"')
  })
  it('keeps only work options in the compact page header tools', () => {
    const html = renderToStaticMarkup(createElement(PageHeader, {
      title: '全部任务', counts: countMissionBuckets([]), connected: true, paused: false,
      onlineWorkers: 2, workerTotal: 3,
    }))
    expect(html).toContain('mc-page-header__tools')
    expect(html).toContain('data-work-options')
    expect(html).not.toContain('aria-label="快捷派活"')
    const tools = html.slice(html.indexOf('mc-page-header__tools'), html.indexOf('</header>', html.indexOf('mc-page-header__tools')))
    expect((tools.match(/class="mc-page-header__icon(?: [^"]*)?"/g) ?? []).length).toBe(1)
    expect(html).not.toContain('mc-page-header__search')
    expect(html).not.toContain('<input')
    expect(html).not.toContain('data-kernel-pulse')
    expect(html).not.toContain('在线 · 2 worker') // pulse moved into the display popover
    for (const word of ['工作台', '外观', '设置', '最近任务']) expect(html).not.toContain(word)
    expect(shellCss).toContain('--mc-page-header-h: 48px;')
    expect(shellCss).toContain('.mc-page-header__tools { display: inline-flex; flex: none; align-items: center; gap: 4px; }')
  })
  it('SA-42 D: removes the permanent subbar so the board starts at header bottom', () => {
    expect(stage).not.toContain('<BoardSubbar')
    expect(stage).toContain('<SearchCommand')
    expect(shellCss).not.toContain('.board-subbar {')
    expect(missionCss).not.toContain('.board-subbar {')
    expect(layoutTokens).not.toContain('--pivot-board-subbar-h')
    const html = renderToStaticMarkup(createElement(MissionControlStage, {
      view: { ...INITIAL_STATE, connected: true, items: [item()] }, dispatch: {} as never, theme: 'light',
    } as never))
    expect(html).not.toContain('class="board-subbar"')
    expect(html).not.toContain('data-board-subbar')
    expect(html).toContain('data-mission-board')
    expect(html).toContain('data-mission-column-id="todo"')
    // The empty archive is still a filter, but no longer a redundant in-lane header.
    expect(html).not.toContain('data-mission-column="archived"')
    expect(html).toContain('data-mission-column="completed"')
    const headerEnd = html.indexOf('</header>')
    expect(html.indexOf('class="board"')).toBeGreaterThan(headerEnd)
  })
  it('keeps Work options and the existing search palette', () => {
    const html = renderToStaticMarkup(createElement(PageHeader, {
      title: '全部任务', counts: countMissionBuckets([item()]), connected: true, paused: false,
      onlineWorkers: 2, workerTotal: 3, notesOpen: true, notesText: '想法',
    }))
    // Static markup has the popover closed; kernel fields must be wired, not in the row.
    expect(chrome).toContain('data-mc="work-options"')
    expect(chrome).toContain('mc-display__action')
    expect(chrome).toContain('mc-display__pad')
    expect(chrome).toContain('活跃节点')
    expect(html).not.toContain('mc-display')
    // User 19:44: the rail search button is gone; search stays on ⌘K → mission.onOpenSearch.
    expect(appShell).toContain('onOpenSearch: openSearch')
    expect(stage).toContain('onClose={closeSearch ?? ignoreSearch}')
    const palette = renderToStaticMarkup(createElement(SearchCommand, {
      open: true, query: '任务', onQueryChange: () => undefined, onClose: () => undefined,
      items: [item({ goal: '任务目标' })], onOpenDetail: () => undefined,
    }))
    expect(palette).toContain('data-mc="search-command"')
    expect(palette).toContain('aria-modal="true"')
    expect(palette).toContain('data-mc="command-palette"')
    expect(palette).toContain('aria-label="搜索任务"')
    expect(palette).toContain('data-search-result-id="tsk_1"')
    expect(shellCss).toContain('margin-top: 20vh')
    expect(shellCss).toContain('width: min(640px, calc(100% - 32px))')
    expect(searchRows([item()], '任务').map((r) => r.id)).toEqual(['tsk_1'])
    expect(searchRows([item()], 'nomatch')).toEqual([])
  })
  it('removes only the duplicate task-panel research shortcut and keeps the real plugin entry points', () => {
    const html = renderToStaticMarkup(createElement(WorkPanel, {
      items: [item()], counts: countMissionBuckets([item()]), projection: buildMissionProjection([item()]),
      activeView: 'all_issues', onSelectView: () => undefined, activeProjectId: null,
      onSelectProject: () => undefined, onOpenDetail: () => undefined, peekedId: null,
      mission: {
        pluginShortcut: { label: '研究插件', plugin: 'research', open: () => undefined },
      } as never,
    }))
    expect(html).not.toContain('data-plugin-shortcut')
    expect(html).not.toContain('研究插件')
    expect(chrome).not.toContain('pluginShortcut')
    expect(chrome).not.toContain('data-plugin-shortcut')
    expect(chrome).not.toContain('BookOpenText')
    expect(appShell).not.toContain('researchShortcut')
    expect(appShell).not.toContain('pluginShortcut')

    expect(pluginRegistry).toContain("id: 'plugins', title: '插件'")
    expect(pluginLibrary).toContain('data-plugin-library')
    expect(pluginLibrary).toContain('aria-label="搜索插件"')
    expect(pluginLibrary).toContain('WorkflowDetails')
    expect(pluginLibrary).toContain('importedWorkflows')
    expect(pluginLibrary).toContain('researchShortcut(runtime)')
    expect(contributions).toContain("access === 'readonly'")
    expect(contributions).toContain("outputs?.includes('report')")
    expect(contributions).toContain("label: '据此再深挖'")
    expect(resultAction).toContain('data-result-action="dialog.task.result"')
    expect(resultAction).toContain('{action.label}')
  })
  it('keeps rail update and download progress desktop-only', () => {
    expect(railActions).toContain('const download = mobile ? null : currentRailDownload(updateProgress)')
    expect(railActions).toContain('!mobile && !download && <ReleaseUpdate')
  })
})

describe('Mobile board · same data and actions as the desktop shell', () => {
  it('exposes touch triggers and preserves the single project tree and dispatch form', () => {
    const items = [item({ repo: 'demo/mobile' })]
    const html = renderToStaticMarkup(createElement(MissionControlStage, {
      view: { ...INITIAL_STATE, connected: true, items }, dispatch: { sendMessage: async () => undefined },
      mission: { onOpenSearch: () => undefined, searchQuery: 'running' }, theme: 'light',
    } as never))
    expect(html).toContain('aria-controls="work-panel"')
    expect(html).toContain('aria-label="项目与快捷派活"')
    expect(html).toContain('aria-label="搜索任务"')
    expect(html).toContain('aria-label="搜索「running」，清除任务筛选"')
    expect(html).toContain('<span>搜索「running」</span>')
    expect(html.match(/data-work-project="project:demo\/mobile"/g)).toHaveLength(1)
    expect(html.match(/aria-label="快捷输入"/g)).toHaveLength(1)
    expect(html.match(/aria-label="展开完整派活"/g)).toHaveLength(1)
    expect(html.match(/data-float-dispatch/g)).toHaveLength(1)
    expect(html.match(/data-full-dispatch/g)).toHaveLength(2)
    expect(html).not.toContain('data-mission-card-id="tsk_1"')
  })
  it('keeps the running column free of a second quick-dispatch control at both widths', () => {
    for (const desktop of [false, true]) {
      const column = renderToStaticMarkup(createElement(MissionBoardColumn, {
        desktop, section: { bucket: 'running', title: '进行中', items: [] }, gates: [], connected: true,
        onOpenDetail: () => undefined,
      }))
      expect(column).toContain('进行中')
      expect(column).not.toContain('快捷派活')
      expect(column).not.toContain('aria-label="展开完整派活"')
    }
  })
  it('makes the drawer a dismissible modal on touch without changing the desktop sidebar', () => {
    const items = [item()]
    const panel = (mobileOpen: boolean) => renderToStaticMarkup(createElement(WorkPanel, {
      items, mobileOpen, counts: countMissionBuckets(items), projection: buildMissionProjection(items),
      onOpenDetail: () => undefined, peekedId: null, activeView: 'all_issues', activeProjectId: null,
      onSelectView: () => undefined, onSelectProject: () => undefined, onCloseMobile: () => undefined,
    }))
    expect(panel(true)).toContain('aria-modal="true"')
    expect(panel(true)).toContain('aria-label="关闭工作面板"')
    expect(panel(false)).not.toContain('aria-modal=')
  })
  it('matches literal status words and offers clear and close without a keyboard', () => {
    const items = [item(), item({ id: 'tsk_2', goal: 'Running migrations' })]
    expect(searchRows(items, 'running').map(row => row.id)).toEqual(['tsk_2'])
    const html = renderToStaticMarkup(createElement(SearchCommand, {
      open: true, query: 'running', items, onQueryChange: () => undefined,
      onClose: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('aria-label="清空搜索"')
    expect(html).toContain('aria-label="关闭搜索"')
  })
})

describe('SA-41 · Multica fluid board geometry', () => {
  it('abolishes the centered 664 wall and fixed 320 tracks', () => {
    expect(layoutTokens).toContain('--pivot-board-w: none;')
    expect(layoutTokens).toContain('--pivot-col-w: 280px;')
    expect(layoutTokens).toContain('--pivot-card-w: 256px;')
    expect(layoutTokens).toContain('--pivot-board-gutter: 16px;')
    expect(missionCss).toMatch(/\n\.wall \{[^}]*max-width: none;/)
    expect(missionCss).not.toMatch(/\n\.wall \{[^}]*margin: 0 auto/)
    expect(missionCss).toMatch(/\n\.board \{[^}]*display: flex;/)
    expect(missionCss).not.toMatch(/\n\.board \{[^}]*grid-template-columns/)
    expect(missionCss).toContain('.mission-stage[data-peek-open=\'true\'] .board::after')
    expect(designSystem).not.toContain('flex: 0 0 var(--pivot-board-w)')
    expect(designSystem).toContain('max-width: none')
  })
  it('copies column header (status icon + name + count + affordances) and card contour', () => {
    const column = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: buildMissionProjection([item()]).sections[0], gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    // status-heading.tsx:20 — the head icon is the donor StatusIcon glyph (data-mc="status-icon"), not a dot.
    expect(column).toContain('data-mc="status-icon"')
    expect(column).toContain('col__count')
    expect(column).toContain('col__affordances')
    const html = renderToStaticMarkup(createElement(MissionCard, { item: item(), gates: [], onOpenDetail: () => undefined }))
    expect(html).toContain('data-mc="priority-icon"')
    // Step3 dialog: the kernel task id (tsk_…) is not rendered in the identifier slot.
    expect(html).not.toContain('card__identifier')
    expect(html.replace(/ data-mission-card-id="[^"]*"/, '')).not.toContain('tsk_')
    expect(html).toContain('card__goal')
    expect(html).toContain('card__line')
    expect(html).toContain('card__meta')
    expect(html).toContain('card__agent-name')
    expect(html).toContain('card__time')
    expect(html).not.toContain('card-action')
    expect(designSystem).toContain('.card[data-peeked=\'true\'] .card__underlay')
  })
  it('binds task selection, follow-up, stop and archive controls to kernel state', () => {
    expect(stage).toContain('onOpenTask={openTask}')
    expect(stage).toContain('onSend={send}')
    expect(stage).toContain('dispatch.stopTurn(turnId)')
    expect(stage).toContain('<OrcaChatHost')
    expect(stage).toContain('const toggleArchive = useCallback(() => setArchivedCollapsed')
    expect(stage).toContain('toggleArchive={section.includeArchive ? toggleArchive : undefined}')
    expect(stage).toContain("buildMissionProjection(viewItems, 'all', searchQuery, view.gates)")
    expect(stage).toContain('WORK_VIEW_META[activeView].filter')
    expect(stage).toContain('activeProjectId')
    expect(stage).toContain('data-mission-board')
  })
})
