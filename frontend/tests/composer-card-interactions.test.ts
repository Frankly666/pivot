/**
 * Interaction-level checks for the composer + card state fixes. Vitest runs in Node,
 * so these use the small React 19 client harness in ./interactionHarness.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { document, el, fire, mount, setCoarsePointer, type } from './interactionHarness'
import type { CardAction, WorkItemDto } from '../src/contracts/api'
import type { KernelTransport as Transport } from '../src/lib/transport'

const { CardSheet } = await import('../src/features/mission/CardSheet')
const { OrcaComposer } = await import('../src/features/mission/OrcaComposer')
const { createChatDrafts } = await import('../src/features/mission/chatDrafts')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
const action: CardAction = { id: 'x', kind: 'command', label: '确认', tone: 'primary' }
const actionWithInput: CardAction = { id: 'gate:answer', kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '回答这个问题…', required: true } }
const keydown = (node: unknown, init: Record<string, unknown> = {}) => fire(node as never, 'keydown', { key: 'Enter', ...init })

beforeEach(() => setCoarsePointer(false))
afterEach(() => { setCoarsePointer(false); vi.restoreAllMocks() })

describe('confirmation sheet', () => {
  it('guards Enter with the composition ref, keyCode 229, repeat and offline state, but closes on Escape', async () => {
    const runs: unknown[][] = []
    const closes: number[] = []
    const { host } = await mount(el(CardSheet, {
      item: item(), actions: [action], initial: action, connected: true,
      onRun: (a, t) => runs.push([a, t]), onClose: () => closes.push(1),
    }))
    const input = host.querySelector('input')!
    await type(input, '补充说明')
    await fire(input, 'compositionstart')
    await keydown(input)
    await fire(input, 'compositionend')
    await keydown(input, { isComposing: true })
    await keydown(input, { keyCode: 229 })
    await keydown(input, { repeat: true })
    expect(runs).toHaveLength(0)
    await keydown(input)
    expect(runs).toEqual([[action, '补充说明']])
    await keydown(input, { key: 'Escape' })
    expect(closes).toHaveLength(1)
    const offline = await mount(el(CardSheet, {
      item: item(), actions: [action], initial: action, connected: false,
      onRun: (a, t) => runs.push([a, t]), onClose: () => undefined,
    }))
    const offlineInput = offline.host.querySelector('input')!
    expect(offlineInput.disabled).toBe(false)
    expect(offline.host.querySelector('.card-sheet__cta')!.disabled).toBe(true)
    await type(offlineInput, '离线草稿')
    await keydown(offlineInput)
    expect(runs).toHaveLength(1)
  })

  it('uses the action placeholder and clears required text when switching alternates', async () => {
    const runs: unknown[][] = []
    const { host } = await mount(el(CardSheet, {
      item: item(), actions: [actionWithInput, action], initial: actionWithInput, connected: true,
      onRun: (a, t) => runs.push([a, t]), onClose: () => undefined,
    }))
    const input = host.querySelector('input')!
    expect(input.attributes.get('placeholder')).toBe('回答这个问题…')
    expect(host.querySelector('.card-sheet__cta')!.disabled).toBe(true)
    await type(input, '答案')
    expect(host.querySelector('.card-sheet__cta')!.disabled).toBe(false)
    await fire(host.querySelector('.card-sheet__alternate')!, 'click')
    expect(host.querySelector('input')!.attributes.get('placeholder')).toBe('补充说明…')
    expect(host.querySelector('.card-sheet__cta')!.disabled).toBe(false)
    await keydown(host.querySelector('input')!)
    expect(runs).toEqual([[action, undefined]])
  })
})

const CLOUD_META = 'meta[name="pivot-cloud"][content="1"]'

function composerDom() {
  const base = document.createElement.bind(document)
  vi.spyOn(document, 'createElement').mockImplementation(tag =>
    Object.assign(base(tag), { clientWidth: 0, closest: () => null }))
}

describe('Daily image-only sending', () => {
  it('allows cloud Daily image-only click and Enter while keeping empty sends disabled', async () => {
    composerDom()
    const meta = vi.spyOn(document, 'querySelector').mockImplementation((selector: string) =>
      selector === CLOUD_META ? document.createElement('meta') : null)
    try {
      const handle = 'att_' + 'b'.repeat(32)
      const upload = vi.fn(async (_file: Blob, name: string) => ({
        handle, title: name, media_type: 'image/png' as const, size: 4,
      }))
      const transport = { uploadAttachment: upload } as unknown as Transport
      const drafts = createChatDrafts()
      const onSend = vi.fn(async (_text: string, _handles?: readonly string[], _preview?: unknown) => undefined)
      const { host, unmount } = await mount(el(OrcaComposer, {
        composer: { drafts, connected: true, transport, scope: 'cloud-thread', daily: 'cloud-thread' },
        working: false, onSend,
      }))
      try {
        const input = host.querySelector('input[type="file"]')!
        const accept = input.getAttribute('accept') ?? ''
        expect(accept).toContain('image/png')
        expect(accept).toContain('image/jpeg')
        expect(accept).not.toMatch(/txt|md/)
        expect(host.querySelector('[aria-label="上传附件"]')!.getAttribute('title')).toContain('PNG/JPEG')
        expect(host.querySelector('[aria-label="发送"]')!.disabled).toBe(true)
        await fire(host.querySelector('[data-native-chat-composer-input]')!, 'keydown', { key: 'Enter' })
        expect(onSend).not.toHaveBeenCalled()
        const png = Object.assign(new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' }), { name: 'shot.png' })
        Object.defineProperty(input, 'files', { value: [png], configurable: true })
        await fire(input, 'change')
        await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
        expect(upload).toHaveBeenCalledOnce()
        expect(host.querySelector('[aria-label="发送"]')!.disabled).toBe(false)
        await fire(host.querySelector('[aria-label="发送"]')!, 'click')
        expect(onSend).toHaveBeenCalledTimes(1)
        expect(onSend.mock.calls[0]![0]).toBe('')
        expect(onSend.mock.calls[0]![1]).toEqual([handle])
        expect(drafts.read('cloud-thread')).toMatchObject({ text: '', files: [] })
        Object.defineProperty(host.querySelector('input[type="file"]')!, 'files', { value: [png], configurable: true })
        await fire(host.querySelector('input[type="file"]')!, 'change')
        await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
        await fire(host.querySelector('[data-native-chat-composer-input]')!, 'keydown', { key: 'Enter' })
        expect(onSend).toHaveBeenCalledTimes(2)
        expect(onSend.mock.calls[1]![0]).toBe('')
        expect(onSend.mock.calls[1]![1]).toEqual([handle])
      } finally { await unmount() }
    } finally { meta.mockRestore() }
  })

  it('keeps txt and md attachments available in local Daily', async () => {
    composerDom()
    const handle = 'att_' + 'c'.repeat(32)
    const upload = vi.fn(async (_file: Blob, name: string) => ({
      handle, title: name, media_type: 'text/plain' as const, size: 5,
    }))
    const transport = { uploadAttachment: upload } as unknown as Transport
    const drafts = createChatDrafts()
    const onSend = vi.fn(async (_text: string, _handles?: readonly string[], _preview?: unknown) => undefined)
    const { host, unmount } = await mount(el(OrcaComposer, {
      composer: { drafts, connected: true, transport, scope: 'local-thread', daily: 'local-thread' },
      working: false, onSend,
    }))
    try {
      const input = host.querySelector('input[type="file"]')!
      const accept = input.getAttribute('accept') ?? ''
      expect(accept).toContain('.txt')
      expect(accept).toContain('.md')
      const note = Object.assign(new Blob(['hello'], { type: 'text/plain' }), { name: 'note.txt' })
      Object.defineProperty(input, 'files', { value: [note], configurable: true })
      await fire(input, 'change')
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
      expect(upload).toHaveBeenCalledOnce()
      expect(host.querySelector('[aria-label="发送"]')!.disabled).toBe(false)
      await fire(host.querySelector('[aria-label="发送"]')!, 'click')
      expect(onSend).toHaveBeenCalledOnce()
      expect(onSend.mock.calls[0]![0]).toBe('')
      expect(onSend.mock.calls[0]![1]).toEqual([handle])
    } finally { await unmount() }
  })

  it('rejects non-image uploads and preloaded non-image handles in cloud Daily', async () => {
    composerDom()
    const meta = vi.spyOn(document, 'querySelector').mockImplementation((selector: string) =>
      selector === CLOUD_META ? document.createElement('meta') : null)
    try {
      const upload = vi.fn(async () => ({
        handle: 'att_' + 'e'.repeat(32), title: 'note.txt', media_type: 'text/plain' as const, size: 5,
      }))
      const transport = { uploadAttachment: upload } as unknown as Transport
      const drafts = createChatDrafts()
      drafts.update('cloud-thread', {
        text: '带旧附件',
        files: [{ handle: 'att_old', title: 'old.txt', media_type: 'text/plain', size: 2 }],
      })
      const onSend = vi.fn(async (_text: string) => undefined)
      const { host, unmount } = await mount(el(OrcaComposer, {
        composer: { drafts, connected: true, transport, scope: 'cloud-thread', daily: 'cloud-thread' },
        working: false, onSend,
      }))
      try {
        expect(host.querySelector('[aria-label="发送"]')!.disabled).toBe(true)
        expect(host.textContent).toContain('仅支持 PNG/JPEG')
        await fire(host.querySelector('[data-native-chat-composer-input]')!, 'keydown', { key: 'Enter' })
        expect(onSend).not.toHaveBeenCalled()
        const input = host.querySelector('input[type="file"]')!
        const note = Object.assign(new Blob(['hello'], { type: 'text/plain' }), { name: 'note.txt' })
        Object.defineProperty(input, 'files', { value: [note], configurable: true })
        await fire(input, 'change')
        expect(upload).not.toHaveBeenCalled()
        expect(host.textContent).toContain('仅支持 PNG/JPEG')
      } finally { await unmount() }
    } finally { meta.mockRestore() }
  })
})
