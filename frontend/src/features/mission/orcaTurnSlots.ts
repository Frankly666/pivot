/* P0 dialog-orca · Orca's transcript slot projection, on Pivot2 kernel rows.
 *
 * Sources (Orca HEAD 29a39828):
 * - shared/native-chat/transcript/turns/native-chat-turn-grouping.ts
 *   (`nativeChatRowTurnKeys`, `nativeChatTurnBarRows`)
 * - shared/native-chat/transcript/folding/native-chat-turn-fold.ts
 *   (`nativeChatTurnFoldRow`, `nativeChatTurnAnswerRows`, `nativeChatTurnFold`)
 * - renderer/src/components/native-chat/conversation/slots/
 *   native-chat-transcript-slots.ts (`settledTurnKeys`, status at the turn's
 *   first row, `turnFolds`, `markNativeChatTurnContinuations`)
 * - shared/native-chat/transcript/turns/native-chat-turn-status.ts
 *   (`selectNativeChatTurnStatuses`: only `isWorking` has an `active` clock)
 *
 * Pivot2 has no journal blocks / receipts / host durations, so the fold sees
 * exactly the row facts the kernel publishes: role, prose, tool runs, roster
 * rows and the `turn` SSE's one settlement. User rows and task rows stay
 * outside the fold, as Orca's user anchors and `outlivesTurn` rows do.
 */
import type { OrcaChatMessage, OrcaTurnTiming } from './orcaChatAdapter'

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

/** Orca `nativeChatTurnBarRows`: one bar at each turn's first row. The bar's
 * `above` is for a provider-opened turn whose opener is not loaded in this
 * conversation; a kernel `turn_id` (trn_…) never equals the user message id,
 * so the prompt's presence, not the id equality, decides where its bar draws. */
function turnBarRows(rows: readonly OrcaTranscriptRow[], keys: readonly (string | undefined)[]): Map<string, { index: number; above: boolean }> {
  const bars = new Map<string, { index: number; above: boolean }>()
  keys.forEach((key, index) => {
    if (key !== undefined && !bars.has(key)) {
      // A user row in the same turn is that turn's prompt; Orca's clock runs
      // beneath it (`NativeChatWorkingStatus.tsx:47`). Only a turn whose first
      // rows have no prompt of their own gets an above-row bar.
      const prompted = rows.some((row, other) =>
        keys[other] === key && row.kind === 'message' && row.message.role === 'user')
      bars.set(key, { index, above: !prompted })
    }
  })
  return bars
}

/** `nativeChatRowRendersProse` for the kernel's row shapes. */
const rendersProse = (row: OrcaTranscriptRow): boolean =>
  row.kind === 'message' && row.message.role !== 'user' && (row.message.text.length > 0 || row.message.tools.length > 0)

/** `nativeChatTurnFoldRow.draws`: an invisible row cannot justify disclosure. */
const draws = (row: OrcaTranscriptRow): boolean =>
  row.kind !== 'message' || row.message.role === 'user' || rendersProse(row)

/** `nativeChatTurnFoldRow`: the kernel has no plan/question/hook blocks, so
 * `endsAnswer` is a person's prompt, `replyEnd` an assistant's prose, and
 * `outlivesTurn` the roster/task row that outlives its turn. */
interface FoldRow {
  readonly turnKey: string | undefined
  readonly role: string
  readonly rendersProse: boolean
  readonly draws: boolean
  readonly outlivesTurn: boolean
  readonly endsAnswer: boolean
  readonly replyEnd: 'words' | 'work' | undefined
}
function orcaFoldRows(rows: readonly OrcaTranscriptRow[], keys: readonly (string | undefined)[]): FoldRow[] {
  return rows.map((row, index) => {
    const role = row.kind === 'message' ? row.message.role : 'tool'
    const prose = rendersProse(row)
    const userPrompt = row.kind === 'message' && row.message.role === 'user'
    const replyEnd = row.kind === 'message' && row.message.role === 'assistant' && prose
      ? (row.message.tools.length > 0 ? 'work' : 'words') : undefined
    return {
      turnKey: keys[index],
      role,
      rendersProse: prose,
      draws: draws(row),
      outlivesTurn: row.kind === 'roster',
      endsAnswer: userPrompt,
      replyEnd,
    }
  })
}

