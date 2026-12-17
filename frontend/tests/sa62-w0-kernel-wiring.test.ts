/** SA-62 W0 · kernel wiring regressions (IA + Feed), no PASS claims. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { GateDto, MessageDto, TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { buildFeed, MULTICA_TRIAGE_FEED, feedGates, kernelEventsWithoutHeartbeats, messageTaskRef, taskEventToFeedEntry, taskMessagesToFeedEntries } from '../src/features/mission/activityFeedAdapter'
import { feedFromTaskDetail, feedKernelActivity } from '../src/features/mission/feedKernelActivity'
import { globalFeed } from '../src/features/mission/GlobalSuperAgentDrawer'
import { cardActions } from '../src/features/mission/cardActions'
import { MulticaActivityFeed } from '../src/features/mission/MulticaActivityFeed'
import { INITIAL_STATE } from '../src/lib/store'
import { isHeartbeatEvent } from '../src/lib/labels'
import { executeCardAction } from '../src/lib/cardActionRunner'
import type { KernelTransport } from '../src/lib/transport'

const peek = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const appShell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const chrome = readFileSync(new URL('../src/features/shell/MulticaChrome.tsx', import.meta.url), 'utf8')
const globalDispatch = readFileSync(new URL('../src/features/mission/globalDispatch.ts', import.meta.url), 'utf8')
const kernelFeed = readFileSync(new URL('../src/features/mission/feedKernelActivity.ts', import.meta.url), 'utf8')
const feedComponent = readFileSync(new URL('../src/features/mission/MulticaActivityFeed.tsx', import.meta.url), 'utf8')
const chatHost = readFileSync(new URL('../src/features/mission/OrcaChatHost.tsx',import.meta.url),'utf8')
const useTaskEvents = readFileSync(new URL('../src/features/mission/useTaskEvents.ts', import.meta.url), 'utf8')
const composerModels = readFileSync(new URL('../src/features/mission/composerModels.ts', import.meta.url), 'utf8')
const transport = readFileSync(new URL('../src/lib/transport.ts', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}
const event = (id: string, kind: string, summary: string, extra: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id, kind, summary, actor: 'wrk_1', occurred_at: `2026-12-08T12:${id.padStart(2, '0')}:00Z`, ...extra,
})
const gate = (id: string): GateDto => ({
  id, session_id: 'user:primary', task_id: 'tsk_1', kind: 'approval', payload: {}, state: 'open',
  expires_at: null, resolved_by: null, created_at: '2026-12-08T12:00:00Z',
})
const message = (id: string, overrides: Partial<MessageDto> = {}): MessageDto => ({
  id, session_id: 'user:primary', channel: 'web', client_message_id: id, role: 'user', text: id,
  blocks: [], status: 'done', turn_id: null, created_at: '2026-12-08T12:00:00Z', ...overrides,
})

describe('W-A01 · live peek feed is kernel-only', () => {
  it('buildFeed(..., false) never prepends the triage story', () => {
    const rows = feedKernelActivity({ item: item(), events: [event('1', 'progress', '读取 SKILL.md')] })
    expect(buildFeed(rows, false)).toEqual(rows)
    expect(buildFeed([], false).length).toBe(0)
    expect(MULTICA_TRIAGE_FEED.length).toBeGreaterThan(0) // demo fixture stays for non-live probes
    expect(peek).not.toContain('includeStory')
    expect(kernelFeed).toContain('TaskDetailDto')
  })
  it('the peek passes kernel/status/gate/attachment props into the ONE donor feed', () => {
    expect(peek).toContain('kernel status={feedStatus}')
    expect(peek).toContain('onDetail={onDetail}')
    expect(peek).toContain('onGateAction=')
    expect(peek).toContain('onUpload={onUpload}')
    expect((peek.match(/<MulticaActivityFeed/g) ?? []).length).toBe(2)
    expect(stage).toContain('state={view}')
    expect(chatHost).toContain('messages: dialogMessages')
  })
  it('kernel=true suppresses the demo gallery and ACM-151 PR fixture', () => {
    const html = renderToStaticMarkup(createElement(MulticaActivityFeed, {
      entries: buildFeed([event('1', 'progress', '真事件')].map(taskEventToFeedEntry), false),
      onSubmit: () => undefined, kernel: true, status: 'ready',
    }))
    expect(html).toContain('data-kernel-feed="events"')
    expect(html).toContain('data-kernel-feed-count="1"')
    expect(html).not.toContain('ACM-151')
    expect(html).not.toContain('data-mc="activity-blocks"')
    expect(html).not.toContain('148 个测试') // demo PR checks must not be faked
    expect(html).not.toContain('导出耗时与行数')
    const empty = renderToStaticMarkup(createElement(MulticaActivityFeed, { entries: [], onSubmit: () => undefined, kernel: true, status: 'ready' }))
    expect(empty).toContain('data-kernel-feed="empty"')
    const loading = renderToStaticMarkup(createElement(MulticaActivityFeed, { entries: [], onSubmit: () => undefined, kernel: true, status: 'loading' }))
    expect(loading).toContain('data-kernel-feed="loading"')
  })
  it('useTaskEvents reads the whole TaskDetailDto and re-reads on revision', () => {
    expect(useTaskEvents).toContain('transport.fetchTaskDetail(taskId, controller.signal)')
    expect(useTaskEvents).toContain('[transport, taskId, revision]')
    expect(useTaskEvents).toContain('setGates(next.gates)')
    expect(chatHost).toContain('[transport, taskId, detailKey, retry, state.connected]')
  })
  it('feedFromTaskDetail maps gates/events/artifacts from one GET body', () => {
    const detail = { task: item({ artifacts: [{ kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '报告' }] }), events: [event('1', 'progress', '读取 SKILL.md')], gates: [gate('gat_1')] }
    const rows = feedFromTaskDetail(detail, [message('m1', { blocks: [{ kind: 'task', task_id: 'tsk_1' }] })])
    expect(rows.map((r) => r.id)).toContain('gate:gat_1')
    expect(rows.map((r) => r.id)).toContain('tsk_1-artifacts')
    expect(rows.map((r) => r.id)).toContain('m1')
    expect(rows.map((r) => r.id)).toContain('tsk_1-state-1')
  })
})

describe('W-A02/A03/A04/A08 · events, gates, artifacts, pills', () => {
  it('drops heartbeats in the adapter path using labels.isHeartbeatEvent', () => {
    const events = [event('1', 'progress', '执行进度'), event('2', 'heartbeat', '心跳'), event('3', 'completed', '完成')]
    expect(isHeartbeatEvent('heartbeat')).toBe(true)
    expect(kernelEventsWithoutHeartbeats(events).map((e) => e.id)).toEqual(['1', '3'])
    const rows = feedKernelActivity({ item: item(), events })
    expect(rows.some((r) => r.details?.kind === 'heartbeat')).toBe(false)
    expect(rows.find((r) => r.id === '3')?.action).toBe('task_completed')
    expect(rows.find((r) => r.id === '1')?.details?.label).toBe('执行进度')
  })
  it('maps DiffStat-only events to a commit attachment without inventing checks', () => {
    const rows = feedKernelActivity({ item: item(), events: [event('4', 'progress', '改代码', { additions: 12, deletions: 3, path: 'src/a.ts' })] })
    const attachment = rows.find((r) => r.id === '4')?.attachments?.[0]
    expect(attachment).toMatchObject({ kind: 'commit', added: 12, removed: 3 })
    expect('checks' in (attachment ?? {})).toBe(false)
    expect(taskEventToFeedEntry(event('4', 'progress', '改代码', { additions: 12, deletions: 3 })).action).toBe('code_committed')
  })
  it('gate rows carry their kernel gate id and resolve via the peek sheet only', () => {
    const rows = feedGates([gate('gat_1'), { ...gate('gat_2'), state: 'resolved' }], 'tsk_1')
    expect(rows).toHaveLength(1)
    expect(rows[0].details?.gate_id).toBe('gat_1')
    expect(rows[0].action).toBe('status_changed')
    expect(peek).toContain('data-peek-card-sheet')
    expect(feedComponent).toContain('data-kernel-gate-action')
    const action = cardActions(item({ state: 'waiting' }), [gate('gat_1')]).find((a) => a.id === 'gate:approve')!
    expect(action.kind).toBe('command')
  })
  it('artifacts keep their kernel uri and pills come from WorkItemDto', () => {
    const withArtifact = item({ artifacts: [{ kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '报告', size: 9136 }], blocker: '受阻原因', access: 'external', priority: 1 })
    const rows = feedKernelActivity({ item: withArtifact, events: [] })
    const file = rows.find((r) => r.id === 'tsk_1-artifacts')?.attachments?.[0]
    expect(file).toMatchObject({ kind: 'file', title: '报告', uri: '/api/v1/user/artifacts/a', size: 9136 })
    expect(peek).toContain('data-kernel-pill="blocker"')
    expect(peek).toContain('data-kernel-pill="state"')
    expect(peek).toContain('data-kernel-pill="priority"')
    expect(peek).toContain('data-kernel-pill="access"')
    expect(peek).toContain('data-kernel-pill="goal"')
    expect(peek).toContain('transport.resolveHref(artifact.uri)')
  })
})

describe('W-A05/A06/A07 · one composer, global task_ref:null, cancel', () => {
  it('peek submit pins task_ref=item.id; global submit pins null', () => {
    expect(peek).toContain('task_ref: item.id')
    expect(readFileSync(new URL('../src/features/mission/GlobalSuperAgentDrawer.tsx', import.meta.url), 'utf8')).toContain('task_ref: null')
    expect(peek).not.toContain('<MissionComposer')
    expect(stage).not.toContain('<MissionComposer')
    expect((peek.match(/data-mc="peek-composer"/g) ?? []).length).toBe(1)
    expect(transport).toContain('sendMessage(submission: MessageSubmissionDto)')
  })
  it('global feed is kernel-only messages with task_ref:null (W-A09 seam)', () => {
    const global = message('g1')
    const bound = message('m1', { blocks: [{ kind: 'task', task_id: 'tsk_1' }] })
    expect(messageTaskRef(global)).toBeNull()
    expect(messageTaskRef(bound)).toBe('tsk_1')
    expect(taskMessagesToFeedEntries([global, bound], 'tsk_1').map((e) => e.id)).toEqual(['m1'])
    expect(globalFeed({ ...INITIAL_STATE, messages: [global, bound] }).map((e) => e.id)).toEqual(['g1'])
  })
  it('cancel is a peek-only command routed to cancelWorkItem via cardActionRunner', async () => {
    const cancel = cardActions(item({ state: 'working' }), []).find((a) => a.id === 'task:cancel')
    expect(cancel?.kind).toBe('command')
    const calls: [string, string][] = []
    const fake = {
      cancelWorkItem: async (id: string, commandId: string) => { calls.push([id, commandId]) },
    } as unknown as KernelTransport
    await executeCardAction(fake, { action: cancel!, context: { taskId: 'tsk_1', gateId: null }, commandId: 'cmd_1' })
    expect(calls).toEqual([['tsk_1', 'cmd_1']])
    expect(readFileSync(new URL('../src/features/mission/MissionCard.tsx', import.meta.url), 'utf8')).not.toContain('task:cancel')
  })
})

describe('W-B04/B05/A14 · IA + Magpie worker model', () => {
  it('focusDispatch → global right drawer; no left dispatch DOM', () => {
    expect(appShell).toContain('const focusDispatch = useCallback(() => requestGlobalDispatch(), [])')
    expect(appShell).not.toContain('.mc-panel__dispatch textarea')
    expect(chrome).not.toContain('mc-panel__dispatch')
    expect(chrome).toContain('onExpand={onOpenDispatch}')
    expect(stage).toContain('onOpenDispatch={openFullDispatch}')
    expect(globalDispatch).toContain('subscribeGlobalDispatch')
    expect(stage).toContain('subscribeGlobalDispatch(openGlobalDrawer)')
  })
  it('model.worker preference path is not regressed', () => {
    expect(composerModels).toContain("const WORKER_KEY = 'model.worker'")
    expect(composerModels).toContain("dispatch.savePreference(WORKER_KEY, id)")
    expect(transport).toContain("'/user/preferences'")
  })
})
