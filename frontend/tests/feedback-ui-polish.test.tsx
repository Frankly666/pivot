/** D30 · input / dialog polish: one focus ring, no scroll jump, themed priority picker. */
import { act, useState } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { document, fire, mount, type } from './interactionHarness'
import type { WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE } from '../src/lib/store'
import { KernelTransport } from '../src/lib/transport'
import { PriorityPicker } from '../src/features/mission/PriorityPicker'
import { GlobalSuperAgentDrawer } from '../src/features/mission/GlobalSuperAgentDrawer'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { MulticaCommentComposer } from '../src/features/mission/MulticaActivityFeed'
import { ContentEditor } from '../src/vendor/multica/product/shims/editor'
import { flushGlobalFocus, focusGlobalComposer, requestGlobalDispatch, restoreGlobalDispatchFocus } from '../src/features/mission/globalDispatch'

const materialsCss = readFileSync(new URL('../src/styles/materials.css', import.meta.url), 'utf8')
const priorityCss = readFileSync(new URL('../src/features/mission/priority.css', import.meta.url), 'utf8')
const drawerSource = readFileSync(new URL('../src/features/mission/GlobalSuperAgentDrawer.tsx', import.meta.url), 'utf8')
const modalSource = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const editorSource = readFileSync(new URL('../src/vendor/multica/product/shims/editor/index.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}

afterEach(() => {
  vi.restoreAllMocks()
  document.body.children.length = 0
  document.activeElement = null
})

describe('D30 · single continuous focus ring & no square inner outline', () => {
  it('paints a non-occupying 2px ring on the rounded shell and drops the 3px halo / left stripe', () => {
    expect(materialsCss).toMatch(/:root \[data-mc="global-super-agent-drawer"\] \[data-mc="comment-composer"\]:has\(\[data-mc="comment-composer-input"\]:focus\) \{[^}]*box-shadow: 0 0 0 2px var\(--p2-ring/)
    expect(materialsCss).toMatch(/\.native-chat-composer-card:has\(textarea\[data-native-chat-composer-input\]:focus\) \{[^}]*box-shadow: 0 0 0 2px var\(--p2-ring/)
    expect(materialsCss).not.toContain('0 0 0 3px color-mix(in srgb, var(--p2-ring) 12%')
    expect(materialsCss).not.toContain('inset 2px 0 var(--p2-ring)')
    expect(materialsCss).not.toMatch(/button[^,{]*:focus-visible\s*\{[^}]*outline:\s*(none|0)/)
  })

  it('removes the inner rectangular outline only from composer textareas', () => {
    expect(materialsCss).toMatch(/\[data-mc="global-super-agent-drawer"\] textarea\[data-mc="comment-composer-input"\]:is\(:focus, :focus-visible\)[^{]*\{[^}]*outline: none/)
    expect(materialsCss).toMatch(/textarea\[data-native-chat-composer-input\]:is\(:focus, :focus-visible\)[^{]*\{[^}]*outline: none/)
    expect(editorSource).not.toContain('outline-none focus-visible')
  })

  it('keeps one pre-paint textarea measurement and a single-line minimum / height cap', () => {
    expect(editorSource).toContain('useLayoutEffect(() => {')
    expect(editorSource).not.toMatch(/useEffect\(\(\) => autogrow/)
    expect(editorSource).toContain('if (measured.current === value) return')
    expect(materialsCss).toMatch(/textarea\[data-mc="comment-composer-input"\] \{[^}]*min-height: 1\.625em;[^}]*max-height: clamp\(44px, 20dvh, 164px\);[^}]*overflow-y: auto/)
  })
})

describe('D30 · focus, seed and scroll contract', () => {
  it('requestGlobalDispatch(seed) fills the draft and focuses once with preventScroll without moving height/scroll', async () => {
    const drawer = await mount(<GlobalSuperAgentDrawer state={INITIAL_STATE} onSend={async () => undefined} onClose={() => undefined} />)
    try {
      const opener = document.body.appendChild(document.createElement('button'))
      const openerFocus = vi.fn()
      opener.focus = openerFocus
      document.activeElement = opener
      const area = drawer.host.querySelector('[data-mc="comment-composer-input"]') as unknown as HTMLTextAreaElement
      const shell = drawer.host.querySelector('[data-mc="comment-composer"]') as unknown as HTMLElement
      const host = drawer.host as unknown as { scrollTop: number }
      const focusCalls: Array<FocusOptions | undefined> = []
      area.focus = ((options?: FocusOptions) => { focusCalls.push(options); document.activeElement = area as never }) as never
      const heightBefore = shell.style.height
      host.scrollTop = 42
      await act(async () => { requestGlobalDispatch('种子内容') })
      expect(area.value).toBe('种子内容')
      expect(focusCalls).toEqual([{ preventScroll: true }])
      expect(shell.style.height).toBe(heightBefore)
      expect(host.scrollTop).toBe(42)
    } finally {
      drawer.unmount()
    }
  })

  it('restores focus to the opener with preventScroll only while the drawer still owns focus', () => {
    const opener = document.body.appendChild(document.createElement('button'))
    const openerFocus = vi.fn()
    opener.focus = openerFocus
    document.activeElement = opener
    focusGlobalComposer()
    const drawer = document.body.appendChild(document.createElement('div'))
    const inside = drawer.appendChild(document.createElement('textarea'))
    document.activeElement = inside
    restoreGlobalDispatchFocus(drawer as unknown as Element)
    expect(openerFocus).toHaveBeenCalledWith({ preventScroll: true })
    // An outside focus target must never be pulled back.
    document.activeElement = opener
    focusGlobalComposer()
    document.activeElement = document.body.appendChild(document.createElement('button'))
    restoreGlobalDispatchFocus(drawer as unknown as Element)
    expect(openerFocus).toHaveBeenCalledTimes(1)
    flushGlobalFocus()
  })

  it('closing the drawer returns focus to the trigger with preventScroll', async () => {
    const onClose = vi.fn()
    const drawer = await mount(<GlobalSuperAgentDrawer state={INITIAL_STATE} onSend={async () => undefined} onClose={onClose} />)
    try {
      const opener = document.body.appendChild(document.createElement('button'))
      const openerFocus = vi.fn()
      opener.focus = openerFocus
      document.activeElement = opener
      const area = drawer.host.querySelector('[data-mc="comment-composer-input"]') as unknown as HTMLTextAreaElement
      area.focus = (() => { document.activeElement = area as never }) as never
      await act(async () => { requestGlobalDispatch() })
      const close = drawer.host.querySelector('button[aria-label="关闭"]')!
      await fire(close, 'click')
      expect(onClose).toHaveBeenCalledTimes(1)
      expect(openerFocus).toHaveBeenCalledWith({ preventScroll: true })
    } finally {
      drawer.unmount()
    }
  })

  it('applySeed only writes the value; focus comes from the dispatch queue', () => {
    const start = drawerSource.indexOf('const applySeed')
    const end = drawerSource.indexOf('useEffect(() => subscribeGlobalSeed')
    expect(start).toBeGreaterThan(-1)
    expect(end).toBeGreaterThan(start)
    expect(drawerSource.slice(start, end)).not.toContain('.focus(')
  })
})

describe('D30 · editor shim: long draft, IME and disabled', () => {
  it('coalesces repeated height measurements before paint', async () => {
    let updates = 0
    function Harness() {
      const [value, setValue] = useState('')
      return <ContentEditor value={value} onUpdate={(next: string) => { updates += 1; setValue(next) }} onSubmit={() => undefined} placeholder="输入" />
    }
    const { host, unmount } = await mount(<Harness />)
    try {
      const area = host.querySelector('textarea')!
      let reads = 0
      Object.defineProperty(area, 'scrollHeight', { configurable: true, get: () => { reads += 1; return 120 } })
      area.style.height = ''
      await type(area, '长草稿\n'.repeat(50))
      expect(updates).toBe(1)
      expect(reads).toBe(1)
      expect(area.style.height).toBe('120px')
      expect(area.value.split('\n').length).toBe(51)
    } finally {
      unmount()
    }
  })

  it('never submits during IME composition, keyCode 229, key repeat or disabled state', async () => {
    const onSubmit = vi.fn()
    const onUpdate = vi.fn()
    const { host, unmount } = await mount(<ContentEditor value="" onUpdate={onUpdate} onSubmit={onSubmit} disabled placeholder="输入" />)
    try {
      const area = host.querySelector('textarea')!
      expect(area.attributes.has('disabled')).toBe(true)
      await fire(area, 'keydown', { key: 'Enter' })
      expect(onSubmit).not.toHaveBeenCalled()
    } finally {
      unmount()
    }
    const enabled = await mount(<ContentEditor value="" onUpdate={onUpdate} onSubmit={onSubmit} placeholder="输入" />)
    try {
      const area = enabled.host.querySelector('textarea')!
      await fire(area, 'compositionstart')
      await fire(area, 'keydown', { key: 'Enter' })
      await fire(area, 'compositionend')
      await fire(area, 'keydown', { key: 'Enter', keyCode: 229 })
      await fire(area, 'keydown', { key: 'Enter', repeat: true })
      expect(onSubmit).not.toHaveBeenCalled()
      await fire(area, 'keydown', { key: 'Enter' })
      expect(onSubmit).toHaveBeenCalledTimes(1)
    } finally {
      enabled.unmount()
    }
  })

  it('marks the donor composer disabled and blocks submit while offline/busy', async () => {
    const onSubmit = vi.fn(async () => 'msg')
    const { host, rerender, unmount } = await mount(<MulticaCommentComposer issueId="d30-disabled" onSubmit={onSubmit} disabled />)
    try {
      const area = host.querySelector('[data-mc="comment-composer-input"]')!
      expect(area.attributes.has('disabled')).toBe(true)
      await rerender(<MulticaCommentComposer issueId="d30-disabled" onSubmit={onSubmit} disabled={false} />)
      expect(area.attributes.has('disabled')).toBe(false)
    } finally {
      unmount()
    }
  })
})

describe('D30 · priority picker capability & accessibility', () => {
  it('keeps one native select with full name, value, options and pill reuse', () => {
    const html = renderToStaticMarkup(<PriorityPicker automatic pill data-kernel-pill="priority" label="本次任务优先级" value={1} onChange={() => undefined} />)
    expect(html.match(/<select/g)).toHaveLength(1)
    expect(html.match(/<option/g)).toHaveLength(5)
    expect(html).toContain('aria-label="本次任务优先级"')
    expect(html).toContain('data-kernel-pill="priority"')
    expect(html).toContain('priority-field--pill mission-peek__pill')
    expect(html).toContain('value="1" selected=""')
    expect(html).not.toContain('role="listbox"')
    expect(materialsCss).not.toContain('role="listbox"')
    expect(modalSource).toContain('<PriorityPicker pill data-kernel-pill="priority"')
    expect(modalSource).toContain('transport.setTaskPriority(item.id, priority, uid(\'cmd\'))')
    expect(modalSource).not.toContain('aria-haspopup="listbox"')
  })

  it('disables and marks busy state without inventing a second menu', () => {
    const disabled = renderToStaticMarkup(<PriorityPicker label="调整优先级：x" value={2} disabled onChange={() => undefined} />)
    expect(disabled).toContain('disabled=""')
    expect(disabled).toContain('data-disabled="true"')
    const busy = renderToStaticMarkup(<PriorityPicker label="调整优先级：x" value={2} busy onChange={() => undefined} />)
    expect(busy).toContain('disabled=""')
    expect(busy).toContain('aria-busy="true"')
    expect(busy).toContain('data-busy="true"')
    expect(busy.match(/<select/g)).toHaveLength(1)
  })

  it('reports numeric changes from the native select', async () => {
    const onChange = vi.fn()
    const { host, unmount } = await mount(<PriorityPicker automatic label="本次任务优先级" value={2} onChange={onChange} />)
    try {
      const select = host.querySelector('select')!
      select.value = '1'
      await fire(select, 'change')
      expect(onChange).toHaveBeenLastCalledWith(1)
      select.value = ''
      await fire(select, 'change')
      expect(onChange).toHaveBeenLastCalledWith(undefined)
    } finally {
      unmount()
    }
  })

  it('themes ::picker(select) only for fine pointers with base-select support; coarse/unsupported stay system', () => {
    expect(priorityCss).toContain('@media (pointer: fine) and (hover: hover)')
    expect(priorityCss).toContain('@supports (appearance: base-select)')
    expect(priorityCss).toContain('select::picker(select)')
    for (const token of ['--p2-floating', '--p2-surface', '--p2-border', '--p2-popup-shadow', '--p2-blur', '--p2-hover', '--p2-selected', '--p2-muted']) {
      expect(priorityCss).toContain(token)
    }
    expect(priorityCss).not.toMatch(/color-scheme\s*:/)
    expect(priorityCss).toMatch(/\.priority-field:has\(select:focus-visible\) \{[^}]*inset 0 0 0 2px var\(--p2-ring/)
    expect(priorityCss).toContain('.priority-field select:focus-visible { outline: none; }')
    expect(priorityCss).toMatch(/@media \(max-width: 767px\), \(pointer: coarse\) \{\s*\.priority-field \{ height: 44px; min-width: 44px; \}\s*\.priority-field\.mission-peek__pill \{ height: auto; min-height: 44px; \}/)
  })
})

describe('D30 · dialog semantics, sources and reduced motion', () => {
  it('uses aria-labelledby, a named close button, and traps focus only in the real modal', () => {
    const modal = renderToStaticMarkup(<MissionTaskModal
      item={item()} connected onClose={() => undefined}
      onContinue={async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false })}
      transport={new KernelTransport('/api/v1')} tasks={[]} preferences={{}} activeTurnId={null} activeTurnStatus={null}
      dispatchedTurnId={null} onConfigureModel={() => undefined}
    />)
    expect(modal).toContain('role="dialog"')
    expect(modal).toContain('aria-modal="true"')
    expect(modal).toContain('aria-labelledby="mission-task-modal-title"')
    expect(modal).toContain('id="mission-task-modal-title"')
    expect(modal).toContain('aria-label="关闭"')
    const peek = renderToStaticMarkup(<MissionTaskModal
      variant="peek" item={item()} gates={[]} connected onClose={() => undefined}
      onContinue={async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false })}
      transport={new KernelTransport('/api/v1')} tasks={[]} preferences={{}} activeTurnId={null} activeTurnStatus={null}
      dispatchedTurnId={null} onConfigureModel={() => undefined} onRunAction={() => undefined}
    />)
    expect(peek).toContain('aria-modal="false"')
    expect(peek).toContain('aria-labelledby="mission-peek-title"')
    expect(peek).toContain('id="mission-peek-title"')
    expect(peek).toContain('aria-label="关闭"')
    expect(modalSource).toContain("if (event.key !== 'Tab' || isPeek) return")
    expect(modalSource).toContain('if (!isPeek) closeRef.current?.focus({ preventScroll: true })')
    expect(drawerSource).toContain('role="dialog" aria-modal="false" aria-labelledby="global-super-agent-title"')
    expect(drawerSource).toContain('id="global-super-agent-title"')
  })

  it('unifies inputs/dialogs with semantic material tokens and scrolls narrow-screen bodies', () => {
    expect(materialsCss).toContain('background: var(--p2-surface);')
    expect(materialsCss).toContain('border-color: var(--p2-border);')
    expect(materialsCss).toContain('box-shadow: var(--p2-popup-shadow);')
    expect(materialsCss).toContain('background: var(--p2-floating);')
    expect(materialsCss).toContain('-webkit-backdrop-filter: var(--p2-blur);')
    expect(materialsCss).toContain('color: var(--p2-danger);')
    expect(materialsCss).toContain('cursor: not-allowed;')
    expect(materialsCss).toMatch(/@media \(max-width: 767px\), \(pointer: coarse\) \{[\s\S]*\.mission-modal-body, \.settings-dialog__content\) \{[^}]*overflow-y: auto;[^}]*overscroll-behavior: contain;/)
    expect(materialsCss).toContain('padding-bottom: calc(8px + env(safe-area-inset-bottom, 0px));')
    expect(materialsCss).not.toMatch(/var\(--p2-surface,\s*#/)
  })

  it('turns transitions/animations off under prefers-reduced-motion', () => {
    expect(materialsCss).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[\s\S]*animation: none !important;[\s\S]*transition: none !important;/)
    expect(priorityCss).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[^}]*transition: none;/)
    expect(modalSource).toContain('useReduceMotion()')
  })
})
