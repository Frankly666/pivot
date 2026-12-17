import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { mount } from './interactionHarness'
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto } from '../src/contracts/api'
import type { KernelTransport } from '../src/lib/transport'
import { previewPrompt } from '../src/features/mission/PromptBubble'
import { useChatOutbox } from '../src/features/mission/useChatOutbox'

describe('prompt handoff', () => {
  const input = { animate: vi.fn(), getBoundingClientRect: () => ({ left: 10, top: 700 }) } as unknown as HTMLTextAreaElement
  function destination(connected = true, reading = false) {
    const animate = vi.fn()
    const bubble = { isConnected: connected, animate, closest: () => reading ? {} : null,
      getBoundingClientRect: () => ({ left: 450, bottom: 500 }) } as unknown as HTMLDivElement
    return { bubble, animate }
  }

  it('uses the composer direction with bounded displacement, never replays the same send on remount', async () => {
    const preview = previewPrompt(input, [])
    const { bubble, animate } = destination()
    preview.arrive!(null)
    preview.arrive!(bubble)
    preview.arrive!(null)
    preview.arrive!(bubble)
    await Promise.resolve()
    expect(animate).toHaveBeenCalledTimes(1)
    expect(animate.mock.calls[0]![0][0].transform).toBe('translate(-14px,18px)')
    expect(animate.mock.calls[0]![1]).toMatchObject({ id: 'pivot-prompt-arrival', duration: 180 })
  })

  it('does not animate while reading history, after a scope is closed or under reduced motion', async () => {
    for (const { bubble, animate } of [destination(false), destination(true, true)]) {
      previewPrompt(input, []).arrive!(bubble)
      await Promise.resolve()
      expect(animate).not.toHaveBeenCalled()
    }
    const media = vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: true } as MediaQueryList)
    try { expect(previewPrompt(input, ['notes.md'])).toEqual({ titles: ['notes.md'] }) }
    finally { media.mockRestore() }
  })

  it('shows the same attachment and position on retry without sending local display metadata', async () => {
    let box: ReturnType<typeof useChatOutbox>
    const transport = { fetchMessages: async () => [] } as unknown as KernelTransport
    const send = vi.fn(async (request: MessageSubmissionDto): Promise<MessageReceiptDto> => ({
      message_id: 'm', session_id: 'primary', status: 'pending', duplicate: false, turn_id: 't',
      client_message_id: request.client_message_id,
    })).mockRejectedValueOnce(new Error('未确认'))
    function Test({ task, messages = [] }: { task: string | null; messages?: MessageDto[] }) {
      box = useChatOutbox(messages, transport, send, vi.fn(), true, task)
      return <>{box.render(task)}</>
    }
    const { host, rerender, unmount } = await mount(<Test task="one" />, { settle: false })
    try {
      await act(async () => {
        await box.submit('one', '原请求', ['handle'], undefined, undefined, { titles: ['笔记.md'] })
        await box.submit('one', '第二条', [])
      })
      expect(host.querySelectorAll('[data-chat-bubble]').map(el => el.textContent)).toEqual(['笔记.md原请求', '第二条'])
      await act(async () => { host.querySelector('button')!.dispatch('click') })
      expect(send.mock.calls[2]![0]).toBe(send.mock.calls[0]![0])
      expect(send.mock.calls[0]![0]).toEqual({ task_ref: 'one', client_message_id: expect.any(String),
        text: '原请求', attachments: [{ handle: 'handle' }] })
      expect(host.querySelectorAll('[data-chat-bubble]').map(el => el.textContent)).toEqual(['笔记.md原请求', '第二条'])
      await rerender(<Test task={null} />)
      expect(host.textContent).toBe('')
      const row: MessageDto = { id: 'echo', session_id: 'primary', role: 'user', status: 'pending', text: '原请求',
        channel: 'web', client_message_id: send.mock.calls[0]![0].client_message_id, turn_id: 't', created_at: '',
        blocks: [{ kind: 'task_ref', task_id: 'one' }] }
      await rerender(<Test task="one" messages={[{ ...row, role: 'assistant' }]} />)
      expect(host.querySelectorAll('[data-chat-bubble]')).toHaveLength(2)
      await rerender(<Test task="one" messages={[row, row]} />)
      expect(host.querySelectorAll('[data-chat-bubble]').map(el => el.textContent)).toEqual(['第二条'])
    } finally { unmount() }
  })
})
