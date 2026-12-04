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

  const buckets: Record<MissionBucket, WorkItemDto[]> = { attention: [], running: [], completed: [] }
  for (const item of matched) {
    buckets[classifyBucket(item)].push(item)
  }

  const allSections: BucketSection[] = [
    { bucket: 'attention', title: '待拍板', items: buckets.attention },
    { bucket: 'running', title: '进行中', items: buckets.running },
    { bucket: 'completed', title: '已完成', items: buckets.completed },
  ]
  const visible = filter === 'all' ? allSections : allSections.filter((s) => s.bucket === filter)
  return {
    sections: visible,
    counts: {
      all: items.length,
      attention: buckets.attention.length,
      running: buckets.running.length,
      completed: buckets.completed.length,
    },
  }
}

/** Counters for the topbar: derived from all items, not from the search-filtered projection. */
export function missionCounts(items: readonly WorkItemDto[]): Readonly<Record<MissionFilter, number>> {
  return countMissionBuckets(items)
}
