import { describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { MantineProvider } from '@mantine/core'
import { el, fire, mount } from './interactionHarness'
import { pivotTheme } from '../src/theme/pivotTheme'
import { DailyModePicker } from '../src/plugins/daily/DailyModePicker'
import { ConfigProposalCard, ConfigTraceRow, DailyLiveActivity, DailyReasoningRow, DailyStarterChips } from '../src/plugins/daily/DailyConfigCards'
import { AgentRow } from '../src/features/settings/AgentRow'
import { WorkerGuide } from '../src/features/settings/WorkerGuide'
import { KernelTransport } from '../src/lib/transport'
import type { ConfigProposalBlock } from '../src/contracts/daily'

describe('Daily Codex-style config UX', () => {
  it('keeps the composer footer quiet in local mode', () => {
    const source = readFileSync(new URL('../src/plugins/daily/Daily.tsx', import.meta.url), 'utf8')
    expect(source).toContain('{cloud && <small>仅用于问答，不会创建任务或读取工作内容</small>}')
    expect(source).not.toContain('<small>{cloud ?')
    expect(source).not.toContain('<small>{modeMeta.hint}</small>')
  })

  it('switches between Codex, 配置助手, 规划 and 纯问答 modes', async () => {
    const onChange = vi.fn()
    const { host } = await mount(el(DailyModePicker, { value: 'chat', onChange }))
    const trigger = host.querySelector('.daily-mode__trigger')!
    expect(trigger.textContent).toContain('纯问答')
    await fire(trigger, 'click')
    const options = host.querySelectorAll('[role="option"]')
    expect(options.map(node => node.textContent)).toEqual([
      expect.stringContaining('工作执行'),
      expect.stringContaining('配置助手'),
      expect.stringContaining('规划'),
      expect.stringContaining('纯问答'),
    ])
    await fire(options[1]!, 'click')
    expect(onChange).toHaveBeenCalledWith('agent')
  })

  it('supports listbox keyboard navigation and disclosure relationships', async () => {
    const onChange = vi.fn()
    const { host } = await mount(el(DailyModePicker, { value: 'codex', onChange }))
    const trigger = host.querySelector('.daily-mode__trigger')!
    expect(trigger.getAttribute('role')).toBe('combobox')
    expect(trigger.getAttribute('aria-controls')).toBeTruthy()
    await fire(trigger, 'keydown', { key: 'ArrowDown' })
    const menu = host.querySelector('[role="listbox"]')!
    expect(menu.getAttribute('aria-activedescendant')).toContain('agent')
    await fire(trigger, 'keydown', { key: 'End' })
    expect(menu.getAttribute('aria-activedescendant')).toContain('chat')
    await fire(trigger, 'keydown', { key: ' ' })
    expect(onChange).toHaveBeenCalledWith('chat')
    await fire(trigger, 'click')
    await fire(trigger, 'keydown', { key: 'Escape' })
    expect(trigger.getAttribute('aria-expanded')).toBeFalsy()
  })

  it('renders trace toggle, starter chips, and confirmable proposal cards', async () => {
    const onPick = vi.fn()
    const onApply = vi.fn()
    const onDismiss = vi.fn()
    const proposal: ConfigProposalBlock = {
      kind: 'config_proposal',
      id: 'prop_1',
      action: 'update_executor_profile',
      title: '更新 Claude Code 配置',
      summary: '提高分析深度',
      changes: [{ field: '思考强度', before: '低', after: '高' }],
      sha256: 'abc',
      status: 'pending',
    }
    const { host } = await mount(el('div', null,
      el(DailyStarterChips, { mode: 'agent', onPick }),
      el(ConfigTraceRow, { trace: { kind: 'config_trace', items: [{ tool: 'inspect_pivot_config', label: '已检查执行器档案与本机检测' }] } }),
      el(ConfigProposalCard, { proposal, onApply, onDismiss }),
    ))
    await fire(host.querySelector('.daily-starter')!, 'click')
    expect(onPick).toHaveBeenCalledTimes(1)
    await fire(host.querySelector('.daily-trace__toggle')!, 'click')
    expect(host.textContent).toContain('已检查执行器档案与本机检测')
    expect(host.textContent).toContain('思考强度')
    const actionButtons = host.querySelector('.daily-proposal__actions')!.querySelectorAll('button')
    await fire(actionButtons[0]!, 'click')
    await fire(actionButtons[1]!, 'click')
    expect(onDismiss).toHaveBeenCalledWith('prop_1')
    expect(onApply).toHaveBeenCalledWith('prop_1')
  })

  it('exposes the quick config button in WorkerGuide and triggers Daily handoff', async () => {
    const onOpenDailyConfig = vi.fn()
    const detection = {
      picker: null, target: '', node: undefined, local: undefined, now: Date.now(),
      available: [], waiting: undefined, loading: false, error: false,
      issue: () => undefined, check: vi.fn(),
    } as unknown as Parameters<typeof WorkerGuide>[0]['detection']
    const { host } = await mount(el(MantineProvider, { theme: pivotTheme, env: 'test' },
      el(WorkerGuide, {
        detection, profiles: null, modelIds: [], paused: false,
        loading: false, failure: false, onConfigure: vi.fn(), onOpenDailyConfig,
      }),
    ))
    const button = host.querySelector('[data-quick-config]')!
    expect(button.textContent).toContain('对话协助')
    await fire(button, 'click')
    expect(onOpenDailyConfig).toHaveBeenCalledTimes(1)
  })

  it('renders live status steps, thinking toggle and settled reasoning row', async () => {
    const { host } = await mount(el('div', null,
      el(DailyLiveActivity, {
        startedAt: Date.now() - 4000,
        status: {
          turn_id: 'trn_live',
          phase: 'tool_running',
          label: '正在检查执行器档案与本机检测…',
          steps: [
            { id: 's1', tool: 'inspect_pivot_config', label: '正在检查执行器档案与本机检测…', status: 'running' },
          ],
          thinking: '先核对 Codex 当前模型与思考强度。',
        },
      }),
      el(DailyReasoningRow, { reasoning: { kind: 'reasoning', text: '已核对完毕', duration_ms: 1200 } }),
    ))
    expect(host.textContent).toContain('正在检查执行器档案与本机检测…')
    expect(host.textContent).toContain('4s')
    expect(host.querySelector('.daily-live__steps')).toBeNull()
    expect(host.textContent?.split('正在检查执行器档案与本机检测…').length).toBe(2)
    await fire(host.querySelector('.daily-live__thinking-toggle')!, 'click')
    expect(host.textContent).toContain('先核对 Codex 当前模型与思考强度。')
    expect(host.textContent).toContain('已思考 · 1.2s')
    await fire(host.querySelector('.daily-trace__toggle')!, 'click')
    expect(host.textContent).toContain('已核对完毕')
    const disclosureToggles = host.querySelectorAll('[aria-controls]')
    expect(disclosureToggles.length).toBeGreaterThanOrEqual(2)

    const parallel = await mount(el(DailyLiveActivity, {
      startedAt: Date.now() - 20_000,
      status: {
        turn_id: 'trn_par',
        phase: 'tool_running',
        label: '正在运行命令：a',
        steps: [
          { id: 'd1', tool: 'shell', label: '已运行命令：ls', status: 'done', duration_ms: 1200 },
          { id: 'r1', tool: 'shell', label: '正在运行命令：a', status: 'running' },
          { id: 'r2', tool: 'shell', label: '正在运行命令：b', status: 'running' },
        ],
      },
    }))
    try {
      expect(parallel.host.querySelectorAll('.daily-live__done-icon').length).toBe(1)
      expect(parallel.host.textContent).toContain('正在并行执行 2 项操作…')
      expect(parallel.host.querySelectorAll('.daily-live__step').length).toBe(2)
    } finally {
      parallel.unmount()
    }
  })

  it('places quiet 对话协助 link in expanded AgentRow footer without crowding the fixed header', async () => {
    const onOpenDailyConfig = vi.fn()
    const onToggle = vi.fn()
    const { host } = await mount(el(MantineProvider, { theme: pivotTheme, env: 'test' },
      el(AgentRow, {
        id: 'pi',
        initial: {
          model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash',
          allowed_access: ['readonly'], max_concurrent: 1, timeout_s: 900,
          effort: 'low', heartbeat_interval_s: 5, enabled: true,
        },
        models: ['workbuddy/hy4std', 'workbuddy/hy4flash'],
        transport: new KernelTransport(),
        connected: true,
        open: true,
        onToggle,
        onOpenDailyConfig,
      }),
    ))
    expect(host.querySelector('.agent-row-head')!.querySelector('[data-agent-quick-config="pi"]')).toBeNull()
    const footerButton = host.querySelector('.agent-save')!.querySelector('[data-agent-quick-config="pi"]')!
    expect(footerButton.textContent?.trim()).toBe('对话协助')
    await fire(footerButton, 'click')
    expect(onOpenDailyConfig).toHaveBeenCalledTimes(1)
    expect(onOpenDailyConfig.mock.calls[0]?.[0]).toContain('Pi（pi）')
    expect(onToggle).not.toHaveBeenCalled()
  })
})
