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
    // Orca's `deriveTurnFoldRow.replyEnd` is undefined for a reasoning row;
    // only an assistant's spoken reply ends on words/work.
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
 * before a steer, back-to-back replies within a turn, and the two pieces of a
 * reply split by thinking show or fold together. Answers never fold.
 * `lastThought` / `splitFrom` are Orca's `native-chat-turn-fold.ts:243-293`;
 * without them the thinking row ahead of the answer folds on settlement. */
export function orcaTurnAnswerRows(folds: readonly FoldRow[]): Set<number> {
  const answers = new Set<number>()
  const latest = new Map<string, number>()
  const previousDrawn = new Map<string, number>()
  const lastThought = new Map<string, number>()
  const splitFrom = new Map<number, number>()
  for (const [index, row] of folds.entries()) {
    const key = row.turnKey
    if (key === undefined) continue
    const answer = latest.get(key)
    const previous = previousDrawn.get(key)
    if (answer !== undefined && row.endsAnswer) {
      answers.add(answer)
      latest.delete(key)
    }
    if (row.draws && row.role === 'reasoning') lastThought.set(key, index)
    else if (row.draws && !row.outlivesTurn) {
      // Back-to-back replies within a turn all stay visible; a reply that work
      // follows folds. Orca's `splitFrom` keeps the two pieces of one reply
      // split by thinking together, so the thinking row does not strand the
      // answer's earlier piece in the fold.
      if (previous !== undefined && folds[previous]?.replyEnd === 'words' && row.replyEnd) {
        if ((lastThought.get(key) ?? -1) > previous) splitFrom.set(index, previous)
        else answers.add(previous)
      }
      previousDrawn.set(key, index)
    }
    if (row.rendersProse && (row.role === 'assistant' || row.role === 'system')) latest.set(key, index)
  }
  for (const index of latest.values()) answers.add(index)
  for (const answer of [...answers]) {
    const piece = splitFrom.get(answer)
    if (piece !== undefined) answers.add(piece)
    // Orca's "later piece -> earlier piece of one reply split by thinking; the
    // pieces show or fold together" (`native-chat-turn-fold.ts:243-293`). In
    // Pivot2 the split is a real `kind=reasoning` reasoning row immediately
    // above its provider's assistant reply, so that thought is the earlier
    // piece of the answer and shares its visibility. This keeps the settled
    // turn's working rows folded behind the status anchor while the thinking
    // row itself sits above the answer (C3 / `nativeChatTurnAnswerRows`).
    const key = folds[answer]?.turnKey
    const thought = key === undefined ? undefined : lastThought.get(key)
    if (thought !== undefined && thought < answer) answers.add(thought)
  }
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
  // Orca `nativeChatTurnFold` keeps the LAST work row of a settled turn visible
  // (its `failedHook` clause, native-chat-turn-fold.ts:295-322). With a split
  // reasoning row above the answer, the last work row IS the thinking row, so
  // it stays drawn in the collapsed settled turn; expanding the fold then puts
  // it above the answer. Pivot2 has no failed hooks, so `!row.failedHook` is
  // always true here and only the last-work index matters.
  const lastWorkByTurn = new Map<string, number>()
  for (const [index, row] of folds.entries()) {
    if (row.turnKey !== undefined && row.draws) lastWorkByTurn.set(row.turnKey, index)
  }
  const foldedRows = new Set<number>()
  const foldableTurnKeys = new Set<string>()
  for (const [index, row] of folds.entries()) {
    const { turnKey } = row
    // User anchors, durable task/roster reports and turn explanations remain
    // outside the fold; no-prose turns fold wholly behind the status anchor.
    if (turnKey === undefined || row.role === 'user' || !row.draws ||
      row.outlivesTurn || !settledTurnKeys.has(turnKey)) continue
    if (answers.has(index) || index > (lastWorkByTurn.get(turnKey) ?? -1)) continue
    foldableTurnKeys.add(turnKey)
    if (!expandedTurnKeys.has(turnKey)) foldedRows.add(index)
  }
  return { foldedRows, foldableTurnKeys }
}

