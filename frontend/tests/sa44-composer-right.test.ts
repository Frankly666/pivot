/** SA-44 · composer → right drawer, left tree reserved, Multica activity feed port. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { WorkPanel, PageHeader } from '../src/features/shell/MulticaChrome'
import { MulticaActivityFeed, FeedEntryRow } from '../src/features/mission/MulticaActivityFeed'
import { GlobalSuperAgentDrawer, globalFeed } from '../src/features/mission/GlobalSuperAgentDrawer'
import { requestGlobalDispatch, subscribeGlobalDispatch } from '../src/features/mission/globalDispatch'
import { buildFeed, MULTICA_TRIAGE_FEED, MULTICA_UNUSED_BLOCKS, feedTimeAgo, messageToFeedEntry, taskEventToFeedEntry, itemStatusDetail, sortFeedEntries } from '../src/features/mission/activityFeedAdapter'
import { feedKernelActivity, eventAttachment } from '../src/features/mission/feedKernelActivity'
import { countMissionBuckets } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { INITIAL_STATE } from '../src/lib/store'
import type { WorkItemDto } from '../src/contracts/api'

const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const chrome = readFileSync(new URL('../src/features/shell/MulticaChrome.tsx', import.meta.url), 'utf8')
const appShell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const shellCss = readFileSync(new URL('../src/styles/multica-shell.css', import.meta.url), 'utf8')
const feedCss = readFileSync(new URL('../src/styles/sa44-activity-feed.css', import.meta.url), 'utf8')
const feedComponent = readFileSync(new URL('../src/features/mission/MulticaActivityFeed.tsx', import.meta.url), 'utf8')
const adapter = readFileSync(new URL('../src/features/mission/activityFeedAdapter.ts', import.meta.url), 'utf8')
const column = readFileSync(new URL('../src/features/mission/MissionBoardColumn.tsx', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}

describe('SA-44 · IA 钉死: right drawer owns all conversation input', () => {
  it('left Work panel is a tree-only reserved shell (no dispatch DOM)', () => {
    const html = renderToStaticMarkup(createElement(WorkPanel, {
      items: [item()], counts: countMissionBuckets([]), projection: buildMissionProjection([]),
      activeView: 'all_issues', onSelectView: () => undefined, activeProjectId: null,
      onSelectProject: () => undefined, onOpenDetail: () => undefined, peekedId: null,
    }))
    expect(html).not.toContain('mc-panel__dispatch')
    expect(html).not.toContain('data-left-dispatch')
    expect(html).not.toContain('<textarea')
    expect(html).not.toContain('mission-composer')
    expect(html).toContain('mc-panel__body')
    expect(html).toContain('视图')
    expect(html).toContain('项目')
    expect(shellCss).not.toContain('.mc-panel__dispatch {')
    expect(chrome).not.toContain('data-left-dispatch')
    expect(stage).not.toContain('data-left-dispatch')
    expect(column).not.toContain('.mc-panel__dispatch textarea')
    expect(appShell).not.toContain('.mc-panel__dispatch textarea')
  })
  it('opens the global Super Agent drawer on New / rail compose / column +', () => {
    expect(stage).toContain('<GlobalSuperAgentDrawer')
    expect(stage).toContain('subscribeGlobalDispatch(openGlobalDrawer)')
    expect(stage).toContain('rightDrawer')
    expect(stage).toContain('data-right-drawer')
    expect(chrome).toContain('onClick={requestGlobalDispatch}')
    expect(appShell).toContain('requestGlobalDispatch()')
    expect(column).toContain('onClick={requestGlobalDispatch}')
    // PageHeader New is still the second icon in the two-icon cluster.
    const header = renderToStaticMarkup(createElement(PageHeader, {
      title: '全部任务', counts: countMissionBuckets([]), connected: true, paused: false, onlineWorkers: 0, workerTotal: 0,
    }))
    expect(header).toContain('aria-label="新建任务"')
  })
  it('focus registry is Multica composer-focus.ts shaped, not a DOM selector', () => {
    const opened: string[] = []
    const unsub = subscribeGlobalDispatch(() => opened.push('open'))
    requestGlobalDispatch()
    expect(opened).toEqual(['open'])
    unsub()
    requestGlobalDispatch()
    expect(opened).toEqual(['open'])
  })
  it('global drawer renders the right composer + full Multica feed', () => {
    const html = renderToStaticMarkup(createElement(GlobalSuperAgentDrawer, {
      state: INITIAL_STATE, onSend: async () => undefined, onClose: () => undefined,
      composer: createElement('span', { 'data-right-composer': 'global' }),
    }))
    expect(html).toContain('data-mc="global-super-agent-drawer"')
    expect(html).toContain('data-mc="issue-activity"')
    expect(html).toContain('data-right-composer="global"')
    expect(html).toContain('Super Agent 全局派发')
    expect(globalFeed(INITIAL_STATE).length).toBe(MULTICA_TRIAGE_FEED.length)
  })
})

describe('SA-44 · Multica activity display full port', () => {
  it('renders agent bubbles, charts/attachments, PR/commit, status rows, Sent list, Leave a comment', () => {
    const html = renderToStaticMarkup(createElement(MulticaActivityFeed, { entries: buildFeed() }))
    expect(html).toContain('data-mc="comment"')            // comment-card.tsx
    expect(html).toContain('data-mc="attachment-chart"')    // hero-blocks.tsx TimeoutChart
    expect(html).toContain('data-mc="pull-request-card"')   // PR +/- checks
    expect(html).toContain('data-mc="sent-list"')           // Replies 已发送
    expect(html).toContain('+96')
    expect(html).toContain('−31')
    expect(html).toContain('148 个测试')
    expect(html).toContain('导出耗时与行数')
    expect(html).toContain('已复现：导出是在请求里同步执行的。')
    expect(html).toContain('状态从 复现 改为 修复')
    expect(html).toContain('已交给')
    expect(html).toContain('并开始运行')
    expect(html).toContain('留下评论...')
    expect(html).toContain('添加附件')
    expect(html).toContain('data-mc="activity-timeline"')
    expect(html).toContain('data-timeline-filter')
    expect(html).toContain('动态')
    expect(html).toContain('data-mc="peek-composer"')
  })
  it('ports unused style blocks too (checklist / bar list / load chart / commit / file)', () => {
    expect(MULTICA_UNUSED_BLOCKS.map((b) => b.kind)).toEqual(['checklist', 'bar-list', 'load-chart', 'commit', 'file'])
    for (const token of ['hero-blocks.tsx', 'comment-card.tsx', 'comment-input.tsx', 'composer-frame.tsx', 'process-activity-block.tsx', 'pull-request-list.tsx', 'issue-detail.tsx', 'activity-text.ts', 'mock-kit.tsx', 'demo-zh.ts']) {
      expect(feedComponent).toContain(token)
    }
    expect(feedCss).toContain('.mc-feed [data-mc=\'comment\']')
    expect(main).toContain("import './styles/sa44-activity-feed.css'")
  })
  it('renders a single status-change row with the Multica status icon + handoff', () => {
    const entry = MULTICA_TRIAGE_FEED.find((e) => e.id === 'feed-status-fix')!
    const html = renderToStaticMarkup(createElement(FeedEntryRow, { entry }))
    expect(html).toContain('data-process-event-row')
    expect(html).toContain('QA Agent')
    expect(html).toContain('状态从 复现 改为 修复')
    expect(html).toContain('Backend Agent')
    expect(html).toContain('mc-status-icon')
  })
})

describe('SA-44 · kernel hooks / adapters', () => {
  it('maps MessageDto / TaskEventDto / WorkItemDto / ArtifactDto to Multica TimelineEntry', () => {
    expect(adapter).toContain('packages/core/types/activity.ts')
    expect(adapter).toContain('packages/views/issues/hooks/use-issue-timeline.ts')
    const msg = messageToFeedEntry({ id: 'm1', session_id: 's', channel: 'c', client_message_id: 'c1', role: 'user', text: '你好', blocks: [], status: 'done', turn_id: null, created_at: '2026-12-08T12:00:00Z' })
    expect(msg.type).toBe('comment')
    expect(msg.content).toBe('你好')
    const kernelEvent = { id: 'e1', kind: 'job_leased', summary: '改了代码', actor: 'worker', occurred_at: '2026-12-08T12:00:00Z', additions: 12, deletions: 3, path: 'src/a.ts' }
    const ev = taskEventToFeedEntry(kernelEvent)
    expect(ev.action).toBe('code_committed')
    expect(itemStatusDetail(item()).to).toBe('working')
    const feed = feedKernelActivity(item(), [kernelEvent])
    expect(eventAttachment(kernelEvent)?.kind).toBe('commit')
    expect(feed.some((e) => e.attachments?.some((a) => a.kind === 'commit'))).toBe(true)
    expect(eventAttachment({ id: 'e2', kind: 'x', summary: 'x', actor: 'w', occurred_at: '' })).toBeNull()
    expect(feedTimeAgo(new Date().toISOString())).toBe('刚刚')
    expect(sortFeedEntries([{ ...msg, created_at: '2026-12-08T12:01:00Z', id: 'b' }, { ...msg, id: 'a' }])[0].id).toBe('a')
  })
})
