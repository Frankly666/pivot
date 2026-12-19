/**
 * Interaction-level checks for the composer + card state fixes. Vitest runs in Node,
 * so these use the small React 19 client harness in ./interactionHarness.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { document, el, fire, mount, setCoarsePointer, type } from './interactionHarness'
import type { CardAction, GateDto, MessageReceiptDto, WorkItemDto } from '../src/contracts/api'
import type { ComposerAttachment } from '../src/features/mission/composerAttachments'
import type { KernelTransport as Transport } from '../src/lib/transport'

const { MissionComposer } = await import('../src/features/mission/MissionComposer')
const { MissionTaskModal } = await import('../src/features/mission/MissionTaskModal')
const { KernelTransport } = await import('../src/lib/transport')
const { CardSheet } = await import('../src/features/mission/CardSheet')
const { ComposerContext } = await import('../src/features/mission/ComposerContext')
const { OrcaComposer } = await import('../src/features/mission/OrcaComposer')
const { createChatDrafts } = await import('../src/features/mission/chatDrafts')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
function gate(kind: GateDto['kind'], state: GateDto['state'] = 'open'): GateDto {
  return { id: `gat_${kind}`, session_id: 'user:primary', task_id: 'tsk_1', kind, payload: { question: '要回答什么？' }, state, expires_at: null, resolved_by: null, created_at: '' }
}
function attachment(state: ComposerAttachment['state'], name = 'a.txt'): ComposerAttachment {
  return { key: 'k', state, file: { name, size: 12 } as File, error: state === 'failed' ? '上传失败' : undefined }
}
const action: CardAction = { id: 'x', kind: 'command', label: '确认', tone: 'primary' }
const actionWithInput: CardAction = { id: 'gate:answer', kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '回答这个问题…', required: true } }
const receipt = (status: MessageReceiptDto['status'], turnId = 't1'): MessageReceiptDto => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: turnId, status, duplicate: false })
const composerProps = () => ({
  connected: true, activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: null, lastTurnStatus: null,
  seedText: '', seedRevision: 0, tasks: [], preferences: {}, dispatch: undefined,
  transport: { attachmentPreview: () => '' },
  onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
  onSend: vi.fn(async () => receipt('pending')), onConfigureModel: () => undefined,
})
const statusText = (host: { querySelector: (selector: string) => unknown }): string => {
  const node = host.querySelector('.mission-composer__status') as { textContent: string } | null
  return node?.textContent ?? ''
}
const keydown = (node: unknown, init: Record<string, unknown> = {}) => fire(node as never, 'keydown', { key: 'Enter', ...init })

beforeEach(() => setCoarsePointer(false))
afterEach(() => { setCoarsePointer(false); vi.restoreAllMocks() })

describe('composer Enter behaviour', () => {
  it('sends on plain desktop Enter, ignores repeats and Shift+Enter, and leaves IME alone', async () => {
    const props = composerProps()
    const { host } = await mount(el(MissionComposer, props))
    const area = host.querySelector('textarea')!
    await type(area, '继续')
    await keydown(area, { isComposing: true })
    expect(props.onSend).not.toHaveBeenCalled()
    await keydown(area, { keyCode: 229 })
    expect(props.onSend).not.toHaveBeenCalled()
    await keydown(area, { shiftKey: true })
    expect(props.onSend).not.toHaveBeenCalled()
    await keydown(area, { repeat: true })
    expect(props.onSend).not.toHaveBeenCalled()
    const event = await keydown(area)
    expect(event.defaultPrevented).toBe(true)
    expect(props.onSend).toHaveBeenCalledTimes(1)
    expect((props.onSend.mock.calls[0] as unknown as [{ text: string }])[0].text).toBe('继续')
  })

  it('sends on Ctrl/Cmd+Enter for coarse pointers and never on plain Enter', async () => {
    setCoarsePointer(true)
    const props = composerProps()
    const { host } = await mount(el(MissionComposer, props))
    const area = host.querySelector('textarea')!
    await type(area, '触屏指令')
    const plain = await keydown(area)
    expect(plain.defaultPrevented).toBe(false)
    expect(props.onSend).not.toHaveBeenCalled()
    await keydown(area, { ctrlKey: true, repeat: true })
    expect(props.onSend).not.toHaveBeenCalled()
    await keydown(area, { ctrlKey: true })
    expect(props.onSend).toHaveBeenCalledTimes(1)
    await type(area, '第二条')
    await keydown(area, { metaKey: true })
    expect(props.onSend).toHaveBeenCalledTimes(2)
  })

  it('keeps sending allowed while another turn is active, but stays silent offline', async () => {
    const props = composerProps()
    const { host } = await mount(el(MissionComposer, { ...props, activeTurnId: 't1', activeTurnStatus: 'processing' }))
    expect(statusText(host)).toBe('运行中·下一条指令将排队')
    const area = host.querySelector('textarea')!
    await type(area, '排个队')
    await keydown(area)
    expect(props.onSend).toHaveBeenCalledTimes(1)
    const offline = await mount(el(MissionComposer, { ...props, connected: false, activeTurnId: 't1' }))
    expect(statusText(offline.host)).toBe('控制面未连接，暂不可发送')
    await type(offline.host.querySelector('textarea')!, '离线草稿')
    await keydown(offline.host.querySelector('textarea')!)
    expect(offline.host.querySelector('textarea')!.value).toBe('离线草稿')
    expect(props.onSend).toHaveBeenCalledTimes(1)
  })

  it('uses the official running sentence after a processing receipt', async () => {
    const props = composerProps()
    const { host, unmount } = await mount(el(MissionComposer, { ...props, activeTurnId: 't1', activeTurnStatus: 'processing', onSend: async () => receipt('pending') }))
    await type(host.querySelector('textarea')!, '开跑')
    await keydown(host.querySelector('textarea')!)
    expect(statusText(host)).toBe('运行中·下一条指令将排队')
    unmount()
  })
})

describe('composer attachment failures', () => {
  it('keeps the retry button, enables the filename as an equivalent retry, and previews ready files', async () => {
    const retries: ComposerAttachment[] = []
    const previews: ComposerAttachment[] = []
    const { host, unmount } = await mount(el(ComposerContext, {
      target: null, attachments: [attachment('failed')], onRemoveTarget: () => undefined, onRemove: () => undefined,
      onRetry: (a) => retries.push(a), onPreview: (a) => previews.push(a), previewUrl: () => '',
    }))
    const file = host.querySelector('.mission-composer__file')!
    expect(file.disabled).toBe(false)
    await fire(file, 'click')
    expect(retries).toHaveLength(1)
    const retry = host.querySelectorAll('button').find((node) => node.textContent === '重试')!
    await fire(retry, 'click')
    expect(retries).toHaveLength(2)
    expect(previews).toHaveLength(0)
    unmount()
    const ready = await mount(el(ComposerContext, {
      target: null, attachments: [attachment('ready')], onRemoveTarget: () => undefined, onRemove: () => undefined,
      onRetry: (a) => retries.push(a), onPreview: (a) => previews.push(a), previewUrl: () => '',
    }))
    await fire(ready.host.querySelector('.mission-composer__file')!, 'click')
    expect(previews).toHaveLength(1)
    expect(retries).toHaveLength(2)
  })

  it('reports the retry wording in the status line for an uploaded failed draft', async () => {
    const props = composerProps()
    const file = { name: 'a.txt', size: 12, type: 'text/plain', lastModified: 0 } as File
    const { host } = await mount(el(MissionComposer, { ...props, activeTurnId: 't1', onUpload: async () => { throw new Error('断了') } }))
    const key = Object.keys(host.querySelector('input[type="file"]')!).find((k) => k.startsWith('__reactProps'))!
    const propsOnFile = (host.querySelector('input[type="file"]') as never as Record<string, Record<string, unknown>>)[key]
    await act(async () => { (propsOnFile.onChange as (event: unknown) => void)({ target: { files: [file], value: '' } }) })
    expect(statusText(host)).toBe('有附件上传失败，可点重试')
    expect(host.querySelector('.mission-composer__submit')!.disabled).toBe(true)
  })
})

describe('SA-38 · quick followup folded into the peek footer task composer', () => {
  it('keeps one composer per peeked item and no second input on the card face', async () => {
    const render = (id: string) => el(MissionTaskModal, {
      variant: 'peek', item: item({ id }), gates: [], connected: true, onClose: () => undefined,
      onContinue: async () => receipt('pending'),
      transport: new KernelTransport('/api/v1'), tasks: [], preferences: {}, activeTurnId: null, activeTurnStatus: null,
      dispatchedTurnId: null, onConfigureModel: () => undefined, onRunAction: () => undefined,
    })
    const { host, rerender } = await mount(render('tsk_1'))
    const area = host.querySelector('[data-mc="comment-composer-input"]')!
    expect(host.querySelectorAll('textarea')).toHaveLength(1)
    expect(host.querySelector('.card__quick-input')).toBeNull()
    expect(host.querySelector('.card__input-capsule')).toBeNull()
    await type(area, '追加指令草稿')
    await rerender(render('tsk_2'))
    expect(host.querySelector('[data-mc="comment-composer-input"]')!.value).toBe('')
  })
})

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

describe('SA-38 · confirmation sheet is a peek-internal drawer', () => {
  const peek = (state: WorkItemDto['state'], gates: readonly GateDto[]) => el(MissionTaskModal, {
    variant: 'peek', item: item({ state }), gates, connected: true, onClose: () => undefined,
    onContinue: async () => receipt('pending'), transport: new KernelTransport('/api/v1'), tasks: [], preferences: {},
    activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: null, onConfigureModel: () => undefined,
    onRunAction: () => undefined,
  })
  it('opens via the peek entry action and closes when the gate invalidates it', async () => {
    const { host, rerender } = await mount(peek('working', []))
    await fire(host.querySelector('[data-peek-entry]')!, 'click')
    expect(host.querySelector('.card-sheet')).not.toBeNull()
    expect(host.querySelector('[data-peek-card-sheet]')).not.toBeNull()
    await rerender(peek('done', []))
    expect(host.querySelector('.card-sheet')).toBeNull()

    const gated = await mount(peek('waiting', [gate('approval')]))
    await fire(gated.host.querySelector('[data-peek-entry]')!, 'click')
    expect(gated.host.querySelector('[data-peek-card-sheet]')).not.toBeNull()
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
