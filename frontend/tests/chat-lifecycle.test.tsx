import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { document, fire, mount, type } from './interactionHarness'
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto } from '../src/contracts/api'
import { KernelTransport } from '../src/lib/transport'
import type { OrcaChatMessage } from '../src/features/mission/orcaChatMessages'
import { activityRows, inChat, mergeChatMessages } from '../src/features/mission/chatLifecycle'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import { useChatOutbox } from '../src/features/mission/useChatOutbox'
import type { Thread } from '../src/contracts/daily'

const { default: Daily } = await import('../src/plugins/daily/Daily')

const user: MessageDto = {
  id: 'row', role: 'user', text: '核查', status: 'pending', turn_id: 'turn', client_message_id: 'client',
  channel: 'web', session_id: 'primary', created_at: '2026-12-13T08:00:00Z', blocks: [],
}
const event = (id: string, kind: string, summary: string): OrcaChatMessage => ({
  id, role: 'assistant', text: summary, timestamp: 1, tools: [], turnId: null,
  event: { id, kind, summary, actor: 'router', occurred_at: user.created_at },
})

describe('chat lifecycle', () => {
  it('advances pending echoes through a durable GET without downgrading a terminal row', () => {
    const active = { ...user, status: 'processing' as const }
    const done = { ...user, status: 'done' as const }
    expect(mergeChatMessages([user], [active])).toEqual([active])
    expect(mergeChatMessages([active], [done])).toEqual([done])
    expect(mergeChatMessages([done], [user])).toEqual([done])
    expect(mergeChatMessages([user], [user, user])).toEqual([user])
  })

  it('uses turn events even when the user row came from history only, never crosses scopes', () => {
    const task = { ...user, blocks: [{ kind: 'task_ref', task_id: 't' }] }
    expect(inChat(task, 't')).toBe(true)
    expect(inChat(task, null)).toBe(false)
    expect(inChat({ ...task, role: 'assistant' }, 't')).toBe(false)
    const start = { activeTurnId: 'turn', activeTurnStatus: 'processing' as const, lastTurnStatus: null }
    expect(mergeChatMessages([], [task], start)[0]?.status).toBe('processing')
    const stop = { ...start, lastTurnStatus: { turnId: 'turn', status: 'aborted' as const } }
    expect(mergeChatMessages([], [task], stop)[0]?.status).toBe('aborted')
    expect(mergeChatMessages([], [{ ...task, turn_id: 'other' }], stop)[0]?.status).toBe('pending')
  })

  it('folds routine events and exact copies only, never genuine failures, blockers or unique results', () => {
    const rows: OrcaChatMessage[] = [
      event('new', 'task_created', '收集信息'), event('lease', 'job_leased', '已领取'),
      event('done', 'completed', '样本已核实'), event('more', 'completed', '样本已核实。附注'),
      event('block', 'blocked', '等待你确认'), event('fail', 'terminal_failure', '未完成'),
      event('error', 'unknown_error', '未执行'),
      { id: 'reply', text: '样本已核实', role: 'assistant', tools: [], timestamp: 2, turnId: 'turn' },
    ]
    expect([...activityRows(rows)]).toEqual(['new', 'lease', 'done'])
    expect([...activityRows(rows.slice(0, -1))]).toEqual(['new', 'lease'])
  })

  it('a same-tick double retry reuses the text, model, files and id exactly once', async () => {
    const transport = { fetchMessages: vi.fn(async () => []) } as unknown as KernelTransport
    const send = vi.fn(async (request: MessageSubmissionDto): Promise<MessageReceiptDto> => ({
      message_id: 'row', client_message_id: request.client_message_id, session_id: 'primary',
      turn_id: 'turn', duplicate: false, status: 'pending',
    })).mockRejectedValueOnce(new Error('验证失败'))
    function Test() {
      const outbox = useChatOutbox([], transport, send, vi.fn(), true, null)
      return <><button onClick={() => void outbox.submit(null, '核查', ['file'], 'model')}>提交</button>{outbox.render(null)}</>
    }
    const { host, unmount } = await mount(<Test />)
    try {
      await act(async () => { host.querySelector('button')!.dispatch('click') })
      const retry = host.querySelectorAll('button').find(n => n.textContent === '重试')!
      await act(async () => { retry.dispatch('click'); retry.dispatch('click') })
      expect(send).toHaveBeenCalledTimes(2)
      expect(send.mock.calls[0]).toEqual(send.mock.calls[1])
      expect(send.mock.calls[0]![0]).toMatchObject({ worker_model: 'model', attachments: [{ handle: 'file' }] })
      expect(host.querySelector('[data-outbox-state="accepted"]')).toBeTruthy()
    } finally { unmount() }
  })

  it('double stop is guarded and a successful retry retires the error without erasing new edits', async () => {
    // The test DOM has no layout. Skip the intrinsic toolbar measurement.
    const create = document.createElement.bind(document)
    const elements = vi.spyOn(document, 'createElement').mockImplementation(tag =>
      Object.assign(create(tag), { clientWidth: 0, closest: () => null }))
    const drafts = createChatDrafts()
    drafts.update('global', { text: '下一条' })
    const composer = { drafts, connected: true, transport: {} as KernelTransport, scope: 'global', turnId: 'turn' }
    const stop = vi.fn(async () => {}).mockRejectedValueOnce(new Error('失败'))
    const { host, unmount } = await mount(<OrcaComposer composer={composer} onSend={vi.fn()} working onStop={stop} />)
    try {
      const button = host.querySelector('[aria-label="停止当前回合"]')!
      await act(async () => { button.dispatch('click'); button.dispatch('click') })
      expect(stop).toHaveBeenCalledTimes(1)
      expect(host.textContent).toContain('停止失败')
      await act(async () => { button.dispatch('click') })
      expect(host.textContent).not.toContain('停止失败')
      expect(drafts.read('global').text).toBe('下一条')
    } finally { unmount(); elements.mockRestore() }
  })
})

