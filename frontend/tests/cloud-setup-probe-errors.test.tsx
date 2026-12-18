import { createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CloudSetup, probeFailureMessage } from '../src/features/settings/CloudSetup'
import { fire, mount } from './interactionHarness'

const FALLBACK = '未收到指定模型的完整兼容回复，请检查 Magpie 配置。'
const STATUS = {
  catalog_state: 'verified',
  models: ['acme/text.one'],
  selected: null,
  verified_at: null,
  worker: 'unavailable',
}

afterEach(() => vi.unstubAllGlobals())

it('maps only allowlisted 422 reason codes', () => {
  const expected: ReadonlyArray<readonly [string, RegExp]> = [
    ['timeout', /30 秒内未完成/],
    ['gateway_unavailable', /网关暂时不可用/],
    ['upstream_rejected', /凭据和额度/],
    ['not_event_stream', /流式文本响应/],
    ['too_large', /超出限制/],
    ['invalid_stream', /模型兼容性/],
    ['model_mismatch', /线路映射/],
    ['unsupported_content', /模型兼容性/],
    ['incomplete_answer', /模型兼容性/],
    ['answer_mismatch', /模型兼容性/],
  ]
  for (const [code, pattern] of expected) expect(probeFailureMessage(code)).toMatch(pattern)
  for (const detail of ['', 'unknown', 'constructor', '__proto__', '<img src=x onerror=alert(1)>',
                        { code: 'timeout' }, null]) {
    expect(probeFailureMessage(detail)).toBe(FALLBACK)
  }
})

async function verifyWith(response: Response) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).endsWith('/verify')) return response
    return new Response(JSON.stringify(STATUS), { status: 200 })
  }))
  const dispatch = { refreshModels: vi.fn(async () => undefined) }
  const { host, unmount } = await mount(createElement(CloudSetup, { dispatch }))
  try {
    const select = host.querySelector('select')!
    const setValue = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(select), 'value')!.set!
    setValue.call(select, 'acme/text.one')
    await fire(select, 'change')
    const verifyButton = host.querySelectorAll('button').find(node => node.textContent === '验证并使用')!
    await fire(verifyButton, 'click')
    return { host, unmount }
  } catch (error) {
    unmount()
    throw error
  }
}

describe('CloudSetup verification failure notice', () => {
  it('renders the fixed message for an allowlisted 422 code', async () => {
    const { host, unmount } = await verifyWith(new Response(
      JSON.stringify({ detail: 'timeout' }),
      { status: 422, headers: { 'Content-Type': 'application/json' } },
    ))
    try {
      expect(host.querySelector('[role="alert"]')?.textContent).toContain('30 秒内未完成')
    } finally {
      unmount()
    }
  })

  it('keeps unknown, malicious and malformed 422 details out of the page', async () => {
    const malicious = '<img src=x onerror=alert(1)> synthetic-secret-do-not-render'
    const first = await verifyWith(new Response(JSON.stringify({ detail: malicious }), { status: 422 }))
    try {
      expect(first.host.querySelector('[role="alert"]')?.textContent).toBe(FALLBACK)
      expect(first.host.textContent).not.toContain(malicious)
      expect(first.host.textContent).not.toContain('synthetic-secret-do-not-render')
    } finally {
      first.unmount()
    }

    const second = await verifyWith(new Response('{"detail":"raw-upstream-secret"', { status: 422 }))
    try {
      expect(second.host.querySelector('[role="alert"]')?.textContent).toBe(FALLBACK)
      expect(second.host.textContent).not.toContain('raw-upstream-secret')
    } finally {
      second.unmount()
    }
  })
})
