import { act, createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { KernelTransport } from '../src/lib/transport'
import { SkillMcpMarketplace } from '../src/plugins/capabilities/SkillMcpMarketplace'
import type { MarketplaceSnapshot } from '../src/contracts/marketplace'
import { fire, mount, type } from './interactionHarness'

const baseSnapshot = (): MarketplaceSnapshot => ({
  schema_version: 1,
  update_policy: 'auto',
  categories: [
    { id: 'coding', label: '研发编码' },
    { id: 'integration', label: '外部集成' },
  ],
  sources: [
    { id: 'pivot-official', name: 'Pivot 精选官方目录', kind: 'builtin', location: '内置精选目录', enabled: true, count: 2, error: null },
  ],
  installed_count: 0,
  custom_installed: [],
  items: [
    {
      id: 'pivot/code-review-rigorous',
      catalog_id: 'pivot-official',
      catalog_name: 'Pivot 精选官方目录',
      kind: 'skill',
      slug: 'code-review-rigorous',
      name: '深度代码评审',
      version: '1.2.0',
      publisher: 'pivot-official',
      verified: true,
      category: 'coding',
      featured: true,
      summary: '分级代码评审报告。',
      access_tier: 'readonly',
      permissions: ['只读'],
      env_keys: [],
      env_status: {},
      source_url: 'https://github.com/pivot-official/marketplace',
      cover_url: null,
      install_count: null,
      added_at: '2026-12-28T08:00:00Z',
      sha256: 'a'.repeat(64),
      preview: '# 深度代码评审规范',
      executable: false,
      review_required: false,
      installed: false,
      enabled: false,
      auto_attach: false,
      installed_version: null,
      installed_sha256: null,
      update_available: false,
      update_hold_reason: null,
    },
    {
      id: 'pivot/github-mcp',
      catalog_id: 'pivot-official',
      catalog_name: 'Pivot 精选官方目录',
      kind: 'mcp',
      slug: 'github',
      name: 'GitHub 仓库与 PR',
      version: '1.2.0',
      publisher: 'modelcontextprotocol',
      verified: true,
      category: 'integration',
      featured: true,
      summary: '读取仓库与 PR。',
      access_tier: 'external',
      permissions: ['外部网络', '需环境变量'],
      env_keys: ['GITHUB_PERSONAL_ACCESS_TOKEN'],
      env_status: { GITHUB_PERSONAL_ACCESS_TOKEN: false },
      source_url: 'https://github.com/modelcontextprotocol/servers',
      cover_url: null,
      install_count: 12000,
      added_at: '2026-12-29T04:00:00Z',
      sha256: 'b'.repeat(64),
      preview: '{"mcpServers":{}}',
      executable: true,
      review_required: true,
      installed: false,
      enabled: false,
      auto_attach: false,
      installed_version: null,
      installed_sha256: null,
      update_available: false,
      update_hold_reason: null,
    },
    {
      id: 'pivot/pr-review-flow',
      catalog_id: 'pivot-official',
      catalog_name: 'Pivot 精选官方目录',
      kind: 'plugin',
      slug: 'pr-review-flow',
      name: 'PR 评审工作流',
      version: '1.0.0',
      publisher: 'pivot-official',
      verified: true,
      category: 'coding',
      featured: true,
      summary: '收集变更、分级风险并整理可执行评审结论。',
      access_tier: 'readonly',
      permissions: ['只读'],
      env_keys: [],
      env_status: {},
      source_url: 'https://github.com/pivot-official/marketplace',
      cover_url: null,
      install_count: null,
      added_at: '2026-12-29T08:00:00Z',
      sha256: 'c'.repeat(64),
      preview: '{"apiVersion":"pivot.plugin/v1","name":"pr-review-flow"}',
      executable: false,
      review_required: true,
      installed: false,
      enabled: false,
      auto_attach: false,
      installed_version: null,
      installed_sha256: null,
      update_available: false,
      update_hold_reason: null,
      builtin_plugin: false,
    },
  ],
})

async function waitFor(check: () => boolean, label: string) {
  for (let i = 0; i < 60; i++) {
    if (check()) return
    await act(async () => { await new Promise(r => setTimeout(r, 10)) })
  }
  throw new Error('Timed out waiting for ' + label)
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('SkillMcpMarketplace', () => {
  it('renders featured catalog, installs verified skill in one click, opens review modal for MCP, and manages sources', async () => {
    let snap = baseSnapshot()
    const installedIds: string[] = []
    let policy: 'auto' | 'manual' = 'auto'
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url.includes('/user/marketplace/install') && method === 'POST') {
        const body = JSON.parse(String(init?.body))
        installedIds.push(body.item_id)
        const target = snap.items.find(i => i.id === body.item_id)!
        snap = {
          ...snap,
          installed_count: snap.installed_count + 1,
          items: snap.items.map(i => i.id === body.item_id ? { ...i, installed: true, enabled: true } : i),
        }
        return Response.json({ capability: { kind: target.kind, slug: target.slug, name: target.name, enabled: true }, item_id: target.id })
      }
      if (url.includes('/user/marketplace/plugins/pr-review-flow') && method === 'DELETE') {
        snap = { ...snap, installed_count: Math.max(0, snap.installed_count - 1), items: snap.items.map(i => i.slug === 'pr-review-flow' ? { ...i, installed: false, enabled: false } : i) }
        return Response.json({ slug: 'pr-review-flow', deleted: true })
      }
      if (url.includes('/user/marketplace/policy') && method === 'PUT') {
        policy = JSON.parse(String(init?.body)).update_policy
        snap = { ...snap, update_policy: policy }
        return Response.json({ update_policy: policy })
      }
      if (url.includes('/user/marketplace/sources') && method === 'POST') {
        const body = JSON.parse(String(init?.body))
        const src = { id: 'src_1', name: body.name, kind: body.kind, location: body.location, enabled: true, count: 0, error: null }
        snap = { ...snap, sources: [...snap.sources, src] }
        return Response.json(src)
      }
      if (url.includes('/user/marketplace')) return Response.json(snap)
      return Response.json({})
    })
    vi.stubGlobal('fetch', fetcher)

    const view = await mount(createElement(SkillMcpMarketplace, { api: new KernelTransport('/api/v1') }))
    await waitFor(() => view.host.textContent.includes('深度代码评审'), 'marketplace load')
    expect(view.host.textContent).toContain('GitHub 仓库与 PR')
    expect(view.host.textContent).toContain('1.2 万次安装')
    expect(view.host.textContent).toContain('需配 Token')

    // One-click install verified skill
    const skillCard = view.host.querySelector('[data-mp-card="pivot/code-review-rigorous"]')!
    const installBtn = skillCard.querySelectorAll('button').find(b => b.textContent === '安装')!
    await fire(installBtn, 'click')
    await waitFor(() => installedIds.includes('pivot/code-review-rigorous'), 'skill installed')

    const pluginFilter = view.host.querySelectorAll('button').find(b => b.textContent === '插件')!
    await fire(pluginFilter, 'click')
    const pluginCard = view.host.querySelector('[data-mp-card="pivot/pr-review-flow"]')!
    await fire(pluginCard.querySelector('.mp-card__cover-btn')!, 'click')
    const pluginDialog = view.host.querySelector('[data-mp-review]')!
    expect(pluginDialog.textContent).toContain('plugin.yaml 工作流定义预览')
    expect(pluginDialog.textContent).toContain('pivot.plugin/v1')
    await fire(pluginDialog.querySelectorAll('button').find(b => b.textContent === '审核并安装')!, 'click')
    await waitFor(() => snap.items.find(i => i.slug === 'pr-review-flow')?.installed === true, 'plugin installed')
    const installedPluginCard = view.host.querySelector('[data-mp-card="pivot/pr-review-flow"]')!
    await fire(installedPluginCard.querySelectorAll('button').find(b => b.textContent === '已安装')!, 'click')
    await fire(view.host.querySelector('[data-mp-review]')!.querySelectorAll('button').find(b => b.textContent === '卸载')!, 'click')
    await waitFor(() => snap.items.find(i => i.slug === 'pr-review-flow')?.installed === false, 'plugin removed')
    await fire(view.host.querySelector('[aria-label="类型筛选"]')!.querySelectorAll('button').find(b => b.textContent === '全部')!, 'click')

    // Review dialog for MCP with missing env var
    const mcpCard = view.host.querySelector('[data-mp-card="pivot/github-mcp"]')!
    const reviewBtn = mcpCard.querySelectorAll('button').find(b => b.textContent === '审核并安装')!
    await fire(reviewBtn, 'click')
    const dialog = view.host.querySelector('[data-mp-review]')!
    expect(dialog.textContent).toContain('GITHUB_PERSONAL_ACCESS_TOKEN')
    expect(dialog.textContent).toContain('需在本机配置后调用')
    const closeBtn = dialog.querySelectorAll('button').find(b => b.getAttribute('aria-label') === '关闭')!
    await fire(closeBtn, 'click')

    // Manage sources & policy
    const manageBtn = view.host.querySelectorAll('button').find(b => b.getAttribute('aria-label') === '管理目录源')!
    await fire(manageBtn, 'click')
    const sourcesDlg = view.host.querySelector('[data-mp-sources]')!
    const manualBtn = sourcesDlg.querySelectorAll('button').find(b => b.textContent?.includes('仅手动'))!
    await fire(manualBtn, 'click')
    await waitFor(() => policy === 'manual', 'manual policy updated')

    const inputs = sourcesDlg.querySelectorAll('input')
    await type(inputs[0]!, '我的目录')
    await type(inputs[1]!, '/srv/workspace/marketplace')
    await fire(sourcesDlg.querySelectorAll('button').find(b => b.textContent?.includes('本地') || b.textContent?.includes('本机工作区目录'))!, 'click')
    await fire(sourcesDlg.querySelector('form')!, 'submit')
    await waitFor(() => snap.sources.length === 2, 'source added')
    await view.unmount()
  })
})
