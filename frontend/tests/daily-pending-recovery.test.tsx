import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { document, fire, mount, type } from './interactionHarness'
import type { MessageDto } from '../src/contracts/api'
import {
  DAILY_PENDING_PREFIX,
  abandonDailyPending,
  clearConfirmedPending,
  dailyPendingKey,
  dailyPendingScope,
  dailyPendingThreadPrefix,
  listDailyPending,
  verifyDailyPending,
  writeDailyPending,
} from '../src/plugins/daily/pendingSends'

const { default: Daily } = await import('../src/plugins/daily/Daily')

class MemoryStorage {
  readonly items = new Map<string, string>()
  failWrite = false
  failRead = false
  writes = 0
  removes = 0
  get length() { return this.items.size }
  key(index: number) { return [...this.items.keys()][index] ?? null }
  getItem(key: string) {
    if (this.failRead) throw new Error('storage read blocked')
    return this.items.get(key) ?? null
  }
  setItem(key: string, value: string) {
    if (this.failWrite) throw new Error('storage quota exceeded')
    this.writes += 1
    this.items.set(key, String(value))
  }
  removeItem(key: string) {
    if (this.failWrite) throw new Error('storage quota exceeded')
    this.removes += 1
    this.items.delete(key)
  }
  clear() { this.items.clear() }
  raw() { return Object.fromEntries(this.items) }
}

class FakeEventSource {
  static last: FakeEventSource | null = null
  readonly url: string
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  private listeners = new Map<string, Array<(event: { data: string }) => void>>()
  constructor(url: string) {
    this.url = url
    FakeEventSource.last = this
  }
  addEventListener(name: string, handler: (event: { data: string }) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), handler])
  }
  close() { /* no-op */ }
}

function memorySession() {
  const items = new Map<string, string>()
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => { items.set(key, String(value)) },
    removeItem: (key: string) => { items.delete(key) },
    clear: () => items.clear(),
  }
}

let storage: MemoryStorage
let storageListeners: Set<(event: StorageEvent) => void>

const CLOUD_META = 'meta[name="pivot-cloud"][content="1"]'
const flush = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
const newId = () => crypto.randomUUID()

function cloudMeta() {
  return vi.spyOn(document, 'querySelector').mockImplementation((selector: string) =>
    selector === CLOUD_META ? document.createElement('meta') : null)
}

function dailyRow(overrides: Partial<MessageDto> = {}): MessageDto {
  return {
    id: 'msg_1', role: 'user', text: '云端问题', status: 'processing', turn_id: 'trn_1',
    client_message_id: '', channel: 'web', session_id: 'daily:test',
    created_at: '2026-12-18T00:00:00Z', blocks: [], ...overrides,
  }
}

async function emitStorage(key: string | null, newValue: string | null) {
  await act(async () => {
    for (const listener of [...storageListeners]) listener({ key, newValue, storageArea: storage } as unknown as StorageEvent)
  })
}

beforeEach(() => {
  const baseCreate = document.createElement.bind(document)
  vi.spyOn(document, 'createElement').mockImplementation(tag =>
    Object.assign(baseCreate(tag), { clientWidth: 0, closest: () => null }))
  storage = new MemoryStorage()
  storageListeners = new Set()
  Object.assign(window as unknown as Record<string, unknown>, {
    localStorage: storage,
    location: { origin: 'https://console.test' },
    setInterval,
    clearInterval,
    addEventListener(type: string, listener: (event: StorageEvent) => void) {
      if (type === 'storage') storageListeners.add(listener)
    },
    removeEventListener(type: string, listener: (event: StorageEvent) => void) {
      if (type === 'storage') storageListeners.delete(listener)
    },
  })
  vi.stubGlobal('sessionStorage', memorySession())
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  const target = window as unknown as Record<string, unknown>
  delete target.localStorage
  delete target.location
  delete target.setInterval
  delete target.clearInterval
  target.addEventListener = () => undefined
  target.removeEventListener = () => undefined
  FakeEventSource.last = null
})

