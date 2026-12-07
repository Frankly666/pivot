/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__missionProjection.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:232 (data-act="toggle-pause")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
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
  readonly archived: BucketSection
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
  // 全部 renders 待拍板 → 进行中 → 已完成 as vertically stacked sections; 已归档 only appears
  // in the bottom archive fold (or as a section when its own filter is selected).
  const visible = filter === 'all' ? allSections.filter((s) => s.bucket !== 'archived') : allSections.filter((s) => s.bucket === filter)
  return {
    sections: visible,
    archived: allSections[3],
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
