import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { document, mount, type } from './interactionHarness'
import type { FakeNode } from './fakeDom'
import type { MarketplaceItem, MarketplaceSnapshot, MarketplaceSource } from '../src/contracts/marketplace'
import type { ScreenProps } from '../src/registry/types'
import { uploadDefinition, uploadMetadata, uploadUrl } from '../src/plugins/capabilities/uploadDefinition'
import { KernelTransport } from '../src/lib/transport'
import { emitCapabilitiesRefresh, onCapabilitiesRefresh } from '../src/lib/marketplaceEvents'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import PluginLibrary from '../src/plugins/library/PluginLibrary'
import { SkillMcpMarketplace } from '../src/plugins/capabilities/SkillMcpMarketplace'

const empty: MarketplaceSnapshot = {
  schema_version: 1, update_policy: 'auto', categories: [], sources: [], items: [], custom_installed: [], installed_count: 0,
}
const hub: MarketplaceSource = {
  id: 'team/hub', name: 'Team Hub', kind: 'http', location: 'https://team.example/index.json',
  enabled: true, count: 1, error: null, can_publish: true,
}
const item: MarketplaceItem = {
  id: 'team/notes', kind: 'skill', slug: 'notes', name: '整理笔记', summary: '按主题整理', publisher: 'Team',
  catalog_id: hub.id, catalog_name: hub.name, category: '', version: '1.2.0', access_tier: 'readonly',
  verified: true, featured: false, permissions: [], env_keys: [], env_status: {}, source_url: '', cover_url: null,
  install_count: 12000, added_at: '', sha256: 'digest', preview: '正文预览', executable: false, review_required: false,
  installed: false, enabled: false, auto_attach: false, installed_version: null, installed_sha256: null,
  update_available: false, update_hold_reason: null,
}
const registered = { name: 'report', version: '1.1', source: 'user', summary: '生成报告', when_to_use: '需要总结时',
  requires: [], access: 'readonly', executor: 'cli', outputs: ['report'], renderer: 'report' }

function setup(snapshot: MarketplaceSnapshot = empty) {
  const data = { snapshot, failPublish: false, plugins: [] as typeof registered[], capabilities: [] as unknown[], live: [] as unknown[] }
  const requests: { path: string; method: string; body: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace('/api/v1/user/', '')
    const method = init?.method ?? 'GET'
    const body = init?.body && JSON.parse(String(init.body))
    requests.push({ path, method, body })
    if (method === 'GET') {
      if (path === 'plugins') return Response.json(data.plugins)
      if (path === 'capabilities') return Response.json(data.capabilities)
      if (path.startsWith('mcp/tools')) return Response.json(data.live)
      if (path.startsWith('marketplace')) return Response.json(data.snapshot)
    }
    if (path === 'marketplace/sources') {
      data.snapshot = { ...data.snapshot, sources: [hub], items: [item] }
      return Response.json(hub)
    }
    if (path.endsWith('/token')) return Response.json({ id: hub.id, can_publish: !!body.publish_token })
    if (path.includes('/published/')) {
      data.snapshot = { ...data.snapshot, items: [] }
      return Response.json({ ok: true, deleted: true, source_id: hub.id, kind: item.kind, slug: item.slug })
    }
    if (path === 'marketplace/install') {
      data.snapshot = { ...data.snapshot, items: data.snapshot.items.map(i => i.id === body.item_id ? { ...i, installed: true } : i) }
      return Response.json({ capability: body.definition ?? data.snapshot.items.find(i => i.id === body.item_id) })
    }
    if (path === 'marketplace/publish' && data.failPublish) return Response.json({ detail: '源暂不可用' }, { status: 503 })
    if (path === 'marketplace/publish') return Response.json({ ok: true, source_id: hub.id, item: body })
    if (path === 'marketplace/policy') return Response.json(body)
    if (path.startsWith('capabilities/') || path.startsWith('marketplace/plugins/')) return Response.json({ deleted: true })
    throw new Error('Unexpected request ' + method + ' ' + path)
  }))
  const chat = vi.fn()
  const api = new KernelTransport('/api/v1')
  const library = () => mount(<PluginLibrary transport={api} view={INITIAL_STATE} theme="light"
    dispatch={{} as ScreenProps['dispatch']} mission={{ onOpenDailyConfig: chat } as unknown as ScreenProps['mission']} />)
  return { data, requests, chat, library, api }
}

