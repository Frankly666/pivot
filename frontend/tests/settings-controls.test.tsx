import { describe, expect, it, vi } from 'vitest'
import { useState } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { document, fire, mount } from './interactionHarness'
import { AppearanceSelect } from '../src/features/settings/appearanceControls'
import { SegmentedToggle } from '../src/features/settings/SegmentedToggle'
import SettingsPage from '../src/features/settings/SettingsModal'
import { INITIAL_STATE } from '../src/lib/store'

const options = [{ value: 'one', label: 'First' }, { value: 'two', label: 'Second' }]

describe('settings selection controls', () => {
  it('previews by keyboard, commits on click and restores focus without writing on Escape', async () => {
    Object.assign(window, { innerWidth: 390, innerHeight: 844 })
    const change = vi.fn()
    const { host, unmount } = await mount(
      <AppearanceSelect ariaLabel="test" value="one" options={options} onChange={change} />,
    )
    const trigger = host.querySelector('button')!
    await fire(trigger, 'keydown', { key: 'ArrowDown' })
    const rows = host.querySelectorAll('[role="option"]')
    expect(document.activeElement).toBe(rows[0])
    await fire(rows[0], 'keydown', { key: 'End' })
    expect(document.activeElement).toBe(rows[1])
    expect(String(rows[0].getAttribute('aria-selected'))).toBe('true')
    const escape = await fire(rows[1], 'keydown', { key: 'Escape' })
    expect(escape.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(trigger)
    expect(change).not.toHaveBeenCalled()
    await fire(trigger, 'click')
    await fire(host.querySelectorAll('[role="option"]')[1], 'click')
    expect(change.mock.calls).toEqual([['two']])
    expect(String(trigger.getAttribute('aria-expanded'))).toBe('false')
    await unmount()
  })

  it('uses a single tab stop and wraps in radio groups', async () => {
    function Group() {
      const [value, setValue] = useState('a')
      return <SegmentedToggle ariaLabel="模式" value={value} onChange={setValue}
        options={[[ 'a', '浅色' ], [ 'b', '深色' ]]} />
    }
    const { host, unmount } = await mount(<Group />)
    const radios = host.querySelectorAll('[role="radio"]')
    await fire(radios[0], 'keydown', { key: 'ArrowLeft' })
    expect(document.activeElement === radios[1]).toBe(true)
    expect(radios.map(r => String(r.getAttribute('aria-checked')))).toEqual(['false', 'true'])
    expect(radios.map(r => String(r.getAttribute('tabindex')))).toEqual(['-1', '0'])
    await unmount()
  })

  it('keeps a saved model visible when the catalog is stale and never offers unverified entries', () => {
    const settings = {
      paused: false, model: 'vendor/saved', channels: [], ui_schema: [],
      model_catalog: {
        state: 'timeout' as const, checked_at: null, message: '',
        models: [{ id: 'vendor/not-verified', max_input_tokens: 12, image_input: false }],
      },
      model_console: { state: 'blocked' as const, embed_url: null, open_url: null, message: '' },
    }
    const html = renderToStaticMarkup(<SettingsPage view={{ ...INITIAL_STATE, settings }}
      theme="light-frost" dispatch={{} as never} initialPane="executors" onClose={() => undefined} />)
    expect(html).toContain('vendor/saved')
    expect(html).not.toContain('vendor/not-verified')
    expect(html).toContain('模型目录刷新超时')
    expect(html).toMatch(/aria-label="主脑模型"[^>]*disabled/)
    expect(html).toContain('aria-label="刷新模型目录"')
  })
})
