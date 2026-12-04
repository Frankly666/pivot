import { describe, expect, it, vi } from 'vitest'
import type { CardAction } from '../src/contracts/api'
import { CardActionError, executeCardAction, runCardActionBatch } from '../src/lib/cardActionRunner'
import type { KernelTransport } from '../src/lib/transport'

function fakeTransport(overrides: Partial<Record<'resolveGate' | 'cancelWorkItem' | 'sendMessage' | 'fetchSnapshot', unknown>> = {}) {
  return {
    resolveHref: (href: string) => `/base${href}`,
    resolveGate: vi.fn(async () => undefined),
    cancelWorkItem: vi.fn(async () => undefined),
    sendMessage: vi.fn(async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending', duplicate: false })),
    fetchSnapshot: vi.fn(async () => ({ messages: [] })),
    ...overrides,
  } as unknown as KernelTransport & { resolveGate: ReturnType<typeof vi.fn>; cancelWorkItem: ReturnType<typeof vi.fn>; sendMessage: ReturnType<typeof vi.fn> }
}

const command: CardAction = { id: 'x', kind: 'command', label: 'x', tone: 'primary' }

describe('card action executor (transitional mapping)', () => {
  it('maps a gate-bound command to resolveGate with the given command id, decision and text', async () => {
    const t = fakeTransport()
    await executeCardAction(t, { action: command, context: { taskId: 'tsk_1', gateId: 'gat_1', decision: 'rework' }, commandId: 'dec_1', text: '再改一下' })
    expect(t.resolveGate).toHaveBeenCalledWith('gat_1', 'dec_1', 'rework', '再改一下')
    expect(t.cancelWorkItem).not.toHaveBeenCalled()
  })

  it('maps a task-bound command without a gate to cancel', async () => {
    const t = fakeTransport()
    await executeCardAction(t, { action: command, context: { taskId: 'tsk_2', gateId: null }, commandId: 'cmd_2' })
    expect(t.cancelWorkItem).toHaveBeenCalledWith('tsk_2', 'cmd_2')
    expect(t.resolveGate).not.toHaveBeenCalled()
  })

  it('maps a followup to a message submission carrying task_ref and the caller-provided idempotency id', async () => {
    const t = fakeTransport()
    await executeCardAction(t, { action: { id: 'f', kind: 'followup', label: 'f', tone: 'default' }, context: { taskId: 'tsk_3', gateId: null }, commandId: 'cm_retry_me', text: '继续' })
    expect(t.sendMessage).toHaveBeenCalledTimes(1)
    const submission = t.sendMessage.mock.calls[0][0] as { text: string; task_ref: string | null; client_message_id: string; attachments: unknown[] }
    expect(submission.text).toBe('继续')
    expect(submission.task_ref).toBe('tsk_3')
    expect(submission.attachments).toEqual([])
    // The same commandId on a retry is the same client_message_id, so the server can dedupe.
    expect(submission.client_message_id).toBe('cm_retry_me')
  })

  it('opens a link through the transport href resolver in a new window', async () => {
    const t = fakeTransport()
    const open = vi.fn()
    vi.stubGlobal('window', { open })
    await executeCardAction(t, { action: { id: 'l', kind: 'link', label: 'l', tone: 'default', href: '/api/v1/user/artifacts/a' }, context: { taskId: 'tsk_4', gateId: null }, commandId: 'cmd_4' })
    expect(open).toHaveBeenCalledWith('/base/api/v1/user/artifacts/a', '_blank', 'noopener,noreferrer')
    vi.unstubAllGlobals()
  })

  it('refuses actions without a target instead of guessing', async () => {
    const t = fakeTransport()
    await expect(executeCardAction(t, { action: command, context: { taskId: null, gateId: null }, commandId: 'cmd_5' })).rejects.toBeInstanceOf(CardActionError)
    await expect(executeCardAction(t, { action: { id: 'f', kind: 'followup', label: 'f', tone: 'default' }, context: { taskId: null, gateId: null }, commandId: 'cmd_6' })).rejects.toBeInstanceOf(CardActionError)
    await expect(executeCardAction(t, { action: { id: 'l', kind: 'link', label: 'l', tone: 'default' }, context: { taskId: 'tsk', gateId: null }, commandId: 'cmd_7' })).rejects.toBeInstanceOf(CardActionError)
    expect(t.resolveGate).not.toHaveBeenCalled()
    expect(t.cancelWorkItem).not.toHaveBeenCalled()
    expect(t.sendMessage).not.toHaveBeenCalled()
  })

  it('quick review loops over many cards and keeps going after a failure', async () => {
    const t = fakeTransport({
      resolveGate: vi.fn()
        .mockResolvedValueOnce(undefined)
        .mockRejectedValueOnce(new Error('门禁已处理'))
        .mockResolvedValueOnce(undefined),
    })
    const requests = ['gat_1', 'gat_2', 'gat_3'].map((gateId) => ({
      action: command,
      context: { taskId: `tsk_${gateId}`, gateId, decision: 'approve' as const },
      commandId: `dec_${gateId}`,
    }))
    const result = await runCardActionBatch(t, requests)
    expect(result.ok).toBe(2)
    expect(result.failed).toHaveLength(1)
    expect(result.failed[0].message).toBe('门禁已处理')
    expect(t.resolveGate).toHaveBeenCalledTimes(3)
  })
})
