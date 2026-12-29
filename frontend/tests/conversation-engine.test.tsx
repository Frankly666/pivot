import { act } from 'react'
import { describe, expect, it } from 'vitest'
import { mount } from './interactionHarness'
import type { MessageDto } from '../src/contracts/api'
import { conversationReducer, mergeMonotonicMessages } from '../src/entities/conversation/conversationReducer'
import { createSerialScopeQueue } from '../src/entities/conversation/conversationQueue'
import { useSharedTransport } from '../src/entities/conversation/conversationTransport'

function message(overrides: Partial<MessageDto> = {}): MessageDto {
  return {
    id: 'm1', session_id: 'primary', channel: 'web', client_message_id: 'c1', role: 'user', text: 'hello',
    blocks: [], status: 'pending', turn_id: 'turn-1', created_at: '2026-12-29T00:00:00Z', ...overrides,
  }
}

describe('conversation engine reducer', () => {
  it('merges user delivery monotonically and settles a history-only turn', () => {
    const terminal = message({ status: 'done' })
    expect(mergeMonotonicMessages([terminal], [message({ status: 'pending' })])).toEqual([terminal])
    const state = {
      scope: { kind: 'global' as const }, messages: [], outbox: [], stream: null, liveStatus: null, offline: false,
      activeTurnId: 'turn-1', activeTurnStatus: 'processing' as const, lastTurnStatus: null,
    }
    const active = conversationReducer(state, { type: 'HISTORY_MERGED', messages: [message()] })
    expect(active.messages[0]?.status).toBe('processing')
    const queued = conversationReducer(active, { type: 'OUTBOX_ENQUEUED', entry: { key: 'c1', request: { text: 'hello' }, state: 'pending' } })
    const accepted = conversationReducer(queued, { type: 'OUTBOX_ACCEPTED', key: 'c1' })
    expect(accepted.outbox[0]?.state).toBe('accepted')
    const failed = conversationReducer(accepted, { type: 'OUTBOX_FAILED', key: 'c1', error: 'offline' })
    expect(failed.outbox[0]?.error).toBe('offline')
    expect(conversationReducer(failed, { type: 'OUTBOX_REMOVED', key: 'c1' }).outbox).toEqual([])
  })
})

describe('conversation engine queue', () => {
  it('serializes one scope, runs different scopes concurrently, and recovers after rejection', async () => {
    const queue = createSerialScopeQueue()
    const events: string[] = []
    let release!: () => void
    const gate = new Promise<void>(resolve => { release = resolve })
    const first = queue.enqueue('task:a', async () => { events.push('a:start'); await gate; events.push('a:end'); return 'a' })
    const second = queue.enqueue('task:a', async () => { events.push('a:second'); return 'second' })
    const other = queue.enqueue('task:b', async () => { events.push('b'); return 'b' })
    await other
    expect(events).toEqual(['a:start', 'b'])
    release()
    await expect(first).resolves.toBe('a')
    await expect(second).resolves.toBe('second')
    expect(events).toEqual(['a:start', 'b', 'a:end', 'a:second'])
    await expect(queue.enqueue('task:a', async () => { throw new Error('boom') })).rejects.toThrow('boom')
    await expect(queue.enqueue('task:a', async () => 'recovered')).resolves.toBe('recovered')
    expect(queue.pending()).toBe(0)
  })

  it('deduplicates an in-flight request by scope and key', async () => {
    const queue = createSerialScopeQueue()
    let calls = 0
    const task = () => new Promise<number>(resolve => { calls += 1; setTimeout(() => resolve(calls), 0) })
    const first = queue.enqueue('daily:one', task, 'client-1')
    const duplicate = queue.enqueue('daily:one', task, 'client-1')
    expect(duplicate).toBe(first)
    await expect(first).resolves.toBe(1)
    expect(calls).toBe(1)
  })
})

describe('conversation engine architecture', () => {
  it('reuses the injected transport through the hook', async () => {
    const injected = { base: '/test' } as never
    const values: unknown[] = []
    function Probe() {
      values.push(useSharedTransport(injected))
      return null
    }
    const mounted = await mount(<Probe />)
    try {
      expect(values[0]).toBe(injected)
      await act(async () => { await mounted.rerender(<Probe />) })
      expect(values.at(-1)).toBe(injected)
    } finally { await mounted.unmount() }
  })

  it('keeps the static V1 and V2 guardrails in the shape checker', async () => {
    const source = await import('node:fs/promises')
    const shape = await source.readFile(new URL('../../scripts/check_shape.py', import.meta.url), 'utf8')
    expect(shape).toContain('V1: new vendor/orca import in')
    expect(shape).toContain('V2: rogue KernelTransport instantiation in')
    expect(shape).toContain('tailwind.orca.entry.css')
    expect(shape).toContain('VENDOR_HOSTS')
  })
})
