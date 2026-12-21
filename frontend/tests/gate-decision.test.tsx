import { describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { GateDto, WorkItemDto } from '../src/contracts/api'
import { KernelTransport } from '../src/lib/transport'
import { MissionCard } from '../src/features/mission/MissionCard'
import { TaskBrief } from '../src/features/mission/TaskBrief'
import { findGateModel, GateDecisionCard, GateDecisionOverlay } from '../src/features/mission/GateDecision'
import { sessionGateCard } from '../src/features/mission/sessionGates'
import { el, fire, mount, type } from './interactionHarness'

const at = '2026-12-21T06:00:00Z'

function makeTask(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_58f8ea5c29c048',
    session_id: 'user:primary',
    state: 'waiting',
    plugin: 'research',
    access: 'readonly',
    repo: null,
    priority: 2,
    goal: '只读排查 QQ 打卡「今日遇见」逻辑',
    latest_result: null,
    blocker: '任务 tsk_58f8ea5c29c048 汇总失败，已保留现有记录。请在本卡确认后继续，勿重复派单。',
    next_action: null,
    artifacts: [],
    iteration: 1,
    parent_task_id: null,
    after_task_id: null,
    created_at: at,
    updated_at: at,
    ...overrides,
  }
}

function makeGate(kind: GateDto['kind'], overrides: Partial<GateDto> = {}): GateDto {
  return {
    id: `gat_${kind}_1`,
    session_id: 'user:primary',
    task_id: 'tsk_58f8ea5c29c048',
    kind,
    payload: {
      question: kind === 'clarify'
        ? '任务 tsk_58f8ea5c29c048 汇总失败，已保留现有记录。请在本卡确认后继续，勿重复派单。'
        : kind === 'approval'
          ? '将对工作区发起外部操作，请核对权限后决定。'
          : '执行结果已生成，请核对后采纳或退回返工。',
    },
    state: 'open',
    expires_at: null,
    resolved_by: null,
    created_at: at,
    ...overrides,
  }
}

