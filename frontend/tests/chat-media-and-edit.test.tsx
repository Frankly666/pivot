import { act, createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { KernelTransport } from '../src/lib/transport'
import { PromptBubble } from '../src/features/mission/PromptBubble'
import { ComposerAttachmentTray, MessageAttachmentGallery } from '../src/ui/ChatMedia'
import { ChatMarkdownImage } from '../src/ui/ChatMarkdownImage'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'
import { extractAttachments, isSafeImageSrc, registerLocalPreview } from '../src/ui/attachmentPreview'
import { fire, mount } from './interactionHarness'

const PNG_DATA = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8AAAwAB/gL+f4QAAAAASUVORK5CYII='

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20))
  })
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('Flagship in-place editing & chat media', () => {
  it('appends thread query on Daily attachmentPreview URLs and blocks unsafe image sources', () => {
    const transport = new KernelTransport('/pivot2/api/v1')
    expect(transport.attachmentPreview('att_1')).toBe('/pivot2/api/v1/user/attachments/att_1')
    expect(transport.attachmentPreview('att_1', 'tid-123')).toBe('/pivot2/api/v1/user/attachments/att_1?thread=tid-123')

    expect(isSafeImageSrc('https://example.com/a.png')).toBe(true)
    expect(isSafeImageSrc('/pivot2/api/v1/user/attachments/att_1')).toBe(true)
    expect(isSafeImageSrc('blob:http://localhost/123')).toBe(true)
    expect(isSafeImageSrc(PNG_DATA)).toBe(true)
    expect(isSafeImageSrc('javascript:alert(1)')).toBe(false)
    expect(isSafeImageSrc('data:image/svg+xml;base64,PHN2Zz4=')).toBe(false)
    expect(isSafeImageSrc('//evil.example/a.png')).toBe(false)
  })

  it('morphs PromptBubble into inline editor, keeps/removes attachments, cancels on Esc, submits on Enter', async () => {
    const onEditSubmit = vi.fn(async () => {})
    const attachments = [
      { handle: 'att_img', title: 'shot.png', media_type: 'image/png', size: 2048, url: PNG_DATA, isImage: true },
      { handle: 'att_doc', title: 'notes.md', media_type: 'text/markdown', size: 512, url: '/api/v1/user/attachments/att_doc', isImage: false },
    ]
    const view = await mount(createElement(PromptBubble, {
      id: 'msg_1',
      rawText: '原始提问',
      body: '原始提问',
      attachments,
      allowAttachmentEdit: true,
      editHint: '保存后将从此条重新生成后续回复',
      onEditSubmit,
    }))

    const win = window as unknown as { getSelection?: () => unknown }
    const hadGetSelection = 'getSelection' in win
    const prevGetSelection = win.getSelection
    win.getSelection = () => ({ anchorNode: null, anchorOffset: 0, focusNode: null, focusOffset: 0 })
    try {
      const editBtn = [...view.host.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '编辑消息')!
      expect(editBtn).toBeTruthy()
      await fire(editBtn, 'click')

      const input = view.host.querySelector('[data-inline-edit-input]')!
      expect(input).toBeTruthy()
      expect(input.value).toBe('原始提问')
      expect(view.host.textContent).toContain('保存后将从此条重新生成后续回复')

      await fire(input, 'keydown', { key: 'Escape', shiftKey: false } as never)
      expect(view.host.querySelector('[data-inline-edit-input]')).toBeNull()

      const editBtn2 = [...view.host.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '编辑消息')!
      await fire(editBtn2, 'click')
      const rmDoc = [...view.host.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '移除 notes.md')!
      await fire(rmDoc, 'click')
      const input2 = view.host.querySelector('[data-inline-edit-input]')!
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input2), 'value')!.set!.call(input2, '修改后的提问')
      await fire(input2, 'input')
      await fire(input2, 'keydown', { key: 'Enter', shiftKey: false, repeat: false, keyCode: 13 } as never)
      await flush()
      expect(onEditSubmit).toHaveBeenCalledWith('修改后的提问', ['att_img'])
      expect(view.host.querySelector('[data-inline-edit-input]')).toBeNull()
    } finally {
      if (hadGetSelection) win.getSelection = prevGetSelection
      else delete win.getSelection
      await view.unmount()
    }
  })

  it('renders composer thumbnails, uploading placeholder, remove button, and opens lightbox', async () => {
    const onRemove = vi.fn()
    registerLocalPreview('att_c1', PNG_DATA)
    const view = await mount(createElement(ComposerAttachmentTray, {
      files: [
        { handle: 'att_c1', title: 'preview.png', media_type: 'image/png', size: 4096 },
        { handle: 'att_c2', title: 'spec.txt', media_type: 'text/plain', size: 1200 },
      ],
      uploadingItems: [
        { tempId: 'up_1', title: 'uploading.png', media_type: 'image/png', size: 1024, previewUrl: PNG_DATA, isImage: true },
      ],
      dailyThreadId: 'tid-99',
      onRemove,
    }))

    const imgs = view.host.querySelectorAll('img')
    expect(imgs.length).toBe(2)
    expect(imgs[0]?.getAttribute('src')).toBe(PNG_DATA)
    expect(view.host.textContent).toContain('spec.txt')
    expect(view.host.textContent).toContain('TXT')
    expect(view.host.querySelector('[data-uploading-attachment="image"]')).toBeTruthy()

    const rm = [...view.host.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '移除 preview.png')!
    await fire(rm, 'click')
    expect(onRemove).toHaveBeenCalledWith('att_c1')

    const previewBtn = [...view.host.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '预览 preview.png')!
    await fire(previewBtn, 'click')
    const dialog = view.host.querySelector('[role="dialog"]')!
    expect(dialog).toBeTruthy()
    expect(dialog.textContent).toContain('preview.png')

    const zoomIn = [...dialog.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '放大')!
    await fire(zoomIn, 'click')
    expect(dialog.textContent).toContain('135%')

    const close = [...dialog.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '关闭预览')!
    await fire(close, 'click')
    expect(view.host.querySelector('[role="dialog"]')).toBeNull()
    await view.unmount()
  })

  it('extracts message attachments, cycles lightbox gallery, and blocks unsafe markdown images', async () => {
    const extracted = extractAttachments({
      id: 'm1',
      session_id: 'daily:t',
      channel: 'web',
      role: 'user',
      text: '看图',
      status: 'done',
      turn_id: 't1',
      client_message_id: 'c1',
      task_id: null,
      created_at: new Date().toISOString(),
      blocks: [{
        kind: 'attachments',
        items: [
          { handle: 'a1', title: 'one.png', media_type: 'image/png', size: 100 },
          { handle: 'a2', title: 'two.jpg', media_type: 'image/jpeg', size: 200 },
        ],
      }],
    }, 'tid-abc')
    expect(extracted).toHaveLength(2)
    expect(extracted[0]?.url).toContain('?thread=tid-abc')

    const gallery = await mount(createElement(MessageAttachmentGallery, { items: extracted }))
    expect(gallery.host.querySelectorAll('img')).toHaveLength(2)
    const first = [...gallery.host.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '放大查看 one.png')!
    await fire(first, 'click')
    const dialog = gallery.host.querySelector('[role="dialog"]')!
    expect(dialog.textContent).toContain('1 / 2')
    const next = [...dialog.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '下一张')!
    await fire(next, 'click')
    expect(dialog.textContent).toContain('2 / 2')
    const close = [...dialog.querySelectorAll('button')].find(btn => btn.getAttribute('aria-label') === '关闭预览')!
    await fire(close, 'click')
    expect(gallery.host.querySelector('[role="dialog"]')).toBeNull()
    await gallery.unmount()

    const unsafe = await mount(createElement(ChatMarkdownImage, { src: 'javascript:alert(1)', alt: 'bad' }))
    expect(unsafe.host.querySelector('img')).toBeNull()
    expect(unsafe.host.textContent).toContain('bad')
    await unsafe.unmount()

    const safe = await mount(createElement(ChatMarkdownImage, { src: PNG_DATA, alt: '架构图' }))
    expect(safe.host.querySelector('img')?.getAttribute('src')).toBe(PNG_DATA)
    expect(safe.host.textContent).toContain('架构图')
    await safe.unmount()

    const row = await mount(createElement(OrcaMessageRow, {
      message: {
        id: 'm_md',
        role: 'assistant',
        text: `![架构图](${PNG_DATA})\n\n![bad](javascript:alert(1))\n\n![svg](data:image/svg+xml;base64,PHN2Zz4=)`,
        timestamp: Date.now(),
        turnId: 't1',
        tools: [],
      },
    }))
    const imgs = row.host.querySelectorAll('img')
    expect(imgs).toHaveLength(1)
    expect(imgs[0]?.getAttribute('src')).toBe(PNG_DATA)
    expect(row.host.textContent).toContain('bad')
    expect(row.host.textContent).toContain('svg')
    await row.unmount()
  })
})
