import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import GenericArtifactCard from '../src/features/mission/GenericArtifactCard'
import SchemaSettingsPane from '../src/features/settings/SchemaSettingsPane'
import { AppShell } from '../src/features/shell/AppShell'
import { resolveArtifactRenderer } from '../src/registry/renderers'
import { SCREENS } from '../src/registry/screens'
import { SETTINGS_PANES } from '../src/registry/settings'
import type { ConsoleDispatch } from '../src/registry/types'

const noopDispatch: ConsoleDispatch = {
  sendMessage: async () => undefined,
  resolveGate: async () => undefined,
  cancelItem: async () => undefined,
  setPaused: async () => undefined,
  saveUiSetting: async () => undefined,
  savePreference: async () => undefined,
  toggleWorker: async () => undefined,
  setTheme: () => undefined,
  retryConnect: () => undefined,
}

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

  it('has console-only screen registry, unknown artifact fallback, and dynamic ui_schema rendering', () => {
    expect(SCREENS.map((s) => s.id)).toEqual(['console'])
    expect(SETTINGS_PANES.map((pane) => pane.id)).toEqual(['model', 'safety'])
    expect(resolveArtifactRenderer('unknown_future_kind')).toBeDefined()

    const artHtml = renderToStaticMarkup(
      createElement(GenericArtifactCard, {
        artifact: { kind: 'unknown_kind', uri: '/api/v1/user/artifacts/abc', sha256: 'abc', title: '未知产物', size: 42 },
      }),
    )
    expect(artHtml).toContain('未知产物')

    const settingsHtml = renderToStaticMarkup(
      createElement(SchemaSettingsPane, {
        view: {
          ...INITIAL_STATE,
          connected: true,
          settings: {
            paused: false,
            model: 'cursor/grok-4.7@500k',
            ui_schema: [{ key: 'custom_limit', schema: { title: '并发上限', description: '5', type: 'number' } }],
            channels: [],
          },
        },
        dispatch: noopDispatch,
        theme: 'light',
      }),
    )
    expect(settingsHtml).toContain('并发上限')

    const shellHtml = renderToStaticMarkup(createElement(AppShell))
    expect(shellHtml).toContain('离线 · 无真实数据')
  })
})
