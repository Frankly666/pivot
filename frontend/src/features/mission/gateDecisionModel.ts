import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { isKernelActionId, kernelGateAction } from '../../lib/cardActionRunner'
import { cardActions } from './cardActions'
import { isSessionGateCard, sessionCardActions } from './sessionGates'

export const ACCESS_LABELS: Record<WorkItemDto['access'], string> = {
  readonly: '只读',
  worktree: '工作区写入',
  external: '外部操作',
}

export const KIND_META: Record<GateDto['kind'], {
  heading: string
  pausedText: string
}> = {
  clarify: {
    heading: '待答复',
    pausedText: '等待你的答复',
  },
  approval: {
    heading: '待审批',
    pausedText: '等待你批准',
  },
  review: {
    heading: '待验收',
    pausedText: '等待你验收',
  },
}

export interface GateDecisionModel {
  readonly gate: GateDto
  readonly actions: readonly CardAction[]
  readonly isSession: boolean
}

/** Resolve the single actionable open gate for a card or task drawer. */
export function findGateModel(
  item: WorkItemDto,
  gates: readonly GateDto[],
  overrideActions?: readonly CardAction[],
): GateDecisionModel | null {
  const isSession = isSessionGateCard(item.id)
  const openGates = gates.filter((gate) =>
    gate.state === 'open'
    && gate.session_id === item.session_id
    && (isSession ? gate.task_id === null : gate.task_id === item.id),
  )
  if (!openGates.length) return null
  const source = overrideActions ?? (isSession ? sessionCardActions(item, gates) : cardActions(item, gates))
  const gate = openGates.find((candidate) => candidate.kind === 'approval') ?? openGates[0]
  const actions = source.filter((action) => {
    if (action.kind !== 'command') return false
    const kernel = kernelGateAction(action.id)
    if (kernel) return kernel.gateId === gate.id
    return action.id.startsWith('gate:') && !isKernelActionId(action.id)
  })
  if (!actions.length) return null
  return { gate, actions, isSession }
}

export function questionText(item: WorkItemDto, gate: GateDto): string {
  const raw = typeof gate.payload?.question === 'string' ? gate.payload.question.trim() : ''
  if (raw) return raw
  if (gate.kind === 'review') return item.latest_result?.trim() || item.blocker?.trim() || '请核对本次执行结果，决定采纳或退回返工。'
  if (gate.kind === 'approval') return item.blocker?.trim() || '请确认执行范围与权限后决定是否放行。'
  return item.blocker?.trim() || '请补充处理说明后继续当前任务。'
}

export function quickOptions(gate: GateDto, body: string): readonly string[] {
  const payload = gate.payload ?? {}
  const list = Array.isArray(payload.options) ? payload.options
    : Array.isArray(payload.choices) ? payload.choices : null
  if (list) {
    return list
      .map((entry) => (typeof entry === 'string' ? entry.trim() : ''))
      .filter(Boolean)
      .slice(0, 6)
  }
  if (gate.kind === 'clarify' && /确认后继续/.test(body)) return ['确认继续']
  return []
}

export function actionConfirmCopy(item: WorkItemDto, action: CardAction): string {
  if (action.confirm) return action.confirm
  const kernel = kernelGateAction(action.id)
  const decision = kernel?.decision ?? (action.id.startsWith('gate:') ? action.id.slice(5) : '')
  if (decision === 'reject') return '驳回后当前任务将停止并取消，确认驳回？'
  if (item.access === 'external' && decision === 'approve') return '批准后执行节点将进行外部操作，确认继续？'
  return action.tone === 'danger' ? `确认${action.label}？` : ''
}

export function decisionLabel(action: CardAction, gate: GateDto): string {
  const kernel = kernelGateAction(action.id)
  const decision = kernel?.decision ?? (action.id.startsWith('gate:') ? action.id.slice(5) : '')
  if (gate.kind === 'approval' && decision === 'approve' && action.label === '批准') return '批准执行'
  if (gate.kind === 'clarify' && decision === 'answer' && action.label === '回答') return '提交答复'
  return action.label
}
