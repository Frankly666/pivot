import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { HudViews } from '../src/features/mission/HudViews'
import { buildDispatches, buildTimelineNodes, buildTurns, processSummary, collectArtifacts, hudFieldAvailability } from '../src/features/mission/hudData'
import type { ConsoleState } from '../src/lib/store'
import { INITIAL_STATE } from '../src/lib/store'
import type { WorkItemDto } from '../src/contracts/api'

const task = (id: string, extra: Partial<WorkItemDto> = {}): WorkItemDto => ({
  id, session_id: 'user:primary', state: 'working', plugin: 'p', access: 'readonly', repo: null,
  priority: 2, goal: `目标 ${id}`, latest_result: null, blocker: null, next_action: null,
  artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null,
  created_at: '2026-12-10T00:00:00Z', updated_at: '2026-12-10T00:00:00Z', ...extra,
})

describe('HUD smoke', () => {
  it('renders four tabs and no branches without created_by_turn', () => {
    const state = { ...INITIAL_STATE, items: [task('a')], messages: [] } as ConsoleState
    const html = renderToStaticMarkup(createElement(HudViews, { state, conversation: createElement('div', { 'data-conversation': '' }) }))
    expect(html).toContain('data-slot="tabs-list"')
    expect(html).toContain('data-variant="line"')
    expect(html).toContain('data-hud-dispatch-unavailable')
    expect(html).not.toContain('data-hud-dispatch=')
  })
  it('anchors branches and folds +N with real created_by_turn', () => {
    const state = { ...INITIAL_STATE,
      messages: [{ id: 'm1', session_id: 's', channel: 'web', client_message_id: 'c1', role: 'user', text: '派发', blocks: [], status: 'done', turn_id: 't1', created_at: '2026-12-10T00:00:00Z' }],
      items: ['a','b','c'].map((id) => task(id, { created_by_turn: 't1', active_job: { job_id: 'j'+id, job_state: 'leased', worker_id: 'w', worker_name: 'w-'+id, executor: 'claude-code', started_at: '2026-12-10T00:00:00Z', completed_at: '2026-12-10T00:02:00Z', attempts: 1, fencing_token: 1 } })),
    } as ConsoleState
    const html = renderToStaticMarkup(createElement(HudViews, { state, conversation: createElement('div'), now: new Date('2026-12-10T00:05:00Z').getTime() }))
    expect(html).toContain('data-hud-turn="t1"')
    expect(html).toContain('data-hud-branch-fold="1"')
    expect(html).toContain('2 分钟')
    expect(html).toContain("data-mc=\"timeline-handoff\"")
  })
  it('derives branches only from created_by_turn and durations from job timestamps', () => {
    const now = new Date('2026-12-10T00:05:00Z').getTime()
    const plain = task('a')
    const anchored = task('b', {
      created_by_turn: 't1',
      active_job: { job_id: 'j1', job_state: 'done', worker_id: 'w', worker_name: 'w-b', executor: 'claude-code', started_at: '2026-12-10T00:00:00Z', completed_at: '2026-12-10T00:02:00Z', attempts: 1, fencing_token: 1 },
    })
    expect(hudFieldAvailability([plain])).toEqual({ createdByTurn: false, activeJob: false, clarifyGate: true })
    expect(buildDispatches([plain, anchored], null, now)).toHaveLength(1)
    const [branch] = buildDispatches([plain, anchored], null, now)
    expect(branch.turnId).toBe('t1')
    expect(branch.durationMs).toBe(120_000)
    const turns = buildTurns([{ id: 'm1', session_id: 's', channel: 'web', client_message_id: 'c1', role: 'user', text: '派发', blocks: [], status: 'done', turn_id: 't1', created_at: '2026-12-10T00:00:00Z' }])
    expect(buildTimelineNodes(turns, [branch])[0].dispatches).toEqual([branch])
  })
  it('never invents a process summary or an artifact row', () => {
    expect(processSummary([])).toBeNull()
    expect(processSummary([{ id: 'e', kind: 'heartbeat', summary: '', actor: 'w', occurred_at: '2026-12-10T00:00:00Z' }])).toBeNull()
    const summary = processSummary([
      { id: 'e1', kind: 'progress', summary: '编辑 src/a.ts', actor: 'w', occurred_at: '2026-12-10T00:00:00Z', path: 'src/a.ts', additions: 42, deletions: 2 },
      { id: 'e2', kind: 'command', summary: 'pnpm test', actor: 'w', occurred_at: '2026-12-10T00:01:00Z' },
    ])
    expect(summary?.text).toBe('1 次编辑 · 1 条命令 +42 −2')
    expect(collectArtifacts(task('p'))).toEqual([])
  })
})
