import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { KernelTransport, TransportError } from '../src/lib/transport'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import Capabilities from '../src/plugins/capabilities/Capabilities'
import { skillCommand } from '../src/plugins/capabilities/skillCommand'
import { checkedDraft, checkedLibrary, checkedPublication, MAX_SOURCE, readToolboxFile, requestError, researchTemplate, validateSource } from '../src/plugins/capabilities/toolboxInput'

const content = '---\r\nname: brief-check\r\ndescription: 核对摘要\r\n---\r\n逐条核对原文依据。\r\n'
const source = { kind: 'skill', content } as const
const draft = { ...source, slug: 'brief-check', name: '核对摘要', summary: '列出依据', sha256: 'c'.repeat(64) }
const url = 'https://docs.example.org/mcp'
function mcp(service: object) {
  return { kind: 'mcp' as const, content: JSON.stringify({ mcpServers: { docs: service } }) }
}
function file(text: string | Uint8Array, name = 'SKILL.md') {
  const bytes = typeof text === 'string' ? new TextEncoder().encode(text) : text
  return { name, size: bytes.length, arrayBuffer: async () => new Uint8Array(bytes).buffer }
}

afterEach(() => { vi.unstubAllGlobals() })

describe('explicit local skill command', () => {
  it('uses only the explicit suffix or a user-chosen template, never a substring match', () => {
    expect(skillCommand(' /skill ')).toBe('')
    expect(skillCommand('/沉淀技能\n 列出风险。')).toBe('列出风险。')
    expect(skillCommand('/skill 核实\n输出')).toBe('核实\n输出')
    for (const text of ['/', '介绍 /skill', '/skill.md', '请沉淀技能', '/skillset', '/skill/summary']) expect(skillCommand(text)).toBeNull()
  })

  it('replaces the send action, not the draft, attachment, or stop controls', () => {
    for (const scope of ['global', 'tsk_11']) {
      const drafts = createChatDrafts()
      const files = [{ title: '原附件.md', handle: 'preserve', size: 10, media_type: 'text/markdown' as const }]
      drafts.update(scope, { text: '/skill 核对', files })
      const output = renderToStaticMarkup(<OrcaComposer composer={{ drafts, scope, connected: true, transport: new KernelTransport() }}
        onSend={vi.fn()} working onStop={vi.fn()} />)
      expect(output).toContain('aria-label="沉淀为技能"')
      expect(output).toContain('aria-label="停止当前回合"')
      expect(output).not.toContain('aria-label="发送"')
      expect(output).not.toContain('data-toolbox-dialog')
      expect(drafts.read(scope)).toMatchObject({ text: '/skill 核对', files })
    }
    const caps = renderToStaticMarkup(<Capabilities />)
    expect(caps).toContain('导入技能或 MCP')
    expect(caps).toContain('私有草稿')
  })

  it('only reuses the audited built-in research recipe, not any same-named text', async () => {
    const content = readFileSync(new URL('../../plugins/research/skills/research/SKILL.md', import.meta.url), 'utf8')
    const row = { ...draft, content, slug: 'research--research', sha256: createHash('sha256').update(content).digest('hex'),
      source: 'builtin', executable: false, enabled: true, auto_attach: false, env_keys: [], requires: [], executors: [],
      category: 'builtin', access_tier: 'readonly' as const }
    expect(await researchTemplate([row])).toBe(content)
    for (const rows of [[], [row, row], [{ ...row, source: 'user' }], [{ ...row, content: content + ' changed' }]]) {
      await expect(researchTemplate(rows)).rejects.toThrow()
    }
  })
})

