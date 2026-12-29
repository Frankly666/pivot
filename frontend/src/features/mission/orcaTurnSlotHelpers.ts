import type { OrcaTranscriptRow } from './orcaTurnSlots'

export function turnBarRows(rows: readonly OrcaTranscriptRow[], keys: readonly (string | undefined)[]): Map<string, { index: number; above: boolean }> {
  const bars = new Map<string, { index: number; above: boolean }>()
  const prompted = new Set<string>()
  rows.forEach((row, index) => {
    const key = keys[index]
    if (key !== undefined && row.kind === 'message' && row.message.role === 'user') prompted.add(key)
  })
  keys.forEach((key, index) => {
    if (key !== undefined && !bars.has(key)) bars.set(key, { index, above: !prompted.has(key) })
  })
  return bars
}

interface FoldRow {
  readonly turnKey: string | undefined
  readonly role: string
  readonly rendersProse: boolean
  readonly draws: boolean
  readonly outlivesTurn: boolean
  readonly endsAnswer: boolean
  readonly replyEnd: 'words' | 'work' | undefined
}

const rendersProse = (row: OrcaTranscriptRow): boolean =>
  row.kind === 'message' && row.message.role !== 'user' && (row.message.text.length > 0 || row.message.tools.length > 0)
const draws = (row: OrcaTranscriptRow): boolean =>
  row.kind !== 'message' || row.message.role === 'user' || rendersProse(row)

function orcaFoldRows(rows: readonly OrcaTranscriptRow[], keys: readonly (string | undefined)[]): FoldRow[] {
  return rows.map((row, index) => {
    const role = row.kind === 'message' ? row.message.role : 'tool'
    const prose = rendersProse(row)
    const userPrompt = row.kind === 'message' && row.message.role === 'user'
    const replyEnd = row.kind === 'message' && row.message.role === 'assistant' && prose
      ? (row.message.tools.length > 0 ? 'work' : 'words') : undefined
    return { turnKey: keys[index], role, rendersProse: prose, draws: draws(row),
      outlivesTurn: row.kind === 'roster', endsAnswer: userPrompt, replyEnd }
  })
}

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
    if (answer !== undefined && row.endsAnswer) { answers.add(answer); latest.delete(key) }
    if (row.draws && row.role === 'reasoning') lastThought.set(key, index)
    else if (row.draws && !row.outlivesTurn) {
      if (previous !== undefined && folds[previous]?.replyEnd === 'words' && row.replyEnd) {
        if ((lastThought.get(key) ?? -1) > previous) splitFrom.set(index, previous)
        else answers.add(previous)
      }
      previousDrawn.set(key, index)
    }
    if (row.rendersProse && row.role === 'assistant') latest.set(key, index)
  }
  for (const index of latest.values()) answers.add(index)
  for (const answer of answers) {
    const piece = splitFrom.get(answer)
    if (piece !== undefined) answers.add(piece)
  }
  return answers
}

export function orcaTurnFold(input: {
  readonly rows: readonly OrcaTranscriptRow[]
  readonly turnKeys: readonly (string | undefined)[]
  readonly settledTurnKeys: ReadonlySet<string>
  readonly expandedTurnKeys: ReadonlySet<string>
}): { foldedRows: ReadonlySet<number>; foldableTurnKeys: ReadonlySet<string> } {
  const { rows, turnKeys, settledTurnKeys, expandedTurnKeys } = input
  const answers = orcaTurnAnswerRows(orcaFoldRows(rows, turnKeys))
  const foldedRows = new Set<number>()
  const foldableTurnKeys = new Set<string>()
  rows.forEach((row, index) => {
    const turnKey = turnKeys[index]
    const role = row.kind === 'message' ? row.message.role : 'tool'
    const draw = draws(row)
    if (turnKey === undefined || role === 'user' || !draw || row.kind === 'roster' || !settledTurnKeys.has(turnKey)) return
    if (answers.has(index)) return
    foldableTurnKeys.add(turnKey)
    if (!expandedTurnKeys.has(turnKey)) foldedRows.add(index)
  })
  return { foldedRows, foldableTurnKeys }
}
