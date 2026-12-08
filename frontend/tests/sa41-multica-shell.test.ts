/** SA-41 · Multica shell 1:1 re-copy: chrome structure, fluid geometry, kernel hooks. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { WorkItemDto } from '../src/contracts/api'
import { AppRail, WorkPanel, PageHeader, workProjects, WORK_VIEW_KEYS } from '../src/features/shell/MulticaChrome'
import { MissionCard } from '../src/features/mission/MissionCard'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { countMissionBuckets } from '../src/lib/missionCounts'

const shellCss = readFileSync(new URL('../src/styles/multica-shell.css', import.meta.url), 'utf8')
const missionCss = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const designSystem = readFileSync(new URL('../src/styles/design-system.css', import.meta.url), 'utf8')
const layoutTokens = readFileSync(new URL('../src/styles/layout-tokens.css', import.meta.url), 'utf8')
const chrome = readFileSync(new URL('../src/features/shell/MulticaChrome.tsx', import.meta.url), 'utf8')
const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const appShell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}

describe('SA-41 · Multica app-rail / Work tree / page header chrome', () => {
  it('copies the five rail spaces, compose/search actions and help/settings/avatar footer', () => {
    const html = renderToStaticMarkup(createElement(AppRail, {}))
    for (const space of ['inbox', 'work', 'team', 'chat', 'autopilots']) expect(html).toContain(`data-space="${space}"`)
    expect(html).toContain('data-action="new-issue"')
    expect(html).toContain('data-action="search"')
    expect(html).toContain('mc-rail__footer')
    expect(html).toContain('mc-rail__avatar')
    expect(html).toContain('aria-current="page"')
    expect(shellCss).toContain('--mc-rail-w: 56px;')
    expect(shellCss).toContain('--mc-space-panel-w: 280px;')
  })
  it('renders a real 视图 tree and 项目 tree, and keeps global dispatch at panel bottom', () => {
    const items = [item({ id: 'a', repo: 'API 平台' }), item({ id: 'b', repo: '用户反馈' }), item({ id: 'c', repo: 'API 平台' })]
    const html = renderToStaticMarkup(createElement(WorkPanel, {
      items, counts: countMissionBuckets(items), projection: buildMissionProjection(items),
      activeView: 'all_issues', onSelectView: () => undefined, activeProjectId: null,
      onSelectProject: () => undefined, onOpenDetail: () => undefined, peekedId: null,
    }))
    for (const label of ['我的任务', '我的智能体在做', '全部任务', '全部视图', '项目', '全部 2 个项目', 'API 平台', '用户反馈']) expect(html).toContain(label)
    expect(WORK_VIEW_KEYS).toEqual(['my_issues', 'my_agents', 'all_issues'])
    expect(html).toContain('data-left-dispatch')
    expect(html).toContain('mc-panel__dispatch')
    const projects = workProjects(items)
    expect(projects.map((p) => p.title)).toEqual(['API 平台', '用户反馈'])
    expect(projects[0].count).toBe(2)
    expect(stage).toContain('<WorkPanel')
    expect(stage).toContain('dispatchRail')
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
  it('re-attaches Pivot kernel fields to the Multica page header', () => {
    const html = renderToStaticMarkup(createElement(PageHeader, {
      title: '全部任务', counts: countMissionBuckets([]), connected: true,
      onlineWorkers: 2, workerTotal: 3, searchQuery: '', onSearchChange: () => undefined,
    }))
    expect(html).toContain('在线 · 2 执行机')
    expect(html).toContain('data-kernel-pulse')
    expect(html).toContain('搜索任务')
    expect(html).toContain('mc-page-header__tools')
    expect(shellCss).toContain('--mc-page-header-h: 48px;')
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
  it('copies column header (dot + name + count + affordances) and card contour', () => {
    const column = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: buildMissionProjection([item()]).sections[0], gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect(column).toContain('col__status-dot')
    expect(column).toContain('col__count')
    expect(column).toContain('col__affordances')
    const html = renderToStaticMarkup(createElement(MissionCard, { item: item(), gates: [], onOpenDetail: () => undefined }))
    expect(html).toContain('data-mc="priority-icon"')
    expect(html).toContain('card__identifier')
    expect(html).toContain('card__goal')
    expect(html).toContain('card__line')
    expect(html).toContain('card__meta')
    expect(html).toContain('card__agent-name')
    expect(html).toContain('card__time')
    expect(html).not.toContain('card-action')
    expect(designSystem).toContain('.card[data-peeked=\'true\'] .card__underlay')
  })
  it('keeps Pivot kernel hooks: enterWalker / continueTask / MissionComposer / SA-38 card shell', () => {
    expect(stage).toContain('onEnterWalker={enterWalker}')
    expect(stage).toContain('onContinue={continueTask}')
    expect(stage).toContain('<MissionComposer')
    expect(stage).toContain('<BoardArchiveFold')
    expect(stage).toContain('buildMissionProjection(viewItems, searchQuery)')
    expect(stage).toContain('WORK_VIEW_META[activeView].filter')
    expect(stage).toContain('activeProjectId')
    expect(stage).toContain('data-mission-board')
  })
})
