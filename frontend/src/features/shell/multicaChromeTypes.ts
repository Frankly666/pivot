import { Archive, CircleCheck, CircleDot, Inbox, LayoutGrid } from 'lucide-react'
import type { MissionFilter } from '../../lib/missionCounts'

export type WorkViewKey = 'my_issues' | 'my_agents' | 'all_issues' | 'completed' | 'archived'
export const WORK_VIEW_KEYS: readonly WorkViewKey[] = ['all_issues', 'my_issues', 'my_agents', 'completed', 'archived']
export const WORK_VIEW_META: Readonly<Record<WorkViewKey, { label: string; Icon: typeof LayoutGrid; filter: MissionFilter | null }>> = {
  completed: { label: '已完成', Icon: CircleCheck, filter: 'completed' },
  archived: { label: '已归档', Icon: Archive, filter: 'archived' },
  my_issues: { label: '待你处理', Icon: Inbox, filter: 'attention' },
  my_agents: { label: '进行中', Icon: CircleDot, filter: 'running' },
  all_issues: { label: '全部任务', Icon: LayoutGrid, filter: 'all' },
}
