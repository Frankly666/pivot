/* SA-62 W0 second rework · W-A03 / W-B03 — session-level clarify gates.
 *
 * The live snapshot has MORE THAN ONE open gate with `task_id: null`, so no
 * WorkItemDto carries them and 待你处理 never saw them. `classifyBucket` and
 * `MissionBoardColumn` are task-state based; rather than invent a third
 * projection or new styles, this module synthesizes ONE kernel-safe pseudo task
 * PER open session gate from the real gate DTO and appends them to the attention
 * column's existing item list. Every pseudo id carries its own gate id, so the
 * card, the peek, the CardSheet and the resolve context all bind the SAME gate.
 * The pseudo tasks use the donor `.card` / `.mission-peek` / `card-sheet`
 * classes verbatim.
 *
 * Nothing here calls `/user/tasks/*`: the projected action for these surfaces is
 * `gate:answer` only, whose context binds the real gate id for
 * `CardSheet` → `cardActionRunner` → `KernelTransport.resolveGate`.
 */
import type { CardAction, CardActionContext, GateDto, WorkItemDto } from '../../contracts/api'
import { cardActions as projectCardActions, actionContext as projectActionContext } from './cardActions'
import { emptyTaskLineage } from '../../lib/taskLedgerFields'

/** Prefix of a reserved pseudo id; never a kernel task id. */
export const SESSION_GATE_CARD_PREFIX = 'session:clarify:'

/** One stable card id per real session gate (SearchCommand / SSE task upserts ignore it). */
export function sessionGateCardId(gateId: string): string {
  return `${SESSION_GATE_CARD_PREFIX}${gateId}`
}

/** The gate id carried by a pseudo card id, or null for real kernel task ids. */
export function sessionGateId(id: string): string | null {
  return isSessionGateCard(id) ? id.slice(SESSION_GATE_CARD_PREFIX.length) : null
}

export function isSessionGateCard(id: string): boolean {
  return id.startsWith(SESSION_GATE_CARD_PREFIX) && id.length > SESSION_GATE_CARD_PREFIX.length
}

/** EVERY open session clarify, in kernel order — never a `.find()` first-only. */
export function openSessionGates(gates: readonly GateDto[]): readonly GateDto[] {
  return gates.filter((gate) => gate.task_id === null && gate.state === 'open')
}

/** First open session gate, kept for callers that only need one target. */
export function openSessionGate(gates: readonly GateDto[]): GateDto | undefined {
  return openSessionGates(gates)[0]
}

/** The exact gate projected by ONE pseudo card, matched by its own id. */
export function gateForSessionCard(item: WorkItemDto, gates: readonly GateDto[]): GateDto | undefined {
  const gateId = sessionGateId(item.id)
  return gateId ? openSessionGates(gates).find((gate) => gate.id === gateId) : undefined
}

/** The waiting-column card for ONE session clarify; fields come from the real gate. */
export function sessionGateCard(gate: GateDto): WorkItemDto {
  const question = typeof gate.payload?.question === 'string' ? gate.payload.question : ''
  return {
    id: sessionGateCardId(gate.id),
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
    ...emptyTaskLineage(),
    created_at: gate.created_at,
    updated_at: gate.created_at,
  }
}

/** Attention-column items = real tasks + one card per open session clarify. */
export function withSessionGate(items: readonly WorkItemDto[], gates: readonly GateDto[]): readonly WorkItemDto[] {
  const sessionCards = openSessionGates(gates).map(sessionGateCard)
  return sessionCards.length ? [...items, ...sessionCards] : items
}

/** Only the gate decision is projected for the pseudo card: no cancel/followup/link.
 * `openGateFor` binds by `task_id` (null here), so the card's OWN session gate is
 * passed explicitly to the existing `cardActions` projector. */
export function sessionCardActions(item: WorkItemDto, gates: readonly GateDto[]): readonly CardAction[] {
  if (!isSessionGateCard(item.id)) return projectCardActions(item, gates)
  const gate = gateForSessionCard(item, gates)
  return gate
    ? projectCardActions(item, [{ ...gate, task_id: item.id }]).filter((action) => action.id.startsWith('gate:'))
    : []
}

/** Transport target = THIS card's real kernel gate id, never the pseudo task id
 * and never another open gate's id. */
export function sessionActionContext(item: WorkItemDto, gates: readonly GateDto[], action: CardAction): CardActionContext {
  const gate = gateForSessionCard(item, gates)
  return gate
    ? { taskId: null, gateId: gate.id, decision: action.id.startsWith('gate:') ? action.id.slice('gate:'.length) as CardActionContext['decision'] : undefined }
    : projectActionContext(item, gates, action)
}
