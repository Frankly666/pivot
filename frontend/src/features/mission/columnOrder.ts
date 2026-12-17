import { browserPreferences } from '../../lib/prefs'
import type { MissionBoardColumnId } from '../../lib/missionCounts'
import { TRACK_ORDER } from './boardTracks'

// v2 had no working To Do lane and separate archive/completion columns.
// Preserve the relative order of explicitly arranged tracks during migration.
export const COLUMN_ORDER_KEY = 'pivot2:board-column-order:v3'
const LEGACY_KEY = 'pivot2:board-column-order:v2'

export function parseColumnOrder(raw: string | null): readonly MissionBoardColumnId[] | null {
  if (!raw) return null
  let parsed: unknown
  try { parsed = JSON.parse(raw) } catch { return null }
  if (!Array.isArray(parsed) || !parsed.length || new Set(parsed).size !== parsed.length) return null
  if (parsed.some(id => !TRACK_ORDER.includes(id) && id !== 'archived')) return null
  const prior = parsed.filter(id => id !== 'archived')
  if (!prior.includes('todo')) prior.unshift('todo')
  return [...prior, ...TRACK_ORDER.filter(id => !prior.includes(id))]
}

export function loadColumnOrder(): readonly MissionBoardColumnId[] {
  try {
    return parseColumnOrder(browserPreferences.read(COLUMN_ORDER_KEY)) ??
      parseColumnOrder(browserPreferences.read(LEGACY_KEY)) ?? TRACK_ORDER
  } catch { return TRACK_ORDER }
}

export function persistColumnOrder(order: readonly MissionBoardColumnId[]): void {
  try { browserPreferences.write(COLUMN_ORDER_KEY, JSON.stringify(order)) } catch { /* storage unavailable */ }
}

/** Move one column to a target index, leaving the others in their relative order. */
export function moveColumn(order: readonly MissionBoardColumnId[], id: MissionBoardColumnId, index: number): readonly MissionBoardColumnId[] {
  const from = order.indexOf(id)
  const to = Math.max(0, Math.min(order.length - 1, index))
  if (from < 0 || from === to) return order
  const next = order.filter((entry) => entry !== id)
  next.splice(to, 0, id)
  return next
}
