import { act, createElement, type ComponentType } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { isRestrictedCloud } from '../src/lib/cloud'
import { KernelTransport } from '../src/lib/transport'
import { INITIAL_STATE } from '../src/lib/store'
import type { ScreenProps } from '../src/registry/types'
import { IntranetAgentHub } from '../src/features/settings/IntranetAgentHub'
import { ToolRunsRow } from '../src/plugins/daily/DailyToolCards'
import { fire, mount } from './interactionHarness'

const { default: Daily } = await import('../src/plugins/daily/Daily')

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 25))
  })
}

class FakeEventSource {
  static last: FakeEventSource | null = null
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(public url: string) {
    FakeEventSource.last = this
  }
  addEventListener() {}
  close() {}
}

function stubIntranetMeta() {
  const real = document.querySelector.bind(document)
  return vi.spyOn(document, 'querySelector').mockImplementation((selector: string) => {
    if (selector === 'meta[name="pivot-cloud"][content="1"]') return {} as Element
    if (selector === 'meta[name="pivot-intranet-http"][content="1"]') return {} as Element
    return real(selector)
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  try {
    sessionStorage.clear()
  } catch {
    // ignore
  }
})

describe('Intranet Codex Daily & Quick Config', () => {
  it('treats intranet-http as unrestricted and routes Daily writes with JSON body', async () => {
    const meta = stubIntranetMeta()
    const fetch = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetch)
    try {
      expect(isRestrictedCloud()).toBe(false)
      const transport = new KernelTransport('/pivot2/api/v1')
      const threadId = '11111111-1111-4111-8111-111111111111'
      const clientId = '22222222-2222-4222-8222-222222222222'
      await transport.ask(threadId, { client_message_id: clientId, text: 'hello', attachments: [], mode: 'codex' })
      await transport.stopDaily(threadId, 'trn_9')
      await transport.applyDailyProposal(threadId, 'prop_1')
      await transport.uploadAttachment(new Blob(['hi']), 'note.txt', undefined, threadId)

      expect(fetch.mock.calls.map(([url]) => String(url))).toEqual([
        `/pivot2/api/v1/user/daily/${threadId}`,
        `/pivot2/api/v1/user/daily/${threadId}/stop?turn_id=trn_9`,
        `/pivot2/api/v1/user/daily/${threadId}/proposals/prop_1/apply`,
        `/pivot2/api/v1/user/daily/${threadId}/attachments`,
      ])
      expect(JSON.parse(String(fetch.mock.calls[0]?.[1]?.body))).toMatchObject({ mode: 'codex' })
      expect(fetch.mock.calls[1]?.[1]?.body).toBe('{}')
      expect(fetch.mock.calls[2]?.[1]?.body).toBe('{}')
    } finally {
      meta.mockRestore()
    }
  })

  it('unlocks Codex mode, model picker, starter chips, and quick config button on intranet Daily', async () => {
    const meta = stubIntranetMeta()
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', vi.fn(async () => new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } })))
    const onOpenDailyConfig = vi.fn()
    const DailyComp = Daily as ComponentType<Partial<ScreenProps>>
    const { host, unmount } = await mount(createElement(DailyComp, {
      mission: { onOpenDailyConfig } as unknown as ScreenProps['mission'],
    }))
    try {
      await flush()
      expect(host.textContent).not.toContain('仅用于问答，不会创建任务或读取工作内容')
      expect(host.textContent).toContain('工作 · Codex')
      expect(host.textContent).toContain('一键诊断并配置环境')
      const quickBtn = Array.from(host.querySelectorAll('button')).find(btn => btn.textContent?.includes('一键配置'))
      expect(quickBtn).toBeTruthy()
      await fire(quickBtn!, 'click')
      expect(onOpenDailyConfig).toHaveBeenCalledWith(undefined, 'codex')
    } finally {
      unmount()
      meta.mockRestore()
    }
  })

  it('renders ToolRunsRow command output cards cleanly', async () => {
    const { host, unmount } = await mount(createElement(ToolRunsRow, {
      block: {
        kind: 'tool_runs',
        items: [{
          id: 'tr_1',
          kind: 'command',
          label: '命令退出码 0',
          ok: true,
          command: 'node -v',
          cwd: '/srv/workspace',
          exit_code: 0,
          duration_ms: 42,
          output: 'v22.14.0',
        }],
      },
    }))
    try {
      expect(host.textContent).toContain('已执行 1 项操作')
      expect(host.textContent).toContain('$ node -v')
      expect(host.textContent).toContain('exit 0')
      const toggle = Array.from(host.querySelectorAll('button')).find(btn => btn.textContent?.includes('查看输出'))
      expect(toggle).toBeTruthy()
      await fire(toggle!, 'click')
      expect(host.textContent).toContain('v22.14.0')
    } finally {
      unmount()
    }
  })

  it('renders 一键对话配置 button in IntranetAgentHub and jumps to Codex mode', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      catalog_state: 'verified', selected: 'workbuddy/hy4std', verified_at: '2026-12-28T12:00:00Z',
      models: ['workbuddy/hy4std'], worker: 'unavailable',
    }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
    const onOpenDailyConfig = vi.fn()
    const transport = {
      fetchExecutorProfiles: vi.fn(async () => ({ known_classes: ['claude-code'], profiles: {} })),
      fetchWorkers: vi.fn(async () => []),
    } as unknown as KernelTransport
    const { host, unmount } = await mount(createElement(IntranetAgentHub, {
      view: INITIAL_STATE,
      dispatch: { refreshModels: vi.fn(), observeWorkers: vi.fn(), toggleWorker: vi.fn() },
      transport,
      onOpenDailyConfig,
    }))
    try {
      await flush()
      const btn = Array.from(host.querySelectorAll('button')).find(item => item.textContent?.includes('一键对话配置'))
      expect(btn).toBeTruthy()
      await fire(btn!, 'click')
      expect(onOpenDailyConfig).toHaveBeenCalledWith(undefined, 'codex')
    } finally {
      unmount()
    }
  })
})
