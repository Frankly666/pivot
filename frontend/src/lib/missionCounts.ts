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

export function countMissionBuckets(items: readonly WorkItemDto[]): Record<MissionFilter, number> {
  const counts: Record<MissionFilter, number> = { all: items.length, attention: 0, running: 0, completed: 0, archived: 0 }
  for (const item of items) counts[classifyBucket(item)] += 1
  return counts
}