describe('daily pending markers', () => {
  it('stores one non-sensitive marker per operation, scoped by origin and surface', () => {
    const scope = dailyPendingScope()
    expect(scope).toBeTruthy()
    const thread = newId()
    const clientA = newId()
    const clientB = newId()
    const otherThread = newId()
    expect(writeDailyPending(thread, clientA, 100)).toMatchObject({ ok: true })
    expect(writeDailyPending(thread, clientB, 200)).toMatchObject({ ok: true })
    expect(writeDailyPending(otherThread, clientA, 300)).toMatchObject({ ok: true })
    expect(listDailyPending(thread).map(record => record.client)).toEqual([clientA, clientB])
    expect(listDailyPending(thread)[0]!.key).toBe(`${DAILY_PENDING_PREFIX}:${scope}:${thread}:${clientA}`)
    expect(`${DAILY_PENDING_PREFIX}:${scope}:${thread}:${clientA}`.split(':')).toHaveLength(4)
    expect(listDailyPending(otherThread).map(record => record.client)).toEqual([clientA])
    expect(Object.keys(storage.raw())).toHaveLength(3)
    for (const [key, raw] of storage.items) {
      expect(key.startsWith(`${DAILY_PENDING_PREFIX}:`)).toBe(true)
      const parsed = JSON.parse(raw) as Record<string, unknown>
      expect(Object.keys(parsed).sort()).toEqual(['at', 'v'])
      expect(parsed).toMatchObject({ v: 1, at: expect.any(Number) })
    }
    const meta = cloudMeta()
    try {
      const cloudScope = dailyPendingScope()
      expect(cloudScope).not.toBe(scope)
      expect(listDailyPending(thread)).toEqual([])
      const cloudClient = newId()
      expect(writeDailyPending(thread, cloudClient, 400)).toMatchObject({ ok: true })
      expect(cloudScope && storage.items.has(`${DAILY_PENDING_PREFIX}:${cloudScope}:${thread}:${cloudClient}`)).toBe(true)
    } finally { meta.mockRestore() }
  })

  it('isolates corrupt markers and clears only a matched role=user echo', () => {
    const scope = dailyPendingScope()!
    const thread = newId()
    const matched = newId()
    const other = newId()
    const otherThread = newId()
    writeDailyPending(thread, matched, 1)
    writeDailyPending(thread, other, 2)
    writeDailyPending(otherThread, other, 3)
    const corrupt = {
      [`${DAILY_PENDING_PREFIX}:${scope}:${thread}:bad-json`]: '{',
      [`${DAILY_PENDING_PREFIX}:${scope}:${thread}:bad-shape`]: JSON.stringify({ v: 1 }),
      [`${DAILY_PENDING_PREFIX}:${scope}:${thread}:bad-version`]: JSON.stringify({ v: 2, at: 1 }),
      [`${DAILY_PENDING_PREFIX}:${scope}:${thread}:extra`]: JSON.stringify({ v: 1, at: 1, text: '秘密' }),
    }
    for (const [key, value] of Object.entries(corrupt)) storage.items.set(key, value)
    expect(listDailyPending(thread).map(record => record.client)).toEqual([matched, other])
    expect(clearConfirmedPending(thread, [{ role: 'assistant', client_message_id: matched }])).toEqual([])
    expect(clearConfirmedPending(thread, [{ role: 'user', client_message_id: matched }])).toEqual([matched])
    expect(storage.items.has(dailyPendingKey(scope, thread, matched))).toBe(false)
    expect(storage.items.has(dailyPendingKey(scope, thread, other))).toBe(true)
    expect(storage.items.has(dailyPendingKey(scope, otherThread, other))).toBe(true)
    for (const [key, value] of Object.entries(corrupt)) expect(storage.items.get(key)).toBe(value)
  })

  it('abandons only exact valid markers requested for one thread', () => {
    const scope = dailyPendingScope()!
    const thread = newId()
    const otherThread = newId()
    const drop = newId()
    const keep = newId()
    const cross = newId()
    writeDailyPending(thread, drop, 1)
    writeDailyPending(thread, keep, 2)
    writeDailyPending(otherThread, cross, 3)
    const corruptKey = `${DAILY_PENDING_PREFIX}:${scope}:${thread}:corrupt`
    const corruptValue = JSON.stringify({ v: 1, at: 4, text: '不要删除' })
    storage.items.set(corruptKey, corruptValue)
    const removed = abandonDailyPending(thread, [
      dailyPendingKey(scope, thread, drop),
      dailyPendingKey(scope, otherThread, cross),
      corruptKey,
    ])
    expect(removed).toEqual([dailyPendingKey(scope, thread, drop)])
    expect(listDailyPending(thread).map(record => record.client)).toEqual([keep])
    expect(listDailyPending(otherThread).map(record => record.client)).toEqual([cross])
    expect(storage.items.get(corruptKey)).toBe(corruptValue)
  })

  it('blocks sending when storage cannot be written, read back, scoped or opened', () => {
    const thread = newId()
    const client = newId()
    storage.failWrite = true
    expect(writeDailyPending(thread, client)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    expect(storage.items.size).toBe(0)
    storage.failWrite = false
    storage.failRead = true
    expect(writeDailyPending(thread, client)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    expect(storage.items.size).toBe(0)
    storage.failRead = false
    const target = window as unknown as Record<string, unknown>
    const savedLocation = target.location
    target.location = { origin: 'null' }
    expect(writeDailyPending(thread, client)).toMatchObject({ ok: false })
    target.location = savedLocation
    const savedStorage = target.localStorage
    delete target.localStorage
    expect(writeDailyPending(thread, client)).toMatchObject({ ok: false })
    target.localStorage = savedStorage
  })

  it('verifies the original marker read-only and fails closed when missing, changed, corrupt or unreadable', () => {
    const scope = dailyPendingScope()!
    const thread = newId()
    const client = newId()
    const otherThread = newId()
    const key = dailyPendingKey(scope, thread, client)
    const expected = JSON.stringify({ v: 1, at: 1234 })
    const otherKey = dailyPendingKey(scope, otherThread, newId())
    const otherValue = JSON.stringify({ v: 1, at: 7 })
    const corruptKey = `${DAILY_PENDING_PREFIX}:${scope}:${thread}:corrupt`
    const corruptValue = JSON.stringify({ v: 1, at: 1, text: '保留' })
    storage.items.set(otherKey, otherValue)
    storage.items.set(corruptKey, corruptValue)

    expect(writeDailyPending(thread, client, 1234)).toEqual({ ok: true, key })
    expect(storage.items.get(key)).toBe(expected)
    const writes = storage.writes
    const removes = storage.removes
    expect(verifyDailyPending(thread, client, 1234)).toEqual({ ok: true })

    storage.items.set(key, JSON.stringify({ v: 1, at: 1235 }))
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    expect(storage.items.get(key)).toBe(JSON.stringify({ v: 1, at: 1235 }))

    storage.items.set(key, '{')
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    storage.items.set(key, JSON.stringify({ v: 1, at: 1234, text: '夹带' }))
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })

    storage.items.delete(key)
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })

    storage.items.set(key, expected)
    storage.failRead = true
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    storage.failRead = false

    expect(storage.writes).toBe(writes)
    expect(storage.removes).toBe(removes)
    expect(storage.items.get(otherKey)).toBe(otherValue)
    expect(storage.items.get(corruptKey)).toBe(corruptValue)

    const target = window as unknown as Record<string, unknown>
    const savedLocation = target.location
    target.location = { origin: 'null' }
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    target.location = savedLocation
    const savedStorage = target.localStorage
    delete target.localStorage
    expect(verifyDailyPending(thread, client, 1234)).toMatchObject({ ok: false, error: expect.stringContaining('未发送') })
    target.localStorage = savedStorage
  })
})

