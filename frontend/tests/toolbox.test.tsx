import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { KernelTransport, TransportError } from '../src/lib/transport'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import Capabilities from '../src/plugins/capabilities/Capabilities'
import ToolboxDialog from '../src/plugins/capabilities/ToolboxDialog'
import { skillCommand } from '../src/plugins/capabilities/skillCommand'
import { checkedDraft, checkedLibrary, checkedPublication, MAX_SOURCE, readToolboxFile, requestError, researchTemplate, validateSource } from '../src/plugins/capabilities/toolboxInput'
import { FakeNode } from './fakeDom'
import { document, fire, mount, type } from './interactionHarness'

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

const nativeQuerySelector = document.querySelector.bind(document)
let cloudDocument = false
let intranetDocument = false
function setCloudDocument(cloud: boolean, intranet = false) {
  cloudDocument = cloud
  intranetDocument = intranet
  document.querySelector = ((selector: string) => {
    if (selector === 'meta[name="pivot-cloud"][content="1"]') return cloudDocument ? ({} as FakeNode) : null
    if (selector === 'meta[name="pivot-intranet-http"][content="1"]') return intranetDocument ? ({} as FakeNode) : null
    return nativeQuerySelector(selector)
  }) as typeof document.querySelector
}
Object.assign(FakeNode.prototype, { showModal() { /* test double */ }, close() { /* test double */ } })

async function waitFor(check: () => boolean, label: string) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (check()) return
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)) })
  }
  throw new Error('Timed out waiting for ' + label)
}

