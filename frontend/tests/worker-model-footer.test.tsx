import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { mount } from './interactionHarness'
import type { MessageReceiptDto, MessageSubmissionDto } from '../src/contracts/api'
import type { KernelTransport } from '../src/lib/transport'
import type { ComposerModelView } from '../src/features/mission/composerModels'
import { workerModels, workerOverride } from '../src/features/mission/workerModelPolicy'
import { useChatOutbox } from '../src/features/mission/useChatOutbox'

const std = 'workbuddy/hy4std'
const flash = 'workbuddy/hy4flash'
const auto = 'workbuddy/auto'
const catalog: ComposerModelView = {
  state: 'verified', notice: null,
  models: [auto, std, flash, std].map(id => ({ id, image_input: false, max_input_tokens: 65536 })),
}

describe('Super Agent · Worker 模型', () => {
  it('takes only the supported, verified model IDs and never turns stale options into overrides', () => {
    expect(workerModels(catalog)).toEqual([std, flash])
    for (const state of ['unverified', 'timeout', 'unavailable', 'empty'] as const) {
      expect(workerModels({ ...catalog, state })).toEqual([])
      expect(workerOverride(undefined, std, { ...catalog, state })).toBeUndefined()
    }
    expect(workerOverride(undefined, flash, { ...catalog, models: [] })).toBeUndefined()
    expect(workerOverride(undefined, auto, catalog)).toBeUndefined()
    expect(workerOverride(undefined, 'hy4std', catalog)).toBeUndefined()
  })

  it('distinguishes omission from an empty string and never overrides a task follow-up', () => {
    expect(workerOverride(undefined, '', catalog)).toBeUndefined()
    expect(workerOverride(undefined, flash, catalog)).toBe(flash)
    expect(workerOverride('task', flash, catalog)).toBeUndefined()
  })

  it('keeps an explicit selection frozen on retry while the next request inherits the default', async () => {
    const send = vi.fn(async (request: MessageSubmissionDto): Promise<MessageReceiptDto> => ({
      message_id: 'row', client_message_id: request.client_message_id, session_id: 'test',
      turn_id: 'turn', duplicate: false, status: 'pending',
    })).mockRejectedValueOnce(new Error('校验失败'))
    const transport = { fetchMessages: vi.fn(async () => []) } as unknown as KernelTransport
    function Test({ selected }: { selected: string }) {
      const outbox = useChatOutbox([], transport, send, vi.fn(), true, null)
      return <><button onClick={() => void outbox.submit(null, '核查', [], workerOverride(undefined, selected, catalog))}>发送</button>
        {outbox.render(null)}</>
    }
    const { host, rerender, unmount } = await mount(<Test selected={flash} />, { settle: false })
    try {
      const click = async (label: string) => act(async () => {
        host.querySelectorAll('button').find(node => node.textContent === label)!.dispatch('click')
      })
      await click('发送')
      await rerender(<Test selected="" />)
      await click('重试')
      await click('发送')
      expect(send).toHaveBeenCalledTimes(3)
      expect(send.mock.calls[0]?.[0].worker_model).toBe(flash)
      expect(send.mock.calls[1]).toEqual(send.mock.calls[0])
      expect(send.mock.calls[2]?.[0]).not.toHaveProperty('worker_model')
    } finally { unmount() }
  })
})