describe('Daily pending recovery', () => {
  it('keeps two pending sends in one thread without storing message content', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const posted: Array<{ body: Record<string, unknown>; resolve: (response: Response) => void }> = []
    let rows: MessageDto[] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) return Response.json(rows)
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        return new Promise<Response>(resolve => { posted.push({ body, resolve }) })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '第一问')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '第二问')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posted).toHaveLength(1)
      const pending = listDailyPending(thread)
      expect(pending).toHaveLength(2)
      expect(new Set(pending.map(record => record.client)).size).toBe(2)
      expect(host.querySelectorAll('[data-outbox-state="sending"]')).toHaveLength(2)
      for (const [key, raw] of storage.items) {
        expect(key.startsWith(dailyPendingThreadPrefix(thread)!)).toBe(true)
        const parsed = JSON.parse(raw) as Record<string, unknown>
        expect(Object.keys(parsed).sort()).toEqual(['at', 'v'])
        expect(raw).not.toContain('第一问')
        expect(raw).not.toContain('第二问')
      }
      while (posted.length) {
        const item = posted.shift()!
        rows = [...rows, dailyRow({
          id: 'msg_' + rows.length,
          client_message_id: String(item.body.client_message_id),
          text: String(item.body.text),
        })]
        await act(async () => { item.resolve(Response.json(rows.at(-1))) })
        await flush()
      }
      await flush()
      expect(listDailyPending(thread)).toEqual([])
      expect(host.querySelector('[data-outbox-state]')).toBeNull()
    } finally { await unmount(); meta.mockRestore() }
  })

  it.each(['abandoned', 'rewritten', 'corrupted', 'unreadable'] as const)(
    'blocks a queued POST when another tab leaves the second marker %s and preserves unrelated keys',
    async (tamper) => {
      const meta = cloudMeta()
      vi.stubGlobal('EventSource', FakeEventSource)
      const thread = newId()
      const otherThread = newId()
      sessionStorage.setItem('pivot.daily.current', thread)
      const scope = dailyPendingScope()!
      const otherKey = dailyPendingKey(scope, otherThread, newId())
      const otherValue = JSON.stringify({ v: 1, at: 7 })
      const corruptKey = `${DAILY_PENDING_PREFIX}:${scope}:${thread}:corrupt`
      const corruptValue = JSON.stringify({ v: 1, at: 1, text: '不要删除' })
      storage.items.set(otherKey, otherValue)
      storage.items.set(corruptKey, corruptValue)
      let rows: MessageDto[] = []
      const posted: Array<{ body: Record<string, unknown>; resolve: () => void }> = []
      const fetch = vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/user/daily')) return Response.json([])
        if (url.includes('/user/daily/')) return Response.json(rows)
        if (url.endsWith('/user/cloud/daily/send')) {
          const body = JSON.parse(String(init?.body)) as Record<string, unknown>
          return new Promise<Response>(resolve => {
            posted.push({
              body,
              resolve: () => {
                rows = [...rows, dailyRow({
                  id: 'msg_' + rows.length,
                  client_message_id: String(body.client_message_id),
                  text: String(body.text),
                })]
                resolve(Response.json(rows.at(-1)))
              },
            })
          })
        }
        throw new Error('unexpected ' + url)
      })
      vi.stubGlobal('fetch', fetch)
      const { host, unmount } = await mount(<Daily />)
      try {
        await flush()
        await type(host.querySelector('[data-native-chat-composer-input]')!, '第一问')
        await fire(host.querySelector('[aria-label="发送"]')!, 'click')
        await flush()
        expect(posted).toHaveLength(1)
        const firstClient = String(posted[0]!.body.client_message_id)
        const firstKey = dailyPendingKey(scope, thread, firstClient)

        await type(host.querySelector('[data-native-chat-composer-input]')!, '第二问')
        await fire(host.querySelector('[aria-label="发送"]')!, 'click')
        await flush()
        expect(posted).toHaveLength(1)
        const second = listDailyPending(thread).find(record => record.client !== firstClient)
        expect(second).toBeDefined()
        if (!second) throw new Error('second marker missing')
        const originalSecond = storage.items.get(second.key)!
        expect(originalSecond).toBe(JSON.stringify({ v: 1, at: second.at }))

        let expectedSecond: string | null = originalSecond
        if (tamper === 'abandoned') {
          expect(abandonDailyPending(thread, [second.key])).toEqual([second.key])
          expectedSecond = null
          await emitStorage(second.key, null)
        } else if (tamper === 'rewritten') {
          expectedSecond = JSON.stringify({ v: 1, at: second.at + 500 })
          storage.items.set(second.key, expectedSecond)
          await emitStorage(second.key, expectedSecond)
        } else if (tamper === 'corrupted') {
          expectedSecond = JSON.stringify({ v: 1, at: second.at, text: '篡改' })
          storage.items.set(second.key, expectedSecond)
          await emitStorage(second.key, expectedSecond)
        } else {
          storage.failRead = true
        }
        await flush()

        await act(async () => { posted[0]!.resolve() })
        await flush()
        await flush()

        expect(posted).toHaveLength(1)
        expect(host.textContent).toContain('第一问')
        expect(host.querySelector('[role="alert"]')?.textContent ?? '').toContain('未发送')
        expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('第二问')
        expect(host.querySelector('[data-outbox-state]')).toBeNull()

        if (tamper === 'unreadable') storage.failRead = false
        expect(storage.items.get(second.key) ?? null).toBe(expectedSecond)
        expect(storage.items.get(otherKey)).toBe(otherValue)
        expect(storage.items.get(corruptKey)).toBe(corruptValue)
        const expectedKeys = tamper === 'abandoned'
          ? [otherKey, corruptKey]
          : tamper === 'unreadable'
            ? [otherKey, corruptKey, firstKey, second.key]
            : [otherKey, corruptKey, second.key]
        expect(new Set(storage.items.keys())).toEqual(new Set(expectedKeys))
      } finally {
        storage.failRead = false
        await unmount()
        meta.mockRestore()
      }
    },
  )

  it('reconciles a lost receipt after refresh by GET only and clears only the matched key', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    const otherThread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    let posts = 0
    let rows: MessageDto[] = []
    let failRead = false
    let lostClient = ''
    const bystander = newId()
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) {
        if (failRead) throw new TypeError('read offline')
        return Response.json(rows)
      }
      if (url.endsWith('/user/cloud/daily/send')) {
        posts += 1
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        lostClient = String(body.client_message_id)
        rows = [dailyRow({ client_message_id: lostClient, text: String(body.text) })]
        failRead = true
        throw new TypeError('response lost')
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const first = await mount(<Daily />)
    try {
      await flush()
      await type(first.host.querySelector('[data-native-chat-composer-input]')!, '丢了回执')
      await fire(first.host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posts).toBe(1)
      expect(listDailyPending(thread).map(record => record.client)).toEqual([lostClient])
      const scope = dailyPendingScope()!
      storage.items.set(dailyPendingKey(scope, thread, bystander), JSON.stringify({ v: 1, at: 1 }))
      storage.items.set(dailyPendingKey(scope, otherThread, lostClient), JSON.stringify({ v: 1, at: 2 }))
      storage.items.set(`${DAILY_PENDING_PREFIX}:${scope}:${thread}:corrupt`, '{')
    } finally { await first.unmount() }
    failRead = false
    const second = await mount(<Daily />)
    try {
      await flush()
      expect(posts).toBe(1)
      expect(listDailyPending(thread).map(record => record.client)).toEqual([bystander])
      expect(listDailyPending(otherThread).map(record => record.client)).toEqual([lostClient])
      expect(storage.items.get(`${DAILY_PENDING_PREFIX}:${dailyPendingScope()!}:${thread}:corrupt`)).toBe('{')
      expect(String(second.host.querySelector('[data-pending-recovery]')?.getAttribute('data-pending-recovery'))).toBe('1')
      expect(second.host.querySelector('[data-pending-recovery]')?.textContent).toContain('条发送待核对')
      expect(second.host.textContent).toContain('丢了回执')
    } finally { second.unmount(); meta.mockRestore() }
  })

  it('asks for confirmation before abandoning local markers without a POST', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    const otherThread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const dropA = newId()
    const dropB = newId()
    const cross = newId()
    writeDailyPending(thread, dropA, 10)
    writeDailyPending(thread, dropB, 20)
    writeDailyPending(otherThread, cross, 30)
    const scope = dailyPendingScope()!
    const corruptKey = `${DAILY_PENDING_PREFIX}:${scope}:${thread}:corrupt`
    const corruptValue = JSON.stringify({ v: 1, at: 1, text: '不要删除' })
    storage.items.set(corruptKey, corruptValue)
    let reads = 0
    let posts = 0
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) { reads += 1; return Response.json([]) }
      if (url.endsWith('/user/cloud/daily/send')) { posts += 1; return Response.json({}) }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      expect(String(host.querySelector('[data-pending-recovery]')?.getAttribute('data-pending-recovery'))).toBe('2')
      expect(host.textContent).toContain('不代表服务端未受理')
      expect(host.textContent).toContain('不会自动重发')
      const button = (label: string) => [...host.querySelectorAll('button')].find(node => node.textContent === label)
      await fire(button('放弃本地跟踪')!, 'click')
      await flush()
      expect(host.querySelector('[data-abandon-confirm]')).toBeTruthy()
      expect(host.textContent).toContain('其他线程、其他条目和损坏标记不受影响')
      expect(listDailyPending(thread)).toHaveLength(2)
      expect(posts).toBe(0)
      await fire(button('取消')!, 'click')
      await flush()
      expect(host.querySelector('[data-abandon-confirm]')).toBeNull()
      expect(listDailyPending(thread)).toHaveLength(2)
      expect(listDailyPending(otherThread)).toHaveLength(1)
      expect(storage.items.get(corruptKey)).toBe(corruptValue)
      expect(posts).toBe(0)
      await fire(button('放弃本地跟踪')!, 'click')
      await flush()
      const lateClient = newId()
      const lateKey = dailyPendingKey(scope, thread, lateClient)
      const lateMarker = JSON.stringify({ v: 1, at: 40 })
      storage.items.set(lateKey, lateMarker)
      await emitStorage(lateKey, lateMarker)
      await flush()
      expect(host.textContent).toContain('确认放弃当前线程的 2 条本地待核对标记')
      const readsBefore = reads
      await fire(button('确认放弃本地跟踪')!, 'click')
      await flush()
      expect(listDailyPending(thread).map(record => record.client)).toEqual([lateClient])
      expect(listDailyPending(otherThread).map(record => record.client)).toEqual([cross])
      expect(new Set(storage.items.keys())).toEqual(new Set([
        lateKey,
        dailyPendingKey(scope, otherThread, cross),
        corruptKey,
      ]))
      expect(storage.items.get(corruptKey)).toBe(corruptValue)
      expect(String(host.querySelector('[data-pending-recovery]')?.getAttribute('data-pending-recovery'))).toBe('1')
      expect(host.querySelector('[data-abandon-warning]')).toBeTruthy()
      expect(reads).toBe(readsBefore)
      expect(posts).toBe(0)
    } finally { await unmount(); meta.mockRestore() }
  })

  it('retires the pending marker when the user echo arrives before the POST response', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    let rows: MessageDto[] = []
    let posts = 0
    let release: (() => void) | null = null
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) return Response.json(rows)
      if (url.endsWith('/user/cloud/daily/send')) {
        posts += 1
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        const client = String(body.client_message_id)
        rows = [dailyRow({ client_message_id: client, text: String(body.text) })]
        return new Promise<Response>(resolve => { release = () => resolve(Response.json(rows[0])) })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '回显先到')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posts).toBe(1)
      expect(listDailyPending(thread)).toHaveLength(1)
      expect(host.querySelector('[data-outbox-state="sending"]')).toBeTruthy()
      await act(async () => { FakeEventSource.last?.onopen?.() })
      await flush()
      expect(listDailyPending(thread)).toEqual([])
      expect(host.querySelector('[data-outbox-state]')).toBeNull()
      expect(host.textContent).toContain('回显先到')
      await act(async () => { release?.() })
      await flush()
      expect(posts).toBe(1)
      expect(listDailyPending(thread)).toEqual([])
    } finally { await unmount(); meta.mockRestore() }
  })

  it('keeps the recovery placeholder while GET is empty and re-checks with POST=0', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const client = newId()
    writeDailyPending(thread, client)
    let rows: MessageDto[] = []
    let reads = 0
    let posts = 0
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) { reads += 1; return Response.json(rows) }
      if (url.endsWith('/user/cloud/daily/send')) { posts += 1; return Response.json({}) }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      expect(reads).toBeGreaterThanOrEqual(1)
      expect(listDailyPending(thread)).toHaveLength(1)
      expect(host.textContent).toContain('有 1 条发送待核对')
      expect(host.textContent).not.toContain('想聊点什么？')
      rows = [dailyRow({ client_message_id: client, text: '恢复成功' })]
      const button = host.querySelectorAll('button').find(node => node.textContent === '重新核对')!
      await fire(button, 'click')
      await flush()
      expect(reads).toBeGreaterThanOrEqual(2)
      expect(listDailyPending(thread)).toEqual([])
      expect(host.textContent).not.toContain('条发送待核对')
      expect(host.textContent).toContain('恢复成功')
      expect(posts).toBe(0)
    } finally { await unmount(); meta.mockRestore() }
  })

  it('reconciles on reconnect and on storage events with GET only', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const clientB = newId()
    const clientC = newId()
    writeDailyPending(thread, clientB)
    let rows: MessageDto[] = []
    let reads = 0
    let failNext = true
    let posts = 0
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) {
        if (failNext) { failNext = false; throw new TypeError('read offline') }
        reads += 1
        return Response.json(rows)
      }
      if (url.endsWith('/user/cloud/daily/send')) { posts += 1; return Response.json({}) }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      expect(host.textContent).toContain('对话连接已断开')
      expect(host.textContent).toContain('有 1 条发送待核对')
      rows = [dailyRow({ client_message_id: clientB, text: '重连核对' })]
      const reconnect = host.querySelectorAll('button').find(node => node.textContent === '重新连接')!
      await fire(reconnect, 'click')
      await flush()
      expect(reads).toBe(1)
      expect(listDailyPending(thread)).toEqual([])
      expect(host.textContent).toContain('重连核对')
      rows = [...rows, dailyRow({ id: 'msg_2', client_message_id: clientC, text: '存储事件核对' })]
      const key = dailyPendingThreadPrefix(thread)! + clientC
      const marker = JSON.stringify({ v: 1, at: 20 })
      storage.items.set(key, marker)
      await emitStorage(key, marker)
      await flush()
      expect(reads).toBe(2)
      expect(storage.items.has(key)).toBe(false)
      expect(host.textContent).toContain('存储事件核对')
      expect(posts).toBe(0)
    } finally { await unmount(); meta.mockRestore() }
  })

  it('keeps another thread pending banner intact when a switched-away send fails', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const threadA = newId()
    const threadB = newId()
    const pendingB = newId()
    sessionStorage.setItem('pivot.daily.current', threadA)
    writeDailyPending(threadB, pendingB)
    const threads = [
      { id: threadA, title: '线程甲', updated_at: '2026-12-18T00:00:00Z' },
      { id: threadB, title: '线程乙', updated_at: '2026-12-18T00:00:01Z' },
    ]
    let resolvePost: ((response: Response) => void) | null = null
    let posts = 0
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith('/user/daily')) return Response.json(threads)
      if (url.includes('/user/daily/')) return Response.json([])
      if (url.endsWith('/user/cloud/daily/send')) {
        posts += 1
        return new Promise<Response>(resolve => { resolvePost = resolve })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '甲提问')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posts).toBe(1)
      const threadButton = [...host.querySelectorAll('button')].find(node => node.getAttribute('title') === '线程乙')!
      await fire(threadButton, 'click')
      await flush()
      expect(host.textContent).toContain('有 1 条发送待核对')
      await act(async () => { resolvePost?.(Response.json({ detail: '稍后重试' }, { status: 503 })) })
      await flush()
      expect(host.textContent).toContain('有 1 条发送待核对')
      expect(listDailyPending(threadB).map(record => record.client)).toEqual([pendingB])
      expect(listDailyPending(threadA)).toHaveLength(1)
    } finally { await unmount(); meta.mockRestore() }
  })

  it('reconciles a 409 conflict by GET and never auto-resends with a new id', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    let rows: MessageDto[] = []
    const sends: string[] = []
    let conflictSeen = false
    let readsAfterConflict = 0
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) {
        if (conflictSeen) readsAfterConflict += 1
        return Response.json(rows)
      }
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        sends.push(String(body.client_message_id))
        conflictSeen = true
        rows = [dailyRow({ client_message_id: String(body.client_message_id), text: '原已受理内容' })]
        return Response.json({ detail: '同一 client_message_id 已用于不同内容；请保留原提交重试或新建消息。' }, { status: 409 })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '冲突内容')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toHaveLength(1)
      expect(readsAfterConflict).toBeGreaterThanOrEqual(1)
      expect(listDailyPending(thread)).toEqual([])
      expect(host.querySelector('[role="alert"]')?.textContent ?? '').toContain('409')
      expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('冲突内容')
      expect(host.textContent).toContain('原已受理内容')
      expect(sends).toHaveLength(1)
    } finally { await unmount(); meta.mockRestore() }
  })

  it('clears a 409 marker when GET proves no receipt and still never auto-resends', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    let reads = 0
    const sends: string[] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) { reads += 1; return Response.json([]) }
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        sends.push(String(body.client_message_id))
        return Response.json({ detail: '同一 client_message_id 已用于不同内容；请保留原提交重试或新建消息。' }, { status: 409 })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '冲突内容')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toHaveLength(1)
      expect(reads).toBeGreaterThanOrEqual(2)
      expect(listDailyPending(thread)).toEqual([])
      expect(host.querySelector('[role="alert"]')?.textContent ?? '').toContain('已用于不同内容')
      expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('冲突内容')
    } finally { await unmount(); meta.mockRestore() }
  })

  it('keeps retries per thread and signature and reuses only the original client id', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const threadA = newId()
    const threadB = newId()
    const sends: Array<{ thread: string; client: string; text: string }> = []
    const rowsByThread = new Map<string, MessageDto[]>()
    let failSend = true
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      const conversation = url.match(/\/user\/daily\/([^/?]+)$/)
      if (conversation) return Response.json(rowsByThread.get(conversation[1]!) ?? [])
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        const entry = { thread: String(body.thread), client: String(body.client_message_id), text: String(body.text) }
        sends.push(entry)
        if (failSend) throw new TypeError('network down')
        const rows = rowsByThread.get(entry.thread) ?? []
        const row = dailyRow({ id: 'msg_' + sends.length, client_message_id: entry.client, text: entry.text })
        rowsByThread.set(entry.thread, [...rows, row])
        return Response.json(row)
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    sessionStorage.setItem('pivot.daily.current', threadA)
    const viewA = await mount(<Daily />)
    let firstClient = ''
    let secondClient = ''
    try {
      await flush()
      await type(viewA.host.querySelector('[data-native-chat-composer-input]')!, '甲问题')
      await fire(viewA.host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      await type(viewA.host.querySelector('[data-native-chat-composer-input]')!, '乙问题')
      await fire(viewA.host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends.map(entry => entry.text)).toEqual(['甲问题', '乙问题'])
      expect(listDailyPending(threadA)).toHaveLength(2)
      firstClient = sends[0]!.client
      secondClient = sends[1]!.client
      expect(firstClient).not.toBe(secondClient)
      failSend = false
      await type(viewA.host.querySelector('[data-native-chat-composer-input]')!, '甲问题')
      await fire(viewA.host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends.at(-1)).toMatchObject({ thread: threadA, text: '甲问题', client: firstClient })
      expect(listDailyPending(threadA).map(record => record.client)).toEqual([secondClient])
    } finally { await viewA.unmount() }
    sessionStorage.setItem('pivot.daily.current', threadB)
    const viewB = await mount(<Daily />)
    try {
      await flush()
      await type(viewB.host.querySelector('[data-native-chat-composer-input]')!, '甲问题')
      await fire(viewB.host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      const sentB = sends.at(-1)!
      expect(sentB.thread).toBe(threadB)
      expect(sentB.text).toBe('甲问题')
      expect(sentB.client).not.toBe(firstClient)
      expect(listDailyPending(threadA).map(record => record.client)).toEqual([secondClient])
      expect(listDailyPending(threadB)).toEqual([])
    } finally { await viewB.unmount(); meta.mockRestore() }
  })

  it('clears a definite 4xx marker and reuses the client id on a manual retry', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const sends: string[] = []
    let rows: MessageDto[] = []
    let reject = true
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) return Response.json(rows)
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        sends.push(String(body.client_message_id))
        if (reject) return Response.json({ detail: '字段无效' }, { status: 422 })
        rows = [dailyRow({ client_message_id: String(body.client_message_id), text: String(body.text) })]
        return Response.json(rows[0])
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '无效输入')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toHaveLength(1)
      expect(listDailyPending(thread)).toEqual([])
      expect(host.querySelector('[role="alert"]')?.textContent ?? '').toContain('字段无效')
      expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('无效输入')
      reject = false
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toEqual([sends[0], sends[0]])
      expect(listDailyPending(thread)).toEqual([])
    } finally { await unmount(); meta.mockRestore() }
  })

  it('keeps markers for 5xx and 408 uncertain failures', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const clients: string[] = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) return Response.json([])
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        clients.push(String(body.client_message_id))
        const status = clients.length === 1 ? 503 : 408
        return Response.json({ detail: '稍后重试' }, { status })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      await type(host.querySelector('[data-native-chat-composer-input]')!, '五零三')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(listDailyPending(thread)).toHaveLength(1)
      await type(host.querySelector('[data-native-chat-composer-input]')!, '四零八')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(clients).toHaveLength(2)
      expect(clients[0]).not.toBe(clients[1])
      expect(new Set(listDailyPending(thread).map(record => record.client))).toEqual(new Set(clients))
    } finally { await unmount(); meta.mockRestore() }
  })

  it('blocks an unmarked POST when storage fails and leaves corrupt keys isolated', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const scope = dailyPendingScope()!
    const corruptKey = `${DAILY_PENDING_PREFIX}:${scope}:${thread}:corrupt`
    storage.items.set(corruptKey, '{"v":1}')
    let rows: MessageDto[] = []
    let posts = 0
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) return Response.json(rows)
      if (url.endsWith('/user/cloud/daily/send')) {
        posts += 1
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        rows = [dailyRow({ client_message_id: String(body.client_message_id), text: String(body.text) })]
        return Response.json(rows[0])
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      storage.failWrite = true
      await type(host.querySelector('[data-native-chat-composer-input]')!, '不能落盘')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posts).toBe(0)
      expect(listDailyPending(thread)).toEqual([])
      expect(host.querySelector('[role="alert"]')?.textContent ?? '').toContain('本地存储')
      expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('不能落盘')
      expect(host.querySelector('[data-outbox-state]')).toBeNull()
      storage.failWrite = false
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posts).toBe(1)
      expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('')
      expect(listDailyPending(thread)).toEqual([])
      expect(storage.items.get(corruptKey)).toBe('{"v":1}')
    } finally { await unmount(); meta.mockRestore() }
  })

  it('sends a cloud Daily PNG with empty text and stores neither handle nor title', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const thread = newId()
    sessionStorage.setItem('pivot.daily.current', thread)
    const handle = 'att_' + 'd'.repeat(32)
    let rows: MessageDto[] = []
    const posted: Array<{ body: Record<string, unknown>; resolve: () => void }> = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) return Response.json(rows)
      if (url.endsWith('/user/cloud/daily/attachments')) {
        return Response.json({ handle, title: 'secret-shot.png', media_type: 'image/png', size: 4 })
      }
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        return new Promise<Response>(resolve => {
          posted.push({
            body,
            resolve: () => {
              rows = [dailyRow({ client_message_id: String(body.client_message_id), text: String(body.text) })]
              resolve(Response.json(rows[0]))
            },
          })
        })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      const input = host.querySelector('input[type="file"]')!
      const png = Object.assign(new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' }), { name: 'secret-shot.png' })
      Object.defineProperty(input, 'files', { value: [png], configurable: true })
      await fire(input, 'change')
      await flush()
      expect(host.textContent).toContain('secret-shot.png')
      expect(host.querySelector('[aria-label="发送"]')!.disabled).toBe(false)
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(posted).toHaveLength(1)
      expect(posted[0]!.body).toMatchObject({ text: '', attachments: [{ handle }], thread })
      expect(listDailyPending(thread)).toHaveLength(1)
      const serialized = JSON.stringify([...storage.items.entries()])
      expect(serialized).not.toContain(handle)
      expect(serialized).not.toContain('secret-shot.png')
      await act(async () => { posted[0]!.resolve() })
      await flush()
      expect(listDailyPending(thread)).toEqual([])
    } finally { await unmount(); meta.mockRestore() }
  })
})
