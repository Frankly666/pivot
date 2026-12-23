import { describe, expect, it } from 'vitest'
import { BUNDLED_TOOL, checkWorker, localToolAvailable, nodeIssue, reportsAdapter } from '../src/features/settings/workerReadiness'

const now = Date.parse('2026-12-13T10:00:00.000Z')
const model = 'workbuddy/hy4std'
const inventory = (value: unknown) => ({
  id: 'n1', name: 'Node', capacity: 1, revoked: false, paused: false,
  last_seen_at: new Date(now - 10000).toISOString(),
  labels: { coordinator_v1: true, 'executor:claude-code': value },
})
const worker = inventory('2.0')
const profile = {
  enabled: true, model, fallback_model: 'workbuddy/hy4flash', max_concurrent: 1,
  effort: 'high', heartbeat_interval_s: 10, timeout_s: 120, allowed_access: ['readonly'],
}
const state = {
  id: BUNDLED_TOOL, profile, worker, now, loading: false, failure: false, paused: false,
  modelIds: [model], target: worker.id,
}

describe('worker readiness uses only directly observed dispatch signals', () => {
  it.each([false, 0, null, undefined, '', ' ', 'False', '0', 'unavailable', ' Unavailable ', 'unknown', 'missing', {}, []])(
    'rejects incomplete or negative adapter reports (%j)', (version) => {
      const invalid = inventory(version)
      expect(reportsAdapter(invalid, BUNDLED_TOOL)).toBe(false)
      expect(checkWorker({ ...state, worker: invalid }).state).toBe('missing')
    },
  )
  it('requires the selected worker, its actual tool, and a recent coordinator report', () => {
    expect(checkWorker(state).state).toBe('ready')
    expect(checkWorker({ ...state, worker: undefined }).state).toBe('missing')
    expect(checkWorker({ ...state, target: 'different' }).state).toBe('missing')
    expect(checkWorker({ ...state, id: 'codex' }).state).toBe('missing')
    for (const bad of [
      { paused: true }, { revoked: true }, { last_seen_at: null }, { last_seen_at: 'not-a-date' },
      { last_seen_at: new Date(now + 1).toISOString() }, { labels: {} },
      { labels: { coordinator_v1: '0' } }, { labels: { coordinator_v1: 'false' } },
    ]) expect(nodeIssue({ ...worker, ...bad }, now)).not.toBeNull()
    expect(nodeIssue(worker, now + 80000)).toBeNull()
    expect(nodeIssue(worker, now + 80001)).not.toBeNull()
  })
  it('never infers a running node from local CLI, even with some other worker online', () => {
    const probe = { installed: true, adapter: true }
    expect(localToolAvailable('unknown-tool', probe)).toBe(false)
    expect(localToolAvailable('codex', probe)).toBe(true)
    expect(localToolAvailable('claude-code', { ...probe, installed: false })).toBe(false)
    expect(localToolAvailable('claude-code', probe)).toBe(true)
    expect(checkWorker({ ...state, target: '', probe }).state).toBe('missing')
  })
  it('gates readiness on configured profile, verified selected model, read access and scheduler', () => {
    for (const blocked of [
      { modelIds: [] }, { modelIds: ['some/other'] }, { paused: true }, { profile: undefined },
      { profile: { ...profile, enabled: false } }, { profile: { ...profile, allowed_access: ['worktree'] } },
    ]) expect(checkWorker({ ...state, ...blocked }).state).toBe('missing')
    expect(checkWorker({ ...state, loading: true }).state).toBe('checking')
    expect(checkWorker({ ...state, failure: true }).state).toBe('failed')
  })
})
