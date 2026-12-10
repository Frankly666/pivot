import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CardAction, GateDto, WorkItemDto } from '../src/contracts/api'
import { actionContext, cardActions, entryAction } from '../src/features/mission/cardActions'
import { CardSheet } from '../src/features/mission/CardSheet'
import { executeCardAction, isKernelActionId, kernelGateAction } from '../src/lib/cardActionRunner'
import type { KernelTransport } from '../src/lib/transport'

/** One kernel card exactly as ADR-0004 §2 derives it: cancel, open gate, plugin followup, artifact link. */
function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'waiting', plugin: 'research', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: null, blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-10T00:00:00Z', updated_at: '2026-12-10T00:00:00Z',
    ...overrides,
  }
}

const approval: GateDto = { id: 'gat_1', session_id: 'user:primary', task_id: 'tsk_1', kind: 'approval', payload: {}, state: 'open', expires_at: null, resolved_by: null, created_at: '2026-12-10T00:00:00Z' }

const kernelActions: readonly CardAction[] = [
  { id: 'cancel', kind: 'command', label: '中断', tone: 'danger', confirm: '确定中断这个任务？已产生的中间结果不会保留。' },
  { id: 'gate:gat_1:approve', kind: 'command', label: '批准', tone: 'primary' },
  { id: 'gate:gat_1:reject', kind: 'command', label: '拒绝', tone: 'danger' },
  { id: 'followup:0', kind: 'followup', label: '据此再深挖', tone: 'default' },
  { id: 'link:abc123def456', kind: 'link', label: '报告', tone: 'default', href: '/api/v1/user/artifacts/abc123def456' },
]

function fakeTransport() {
  return {
    resolveHref: (href: string) => `/base${href}`,
    runTaskAction: vi.fn(async () => ({ task: item() })),
    resolveGate: vi.fn(async () => undefined),
    cancelWorkItem: vi.fn(async () => undefined),
    sendMessage: vi.fn(async () => undefined),
    fetchSnapshot: vi.fn(async () => ({ messages: [] })),
  } as unknown as KernelTransport & { runTaskAction: ReturnType<typeof vi.fn>; resolveGate: ReturnType<typeof vi.fn>; cancelWorkItem: ReturnType<typeof vi.fn>; sendMessage: ReturnType<typeof vi.fn> }
}

