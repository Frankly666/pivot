/** Exercise the real mounted agent catalogue with an isolated transport. */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { MantineProvider } from '@mantine/core'
import type { ExecutorProfileDto, ExecutorProfilesDto, JoinCodeCreatedDto, LocalSetupResultDto } from '../src/contracts/api'
import type { KernelTransport } from '../src/lib/transport'
import ExecutorsPane from '../src/features/settings/ExecutorsPane'
import { CloudSetup } from '../src/features/settings/CloudSetup'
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

const observeWorkers = vi.fn()
const noopDispatch = { setTheme: () => undefined, observeWorkers } as unknown as ConsoleDispatch
const settings = {
  paused: false, model: 'workbuddy/hy4std', channels: [], ui_schema: [],
  model_catalog: {
    state: 'verified' as const, checked_at: null, message: '',
    models: ['workbuddy/hy4std','workbuddy/hy4flash'].map(id => ({ id, max_input_tokens: 12, image_input: false })),
  },
  model_console: { state: 'blocked' as const, embed_url: null, open_url: null, message: '' },
}
const pane = (transport: KernelTransport, connected = true, workers = INITIAL_STATE.workers) => el(MantineProvider, { theme: pivotTheme, env: 'test' },
  el(ExecutorsPane, { view: { ...INITIAL_STATE, connected, workers, settings }, dispatch: noopDispatch, theme: 'light', transport }))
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
    expect(transport.localExecutorSetup).toHaveBeenCalledWith(['claude-code'],expect.stringMatching(/^cmd_/),true,true)
    expect(transport.createJoinCode).not.toHaveBeenCalled()
    expect(write).not.toHaveBeenCalled()
    expect(target.textContent).toContain('尚未验证模型调用')
    expect(target.textContent).toContain('等待这台工作机上报')
    expect(target.querySelector('.agent-row-badge')!.textContent).toContain('待接入')
  })
  it('行头一键接入支持已装未配与未安装工具，并如实显示 Cursor 登录提示', async () => {
    const transport = fakeTransport({
      probeAgents: vi.fn(async () => ({
        'claude-code': { installed: true, adapter: true, managed_setup: true },
        codex: { installed: false, adapter: true, managed_setup: true },
        pi: { installed: true, adapter: true, managed_setup: true },
        cursor: { installed: true, adapter: true, managed_setup: true },
      })),
      fetchExecutorProfiles: vi.fn(async () => ({
        known_classes: ['claude-code', 'codex', 'pi', 'cursor'],
        profiles: { 'claude-code': profile(true), codex: profile(true), pi: profile(true), cursor: profile(true) },
      })),
      localExecutorSetup: vi.fn(async (classes: readonly string[]) => classes[0] === 'cursor'
        ? { ok: false, classes: ['cursor'], models: {}, steps: [], error: 'CURSOR_AUTH_REQUIRED', stage: 'failed' }
        : { ok: true, classes: [...classes], models: { [classes[0]!]: 'workbuddy/hy4std' }, steps: [], error: null, stage: 'waiting_for_worker' }),
    })
    const { host, unmount } = await mount(pane(transport))
    try {
      const codexBtn = row(host, 'codex').querySelector('[data-agent-connect="codex"]')!
      expect(codexBtn.textContent).toContain('一键接入')
      await fire(codexBtn, 'click')
      expect(transport.localExecutorSetup).toHaveBeenCalledWith(['codex'], expect.stringMatching(/^cmd_/), true, true)
      expect(row(host, 'codex').textContent).toContain('等待工作机上报')
      const cursorBtn = row(host, 'cursor').querySelector('[data-agent-connect="cursor"]')!
      await fire(cursorBtn, 'click')
      expect(row(host, 'cursor').textContent).toContain('cursor-agent login')
    } finally {
      await unmount()
    }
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
      expect(transport.localExecutorSetup).toHaveBeenCalledWith(['claude-code'], expect.stringMatching(/^cmd_/), true, true)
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
  it('同时缺少命令和已验证模型时仍能打开官方安装指引', async () => {
    const transport = fakeTransport({
      probeAgents: async () => ({ 'claude-code': { installed: false, adapter: true } }),
      fetchExecutorProfiles: async () => ({
        ...profiles, profiles: { ...profiles.profiles, 'claude-code': { ...profile(true), model: 'unverified/model' } },
      }),
    })
    const { host, unmount } = await mount(pane(transport))
    const guide = host.querySelector('[data-worker-guide]')!
    expect(guide.textContent).toContain('前往模型目录')
    expect(guide.querySelector('[data-guide-connect]')).toBeNull()
    await click(guide, '查看安装指引')
    expect(row(host, 'claude-code').querySelector('.agent-guide')?.textContent).toContain('官方安装指南')
    expect(transport.localExecutorSetup).not.toHaveBeenCalled()
    expect(transport.createJoinCode).not.toHaveBeenCalled()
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
  it('状态标题区分控制面断线和缺少已验证模型', async () => {
    const offlineTransport = fakeTransport()
    const offline = el(MantineProvider, { theme: pivotTheme, env: 'test' }, el(ExecutorsPane, {
      view: { ...INITIAL_STATE, connected: false, settings }, dispatch: noopDispatch, theme: 'light', transport: offlineTransport,
    }))
    const { host: offlineHost, unmount: unmountOffline } = await mount(offline)
    await vi.waitFor(() => expect(offlineHost.querySelector('[data-worker-guide]')?.querySelector('.worker-guide__result')?.querySelector('strong')?.textContent).toBe('控制面连接中断'))
    await unmountOffline()

    const missingModel = fakeTransport({ fetchExecutorProfiles: vi.fn(async () => ({
      ...profiles, profiles: { ...profiles.profiles, 'claude-code': { ...profile(true), model: 'unverified/model' } },
    })) })
    const { host, unmount } = await mount(pane(missingModel))
    await vi.waitFor(() => expect(host.querySelector('[data-worker-guide]')?.querySelector('.worker-guide__result')?.querySelector('strong')?.textContent).toBe('缺少已验证模型'))
    expect(host.querySelector('[aria-label="前往模型目录配置执行模型"]')).not.toBeNull()
    await unmount()
  })
  it('未选定目标机器但已有在线节点时提示选定节点而非未上报', async () => {
    const online = {
      id: 'ready-worker', name: 'Ready worker', capacity: 1, revoked: false, paused: false,
      last_seen_at: new Date().toISOString(),
      labels: { coordinator_v1: true, readonly_only: true, 'executor:claude-code': '2.0', os: 'darwin' },
    }
    const transport = fakeTransport({ fetchWorkers: vi.fn(async () => [online]) })
    const { host, unmount } = await mount(pane(transport, true, [online]))
    const guide = host.querySelector('[data-worker-guide]')!
    const result = guide.querySelector('.worker-guide__result')!
    await vi.waitFor(() => expect(result.querySelector('strong')?.textContent).toBe('已连接 1 台设备'))
    expect(result.textContent).not.toContain('工作机未启动或未上报')
    expect(result.textContent).toContain('当前有 1 台设备在线')
    await unmount()
  })
  it('本机配置成功后自动复查节点状态', async () => {
    const transport = fakeTransport()
    await setup(transport)
    expect(transport.fetchWorkers).toHaveBeenCalled()
  })
  it('复用节点只接受本次配置后的只读心跳，断线后清除接入状态', async () => {
    const since = new Date(Date.now() - 1_000).toISOString()
    const online = {
      id: 'configured-worker', name: 'Configured worker', capacity: 1, revoked: false, paused: false,
      last_seen_at: new Date().toISOString(),
      labels: { coordinator_v1: true, readonly_only: true, 'executor:claude-code': '2.0' },
    }
    let worker = { ...online, last_seen_at: new Date(Date.now() - 2_000).toISOString() }
    const transport = fakeTransport({
      localExecutorSetup: async () => ({ ...applied, worker_id: online.id, observation_since: since }),
      fetchWorkers: vi.fn(async () => [worker]),
    })
    const { host, rerender, unmount } = await mount(pane(transport))
    const guide = host.querySelector('[data-worker-guide]')!
    const target = await open(host)
    await click(target, '本机配置')
    await click(target, '一键配置本机')
    expect(guide.textContent).toContain('等待本次配置后的新心跳')
    expect(host.textContent).not.toContain('已接入 Pivot')
    for (worker of [
      { ...online, last_seen_at: since },
      { ...online, labels: { ...online.labels, readonly_only: false } },
      { ...online, labels: { ...online.labels, 'executor:claude-code': 'missing' } },
      { ...online, paused: true }, { ...online, revoked: true },
    ]) {
      await click(target, '复查节点')
      expect(guide.getAttribute('data-guide-state')).toBe('missing')
      expect(host.textContent).not.toContain('已接入 Pivot')
      expect(target.querySelector('.agent-row-badge')?.textContent).toContain('待接入')
    }
    worker = { ...online, last_seen_at: since }
    await click(target, '复查节点')
    observeWorkers.mockClear()
    // The shell can publish its own, still stale snapshot between polls.
    await rerender(pane(transport, true, [worker]))
    expect(host.textContent).not.toContain('已接入 Pivot')
    worker = online
    await vi.waitFor(() => expect(guide.getAttribute('data-guide-state')).toBe('ready'), { timeout: 4_000 })
    expect(guide.textContent).toContain('已接入 Pivot')
    expect(target.textContent).toContain('已接入 Pivot')
    expect(observeWorkers).toHaveBeenCalledExactlyOnceWith([online])
    await rerender(pane(transport, false))
    expect(guide.textContent).toContain('控制面连接中断')
    expect(host.textContent).not.toContain('已接入 Pivot')
    await unmount()
  })
  it('online_unverified 也绑定返回节点并以新心跳确认最终状态', async () => {
    const since = new Date(Date.now() - 1_000).toISOString()
    const online = {
      id: 'already-online-worker', name: 'Already online', capacity: 1, revoked: false, paused: false,
      last_seen_at: new Date().toISOString(),
      labels: { coordinator_v1: true, readonly_only: true, 'executor:claude-code': '2.0' },
    }
    let configured = false
    const transport = fakeTransport({
      localExecutorSetup: vi.fn(async () => {
        configured = true
        return { ...applied, stage: 'online_unverified', worker_id: online.id, observation_since: since }
      }),
      fetchWorkers: vi.fn(async () => configured ? [online] : []),
    })
    const { host, unmount } = await mount(pane(transport))
    const target = await open(host)
    await click(target, '本机配置')
    await click(target, '一键配置本机')
    await vi.waitFor(() => expect(host.querySelector('[data-worker-guide]')?.getAttribute('data-guide-state')).toBe('ready'), { timeout: 4_000 })
    expect(host.querySelector('[data-worker-guide]')?.textContent).toContain('已接入 Pivot')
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

const CLOUD_MODEL_STATUS = {
  catalog_state: 'empty',
  models: [],
  selected: null,
  verified_at: null,
  worker: 'unavailable',
}
const CLOUD_EXECUTOR_IDS = ['claude-code', 'codex', 'pi', 'cursor'] as const
type CloudExecutorId = (typeof CLOUD_EXECUTOR_IDS)[number]
type CloudExecutorState = 'unconfigured' | 'partial' | 'online'
type CloudExecutorEntry = {
  id: CloudExecutorId
  state: CloudExecutorState
  reason: 'no_registration' | 'pending_report' | 'stale' | 'paused' | 'missing_adapter' | 'revoked' | null
  online_nodes: number
  last_report_at: string | null
}
type CloudExecutorStatus = {
  checked_at: string
  valid_until: string
  state: CloudExecutorState
  last_report_at: string | null
  nodes: {
    total: number
    online: number
    pending_report: number
    stale: number
    paused: number
    revoked: number
    unclassified: number
  }
  executors: CloudExecutorEntry[]
}
type CloudFetchReply = CloudExecutorStatus | (() => Response | Promise<Response>)

function emptyCloudExecutorStatus(): CloudExecutorStatus {
  const now = Date.now()
  return {
    checked_at: new Date(now).toISOString(),
    valid_until: new Date(now + 90_000).toISOString(),
    state: 'unconfigured',
    last_report_at: null,
    nodes: { total: 0, online: 0, pending_report: 0, stale: 0, paused: 0, revoked: 0, unclassified: 0 },
    executors: CLOUD_EXECUTOR_IDS.map((id): CloudExecutorEntry => ({
      id, state: 'unconfigured', reason: 'no_registration', online_nodes: 0, last_report_at: null,
    })),
  }
}

function onlineCloudExecutorStatus(validForMs = 90_000): CloudExecutorStatus {
  const now = Date.now()
  const report = new Date(now - 5_000).toISOString()
  return {
    checked_at: new Date(now).toISOString(),
    valid_until: new Date(now + validForMs).toISOString(),
    state: 'online',
    last_report_at: report,
    nodes: { total: 1, online: 1, pending_report: 0, stale: 0, paused: 0, revoked: 0, unclassified: 0 },
    executors: CLOUD_EXECUTOR_IDS.map((id): CloudExecutorEntry => id === 'claude-code'
      ? { id, state: 'online', reason: null, online_nodes: 1, last_report_at: report }
      : { id, state: 'partial', reason: 'missing_adapter', online_nodes: 0, last_report_at: null }),
  }
}

function cloudFetch(replies: CloudFetchReply[]) {
  let index = 0
  return vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const url = String(input)
    if (url.endsWith('/cloud/executor-status')) {
      const reply = replies[Math.min(index++, replies.length - 1)]
      if (typeof reply === 'function') return await reply()
      return new Response(JSON.stringify(reply), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    }
    if (url.endsWith('/cloud/status')) {
      return new Response(JSON.stringify(CLOUD_MODEL_STATUS), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    }
    throw new Error('unexpected fetch: ' + url)
  })
}

const executorFetches = (fetcher: ReturnType<typeof cloudFetch>) =>
  fetcher.mock.calls.filter(([input]) => String(input).endsWith('/cloud/executor-status'))

async function waitExecutorState(host: Node, state: string) {
  await vi.waitFor(() => {
    expect(host.querySelector('[data-executor-state]')?.getAttribute('data-executor-state')).toBe(state)
  })
}

async function settleCloud(ms = 0) {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, ms)) })
}

async function waitExecutorReady(host: Node) {
  await vi.waitFor(() => {
    expect(String(host.querySelector('[data-executor-check]')!.getAttribute('aria-busy'))).toBe('false')
  })
}

describe('CloudSetup 执行器引导', () => {
  it('空实例仍展示四步真实引导且不提供假按钮', async () => {
    const fetcher = cloudFetch([emptyCloudExecutorStatus()])
    vi.stubGlobal('fetch', fetcher)
    const dispatch = { refreshModels: vi.fn(async () => undefined) }
    const { host, unmount } = await mount(el(CloudSetup, { dispatch }))
    try {
      await settleCloud()
      await waitExecutorState(host, 'unconfigured')
      await waitExecutorReady(host)
      expect(host.querySelectorAll('[data-cloud-step]').map(node => node.getAttribute('data-cloud-step')))
        .toEqual(['status', 'presets', 'terminal', 'recheck'])
      expect(host.querySelector('[data-executor-state="unconfigured"]')).not.toBeNull()
      expect(host.querySelectorAll('.is-online')).toHaveLength(0)
      expect(host.textContent).toContain('未配置仅表示尚未看到节点登记记录，不代表服务器未安装 CLI')
      const links: Record<CloudExecutorId, string> = {
        'claude-code': 'https://code.claude.com/docs',
        codex: 'https://github.com/openai/codex',
        pi: 'https://pi.dev',
        cursor: 'https://cursor.com/cli',
      }
      for (const id of CLOUD_EXECUTOR_IDS) {
        const link = host.querySelector(`[data-preset="${id}"]`)!.querySelector('a')!
        expect(link.getAttribute('href')).toBe(links[id])
        expect(link.getAttribute('target')).toBe('_blank')
        expect(link.getAttribute('rel')).toBe('noopener noreferrer')
      }
      expect(host.querySelector('[data-preset="claude-code"]')!.textContent).toContain('唯一内置适配器')
      for (const id of ['codex', 'pi', 'cursor'] as const) {
        const preset = host.querySelector(`[data-preset="${id}"]`)!
        expect(preset.textContent).not.toContain('唯一内置适配器')
        expect(preset.textContent).toContain('待节点实报')
      }
      for (const id of ['gemini', 'opencode', 'goose']) {
        expect(host.querySelector(`[data-future-preset="${id}"]`)!.textContent).toContain('尚未接入')
      }
      const terminal = host.querySelector('[data-cloud-step="terminal"]')!
      expect(terminal.querySelectorAll('code').map(node => node.textContent))
        .toEqual(['claude --version', 'codex --version', 'pi --version', 'cursor-agent --version'])
      expect(host.textContent).not.toMatch(/Worker 未启用|一键安装|一键配置|生成并复制说明|接入码|加入/)
      const buttons = host.querySelectorAll('button')
      expect(host.querySelector('[data-executor-check]')!.getAttribute('aria-label')).toBe('重新检查')
      expect(buttons.every(node => !/加入|安装|复制|配置本机|一键/.test(node.textContent))).toBe(true)
      expect(host.querySelector('[data-guide-connect]')).toBeNull()
      expect(host.querySelector('.agent-setup')).toBeNull()
      expect(dispatch.refreshModels).not.toHaveBeenCalled()
    } finally {
      unmount()
    }
  })

  it('在线状态展示真实结果且额外敏感字段不进入页面', async () => {
    const base = onlineCloudExecutorStatus()
    const withExtras = {
      ...base,
      token: 'top-secret-token',
      nodes: { ...base.nodes, raw_labels: { token: 'nested-secret' } },
      executors: base.executors.map(entry => ({ ...entry, command: 'raw-command-secret', path: '/srv/secret' })),
    }
    const fetcher = cloudFetch([withExtras])
    vi.stubGlobal('fetch', fetcher)
    const dispatch = { refreshModels: vi.fn(async () => undefined) }
    const { host, unmount } = await mount(el(CloudSetup, { dispatch }))
    try {
      await settleCloud()
      await waitExecutorState(host, 'online')
      const badge = host.querySelector('[data-executor-state="online"]')!
      expect(badge.className).toContain('is-online')
      expect(host.querySelector('[data-preset="claude-code"]')!.getAttribute('data-preset-state')).toBe('online')
      expect(host.querySelector('[data-preset="codex"]')!.getAttribute('data-preset-state')).toBe('partial')
      expect(host.textContent).not.toMatch(/top-secret-token|nested-secret|raw-command-secret|\/srv\/secret/)
      const calls = executorFetches(fetcher)
      expect(calls).toHaveLength(1)
      expect(calls[0][1]).toMatchObject({
        mode: 'same-origin', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
      })
      expect(calls[0][1]?.method ?? 'GET').toBe('GET')
      expect(calls[0][1]?.body).toBeUndefined()
    } finally {
      unmount()
    }
  })

  it('字段不兼容时显示状态未确认且不保留绿色', async () => {
    const base = onlineCloudExecutorStatus()
    const incompatible = { ...base, executors: base.executors.slice(0, 3) }
    vi.stubGlobal('fetch', cloudFetch([incompatible]))
    const dispatch = { refreshModels: vi.fn(async () => undefined) }
    const { host, unmount } = await mount(el(CloudSetup, { dispatch }))
    try {
      await settleCloud()
      await waitExecutorState(host, 'unknown')
      expect(host.querySelectorAll('.is-online')).toHaveLength(0)
      expect(host.querySelectorAll('[data-executor-state="online"]')).toHaveLength(0)
      expect(host.querySelectorAll('[data-preset-state="online"]')).toHaveLength(0)
    } finally {
      unmount()
    }
  })

  it('重新检查断线时清除在线状态且不保留绿色', async () => {
    const fetcher = cloudFetch([
      onlineCloudExecutorStatus(),
      () => Promise.reject(new Error('offline')),
    ])
    vi.stubGlobal('fetch', fetcher)
    const dispatch = { refreshModels: vi.fn(async () => undefined) }
    const { host, unmount } = await mount(el(CloudSetup, { dispatch }))
    try {
      await settleCloud()
      await waitExecutorState(host, 'online')
      expect(host.querySelector('.is-online')).not.toBeNull()
      await waitExecutorReady(host)
      await fire(host.querySelector('[data-executor-check]')!, 'click')
      await settleCloud()
      await waitExecutorState(host, 'unknown')
      expect(host.querySelectorAll('.is-online')).toHaveLength(0)
      expect(host.querySelectorAll('[data-executor-state="online"]')).toHaveLength(0)
      expect(host.querySelectorAll('[data-preset-state="online"]')).toHaveLength(0)
      expect(executorFetches(fetcher)).toHaveLength(2)
    } finally {
      unmount()
    }
  })

  it('手动重新检查只发同源只读 GET 并更新界面', async () => {
    const fetcher = cloudFetch([emptyCloudExecutorStatus(), onlineCloudExecutorStatus()])
    vi.stubGlobal('fetch', fetcher)
    const dispatch = { refreshModels: vi.fn(async () => undefined) }
    const { host, unmount } = await mount(el(CloudSetup, { dispatch }))
    try {
      await settleCloud()
      await waitExecutorState(host, 'unconfigured')
      await waitExecutorReady(host)
      await fire(host.querySelector('[data-executor-check]')!, 'click')
      await settleCloud()
      await waitExecutorState(host, 'online')
      const calls = executorFetches(fetcher)
      expect(calls).toHaveLength(2)
      for (const [, init] of calls) {
        expect(init).toMatchObject({
          mode: 'same-origin', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
        })
        expect(init?.method ?? 'GET').toBe('GET')
        expect(init?.body).toBeUndefined()
      }
      expect(fetcher.mock.calls.filter(([input]) => String(input).endsWith('/cloud/status'))).toHaveLength(1)
      expect(fetcher.mock.calls.some(([input]) => String(input).endsWith('/verify'))).toBe(false)
      expect(dispatch.refreshModels).not.toHaveBeenCalled()
    } finally {
      unmount()
    }
  })

  it('节点状态过期后自动清除在线并重新读取', async () => {
    const fetcher = cloudFetch([onlineCloudExecutorStatus(300), emptyCloudExecutorStatus()])
    vi.stubGlobal('fetch', fetcher)
    const dispatch = { refreshModels: vi.fn(async () => undefined) }
    const { host, unmount } = await mount(el(CloudSetup, { dispatch }))
    try {
      await settleCloud()
      await waitExecutorState(host, 'online')
      expect(host.querySelector('.is-online')).not.toBeNull()
      await settleCloud(600)
      await waitExecutorState(host, 'unconfigured')
      expect(host.querySelectorAll('.is-online')).toHaveLength(0)
      expect(host.querySelectorAll('[data-preset-state="online"]')).toHaveLength(0)
      expect(executorFetches(fetcher)).toHaveLength(2)
    } finally {
      unmount()
    }
  })
})
