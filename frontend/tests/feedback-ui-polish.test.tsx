/** D30 · input / dialog polish: one focus ring, no scroll jump, themed priority picker. */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { document, fire, mount } from './interactionHarness'
import { PriorityPicker } from '../src/features/mission/PriorityPicker'
import { flushGlobalFocus, focusGlobalComposer, restoreGlobalDispatchFocus } from '../src/features/mission/globalDispatch'

const materialsCss = readFileSync(new URL('../src/styles/materials.css', import.meta.url), 'utf8')
const priorityCss = readFileSync(new URL('../src/features/mission/priority.css', import.meta.url), 'utf8')

afterEach(() => {
  vi.restoreAllMocks()
  document.body.children.length = 0
  document.activeElement = null
})

describe('D30 · single continuous focus ring & no square inner outline', () => {
  it('paints a refined hairline focus edge on the rounded shell and drops the thick halo / left stripe', () => {
    expect(materialsCss).toMatch(/:root \[data-mc="global-super-agent-drawer"\] \[data-mc="comment-composer"\]:has\(\[data-mc="comment-composer-input"\]:focus\) \{[^}]*border-color: var\(--p2-focus-edge/)
    expect(materialsCss).toMatch(/\.native-chat-composer-card:has\(textarea\[data-native-chat-composer-input\]:focus\) \{[^}]*border-color: var\(--p2-focus-edge/)
    expect(materialsCss).not.toContain('box-shadow: 0 0 0 2px var(--p2-ring')
    expect(materialsCss).not.toContain('0 0 0 3px color-mix(in srgb, var(--p2-ring) 12%')
    expect(materialsCss).not.toContain('inset 2px 0 var(--p2-ring)')
    expect(materialsCss).not.toMatch(/button[^,{]*:focus-visible\s*\{[^}]*outline:\s*(none|0)/)
  })

  it('removes the inner rectangular outline only from composer textareas', () => {
    expect(materialsCss).toMatch(/\[data-mc="global-super-agent-drawer"\] textarea\[data-mc="comment-composer-input"\]:is\(:focus, :focus-visible\)[^{]*\{[^}]*outline: none/)
    expect(materialsCss).toMatch(/textarea\[data-native-chat-composer-input\]:is\(:focus, :focus-visible\)[^{]*\{[^}]*outline: none/)
  })

  it('keeps a single-line minimum and height cap on composer textareas', () => {
    expect(materialsCss).toMatch(/textarea\[data-mc="comment-composer-input"\] \{[^}]*min-height: 1\.625em;[^}]*max-height: clamp\(44px, 20dvh, 164px\);[^}]*overflow-y: auto/)
  })
})

describe('D30 · focus, seed and scroll contract', () => {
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
    for (const token of ['--p2-floating', '--p2-surface', '--p2-border', '--p2-popup-shadow', '--p2-hover', '--p2-selected', '--p2-muted']) {
      expect(priorityCss).toContain(token)
    }
    expect(priorityCss).not.toMatch(/color-scheme\s*:/)
    expect(priorityCss).toMatch(/\.priority-field:has\(select:focus-visible\) \{[^}]*inset 0 0 0 2px var\(--p2-ring/)
    expect(priorityCss).toContain('.priority-field select:focus-visible { outline: none; }')
    expect(priorityCss).toMatch(/@media \(max-width: 767px\), \(pointer: coarse\) \{\s*\.priority-field \{ height: 44px; min-width: 44px; \}\s*\.priority-field\.mission-peek__pill \{ height: auto; min-height: 44px; \}/)
  })
})

describe('D30 · dialog semantics, sources and reduced motion', () => {
  it('unifies inputs/dialogs with semantic material tokens and scrolls narrow-screen bodies', () => {
    expect(materialsCss).toContain('background: var(--p2-surface);')
    expect(materialsCss).toContain('border-color: var(--p2-border);')
    expect(materialsCss).toContain('box-shadow: var(--p2-popup-shadow);')
    expect(materialsCss).toContain('background: var(--p2-floating);')
    const disallowedFilter = ['backdrop', '-filter'].join('')
    expect(materialsCss).not.toMatch(new RegExp(`(?:-webkit-)?${disallowedFilter}\\s*:`))
    expect(materialsCss).toContain('color: var(--p2-danger);')
    expect(materialsCss).toContain('cursor: not-allowed;')
    expect(materialsCss).toMatch(/@media \(max-width: 767px\), \(pointer: coarse\) \{[\s\S]*\.mission-modal-body, \.settings-dialog__content\) \{[^}]*overflow-y: auto;[^}]*overscroll-behavior: contain;/)
    expect(materialsCss).toContain('padding-bottom: calc(8px + env(safe-area-inset-bottom, 0px));')
    expect(materialsCss).not.toMatch(/var\(--p2-surface,\s*#/)
  })

  it('turns transitions/animations off under prefers-reduced-motion', () => {
    expect(materialsCss).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[\s\S]*animation: none !important;[\s\S]*transition: none !important;/)
    expect(priorityCss).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[^}]*transition: none;/)
  })
})