describe('card actions: the kernel list is authoritative', () => {
  it('returns item.actions verbatim, even when the gate list is empty or disagrees', () => {
    expect(cardActions(item({ actions: kernelActions }), [])).toBe(kernelActions)
    // A resolved gate in the local list must not add or remove anything the kernel did not say.
    expect(cardActions(item({ actions: kernelActions }), [{ ...approval, state: 'resolved' }])).toBe(kernelActions)
  })

  it('falls back to the local projection only when the card carries no actions', () => {
    expect(cardActions(item({ state: 'waiting' }), [approval]).map((action) => action.id)).toEqual(['gate:approve', 'gate:reject', 'task:cancel', 'quick'])
    expect(cardActions(item({ state: 'waiting', actions: [] }), [approval])).toEqual([])
  })

  it('binds the gate from the kernel id itself instead of re-deriving it', () => {
    const approve = kernelActions[1]
    expect(kernelGateAction('gate:gat_1:approve')).toEqual({ gateId: 'gat_1', decision: 'approve' })
    expect(kernelGateAction('gate:approve')).toBeNull()
    expect(actionContext(item({ actions: kernelActions }), [approval], approve)).toEqual({ taskId: 'tsk_1', gateId: 'gat_1', decision: 'approve' })
    expect(entryAction(item({ actions: kernelActions }), [approval])?.id).toBe('gate:gat_1:approve')
  })

  it('sends command and followup as one POST with the id unchanged and {command_id, text?}', async () => {
    const t = fakeTransport()
    await executeCardAction(t, { action: kernelActions[1], context: { taskId: 'tsk_1', gateId: 'gat_1', decision: 'approve' }, commandId: 'dec_1' })
    expect(t.runTaskAction).toHaveBeenCalledWith('tsk_1', 'gate:gat_1:approve', 'dec_1', undefined)
    await executeCardAction(t, { action: kernelActions[3], context: { taskId: 'tsk_1', gateId: null }, commandId: 'cmd_2', text: '再深挖' })
    expect(t.runTaskAction).toHaveBeenCalledWith('tsk_1', 'followup:0', 'cmd_2', '再深挖')
    await executeCardAction(t, { action: kernelActions[0], context: { taskId: 'tsk_1', gateId: null }, commandId: 'cmd_3' })
    expect(t.runTaskAction).toHaveBeenCalledWith('tsk_1', 'cancel', 'cmd_3', undefined)
    expect(t.runTaskAction).toHaveBeenCalledTimes(3)
    expect(t.resolveGate).not.toHaveBeenCalled()
    expect(t.cancelWorkItem).not.toHaveBeenCalled()
    expect(t.sendMessage).not.toHaveBeenCalled()
  })

  it('builds the action URL with the id percent-encoded and the body {command_id, text?}', async () => {
    const calls: { url: string; body: string }[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, body: String(init.body) })
      return new Response(JSON.stringify({ task: item() }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }))
    const { KernelTransport } = await import('../src/lib/transport')
    await new KernelTransport('/api/v1').runTaskAction('tsk_1', 'gate:gat_1:approve', 'dec_1')
    expect(calls[0].url).toBe('/api/v1/user/tasks/tsk_1/actions/gate%3Agat_1%3Aapprove')
    expect(JSON.parse(calls[0].body)).toEqual({ command_id: 'dec_1' })
    await new KernelTransport('/api/v1').runTaskAction('tsk_1', 'followup:0', 'cmd_2', '再深挖')
    expect(JSON.parse(calls[1].body)).toEqual({ command_id: 'cmd_2', text: '再深挖' })
    vi.unstubAllGlobals()
  })

  it('still opens a link in the frontend and never posts it', async () => {
    const t = fakeTransport()
    const open = vi.fn()
    vi.stubGlobal('window', { open })
    await executeCardAction(t, { action: kernelActions[4], context: { taskId: 'tsk_1', gateId: null }, commandId: 'cmd_4' })
    expect(open).toHaveBeenCalledWith('/base/api/v1/user/artifacts/abc123def456', '_blank', 'noopener,noreferrer')
    expect(t.runTaskAction).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })

  it('keeps the session gate (no kernel task) on the legacy resolve endpoint', async () => {
    const t = fakeTransport()
    await executeCardAction(t, { action: { id: 'gate:answer', kind: 'command', label: '回答', tone: 'primary' }, context: { taskId: null, gateId: 'gat_s', decision: 'answer' }, commandId: 'dec_s', text: '好的' })
    expect(t.resolveGate).toHaveBeenCalledWith('gat_s', 'dec_s', 'answer', '好的')
    expect(t.runTaskAction).not.toHaveBeenCalled()
  })

  it('recognises kernel ids only', () => {
    for (const id of ['cancel', 'gate:gat_1:approve', 'gate:a:b:rework', 'followup:0', 'followup:12']) expect(isKernelActionId(id)).toBe(true)
    for (const id of ['gate:approve', 'task:cancel', 'quick', 'sheet:supplement', 'sheet:detail', 'artifact:abc', 'followup:', 'followup:x', 'link:abc']) expect(isKernelActionId(id)).toBe(false)
  })

  it('keeps the tall-sheet style hook on the decision when the id carries a gate id', () => {
    const html = renderToStaticMarkup(createElement(CardSheet, {
      item: item({ actions: kernelActions }), gate: approval, actions: kernelActions, initial: kernelActions[2], connected: true, onRun: () => undefined, onClose: () => undefined,
    }))
    expect(html).toContain('data-sheet-kind="gate:reject"')
    expect(html).toContain('确认拒绝')
  })
})
