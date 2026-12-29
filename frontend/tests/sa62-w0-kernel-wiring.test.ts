/** SA-62 W0 · kernel wiring regressions (IA + Feed), no PASS claims. */
import { describe, expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { GateDto, WorkItemDto } from '../src/contracts/api'
import { cardActions } from '../src/features/mission/cardActions'
import { isHeartbeatEvent } from '../src/lib/labels'
import { executeCardAction } from '../src/lib/cardActionRunner'
import type { KernelTransport } from '../src/lib/transport'

const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const appShell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const chrome = [
  '../src/features/shell/MulticaChrome.tsx',
  '../src/features/shell/MulticaChromeRail.tsx',
  '../src/features/shell/MulticaChromeWorkPanel.tsx',
  '../src/features/shell/MulticaChromeWorkOptions.tsx',
  '../src/features/shell/MulticaChromePageHeader.tsx',
  '../src/features/shell/multicaChromeTypes.ts',
].map(path => readFileSync(new URL(path, import.meta.url), 'utf8')).join('\n')
const globalDispatch = readFileSync(new URL('../src/features/mission/globalDispatch.ts', import.meta.url), 'utf8')
const chatHost = readFileSync(new URL('../src/features/mission/OrcaChatHost.tsx',import.meta.url),'utf8')
const composerModels = readFileSync(new URL('../src/features/mission/composerModels.ts', import.meta.url), 'utf8')
const transport = readFileSync(new URL('../src/lib/transport.ts', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-08T00:00:00Z', updated_at: '2026-12-08T00:00:00Z', ...overrides,
  }
}
const gate = (id: string): GateDto => ({
  id, session_id: 'user:primary', task_id: 'tsk_1', kind: 'approval', payload: {}, state: 'open',
  expires_at: null, resolved_by: null, created_at: '2026-12-08T12:00:00Z',
})

describe('W-A01 · live peek feed is kernel-only', () => {
  it('stage and OrcaChatHost wire live view state and dialog messages', () => {
    expect(stage).toContain('state={view}')
    expect(chatHost).toContain('messages: dialogMessages')
  })
  it('OrcaChatHost re-reads task detail on connection, task, key, or retry changes', () => {
    expect(chatHost).toContain('[transport, taskId, detailKey, retry, state.connected]')
  })
})

describe('W-A02/A03/A04/A08 · events, gates, artifacts, pills', () => {
  it('identifies heartbeat events via labels.isHeartbeatEvent', () => {
    expect(isHeartbeatEvent('heartbeat')).toBe(true)
  })
  it('gate approval action is projected as a command', () => {
    const action = cardActions(item({ state: 'waiting' }), [gate('gat_1')]).find((a) => a.id === 'gate:approve')!
    expect(action.kind).toBe('command')
  })
})

describe('W-A05/A06/A07 · one composer, global task_ref:null, cancel', () => {
  it('stage omits legacy inline composer and transport accepts MessageSubmissionDto', () => {
    expect(stage).not.toContain('<MissionComposer')
    expect(transport).toContain('sendMessage(submission: MessageSubmissionDto)')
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
