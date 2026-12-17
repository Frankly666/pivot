/** Exercise the real mounted agent catalogue with an isolated transport. */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MantineProvider } from '@mantine/core'
import type { ExecutorProfileDto, ExecutorProfilesDto, JoinCodeCreatedDto, LocalSetupResultDto } from '../src/contracts/api'
import type { KernelTransport } from '../src/lib/transport'
import ExecutorsPane from '../src/features/settings/ExecutorsPane'
import { EXECUTOR_CATALOG, WORKER_CLASSES } from '../src/features/settings/executorCatalog'
import { SETTINGS_PANES } from '../src/registry/settings'
import { INITIAL_STATE } from '../src/lib/store'
import type { ConsoleDispatch } from '../src/registry/types'
import { pivotTheme } from '../src/theme/pivotTheme'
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
  code_id: 'jcd_test', join_code: 'jc_secret', expires_at: new Date(Date.now() + 1800000).toISOString(), uses: 1, ttl_s: 1800,
  command: 'magpie codex workbuddy/hy4std && python3 -m pivot_worker setup',
  prompt: '把这台机器接入执行机体系。', package_sha256: 'abc', classes: ['claude-code'],
}
const applied: LocalSetupResultDto = {
  ok: true, classes: ['claude-code'], models: { 'claude-code': 'workbuddy/hy4std' },
  steps: [{ cmd: 'magpie codex workbuddy/hy4std', ok: true }],
  error: null, stage: 'waiting_for_worker',
}

function fakeTransport(overrides: Record<string, unknown> = {}) {
  return {
    fetchWorkers: vi.fn(async () => []),
    probeAgents: vi.fn(async () => ({ 'claude-code': { installed: true, adapter: true, managed_setup: true }, codex: { installed: false, adapter: false } })),
    fetchExecutorProfiles: vi.fn(async () => profiles),
    putExecutorProfile: vi.fn(async (_cls: string, body: ExecutorProfileDto) => ({ ...body, updated_at: '2026-12-07T02:00:00Z' })),
    localExecutorSetup: vi.fn(async () => applied),
    createJoinCode: vi.fn(async () => created),
    ...overrides,
  } as unknown as KernelTransport & Record<string, ReturnType<typeof vi.fn>>
}

const noopDispatch = { setTheme: () => undefined } as unknown as ConsoleDispatch
const settings = {
  paused: false, model: 'workbuddy/hy4std', channels: [], ui_schema: [],
  model_catalog: {
    state: 'verified' as const, checked_at: null, message: '',
    models: ['workbuddy/hy4std','workbuddy/hy4flash'].map(id => ({ id, max_input_tokens: 12, image_input: false })),
  },
  model_console: { state: 'blocked' as const, embed_url: null, open_url: null, message: '' },
}
const pane = (transport: KernelTransport) => el(MantineProvider, { theme: pivotTheme, env: 'test' },
  el(ExecutorsPane, { view: { ...INITIAL_STATE, connected: true, settings }, dispatch: noopDispatch, theme: 'light', transport }))
