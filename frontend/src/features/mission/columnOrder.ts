/* spec-lib-25-kanban · local-only column order (MOTION.md / LAYOUT.md).
 * Only the DISPLAY order of the three columns is persisted; task state is never touched.
 */
import { browserPreferences } from '../../lib/prefs'
import { DEFAULT_COLUMN_ORDER, type MissionBoardColumnId } from '../../lib/missionCounts'

/** SA-84 #3: v2 — the board went from three columns to five (Todo first, 已完成 last). A v1 order
 * would otherwise be accepted as a subset and get Todo / 已完成 appended at the END. */
export const COLUMN_ORDER_KEY = 'pivot2:board-column-order:v2'

/** A stored order is accepted when it is a permutation of the official columns. Legacy orders
 * stored before 已归档 became a column are a permutation of a SUBSET: the missing columns are
 * appended in DEFAULT order, so an old two-column local order survives instead of being reset. */
export function parseColumnOrder(raw: string | null): readonly MissionBoardColumnId[] | null {
  if (!raw) return null
  let parsed: unknown
  try { parsed = JSON.parse(raw) } catch { return null }
  if (!Array.isArray(parsed) || parsed.length === 0 || parsed.length > DEFAULT_COLUMN_ORDER.length + 1) return null
  const ids = parsed.filter((id) => id !== 'todo')
  if (!ids.length) return null
  if (ids.some((id) => typeof id !== 'string' || !DEFAULT_COLUMN_ORDER.includes(id as MissionBoardColumnId))) return null
  if (new Set(ids).size !== ids.length) return null
  const stored = ids as MissionBoardColumnId[]
  const missing = DEFAULT_COLUMN_ORDER.filter((id) => !stored.includes(id))
  return [...stored, ...missing]
}

export function loadColumnOrder(): readonly MissionBoardColumnId[] {
  try { return parseColumnOrder(browserPreferences.read(COLUMN_ORDER_KEY)) ?? DEFAULT_COLUMN_ORDER }
  catch { return DEFAULT_COLUMN_ORDER }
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
