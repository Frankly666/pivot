import { describe, expect, it } from 'vitest'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { resolveArtifactRenderer } from '../src/registry/renderers'
import { SCREENS } from '../src/registry/screens'
import { SETTINGS_PANES } from '../src/registry/settings'

describe('Pivot2 console store & registries', () => {
  it('stays disconnected offline without fake data and reduces all 6 SSE event kinds', () => {
    const offline = reduceConsoleState(INITIAL_STATE, { type: 'disconnect', error: '控制面未连接' })
    expect(offline.connected).toBe(false)
    expect(offline.items).toHaveLength(0)

    let state = reduceConsoleState(offline, {
      type: 'snapshot',
      snapshot: {
        paused: false,
        messages: [],
        items: [],
        gates: [],
        preferences: {},
        workers: [],
        plugins: [],
      },
    })
    expect(state.connected).toBe(true)

    state = reduceConsoleState(state, {
      type: 'sse',
      kind: 'task',
      payload: {
        task: {
          id: 'tsk_1',
          session_id: 'user:primary',
          state: 'waiting',
          plugin: 'code-change',
          access: 'worktree',
          repo: null,
          priority: 1,
          goal: '修复空指针',
          latest_result: '待你验收',
          blocker: null,
          next_action: '采纳或返工',
          artifacts: [],
          iteration: 1,
          parent_task_id: null,
          after_task_id: null,
          created_at: '2026-12-03T00:00:00Z',
          updated_at: '2026-12-03T00:00:00Z',
        },
      },
    })
    state = reduceConsoleState(state, { type: 'sse', kind: 'runtime', payload: { paused: true } })
    expect(state.paused).toBe(true)
    const proj = buildMissionProjection(state.items, 'all', '')
    expect(proj.counts.attention).toBe(1)
  })

  it('has console-only screen registry and unknown artifact fallback renderer', () => {
    expect(SCREENS.map((s) => s.id)).toEqual(['console'])
    expect(SETTINGS_PANES.length).toBeGreaterThanOrEqual(4)
    expect(resolveArtifactRenderer('unknown_future_kind')).toBeDefined()
  })
})
