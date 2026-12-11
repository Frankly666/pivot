/* P0 dialog-orca · Orca's transcript slot projection, on Pivot2 kernel rows.
 *
 * Sources (Orca HEAD 29a39828):
 * - shared/native-chat/transcript/turns/native-chat-turn-grouping.ts
 * - shared/native-chat/transcript/folding/native-chat-turn-fold.ts
 *   (`nativeChatTurnAnswerRows` / `nativeChatTurnFold`: answers, work,
 *    foldableTurnKeys, foldedRows)
 * - renderer/src/components/native-chat/conversation/slots/
 *   native-chat-transcript-slots.ts (`settledTurnKeys`, status at the turn's
 *   first row, `turnFolds`, `markNativeChatTurnContinuations`)
 * - shared/native-chat/transcript/turns/native-chat-turn-status.ts
 *   (`selectNativeChatTurnStatuses`: only `isWorking` has an `active` clock)
 *
 * Pivot2 has no journal blocks / receipts / host durations, so the fold sees
 * exactly the row facts the kernel publishes: role, prose, tool runs and the
 * `turn` SSE's one settlement. User rows and task rows stay outside the fold.
 */
import type { OrcaChatMessage, OrcaTurnTiming } from './orcaChatAdapter'

export type OrcaTranscriptRow =
  | { readonly kind: 'message'; readonly message: OrcaChatMessage; readonly id: string; readonly turnKey?: string | undefined }
  | { readonly kind: 'run'; readonly calls: import('./orcaChatAdapter').OrcaToolCall[]; readonly id: string; readonly turnKey?: string | undefined }

export interface OrcaTurnSlot {
  readonly row: OrcaTranscriptRow
  readonly index: number
  readonly turnKey: string | undefined
  /** The status at this turn's first row (below its prompt in the row). */
  readonly status: OrcaTurnTiming | null
  /** A turn with no user bubble carries its bar above its first row. */
  readonly statusAbove?: boolean
  /** Settled, unexpanded turn hides this row's own content. */
  readonly folded: boolean
  readonly drawsRow: boolean
  /** This turn really hides rows, so its status line gets a caret. */
  readonly turnFolds: boolean
  /** The next assistant/reasoning row is in the same turn: Orca's -mb-2 join. */
  continuesTurn?: boolean
  endsBlock?: boolean
}

/** Orca `nativeChatRowTurnKeys` with host `turn_id` attribution: mapped rows
 * win; otherwise a user row opens a turn by its own id. */
export function orcaTurnKeys(rows: readonly OrcaTranscriptRow[]): (string | undefined)[] {
  let current: string | undefined
  return rows.map((row) => {
    const message = row.kind === 'message' ? row.message : null
    if (row.turnKey !== undefined) current = row.turnKey
    else if (message?.turnId) current = message.turnId
    else if (message?.role === 'user') current = message.id
    return current
  })
}

/** Orca `nativeChatTurnBarRows`: one bar at the turn's first drawn row. */
function turnBarRows(keys: readonly (string | undefined)[]): Map<string, number> {
  const bars = new Map<string, number>()
  keys.forEach((key, index) => { if (key !== undefined && !bars.has(key)) bars.set(key, index) })
  return bars
}

/** `nativeChatRowRendersProse` for the kernel's row shapes. */
const rendersProse = (row: OrcaTranscriptRow): boolean =>
  row.kind === 'message' && row.message.role !== 'user' && (row.message.text.length > 0 || row.message.tools.length > 0)

/** Orca `nativeChatTurnAnswerRows`: last assistant prose per turn, prose
 * before another reply, and prose before a user's steer. Answers never fold. */
export function orcaTurnAnswerRows(rows: readonly OrcaTranscriptRow[], keys: readonly (string | undefined)[]): Set<number> {
  const answers = new Set<number>()
  const latest = new Map<string, number>()
  const previous = new Map<string, number>()
  for (const [index, row] of rows.entries()) {
    const key = keys[index]
    if (key === undefined) continue
    const prior = previous.get(key)
    if (row.kind === 'message' && row.message.role === 'user') {
      const answer = latest.get(key)
      if (answer !== undefined) answers.add(answer)
      latest.delete(key)
    }
    if (rendersProse(row) && prior !== undefined && rendersProse(rows[prior]!)) {
      answers.add(prior)
    }
    if (rendersProse(row)) latest.set(key, index)
    if (row.kind === 'message' || row.kind === 'run') previous.set(key, index)
  }
  for (const index of latest.values()) answers.add(index)
  return answers
}

