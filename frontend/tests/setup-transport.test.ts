import { afterEach, expect, it, vi } from 'vitest'
import { cloudStatus, requestCloudSetup, requestOwnerAccess, requestRelease } from '../src/lib/transport'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

it('keeps owner access and cloud verification in their own intent domains', async () => {
  const send = vi.fn(async (_url: string, _init: RequestInit) => new Response('{}'))
  vi.stubGlobal('fetch', send)
  const verify = { model: 'example/model', confirm: 'test-and-select' }
  await requestOwnerAccess({ action: 'sign-out' })
  await requestCloudSetup('verify', verify)
  await requestCloudSetup('verify', verify)
  expect(send.mock.calls[0]).toEqual(['/pivot2/access', expect.objectContaining({
    method: 'POST', cache: 'no-store', mode: 'same-origin', redirect: 'error',
    headers: { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'access' },
    body: '{"action":"sign-out"}',
  })])
  expect(send.mock.calls[1]).toEqual(['/pivot2/api/v1/user/cloud/verify', expect.objectContaining({
    method: 'POST', cache: 'no-store', mode: 'same-origin', credentials: 'same-origin', redirect: 'error',
    headers: { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'cloud', 'X-Command-Id': expect.any(String) },
    body: JSON.stringify(verify),
  })])
  expect(send.mock.calls[1][1].headers).not.toEqual(send.mock.calls[2][1].headers)
})

it('forwards cancellation to status reads and rejects a cross-origin release target before sending', async () => {
  const send = vi.fn(async (_url: string | URL, _init: RequestInit) => new Response('{}'))
  vi.stubGlobal('window', { location: new URL('http://localhost/pivot2/') })
  vi.stubGlobal('fetch', send)
  const abort = new AbortController()
  vi.stubEnv('VITE_PIVOT_API_BASE', 'https://example.invalid/api')
  expect(requestRelease(abort.signal, 'confirm')).toBeUndefined()
  expect(send).not.toHaveBeenCalled()
  vi.stubEnv('VITE_PIVOT_API_BASE', '/pivot2/api/v1')
  await cloudStatus('executor-status', abort.signal)
  await requestRelease(abort.signal)
  await requestRelease(abort.signal, 'check')
  expect(send.mock.calls.map(([url]) => new URL(url, window.location.href).pathname)).toEqual([
    '/pivot2/api/v1/user/cloud/executor-status', '/pivot2/api/v1/user/release-status',
    '/pivot2/api/v1/user/cloud/release/check',
  ])
  abort.abort()
  for (const [, init] of send.mock.calls) {
    expect(init).toMatchObject({ mode: 'same-origin', credentials: 'same-origin', cache: 'no-store' })
    expect(init.signal?.aborted).toBe(true)
  }
  expect(send.mock.calls[2][1]).toMatchObject({
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'cloud' }, body: '{}',
  })
})
