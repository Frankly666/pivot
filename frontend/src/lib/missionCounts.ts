/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__missionCounts.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:523 (data-act="reconnect")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Mission bucketing shared by the wall projection and the topbar counters (search-independent).
 *
 * `failed` and `cancelled` are terminal outcomes, not "done" work: they get their own bucket so the
 * completed column only holds tasks that actually finished, and each card carries its state label.
 */

import type { WorkItemDto } from '../contracts/api'

export type MissionBucket = 'attention' | 'running' | 'completed' | 'archived'
export type MissionFilter = 'all' | MissionBucket

export interface BucketSection {
  readonly bucket: MissionBucket
  readonly title: string
  readonly items: readonly WorkItemDto[]
}

export const MISSION_FILTERS: readonly { readonly id: MissionFilter; readonly label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'attention', label: '待拍板' },
  { id: 'running', label: '进行中' },
  { id: 'completed', label: '已完成' },
  { id: 'archived', label: '已归档' },
]

export function classifyBucket(item: WorkItemDto): MissionBucket {
  if (item.state === 'waiting') return 'attention'
  if (item.state === 'queued' || item.state === 'working') return 'running'
  if (item.state === 'failed' || item.state === 'cancelled') return 'archived'
  return 'completed'
}

/**
 * A non-terminal task carrying a blocker is 受阻: a card STATUS drawn inside the 进行中
 * section, never a fifth filter bucket. Terminal failed/cancelled rows keep their archive icon.
 */
export function isBlocked(item: WorkItemDto): boolean {
  return !!item.blocker && (item.state === 'queued' || item.state === 'working')
}

export function countMissionBuckets(items: readonly WorkItemDto[]): Record<MissionFilter, number> {
  const counts: Record<MissionFilter, number> = { all: items.length, attention: 0, running: 0, completed: 0, archived: 0 }
  for (const item of items) counts[classifyBucket(item)] += 1
  return counts
}
