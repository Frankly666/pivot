import { expect, it, vi } from 'vitest'
import { reviewDraft, type DraftRequest } from '../src/lib/capabilityDraft'
import { el, fire, mount, type } from './interactionHarness'

const { MissionComposer } = await import('../src/features/mission/MissionComposer')
const { KernelTransport } = await import('../src/lib/transport')
const ticket = { id: 'X'.repeat(32), sha256: 'a'.repeat(64) }
const body = { kind: 'plugin', name: 'weekly-summary', spec: { summary: '生成周报', when_to_use: '需要整理本周进度时', instructions: '仅根据提供的记录列出进展与未决项。' } }
const draft = { ...body, spec: { files: { 'plugin.yaml': 'name: weekly-summary' } }, enabled: false, auto_attach: false } as const
const preview = { state: 'preview', ...ticket, draft }

it('the real composer submits the private command without sending a chat message, only confirming after explicit consent', async () => {
  const ask = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
  const previous = window.confirm
  window.confirm = ask
  const transport = new KernelTransport()
  const send = vi.fn()
  const request = vi.spyOn(transport, 'capabilityDraft').mockResolvedValueOnce(preview).mockResolvedValueOnce(preview)
    .mockResolvedValueOnce({ state: 'private', sha256: ticket.sha256, enabled: false })
  const { host, unmount } = await mount(el(MissionComposer, {
    connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {}, transport,
    onSend: send, onUpload: vi.fn(),
  }))
  try {
    const area = host.querySelector('textarea')!
    const command = '/安装 ' + JSON.stringify(body)
    await type(area, command)
    await fire(area, 'keydown', { key: 'Enter' })
    expect(ask).toHaveBeenCalledWith(expect.stringContaining('plugin.yaml'))
    expect(request.mock.calls).toEqual([['preview', JSON.stringify(body)]])
    expect(area.value).toBe(command)
    expect(send).not.toHaveBeenCalled()
    await fire(area, 'keydown', { key: 'Enter' })
    expect(request.mock.calls.at(-1)).toEqual(['confirm', JSON.stringify(ticket)])
    expect(area.value).toBe('')
    expect(host.querySelector('.mission-composer__status')!.textContent).toContain('未启用')
    expect(send).not.toHaveBeenCalled()
    await fire(area, 'keydown', { key: 'ArrowUp' })
    expect(area.value).toBe('')
  } finally {
    unmount()
    window.confirm = previous
  }
})

it('never confirms a malformed preview or bypasses review with a pasted ticket', async () => {
  const ask = vi.fn()
  const request = vi.fn<DraftRequest>().mockResolvedValue({ ...preview, sha256: 'wrong' })
  await expect(reviewDraft('/安装 {}', request, ask)).rejects.toThrow()
  await expect(reviewDraft('/确认安装 ' + ticket.id, request, ask)).rejects.toThrow()
  expect(request).toHaveBeenCalledTimes(1)
  expect(ask).not.toHaveBeenCalled()
})

it('workspace insertion asks separately and references the saved Skill digest', async () => {
  const skill = { ...draft, name: 'digest', kind: 'skill', spec: { content: '生成摘要' }, sha256: ticket.sha256 }
  const request = vi.fn<DraftRequest>().mockResolvedValueOnce({ drafts: [skill] }).mockResolvedValueOnce({ drafts: [skill] })
    .mockResolvedValueOnce({ state: 'workspace', sha256: ticket.sha256, enabled: false })
  expect(await reviewDraft('/安装到工作区 digest', request, () => false)).toContain('取消')
  expect(request).toHaveBeenCalledTimes(1)
  expect(await reviewDraft('/安装到工作区 digest', request, () => true)).toContain('未启用')
  expect(request.mock.calls.at(-1)).toEqual(['publish-skill', JSON.stringify({ name: 'digest', sha256: ticket.sha256, confirm: true })])
})
