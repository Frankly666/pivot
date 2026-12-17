import { expect, it, vi } from 'vitest'
import { el, fire, mount } from './interactionHarness'

const { AppRail } = await import('../src/features/shell/MulticaChrome')
const { SourceUpdateAction } = await import('../src/features/shell/SourceUpdateAction')
const { KernelTransport } = await import('../src/lib/transport')

const installed = '1'.repeat(40), target = '2'.repeat(40)
const available = { state: 'available', version: '1.1.0', installed_commit: installed, phase: 'idle', update_enabled: true }
const current = { ...available, state: 'current', installed_commit: target }
const preview = { instance_id: 'local', current_tag: 'v1.0.0', current_commit: installed, target_tag: 'v1.1.0', target_commit: target, notes: '<b>升级说明</b>', risk: 'non_breaking' }
const ticket = { id: 'X'.repeat(43), state: 'awaiting_confirmation', update_started: false, expires_in: 60, preview }
const accepted = { state: 'accepted', update_started: true }
const button = '[data-source-update]'
const confirm = '[data-source-update-confirm]'

async function rail(...results: unknown[]) {
  const transport = new KernelTransport()
  const request = vi.spyOn(transport, 'sourceUpdate').mockResolvedValue(available)
  for (const result of results) {
    if (result instanceof Error) request.mockRejectedValueOnce(result)
    else request.mockResolvedValueOnce(result)
  }
  const reload = vi.fn()
  const { host, unmount } = await mount(el('div', null, el(AppRail, {}), el(SourceUpdateAction, { transport, reload })))
  const click = (selector: string) => fire(host.querySelector(selector)!, 'click')
  return { host, unmount, click, request, reload }
}

it('opts in only for a verified, enabled update; viewing and cancelling never confirm', async () => {
  for (const status of [{ state: 'disabled' }, { ...available, update_enabled: false }, { ...available, installed_commit: 'short' }, current]) {
    const { host, unmount } = await rail(status)
    try { expect(host.querySelector(button)).toBeNull() } finally { unmount() }
  }
  const { host, click, unmount, request } = await rail(available, ticket)
  try {
    await click(button)
    expect(host.querySelector('dialog')!.textContent).toContain(preview.notes)
    expect(host.querySelector('b')).toBeNull()
    expect(host.querySelector(confirm)!.textContent).toBe('确认更新')
    await click('[data-source-update-cancel]')
    expect(host.querySelector('dialog')).toBeNull()
    expect(request.mock.calls).toEqual([['status'], ['prepare']])
  } finally { unmount() }
})

it('requires a distinct acknowledgement for a reversible breaking change and reloads only upon the running SHA', async () => {
  const breaking = { ...ticket, preview: { ...preview, risk: 'breaking_reversible' } }
  const { host, click, request, reload, unmount } = await rail(available, breaking, accepted, current)
  try {
    await click(button)
    expect(host.querySelector(confirm)!.textContent).toBe('我了解风险，确认更新')
    expect(host.querySelector(confirm)!.className).toContain('is-warning')
    expect(reload).not.toHaveBeenCalled()
    await click(confirm)
    expect(request.mock.calls).toEqual([['status'], ['prepare'], ['confirm', { id: ticket.id, acknowledge_breaking: true }], ['status']])
    expect(reload).toHaveBeenCalledTimes(1)
  } finally { unmount() }
})

it.each([
  ['stale tag', { ...preview, target_tag: 'v1.1.1' }],
  ['wrong instance commit', { ...preview, current_commit: target }],
  ['unrecognized risk', { ...preview, risk: 'irreversible' }],
  ['unavailable notes', { ...preview, notes: '' }],
])('does not offer confirmation for %s', async (_, invalid) => {
  const { host, click, request, unmount } = await rail(available, { ...ticket, preview: invalid })
  try {
    await click(button)
    expect(host.querySelector(confirm)).toBeNull()
    expect(request.mock.calls).toEqual([['status'], ['prepare']])
  } finally { unmount() }
})

it.each([
  ['dry run', { state: 'verified', update_started: false }, current],
  ['wrong SHA', accepted, { ...current, installed_commit: installed }],
  ['not yet switched', accepted, { ...current, phase: 'switching' }],
  ['switch failed', accepted, { ...available, phase: 'failed' }],
  ['lost confirmation', new Error('private details'), available],
])('never assumes success or replays consent on %s', async (_, result, status) => {
  const { host, click, request, reload, unmount } = await rail(available, ticket, result, status)
  try {
    await click(button)
    await click(confirm)
    expect(request.mock.calls.filter(([action]) => action === 'confirm')).toEqual([['confirm', { id: ticket.id }]])
    expect(host.textContent).not.toContain('private details')
    expect(reload).not.toHaveBeenCalled()
  } finally { unmount() }
})

it('uses only same-origin no-store endpoints and requires a 202 confirmation', async () => {
  const transport = new KernelTransport('/pivot2/api/v1')
  const fetch = vi.fn().mockResolvedValue({ status: 200, json: () => Promise.resolve(accepted) })
  vi.stubGlobal('fetch', fetch)
  try {
    await transport.sourceUpdate('status')
    await transport.sourceUpdate('prepare')
    await expect(transport.sourceUpdate('confirm', { id: ticket.id })).rejects.toMatchObject({ status: 200 })
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/pivot2/api/v1/user/release-status', '/pivot2/api/v1/user/source-update/prepare', '/pivot2/api/v1/user/source-update/confirm'])
    for (const [, init] of fetch.mock.calls) expect(init).toMatchObject({ mode: 'same-origin', credentials: 'same-origin', redirect: 'error', cache: 'no-store' })
    expect(fetch.mock.calls[1][1]).toMatchObject({ method: 'POST', body: '{}' })
    expect(fetch.mock.calls[2][1]).toMatchObject({ method: 'POST', body: JSON.stringify({ id: ticket.id }) })
  } finally { vi.unstubAllGlobals() }
})
