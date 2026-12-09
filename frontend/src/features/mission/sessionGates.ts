/* SA-62 W0 rework · W-A03 / W-B03 — session-level clarify gates.
 *
 * The live snapshot's only two open gates are `task_id: null` (session clarifies),
 * so no WorkItemDto carries them and 待你处理 never saw them. `classifyBucket` and
 * `MissionBoardColumn` are task-state based; rather than invent a third projection
 * or new styles, this module synthesizes ONE kernel-safe pseudo task from the real
 * gate DTO and appends it to the attention column's existing item list. The pseudo
 * task uses the donor `.card` / `.mission-peek` / `card-sheet` classes verbatim.
 *
 * Nothing here calls `/user/tasks/*`: the projected action for this surface is
 * `gate:answer` only, whose context binds the real gate id for
 * `CardSheet` → `cardActionRunner` → `KernelTransport.resolveGate`.
 */
import type { CardAction, CardActionContext, GateDto, WorkItemDto } from '../../contracts/api'
import { cardActions as projectCardActions, actionContext as projectActionContext } from './cardActions'

/** Reserved, never a kernel task id. SearchCommand and SSE task upserts ignore it. */
export const SESSION_GATE_CARD_ID = 'session:clarify'

export function openSessionGate(gates: readonly GateDto[]): GateDto | undefined {
  return gates.find((gate) => gate.task_id === null && gate.state === 'open')
}

export function isSessionGateCard(id: string): boolean {
  return id === SESSION_GATE_CARD_ID
}

/** The waiting-column card for ONE session clarify; fields come from the real gate. */
export function sessionGateCard(gate: GateDto): WorkItemDto {
  const question = typeof gate.payload?.question === 'string' ? gate.payload.question : ''
  return {
    id: SESSION_GATE_CARD_ID,
    session_id: gate.session_id,
    state: 'waiting',
    plugin: 'Super Agent',
    access: 'readonly',
    repo: null,
    priority: 2,
    goal: question || '会话澄清',
    latest_result: null,
    blocker: question || null,
    next_action: null,
    artifacts: [],
    iteration: 1,
    parent_task_id: null,
    after_task_id: null,
    created_at: gate.created_at,
    updated_at: gate.created_at,
  }
}

/**
 * Attention-column items = real waiting/blocked tasks + the session clarify card.
 * Search still narrows by the real text fields (goal = the kernel question).
 */
export function withSessionGate(items: readonly WorkItemDto[], gates: readonly GateDto[]): readonly WorkItemDto[] {
  const gate = openSessionGate(gates)
  return gate ? [...items, sessionGateCard(gate)] : items
}

/** Only the gate decision is projected for the pseudo card: no cancel/followup/link.
 * `openGateFor` binds by `task_id` (null here), so the real session gate is passed
 * explicitly to the existing `cardActions` projector. */
export function sessionCardActions(item: WorkItemDto, gates: readonly GateDto[]): readonly CardAction[] {
  if (!isSessionGateCard(item.id)) return projectCardActions(item, gates)
  const gate = openSessionGate(gates)
  return gate
    ? projectCardActions(item, [{ ...gate, task_id: item.id }]).filter((action) => action.id.startsWith('gate:'))
    : []
}

/** Transport target = the real kernel gate id, never the pseudo task id. */
export function sessionActionContext(item: WorkItemDto, gates: readonly GateDto[], action: CardAction): CardActionContext {
  const gate = isSessionGateCard(item.id) ? openSessionGate(gates) : undefined
  return gate
    ? { taskId: null, gateId: gate.id, decision: action.id.startsWith('gate:') ? action.id.slice('gate:'.length) as CardActionContext['decision'] : undefined }
    : projectActionContext(item, gates, action)
}
