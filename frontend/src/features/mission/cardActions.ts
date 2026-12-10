/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__cardActions.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:671 (data-act="rm-target")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Card actions: the kernel's `item.actions` are authoritative (ADR-0004 §2/§4). Only a card that
 * carries none — a session-gate pseudo card, an older kernel, a test fixture — falls back to the
 * transitional local projection below, whose ids (`gate:approve` / `task:cancel` / `quick` /
 * `sheet:*`) the runner still sends to the legacy endpoints.
 */

import type { CardAction, CardActionContext, DecisionChoice, GateDto, WorkItemDto } from '../../contracts/api'
import { kernelGateAction } from '../../lib/cardActionRunner'

/** Continuable rows carry the supplemental quick input; running rows stay live but need no interrupt. */
const FOLLOWUP_STATES: ReadonlySet<WorkItemDto['state']> = new Set(['done', 'waiting', 'failed', 'cancelled', 'queued', 'working'])

export function openGateFor(item: WorkItemDto, gates: readonly GateDto[]): GateDto | undefined {
  return gates.find((gate) => gate.task_id === item.id && gate.state === 'open')
}

/** Short official wording for the single EntryCapsule on a silent card. */
export function entryLabel(item: WorkItemDto, gates: readonly GateDto[]): string | null {
  const gate = openGateFor(item, gates)
  if (gate?.kind === 'approval') return '打开拍板…'
  if (gate?.kind === 'review') return '打开验收…'
  if (gate?.kind === 'clarify') return '补充说明…'
  if (item.state === 'queued' || item.state === 'working') return '补充说明…'
  if (item.state === 'done' || item.state === 'cancelled') return '查看详情…'
  if (item.state === 'failed') return '补充说明…'
  return null
}

/** The single local sheet opened by an EntryCapsule; other gate commands are alternates. */
export function entryAction(item: WorkItemDto, gates: readonly GateDto[]): CardAction | null {
  const actions = cardActions(item, gates).filter((action) => action.kind === 'command' || action.kind === 'sheet')
  // Kernel order puts `cancel` first; the capsule opens the entry label's intent, so a gate decision
  // wins, then any non-danger command. A danger-only card has no capsule (its row stays in the alternates).
  return actions.find((action) => action.kind === 'sheet')
    ?? actions.find((action) => action.id.startsWith('gate:'))
    ?? actions.find((action) => action.tone !== 'danger')
    ?? null
}

/** The synthetic sheet kind used by the supplemental / detail confirmations. */
const SUPPLEMENT_SHEET = 'sheet:supplement'
const DETAIL_SHEET = 'sheet:detail'

export function cardActions(item: WorkItemDto, gates: readonly GateDto[]): readonly CardAction[] {
  // Kernel-first: snapshot / GET tasks / SSE task events all carry `actions`; the ids go back verbatim.
  if (item.actions) return item.actions
  return deriveLocalCardActions(item, gates)
}

/** Transitional fallback for a card without `item.actions`; remove once every source projects them. */
function deriveLocalCardActions(item: WorkItemDto, gates: readonly GateDto[]): readonly CardAction[] {
  const actions: CardAction[] = []
  const gate = openGateFor(item, gates)

  if (gate?.kind === 'approval') {
    actions.push(
      { id: 'gate:approve', kind: 'command', label: '批准执行', tone: 'primary' },
      { id: 'gate:reject', kind: 'command', label: '驳回', tone: 'danger', confirm: '驳回后任务取消，确认驳回？' },
    )
  } else if (gate?.kind === 'review') {
    actions.push(
      { id: 'gate:accept', kind: 'command', label: '采纳', tone: 'primary' },
      { id: 'gate:rework', kind: 'command', label: '返工', tone: 'default', input: { placeholder: '说明需要怎么调整…', required: true } },
    )
  } else if (gate?.kind === 'clarify') {
    actions.push({ id: 'gate:answer', kind: 'command', label: '回答', tone: 'primary', input: { placeholder: '回答这个问题…', required: true } })
  } else if (item.state === 'done' || item.state === 'cancelled') {
    actions.push({ id: DETAIL_SHEET, kind: 'sheet', label: '查看详情', tone: 'default' })
  } else if (item.state === 'queued' || item.state === 'working' || item.state === 'failed') {
    actions.push({ id: SUPPLEMENT_SHEET, kind: 'sheet', label: '发送补充', tone: 'default', input: { placeholder: '补充说明…', required: true } })
  }
  // SA-62 W-A07: cancel lives in the peek sheet ONLY (card face has no action
  // row). `command` with no gate → cardActionRunner.cancelWorkItem.
  if (item.state === 'queued' || item.state === 'working' || item.state === 'waiting' || item.state === 'failed') {
    actions.push({ id: 'task:cancel', kind: 'command', label: '取消任务', tone: 'danger', confirm: '取消后任务进入归档，确认取消？' })
  }

  for (const artifact of item.artifacts) {
    actions.push({ id: `artifact:${artifact.sha256}`, kind: 'link', label: artifact.title || artifact.kind, tone: 'default', href: artifact.uri })
  }

  // The quick input is a message that continues this task, not a plugin-declared "dispatch a new
  // task" (that one is `followup`); `quick` keeps the two apart.
  if (FOLLOWUP_STATES.has(item.state)) {
    actions.push({ id: 'quick', kind: 'followup', label: '补充说明', tone: 'default', input: { placeholder: '补充说明…', required: true } })
  }
  return actions
}

export function actionContext(item: WorkItemDto, gates: readonly GateDto[], action: CardAction): CardActionContext {
  const gate = openGateFor(item, gates)
  if (action.kind !== 'command') return { taskId: item.id, gateId: null }
  // A kernel id binds itself (`gate:<gate_id>:<decision>`); it is never re-derived from the open gate.
  const kernel = kernelGateAction(action.id)
  if (kernel) return { taskId: item.id, gateId: kernel.gateId, decision: kernel.decision as DecisionChoice }
  if (!gate) return { taskId: item.id, gateId: null }
  const decision = action.id.startsWith('gate:') ? action.id.slice('gate:'.length) : undefined
  return { taskId: item.id, gateId: gate.id, decision: decision as DecisionChoice | undefined }
}