/** The row-fact subset of Orca's `NativeChatRowContentMetrics`
 * (`native-chat-row-height-estimate.ts:18-31,117-150`). The kernel publishes
 * text, tool calls and one durable roster row per dispatched turn; it has no
 * image blocks or provider frame blocks. `textLines` is Orca's
 * `estimateNativeChatTextLines(markdown, 96)` at the default typography. */
interface OrcaRowMetrics {
  readonly role: string
  readonly textLines: number
  readonly imageCount: number
  readonly toolCount: number
  readonly subagentGroupCount: number
  readonly backgroundTaskCount: number
}
function orcaRowMetrics(row: OrcaTranscriptRow): OrcaRowMetrics {
  if (row.kind === 'roster') {
    return { role: 'tool', textLines: 0, imageCount: 0, toolCount: 0, subagentGroupCount: 1, backgroundTaskCount: 0 }
  }
  if (row.kind === 'run') {
    return { role: 'tool', textLines: 0, imageCount: 0, toolCount: row.calls.length, subagentGroupCount: 0, backgroundTaskCount: 0 }
  }
  const message = row.message
  return {
    role: message.role === 'user' ? 'user' : 'assistant',
    textLines: estimateOrcaTextLines(message.text),
    imageCount: 0,
    toolCount: message.tools.length,
    subagentGroupCount: 0,
    backgroundTaskCount: 0,
  }
}

/** Orca's `estimateNativeChatTextLines` (wrapped display lines, min 1 per
 * source line) with its default `charsPerLine: 96`; the kernel's prose is
 * already the markdown `nativeChatProseToMarkdown` would produce. */
function estimateOrcaTextLines(markdown: string, charsPerLine = 96): number {
  if (!markdown.length) return 0
  let lines = 0
  let lineStart = 0
  for (let index = 0; index <= markdown.length; index += 1) {
    if (index === markdown.length || markdown.charCodeAt(index) === 10) {
      lines += Math.max(1, Math.ceil((index - lineStart) / charsPerLine))
      lineStart = index + 1
    }
  }
  return lines
}

const drawsWork = (metrics: OrcaRowMetrics): boolean =>
  metrics.toolCount + metrics.subagentGroupCount + metrics.backgroundTaskCount > 0
/** Orca's `nativeChatMetricsDrawProse`, `...EndOnWork`, `...DrawOnlyWork`. */
const metricsDrawProse = (metrics: OrcaRowMetrics): boolean =>
  metrics.role !== 'reasoning' && (metrics.textLines > 0 || metrics.imageCount > 0)
const metricsEndOnWork = (metrics: OrcaRowMetrics): boolean =>
  metrics.role === 'reasoning' ||
  ((metrics.role === 'assistant' || metrics.role === 'system') && drawsWork(metrics))
const metricsDrawOnlyWork = (metrics: OrcaRowMetrics): boolean =>
  metrics.role === 'reasoning' || (!metricsDrawProse(metrics) && drawsWork(metrics))

/** Orca's `nativeChatSlotEndsOnBar` (`native-chat-activity-row-joins.ts:54-61`).
 * Pivot2 has no turn diffs, receipts or opened pull requests. */
function orcaSlotEndsOnBar(slot: OrcaTurnSlot): boolean {
  return slot.status !== null && (slot.statusAbove !== true || !slot.drawsRow)
}

/** Orca's `opensJoined` (`native-chat-turn-bar-joins.ts:24-47`): the slot
 * opens on a work row of this turn (kernel roster/task rows stand in for
 * Orca's subagent group / background task rows). No compaction boundary,
 * item notes, bot updates or receipts exist in Pivot2. */
