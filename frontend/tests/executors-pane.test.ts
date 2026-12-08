/** 设置「执行机」：类预设卡片、一键本机复制命令、远程提示词，无机器清单。 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ExecutorProfileDto, ExecutorProfilesDto, JoinCodeCreatedDto } from '../src/contracts/api'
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
  command: 'curl https://host/api/v1/user/worker-bootstrap.sh | bash -s -- --join-code jc_secret',
  prompt: '把这台机器接入执行机体系。', package_sha256: 'abc', classes: ['claude-code'],
}

function fakeTransport(overrides: Record<string, unknown> = {}) {
  return {
    fetchExecutorProfiles: vi.fn(async () => profiles),
    putExecutorProfile: vi.fn(async (_cls: string, body: ExecutorProfileDto) => ({ ...body, updated_at: '2026-12-07T02:00:00Z' })),
    createJoinCode: vi.fn(async () => created),
    ...overrides,
  } as unknown as KernelTransport & Record<string, ReturnType<typeof vi.fn>>
}

const noopDispatch = { setTheme: () => undefined } as unknown as ConsoleDispatch
const pane = (transport: KernelTransport) => el(ExecutorsPane, { view: INITIAL_STATE, dispatch: noopDispatch, theme: 'light', transport })
const buttonWith = (host: { querySelectorAll: (s: string) => unknown[] }, text: string) =>
  (host.querySelectorAll('button') as unknown as { textContent: string }[]).find((b) => b.textContent === text)!
const cardOf = (host: { querySelectorAll: (s: string) => unknown[] }, label: string) =>
  (host.querySelectorAll('section') as unknown as { getAttribute(n: string): string | null; textContent: string; querySelectorAll(s: string): unknown[] }[])
    .find((s) => s.getAttribute('aria-label') === label)!

afterEach(() => { vi.unstubAllGlobals() })

describe('执行机面板', () => {
  it('注册为第三栏且只有类预设卡片，没有逐台机器清单', async () => {
    expect(SETTINGS_PANES.map((p) => p.id)).toEqual(['appearance', 'executors', 'safety'])
    expect(SETTINGS_PANES.find((p) => p.id === 'executors')).toMatchObject({ title: '执行机', order: 25 })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    expect(transport.fetchExecutorProfiles).toHaveBeenCalledTimes(1)
    expect(host.querySelectorAll('section').map((s: unknown) => (s as { getAttribute(n: string): string | null }).getAttribute('aria-label')))
      .toEqual(['Claude Code', 'Codex', 'Pi', '远程配置说明'])
    expect(host.querySelector('.settings-exec-hint')!.textContent).toContain('按工具类一键接入 Magpie 并形成执行机；远程机器复制「远程配置说明」交给那边的 AI 完成配置。')
    expect(host.querySelector('.settings-exec-hint')!.textContent).toContain('以后新增工具')
    const html = host.querySelectorAll('[class]').map((n: unknown) => (n as { className: string }).className).join(' ')
    expect(host.textContent).not.toContain('wrk_')
    expect(html).not.toMatch(/worker-list|worker-inventory|worker-row|machine-list/)
    expect(host.textContent).not.toMatch(/T3|Orca|Stop/)
  })

  it('点「一键本机配置」只为该类生成接入码并复制 command', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    await fire(buttonWith(cardOf(host, 'Codex'), '一键本机配置') as never, 'click')
    expect(transport.createJoinCode).toHaveBeenCalledWith(['codex'], '')
    expect(writeText).toHaveBeenCalledWith(created.command)
    expect(cardOf(host, 'Codex').textContent).toContain('已复制「Codex」本机配置命令，粘贴到本机终端执行即可。')
    // 服务端渲染的命令与提示词全文都不落到界面上。
    expect(host.textContent).not.toContain(created.command)
    expect(host.textContent).not.toContain(created.prompt)
  })

  it('点「复制远程配置说明」复制 prompt，并给出中文反馈', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    await fire(buttonWith(cardOf(host, 'Claude Code'), '复制远程配置说明') as never, 'click')
    expect(transport.createJoinCode).toHaveBeenCalledWith(['claude-code'], '')
    expect(writeText).toHaveBeenCalledWith(created.prompt)
    expect(cardOf(host, 'Claude Code').textContent).toContain('已复制「Claude Code」远程配置说明，请粘贴给远程机器上的 AI，由它完成配置。')
  })

  it('停用/启用走 PUT 且携带 X-Command-Id，卡片状态跟随服务端', async () => {
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    await fire(buttonWith(cardOf(host, 'Claude Code'), '停用') as never, 'click')
    const [cls, body, commandId] = (transport.putExecutorProfile as unknown as ReturnType<typeof vi.fn>).mock.calls[0] as unknown as [string, ExecutorProfileDto, string]
    expect(cls).toBe('claude-code')
    expect(body.enabled).toBe(false)
    expect(commandId).toMatch(/^cmd_/)
    expect(body).not.toHaveProperty('updated_at')
    expect(cardOf(host, 'Claude Code').textContent).toContain('已停用')
    expect(cardOf(host, 'Claude Code').textContent).toContain('「Claude Code」已停用。')
    await fire(buttonWith(cardOf(host, 'Claude Code'), '启用') as never, 'click')
    expect(cardOf(host, 'Claude Code').textContent).toContain('已启用')
  })

  it('全部已启用类一次性生成，失败给中文错误状态', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    const row = host.querySelectorAll('.settings-row').find((n: unknown) => (n as { textContent: string }).textContent.includes('一键配置全部已启用类'))!
    await fire((row as unknown as { querySelectorAll: (s: string) => unknown[] }).querySelectorAll('button')[0] as never, 'click')
    expect(transport.createJoinCode).toHaveBeenCalledWith(['claude-code', 'codex'], '')
    expect(writeText).toHaveBeenCalledWith(created.command)

    const failing = fakeTransport({ createJoinCode: vi.fn(async () => { throw new Error('接入码已达上限') }) })
    const { host: failed } = await mount(pane(failing))
    await fire(buttonWith(cardOf(failed, 'Pi'), '复制远程配置说明') as never, 'click')
    expect(cardOf(failed, 'Pi').textContent).toContain('复制失败：接入码已达上限')
    expect(writeText).toHaveBeenCalledTimes(1)
  })

  it('远程配置说明：复制后展示全文预览与适用工具类，再次复制沿用同一接入码', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    const remoteSection = () => (host.querySelectorAll('section') as unknown as { getAttribute(n: string): string | null; textContent: string; querySelector(s: string): unknown }[])
      .find((n) => n.getAttribute('aria-label') === '远程配置说明')!
    expect(remoteSection().textContent).toContain('这里会显示说明全文')
    await fire(buttonWith(cardOf(host, 'Claude Code'), '复制远程配置说明') as never, 'click')
    expect(host.querySelector('.settings-exec-remote__preview')).not.toBeNull()
    expect((host.querySelector('.settings-exec-remote__preview') as { textContent: string }).textContent).toBe(created.prompt)
    expect(remoteSection().textContent).toContain('适用工具类：Claude Code')
    expect(remoteSection().textContent).toContain('接入码有效期至')
    expect(buttonWith(cardOf(host, 'Claude Code'), '已复制')).toBeTruthy()
    await fire(buttonWith(remoteSection() as never, '再次复制') as never, 'click')
    expect(transport.createJoinCode).toHaveBeenCalledTimes(1)
    expect(writeText).toHaveBeenCalledTimes(2)
    expect(writeText).toHaveBeenLastCalledWith(created.prompt)
    expect(remoteSection().textContent).toContain('已再次复制「Claude Code」远程配置说明（沿用同一接入码）。')
  })

  it('剪贴板失败时仍保留远程配置说明预览，提示手动复制', async () => {
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn(async () => { throw new Error('denied') }) } })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    await fire(buttonWith(cardOf(host, 'Pi'), '复制远程配置说明') as never, 'click')
    expect(cardOf(host, 'Pi').textContent).toContain('远程配置说明已生成，但未能写入剪贴板')
    expect(host.querySelector('.settings-exec-remote__preview')!.textContent).toBe(created.prompt)
  })
})
