import { createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { IntranetAgentHub } from '../src/features/settings/IntranetAgentHub'
import { INITIAL_STATE } from '../src/lib/store'
import { fire, mount } from './interactionHarness'

const BASE_PROFILE = {
  model: 'workbuddy/hy4std',
  fallback_model: 'workbuddy/hy4flash',
  allowed_access: ['readonly'],
  max_concurrent: 1,
  timeout_s: 900,
  effort: 'low' as const,
  heartbeat_interval_s: 5,
  enabled: true,
  updated_at: '2026-12-28T12:00:00Z',
}

const ALL_IDS = ['claude-code', 'codex', 'pi', 'cursor', 'gemini', 'opencode', 'goose']

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('IntranetAgentHub', () => {
  it('renders all 7 official agents, shows online status, saves toggle and generates remote join code', async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/cloud/status')) {
        return new Response(JSON.stringify({
          catalog_state: 'verified',
          selected: 'workbuddy/hy4std',
          verified_at: '2026-12-28T12:00:00Z',
          models: ['workbuddy/hy4std', 'workbuddy/hy4flash'],
          worker: 'unavailable',
        }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    vi.stubGlobal('fetch', fetcher)

    const profiles = Object.fromEntries(ALL_IDS.map((id) => [id, { ...BASE_PROFILE }]))
    const putExecutorProfile = vi.fn(async (_id: string, req: typeof BASE_PROFILE) => ({ ...req, updated_at: '2026-12-28T12:01:00Z' }))
    const createJoinCode = vi.fn(async () => ({
      code_id: 'jcd_1',
      join_code: 'jc_secret',
      expires_at: '2026-12-28T13:00:00Z',
      uses: 1,
      ttl_s: 1800,
      command: 'curl -fsSL https://example.test/worker-bootstrap.sh | bash',
      prompt: '',
      package_sha256: 'a'.repeat(64),
      classes: ['claude-code', 'codex', 'gemini'],
    }))
    const transport = {
      fetchExecutorProfiles: vi.fn(async () => ({ known_classes: ['claude-code', 'codex', 'pi', 'cursor'], profiles })),
      fetchWorkers: vi.fn(async () => [{
        id: 'wrk_cvm',
        name: '本机 CVM',
        capacity: 2,
        paused: false,
        revoked: false,
        last_seen_at: new Date().toISOString(),
        labels: { os: 'linux', coordinator_v1: true, 'executor:claude-code': '2.1.100', 'executor:gemini': '0.18.0' },
      }]),
      putExecutorProfile,
      autoConfigureExecutors: vi.fn(async () => ({
        ok: true,
        main_model: 'workbuddy/hy4.1-flash',
        verified_model_count: 4,
        healed_count: 3,
        ready_agents: [{
          id: 'claude-code', label: 'Claude Code', model: 'anthropic/claude-opus-5.5',
          fallback_model: 'workbuddy/hy4.1-flash', allowed_access: ['readonly', 'worktree'],
          online_version: '2.1.100', hosts: ['本机 CVM'],
        }],
        unavailable_agents: [],
        online_hosts: ['本机 CVM'],
        routing: { default_executor: null, priority: ['claude-code', 'codex'] },
        summary: '已完成一键自动配齐：主脑 workbuddy/hy4.1-flash，共 1 个 Agent 就绪。',
      })),
      fetchExecutorRouting: vi.fn(async () => ({ default_executor: null, priority: ['claude-code', 'codex'] })),
      putExecutorRouting: vi.fn(async (body: { default_executor: string | null }) => ({ default_executor: body.default_executor, priority: ['claude-code', 'codex'] })),
      probeAgents: vi.fn(async () => ({
        cursor: { installed: true, adapter: true, login_required: true },
        codex: { installed: false, adapter: true, login_required: false },
      })),
      createJoinCode,
      listJoinCodes: vi.fn(async () => []),
      revokeJoinCode: vi.fn(async () => ({ code_id: 'jcd_1', revoked: true })),
    }
    const dispatch = {
      refreshModels: vi.fn(async () => undefined),
      observeWorkers: vi.fn(),
      toggleWorker: vi.fn(async () => undefined),
    }

    const { host, rerender, unmount } = await mount(createElement(IntranetAgentHub, {
      view: INITIAL_STATE,
      dispatch,
      transport: transport as never,
      onOpenMagpie: vi.fn(),
    }))
    try {
      for (const id of ALL_IDS) {
        expect(host.querySelector(`[data-iah-agent="${id}"]`)).not.toBeNull()
      }
      expect(host.querySelector('[data-iah-agent="claude-code"]')?.getAttribute('data-online')).toBe('true')
      expect(host.querySelector('[data-iah-agent="gemini"]')?.getAttribute('data-online')).toBe('true')
      expect(host.querySelector('[data-iah-agent="goose"]')?.getAttribute('data-online')).toBeNull()
      expect(host.querySelector('[data-ready-count]')?.getAttribute('data-ready-count')).toBe(2)
      expect(host.querySelector('[data-online-count]')?.getAttribute('data-online-count')).toBe(1)
      expect(host.textContent).toContain('本机 CVM')
      expect(host.querySelector('[data-iah-agent="cursor"]')?.textContent).toContain('已安装 · 需登录')
      expect(transport.probeAgents).toHaveBeenCalledWith(undefined, true)

      const geminiToggle = host.querySelector('[aria-label="启用 Gemini CLI"]')!
      await fire(geminiToggle, 'click')
      expect(putExecutorProfile).toHaveBeenCalledWith(
        'gemini',
        expect.objectContaining({ enabled: false }),
        expect.any(String),
      )
      expect(host.querySelector('[data-ready-count]')?.getAttribute('data-ready-count')).toBe(1)

      await rerender(createElement(IntranetAgentHub, {
        view: {
          ...INITIAL_STATE,
          workers: [{
            id: 'wrk_cvm', name: '本机 CVM', capacity: 2, paused: false, revoked: false,
            last_seen_at: new Date().toISOString(),
            labels: {
              os: 'linux', coordinator_v1: true,
              'executor:claude-code': '2.1.100', 'executor:codex': '0.180.0', 'executor:pi': '0.73.1',
            },
          }],
        },
        dispatch, transport: transport as never, onOpenMagpie: vi.fn(),
      }))
      expect(host.querySelector('[data-ready-count]')?.getAttribute('data-ready-count')).toBe(3)

      const cursorExpand = host.querySelector('[aria-label="配置 Cursor CLI"]')!
      await fire(cursorExpand, 'click')
      expect(host.querySelector('[data-iah-agent="cursor"]')?.textContent).toContain('cursor-agent login')

      const autoBtn = host.querySelector('[data-auto-configure]')!
      await fire(autoBtn, 'click')
      expect(transport.autoConfigureExecutors).toHaveBeenCalled()
      expect(host.querySelector('[data-auto-configure-result]')?.textContent).toContain('已完成一键自动配齐')

      const geminiExpand = host.querySelector('[aria-label="配置 Gemini CLI"]')!
      await fire(geminiExpand, 'click')
      const worktreeSwitch = host.querySelector('[aria-label="Gemini CLI 允许改代码（worktree）"]')!
      await fire(worktreeSwitch, 'click')
      expect(putExecutorProfile).toHaveBeenCalledWith(
        'gemini',
        expect.objectContaining({ allowed_access: ['readonly', 'worktree'] }),
        expect.any(String),
      )

      const generateBtn = host.querySelectorAll('button').find((btn) => btn.textContent?.includes('生成接入命令'))!
      await fire(generateBtn, 'click')
      expect(createJoinCode).toHaveBeenCalled()
      expect(host.textContent).toContain('worker-bootstrap.sh')
    } finally {
      unmount()
    }
  })
})