afterEach(() => {
  cloudDocument = false
  intranetDocument = false
  document.querySelector = nativeQuerySelector
  vi.unstubAllGlobals()
})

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

  it('verifies the research recipe and publication digest without crypto.subtle', async () => {
    vi.stubGlobal('crypto', { randomUUID: () => '12345678-1234-4123-8123-123456789abc' })
    expect((globalThis.crypto as { subtle?: unknown }).subtle).toBeUndefined()
    const recipe = readFileSync(new URL('../../plugins/research/skills/research/SKILL.md', import.meta.url), 'utf8')
    const row = { ...draft, content: recipe, slug: 'research--research', sha256: createHash('sha256').update(recipe).digest('hex'),
      source: 'builtin', executable: false, enabled: true, auto_attach: false, env_keys: [], requires: [], executors: [],
      category: 'builtin', access_tier: 'readonly' as const }
    expect(await researchTemplate([row])).toBe(recipe)
    await expect(researchTemplate([{ ...row, content: recipe + ' changed' }])).rejects.toThrow()
    const receipt = { slug: draft.slug, name: draft.name, sha256: createHash('sha256').update(content).digest('hex'),
      kind: 'skill', access_tier: 'readonly', executable: false, enabled: false, auto_attach: false }
    expect(await checkedPublication(receipt, draft)).toBe(true)
    expect(await checkedPublication({ ...receipt, sha256: 'a'.repeat(64) }, draft)).toBe(false)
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

type CloudAction = 'rename' | 'enable' | 'disable' | 'delete'
interface CloudItem {
  kind: 'skill' | 'mcp' | 'tool'
  slug: string
  name: string
  summary: string
  status: string
  enabled: boolean
  auto_attach: boolean
  installed?: boolean
  access_tier: 'readonly' | 'worktree' | 'external'
  source: string
  version: string
  allowed_actions: CloudAction[]
  executable: boolean
}
interface CloudSnapshot {
  catalog: CloudItem[]
  workspace: CloudItem[]
  can_manage: boolean
  can_draft: boolean
}

const CLOUD_API = '/pivot2/api/v1/user/cloud/capabilities'
const CLOUD_MANAGE = CLOUD_API + '/manage'
const CLOUD_DRAFT = '/pivot2/api/v1/user/capability-drafts/'
const contentSha = createHash('sha256').update(content).digest('hex')

function cloudItem(intranet: boolean, patch: Partial<CloudItem> = {}): CloudItem {
  return {
    kind: 'skill', slug: 'weekly-note', name: '每周笔记', summary: '按日期整理',
    status: 'disabled', enabled: false, auto_attach: false, access_tier: 'readonly',
    source: 'intranet-http', version: '1',
    allowed_actions: intranet ? ['rename', 'enable', 'delete'] : [],
    executable: false, ...patch,
  }
}

function cloudSnapshot(intranet: boolean): CloudSnapshot {
  return {
    catalog: [{
      kind: 'skill', slug: 'research--research', name: '研究配方', summary: '只读研究',
      status: 'installed', enabled: false, auto_attach: false, installed: true,
      access_tier: 'readonly', source: 'builtin', version: 'a'.repeat(64),
      allowed_actions: [], executable: false,
    }],
    workspace: [cloudItem(intranet)],
    can_manage: intranet,
    can_draft: intranet,
  }
}

describe('cloud capability hot-update contract', () => {
  it('reads only the fixed cloud projection and keeps ordinary cloud read-only', async () => {
    setCloudDocument(true, false)
    const fetcher = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const path = String(input)
      if (path === CLOUD_API) return Response.json(cloudSnapshot(false))
      throw new Error('unexpected request: ' + path)
    })
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport()
    const snapshot = await api.cloudCapabilities()
    expect(snapshot).toMatchObject({ can_manage: false, can_draft: false })
    expect(snapshot.catalog[0]).toMatchObject({ installed: true, source: 'builtin', allowed_actions: [] })
    expect(snapshot.workspace[0]).toMatchObject({ slug: 'weekly-note', source: 'intranet-http', allowed_actions: [] })
    const rows = await api.capabilities(false, new AbortController().signal)
    expect(rows[0]).toMatchObject({ kind: 'skill', slug: 'weekly-note', source: 'intranet-http', sha256: '1' })
    expect(fetcher.mock.calls.map(([path]) => String(path))).toEqual([CLOUD_API, CLOUD_API])
    for (const call of fetcher.mock.calls) {
      expect(call[1]).toMatchObject({ mode: 'same-origin', redirect: 'error', cache: 'no-store' })
    }
    const signal = new AbortController().signal
    await expect(api.writeCapability('skill', 'weekly-note', { method: 'PATCH', body: { enabled: true } })).rejects.toThrow()
    await expect(api.privateDrafts(signal)).rejects.toThrow()
    await expect(api.previewDraft(source, signal)).rejects.toThrow()
    await expect(api.createDraft(source, draft.sha256, signal)).rejects.toThrow()
    await expect(api.publishSkill(draft.slug, draft.sha256, signal)).rejects.toThrow()
    await expect(api.manageCapability(cloudItem(false), 'enable')).rejects.toThrow()
    expect(fetcher).toHaveBeenCalledTimes(2)
    fetcher.mockResolvedValueOnce(Response.json({ catalog: [], workspace: [] }))
    await expect(api.cloudCapabilities()).rejects.toThrow('能力目录响应无效')
  })

  it('keeps local capability reads and writes on the original workspace routes', async () => {
    setCloudDocument(false)
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input)
      if (path.startsWith('/api/v1/user/capabilities')) return Response.json([])
      throw new Error('unexpected request: ' + path)
    })
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport('/api/v1')
    await api.capabilities(false)
    await api.capabilities(true)
    await api.writeCapability('skill', 'weekly-note', { method: 'PATCH', body: { enabled: true } })
    expect(fetcher.mock.calls.map(([path]) => String(path))).toEqual([
      '/api/v1/user/capabilities',
      '/api/v1/user/capabilities?catalog_only=true',
      '/api/v1/user/capabilities/skill/weekly-note',
    ])
  })

  it('reuses the intranet draft sequence with bound UUIDs, exact bodies and verified receipts', async () => {
    setCloudDocument(true, true)
    const draftSha = 'b'.repeat(64)
    const ticket = 'T'.repeat(32)
    const workspaceTicket = 'W'.repeat(32)
    const previewRow = { kind: 'skill', content, name: 'brief-check', slug: 'brief-check', summary: '核对摘要', sha256: draftSha }
    const listed = { kind: 'skill', name: 'brief-check', spec: { content }, enabled: false, auto_attach: false,
      access_tier: 'readonly', sha256: draftSha }
    const responses = [
      Response.json({ state: 'preview', id: ticket, sha256: draftSha, draft: {
        kind: 'skill', name: 'brief-check', spec: { content }, enabled: false, auto_attach: false, access_tier: 'readonly',
      } }),
      Response.json({ state: 'private', sha256: draftSha, enabled: false }),
      Response.json({ id: workspaceTicket, drafts: [listed] }),
      Response.json({ state: 'workspace', sha256: draftSha, content_sha256: contentSha, kind: 'skill',
        slug: 'brief-check', name: 'brief-check', enabled: false, auto_attach: false, access_tier: 'readonly',
        executable: false, source: 'intranet-http' }),
      Response.json({ id: 'Z'.repeat(32), drafts: [listed] }),
    ]
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
      const next = responses.shift()
      if (!next) throw new Error('unexpected extra request')
      return next
    })
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport()
    const signal = new AbortController().signal
    expect(await api.previewDraft(source, signal)).toEqual(previewRow)
    expect(await api.createDraft(source, draftSha, signal)).toEqual(previewRow)
    expect(await api.publishSkill('brief-check', draftSha, signal)).toEqual({
      state: 'workspace', kind: 'skill', slug: 'brief-check', name: 'brief-check', enabled: false,
      auto_attach: false, access_tier: 'readonly', executable: false, sha256: contentSha,
    })
    expect(await api.privateDrafts(signal)).toEqual([previewRow])
    expect(fetcher.mock.calls.map(([path]) => String(path))).toEqual([
      CLOUD_DRAFT + 'preview', CLOUD_DRAFT + 'confirm', CLOUD_DRAFT + 'list',
      CLOUD_DRAFT + 'publish-skill', CLOUD_DRAFT + 'list',
    ])
    const headers = fetcher.mock.calls.map(([, init]) => new Headers(init?.headers))
    for (const item of headers) {
      expect(item.get('Content-Type')).toBe('application/json')
      expect(item.get('X-Pivot-Intent')).toBe('cloud')
      expect(item.get('X-Command-Id')).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    }
    expect(headers[1]!.get('X-Command-Id')).toBe(headers[0]!.get('X-Command-Id'))
    expect(headers[3]!.get('X-Command-Id')).toBe(headers[2]!.get('X-Command-Id'))
    expect(headers[2]!.get('X-Command-Id')).not.toBe(headers[0]!.get('X-Command-Id'))
    expect(JSON.parse(String(fetcher.mock.calls[0]![1]?.body))).toEqual({
      kind: 'skill', name: 'brief-check', spec: { content },
    })
    expect(JSON.parse(String(fetcher.mock.calls[1]![1]?.body))).toEqual({ id: ticket, sha256: draftSha })
    expect(JSON.parse(String(fetcher.mock.calls[2]![1]?.body))).toEqual({})
    expect(JSON.parse(String(fetcher.mock.calls[3]![1]?.body))).toEqual({
      name: 'brief-check', sha256: draftSha, confirm: true, id: workspaceTicket,
    })
    expect(fetcher.mock.calls.every(([path]) => !String(path).includes('/user/capabilities'))).toBe(true)
  })

  it('rejects invalid draft input and unverified publication receipts before or after the request', async () => {
    setCloudDocument(true, true)
    const signal = new AbortController().signal
    const fetcher = vi.fn(async () => Response.json({}))
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport()
    await expect(api.previewDraft({ kind: 'skill', content: 'x'.repeat(MAX_SOURCE + 1) }, signal)).rejects.toThrow()
    for (const bad of ['http://127.0.0.1/mcp', url + '?x=1', 'https://localhost/mcp', 'https://name@docs.example.org/mcp']) {
      await expect(api.previewDraft(mcp({ url: bad }), signal)).rejects.toThrow()
    }
    await expect(api.manageCapability(cloudItem(true), 'rename', '   ')).rejects.toThrow()
    await expect(api.manageCapability(cloudItem(true), 'rename', 'x'.repeat(61))).rejects.toThrow()
    await expect(api.manageCapability(cloudItem(true, { kind: 'mcp' }), 'enable')).rejects.toThrow()
    await expect(api.manageCapability(cloudItem(true, { version: '0' }), 'enable')).rejects.toThrow()
    await expect(api.manageCapability(cloudItem(true), 'install' as CloudAction)).rejects.toThrow()
    expect(fetcher).not.toHaveBeenCalled()

    const draftSha = 'd'.repeat(64)
    fetcher.mockResolvedValueOnce(Response.json({ state: 'preview', id: 'T'.repeat(32), sha256: draftSha,
      draft: { kind: 'skill', name: 'brief-check', spec: { content: 'changed' }, enabled: false,
        auto_attach: false, access_tier: 'readonly' } }))
    await expect(api.previewDraft(source, signal)).rejects.toThrow('预览回执无效')
    fetcher.mockResolvedValueOnce(Response.json({ state: 'managed', kind: 'skill', slug: 'weekly-note',
      version: '2', capability: cloudItem(true, { name: '改名', version: '2', auto_attach: true }) }))
    await expect(api.manageCapability(cloudItem(true), 'rename', '改名')).rejects.toThrow('管理回执无效')
  })

  it('keeps one HTTPS MCP declaration private without probing or publishing it', async () => {
    setCloudDocument(true, true)
    const mcpSource = { kind: 'mcp' as const, content: JSON.stringify({ mcpServers: { docs: { url } } }) }
    const digest = 'f'.repeat(64)
    const fetcher = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const path = String(input)
      if (path === CLOUD_DRAFT + 'preview') return Response.json({ state: 'preview', id: 'M'.repeat(32), sha256: digest,
        draft: { kind: 'mcp', name: 'docs', spec: { url }, enabled: false, auto_attach: false, access_tier: 'readonly' } })
      if (path === CLOUD_DRAFT + 'list') return Response.json({ drafts: [{ kind: 'mcp', name: 'docs', spec: { url },
        enabled: false, auto_attach: false, access_tier: 'readonly', sha256: digest }] })
      throw new Error('unexpected request: ' + path)
    })
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport()
    const signal = new AbortController().signal
    expect(await api.previewDraft(mcpSource, signal)).toEqual({
      kind: 'mcp', content: mcpSource.content, name: 'docs', slug: 'docs',
      summary: 'HTTPS MCP · 仅保存声明，不连接', sha256: digest,
    })
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(JSON.parse(String(fetcher.mock.calls[0]![1]?.body))).toEqual({ kind: 'mcp', name: 'docs', spec: { url } })
    await expect(api.publishSkill('docs', digest, signal)).rejects.toThrow('请重新核对私有草稿后再加入工作区')
    expect(fetcher.mock.calls.map(([path]) => String(path))).toEqual([CLOUD_DRAFT + 'preview', CLOUD_DRAFT + 'list'])
  })

  it('posts only explicit rename, toggle and confirmed delete commands to the fixed manage route', async () => {
    setCloudDocument(true, true)
    const renamed = cloudItem(true, { name: '每周整理', version: '2' })
    const enabled = cloudItem(true, { name: '每周整理', version: '3', enabled: true, status: 'enabled',
      allowed_actions: ['rename', 'disable', 'delete'] })
    const disabled = cloudItem(true, { name: '每周整理', version: '4' })
    const responses = [
      Response.json({ state: 'managed', kind: 'skill', slug: 'weekly-note', version: '2', capability: renamed }),
      Response.json({ state: 'managed', kind: 'skill', slug: 'weekly-note', version: '3', capability: enabled }),
      Response.json({ state: 'managed', kind: 'skill', slug: 'weekly-note', version: '4', capability: disabled }),
      Response.json({ state: 'deleted', kind: 'skill', slug: 'weekly-note', version: '5', capability: null }),
    ]
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
      const next = responses.shift()
      if (!next) throw new Error('unexpected extra request')
      return next
    })
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport()
    expect((await api.manageCapability(cloudItem(true), 'rename', ' 每周整理 ')).version).toBe('2')
    expect((await api.manageCapability(renamed, 'enable')).capability).toMatchObject({ enabled: true, auto_attach: false })
    expect((await api.manageCapability(enabled, 'disable')).capability).toMatchObject({ enabled: false })
    expect(await api.manageCapability(disabled, 'delete')).toEqual({
      state: 'deleted', kind: 'skill', slug: 'weekly-note', version: '5', capability: null,
    })
    expect(fetcher.mock.calls.map(([path, init]) => [String(path), init?.method])).toEqual([
      [CLOUD_MANAGE, 'POST'], [CLOUD_MANAGE, 'POST'], [CLOUD_MANAGE, 'POST'], [CLOUD_MANAGE, 'POST'],
    ])
    expect(fetcher.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))).toEqual([
      { action: 'rename', kind: 'skill', slug: 'weekly-note', version: '1', name: '每周整理' },
      { action: 'enable', kind: 'skill', slug: 'weekly-note', version: '2' },
      { action: 'disable', kind: 'skill', slug: 'weekly-note', version: '3' },
      { action: 'delete', kind: 'skill', slug: 'weekly-note', version: '4', confirm: true },
    ])
    const ids = fetcher.mock.calls.map(([, init]) => {
      const headers = new Headers(init?.headers)
      expect(headers.get('Content-Type')).toBe('application/json')
      expect(headers.get('X-Pivot-Intent')).toBe('cloud')
      const id = headers.get('X-Command-Id')
      expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
      return id
    })
    expect(new Set(ids).size).toBe(4)
  })

  it('renders cloud catalog, drafts and workspace read-only for ordinary cloud and never fakes an empty list on error', async () => {
    setCloudDocument(true, false)
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === CLOUD_API) return Response.json(cloudSnapshot(false))
      throw new Error('unexpected request: ' + String(input))
    })
    vi.stubGlobal('fetch', fetcher)
    const { host, unmount } = await mount(<Capabilities />)
    try {
      await waitFor(() => host.textContent.includes('每周笔记'), 'cloud workspace')
      expect(host.querySelectorAll('[role="tab"]').map(node => node.textContent)).toEqual(['目录', '私有草稿', '工作区'])
      expect(host.querySelector('[aria-label="改名 每周笔记"]')).toBeNull()
      expect(host.querySelector('[aria-label="启用 每周笔记"]')).toBeNull()
      expect(host.querySelector('[aria-label="删除 每周笔记"]')).toBeNull()
      expect(host.textContent).toContain('普通云端会话仅可查看工作区，不提供改名、启停或删除操作。')
      const tabs = host.querySelectorAll('[role="tab"]')
      await fire(tabs[1]!, 'click')
      expect(host.textContent).toContain('普通云端会话只读')
      expect(host.querySelector('[data-toolbox-action="import"]')).toBeNull()
      await fire(tabs[0]!, 'click')
      expect(host.textContent).toContain('研究配方')
      expect(host.querySelectorAll('button').filter(node => node.getAttribute('role') !== 'tab')).toHaveLength(0)
    } finally { unmount() }
    expect(fetcher.mock.calls.every(([path]) => String(path) === CLOUD_API)).toBe(true)

    const failing = vi.fn(async () => Response.json({ detail: '能力目录暂不可用，请稍后重试。' }, { status: 503 }))
    vi.stubGlobal('fetch', failing)
    const failed = await mount(<Capabilities />)
    try {
      await waitFor(() => !!failed.host.querySelector('[role="alert"]'), 'cloud error alert')
      expect(failed.host.querySelector('[role="alert"]')!.textContent).toContain('能力目录暂不可用')
      expect(failed.host.textContent).not.toContain('工作区暂无能力')
      expect(failed.host.textContent).not.toContain('暂无内置技能')
      expect(failed.host.textContent).toContain('重新读取')
      expect(failed.host.querySelectorAll('[role="tab"]')).toHaveLength(3)
    } finally { failed.unmount() }
  })

  it('does not fetch private drafts when an ordinary cloud session opens the toolbox', async () => {
    setCloudDocument(true, false)
    const fetcher = vi.fn(async () => { throw new Error('no request allowed') })
    vi.stubGlobal('fetch', fetcher)
    const { unmount } = await mount(<ToolboxDialog api={new KernelTransport()} start="library" onClose={vi.fn()} />)
    try {
      expect(document.querySelector('[data-toolbox-readonly]')?.textContent).toContain('普通云端会话只读')
      expect(fetcher).not.toHaveBeenCalled()
    } finally { unmount() }
  })

  it('lets the intranet owner preview, confirm and publish a read-only skill from the real toolbox', async () => {
    setCloudDocument(true, true)
    const draftSha = 'e'.repeat(64)
    const ticket = 'P'.repeat(32)
    const workspaceTicket = 'Q'.repeat(32)
    let published = false
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      if (path === CLOUD_API) {
        const snapshot = cloudSnapshot(true)
        if (published) snapshot.workspace.push(cloudItem(true, { slug: 'brief-check', name: 'brief-check',
          summary: '核对摘要', version: '1' }))
        return Response.json(snapshot)
      }
      if (path === CLOUD_DRAFT + 'preview') return Response.json({ state: 'preview', id: ticket, sha256: draftSha, draft: {
        kind: 'skill', name: 'brief-check', spec: { content }, enabled: false, auto_attach: false, access_tier: 'readonly',
      } })
      if (path === CLOUD_DRAFT + 'confirm') return Response.json({ state: 'private', sha256: draftSha, enabled: false })
      if (path === CLOUD_DRAFT + 'list') return Response.json({ id: workspaceTicket, drafts: [{
        kind: 'skill', name: 'brief-check', spec: { content }, enabled: false, auto_attach: false,
        access_tier: 'readonly', sha256: draftSha,
      }] })
      if (path === CLOUD_DRAFT + 'publish-skill') {
        published = true
        return Response.json({ state: 'workspace', sha256: draftSha, content_sha256: contentSha, kind: 'skill',
          slug: 'brief-check', name: 'brief-check', enabled: false, auto_attach: false, access_tier: 'readonly',
          executable: false, source: 'intranet-http' })
      }
      throw new Error('unexpected request: ' + path + ' ' + (init?.method ?? 'GET'))
    })
    vi.stubGlobal('fetch', fetcher)
    const { host, unmount } = await mount(<Capabilities />)
    try {
      await waitFor(() => host.textContent.includes('每周笔记'), 'intranet workspace')
      await fire(host.querySelectorAll('[role="tab"]')[1]!, 'click')
      await fire(host.querySelector('[data-toolbox-action="import"]')!, 'click')
      const area = document.querySelector('textarea')!
      await type(area, content)
      await fire(document.querySelector('[data-toolbox-action="preview"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="preview"]'), 'preview stage')
      expect(document.querySelector('[data-toolbox-stage="preview"]')!.textContent).toContain('核对摘要')
      const approvePreview = document.querySelector('input[type="checkbox"]')!
      approvePreview.checked = true
      await fire(approvePreview, 'click')
      await fire(document.querySelector('[data-toolbox-action="save"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="saved"]'), 'saved stage')
      const publish = document.querySelectorAll('button').find(node => node.textContent === '加入工作区…')!
      await fire(publish, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="publish"]'), 'publish stage')
      const approvePublish = document.querySelector('input[type="checkbox"]')!
      expect(approvePublish.checked).toBe(false)
      approvePublish.checked = true
      await fire(approvePublish, 'click')
      await fire(document.querySelector('[data-toolbox-action="confirm-publish"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="published"]'), 'published stage')
      expect(document.querySelector('[data-toolbox-stage="published"]')!.textContent).toContain('工具与技能 → 工作区')
      await waitFor(() => fetcher.mock.calls.filter(([path]) => String(path) === CLOUD_API).length === 2, 'workspace refresh')
      await fire(document.querySelectorAll('button').find(node => node.textContent === '完成')!, 'click')
      await fire(host.querySelectorAll('[role="tab"]')[2]!, 'click')
      await waitFor(() => host.textContent.includes('brief-check'), 'published workspace row')
      expect(host.querySelector('[aria-label="启用 brief-check"]')).toBeTruthy()
    } finally { unmount() }
    expect(fetcher.mock.calls.map(([path]) => String(path))).toEqual([
      CLOUD_API, CLOUD_DRAFT + 'preview', CLOUD_DRAFT + 'confirm', CLOUD_DRAFT + 'list',
      CLOUD_DRAFT + 'publish-skill', CLOUD_API,
    ])
    const headers = fetcher.mock.calls.map(([, init]) => new Headers(init?.headers))
    const previewId = headers[1]!.get('X-Command-Id')
    expect(previewId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    expect(headers[2]!.get('X-Command-Id')).toBe(previewId)
    const publishId = headers[3]!.get('X-Command-Id')
    expect(publishId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    expect(publishId).not.toBe(previewId)
    expect(headers[4]!.get('X-Command-Id')).toBe(publishId)
    for (const [index] of [[1], [2], [3], [4]] as const) {
      expect(headers[index]!.get('X-Pivot-Intent')).toBe('cloud')
      expect(headers[index]!.get('Content-Type')).toBe('application/json')
    }
    expect(JSON.parse(String(fetcher.mock.calls[1]![1]?.body))).toEqual({ kind: 'skill', name: 'brief-check', spec: { content } })
    expect(JSON.parse(String(fetcher.mock.calls[2]![1]?.body))).toEqual({ id: ticket, sha256: draftSha })
    expect(JSON.parse(String(fetcher.mock.calls[4]![1]?.body))).toEqual({
      name: 'brief-check', sha256: draftSha, confirm: true, id: workspaceTicket,
    })
    expect(fetcher.mock.calls.every(([path]) => !String(path).includes('/user/capabilities'))).toBe(true)
  })

  it('publishes a skill through the toolbox when crypto.subtle is unavailable on plain HTTP', async () => {
    setCloudDocument(true, true)
    vi.stubGlobal('crypto', { randomUUID: () => '12345678-1234-4123-8123-123456789abc' })
    expect((globalThis.crypto as { subtle?: unknown }).subtle).toBeUndefined()
    const digest = createHash('sha256').update(content).digest('hex')
    const row = { kind: 'skill' as const, slug: 'brief-check', name: 'brief-check', summary: '核对摘要',
      content, sha256: digest }
    const api = {
      previewDraft: vi.fn(async () => row),
      createDraft: vi.fn(async () => row),
      publishSkill: vi.fn(async () => ({
        state: 'workspace' as const, kind: 'skill' as const, slug: row.slug, name: row.name,
        enabled: false, auto_attach: false, access_tier: 'readonly', executable: false, sha256: digest,
      })),
    } as unknown as KernelTransport
    const onPublished = vi.fn()
    const { unmount } = await mount(<ToolboxDialog api={api} start="import" onClose={vi.fn()} onPublished={onPublished} />)
    try {
      await type(document.querySelector('textarea')!, content)
      await fire(document.querySelector('[data-toolbox-action="preview"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="preview"]'), 'preview stage')
      const approvePreview = document.querySelector('input[type="checkbox"]')!
      approvePreview.checked = true
      await fire(approvePreview, 'click')
      await fire(document.querySelector('[data-toolbox-action="save"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="saved"]'), 'saved stage')
      await fire(document.querySelector('[data-toolbox-action="publish"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="publish"]'), 'publish stage')
      const approvePublish = document.querySelector('input[type="checkbox"]')!
      approvePublish.checked = true
      await fire(approvePublish, 'click')
      await fire(document.querySelector('[data-toolbox-action="confirm-publish"]')!, 'click')
      await waitFor(() => !!document.querySelector('[data-toolbox-stage="published"]'), 'published stage')
      expect(document.querySelector('[data-toolbox-stage="published"]')!.textContent).toContain('已加入工作区')
      expect(onPublished).toHaveBeenCalledOnce()
      expect(api.previewDraft).toHaveBeenCalledOnce()
      expect(api.createDraft).toHaveBeenCalledOnce()
      expect(api.publishSkill).toHaveBeenCalledWith('brief-check', digest, expect.any(AbortSignal))
    } finally { unmount() }
  })

  it('manages intranet published skills through explicit rename, toggle and confirmed delete controls', async () => {
    setCloudDocument(true, true)
    let current = cloudSnapshot(true)
    const requests: Array<{ path: string; method: string; body: unknown; headers: Headers }> = []
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      requests.push({ path, method, body, headers: new Headers(init?.headers) })
      if (path === CLOUD_API) return Response.json(current)
      if (path === CLOUD_MANAGE && method === 'POST') {
        const item = current.workspace.find(row => row.slug === body.slug)
        if (!item) return Response.json({ detail: '未找到对应的内网发布 Skill。' }, { status: 404 })
        if (item.version !== body.version) return Response.json({ detail: '能力记录已更新，请重新读取后再试。' }, { status: 409 })
        const version = String(Number(item.version) + 1)
        if (body.action === 'rename') {
          const next: CloudItem = { ...item, name: body.name, version }
          current = { ...current, workspace: [next] }
          return Response.json({ state: 'managed', kind: 'skill', slug: item.slug, version, capability: next })
        }
        if (body.action === 'enable' || body.action === 'disable') {
          const enabled = body.action === 'enable'
          const next: CloudItem = { ...item, enabled, status: enabled ? 'enabled' : 'disabled', version,
            allowed_actions: enabled ? ['rename', 'disable', 'delete'] : ['rename', 'enable', 'delete'] }
          current = { ...current, workspace: [next] }
          return Response.json({ state: 'managed', kind: 'skill', slug: item.slug, version, capability: next })
        }
        if (body.action === 'delete' && body.confirm === true) {
          current = { ...current, workspace: [] }
          return Response.json({ state: 'deleted', kind: 'skill', slug: item.slug, version, capability: null })
        }
      }
      return Response.json({ detail: 'not found' }, { status: 404 })
    })
    vi.stubGlobal('fetch', fetcher)
    const { host, unmount } = await mount(<Capabilities />)
    try {
      await waitFor(() => host.textContent.includes('每周笔记'), 'manage workspace')
      await fire(host.querySelector('[aria-label="改名 每周笔记"]')!, 'click')
      await type(host.querySelector('input')!, '每周整理')
      await fire(host.querySelector('form')!, 'submit')
      await waitFor(() => !!host.querySelector('[aria-label="启用 每周整理"]'), 'renamed row')
      await fire(host.querySelector('[aria-label="启用 每周整理"]')!, 'click')
      await waitFor(() => !!host.querySelector('[aria-label="停用 每周整理"]'), 'enabled row')
      const beforeDelete = requests.length
      await fire(host.querySelector('[aria-label="删除 每周整理"]')!, 'click')
      expect(requests).toHaveLength(beforeDelete)
      expect(host.textContent).toContain('仅删除工作区记录，正文仍保留')
      await fire(host.querySelectorAll('button').find(node => node.textContent === '确认删除')!, 'click')
      await waitFor(() => host.textContent.includes('工作区暂无能力'), 'deleted workspace')
    } finally { unmount() }
    const manages = requests.filter(request => request.path === CLOUD_MANAGE)
    expect(manages.map(request => [request.method, request.body])).toEqual([
      ['POST', { action: 'rename', kind: 'skill', slug: 'weekly-note', version: '1', name: '每周整理' }],
      ['POST', { action: 'enable', kind: 'skill', slug: 'weekly-note', version: '2' }],
      ['POST', { action: 'delete', kind: 'skill', slug: 'weekly-note', version: '3', confirm: true }],
    ])
    for (const request of manages) {
      expect(request.headers.get('X-Pivot-Intent')).toBe('cloud')
      expect(request.headers.get('X-Command-Id')).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    }
    expect(new Set(manages.map(request => request.headers.get('X-Command-Id'))).size).toBe(3)
    expect(requests.map(request => request.path).filter(path => path === CLOUD_API).length).toBe(4)
    expect(requests.every(request => !request.path.includes('/user/capabilities'))).toBe(true)
    expect(requests.every(request => request.method === 'GET' || request.method === 'POST')).toBe(true)
  })
})
