import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { document, fire, mount } from './interactionHarness'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import { OrcaWorkerSheet } from '../src/features/mission/OrcaWorkerSheet'
import { OrcaWorkerRoster } from '../src/features/mission/OrcaWorkerDock'
import type { OrcaWorkerRow } from '../src/features/mission/orcaChatAdapter'
import type { KernelTransport } from '../src/lib/transport'

const worker: OrcaWorkerRow = {
  name: '工作机一', title: '适配手机端', id: 'one', taskId: 'task',
  state: 'running', kind: 'worker', agent: null, progressNote: null, changedAt: Date.now(),
}
const groups = [{ label: '工作者', rows: [worker, { ...worker, name: '工作机二', id: 'two' }] }]

describe('compact chat surfaces', () => {
  it('retains every removable file, Stop and Send while a draft is in progress', () => {
    const drafts = createChatDrafts()
    const files = Array.from({ length: 5 }, (_, i) => ({
      title: '长文件名'.repeat(20) + i + '.md', handle: String(i), media_type: 'text/markdown' as const, size: 128,
    }))
    drafts.update('global', { files, text: '整理资料' })
    const html = renderToStaticMarkup(createElement(OrcaComposer, {
      composer: { scope: 'global', drafts, connected: true, transport: {} as KernelTransport },
      working: true, onStop: vi.fn(), onSend: vi.fn(),
    }))
    expect(html).toContain('aria-label="已添加附件"')
    for (const file of files) expect(html).toContain('aria-label="移除 ' + file.title + '"')
    expect(html).toContain('aria-label="停止当前回合"')
    expect(html).toContain('aria-label="发送"')
    expect(html).toContain('整理资料')
  })

  it('keeps real identities, states and appearance in the worker list', () => {
    const html = renderToStaticMarkup(createElement(OrcaWorkerRoster, {
      scheme: 'dark', groups, now: Date.now(), onOpen: vi.fn(),
    }))
    expect(html).toContain('data-native-chat-scheme="dark"')
    expect(html).toContain('data-worker-dock-glyph="running"')
    for (const row of groups[0].rows) expect(html).toContain('aria-label="' + row.name + ' · ' + row.title)
  })

  it('closes the worker switcher before the sheet, without closing its parent task', async () => {
    const portal = document.body.appendChild(document.createElement('div'))
    const onClose = vi.fn()
    const onSwitch = vi.fn()
    const { unmount } = await mount(createElement(OrcaWorkerSheet, {
      scheme: 'dark', groups, row: worker, host: portal as unknown as HTMLDivElement, onSwitch, onClose,
    }))
    try {
      const trigger = portal.querySelector('[aria-haspopup="menu"]')!
      await fire(trigger, 'click')
      expect(portal.querySelectorAll('[role="menuitemradio"]')).toHaveLength(3)
      const collapse = await fire(trigger, 'keydown', { key: 'Escape' })
      expect(collapse.defaultPrevented).toBe(true)
      expect(collapse.cancelBubble).toBe(true)
      expect(portal.querySelector('[role="menu"]')).toBeNull()
      expect(document.activeElement).toBe(trigger)
      expect(onClose).not.toHaveBeenCalled()
      await fire(trigger, 'click')
      await fire(portal.querySelectorAll('[role="menuitemradio"]')[2], 'click')
      expect(onSwitch).toHaveBeenCalledWith('two')
      expect(document.activeElement).toBe(trigger)
      const close = await fire(trigger, 'keydown', { key: 'Escape' })
      expect(close.cancelBubble).toBe(true)
      expect(onClose).toHaveBeenCalledOnce()
    } finally {
      await unmount()
      document.body.removeChild(portal)
    }
  })
})