describe('toolbox input boundary', () => {
  it('preserves source bytes (including CRLF) after removing a UTF-8 BOM', async () => {
    expect(await readToolboxFile(file('\uFEFF' + content))).toEqual(source)
    expect(await readToolboxFile(file(mcp({ url }).content, 'server.json'))).toEqual(mcp({ url }))
    await expect(readToolboxFile(file(content, 'plugin.yaml'))).rejects.toThrow()
    await expect(readToolboxFile(file(content, 'bundle.zip'))).rejects.toThrow()
    await expect(readToolboxFile(file(Uint8Array.of(0xfe, 0xdf)))).rejects.toThrow()
    const arrayBuffer = vi.fn()
    await expect(readToolboxFile({ name: 'SKILL.md', size: MAX_SOURCE + 1, arrayBuffer })).rejects.toThrow()
    expect(arrayBuffer).not.toHaveBeenCalled()
  })

  it('rejects raw transcripts, unsupported front matter, HTML, secrets and oversized pasted text', () => {
    for (const raw of ['', 'apiVersion: pivot.plugin/v1', '[{"mcpServers":{}}]', '\u0000', 'x\u202E', 'user: 請求', '助手：日志', 'token=not-for-upload', '<img src="x">', '密钥：不要存',
      '---\nname: one\nname: two\n---\ntext', '---\nallowed-tools: all\n---\nbody', '---\nname: test\n---', '字'.repeat(6000)]) {
      expect(() => validateSource({ ...source, content: raw })).toThrow()
    }
    expect(() => validateSource({ ...source, name: 'cookie: hidden' })).toThrow()
    expect(() => validateSource({ ...source, slug: 'X' })).toThrow()
  })

  it('admits exactly one passive HTTPS declaration without command, headers, query, or duplicate fields', () => {
    expect(validateSource(mcp({ url, type: 'http' }))).toEqual(mcp({ url, type: 'http' }))
    for (const bad of [{ command: 'tool' }, { type: 'stdio', url }, { url, env: {} }, { url, headers: {} },
      ...['http://docs.example.org', url + '?x=1', url + '#top', 'https://localhost', 'https://127.0.0.1/mcp',
        'https://host.corp/mcp', 'https://docs.example.org:443/mcp', 'https://name@docs.example.org'].map(url => ({ url }))]) {
      expect(() => validateSource(mcp(bad))).toThrow()
    }
    for (const raw of ['{"mcpServers":{"docs":{"url":"https://first.example.org","url":"https://docs.example.org"}}}',
      '{"mcpServers":{"one":{},"two":{}}}', '{"url":"https://docs.example.org"}', '[]']) {
      expect(() => validateSource({ kind: 'mcp', content: raw })).toThrow()
    }
  })

  it('refuses substituted previews, hidden fields, or an unverified publication receipt', async () => {
    expect(checkedDraft(draft, source)).toEqual(draft)
    for (const change of [{ enabled: true }, { sha256: 'bad' }, { content: 'changed' }, { name: '另一条' }]) {
      expect(() => checkedDraft({ ...draft, ...change }, { ...source, name: draft.name })).toThrow()
    }
    const receipt = { slug: draft.slug, name: draft.name, sha256: createHash('sha256').update(content).digest('hex'),
      kind: 'skill', access_tier: 'readonly', executable: false, enabled: false, auto_attach: false }
    expect(await checkedPublication(receipt, draft)).toBe(true)
    for (const change of [{ enabled: true }, { auto_attach: true }, { executable: true }, { access_tier: 'worktree' }, { sha256: draft.sha256 }]) {
      expect(await checkedPublication({ ...receipt, ...change }, draft)).toBe(false)
    }
    for (const status of [400, 403, 404, 409, 413, 422, 503]) {
      expect(requestError(new TransportError('do-not-echo', status), true)).not.toContain('do-not-echo')
    }
  })

  it('isolates invalid, unsupported, or ambiguous private rows without exposing them or hiding valid drafts', () => {
    const bad = { ...draft, slug: 'other', content: '助手：不要展示我' }
    const next = { ...draft, slug: 'third' }
    const response = checkedLibrary([draft, bad, null, next, next])
    expect(response).toEqual({ rows: [draft], rejected: 4 })
    expect(JSON.stringify(response)).not.toContain('不要展示我')
    expect(() => checkedLibrary({ draft })).toThrow()
  })

  it('uses only the dedicated same-origin create-only endpoints, preserving the exact reviewed source', async () => {
    const fetcher = vi.fn(async (_path: string, _init: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport('/api/v1')
    const signal = new AbortController().signal
    await api.privateDrafts(signal)
    await api.previewDraft(source, signal)
    await api.createDraft(source, draft.sha256, signal)
    await api.publishSkill(draft.slug, draft.sha256, signal)
    const base = '/api/v1/user/capabilities/drafts'
    expect(fetcher.mock.calls.map(([path, opts]) => [path, opts.method, opts.body])).toEqual([
      [base, 'GET', undefined],
      [base + '/preview', 'POST', JSON.stringify(source)],
      [base, 'POST', JSON.stringify({ ...source, sha256: draft.sha256, confirm: true })],
      [base + '/publish', 'POST', JSON.stringify({ slug: draft.slug, sha256: draft.sha256, confirm: true })],
    ])
    for (const [, opts] of fetcher.mock.calls) expect(opts).toMatchObject({ cache: 'no-store', mode: 'same-origin', redirect: 'error', signal })
  })
})
