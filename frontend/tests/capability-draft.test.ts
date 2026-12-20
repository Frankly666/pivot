import { expect, it, vi } from 'vitest'
import { act } from 'react'
import { reviewDraft, type DraftRequest } from '../src/lib/capabilityDraft'
import { document, el, fire, mount, type } from './interactionHarness'

const { OrcaComposer } = await import('../src/features/mission/OrcaComposer')
const { createChatDrafts } = await import('../src/features/mission/chatDrafts')
const { KernelTransport } = await import('../src/lib/transport')
const ticket = { id: 'X'.repeat(32), sha256: 'a'.repeat(64) }
const body = { kind: 'plugin', name: 'weekly-summary', spec: { summary: '生成周报', when_to_use: '需要整理本周进度时', instructions: '仅根据提供的记录列出进展与未决项。' } }
const draft = { ...body, spec: { files: { 'plugin.yaml': 'name: weekly-summary' } }, enabled: false, auto_attach: false } as const
const preview = { state: 'preview', ...ticket, draft }

it('the real composer submits the private command without sending a chat message, only confirming after explicit consent', async () => {
  const baseCreate = document.createElement.bind(document)
  const createSpy = vi.spyOn(document, 'createElement').mockImplementation(tag =>
    Object.assign(baseCreate(tag), { clientWidth: 0, closest: () => null }))
  const ask = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
  const previous = window.confirm
  window.confirm = ask
  const transport = new KernelTransport()
  const drafts = createChatDrafts()
  const send = vi.fn()
  const request = vi.spyOn(transport, 'capabilityDraft').mockResolvedValueOnce(preview).mockResolvedValueOnce(preview)
    .mockResolvedValueOnce({ state: 'private', sha256: ticket.sha256, enabled: false })
  const { host, unmount } = await mount(el(OrcaComposer, {
    composer: { drafts, connected: true, transport, scope: 'global' },
    working: false,
    onSend: send,
  }))
  try {
    const area = host.querySelector('textarea')!
    const command = '/安装 ' + JSON.stringify(body)
    await type(area, command)
    await fire(area, 'keydown', { key: 'Enter' })
    await act(async () => { await Promise.resolve() })
    expect(ask).toHaveBeenCalledWith(expect.stringContaining('plugin.yaml'))
    expect(request.mock.calls).toEqual([['preview', JSON.stringify(body)]])
    expect(area.value).toBe(command)
    expect(send).not.toHaveBeenCalled()
    await fire(area, 'keydown', { key: 'Enter' })
    await act(async () => { await Promise.resolve() })
    expect(request.mock.calls.at(-1)).toEqual(['confirm', JSON.stringify(ticket)])
    expect(area.value).toBe('')
    expect(host.querySelector('.tb-command-note')!.textContent).toContain('未启用')
    expect(send).not.toHaveBeenCalled()
  } finally {
    await unmount()
    createSpy.mockRestore()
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


it('allows only the protected intranet composer transport and binds each review pair', async () => {
  const skill = { ...draft, kind: 'skill', name: 'digest', spec: { content: '生成摘要' }, sha256: ticket.sha256 }
  const workspace = 'W'.repeat(32)
  const web = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json(preview))
    .mockResolvedValueOnce(Response.json({ state: 'private', sha256: ticket.sha256, enabled: false }))
    .mockResolvedValueOnce(Response.json({ id: workspace, drafts: [skill] }))
    .mockResolvedValueOnce(Response.json({ state: 'workspace', sha256: ticket.sha256, enabled: false }))
  let intranet = false
  vi.stubGlobal('fetch', web)
  vi.stubGlobal('document', {
    querySelector: (selector: string) => selector.includes('pivot-cloud') || intranet,
  })
  try {
    const command = '/安装 ' + JSON.stringify(body)
    await expect(reviewDraft(command, new KernelTransport().capabilityDraft, () => true)).rejects.toThrow()
    intranet = true
    await expect(reviewDraft(command, new KernelTransport('/api/v1').capabilityDraft, () => true)).rejects.toThrow()
    expect(web).not.toHaveBeenCalled()
    const transport = new KernelTransport()
    const ask = vi.fn().mockReturnValue(true)
    await expect(reviewDraft(command, transport.capabilityDraft, ask)).resolves.toContain('未启用')
    await expect(reviewDraft('/安装到工作区 digest', transport.capabilityDraft, ask)).resolves.toContain('未启用')
    expect(ask).toHaveBeenCalledTimes(2)
    const actions = ['preview', 'confirm', 'list', 'publish-skill']
    expect(web.mock.calls.map(([path]) => path)).toEqual(actions.map(a => '/pivot2/api/v1/user/capability-drafts/' + a))
    const ids = web.mock.calls.map(([, options]) => {
      expect(options).toMatchObject({ method: 'POST', mode: 'same-origin', redirect: 'error', cache: 'no-store' })
      const headers = new Headers(options?.headers)
      expect(headers.get('X-Pivot-Intent')).toBe('cloud')
      return headers.get('X-Command-Id')
    })
    expect(ids[0]).toMatch(/^[a-f0-9-]{36}$/)
    expect(ids[0]).toBe(ids[1])
    expect(ids[2]).toBe(ids[3])
    expect(ids[2]).not.toBe(ids[0])
    expect(JSON.parse(String(web.mock.calls[3][1]?.body))).toEqual({
      id: workspace, name: 'digest', sha256: ticket.sha256, confirm: true,
    })
  } finally {
    vi.unstubAllGlobals()
  }
})
