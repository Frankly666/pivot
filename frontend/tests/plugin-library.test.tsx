import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { AppRail } from '../src/features/shell/MulticaChrome'
import { views } from '../src/registry/plugins'
import { KernelTransport, TransportError } from '../src/lib/transport'
import { importedWorkflow, registeredCatalog } from '../src/contracts/workflow'
import { WorkflowDetails } from '../src/plugins/library/WorkflowReview'
import { EXAMPLE_WORKFLOW, MANIFEST_LIMIT, readWorkflow, workflowError } from '../src/plugins/library/workflowFile'

const example = {
  apiVersion: 'pivot.plugin/v1', name: 'brief-check', version: '1.0.0',
  summary: '核对摘要', when_to_use: '汇总只读资料', access: 'readonly',
  inputs: { goal: { type: 'string', required: true } }, outputs: ['report'], requires: ['os=linux'],
  skills: [], followups: [], ui: { renderer: 'report' },
  coordination: { prompt: '列出依据 <img src="not-loaded">', recommend: [] },
  runner: { executor: 'claude-code', model: 'workbuddy/hy4std', timeout_s: 100 },
  renderer: 'report', executor: 'claude-code', sha256: 'a'.repeat(64),
}
const source = 'apiVersion: pivot.plugin/v1\r\nname: brief-check\r\nsummary: 核对摘要\r\n'
function file(text: string | Uint8Array, name = 'plugin.yaml') {
  const bytes = typeof text === 'string' ? new TextEncoder().encode(text) : text
  return { name, size: bytes.byteLength, arrayBuffer: async () => new Uint8Array(bytes).buffer }
}

afterEach(() => { vi.unstubAllGlobals() })

describe('plugin library', () => {
  it('exposes one first-class rail entry from the view registry without replacing other destinations', () => {
    const html = renderToStaticMarkup(<AppRail mainView="screen:plugins" workspaceScreens={views.screens} />)
    expect(html).toMatch(/data-space="plugins"[^>]*aria-current="page"/)
    expect(html.match(/aria-current="page"/g)).toHaveLength(1)
    for (const label of ['data-space="work"', 'data-space="chat"', 'data-action-id="feedback"', 'data-rail-settings', 'data-rail-magpie']) {
      expect(html).toContain(label)
    }
    expect(views.settings.some(pane => pane.id === 'plugins')).toBe(false)
    expect(views.settings.some(pane => pane.id === 'capabilities')).toBe(true)
  })

  it('does not change or interpret text from the selected file', async () => {
    for (const text of [source, '\uFEFF' + source, EXAMPLE_WORKFLOW]) {
      await expect(readWorkflow(file(text))).resolves.toBe(text)
    }
    await expect(readWorkflow(file('a'.repeat(MANIFEST_LIMIT)))).resolves.toHaveLength(MANIFEST_LIMIT)
    const oversized = { ...file('清'.repeat(5500)), arrayBuffer: vi.fn() }
    await expect(readWorkflow(oversized)).rejects.toThrow('16 KiB')
    expect(oversized.arrayBuffer).not.toHaveBeenCalled()
  })

  it.each([
    file(source, 'plugin.zip'), file(source, 'other.yaml'), file('  '), file(new Uint8Array([255, 254])),
    file('a\0b'), file('a\u202Eb'), file('api_key: sample-only'),
  ])('rejects unsupported or unsafe input before preview %#', async input => {
    await expect(readWorkflow(input)).rejects.toThrow()
  })

  it('renders the full effective prompt as plain text and keeps runtime lookup separate', () => {
    const html = renderToStaticMarkup(<WorkflowDetails entry={importedWorkflow.parse(example)} />)
    for (const field of [example.name, example.version, example.runner.model, example.sha256, 'goal', 'readonly', '&lt;img']) {
      expect(html).toContain(field)
    }
    expect(html).not.toContain('<img')
    expect(importedWorkflow.safeParse({ ...example, inputs: {}, requires: [] }).success).toBe(true)
    const [runtime] = registeredCatalog.parse([{ ...example, access: 'worktree' }])
    expect(runtime.access).toBe('worktree')
    expect(runtime).not.toHaveProperty('coordination')
    expect(registeredCatalog.safeParse([{ name: 'invalid' }]).success).toBe(false)
  })

  it.each([
    { access: 'worktree' }, { runner: { ...example.runner, executor: 'other' } },
    { runner: { ...example.runner, model: 'other' } }, { runner: { ...example.runner, timeout_s: 7201 } },
    { skills: ['run'] }, { followups: ['other'] }, { renderer: 'generic' },
    { inputs: { goal: {} } }, { coordination: { prompt: '', recommend: ['other'] } },
    { sha256: 'invalid' }, { extra_action: true },
  ])('fails closed on unreviewable fields %#', change => {
    expect(importedWorkflow.safeParse({ ...example, ...change }).success).toBe(false)
  })

  it('sends the same source for preview and explicit confirmation; private data cannot follow a redirect', async () => {
    const fetcher = vi.fn(async (_url: string, _init: RequestInit) => new Response(JSON.stringify(example)))
    vi.stubGlobal('fetch', fetcher)
    const api = new KernelTransport('/pivot/api/v1')
    const signal = new AbortController().signal
    await api.registeredPlugins(signal)
    await api.importedWorkflows(signal)
    await api.previewWorkflow(source, signal)
    await api.importWorkflow(source, example.sha256, signal)
    const calls = fetcher.mock.calls
    expect(calls.map(([url]) => url)).toEqual(['', '/imports', '/preview', '/import'].map(suffix => '/pivot/api/v1/user/plugins' + suffix))
    expect(calls.map(([, init]) => init.method ?? 'GET')).toEqual(['GET', 'GET', 'POST', 'POST'])
    for (const [, init] of calls.slice(1)) {
      expect(init).toMatchObject({ mode: 'same-origin', cache: 'no-store', redirect: 'error' })
      expect(init.signal).toBe(signal)
    }
    expect(JSON.parse(String(calls[2][1].body))).toEqual({ manifest: source })
    expect(JSON.parse(String(calls[3][1].body))).toEqual({ manifest: source, sha256: example.sha256, confirm: true })
  })

  it.each([[403, '本机'], [404, '本机'], [409, '预览'], [413, '16 KiB'], [422, '校验'], [503, '未能确认']] as const)(
    'shows a bounded error instead of echoing file contents for %i', (status, message) => {
      const error = workflowError(new TransportError('private-source-text', status), true)
      expect(error).toContain(message)
      expect(error).not.toContain('private-source-text')
    },
  )
})
