import { describe, expect, it, vi } from 'vitest'
import { useState } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { document, fire, mount, type } from './interactionHarness'
import { AppearanceSelect } from '../src/features/settings/appearanceControls'
import { buildModelOptions } from '../src/features/settings/modelOptionGroups'
import { SegmentedToggle } from '../src/features/settings/SegmentedToggle'
import SettingsPage from '../src/features/settings/SettingsModal'
import { AgentRow } from '../src/features/settings/AgentRow'
import { KernelTransport } from '../src/lib/transport'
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
      theme="light" dispatch={{} as never} initialPane="executors" onClose={() => undefined} />)
    expect(html).toContain('vendor/saved')
    expect(html).not.toContain('vendor/not-verified')
    expect(html).toContain('模型目录刷新超时')
    expect(html).toMatch(/aria-label="主脑模型"[^>]*disabled/)
    expect(html).toContain('aria-label="刷新模型目录"')
  })

  it('groups models by vendor, searches inside AppearanceSelect, and clears query before closing on Escape', async () => {
    const opts = buildModelOptions(['workbuddy/hy4std', 'auto/gpt-5.6-terra', 'volcengine/ark-code-latest'])
    expect(opts.map(o => [o.group, o.label, o.hint])).toEqual([
      ['WorkBuddy', 'hy4std', undefined],
      ['Auto', 'gpt-5.6-terra', undefined],
      ['Volcengine', 'ark-code-latest', undefined],
    ])
    const prevGetSelection = (window as { getSelection?: unknown }).getSelection
    ;(window as { getSelection?: () => unknown }).getSelection = () => ({
      anchorNode: null, anchorOffset: 0, focusNode: null, focusOffset: 0,
    })
    const change = vi.fn()
    const { host, unmount } = await mount(
      <AppearanceSelect ariaLabel="主脑模型" value="workbuddy/hy4std" options={opts} searchable onChange={change} />,
    )
    try {
      const trigger = host.querySelector('button')!
      expect(trigger.textContent).toBe('hy4std')
      await fire(trigger, 'click')
      const input = host.querySelector('.select-search__input')!
      await type(input, 'terra')
      const items = host.querySelectorAll('[role="option"]')
      expect(items).toHaveLength(1)
      expect(items[0]!.textContent).toContain('gpt-5.6-terra')
      await fire(input, 'keydown', { key: 'Escape' })
      expect(input.value).toBe('')
      expect(host.querySelectorAll('[role="option"]')).toHaveLength(3)
      await type(input, 'ark')
      await fire(input, 'keydown', { key: 'Enter' })
      expect(change).toHaveBeenCalledWith('volcengine/ark-code-latest')
    } finally {
      ;(window as { getSelection?: unknown }).getSelection = prevGetSelection
      await unmount()
    }
  })

  it('hides misleading 已安装 label on locally detected unadapted tools', () => {
    const html = renderToStaticMarkup(
      <AgentRow
        id="codex"
        initial={{
          model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash',
          allowed_access: ['readonly'], max_concurrent: 1, timeout_s: 900,
          effort: 'low', heartbeat_interval_s: 5, enabled: true, updated_at: '2026-12-21T00:00:00Z',
        }}
        models={['workbuddy/hy4std']}
        transport={new KernelTransport()}
        connected
        open={false}
        onlineNodes={0}
        detection={{ status: '已安装', adapter: false, remote: false, installed: true }}
        onToggle={() => undefined}
        onOpenDailyConfig={() => undefined}
      />,
    )
    expect(html).not.toContain('已安装')
    expect(html).not.toContain('一键配置')
    expect(html).toContain('待适配')
  })
})