describe('card history and outbox readback', () => {
  it('encodes the card filter and keeps the default session request unscoped', async () => {
    const transport = new KernelTransport('/api/v1')
    const fetch = vi.fn(async (_url: string, _init?: RequestInit) => new Response('[]'))
    vi.stubGlobal('fetch', fetch)
    try {
      await transport.fetchMessages(undefined, 'a&b')
      await transport.fetchMessages()
      expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/api/v1/user/messages?task_id=a%26b', '/api/v1/user/messages'])
      expect(fetch.mock.calls[0]?.[1]?.cache).toBe('no-store')
    } finally { vi.unstubAllGlobals() }
  })

  it('reads the active card and an outstanding global receipt without resending or applying late rows', async () => {
    const send = vi.fn(async (request: MessageSubmissionDto): Promise<MessageReceiptDto> => ({
      message_id: 'g', client_message_id: request.client_message_id, session_id: 'primary',
      turn_id: 'global', duplicate: false, status: 'pending',
    }))
    const read = vi.fn(async (_signal?: AbortSignal, _task?: string): Promise<MessageDto[]> => [])
    const transport = { fetchMessages: read } as unknown as KernelTransport
    const receive = vi.fn()
    const messages = [{ ...user, task_id: 'A' }]
    let box: ReturnType<typeof useChatOutbox>
    function Test({ task }: { task: string }) {
      box = useChatOutbox(messages, transport, send, receive, true, task)
      return null
    }
    const timers: Array<() => Promise<void>> = []
    const timer = vi.spyOn(window, 'setTimeout').mockImplementation(((fn: () => Promise<void>) => {
      timers.push(fn)
      return timers.length
    }) as typeof window.setTimeout)
    const { rerender, unmount } = await mount(<Test task="A" />, { settle: false })
    try {
      await act(async () => { await box.submit(null, '独立问题', []) })
      await act(async () => { await timers.at(-1)!() })
      expect(read.mock.calls.map(args => args[1])).toEqual(['A', undefined])
      let resolve!: (rows: MessageDto[]) => void
      read.mockImplementationOnce(() => new Promise(r => { resolve = r }))
      const delayed = timers.at(-1)!()
      expect(read).toHaveBeenCalledTimes(3)
      await rerender(<Test task="B" />)
      expect(read.mock.calls[2]![0]?.aborted).toBe(true)
      await act(async () => { resolve(messages); await delayed })
      expect(receive).toHaveBeenCalledTimes(2)
      expect(send).toHaveBeenCalledOnce()
    } finally { timer.mockRestore(); await unmount() }
  })
})