type Node = import('./fakeDom').FakeNode
const row = (host: Node, id: string) => host.querySelector('[data-agent="' + id + '"]')!
async function open(host: Node, id = 'claude-code') {
  const target = row(host,id)
  await fire(target.querySelector('.agent-expand')!, 'click')
  return target
}
async function click(target: Node, name: string) {
  await fire(target.querySelectorAll('button').find(b => b.textContent === name)!, 'click')
}
async function setup(transport = fakeTransport(), remote = false, id = 'claude-code') {
  const write = vi.fn(async () => undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText: write } })
  const { host } = await mount(pane(transport))
  const target = await open(host,id)
  await click(target,remote ? '远程接入' : '本机配置')
  expect(transport.createJoinCode).not.toHaveBeenCalled()
  expect(transport.localExecutorSetup).not.toHaveBeenCalled()
  await click(target,remote ? '生成并复制说明' : '一键配置本机')
  return {target,transport,write}
}
afterEach(() => vi.unstubAllGlobals())
describe('执行器目录和接入', () => {
  it('设置注册、单行配置，没有批量操作', async () => {
    // 内建顺序与默认项固定，扩展项可按 order 插入；全部注册项均可挂载。
    const builtin = ['appearance','executors','safety','capabilities']
    const ids = SETTINGS_PANES.map(p => p.id)
    expect(ids.filter(id => builtin.includes(id))).toEqual(builtin)
    expect(ids[0]).toBe('appearance')
    expect(new Set(ids).size).toBe(ids.length)
    expect(SETTINGS_PANES.map(p => p.order)).toEqual([...SETTINGS_PANES].map(p => p.order).sort((a,b) => a-b))
    expect(SETTINGS_PANES.every(p => Boolean(p.pane))).toBe(true)
    expect(SETTINGS_PANES.find(p => p.id==='executors')).toMatchObject({ title:'执行器与模型', order:25 })
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    expect(transport.fetchExecutorProfiles).toHaveBeenCalledTimes(1)
    expect(host.querySelector('[data-mc="worker-page"]')).not.toBeNull()
    expect(host.querySelectorAll('.agent-row')).toHaveLength(3)
    expect(host.textContent).not.toMatch(/一键配置全部|WorkBuddy|Orca|AionUI|T3|wrk_|workbuddy\/hy4std/)
    expect(row(host,'claude-code').textContent).toContain('已安装')
    expect(row(host,'codex').textContent).toContain('未检测到')
  })
  it('各行使用 Lobe 标识', async () => {
    const { host } = await mount(pane(fakeTransport()))
    for (const id of profiles.known_classes) {
      const icon = row(host,id).querySelector('.agent-icon')!
      expect(icon.querySelector('svg')).not.toBeNull()
      expect(icon.querySelector('.worker-mark-20--fallback')).toBeNull()
    }
    expect(host.textContent).not.toContain('/assets/executors/')
  })
  it('只展示受支持的目录预设', () => {
    expect(WORKER_CLASSES).toEqual(['claude-code','codex','pi','cursor'])
    expect(EXECUTOR_CATALOG.map(e => e.id)).toEqual([...WORKER_CLASSES,'gemini','opencode','goose'])
    expect(EXECUTOR_CATALOG.map(e => e.label).join('|')).not.toMatch(/T3|Aion|Orca|WorkBuddy/)
  })
  const extra = (id: string) => fakeTransport({ fetchExecutorProfiles:vi.fn(async () => ({
    profiles:{...profiles.profiles,[id]:profile(true)},known_classes:[...profiles.known_classes,id,id],
  })) })
  it('Cursor 只有预设，不能从档案发起登记', async () => {
    const transport = extra('cursor')
    const { host } = await mount(pane(transport))
    const target = await open(host, 'cursor')
    expect(target.textContent).toContain('Cursor CLI')
    expect(target.textContent).toContain('待适配')
    expect(target.querySelector('.agent-setup')).toBeNull()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
  })
  it('未支持的执行器不会登记', async () => {
    const transport = extra('goose')
    const { host } = await mount(pane(transport))
    expect(row(host,'goose')).toBeNull()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
  })
  it('重复的档案只出现一次', async () => {
    const { host } = await mount(pane(extra('cursor')))
    expect(host.querySelectorAll('.agent-row')).toHaveLength(4)
    expect(host.querySelectorAll('[data-agent="cursor"]')).toHaveLength(1)
  })
  it('未报告适配器的 Codex 仍可编辑预设，但不能登记', async () => {
    const transport = fakeTransport()
    const { host } = await mount(pane(transport))
    const target = await open(host, 'codex')
    expect(target.textContent).toContain('未检测到对应 Worker 适配器')
    expect(target.querySelector('.agent-row-badge')!.textContent).toContain('待适配')
    expect(target.querySelector('.agent-fields')).not.toBeNull()
    expect(target.querySelector('.agent-setup')).toBeNull()
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
  })
  it('只在确认后配置 Claude Code，不把配置写入成功说成上线', async () => {
    const { target, transport, write } = await setup()
    expect(transport.localExecutorSetup).toHaveBeenCalledWith(['claude-code'],expect.stringMatching(/^cmd_/),true)
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(write).not.toHaveBeenCalled()
    expect(target.textContent).toContain('尚未验证模型调用')
    expect(target.textContent).toContain('等待这台工作机上报')
    expect(target.querySelector('.agent-row-badge')!.textContent).toContain('待接入节点')
  })
  it('一键检查只读探测和节点，不刷新或写入档案、不创建接入码', async () => {
    const transport = fakeTransport()
    const { host, unmount } = await mount(pane(transport))
    const guide = host.querySelector('[data-worker-guide]')!
    await fire(guide.querySelector('[data-worker-check]')!, 'click')
    expect(transport.fetchExecutorProfiles).toHaveBeenCalledTimes(1)
    expect(transport.fetchWorkers).toHaveBeenCalledTimes(1)
    expect(transport.probeAgents).toHaveBeenCalledTimes(2)
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(transport.putExecutorProfile).not.toHaveBeenCalled()
    expect(guide.getAttribute('data-guide-state')).toBe('missing')
    await unmount()
  })
  it.each(['local', 'remote'])('向导 %s 直达预填确认；仅确认后调用对应接入接口', async (route) => {
    const transport = fakeTransport()
    const write = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText: write } })
    const { host, unmount } = await mount(pane(transport))
    const target = row(host, 'claude-code')
    await fire(host.querySelector(`[data-guide-connect="${route}"]`)!, 'click')
    expect(target.getAttribute('data-expanded')).toBe(true)
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(write).not.toHaveBeenCalled()
    await fire(target.querySelector(`[data-setup-confirm="${route}"]`)!, 'click')
    if (route === 'local') {
      expect(transport.localExecutorSetup).toHaveBeenCalledWith(['claude-code'], expect.stringMatching(/^cmd_/), true)
      expect(transport.createJoinCode).not.toHaveBeenCalled()
      expect(target.textContent).toContain('尚未验证模型调用')
      expect(write).not.toHaveBeenCalled()
    } else {
      expect(transport.createJoinCode).toHaveBeenCalledWith(['claude-code'], '')
      expect(transport.localExecutorSetup).not.toHaveBeenCalled()
      expect(write).toHaveBeenCalledWith(created.prompt)
      expect(target.textContent).not.toContain(created.prompt)
    }
    await unmount()
  })
  it('缺少命令不显示本机快捷接入，不妨碍其他机器按需接入', async () => {
    const transport = fakeTransport({ probeAgents: async () => ({ 'claude-code': { installed: false, adapter: true } }) })
    const { host, unmount } = await mount(pane(transport))
    expect(host.querySelector('[data-guide-connect="local"]')).toBeNull()
    expect(host.querySelector('[data-guide-connect="remote"]')).not.toBeNull()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    await unmount()
  })
  it('本机错误只给可操作提示，不回显命令或敏感输出', async () => {
    const {target,write} = await setup(fakeTransport({ localExecutorSetup:vi.fn(async () => ({
      ...applied,ok:false,stage:'failed',error:'raw-command-output',
    })) }))
    expect(target.textContent).toContain('未完成配置')
    expect(target.textContent).not.toContain('raw-command-output')
    expect(target.querySelector('.settings-exec-fallback')).toBeNull()
    expect(write).not.toHaveBeenCalled()
  })
  it('没有受信本机写入能力时不提供一键配置', async () => {
    const transport = fakeTransport({ probeAgents: async () => ({ 'claude-code': {
      installed: true, adapter: true, managed_setup: false,
    } }) })
    const { host, unmount } = await mount(pane(transport))
    expect(host.querySelector('[data-guide-connect="local"]')).toBeNull()
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    await unmount()
  })
  it('远程接入只复制说明，不执行本机写入', async () => {
    const {target,transport,write} = await setup(fakeTransport(),true)
    expect(transport.createJoinCode).toHaveBeenCalledWith(['claude-code'],'')
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    expect(target.textContent).toContain('已复制')
    expect(write).toHaveBeenCalledWith(created.prompt)
  })
  it('开关携带命令 ID，使用服务端更新后的状态', async () => {
    const transport = fakeTransport()
    const {host} = await mount(pane(transport))
    const target = await open(host)
    const toggle = target.querySelector('.agent-switch')!
    await fire(toggle,'click')
    const [cls, body, commandId] = vi.mocked(transport.putExecutorProfile).mock.calls[0]!
    expect(cls).toBe('claude-code')
    expect(body.enabled).toBe(false)
    expect(body).not.toHaveProperty('updated_at')
    expect(commandId).toMatch(/^cmd_/)
    expect(toggle.getAttribute('aria-checked')).toBe(false)
    await fire(toggle,'click')
    expect(toggle.getAttribute('aria-checked')).toBe(true)
  })
  it('远程失败有中文反馈', async () => {
    const {target,write} = await setup(fakeTransport({ createJoinCode:vi.fn(async () => {
      throw new Error('未找到对应接口或资源，请确认控制面已更新后重试')
    }) }),true)
    expect(target.textContent).toContain('远程接入说明生成失败')
    expect(target.textContent).not.toContain('Not Found')
    expect(write).not.toHaveBeenCalled()
  })
  it('预览和再次复制复用一次性接入码', async () => {
    const {target,transport,write} = await setup(fakeTransport(),true)
    expect(target.textContent).not.toContain(created.prompt)
    await click(target,'查看说明（含接入码）')
    expect(target.querySelector('.settings-exec-remote__preview')!.textContent).toBe(created.prompt)
    expect(target.textContent).toContain('接入码有效期')
    await click(target,'已复制')
    expect(write).toHaveBeenCalledTimes(2)
    expect(transport.createJoinCode).toHaveBeenCalledTimes(1)
    expect(target.textContent).toContain('沿用同一接入码')
  })
  it('行切换同步引导、图标和折叠状态', async () => {
    const {host} = await mount(pane(fakeTransport()))
    const first = await open(host)
    expect(first.textContent).toContain('claude --version')
    const second = await open(host,'pi')
    expect(first.getAttribute('data-expanded')).toBe(false)
    expect(second.getAttribute('data-expanded')).toBe(true)
    expect(second.textContent).toContain('pi --version')
    expect(second.querySelector('[role="img"]')!.getAttribute('aria-label')).toBe('Pi')
  })
})
