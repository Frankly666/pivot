import type { WorkItemDto } from '../../contracts/api'
import { classifyBucket, countMissionBuckets, type BucketSection, type MissionBucket, type MissionFilter } from '../../lib/missionCounts'

export type { BucketSection, MissionBucket, MissionFilter }
export { classifyBucket }

export function buildMissionProjection(
  items: readonly WorkItemDto[],
  filter: MissionFilter,
  query: string,
): {
  readonly sections: readonly BucketSection[]
  readonly counts: Readonly<Record<MissionFilter, number>>
} {
  const q = query.trim().toLowerCase()
  const matched = q
    ? items.filter((it) => `${it.id} ${it.goal} ${it.plugin} ${it.latest_result ?? ''}`.toLowerCase().includes(q))
    : items

  const buckets: Record<MissionBucket, WorkItemDto[]> = { attention: [], running: [], completed: [], archived: [] }
  for (const item of matched) {
    buckets[classifyBucket(item)].push(item)
  }

  const allSections: BucketSection[] = [
    { bucket: 'attention', title: '待拍板', items: buckets.attention },
    { bucket: 'running', title: '进行中', items: buckets.running },
    { bucket: 'completed', title: '已完成', items: buckets.completed },
    { bucket: 'archived', title: '已归档', items: buckets.archived },
  ]
  // The homepage is exactly two columns: 待拍板 and 进行中. Finished outcomes live in the
  // collapse below the wall; they only become a column when their filter is selected.
  const visible = filter === 'all' ? allSections.filter((s) => s.bucket === 'attention' || s.bucket === 'running') : allSections.filter((s) => s.bucket === filter)
  return {
    sections: visible,
    counts: {
      all: items.length,
      attention: buckets.attention.length,
      running: buckets.running.length,
      completed: buckets.completed.length,
      archived: buckets.archived.length,
    },
  }
}

/** Counters for the topbar: derived from all items, not from the search-filtered projection. */
export function missionCounts(items: readonly WorkItemDto[]): Readonly<Record<MissionFilter, number>> {
  return countMissionBuckets(items)
}
