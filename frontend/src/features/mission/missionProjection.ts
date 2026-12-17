/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__missionProjection.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:232 (data-act="toggle-pause")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** SA-33 projection: 3 columns × 280 (进行中 · 待你处理 · 已归档) + board-level 已完成 fold. */
import type { GateDto, WorkItemDto } from '../../contracts/api'
import {
  classifyBucket, COLUMN_TITLES, DEFAULT_COLUMN_ORDER, countMissionBuckets, endedColumnCount,
  type BucketSection, type ColumnSection, type MissionBoardColumnId, type MissionBucket, type MissionFilter,
} from '../../lib/missionCounts'

export type { BucketSection, ColumnSection, MissionBoardColumnId, MissionBucket, MissionFilter }
export { classifyBucket, COLUMN_TITLES, DEFAULT_COLUMN_ORDER, endedColumnCount }

export interface MissionProjection {
  /** The three columns, always in the DEFAULT (state) order; the view reorders them for display. */
  readonly sections: readonly ColumnSection[]
  readonly counts: Readonly<Record<MissionFilter, number>>
  /** Legacy alias for the failed/cancelled bucket; the 已归档 column renders the same items. */
  readonly archived: BucketSection
  /** Board-level fold (collapsed by default): 已完成 only. The archived cards are a column now. */
  readonly history: BoardArchive
}

export interface BoardArchive {
  readonly completed: readonly WorkItemDto[]
  /** Legacy mirror of the 已归档 column's items; the fold itself never renders them. */
  readonly archived: readonly WorkItemDto[]
  /** Legacy combined 已完成 + 已归档 count; the fold head counts `completed` only. */
  readonly count: number
}

/**
 * Search is the only remaining filter (the three columns ARE the status surface).
 * `filter` is accepted as an optional legacy argument so older callers still compile, but it
 * never hides a column anymore.
 */
export function buildMissionProjection(
  items: readonly WorkItemDto[],
  filterOrQuery: MissionFilter | string = 'all',
  legacyQuery = '',
  gates: readonly GateDto[] = [],
): MissionProjection {
  const query = typeof filterOrQuery === 'string' && !isMissionFilter(filterOrQuery) ? filterOrQuery : legacyQuery
  const q = query.trim().toLowerCase()
  const matched = q
    ? items.filter((it) => `${it.id} ${it.goal} ${it.plugin} ${it.latest_result ?? ''}`.toLowerCase().includes(q))
    : items

  const buckets: Record<MissionBucket, WorkItemDto[]> = { attention: [], running: [], completed: [], archived: [] }
  for (const item of matched) buckets[classifyBucket(item, gates)].push(item)

  const archived: BucketSection = { bucket: 'archived', title: '已归档', items: buckets.archived }
  const byId: Record<MissionBoardColumnId, ColumnSection> = {
    // Local drafts are projected only by boardTracks; never fabricate kernel rows.
    todo: { id: 'todo', bucket: 'todo', title: COLUMN_TITLES.todo, count: 0, items: [], archived },
    running: { id: 'running', bucket: 'running', title: COLUMN_TITLES.running, count: buckets.running.length, items: buckets.running, archived },
    attention: { id: 'attention', bucket: 'attention', title: COLUMN_TITLES.attention, count: buckets.attention.length, items: buckets.attention, archived },
    archived: { id: 'archived', bucket: 'archived', title: COLUMN_TITLES.archived, count: buckets.archived.length, items: buckets.archived, archived },
    completed: { id: 'completed', bucket: 'completed', title: COLUMN_TITLES.completed, count: buckets.completed.length, items: buckets.completed, archived },
  }
  const history: BoardArchive = {
    completed: buckets.completed,
    archived: buckets.archived,
    count: endedColumnCount(buckets.completed.length, buckets.archived.length),
  }
  return { sections: DEFAULT_COLUMN_ORDER.map((id) => byId[id]), counts: countMissionBuckets(items, gates), archived, history }
}

function isMissionFilter(value: string): value is MissionFilter {
  return value === 'all' || value === 'attention' || value === 'running' || value === 'completed' || value === 'archived'
}

/** Counters for the status popover: derived from all items, not from the search-filtered projection. */
export function missionCounts(items: readonly WorkItemDto[]): Readonly<Record<MissionFilter, number>> {
  return countMissionBuckets(items)
}
