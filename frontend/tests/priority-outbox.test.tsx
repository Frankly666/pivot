import { act } from 'react'
import { describe, it, expect, vi } from 'vitest'
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto } from '../src/contracts/api'
import { useChatOutbox } from '../src/features/mission/useChatOutbox'
import type { KernelTransport } from '../src/lib/transport'
import { mount } from './interactionHarness'

describe('global chat priority', () => {
  async function setup() {
    const send = vi.fn(async (request: MessageSubmissionDto): Promise<MessageReceiptDto> => ({
      message_id: 'row', session_id: 'primary', turn_id: 'turn', status: 'pending', duplicate: false,
      client_message_id: request.client_message_id,
    }))
    const transport = { fetchMessages: async () => [] } as unknown as KernelTransport
    let box: ReturnType<typeof useChatOutbox>
    function Test({ messages = [] }: { messages?: MessageDto[] }) {
      box = useChatOutbox(messages, transport, send, vi.fn(), true, null)
      return <>{box.render(null)}</>
    }
    const { host, rerender, unmount } = await mount(<Test />)
    const value = () => box.priority.value
    const set = (level: 0 | 1) => act(async () => { box.priority.onChange(level) })
    const submit = (task: string | null = null) => act(async () => { await box.submit(task, '调查', ['file'], 'demo') })
    const retry = () => act(async () => {
      const button = host.querySelectorAll('button').find(b => b.textContent === '重试')!
      button.dispatch('click')
      button.dispatch('click')
    })
    const echo = () => rerender(<Test messages={[{
      id: 'echo', role: 'user', text: '调查', status: 'pending', turn_id: 'turn', channel: 'web',
      client_message_id: send.mock.calls[0]![0].client_message_id, session_id: 'primary', created_at: '', blocks: [],
    }]} />)
    return { send, value, set, submit, retry, unmount, echo }
  }
  it('does not consume a choice on a task reply or send failure; retry is immutable and reset is one-shot', async () => {
    const t = await setup()
    try {
      await t.set(0)
      await t.submit('task')
      expect(t.send.mock.calls[0]![0]).not.toHaveProperty('priority')
      expect(t.value()).toBe(0)
      t.send.mockRejectedValueOnce(new Error('离线'))
      await t.submit()
      expect(t.value()).toBe(0)
      await t.retry()
      expect(t.send).toHaveBeenCalledTimes(3)
      expect(t.send.mock.calls[1]![0]).toMatchObject({ priority: 0, worker_model: 'demo', attachments: [{ handle: 'file' }] })
      expect(t.send.mock.calls[1]).toEqual(t.send.mock.calls[2])
      expect(t.value()).toBeUndefined()
      await t.submit()
      expect(t.send.mock.calls[3]![0]).not.toHaveProperty('priority')
    } finally { await t.unmount() }
  })
  it('an older retry cannot clear an explicit new selection', async () => {
    const t = await setup()
    try {
      await t.set(0)
      t.send.mockRejectedValueOnce(new Error('离线'))
      await t.submit()
      await t.set(1)
      await t.retry()
      expect(t.value()).toBe(1)
      await t.submit()
      expect(t.send.mock.calls[2]![0]).toMatchObject({ priority: 1 })
      expect(t.value()).toBeUndefined()
    } finally { await t.unmount() }
  })
  it('accepts the matching SSE echo even if transport lost the receipt', async () => {
    const t = await setup()
    try {
      await t.set(0)
      t.send.mockRejectedValueOnce(new Error('离线'))
      await t.submit()
      expect(t.value()).toBe(0)
      await t.echo()
      expect(t.value()).toBeUndefined()
    } finally { await t.unmount() }
  })
})
