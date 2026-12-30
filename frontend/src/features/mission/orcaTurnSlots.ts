/* P0 dialog-orca · Orca's transcript slot projection, on Pivot2 kernel rows.
 *
 * Sources (Orca HEAD 29a39828):
 * - shared/native-chat/transcript/turns/native-chat-turn-grouping.ts
 *   (`nativeChatRowTurnKeys`, `nativeChatTurnBarRows`)
 * - shared/native-chat/transcript/folding/native-chat-turn-fold.ts
 *   (`nativeChatTurnFoldRow`, `nativeChatTurnAnswerRows`, `nativeChatTurnFold`)
 * - renderer/src/components/native-chat/conversation/slots/
 *   native-chat-transcript-slots.ts (`settledTurnKeys`, status at the turn's
 *   first row, `turnFolds`, `endsResponse`, `markNativeChatTurnContinuations`)
 * - native-chat-activity-row-joins.ts (`nativeChatSlotEndsOnBar`,
 *   `endsWorkAboveReply`), native-chat-turn-bar-joins.ts (`opensJoined`,
 *   `markNativeChatTurnBarJoins`), viewport/virtualization/
 *   native-chat-row-height-estimate.ts (`nativeChatRowContentMetrics`,
 *   `nativeChatMetricsEndOnWork`, `nativeChatMetricsDrawProse`,
 *   `nativeChatMetricsDrawOnlyWork`)
 * - shared/native-chat/transcript/turns/native-chat-turn-status.ts
 *   (`selectNativeChatTurnStatuses`: only `isWorking` has an `active` clock)
 *
 * Pivot2 has no journal blocks / receipts / host durations, so the fold sees
 * exactly the row facts the kernel publishes: role, prose, tool runs, roster
 * rows and the `turn` SSE's one settlement. User rows and task rows stay
 * outside the fold, as Orca's user anchors and `outlivesTurn` rows do. The
 * join's `metrics` is the row-fact subset of Orca's
 * `NativeChatRowContentMetrics` that these kernel rows can prove.
 */
import type { OrcaChatMessage, OrcaTurnTiming } from './orcaChatAdapter'
import { orcaTurnFold, turnBarRows } from './orcaTurnSlotHelpers'
import { markBarJoins, markContinuations, rendersProse } from './orcaTurnSlotJoins'

export { orcaTurnFold, orcaTurnAnswerRows } from './orcaTurnSlotHelpers'

export type OrcaTranscriptRow =
  | { readonly kind: 'message'; readonly message: OrcaChatMessage; readonly id: string; readonly turnKey?: string | undefined }
  /** A roster/task row that outlives its turn: Orca's `foldRow.outlivesTurn`. */
  | { readonly kind: 'roster'; readonly id: string; readonly turnKey?: string | undefined }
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
  /** Orca's `endsBlock`: the person's prompt, a row ending on its turn bar,
   *  or an open turn's work right above a reply. */
  endsBlock?: boolean
  /** Orca's `endsResponse`: the turn's last drawn assistant row with words.
   *  Its response controls keep the full gap below the row. */
  endsResponse?: boolean
  /** Orca's `activeTurnIsWorking`: only the live turn's own row is working. */
  activeTurnIsWorking?: boolean
  /** Orca's `barJoinsBelow` (native-chat-turn-bar-joins.ts): the turn's bar
   *  sits directly above a work/compaction row, which it pulls up close. */
  barJoinsBelow?: boolean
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
    // Task events and gates have an independent lifetime, even between two replies.
    else if ('turnKey' in row) current = undefined
    return current
  })
}

export function buildOrcaTurnSlots(input: {
  readonly rows: readonly OrcaTranscriptRow[]
  readonly timings: readonly OrcaTurnTiming[]
  readonly expandedTurnKeys: ReadonlySet<string>
}): readonly OrcaTurnSlot[] {
  const { rows, timings, expandedTurnKeys } = input
  const turnKeys = orcaTurnKeys(rows)
  const bars = turnBarRows(rows, turnKeys)
  const byTurn = new Map(timings.map((timing) => [timing.turnId, timing]))
  const settledTurnKeys = new Set(timings.filter((timing) => timing.workedSeconds !== null).map((timing) => timing.turnId))
  const { foldedRows, foldableTurnKeys } = orcaTurnFold({ rows, turnKeys, settledTurnKeys, expandedTurnKeys })
  const workingTurnKey = timings.find((timing) => timing.workedSeconds === null)?.turnId
  const slots: OrcaTurnSlot[] = rows.map((row, index) => {
    const turnKey = turnKeys[index]
    const folded = foldedRows.has(index)
    const bar = turnKey !== undefined ? bars.get(turnKey) : undefined
    const status = bar?.index === index ? byTurn.get(turnKey!) ?? null : null
    return { row, index, turnKey, status, statusAbove: status !== null && bar?.above === true,
      folded, drawsRow: !folded, turnFolds: turnKey !== undefined && foldableTurnKeys.has(turnKey),
      activeTurnIsWorking: turnKey !== undefined && turnKey === workingTurnKey }
  })
  const drawn = slots.filter((slot) => slot.drawsRow || slot.status)
  const lastWordsByTurn = new Map<string, OrcaTurnSlot>()
  for (const slot of drawn) {
    slot.endsResponse = false
    if (slot.turnKey === undefined || !slot.drawsRow ||
      !(slot.row.kind === 'message' && slot.row.message.role === 'assistant')) continue
    if (rendersProse(slot.row)) lastWordsByTurn.set(slot.turnKey, slot)
  }
  for (const slot of lastWordsByTurn.values()) slot.endsResponse = true
  markBarJoins(drawn)
  markContinuations(drawn, (key) => !settledTurnKeys.has(key) || expandedTurnKeys.has(key))
  return drawn
}
