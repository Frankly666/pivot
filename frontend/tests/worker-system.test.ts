import { describe, expect, it } from 'vitest'
import { workerSystem } from '../src/features/settings/workerReadiness'

const now = Date.parse('2026-12-13T10:00:00.000Z')
const node = (os: unknown) => ({
  id: 'target', name: 'Worker', capacity: 1, revoked: false, paused: false,
  last_seen_at: new Date(now - 1000).toISOString(),
  labels: { coordinator_v1: true, os },
})

describe('display only the target worker’s fresh platform report', () => {
  it.each([['Darwin', 'macOS'], ['macos', 'macOS'], ['mac', 'macOS'], ['linux', 'Linux']])(
    '%s renders as %s', (os, name) => expect(workerSystem(node(os), now)).toBe(name),
  )
  it.each([undefined, null, '', true, {}, 'other-system', 'linux or mac'])(
    'does not guess %j', os => expect(workerSystem(node(os), now)).toBeNull(),
  )
  it('ignores enrollment-only, stale, paused and revoked data', () => {
    const n = node('linux')
    expect(workerSystem({ ...n, labels: { os: 'linux' } }, now)).toBeNull()
    expect(workerSystem(n, now + 89_001)).toBeNull()
    expect(workerSystem({ ...n, paused: true }, now)).toBeNull()
    expect(workerSystem({ ...n, revoked: true }, now)).toBeNull()
  })
})
