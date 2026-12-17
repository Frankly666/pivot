import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { document, mount } from './interactionHarness'
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto } from '../src/contracts/api'
import { KernelTransport } from '../src/lib/transport'
import type { OrcaChatMessage } from '../src/features/mission/orcaChatMessages'
import { activityRows, inChat, mergeChatMessages } from '../src/features/mission/chatLifecycle'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import { useChatOutbox } from '../src/features/mission/useChatOutbox'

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
