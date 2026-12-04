import { afterEach, describe, expect, it, vi } from 'vitest'
import { reconnectDelay, STREAM_STALE_MS } from '../src/lib/reconnect'
import { KernelTransport, type StreamDisconnect, type StreamHandlers } from '../src/lib/transport'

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
    expect(FakeEventSource.last?.url).toBe('/api/v1/user/stream?after=3')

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
