/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__missionCounts.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:523 (data-act="reconnect")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Mission bucketing shared by the board projection and the status counters.
 *
 * The four state buckets map onto the board columns — `attention` is renamed 「需要审批」 and
 * shares 待你处理 with blocked; `archived` (failed / cancelled) is its own trailing column;
 * `completed` stays in the board-level 已完成 fold below the board.
 * `failed` / `cancelled` remain terminal, archived outcomes; a blocker on a non-terminal task is
 * a 受阻 card STATUS inside 进行中, never a fifth bucket.
 */

import type { GateDto, WorkItemDto } from '../contracts/api'

export type MissionBucket = 'attention' | 'running' | 'completed' | 'archived'
export type MissionBoardColumnId = 'todo' | 'running' | 'attention' | 'archived' | 'completed'
export const DEFAULT_COLUMN_ORDER: readonly MissionBoardColumnId[] = ['attention', 'running', 'completed', 'archived']
export const COLUMN_TITLES: Readonly<Record<MissionBoardColumnId, string>> = {
  todo: 'Todo',
  running: '进行中',
  attention: '待你处理',
  archived: '已归档',
  completed: '已完成',
}
/** Legacy filter type retained for the pulse popover / registry compatibility; no filter UI on the topbar. */
export type MissionFilter = 'all' | MissionBucket

export interface BucketSection {
  readonly bucket: MissionBucket
  readonly title: string
  readonly items: readonly WorkItemDto[]
}

/** A column's bucket. `todo` is a column without kernel data (SA-84 #3), not a task state. */
export type MissionColumnBucket = MissionBucket | 'todo'

/** One rendered column. `archived` is the legacy in-column fold slot; the 已归档 column itself
 * carries the archived items in `items` and keeps an empty slot. */
export interface ColumnSection {
  readonly id: MissionBoardColumnId
  readonly bucket: MissionColumnBucket
  readonly title: string
  /** All tasks of this column, for the head count. */
  readonly count: number
  readonly items: readonly WorkItemDto[]
  readonly other?: readonly WorkItemDto[]
  readonly includeArchive?: boolean
  readonly archived: BucketSection
}

/** Legacy filter catalogue (no filter UI is rendered anymore); kept for old callers. */
/** @deprecated no filter UI is rendered; kept only for legacy callers/tests. */
export const MISSION_FILTERS: readonly { readonly id: MissionFilter; readonly label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'attention', label: '需要审批' },
  { id: 'running', label: '进行中' },
  { id: 'completed', label: '已完成' },
  { id: 'archived', label: '已归档' },
]

/** A non-terminal task carrying a blocker is 受阻: needs a human, so it sits in 待你处理. */
export function isBlocked(item: WorkItemDto): boolean {
  return !!item.blocker && (item.state === 'queued' || item.state === 'working')
}

export function classifyBucket(item: WorkItemDto, gates: readonly GateDto[] = []): MissionBucket {
  if (item.state === 'done') return 'completed'
  if (item.state === 'failed' || item.state === 'cancelled') return 'archived'
  if (gates.some(g => g.task_id === item.id && g.session_id === item.session_id && g.state === 'open')) return 'attention'
  if (item.state === 'waiting') return 'attention'
  if (isBlocked(item)) return 'attention'
  return 'running'
}

export function countMissionBuckets(items: readonly WorkItemDto[], gates: readonly GateDto[] = []): Record<MissionFilter, number> {
  const counts: Record<MissionFilter, number> = { all: items.length, attention: 0, running: 0, completed: 0, archived: 0 }
  for (const item of items) counts[classifyBucket(item, gates)] += 1
  return counts
}

/** Archive-fold head (former 已经结束 column head) = visible 已完成 cards + every task inside the collapsed 已归档 fold. */
export function endedColumnCount(completed: number, archived: number): number {
  return completed + archived
}