function orcaOpensJoined(slot: OrcaTurnSlot | undefined, ownBar: boolean, turnKey: string | undefined): boolean {
  if (!slot || !(ownBar || slot.status === null || slot.statusAbove !== true) || !slot.drawsRow) return false
  // Pivot2's transcript has no "New" marker or timed rows between slots, so
  // `nativeChatBarDrawsJoin` is true for every `barJoinsBelow` here.
  return slot.turnKey === turnKey && metricsDrawOnlyWork(orcaRowMetrics(slot.row))
}

/** Orca's `markNativeChatTurnBarJoins` (`native-chat-turn-bar-joins.ts:66-88`). */
function markBarJoins(slots: readonly OrcaTurnSlot[]): void {
  slots.forEach((slot, index) => {
    if (slot.status === null) return
    const joins = slot.statusAbove === true && slot.drawsRow
      ? orcaOpensJoined(slot, true, slot.turnKey)
      : orcaSlotEndsOnBar(slot) && orcaOpensJoined(slots[index + 1], false, slot.turnKey)
    if (joins) slot.barJoinsBelow = true
  })
}

/** Orca's `endsWorkAboveReply` (`native-chat-activity-row-joins.ts:64-77`). */
function orcaEndsWorkAboveReply(slot: OrcaTurnSlot, next: OrcaTurnSlot): boolean {
  return slot.drawsRow &&
    (slot.status === null || slot.statusAbove === true) &&
    metricsEndOnWork(orcaRowMetrics(slot.row)) &&
    metricsDrawProse(orcaRowMetrics(next.row))
}

/** Orca's `markNativeChatTurnContinuations` (`native-chat-activity-row-joins.ts:84-110`):
 * the row's next assistant step sits 8px below rather than a whole column
 * gap below. `NativeChatTranscriptRow.tsx:177-188` draws `-mb-2` for a
 * continuation that does not `endsBlock`, does not hold its response's
 * actions in a settled turn, and has no "New" line below (Pivot2 has none). */
function markContinuations(slots: readonly OrcaTurnSlot[], turnIsOpen: (key: string) => boolean): void {
  for (let index = 0; index < slots.length - 1; index += 1) {
    const slot = slots[index]!
    const next = slots[index + 1]!
    if (slot.turnKey === undefined || next.turnKey !== slot.turnKey ||
      !(next.row.kind === 'message' && (next.row.message.role === 'assistant' || next.row.message.role === 'reasoning')) ||
      !next.drawsRow) continue
    slot.continuesTurn = true
    if ((slot.row.kind === 'message' && slot.row.message.role === 'user') ||
      orcaSlotEndsOnBar(slot) ||
      (turnIsOpen(slot.turnKey) && orcaEndsWorkAboveReply(slot, next))) slot.endsBlock = true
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
  const workingTurnKey = timings.find((timing) => timing.workedSeconds === null)?.turnId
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
      activeTurnIsWorking: turnKey !== undefined && turnKey === workingTurnKey,
    }
  })
  // A folded row still draws its turn's status bar, as Orca's slot does.
  const drawn = slots.filter((slot) => slot.drawsRow || slot.status)
  // Orca's `endsResponse`: one action holder per turn, its last drawn
  // assistant row with words (`native-chat-transcript-slots.ts:277-313`).
  const lastWordsByTurn = new Map<string, OrcaTurnSlot>()
  for (const slot of drawn) {
    slot.endsResponse = false
    if (slot.turnKey === undefined || !slot.drawsRow ||
      !(slot.row.kind === 'message' && slot.row.message.role === 'assistant')) continue
    if (metricsDrawProse(orcaRowMetrics(slot.row))) lastWordsByTurn.set(slot.turnKey, slot)
  }
  for (const slot of lastWordsByTurn.values()) slot.endsResponse = true
  markBarJoins(drawn)
  markContinuations(drawn, (key) => !settledTurnKeys.has(key) || expandedTurnKeys.has(key))
  return drawn
}
