/**
 * Transitional projection: derives generic card actions from today's task + gate data.
 * The renderer only sees CardAction shapes; semantics live here and disappear once the
 * kernel ships `item.actions`.
 */

import type { CardAction, CardActionContext, DecisionChoice, GateDto, WorkItemDto } from '../../contracts/api'

const FOLLOWUP_STATES: ReadonlySet<WorkItemDto['state']> = new Set(['done', 'waiting', 'failed', 'cancelled'])

export function openGateFor(item: WorkItemDto, gates: readonly GateDto[]): GateDto | undefined {
  return gates.find((gate) => gate.task_id === item.id && gate.state === 'open')
}

export function cardActions(item: WorkItemDto, gates: readonly GateDto[]): readonly CardAction[] {
  const actions: CardAction[] = []
  const gate = openGateFor(item, gates)

  if (gate?.kind === 'approval') {
    actions.push(
      { id: 'gate:approve', kind: 'command', label: '批准执行', tone: 'primary' },
      { id: 'gate:reject', kind: 'command', label: '驳回', tone: 'default', confirm: '驳回后任务取消，确认驳回？' },
    )
  } else if (gate?.kind === 'review') {
    actions.push(
      { id: 'gate:accept', kind: 'command', label: '采纳', tone: 'primary' },
      { id: 'gate:rework', kind: 'command', label: '返工', tone: 'default', input: { placeholder: '说明需要怎么调整…', required: true } },
    )
  } else if (gate?.kind === 'clarify') {
    actions.push({ id: 'gate:answer', kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '回答这个问题…', required: true } })
  } else if (item.state === 'queued' || item.state === 'working') {
    actions.push({ id: 'cancel', kind: 'command', label: '中断', tone: 'danger', confirm: '中断后无法恢复，确认中断？' })
  }

  for (const artifact of item.artifacts) {
    actions.push({ id: `artifact:${artifact.sha256}`, kind: 'link', label: artifact.title || artifact.kind, tone: 'default', href: artifact.uri })
  }

  // The quick input is a message that continues this task, not a plugin-declared "dispatch a new
  // task" (that one is `followup`); `quick` keeps the two apart.
  if (FOLLOWUP_STATES.has(item.state)) {
    actions.push({ id: 'quick', kind: 'followup', label: '追加指令', tone: 'default', input: { placeholder: '追加指令，或派发后续任务…', required: true } })
  }

  return actions
}

export function actionContext(item: WorkItemDto, gates: readonly GateDto[], action: CardAction): CardActionContext {
  const gate = openGateFor(item, gates)
  if (action.kind !== 'command' || !gate) return { taskId: item.id, gateId: null }
  const decision = action.id.startsWith('gate:') ? action.id.slice('gate:'.length) : undefined
  return { taskId: item.id, gateId: gate.id, decision: decision as DecisionChoice | undefined }
}