/** Orca `nativeChatTurnAnswerRows`: the last assistant prose per turn, prose
 * before a steer, and back-to-back replies within a turn. Answers never fold. */
export function orcaTurnAnswerRows(folds: readonly FoldRow[]): Set<number> {
  const answers = new Set<number>()
  const latest = new Map<string, number>()
  const previousDrawn = new Map<string, number>()
  for (const [index, row] of folds.entries()) {
    const key = row.turnKey
    if (key === undefined) continue
    const answer = latest.get(key)
    const previous = previousDrawn.get(key)
    if (answer !== undefined && row.endsAnswer) {
      answers.add(answer)
      latest.delete(key)
    }
    if (row.draws && !row.outlivesTurn) {
      // Back-to-back replies within a turn all stay visible; a reply that work
      // follows folds.
      if (previous !== undefined && folds[previous]?.replyEnd === 'words' && row.replyEnd) {
        answers.add(previous)
      }
      previousDrawn.set(key, index)
    }
    if (row.rendersProse && (row.role === 'assistant' || row.role === 'system')) latest.set(key, index)
  }
  for (const index of latest.values()) answers.add(index)
  return answers
}

/** Orca's `nativeChatTurnFold`: a settled turn hides its work behind the
 * answer + roster rows, and offers disclosure only when it really hides rows. */
export function orcaTurnFold(input: {
  readonly rows: readonly OrcaTranscriptRow[]
  readonly turnKeys: readonly (string | undefined)[]
  readonly settledTurnKeys: ReadonlySet<string>
  readonly expandedTurnKeys: ReadonlySet<string>
}): { foldedRows: ReadonlySet<number>; foldableTurnKeys: ReadonlySet<string> } {
  const { rows, turnKeys, settledTurnKeys, expandedTurnKeys } = input
  const folds = orcaFoldRows(rows, turnKeys)
  const answers = orcaTurnAnswerRows(folds)
  const foldedRows = new Set<number>()
  const foldableTurnKeys = new Set<string>()
  for (const [index, row] of folds.entries()) {
    const { turnKey } = row
    // User anchors, durable task/roster reports and turn explanations remain
    // outside the fold; no-prose turns fold wholly behind the status anchor.
    if (turnKey === undefined || row.role === 'user' || !row.draws ||
      row.outlivesTurn || !settledTurnKeys.has(turnKey)) continue
    if (answers.has(index)) continue
    foldableTurnKeys.add(turnKey)
    if (!expandedTurnKeys.has(turnKey)) foldedRows.add(index)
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
    // Orca's `nativeChatSlotEndsOnBar`: a bar under its row ends that block;
    // in an open turn, work right above the reply's words does too.
    if (slot.row.kind === 'message' && slot.row.message.role === 'user') slot.endsBlock = true
    else if (slot.status && !slot.statusAbove) slot.endsBlock = true
    else if (turnIsOpen(slot.turnKey) && slot.row.kind === 'run') slot.endsBlock = true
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
  const bars = turnBarRows(rows, turnKeys)
  const byTurn = new Map(timings.map((timing) => [timing.turnId, timing]))
  const settledTurnKeys = new Set(
    timings.filter((timing) => timing.workedSeconds !== null).map((timing) => timing.turnId),
  )
  const { foldedRows, foldableTurnKeys } = orcaTurnFold({ rows, turnKeys, settledTurnKeys, expandedTurnKeys })
  const slots: OrcaTurnSlot[] = rows.map((row, index) => {
    const turnKey = turnKeys[index]
    const folded = foldedRows.has(index)
    const bar = turnKey !== undefined ? bars.get(turnKey) : undefined
    const status = bar?.index === index ? byTurn.get(turnKey!) ?? null : null
    // Orca's `statusAbove`: only provider-opened turns (no prompt) put the bar
    // above the first row; the kernel's turn_id never equals the prompt's id.
    const statusAbove = status !== null && bar?.above === true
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
  const drawn = slots.filter((slot) => slot.drawsRow || slot.status)
  markContinuations(drawn, (key) => !settledTurnKeys.has(key) || expandedTurnKeys.has(key))
  return drawn
}
