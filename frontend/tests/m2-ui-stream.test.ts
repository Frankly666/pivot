import { afterEach, describe, expect, it, vi } from 'vitest'
import { reconnectDelay, STREAM_STALE_MS } from '../src/lib/reconnect'
import { KernelTransport, type StreamDisconnect, type StreamHandlers } from '../src/lib/transport'
import { TurnLookupActivityState, WORK_LOOKUP_HINT_TTL_MS } from '../src/lib/turnLookupActivity'

class FakeEventSource {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSED = 2
  static last: FakeEventSource | null = null
  readonly url: string
  readyState = 1
  onerror: (() => void) | null = null
  closed = false
  private listeners = new Map<string, ((event: unknown) => void)[]>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.last = this
  }

  addEventListener(name: string, handler: (event: unknown) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), handler])
  }

  emit(name: string, data: unknown, lastEventId = '7') {
    for (const handler of this.listeners.get(name) ?? []) handler({ data: JSON.stringify(data), lastEventId })
  }

  close() {
    this.closed = true
    this.readyState = 2
  }
}

function handlers(onDisconnect: (info: StreamDisconnect) => void): StreamHandlers {
  return {
    onMessage: () => undefined,
    onWorkItem: () => undefined,
    onGate: () => undefined,
    onTurn: () => undefined,
    onRuntime: () => undefined,
    onHeartbeat: () => undefined,
    onDisconnect,
  }
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  FakeEventSource.last = null
})