class FakeEventSource {
  static last: FakeEventSource | null = null
  readonly url: string
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  private listeners = new Map<string, Array<(event: { data: string }) => void>>()
  constructor(url: string) {
    this.url = url
    FakeEventSource.last = this
  }
  addEventListener(name: string, handler: (event: { data: string }) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), handler])
  }
  emit(name: string, data: unknown) {
    for (const handler of this.listeners.get(name) ?? []) handler({ data: JSON.stringify(data) })
  }
  close() { this.closed = true }
}

const CLOUD_META = 'meta[name="pivot-cloud"][content="1"]'
const cloudMeta = () => vi.spyOn(document, 'querySelector').mockImplementation((selector: string) =>
  selector === CLOUD_META ? document.createElement('meta') : null)
const flush = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
const threadId = '11111111-1111-4111-8111-111111111111'
const clientId = '22222222-2222-4222-8222-222222222222'

function dailyRow(overrides: Partial<MessageDto> = {}): MessageDto {
  return {
    id: 'msg_1', role: 'user', text: '云端问题', status: 'processing', turn_id: 'trn_1',
    client_message_id: clientId, channel: 'web', session_id: 'daily:owner:' + threadId,
    created_at: '2026-12-18T00:00:00Z', blocks: [], ...overrides,
  }
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  delete (window as unknown as { setInterval?: unknown }).setInterval
  delete (window as unknown as { clearInterval?: unknown }).clearInterval
  delete (window as unknown as { localStorage?: unknown }).localStorage
  delete (window as unknown as { location?: unknown }).location
  FakeEventSource.last = null
})

