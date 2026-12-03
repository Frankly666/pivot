import type { WorkItemDto } from '../../contracts/api'

export type MissionBucket = 'attention' | 'running' | 'completed'
export type MissionFilter = 'all' | MissionBucket

export interface BucketSection {
  readonly bucket: MissionBucket
  readonly title: string
  readonly items: readonly WorkItemDto[]
}

export function classifyBucket(item: WorkItemDto): MissionBucket {
  if (item.state === 'waiting' || item.state === 'failed') return 'attention'
  if (item.state === 'queued' || item.state === 'working') return 'running'
  return 'completed'
}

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
    { bucket: 'attention', title: '需要你拍板', items: buckets.attention },
    { bucket: 'running', title: '后台运行中', items: buckets.running },
    { bucket: 'completed', title: '最近已完成', items: buckets.completed },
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