describe('GateDecision', () => {
  it('resolves actionable kernel gates and session clarify gates, ignoring closed or foreign gates', () => {
    const clarify = makeGate('clarify')
    const task = makeTask({
      actions: [{ id: `gate:${clarify.id}:answer`, kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '填写你的回答', required: true } }],
    })
    expect(findGateModel(task, [clarify])?.actions.map(a => a.id)).toEqual([`gate:${clarify.id}:answer`])
    expect(findGateModel(task, [{ ...clarify, state: 'resolved' }])).toBeNull()
    expect(findGateModel(task, [{ ...clarify, session_id: 'other' }])).toBeNull()

    const sessionGate = makeGate('clarify', { id: 'gat_sess_1', task_id: null })
    const sessionCard = sessionGateCard(sessionGate)
    const sessionModel = findGateModel(sessionCard, [sessionGate])
    expect(sessionModel?.isSession).toBe(true)
    expect(sessionModel?.actions.map(a => a.id)).toEqual(['gate:answer'])
  })

  it('renders 答复 button on card and triggers onOpenGate without opening the full task drawer', async () => {
    const clarify = makeGate('clarify')
    const task = makeTask({
      actions: [{ id: `gate:${clarify.id}:answer`, kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '填写你的回答', required: true } }],
    })
    const onOpenDetail = vi.fn()
    const onOpenGate = vi.fn()
    const { host, unmount } = await mount(el(MissionCard, {
      desktop: true,
      item: task,
      gates: [clarify],
      connected: true,
      onOpenDetail,
      onOpenGate,
    }))
    try {
      const trigger = host.querySelector('[data-gate-trigger]')!
      expect(trigger.textContent).toContain('答复')
      await fire(trigger, 'click')
      expect(onOpenGate).toHaveBeenCalledTimes(1)
      expect(onOpenDetail).not.toHaveBeenCalled()
      const article = host.querySelector('article')!
      await fire(article, 'keydown', { key: 'Enter' })
      expect(onOpenDetail).toHaveBeenCalledTimes(1)
    } finally { unmount() }
  })

  it('handles clarify quick-fill chip and submits typed answer with commandId', async () => {
    const clarify = makeGate('clarify')
    const task = makeTask({
      actions: [{ id: `gate:${clarify.id}:answer`, kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '填写你的回答', required: true } }],
    })
    const model = findGateModel(task, [clarify])!
    const onSubmit = vi.fn(async () => undefined)
    const onResolved = vi.fn()
    const prevGetSelection = (window as { getSelection?: unknown }).getSelection
    ;(window as { getSelection?: () => unknown }).getSelection = () => ({
      anchorNode: null, anchorOffset: 0, focusNode: null, focusOffset: 0,
    })
    const { host, unmount } = await mount(el(GateDecisionCard, {
      item: task, model, gates: [clarify], connected: true, variant: 'dialog', onSubmit, onResolved,
    }))
    try {
      const submit = host.querySelector(`[data-gate-action="gate:${clarify.id}:answer"]`)!
      expect(submit.hasAttribute('disabled')).toBe(true)
      const chip = host.querySelector('.gate-card__suggestion')!
      expect(chip.textContent).toBe('确认继续')
      await fire(chip, 'click')
      const input = host.querySelector('textarea')!
      expect(input.value).toBe('确认继续')
      expect(submit.hasAttribute('disabled')).toBe(false)
      await fire(input, 'keydown', { key: 'Enter', shiftKey: true })
      expect(onSubmit).not.toHaveBeenCalled()
      await type(input, '请继续汇总')
      await fire(input, 'keydown', { key: 'Enter' })
      expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
        context: { taskId: task.id, gateId: clarify.id, decision: 'answer' },
        text: '请继续汇总',
      }))
      expect(onResolved).toHaveBeenCalledTimes(1)
    } finally {
      ;(window as { getSelection?: unknown }).getSelection = prevGetSelection
      unmount()
    }
  })

  it('supports approval direct approve and inline reject confirmation, plus stale disable', async () => {
    const approval = makeGate('approval')
    const task = makeTask({
      access: 'external',
      actions: [
        { id: `gate:${approval.id}:approve`, kind: 'command', label: '批准', tone: 'primary' },
        { id: `gate:${approval.id}:reject`, kind: 'command', label: '拒绝', tone: 'danger' },
      ],
    })
    const model = findGateModel(task, [approval])!
    const onSubmit = vi.fn(async () => undefined)
    const { host, unmount } = await mount(el(GateDecisionCard, {
      item: task, model, gates: [approval], connected: true, variant: 'overlay', onSubmit,
    }))
    try {
      const rejectBtn = host.querySelector(`[data-gate-action="gate:${approval.id}:reject"]`)!
      await fire(rejectBtn, 'click')
      expect(onSubmit).not.toHaveBeenCalled()
      expect(host.textContent).toContain('确认驳回')
      expect(host.textContent).toContain('确认拒绝')
      await fire(host.querySelector(`[data-gate-action="gate:${approval.id}:reject"]`)!, 'click')
      expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
        context: { taskId: task.id, gateId: approval.id, decision: 'reject' },
      }))
    } finally { unmount() }

    const staleHtml = renderToStaticMarkup(el(GateDecisionCard, {
      item: task, model, gates: [approval], connected: true, stateReady: false, variant: 'overlay', onSubmit,
    }))
    expect(staleHtml).toContain('正在同步最新任务状态')
    expect(staleHtml).toMatch(/disabled=""[^>]*data-gate-action=/)
  })

  it('renders overlay scrim and collapses into paused bar, while TaskBrief hides duplicate gate form', () => {
    const clarify = makeGate('clarify')
    const task = makeTask({
      actions: [{ id: `gate:${clarify.id}:answer`, kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '填写你的回答', required: true } }],
    })
    const model = findGateModel(task, [clarify])!
    const overlayHtml = renderToStaticMarkup(el(GateDecisionOverlay, {
      item: task, model, gates: [clarify], connected: true, stateReady: true,
      minimized: false, onMinimize: vi.fn(), onRestore: vi.fn(), onSubmit: vi.fn(async () => undefined),
    }))
    expect(overlayHtml).toContain('gate-overlay__scrim')
    expect(overlayHtml).toContain('先看对话')

    const barHtml = renderToStaticMarkup(el(GateDecisionOverlay, {
      item: task, model, gates: [clarify], connected: true, stateReady: true,
      minimized: true, onMinimize: vi.fn(), onRestore: vi.fn(), onSubmit: vi.fn(async () => undefined),
    }))
    expect(barHtml).toContain('gate-paused-bar')
    expect(barHtml).toContain('去处理')

    const briefWithOverlay = renderToStaticMarkup(el(TaskBrief, {
      item: task, gates: [clarify], transport: new KernelTransport(), connected: true,
      gateOverlayActive: true, onAction: vi.fn(async () => undefined),
    }))
    expect(briefWithOverlay).not.toContain('pivot-actions')
    expect(briefWithOverlay).not.toContain('task-attention')
    expect(briefWithOverlay).not.toMatch(/<details[^>]* open/)
  })

  it('minimizes overlay when clicking the scrim or pressing Escape, without closing on card clicks', async () => {
    const clarify = makeGate('clarify')
    const task = makeTask({
      actions: [{ id: `gate:${clarify.id}:answer`, kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '填写你的回答', required: true } }],
    })
    const model = findGateModel(task, [clarify])!
    const onMinimize = vi.fn()
    const { host, unmount } = await mount(el(GateDecisionOverlay, {
      item: task, model, gates: [clarify], connected: true, stateReady: true,
      minimized: false, onMinimize, onRestore: vi.fn(), onSubmit: vi.fn(async () => undefined),
    }))
    try {
      await fire(host.querySelector('[data-gate-card]')!, 'click')
      expect(onMinimize).not.toHaveBeenCalled()
      await fire(host.querySelector('.gate-overlay__scrim')!, 'click')
      expect(onMinimize).toHaveBeenCalledTimes(1)
      const peekBtn = host.querySelector('[data-gate-peek-chat]')!
      peekBtn.focus()
      await fire(peekBtn, 'keydown', { key: 'Escape' })
      expect(onMinimize).toHaveBeenCalledTimes(2)
    } finally { unmount() }
  })

  it('uses non-toggling showTask when clicking 查看任务 from GateDecisionDialog', () => {
    const stageSource = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
    expect(stageSource).toMatch(/const showTask = useCallback\([\s\S]*?setSelectedId\(item\.id\)/)
    expect(stageSource).toMatch(/onOpenTask=\{[\s\S]*?showTask\(targetItem,\s*opener\)/)
  })
})
