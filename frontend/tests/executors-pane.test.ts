/** 设置「执行机」：左列表/右详情；本机走 executor-local-setup，远程才复制。 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ExecutorProfileDto, ExecutorProfilesDto, JoinCodeCreatedDto, LocalSetupResultDto } from '../src/contracts/api'
import type { KernelTransport } from '../src/lib/transport'
import ExecutorsPane from '../src/features/settings/ExecutorsPane'
import { SETTINGS_PANES } from '../src/registry/settings'
import { INITIAL_STATE } from '../src/lib/store'
import type { ConsoleDispatch } from '../src/registry/types'
import { el, fire, mount } from './interactionHarness'

const profile = (enabled: boolean): ExecutorProfileDto => ({
  model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash', allowed_access: ['readonly'],
  max_concurrent: 1, timeout_s: 900, effort: 'low', heartbeat_interval_s: 5, enabled, updated_at: '2026-12-07T00:00:00Z',
})
const profiles: ExecutorProfilesDto = {
  known_classes: ['claude-code', 'codex', 'pi'],
  profiles: { 'claude-code': profile(true), codex: profile(true), pi: profile(false) },
}
const created: JoinCodeCreatedDto = {
  code_id: 'jcd_test', join_code: 'jc_secret', expires_at: '2026-12-07T01:00:00Z', uses: 1, ttl_s: 1800,
  command: 'magpie codex workbuddy/hy4std && python3 -m pivot_worker setup',
  prompt: '把这台机器接入执行机体系。', package_sha256: 'abc', classes: ['claude-code'],
}
const applied: LocalSetupResultDto = {
  ok: true, classes: ['codex'], models: { codex: 'workbuddy/hy4std' },
  steps: [{ cmd: 'magpie codex workbuddy/hy4std', ok: true }],
  error: null, command: null,
}

function fakeTransport(overrides: Record<string, unknown> = {}) {
  return {
    fetchExecutorProfiles: vi.fn(async () => profiles),
    putExecutorProfile: vi.fn(async (_cls: string, body: ExecutorProfileDto) => ({ ...body, updated_at: '2026-12-07T02:00:00Z' })),
    localExecutorSetup: vi.fn(async () => applied),
    createJoinCode: vi.fn(async () => created),
    ...overrides,
  } as unknown as KernelTransport & Record<string, ReturnType<typeof vi.fn>>
}

const noopDispatch = { setTheme: () => undefined } as unknown as ConsoleDispatch
const pane = (transport: KernelTransport) => el(ExecutorsPane, { view: INITIAL_STATE, dispatch: noopDispatch, theme: 'light', transport })
const buttonWith = (host: { querySelectorAll: (s: string) => unknown[] }, text: string) =>
  (host.querySelectorAll('button') as unknown as { textContent: string }[]).find((b) => b.textContent === text)!
const detail = (host: { querySelector: (s: string) => unknown }) => host.querySelector('.settings-exec-layout__detail') as { textContent: string; querySelectorAll(s: string): unknown[]; querySelector(s: string): unknown }

afterEach(() => { vi.unstubAllGlobals() })

describe('执行机面板', () => {
  it('注册为第三栏且为左列表/右详情，没有三卡片与批量双按钮', async () => {
    expect(SETTINGS_PANES.map((p) => p.id)).toEqual(['appearance', 'executors', 'safety'])
    expect(SETTINGS_PANES.find((p) => p.id === 'executors')).toMatchObject({ title: '执行机', order: 25 })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    expect(transport.fetchExecutorProfiles).toHaveBeenCalledTimes(1)
    expect(host.querySelector('.settings-exec-layout')).not.toBeNull()
    expect(host.querySelectorAll('.settings-exec-layout__row')).toHaveLength(3)
    expect(host.querySelector('.settings-exec-card')).toBeNull()
    expect(host.textContent).not.toContain('一键配置全部已启用类')
    expect(host.querySelector('.settings-exec-hint')!.textContent).toContain('本机一键会写入 Magpie')
    expect(host.textContent).toContain('混元4 标准')
    expect(host.textContent).not.toContain('workbuddy/hy4std')
    expect(host.textContent).not.toMatch(/WorkBuddy|Orca|AionUI|T3|\/login/)
    expect(host.textContent).not.toContain('wrk_')
  })

  it('点「一键配置本机」走 localExecutorSetup，不调 clipboard / join-codes', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    const rows = host.querySelectorAll('.settings-exec-layout__row') as unknown as { textContent: string }[]
    const codexRow = rows.find((r) => r.textContent.includes('Codex'))!
    await fire(codexRow as never, 'click')
    await fire(buttonWith(detail(host), '一键配置本机') as never, 'click')
    expect(transport.localExecutorSetup).toHaveBeenCalledWith(['codex'], expect.stringMatching(/^cmd_/), true)
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(writeText).not.toHaveBeenCalled()
    expect(detail(host).textContent).toContain('已在本机接好 Magpie 并形成执行机')
    expect(detail(host).textContent).toContain('混元4 标准')
    expect(host.textContent).not.toContain(created.command)
  })

  it('本机失败时展示复制命令回落，不伪装成成功', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport({
      localExecutorSetup: vi.fn(async (): Promise<LocalSetupResultDto> => ({
        ok: false, classes: ['pi'], models: { pi: 'workbuddy/hy4std' },
        steps: [{ cmd: 'magpie pi workbuddy/hy4std', ok: false, stderr_excerpt: 'gateway down' }],
        error: 'Magpie 绑定失败：gateway down',
        command: 'magpie pi workbuddy/hy4std && curl bootstrap',
      })),
    })
    const { host } = await mount(pane(transport))
    const rows = host.querySelectorAll('.settings-exec-layout__row') as unknown as { textContent: string }[]
    await fire(rows.find((r) => r.textContent.includes('Pi')) as never, 'click')
    await fire(buttonWith(detail(host), '一键配置本机') as never, 'click')
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(writeText).not.toHaveBeenCalled()
    expect(detail(host).textContent).toContain('本机配置未完成')
    expect(host.querySelector('.settings-exec-fallback')).not.toBeNull()
    await fire(buttonWith(detail(host), '复制命令') as never, 'click')
    expect(writeText).toHaveBeenCalledWith('magpie pi workbuddy/hy4std && curl bootstrap')
  })

  it('点「复制远程配置说明」仍复制 prompt，并给出中文反馈', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport({
      createJoinCode: vi.fn(async () => ({ ...created, classes: ['claude-code'] })),
    })
    const { host } = await mount(pane(transport))
    await fire(buttonWith(detail(host), '复制远程配置说明') as never, 'click')
    expect(transport.createJoinCode).toHaveBeenCalledWith(['claude-code'], '')
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    expect(writeText).toHaveBeenCalledWith(created.prompt)
    expect(detail(host).textContent).toContain('已复制「Claude Code」远程配置说明')
    expect(host.querySelector('.settings-exec-remote__preview')!.textContent).toBe(created.prompt)
  })

  it('停用/启用走 PUT 且携带 X-Command-Id，详情状态跟随服务端', async () => {
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    await fire(buttonWith(detail(host), '停用') as never, 'click')
    const [cls, body, commandId] = (transport.putExecutorProfile as unknown as ReturnType<typeof vi.fn>).mock.calls[0] as unknown as [string, ExecutorProfileDto, string]
    expect(cls).toBe('claude-code')
    expect(body.enabled).toBe(false)
    expect(commandId).toMatch(/^cmd_/)
    expect(body).not.toHaveProperty('updated_at')
    expect(detail(host).textContent).toContain('已停用')
    expect(detail(host).textContent).toContain('「Claude Code」已停用。')
    await fire(buttonWith(detail(host), '启用') as never, 'click')
    expect(detail(host).textContent).toContain('已启用')
  })

  it('远程 Not Found 被可读化，不裸显 Starlette 文案', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const failingRemote = fakeTransport({
      createJoinCode: vi.fn(async () => { throw new Error('未找到对应接口或资源，请确认控制面已更新后重试') }),
    })
    const { host: failed } = await mount(pane(failingRemote))
    await fire(buttonWith(detail(failed), '复制远程配置说明') as never, 'click')
    expect(detail(failed).textContent).toContain('复制失败：未找到对应接口或资源')
    expect(detail(failed).textContent).not.toMatch(/(^|[^成])Not Found/)
  })

  it('远程配置说明：复制后展示全文预览，再次复制沿用同一接入码', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    await fire(buttonWith(detail(host), '复制远程配置说明') as never, 'click')
    expect(host.querySelector('.settings-exec-remote__preview')).not.toBeNull()
    expect(host.querySelector('.settings-exec-remote__meta')!.textContent).toContain('适用工具类：Claude Code')
    await fire(buttonWith(detail(host), '再次复制') as never, 'click')
    expect(transport.createJoinCode).toHaveBeenCalledTimes(1)
    expect(writeText).toHaveBeenCalledTimes(2)
    expect(writeText).toHaveBeenLastCalledWith(created.prompt)
    expect(detail(host).textContent).toContain('已再次复制「Claude Code」远程配置说明（沿用同一接入码）。')
  })

  it('切换选中行更新详情标题与图标', async () => {
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    const labelOf = () => (host.querySelector('.settings-exec-layout__detail') as { getAttribute(n: string): string | null }).getAttribute('aria-label')
    expect(labelOf()).toBe('Claude Code')
    const rows = host.querySelectorAll('.settings-exec-layout__row') as unknown as { textContent: string }[]
    await fire(rows.find((r) => r.textContent.includes('Pi')) as never, 'click')
    expect(labelOf()).toBe('Pi')
    expect(detail(host).textContent).toContain('已停用')
  })
})
