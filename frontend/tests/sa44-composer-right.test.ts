/** SA-44 REWORK · composer → right drawer, left tree reserved, REAL Multica source port. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { WorkPanel, PageHeader } from '../src/features/shell/MulticaChrome'
import { MulticaActivityFeed, FeedEntryRow, MulticaCommentComposer, FeedWorkingChip } from '../src/features/mission/MulticaActivityFeed'
import { GlobalSuperAgentDrawer, globalFeed } from '../src/features/mission/GlobalSuperAgentDrawer'
import { requestGlobalDispatch, subscribeGlobalDispatch, registerGlobalComposerFocus } from '../src/features/mission/globalDispatch'
import { composerFocusFor } from '../src/vendor/multica/product/composer-focus'
import { HERO_PROVIDERS } from '../src/vendor/multica/components/provider-marks'
import { PROVIDER_MARKS } from '../src/vendor/multica/demo/mock-kit'
import { QUIET_SEND_CLASS } from '../src/vendor/multica/product/composer-frame'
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
const portCss = readFileSync(new URL('../src/vendor/multica/multica-port.css', import.meta.url), 'utf8')
const utilitiesCss = readFileSync(new URL('../src/vendor/multica/multica-utilities.css', import.meta.url), 'utf8')
const feedComponent = readFileSync(new URL('../src/features/mission/MulticaActivityFeed.tsx', import.meta.url), 'utf8')
const peek = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const adapter = readFileSync(new URL('../src/features/mission/activityFeedAdapter.ts', import.meta.url), 'utf8')
const column = readFileSync(new URL('../src/features/mission/MissionBoardColumn.tsx', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
const focus = readFileSync(new URL('../src/features/mission/globalDispatch.ts', import.meta.url), 'utf8')
const extractor = readFileSync(new URL('../scripts/extractMulticaUtilities.py', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}

describe('SA-44 REWORK · IA 钉死: right drawer owns all conversation input', () => {
  it('work panel has one quick dispatch field and omits an empty project list', () => {
    const html = renderToStaticMarkup(createElement(WorkPanel, {
      items: [], counts: countMissionBuckets([]), projection: buildMissionProjection([]), onSendMessage: async () => { throw new Error('render-only') },
      activeView: 'all_issues', onSelectView: () => undefined, activeProjectId: null,
      onSelectProject: () => undefined, onOpenDetail: () => undefined, peekedId: null,
    }))
    expect(html).not.toContain('mc-panel__dispatch')
    expect(html).not.toContain('data-left-dispatch')
    // HY4 D: the 工作 sidebar owns the bottom input now — the SAME donor
    // MulticaCommentComposer used by the right drawer. Only the narrow rail input is gone.
    expect((html.match(/<textarea/g) ?? []).length).toBe(1)
    expect(html).toContain('class="mc-panel__footer"')
    expect(html).toContain('class="quick-dispatch"')
    expect(html).not.toContain('mission-composer')
    expect(html).toContain('mc-panel__body')
    expect(html).toContain('视图')
    expect(html).not.toContain('项目')
    expect(shellCss).not.toContain('.mc-panel__dispatch {')
    expect(chrome).not.toContain('data-left-dispatch')
    expect(stage).not.toContain('data-left-dispatch')
    expect(column).not.toContain('.mc-panel__dispatch textarea')
    expect(appShell).not.toContain('.mc-panel__dispatch textarea')
  })
  it('opens the Super Agent drawer from the sidebar, not a duplicate running-column shortcut', () => {
    expect(stage).toContain('<OrcaChatHost')
    expect(stage).toContain('subscribeGlobalDispatch(openGlobalDrawer)')
    expect(stage).toContain('data-right-drawer')
    expect(chrome).toContain('onExpand={onOpenDispatch}')
    expect(stage).toContain('onOpenDispatch={openFullDispatch}')
    expect(appShell).toContain('requestGlobalDispatch()')
    expect(column).not.toContain('requestGlobalDispatch')
    const header = renderToStaticMarkup(createElement(PageHeader, {
      title: '全部任务', counts: countMissionBuckets([]), connected: true, paused: false, onlineWorkers: 0, workerTotal: 0,
    }))
    expect(header).not.toContain('aria-label="快捷派活"')
  })
  it('queues focus until the composer mounts (composer-focus.ts registry)', () => {
    const opened: string[] = []
    const unsub = subscribeGlobalDispatch(() => opened.push('open'))
    requestGlobalDispatch()
    expect(opened).toEqual(['open'])
    expect(composerFocusFor('global')).toBeNull()
    let focused = 0
    const unregister = registerGlobalComposerFocus('global', () => { focused += 1 })
    expect(focused).toBe(1)
    expect(composerFocusFor('global')).not.toBeNull()
    unregister()
    unsub()
    expect(focus).toContain('pendingFocus')
    expect(focus).toContain('composerFocusFor')
  })
  it('global drawer has ONE Multica comment-composer, no kernel MissionComposer', () => {
    const html = renderToStaticMarkup(createElement(GlobalSuperAgentDrawer, {
      state: INITIAL_STATE, onSend: async () => undefined, onClose: () => undefined,
    }))
    expect(html).toContain('data-mc="global-super-agent-drawer"')
    expect(html).toContain('data-mc="issue-activity"')
    expect((html.match(/data-mc="comment-composer"/g) ?? []).length).toBe(1)
    expect((html.match(/<textarea/g) ?? []).length).toBe(1)
    expect(html).not.toContain('mission-composer__textarea')
    expect(html).toContain('right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))]')
    expect(html).toContain('rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher')
    // SA-62 W-A06: demo gallery stays off the live global drawer path.
    expect(html).not.toContain('data-mc="activity-blocks"')
    expect(html).toContain('data-kernel-feed="events"')
    // SA-62 W-A06: kernel-only global feed; empty kernel state has no story.
    expect(globalFeed(INITIAL_STATE).length).toBe(0)
    expect(stage).not.toContain('composer={')
  })
  it('card peek has ONE Multica comment-composer and no duplicate 动态 section', () => {
    expect((peek.match(/MulticaCommentComposer/g) ?? []).length).toBe(2) // import + footer
    expect(peek).toContain('data-mc="peek-composer"')
    expect(peek).not.toContain('<MissionComposer')
    expect(peek).not.toContain('mission-peek__activity')
    expect(peek).toContain('onSubmit={feedSubmit}')
    // SA-62 W-A01: kernel-only feed, no MULTICA_TRIAGE_FEED story prepend.
    expect(peek).toContain('kernel')
    expect(peek).toContain('onDetail={onDetail}')
    expect(peek).toContain('useTaskEvents')
  })
})

describe('SA-44 REWORK · REAL Multica source port (no hand-authored CSS)', () => {
  it('vendors the donor TSX and extracted donor CSS', () => {
    expect(portCss).toContain("multica-utilities.css")
    expect(portCss).toContain("styles/tokens.css")
    expect(portCss).toContain('sa44-port-bridge.css')
    expect(main).toContain("import './vendor/multica/multica-port.css'")
    expect(main).not.toContain('sa44-activity-feed.css')
    expect(extractor).toContain('apps_web_app_globals_css_1igg3k2-ikub5._.single.css')
    expect(utilitiesCss).toContain('.text-caption {')
    expect(utilitiesCss).toContain('.max-md\\:px-3')
    expect(utilitiesCss).toContain('.disabled\\:opacity-100')
    expect(utilitiesCss).toContain('.animate-in')
    expect(utilitiesCss).toContain('.rich-text-editor') // multica-components.css
    // SA-58: donor CommentCard's !py-0 / !gap-0 must beat Card py-4 / gap-4.
    expect(extractor).toContain('!py-0 !gap-0')
    expect(utilitiesCss).toContain('.\\!py-0 {')
    expect(utilitiesCss).toContain('padding-block: calc(var(--spacing) * 0) !important')
    expect(utilitiesCss).toContain('.\\!gap-0 {')
    expect(utilitiesCss).toContain('gap: calc(var(--spacing) * 0) !important')
  })
  it('uses HERO_PROVIDERS / PROVIDER_MARKS instead of Unicode glyph stand-ins', () => {
    expect(HERO_PROVIDERS.length).toBe(14)
    expect(PROVIDER_MARKS.get('Codex')).toBeTruthy()
    expect(PROVIDER_MARKS.get('OpenCode')).toBeTruthy()
    expect(feedComponent).not.toContain('PROVIDER_GLYPH')
    const chip = renderToStaticMarkup(createElement(FeedWorkingChip, { actor: { type: 'agent', id: 'a', name: 'Triage Agent', provider: 'OpenCode' } }))
    expect(chip).toContain('inline-flex shrink-0 items-center justify-center rounded-full border border-border bg-background text-foreground')
    expect(chip).toContain('viewBox="0 0 24 24"')
  })
  it('renders the full donor display shell (comments/charts/PR/status/Sent/composer)', () => {
    const html = renderToStaticMarkup(createElement(MulticaActivityFeed, { entries: buildFeed(), onSubmit: () => undefined }))
    // SA-58: donor product trees in the live JSX render path, not adapters.
    expect(feedComponent).toContain('DonorCommentCard')
    expect(feedComponent).toContain('DonorProcessBlock')
    expect(feedComponent).toContain('DonorPullRequestList')
    expect(feedComponent).toContain('DonorCommentInput')
    expect(html).toContain('data-donor-symbols="CommentCardImpl,PullRequestList')
    expect(html).toContain('data-comment-image-list')
    expect(html).toContain('data-find-unit')
    expect(html).toContain('data-comment-actions')
    expect(html).toContain('data-process-group')
    // Donor FileUploadButton (packages/ui/components/common/file-upload-button.tsx:43-63)
    // replaces the local idle-attach button: IconButton's data-slot/data-size and
    // the sibling hidden file input are the donor's own composer DOM contract.
    expect(html).toContain('data-slot="button"')
    expect(html).toContain('data-size="icon-sm"')
    expect(html).toContain('type="file"')
    expect(html).toContain('data-mc="comment"')
    expect(html).toContain('data-mc="attachment-chart"')
    expect(html).toContain('data-testid="pull-request-row"')
    expect(html).toContain('data-mc="sent-list"')
    expect(html).toContain('+96')
    expect(html).toContain('−31')
    expect(html).toContain('148 个测试')
    expect(html).toContain('导出耗时与行数')
    expect(html).toContain('已复现：导出是在请求里同步执行的。')
    expect(html).toContain('状态从 复现 改为 修复')
    expect(html).toContain('已交给')
    expect(html).toContain('并开始运行')
    expect(html).toContain('留下评论')
    expect(html).toContain('添加附件')
    expect(html).toContain('data-mc="activity-timeline"')
    expect(html).toContain('data-timeline-filter')
    expect(html).toContain('动态')
    expect(html).toContain('data-mc="comment-composer"')
    expect(html).toContain('flex h-9 items-center gap-1 px-1.5 pb-1')
    expect(html).toContain('sticky bottom-0 z-10 bg-background pb-4')
    expect((html.match(/data-mc="comment-composer"/g) ?? []).length).toBe(1)
  })
  it('QUIET_SEND_CLASS semantics come from composer-frame.tsx', () => {
    const html = renderToStaticMarkup(createElement(MulticaCommentComposer, { onSubmit: () => undefined }))
    expect(html).toContain('data-mc="comment-composer"')
    expect(html).toContain('data-mc="comment-composer-input"')
    expect(html).toContain('rounded-lg bg-card ring-1')
    expect(html).toContain('flex h-9 items-center gap-1 px-1.5 pb-1')
    expect(QUIET_SEND_CLASS).toContain('disabled:bg-muted')
    expect(html).toContain('disabled:bg-muted')
    expect(html).toContain('disabled:text-faint-foreground')
  })
  it('ports unused display blocks too (checklist / bar list / load chart / commit / file)', () => {
    expect(MULTICA_UNUSED_BLOCKS.map((b) => b.kind)).toEqual(['checklist', 'bar-list', 'load-chart', 'commit', 'file'])
    const html = renderToStaticMarkup(createElement(MulticaActivityFeed, { entries: [{ ...MULTICA_TRIAGE_FEED[1], attachments: MULTICA_UNUSED_BLOCKS }], onSubmit: () => undefined }))
    expect(html).toContain('夜间失败分布')
    expect(html).toContain('开发计划')
    expect(html).toContain('预发环境每分钟请求数')
    expect(html).toContain('scratch-diff.txt')
    expect(html).toContain('data-comment-image-list')
  })
  it('renders a status-change row with the real status-icon geometry + handoff', () => {
    const entry = MULTICA_TRIAGE_FEED.find((e) => e.id === 'feed-status-fix')!
    const html = renderToStaticMarkup(createElement(FeedEntryRow, { entry }))
    expect(html).toContain('data-process-group')
    expect(html).toContain('QA Agent')
    expect(html).toContain('状态从 复现 改为 修复')
    expect(html).toContain('Backend Agent')
    expect(html).toContain('data-mc="status-icon"')
    expect(html).toContain('viewBox="0 0 14 14"')
  })
})

describe('SA-44 REWORK · kernel hooks / adapters', () => {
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
    const feed = feedKernelActivity({ item: item(), events: [kernelEvent] })
    expect(eventAttachment(kernelEvent)?.kind).toBe('commit')
    expect(feed.some((e) => e.attachments?.some((a) => a.kind === 'commit'))).toBe(true)
    expect(eventAttachment({ id: 'e2', kind: 'x', summary: 'x', actor: 'w', occurred_at: '' })).toBeNull()
    expect(feedTimeAgo(new Date().toISOString())).toBe('刚刚')
    expect(sortFeedEntries([{ ...msg, created_at: '2026-12-08T12:01:00Z', id: 'b' }, { ...msg, id: 'a' }])[0].id).toBe('a')
  })
  it('dedups the global drawer error wall by turn + text', () => {
    const base = { id: 'm', session_id: 's', channel: 'c', client_message_id: 'c', role: 'assistant' as const, text: '主脑网关凭据未配置', blocks: [], status: 'done' as const, turn_id: 'trn_1', created_at: new Date().toISOString() }
    const messages = Array.from({ length: 48 }, (_, i) => ({ ...base, id: `m${i}` }))
    expect(globalFeed({ ...INITIAL_STATE, messages }).length).toBe(1)
    // W-A09: task-bound messages never enter the global drawer.
    const bound = { ...base, id: 'mt', blocks: [{ kind: 'task', task_id: 'tsk_1' }] }
    expect(globalFeed({ ...INITIAL_STATE, messages: [...messages, bound] }).length).toBe(1)
  })
})
