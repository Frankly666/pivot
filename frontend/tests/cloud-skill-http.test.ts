import { createHash } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { KernelTransport, cloudSha256 } from '../src/lib/transport'

const CHINESE_ONLY = '---\r\nname: 每周核对\r\ndescription: 核对原文依据\r\n---\r\n逐条核对原文。\r\n'
const nodeDigest = (text: string) => createHash('sha256').update(text, 'utf8').digest('hex')

function setCloudHttpDocument() {
  vi.stubGlobal('document', {
    querySelector: (selector: string) =>
      selector === 'meta[name="pivot-cloud"][content="1"]'
      || selector === 'meta[name="pivot-intranet-http"][content="1"]' ? {} : null,
  })
}

function previewFetcher() {
  const bodies: Array<Record<string, unknown>> = []
  const fetcher = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>
    bodies.push(body)
    const spec = body.spec as { content: string }
    return Response.json({
      state: 'preview', id: 'P'.repeat(32), sha256: 'a'.repeat(64),
      draft: {
        kind: 'skill', name: body.name, spec: { content: spec.content },
        enabled: false, auto_attach: false, access_tier: 'readonly',
      },
    })
  })
  vi.stubGlobal('fetch', fetcher)
  return { fetcher, bodies }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('HTTP cloud skill naming and digest', () => {
  it('matches Node crypto for raw UTF-8 bytes including boundaries, CRLF, Chinese and emoji', () => {
    const samples = [
      '', 'abc', '中文技能：核对原文', 'emoji 🧭🔐', 'line\r\nline\r\n',
      'a'.repeat(55), 'a'.repeat(56), 'a'.repeat(64), '中'.repeat(19) + 'ab',
      'a'.repeat(55) + '中', 'a'.repeat(56) + '中', 'a'.repeat(64) + '中',
    ]
    for (const text of samples) {
      const digest = cloudSha256(text)
      expect(digest).toMatch(/^[0-9a-f]{64}$/)
      expect(digest).toBe(nodeDigest(text))
    }
  })

  it('keeps an explicit slug unchanged even when the content name is Chinese', async () => {
    setCloudHttpDocument()
    const { bodies } = previewFetcher()
    const api = new KernelTransport()
    const source = { kind: 'skill' as const, content: CHINESE_ONLY, slug: 'explicit-check' }
    const row = await api.previewDraft(source, new AbortController().signal) as { slug: string; name: string }
    expect(bodies).toHaveLength(1)
    expect(bodies[0]).toEqual({
      kind: 'skill', name: 'explicit-check', spec: { content: CHINESE_ONLY },
    })
    expect(row.slug).toBe('explicit-check')
    expect(row.name).toBe('explicit-check')
  })

  it('derives a stable skill-<12hex> slug when no ASCII name or title exists', async () => {
    setCloudHttpDocument()
    const { bodies } = previewFetcher()
    const api = new KernelTransport()
    const signals = [new AbortController().signal, new AbortController().signal]
    const first = await api.previewDraft({ kind: 'skill', content: CHINESE_ONLY }, signals[0]!) as { slug: string }
    const second = await api.previewDraft({ kind: 'skill', content: CHINESE_ONLY }, signals[1]!) as { slug: string }
    const expected = 'skill-' + nodeDigest(CHINESE_ONLY).slice(0, 12)
    expect(first.slug).toBe(expected)
    expect(second.slug).toBe(expected)
    expect(bodies.map(body => body.name)).toEqual([expected, expected])
    expect(bodies[0]!.spec).toEqual({ content: CHINESE_ONLY })
  })

  it('previews Chinese skills even when crypto.subtle is missing on a plain HTTP page', async () => {
    setCloudHttpDocument()
    vi.stubGlobal('crypto', {
      randomUUID: () => '12345678-1234-4123-8123-123456789abc',
    })
    expect((globalThis.crypto as { subtle?: unknown }).subtle).toBeUndefined()
    const { bodies } = previewFetcher()
    const api = new KernelTransport()
    const row = await api.previewDraft({ kind: 'skill', content: CHINESE_ONLY }, new AbortController().signal) as {
      slug: string
    }
    const expected = 'skill-' + nodeDigest(CHINESE_ONLY).slice(0, 12)
    expect(bodies).toHaveLength(1)
    expect(bodies[0]!.name).toBe(expected)
    expect(row.slug).toBe(expected)
  })
})