function button(root: FakeNode, label: string) {
  const found = root.querySelectorAll('button').find(node => node.textContent === label)
  if (!found) throw new Error('找不到按钮 ' + label + ' in ' + root.textContent)
  return found
}
async function send(node: FakeNode, event = 'click') {
  expect(node.disabled).toBe(false)
  await act(async () => { node.dispatch(event) })
}
const click = (root: FakeNode, label: string) => send(button(root, label))
const field = (root: FakeNode, label: string) => root.querySelector('[aria-label="' + label + '"]')!

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('PluginLibrary', () => {
  it('starts on plugins with four tabs, a single toolbar and actionable empty states', async () => {
    const { library, chat } = setup()
    const { host, unmount } = await library()
    const tabs = host.querySelectorAll('[role="tab"]')
    expect(tabs.map(tab => tab.textContent)).toEqual(['插件', 'MCP', 'Skill', '商城源'])
    expect(String(tabs[0].getAttribute('aria-selected'))).toBe('true')
    expect(field(host, '搜索插件')).toBeTruthy()
    for (const [tab, action] of [['插件', '在对话中安装'], ['MCP', '在对话中配置'], ['Skill', '在对话中编写']]) {
      await click(host, tab)
      expect(host.querySelectorAll('article')).toHaveLength(0)
      expect(host.textContent).toContain('尚未安装')
      await click(host, '商城可装')
      expect(host.querySelectorAll('.mp-toolbar')).toHaveLength(1)
      expect(host.querySelectorAll('.mp-seg')).toHaveLength(1)
      expect(host.querySelector('[data-mp-card]')).toBeNull()
      expect(host.textContent).toContain('订阅商城源')
      await click(host, action)
      expect(chat).toHaveBeenCalledWith(expect.stringContaining(tab))
    }
    await click(host, '订阅商城源')
    expect(host.textContent).toContain('尚未订阅商城源')
    await unmount()
  })

  it('keeps plugins first on restricted cloud and protects builtin plugins', async () => {
    const { data, library } = setup()
    vi.spyOn(document, 'querySelector').mockImplementation(selector =>
      selector === 'meta[name="pivot-cloud"][content="1"]' ? document.createElement('meta') : null)
    data.plugins = [{ ...registered, source: 'builtin' }]
    const { host, unmount } = await library()
    expect(String(button(host, '插件').getAttribute('aria-selected'))).toBe('true')
    expect(host.textContent).toContain(registered.summary)
    expect(host.textContent).not.toContain('卸载')
    await click(host, '添加 / 上传')
    expect(host.querySelectorAll('input[type="checkbox"]')[1].disabled).toBe(true)
    await unmount()
  })

  it('parses plugin and MCP definitions and rejects credentials before submission', () => {
    const yaml = 'apiVersion: pivot.plugin/v1\nname: report\nsummary: "整理本周记录"'
    const plugin = uploadMetadata('plugin', yaml)
    expect(plugin).toEqual({ slug: 'report', name: 'report', summary: '整理本周记录' })
    expect(uploadDefinition('plugin', yaml, plugin, true)).toMatchObject({ kind: 'plugin', plugin_yaml: yaml })
    const json = JSON.stringify({ mcpServers: { notes: { url: 'https://notes.example/mcp' } } })
    const mcp = uploadMetadata('mcp', json)
    expect(mcp.slug).toBe('notes')
    expect(uploadDefinition('mcp', json, mcp, true)).toMatchObject({ mcp: { notes: { type: 'http' } } })
    expect(uploadUrl('https://notes.example/SKILL.md')).toBe('https://notes.example/SKILL.md')
    expect(() => uploadUrl('https://name:pass@notes.example/SKILL.md')).toThrow()
    expect(() => uploadDefinition('mcp', '{"command":"notes","env":{"SECRET":"value"}}', mcp, false)).toThrow()
  })

  it('refreshes the plugin catalog and snapshot on runtime events, then unsubscribes', async () => {
    const { library, requests, data, chat } = setup()
    const { host, unmount } = await library()
    const listener = vi.fn()
    const unsubscribe = onCapabilitiesRefresh(listener)
    data.plugins = [registered]
    await act(async () => emitCapabilitiesRefresh({ plugins: true }))
    expect(listener).toHaveBeenCalledWith({ plugins: true })
    expect(host.textContent).toContain('需要总结时')
    await click(host, '用此插件发起任务')
    expect(chat).toHaveBeenCalledWith(expect.stringContaining('report'))
    expect(button(host, '卸载')).toBeTruthy()
    unsubscribe()
    data.snapshot = { ...empty, sources: [hub] }
    await act(async () => emitCapabilitiesRefresh({ capabilities: true }))
    expect(button(host, '上架到商城')).toBeTruthy()
    expect(listener).toHaveBeenCalledTimes(1)
    expect(requests.some(req => req.path === 'marketplace?force_refresh=true')).toBe(true)
    expect(reduceConsoleState(INITIAL_STATE, { type: 'plugins', plugins: data.plugins })).toEqual({ ...INITIAL_STATE, plugins: data.plugins })
    await unmount()
    const count = requests.length
    emitCapabilitiesRefresh({ plugins: true })
    expect(requests).toHaveLength(count)
  })

  it('merges MCP results, shows tools, patches switches and forces a new probe with real errors', async () => {
    const { library, data, requests } = setup({ ...empty, custom_installed: [{ ...item, kind: 'mcp', source: 'user' }] })
    const server = { slug: item.slug, name: '笔记服务', enabled: true, auto_attach: false, kind: 'mcp', type: 'http' }
    data.capabilities = [server]
    data.live = [{ ...server, status: 'ready', tools: [{ name: 'list_notes', description: '列出全部笔记' }] }]
    const { host, unmount } = await library()
    await click(host, 'MCP')
    expect(host.querySelectorAll('[data-mcp]')).toHaveLength(1)
    expect(host.textContent).toContain('已连接 · 1 工具')
    const tools = host.querySelector('details')!
    await send(tools.querySelector('summary')!)
    expect(tools.textContent).toContain('list_notes列出全部笔记')
    await send(field(host, '笔记服务 启用'))
    await send(field(host, '笔记服务 自动装配'))
    expect(requests.filter(r => r.method === 'PATCH').map(r => r.body)).toEqual([{ enabled: false }, { auto_attach: true }])
    data.live = [{ ...server, status: 'error', tools: [], error: '连接超时 502' }]
    await click(host, '检测连接')
    expect(requests.at(-1)?.path).toBe('mcp/tools?force_refresh=true')
    expect(host.textContent).toContain('连接异常')
    expect(host.textContent).toContain('连接超时 502')
    expect(host.textContent).not.toContain('list_notes')
    data.live = [{ ...server, status: 'missing_env', missing_env_keys: ['NOTES_KEY'], tools: [] }]
    await act(async () => emitCapabilitiesRefresh({ capabilities: true }))
    expect(host.textContent).toContain('缺少环境变量 · NOTES_KEY')
    await unmount()
  })

  it('previews workspace and home skills, seeds chat and publishes an existing skill by slug', async () => {
    const local = { slug: 'agenda', name: '会议', summary: '整理记录', preview: '# 会议正文', content_length: 6 }
    const { library, chat, requests } = setup({ ...empty, sources: [hub], local_skills: [
      { ...local, source: 'workspace' }, { ...local, slug: 'home', source: 'user_home' },
    ] })
    const { host, unmount } = await library()
    await click(host, 'Skill')
    expect(host.textContent).toContain('用户目录')
    const card = host.querySelector('[data-local-skill="agenda"]')!
    expect(card.textContent).toContain('本机工作区')
    expect(card.querySelector('pre')!.textContent).toContain(local.preview)
    await click(card, '在对话中试用')
    expect(chat).toHaveBeenCalledWith(expect.stringContaining('agenda'))
    await click(card, '上架到商城')
    await send(host.querySelector('form')!, 'submit')
    expect(requests.find(req => req.path === 'marketplace/publish')?.body).toMatchObject({ source_id: hub.id, kind: 'skill', slug: 'agenda' })
    await unmount()
  })

  it('subscribes with a write-only token, replaces it, unpublishes, clears and switches policy', async () => {
    const { library, requests } = setup()
    const { host, unmount } = await library()
    await click(host, '商城源')
    await type(field(host, '商城源名称'), hub.name)
    await type(host.querySelector('input[type="url"]')!, hub.location)
    const password = host.querySelector('input[type="password"]')!
    await type(password, 'initial-value')
    await send(host.querySelector('form')!, 'submit')
    expect(requests.find(req => req.method === 'POST')?.body).toEqual({ kind: 'http', name: hub.name, location: hub.location, publish_token: 'initial-value' })
    expect(password.value).toBe('')
    await click(host, '配置发布令牌')
    const replacement = field(host, '新发布令牌')
    expect(replacement.value).toBe('')
    await type(replacement, 'new-value')
    await send(host.querySelector('form[aria-label="配置发布令牌"]')!, 'submit')
    expect(host.textContent).not.toMatch(/initial-value|new-value/)
    await click(host, '从商城下架')
    expect(host.textContent).not.toContain(item.name)
    await click(host, '清除令牌')
    await click(host, '仅手动')
    expect(requests.filter(r => r.method === 'PUT').map(r => r.body)).toEqual([{ publish_token: 'new-value' }, { publish_token: '' }, { update_policy: 'manual' }])
    expect(requests.map(r => r.path)).toContain('marketplace/sources/team%2Fhub/token')
    expect(requests).toContainEqual({ path: 'marketplace/published/team%2Fhub/skill/notes', method: 'DELETE', body: undefined })
    await unmount()
  })

  it.each(['file', 'paste'])('installs from %s and retries publication without installing twice', async mode => {
    const { library, data, requests } = setup({ ...empty, sources: [hub] })
    const { host, unmount } = await library()
    await click(host, 'Skill')
    await click(host, '添加 / 上传')
    const content = '---\nname: meeting-notes\ndescription: 会议纪要\n---\n提取待办事项'
    const dialog = host.querySelector('dialog')!
    if (mode === 'file') {
      const input = dialog.querySelector('input[type="file"]')!
      Object.assign(input, { files: [new File([content], 'SKILL.md')] })
      await send(input, 'change')
    } else {
      await click(dialog, '直接粘贴/编写')
      await type(dialog.querySelector('textarea')!, content)
    }
    const [install, publish] = dialog.querySelectorAll('input[type="checkbox"]')
    expect(install.checked).toBe(true)
    publish.checked = true
    await send(publish)
    expect(button(dialog, '安装并上架').disabled).toBe(false)
    data.failPublish = true
    await send(dialog.querySelector('form')!, 'submit')
    const metadata = { kind: 'skill', slug: 'meeting-notes', name: 'meeting-notes', summary: '会议纪要' }
    expect(requests.find(r => r.path === 'marketplace/install')?.body).toMatchObject({ definition: { ...metadata, content }, auto_enable: true })
    expect(dialog.textContent).toContain('源暂不可用')
    expect(dialog.textContent).toContain('重试上架')
    data.failPublish = false
    await send(dialog.querySelector('form')!, 'submit')
    expect(requests.filter(r => r.path === 'marketplace/install')).toHaveLength(1)
    expect(requests.filter(r => r.path === 'marketplace/publish').map(r => r.body)).toEqual(Array(2).fill({ source_id: hub.id, ...metadata }))
    expect(host.querySelector('dialog')).toBeNull()
    await unmount()
  })

  it('edits only the installed Skill definition and sends the original settings with the new content', async () => {
    const { library, data, requests } = setup()
    const skill = { kind: 'skill', name: item.name, slug: item.slug, content: '原文', summary: item.summary, category: '',
      access_tier: 'readonly', requires: [], executors: ['cli'], enabled: true, auto_attach: false }
    data.capabilities = [skill]
    const { host, unmount } = await library()
    await click(host, 'Skill')
    expect(host.querySelector('pre')!.textContent).toBe('原文')
    await click(host, '编辑')
    await type(host.querySelector('textarea')!, '更新的内容')
    await send(host.querySelector('form')!, 'submit')
    expect(requests.find(r => r.method === 'PUT')?.body).toEqual({ ...skill, content: '更新的内容' })
    await unmount()
  })

  it('shows catalog origin instead of popularity and keeps one-click and reviewed installs separate', async () => {
    const plugin = { ...item, id: 'team/report', slug: 'report', kind: 'plugin' as const, review_required: true, builtin_plugin: false }
    const { api, requests } = setup({ ...empty, sources: [hub], items: [item, plugin] })
    const { host, unmount } = await mount(<SkillMcpMarketplace api={api} />)
    expect(host.textContent).toContain('1.2.0 · Team · Team Hub')
    expect(host.textContent).not.toMatch(/12000|次安装/)
    await click(host, '安装')
    await click(host, '审核并安装')
    const review = host.querySelector('[data-mp-review]')!
    expect(review.textContent).toContain('plugin.yaml 工作流定义预览')
    await click(review, '审核并安装')
    expect(requests.filter(r => r.method === 'POST').map(r => r.body)).toEqual([item, plugin].map(i => ({ item_id: i.id, auto_enable: true })))
    await click(host.querySelector('[data-mp-card="team/report"]')!, '已安装')
    await click(host.querySelector('[data-mp-review]')!, '卸载')
    expect(requests.some(req => req.path === 'marketplace/plugins/report' && req.method === 'DELETE')).toBe(true)
    await unmount()
  })
})