describe('cloud Daily', () => {
  beforeEach(() => {
    const create = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation(tag =>
      Object.assign(create(tag), { clientWidth: 0, closest: () => null }))
    Object.assign(window, { setInterval, clearInterval })
    const items = new Map<string, string>()
    Object.assign(window, {
      localStorage: {
        get length() { return items.size },
        key: (index: number) => [...items.keys()][index] ?? null,
        getItem: (key: string) => items.get(key) ?? null,
        setItem: (key: string, value: string) => { items.set(key, value) },
        removeItem: (key: string) => { items.delete(key) },
      },
      location: { origin: 'https://console.test' },
    })
  })

  it('uses the fixed cloud POSTs for send, stop and thread-scoped attachment upload', async () => {
    const meta = cloudMeta()
    const fetch = vi.fn(async (url: string, _init?: RequestInit) => {
      if (url.endsWith('/attachments')) {
        return Response.json({ handle: 'att_' + 'a'.repeat(32), title: 'shot.png', media_type: 'image/png', size: 4 })
      }
      if (url.endsWith('/stop')) {
        return Response.json({ aborted: true, status: 'aborted', turn_id: 'trn_1', session_id: 'sid' })
      }
      return Response.json({ id: 'msg_1', session_id: 'sid', client_message_id: clientId, turn_id: 'trn_1', status: 'pending' })
    })
    vi.stubGlobal('fetch', fetch)
    try {
      const transport = new KernelTransport()
      const handle = 'att_' + 'a'.repeat(32)
      await transport.ask(threadId, { client_message_id: clientId, text: '云端问题', attachments: [{ handle }] })
      await transport.stopDaily(threadId, 'trn_1')
      const file = new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' })
      await transport.uploadAttachment(file, '截图.png', undefined, threadId)

      expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
        '/pivot2/api/v1/user/cloud/daily/send',
        '/pivot2/api/v1/user/cloud/daily/stop',
        '/pivot2/api/v1/user/cloud/daily/attachments',
      ])
      const [sendInit, stopInit, uploadInit] = fetch.mock.calls.map(([, init]) => init ?? ({} as RequestInit))
      expect(sendInit).toMatchObject({ method: 'POST', mode: 'same-origin', redirect: 'error' })
      expect(JSON.parse(String(sendInit?.body))).toEqual({
        client_message_id: clientId, text: '云端问题', attachments: [{ handle }], thread: threadId,
      })
      expect(JSON.parse(String(stopInit?.body))).toEqual({ thread: threadId, turn_id: 'trn_1' })
      expect(uploadInit?.body).toBe(file)
      for (const init of [sendInit, stopInit]) {
        const headers = new Headers(init?.headers)
        expect(headers.get('X-Pivot-Intent')).toBe('cloud')
        expect(headers.get('Content-Type')).toBe('application/json')
      }
      const uploadHeaders = new Headers(uploadInit?.headers)
      expect(uploadHeaders.get('Content-Type')).toBe('application/octet-stream')
      expect(uploadHeaders.get('X-Pivot-Intent')).toBe('cloud')
      expect(uploadHeaders.get('X-Daily-Thread')).toBe(threadId)
      expect(uploadHeaders.get('X-Attachment-Name')).toBe(encodeURIComponent('截图.png'))
    } finally {
      meta.mockRestore()
    }
  })

  it('keeps the local Daily transport routes unchanged', async () => {
    const fetch = vi.fn(async (_url: string, _init?: RequestInit) => Response.json({}))
    vi.stubGlobal('fetch', fetch)
    const transport = new KernelTransport('/api/v1')
    const handle = 'att_' + 'a'.repeat(32)
    await transport.ask(threadId, { client_message_id: clientId, text: '本地问题', attachments: [{ handle }] })
    await transport.stopDaily(threadId, 'trn_1')
    await transport.uploadAttachment(new Blob(['x']), 'a.png', undefined, threadId)
    expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
      '/api/v1/user/daily/' + threadId,
      '/api/v1/user/daily/' + threadId + '/stop?turn_id=trn_1',
      '/api/v1/user/daily/' + threadId + '/attachments',
    ])
  })

  it('uploads an attachment through the cloud Daily composer with the thread header', async () => {
    const meta = cloudMeta()
    const fetch = vi.fn(async (_url: string, _init?: RequestInit) => Response.json({
      handle: 'att_' + 'a'.repeat(32), title: 'shot.png', media_type: 'image/png', size: 4,
    }))
    vi.stubGlobal('fetch', fetch)
    const drafts = createChatDrafts()
    const transport = new KernelTransport()
    const { host, unmount } = await mount(<OrcaComposer
      composer={{ drafts, connected: true, transport, scope: threadId, daily: threadId }}
      working={false} onSend={vi.fn()} />)
    try {
      const input = host.querySelector('input[type="file"]')!
      const file = Object.assign(new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' }), { name: 'shot.png' })
      Object.defineProperty(input, 'files', { value: [file], configurable: true })
      await fire(input, 'change')
      await flush()
      expect(fetch).toHaveBeenCalledOnce()
      const [url, init = {}] = fetch.mock.calls[0]!
      expect(url).toBe('/pivot2/api/v1/user/cloud/daily/attachments')
      const headers = new Headers(init.headers)
      expect(headers.get('X-Pivot-Intent')).toBe('cloud')
      expect(headers.get('X-Daily-Thread')).toBe(threadId)
      expect(headers.get('X-Attachment-Name')).toBe('shot.png')
      expect(init.body).toBe(file)
      expect(host.textContent).toContain('shot.png')
    } finally {
      unmount()
      meta.mockRestore()
    }
  })

  it('keeps new-thread controls and the composer available in cloud on desktop and mobile', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetch = vi.fn(async () => Response.json([]))
    vi.stubGlobal('fetch', fetch)
    const desktop = await mount(<Daily />)
    try {
      await flush()
      expect(desktop.host.textContent).toContain('新建对话')
      expect(desktop.host.textContent).toContain('想聊点什么？')
      expect(desktop.host.textContent).toContain('开始提问后，对话会保存在这里。')
      expect(desktop.host.textContent).not.toContain('云端仅展示历史对话')
      expect(desktop.host.querySelector('[data-native-chat-composer-input]')).toBeTruthy()
      expect(desktop.host.querySelector('[aria-label="发送"]')).toBeTruthy()
      expect(desktop.host.querySelector('.daily-history')).toBeTruthy()
    } finally {
      desktop.unmount()
    }
    const media = vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
      matches: query === '(max-width: 767px)', media: query,
      addEventListener() { /* noop */ }, removeEventListener() { /* noop */ },
    }) as unknown as MediaQueryList)
    const mobile = await mount(<Daily />)
    try {
      await flush()
      expect(mobile.host.querySelector('[aria-label="新建对话"]')).toBeTruthy()
      expect(mobile.host.querySelector('dialog[aria-label="历史对话"]')).toBeTruthy()
      expect(mobile.host.querySelector('[data-native-chat-composer-input]')).toBeTruthy()
      expect(mobile.host.querySelector('[aria-label="发送"]')).toBeTruthy()
    } finally {
      mobile.unmount()
      media.mockRestore()
      meta.mockRestore()
    }
  })

  it('sends, stops and restores cloud history through the fixed POSTs', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    let rows: MessageDto[] = []
    let thread = ''
    const threads: Thread[] = []
    const posts: Array<{ url: string; body: Record<string, unknown>; init: RequestInit }> = []
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json(thread ? threads : [])
      const conversation = url.match(/\/user\/daily\/([^/?]+)$/)
      if (conversation) {
        thread = conversation[1]!
        return Response.json(rows)
      }
      if (url.endsWith('/user/cloud/daily/send')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        posts.push({ url, body, init: init ?? {} })
        rows = [dailyRow({ client_message_id: String(body.client_message_id), text: String(body.text), status: 'pending', session_id: 'daily:owner:' + body.thread })]
        threads.splice(0, threads.length, { id: String(body.thread), title: '云端首问', updated_at: '2026-12-18T00:00:00Z' })
        return Response.json(rows[0])
      }
      if (url.endsWith('/user/cloud/daily/stop')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        posts.push({ url, body, init: init ?? {} })
        rows = rows.map(row => row.role === 'user' ? { ...row, status: 'aborted' } : row)
        return Response.json({ aborted: true, status: 'aborted', turn_id: body.turn_id, session_id: 'daily:owner:' + body.thread })
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      expect(thread).toMatch(/^[0-9a-f-]{36}$/)
      expect(FakeEventSource.last?.url).toBe('/pivot2/api/v1/user/daily/' + thread + '/stream')
      const area = host.querySelector('[data-native-chat-composer-input]')!
      await type(area, '云端问题')
      const send = host.querySelector('[aria-label="发送"]')!
      await act(async () => { send.dispatch('click'); send.dispatch('click') })
      await flush()
      expect(posts.filter(post => post.url.endsWith('/send'))).toHaveLength(1)
      const sent = posts.find(post => post.url.endsWith('/send'))!
      expect(sent.url).toBe('/pivot2/api/v1/user/cloud/daily/send')
      expect(sent.init).toMatchObject({ method: 'POST', mode: 'same-origin', redirect: 'error' })
      expect(new Headers(sent.init.headers).get('X-Pivot-Intent')).toBe('cloud')
      expect(sent.body).toEqual({
        client_message_id: sent.body.client_message_id, text: '云端问题', attachments: [], thread,
      })
      expect(sent.body.client_message_id).toMatch(/^[0-9a-f-]{36}$/)
      expect(host.textContent).toContain('云端问题')
      expect(host.textContent).toContain('云端首问')
      const stop = host.querySelector('[aria-label="停止当前回合"]')!
      await fire(stop, 'click')
      await flush()
      const stopped = posts.find(post => post.url.endsWith('/stop'))!
      expect(stopped.url).toBe('/pivot2/api/v1/user/cloud/daily/stop')
      expect(stopped.body).toEqual({ thread, turn_id: 'trn_1' })
      expect(new Headers(stopped.init.headers).get('X-Pivot-Intent')).toBe('cloud')
      expect(host.querySelector('[aria-label="停止当前回合"]')).toBeNull()
    } finally {
      unmount()
      meta.mockRestore()
    }
  })

  it('reconciles an uncertain send with GET, preserves the client id and never resends a lost receipt', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    let rows: MessageDto[] = []
    let sends = 0
    const clients: string[] = []
    let loseNext = true
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      const conversation = url.match(/\/user\/daily\/([^/?]+)$/)
      if (conversation) {
        return Response.json(rows)
      }
      if (url.endsWith('/user/cloud/daily/send')) {
        sends += 1
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        clients.push(String(body.client_message_id))
        if (loseNext) {
          loseNext = false
          rows = [dailyRow({ client_message_id: String(body.client_message_id), text: String(body.text), status: 'pending' })]
          throw new TypeError('response lost')
        }
        if (sends === 2) throw new TypeError('still unavailable')
        rows = [...rows, dailyRow({
          id: 'msg_2', client_message_id: String(body.client_message_id), text: String(body.text),
          turn_id: 'trn_2', status: 'pending',
        })]
        return Response.json(rows.at(-1))
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      const area = host.querySelector('[data-native-chat-composer-input]')!
      await type(area, '云端问题')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toBe(1)
      expect(host.textContent).toContain('云端问题')
      expect(host.querySelector('[role="alert"]')).toBeNull()
      expect(host.querySelector('[aria-label="停止当前回合"]')).toBeTruthy()
      expect(host.querySelector('[data-outbox-state]')).toBeNull()

      await type(host.querySelector('[data-native-chat-composer-input]')!, '第二问')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toBe(2)
      expect(host.querySelector('[role="alert"]')?.textContent).toContain('still unavailable')
      expect(host.querySelector('[data-native-chat-composer-input]')!.value).toBe('第二问')
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      await flush()
      expect(sends).toBe(3)
      expect(clients[1]).toBe(clients[2])
      expect(host.textContent).toContain('第二问')
    } finally {
      unmount()
      meta.mockRestore()
    }
  })

  it('previews only the active turn and lets a late SSE fragment never override terminal history', async () => {
    const meta = cloudMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    let rows: MessageDto[] = [dailyRow()]
    let reads = 0
    const fetch = vi.fn(async (url: string) => {
      if (url.endsWith('/user/daily')) return Response.json([])
      if (url.includes('/user/daily/')) {
        reads += 1
        return Response.json(rows)
      }
      throw new Error('unexpected ' + url)
    })
    vi.stubGlobal('fetch', fetch)
    const { host, unmount } = await mount(<Daily />)
    try {
      await flush()
      const source = FakeEventSource.last!
      await act(async () => {
        source.emit('daily_text', { turn_id: 'trn_other', text: '别的回合' })
        source.emit('daily_text', { turn_id: 'trn_1', text: '当前片段' })
      })
      await flush()
      expect(host.textContent).toContain('当前片段')
      expect(host.textContent).not.toContain('别的回合')
      rows = [
        dailyRow({ status: 'done' }),
        dailyRow({ id: 'msg_2', role: 'assistant', text: '终态答复', client_message_id: '', status: 'done' }),
      ]
      const before = reads
      await act(async () => { source.onopen?.() })
      await flush()
      expect(reads).toBeGreaterThan(before)
      expect(host.textContent).toContain('终态答复')
      expect(host.textContent).not.toContain('当前片段')
      await act(async () => { source.emit('daily_text', { turn_id: 'trn_1', text: '迟到片段' }) })
      await flush()
      expect(host.textContent).toContain('终态答复')
      expect(host.textContent).not.toContain('迟到片段')
    } finally {
      unmount()
      meta.mockRestore()
    }
  })
})