/** Orca's settled-turn fold: user anchors, answers and running turns stay
 * drawn; other rows in a settled, unexpanded turn fold behind the status. */
export function orcaTurnFold(input: {
  readonly rows: readonly OrcaTranscriptRow[]
  readonly turnKeys: readonly (string | undefined)[]
  readonly settledTurnKeys: ReadonlySet<string>
  readonly expandedTurnKeys: ReadonlySet<string>
}): { foldedRows: ReadonlySet<number>; foldableTurnKeys: ReadonlySet<string> } {
  const { rows, turnKeys, settledTurnKeys, expandedTurnKeys } = input
  const answers = orcaTurnAnswerRows(rows, turnKeys)
  const foldedRows = new Set<number>()
  const foldableTurnKeys = new Set<string>()
  for (const [index, row] of rows.entries()) {
    const key = turnKeys[index]
    if (key === undefined || !settledTurnKeys.has(key)) continue
    if (row.kind === 'message' && row.message.role === 'user') continue
    if (answers.has(index)) continue
    foldableTurnKeys.add(key)
    if (!expandedTurnKeys.has(key)) foldedRows.add(index)
  }
  return { foldedRows, foldableTurnKeys }
}

/** Orca `markNativeChatTurnContinuations`: the row's next assistant step
 * sits 8px below rather than a whole column gap below. */
function markContinuations(slots: readonly OrcaTurnSlot[], turnIsOpen: (key: string) => boolean): void {
  for (let index = 0; index < slots.length - 1; index += 1) {
    const slot = slots[index]!
    const next = slots[index + 1]!
    if (slot.turnKey === undefined || next.turnKey !== slot.turnKey ||
      !(next.row.kind === 'message' && (next.row.message.role === 'assistant' || next.row.message.role === 'reasoning')) ||
      !next.drawsRow) continue
    slot.continuesTurn = true
    if (slot.row.kind === 'message' && slot.row.message.role === 'user') slot.endsBlock = true
    else if (slot.status) slot.endsBlock = true
    else if (turnIsOpen(slot.turnKey)) slot.endsBlock = true
  }
}

/** Build Orca's transcript slots: status at the first row of each turn,
 * settled folding, answer retention and continuation joins. */
export function buildOrcaTurnSlots(input: {
  readonly rows: readonly OrcaTranscriptRow[]
  readonly timings: readonly OrcaTurnTiming[]
  readonly expandedTurnKeys: ReadonlySet<string>
}): readonly OrcaTurnSlot[] {
  const { rows, timings, expandedTurnKeys } = input
  const turnKeys = orcaTurnKeys(rows)
  const bars = turnBarRows(turnKeys)
  const byTurn = new Map(timings.map((timing) => [timing.turnId, timing]))
  const settledTurnKeys = new Set(
    timings.filter((timing) => timing.workedSeconds !== null).map((timing) => timing.turnId),
  )
  const { foldedRows, foldableTurnKeys } = orcaTurnFold({ rows, turnKeys, settledTurnKeys, expandedTurnKeys })
  const slots: OrcaTurnSlot[] = rows.map((row, index) => {
    const turnKey = turnKeys[index]
    const folded = foldedRows.has(index)
    const status = turnKey !== undefined && bars.get(turnKey) === index ? byTurn.get(turnKey) ?? null : null
    const statusAbove = status !== null &&
      !(row.kind === 'message' && row.message.role === 'user' && row.message.id === turnKey)
    return {
      row,
      index,
      turnKey,
      status,
      statusAbove,
      folded,
      drawsRow: !folded,
      turnFolds: turnKey !== undefined && foldableTurnKeys.has(turnKey),
    }
  })
  // A folded row still draws its turn's status bar, as Orca's slot does.
  // Orca draws an unanchored (task-bound) prompt behind the global pane's
  // turn bar, so the bar alone keeps its place in the conversation.
  const drawn = slots.filter((slot) => slot.drawsRow || slot.status)
  markContinuations(drawn, (key) => !settledTurnKeys.has(key) || expandedTurnKeys.has(key))
  return drawn
}
