import type { GateDto, WorkItemDto } from '../../contracts/api'
import { cardActions } from './cardActions'
import type { ColumnSection, MissionBoardColumnId, MissionFilter, MissionProjection } from './missionProjection'
import { gateForSessionCard, isSessionGateCard } from './sessionGates'

/** Columns are a presentation of kernel buckets, not new task states. Approval
 * and other human input share a track, as do completed and archived tasks. */
export const TRACK_ORDER: readonly MissionBoardColumnId[] = ['todo', 'running', 'attention', 'completed']

export function boardGate(item: WorkItemDto, gates: readonly GateDto[]) {
  if (item.state === 'done' || item.state === 'cancelled' || item.state === 'failed') return
  if (isSessionGateCard(item.id)) return gateForSessionCard(item, gates)
  const own = gates.filter(g => g.task_id === item.id && g.session_id === item.session_id && g.state === 'open')
  return own.find(g => isApproval(item, g)) ?? own[0]
}

/** A task and a gate can arrive on different SSE frames. An explicitly empty
 * action array is authoritative; only old snapshots omit the array altogether. */
export function isApproval(item: WorkItemDto, gate?: GateDto) {
  if (gate?.kind !== 'approval' || gate.state !== 'open' || gate.task_id !== item.id || gate.session_id !== item.session_id) return false
  return cardActions(item, [gate]).some(action => action.kind === 'command' &&
    (action.id === `gate:${gate.id}:approve` || (item.actions === undefined && action.id === 'gate:approve')))
}

// Count all tasks awaiting the user's attention; only items with a live
// approval action are actually presented as waiting for approval.
export function boardTrackCount(section: ColumnSection): number {
  return section.count + (section.other?.length ?? 0)
}

export function boardTracks(projection: MissionProjection, gates: readonly GateDto[], todoCount: number, filter?: MissionFilter | null): ColumnSection[] {
  const { sections, archived } = projection
  const tracks: ColumnSection[] = []
  if (!filter || filter === 'all') {
    tracks.push({ id: 'todo', bucket: 'todo', title: 'To Do', count: todoCount, items: [], archived })
  }
  for (const id of ['running', 'attention', 'completed', 'archived'] as const) {
    if (filter && filter !== 'all' && filter !== id) continue
    const section = sections.find(row => row.id === id)
    if (!section) continue
    if (id === 'attention') {
      const approvals: WorkItemDto[] = []
      const other: WorkItemDto[] = []
      for (const item of section.items) {
        const target = isApproval(item, boardGate(item, gates)) ? approvals : other
        target.push(item)
      }
      tracks.push({ ...section, title: '待你处理', items: approvals, count: approvals.length, other })
    } else if (id === 'completed' && (!filter || filter === 'all')) {
      tracks.push({ ...section, includeArchive: true })
    } else if (id !== 'archived' || filter === 'archived') {
      tracks.push(section)
    }
  }
  return tracks
}

export function laneMap(sections: readonly ColumnSection[], collapsed: boolean) {
  const lanes = new Map<string, string>()
  for (const section of sections) {
    for (const item of section.items) lanes.set(item.id, section.id)
    for (const item of section.other ?? []) lanes.set(item.id, 'other')
    if (section.includeArchive && !collapsed) for (const item of section.archived.items) lanes.set(item.id, 'archived')
  }
  return lanes
}
