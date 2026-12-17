import { expect, it, vi } from 'vitest'
import { fire, mount, type } from './interactionHarness'
import { QuickDispatch } from '../src/features/mission/QuickDispatch'

// Exercise the actual sidebar form. Only replace the browser-native dialog,
// which cannot use showModal in the interaction harness's DOM double.
vi.mock('../src/plugins/capabilities/ToolboxDialog', () => ({
  default: ({ steps }: { steps: string }) => <output>{steps}</output>,
}))

it('keeps sidebar Skill commands local without swallowing normal messages or changing their retry identity', async () => {
  const send = vi.fn().mockRejectedValue(new Error('测试失败'))
  const { host, unmount } = await mount(<QuickDispatch connected send={send} onSent={vi.fn()} />)
  try {
    const input = host.querySelector('textarea')!
    await type(input, '解释 /skill 的用途')
    await fire(input, 'keydown', { key: 'Enter' })
    await fire(input, 'keydown', { key: 'Enter' })
    expect(send).toHaveBeenCalledTimes(2)
    expect(send.mock.calls[0]).toEqual(send.mock.calls[1])
    expect(input.value).toBe('解释 /skill 的用途')
    await type(input, '/沉淀技能 逐项核对')
    await fire(input, 'keydown', { key: 'Enter', keyCode: 229, isComposing: true })
    expect(host.querySelector('output')).toBeNull()
    await fire(input, 'keydown', { key: 'Enter' })
    expect(host.querySelector('output')?.textContent).toBe('逐项核对')
    expect(input.value).toBe('/沉淀技能 逐项核对')
    expect(send).toHaveBeenCalledTimes(2)
  } finally { unmount() }
})

it('expands the existing full composer without sending or changing the compact draft', async () => {
  const send = vi.fn().mockResolvedValue({})
  const open = vi.fn()
  const { host, unmount } = await mount(<QuickDispatch connected send={send} onSent={vi.fn()} onExpand={open} />)
  try {
    const input = host.querySelector('textarea')!
    const button = host.querySelector('[aria-label="展开完整派活"]')!
    const status = host.querySelector('.quick-dispatch__status')!
    expect(status.querySelector('.quick-dispatch__desktop-hint')?.textContent).toBe('回车派发任务')
    expect(status.querySelector('.quick-dispatch__touch-hint')?.textContent).toBe('点发送派发任务')
    expect(host.querySelector('.quick-dispatch__send')?.getAttribute('type')).toBe('submit')
    await type(input, '一条准备中的任务')
    expect(button.getAttribute('type')).toBe('button')
    await fire(button, 'click')
    expect(open).toHaveBeenCalledOnce()
    expect(send).not.toHaveBeenCalled()
    expect(input.value).toBe('一条准备中的任务')
    await fire(input, 'keydown', { key: 'Enter', keyCode: 229, isComposing: true })
    await fire(input, 'keydown', { key: 'Enter', shiftKey: true })
    expect(send).not.toHaveBeenCalled()
    await fire(input, 'keydown', { key: 'Enter' })
    expect(send.mock.calls[0]?.[0]).toMatchObject({text: '一条准备中的任务', task_ref: null})
  } finally { unmount() }
})