describe('stream watchdog and reconnect', () => {
  it('treats a silent stream as disconnected after the stale window, then reports the last cursor', () => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    const seen: StreamDisconnect[] = []
    const close = new KernelTransport('/api/v1').openStream(handlers((info) => seen.push(info)), 3, 1000)
    expect(FakeEventSource.last?.url).toBe('/api/v1/user/stream?after=3&work_activity=true')

    vi.advanceTimersByTime(900)
    FakeEventSource.last?.emit('heartbeat', {})
    vi.advanceTimersByTime(900)
    expect(seen).toHaveLength(0)

    vi.advanceTimersByTime(200)
    expect(seen).toEqual([{ reason: 'stale', status: null, cursor: 7 }])
    expect(FakeEventSource.last?.closed).toBe(true)
    close()
  })

  it('reports a transport error once and never double-fires with the watchdog', () => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    const seen: StreamDisconnect[] = []
    new KernelTransport('/api/v1').openStream(handlers((info) => seen.push(info)), 0, 1000)
    FakeEventSource.last?.onerror?.()
    FakeEventSource.last?.onerror?.()
    vi.advanceTimersByTime(5000)
    expect(seen).toEqual([{ reason: 'stream', status: null, cursor: 0 }])
  })

  it('closing the stream on purpose does not report a disconnect', () => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    const seen: StreamDisconnect[] = []
    const close = new KernelTransport('/api/v1').openStream(handlers((info) => seen.push(info)), 0, 1000)
    close()
    FakeEventSource.last?.onerror?.()
    vi.advanceTimersByTime(5000)
    expect(seen).toHaveLength(0)
  })

  it('keeps only live owner lookup facts, never advances cursor or shows an ended turn', () => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    const open = new KernelTransport('/api/v1')
    const onCursor = vi.fn()
    const onMessage = vi.fn()
    const onTurn = vi.fn()
    const handlersWithCursor = { ...handlers(vi.fn()), onCursor, onMessage, onTurn }
    open.openStream(handlersWithCursor, 3, 1000)
    const es = FakeEventSource.last!
    const turn = 'trn_' + '5'.repeat(16)
    const activity = { kind: 'lookup', phase: 'begin', activity_id: 'c'.repeat(32), turn_id: turn, channel: 'web', session_id: 'user:primary' }
    es.emit('turn_activity', { ...activity, session_id: 'daily:test' })
    es.emit('turn_activity', { ...activity, kind: 'model_thought' })
    es.emit('turn_activity', { ...activity, phase: 'pending', activity_id: 'malformed' })
    expect(open.workLookupActivity.has(turn)).toBe(false)
    es.emit('turn_activity', activity, '88')
    es.emit('turn_activity', { ...activity, activity_id: 'd'.repeat(32) })
    expect(open.workLookupActivity.has(turn)).toBe(true)
    expect(open.workLookupActivity.has('trn_' + '6'.repeat(16))).toBe(false)
    expect(onCursor).not.toHaveBeenCalled()
    expect(onMessage).not.toHaveBeenCalled()
    es.emit('turn_activity', { ...activity, phase: 'failed' })
    expect(open.workLookupActivity.has(turn)).toBe(true)
    es.emit('turn', { phase: 'end', turn_id: turn, channel: 'web', session_id: 'user:primary' }, '6')
    expect(onTurn).toHaveBeenCalledOnce()
    expect(open.workLookupActivity.has(turn)).toBe(false)
    es.emit('turn_activity', activity)
    expect(open.workLookupActivity.has(turn)).toBe(false)
    expect(onCursor.mock.calls).toEqual([[6]])

    const next = 'trn_' + '6'.repeat(16)
    es.emit('turn_activity', { ...activity, turn_id: next, activity_id: 'e'.repeat(32) })
    expect(open.workLookupActivity.has(next)).toBe(true)
    es.onerror?.()
    expect(open.workLookupActivity.has(next)).toBe(false)
    const close = open.openStream(handlersWithCursor, 6, 1000)
    expect(open.workLookupActivity.has(next)).toBe(false)
    es.emit('turn_activity', { ...activity, turn_id: next, activity_id: 'e'.repeat(32) })
    expect(open.workLookupActivity.has(next)).toBe(false)
    close()
  })

  it('expires real begin with no terminal while heartbeat and duplicate delivery continue', () => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    const wire = new KernelTransport('/api/v1')
    const noDisconnect = vi.fn()
    const close = wire.openStream(handlers(noDisconnect))
    const source = FakeEventSource.last!
    const turn_id = 'trn_' + '8'.repeat(16)
    const begin = { turn_id, activity_id: 'a'.repeat(32), session_id: 'user:primary', channel: 'web', kind: 'lookup', phase: 'begin' }
    source.emit('turn_activity', begin)
    expect(wire.workLookupActivity.has(turn_id)).toBe(true)
    vi.advanceTimersByTime(WORK_LOOKUP_HINT_TTL_MS / 2)
    source.emit('heartbeat', {}, '5')
    source.emit('turn_activity', begin)
    vi.advanceTimersByTime(WORK_LOOKUP_HINT_TTL_MS / 2)
    source.emit('heartbeat', {}, '6')
    source.emit('turn_activity', begin)
    expect(wire.workLookupActivity.has(turn_id)).toBe(false)
    expect(noDisconnect).not.toHaveBeenCalled()
    close()
  })

  it('retiring a prior claim neither revives its activity nor suppresses a new real ID', () => {
    vi.useFakeTimers()
    vi.stubGlobal('EventSource', FakeEventSource)
    const wire = new KernelTransport('/api/v1')
    const close = wire.openStream(handlers(vi.fn()))
    const source = FakeEventSource.last!
    const turn_id = 'trn_' + '8'.repeat(16)
    const scope = { turn_id, session_id: 'user:primary', channel: 'web' }
    const begin = { ...scope, activity_id: 'a'.repeat(32), kind: 'lookup', phase: 'begin' }
    source.emit('turn_activity', begin)
    source.emit('turn', {...scope, channel: 'im', phase: 'start'})
    expect(wire.workLookupActivity.has(turn_id)).toBe(true)
    source.emit('turn', {...scope, phase: 'start'}, '8')
    expect(wire.workLookupActivity.has(turn_id)).toBe(false)
    source.emit('turn_activity', begin)
    expect(wire.workLookupActivity.has(turn_id)).toBe(false)
    const next = {...begin, activity_id: 'b'.repeat(32)}
    source.emit('turn_activity', next)
    expect(wire.workLookupActivity.has(turn_id)).toBe(true)
    source.emit('turn_activity', {...begin, phase: 'done'})
    expect(wire.workLookupActivity.has(turn_id)).toBe(true)
    source.emit('turn', {...scope, phase: 'end', status: 'aborted'}, '10')
    source.emit('turn_activity', {...begin, activity_id: 'c'.repeat(32)})
    source.emit('turn', {...scope, phase: 'start'}, '11')
    source.emit('turn_activity', {...begin, activity_id: 'd'.repeat(32)})
    expect(wire.workLookupActivity.has(turn_id)).toBe(false)
    close()
  })

  it('read-only Work view unsubscribes and retires only its currently visible turn', () => {
    vi.useFakeTimers()
    const projection = new TurnLookupActivityState()
    const turn_id = 'trn_' + '8'.repeat(16)
    const begin = { turn_id, activity_id: 'a'.repeat(32), session_id: 'user:primary',
      channel: 'web', kind: 'lookup', phase: 'begin' }
    const close = projection.view.subscribe(turn_id, vi.fn())
    projection.receive(begin)
    expect(projection.view.has(turn_id)).toBe(true)
    close()
    projection.receive(begin)
    expect(projection.view.has(turn_id)).toBe(false)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('has refuses an expired hint even before throttled timers have run', () => {
    vi.useFakeTimers()
    let now = 42
    const activity = new TurnLookupActivityState(8_000, () => now)
    const turn_id = 'trn_' + '8'.repeat(16)
    activity.receive({ turn_id, activity_id: 'a'.repeat(32), session_id: 'user:primary',
      channel: 'web', kind: 'lookup', phase: 'begin' })
    expect(activity.has(turn_id)).toBe(true)
    now += 8_001
    expect(activity.has(turn_id)).toBe(false)
    activity.clear()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('keeps the stale window above two kernel heartbeats and the backoff capped', () => {
    expect(STREAM_STALE_MS).toBeGreaterThanOrEqual(30000)
    expect(STREAM_STALE_MS).toBeLessThanOrEqual(60000)
    for (let attempt = 0; attempt < 64; attempt += 1) {
      for (const r of [0, 0.25, 0.5, 0.75, 1]) {
        const delay = reconnectDelay(attempt, () => r)
        expect(delay).toBeGreaterThan(0)
        expect(delay).toBeLessThanOrEqual(30000)
      }
    }
  })
})
