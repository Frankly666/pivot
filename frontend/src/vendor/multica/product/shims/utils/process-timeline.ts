// @ts-nocheck — SA-58 demo/fixture port of packages/views/issues/utils/process-timeline.ts.
// The real ProcessActivityBlock / ActivityStreamBlock donor JSX reads these
// shapes; returning empty summaries here used to make the donor tree paint a
// blank block. FeedEntryRow hands it real `{ kind: "activity", entry }` events
// built from the Pivot feed, so the donor row/spine code does the painting.

/** Minimum consecutive process events before a non-trailing block folds. */
export const PROCESS_GROUP_FOLD_MIN = 3
export const QUIET_ONLY_FOLD_MIN = 2
export const TRAILING_PROCESS_VISIBLE_LIMIT = 4
export const ACTIVITY_FILTER_VISIBLE_LIMIT = 20

export type ProcessEvent = { kind: 'activity'; entry: any } | { kind: 'quiet-run'; run: any }
export type ProcessGroupActor = { type: string; id: string; name?: string; avatarUrl?: string | null }
export type ActivityStreamRow = any
export const MAX_SUMMARY_AVATARS = 3

export function processEventId(event: ProcessEvent): string {
  return event.kind === 'activity' ? event.entry.id : `run-fold:${event.run.task.id}`
}
export function processEventTimestamp(event: ProcessEvent): string {
  return event.kind === 'activity' ? event.entry.created_at : (event.run.task.completed_at ?? event.run.task.created_at)
}

export function groupProcessEvents(events: readonly any[]) { return events }
export function groupTimelineWithProcess(chronological: readonly any[], _byId?: ReadonlyMap<string, any>) {
  const groups: { type: string; id?: string; events?: ProcessEvent[]; entries?: any[] }[] = []
  for (const item of chronological) {
    const event: ProcessEvent = item && item.kind ? item : { kind: 'activity', entry: item }
    const last = groups[groups.length - 1]
    if (last?.type === 'activities') last.events!.push(event)
    else groups.push({ type: 'activities', id: processEventId(event), events: [event] })
  }
  return groups
}
export function trailingProcessGroupId(groups: readonly any[]) {
  return groups[groups.length - 1]?.type === 'activities' ? groups[groups.length - 1].id ?? null : null
}

/** Donor-equivalent group display state (folds / spine / show-older). */
export function resolveProcessGroupDisplay({ events, isTrailing, manuallyExpanded, manuallyCollapsed, showOlder }: any) {
  const allQuietRuns = events.length > 0 && events.every((event: ProcessEvent) => event.kind === 'quiet-run')
  if (allQuietRuns && events.length >= QUIET_ONLY_FOLD_MIN) {
    const expanded = manuallyExpanded && !manuallyCollapsed
    return { collapsible: true, expanded, showHeader: true, hiddenOlderCount: 0, visibleEvents: expanded ? events : [] }
  }
  if (events.length < PROCESS_GROUP_FOLD_MIN) {
    return { collapsible: false, expanded: true, showHeader: false, hiddenOlderCount: 0, visibleEvents: events }
  }
  if (isTrailing) {
    if (events.length <= TRAILING_PROCESS_VISIBLE_LIMIT) {
      return { collapsible: false, expanded: true, showHeader: false, hiddenOlderCount: 0, visibleEvents: events }
    }
    const expanded = manuallyExpanded ? true : !manuallyCollapsed
    if (!expanded) return { collapsible: true, expanded: false, showHeader: true, hiddenOlderCount: 0, visibleEvents: [] }
    const hiddenOlderCount = showOlder ? 0 : events.length - TRAILING_PROCESS_VISIBLE_LIMIT
    return {
      collapsible: true, expanded: true, showHeader: hiddenOlderCount === 0, hiddenOlderCount,
      visibleEvents: hiddenOlderCount > 0 ? events.slice(-TRAILING_PROCESS_VISIBLE_LIMIT) : events,
    }
  }
  const expanded = manuallyExpanded && !manuallyCollapsed
  return { collapsible: true, expanded, showHeader: true, hiddenOlderCount: 0, visibleEvents: expanded ? events : [] }
}

/** Donor summarizeProcessGroup: actors, quiet runs, highlight, time span, count. */
export function summarizeProcessGroup(events: readonly ProcessEvent[]) {
  const seen = new Set<string>()
  const actors: ProcessGroupActor[] = []
  const quietRuns: any[] = []
  let highlight: { kind: string; [k: string]: any } | null = null
  const pushActor = (actor: ProcessGroupActor) => {
    if (!actor.id || actor.type === 'system') return
    const key = `${actor.type}:${actor.id}`
    if (seen.has(key)) return
    seen.add(key)
    actors.push(actor)
  }
  for (const event of events) {
    if (event.kind === 'quiet-run') {
      quietRuns.push(event.run)
      pushActor({ type: 'agent', id: event.run.task.agent_id })
      continue
    }
    const { entry } = event
    pushActor({ type: entry.actor_type, id: entry.actor_id, name: entry.actor_name, avatarUrl: entry.actor_avatar_url })
    const details = (entry.details ?? {}) as Record<string, string>
    if (entry.action === 'status_changed' && details.to && !highlight) highlight = { kind: 'status', status: details.to }
    if (details.handoff_to_id && !highlight) {
      highlight = { kind: 'handoff', actorType: details.handoff_to_type ?? 'agent', actorId: details.handoff_to_id }
    }
    if (entry.action === 'assigned' && !highlight) {
      highlight = { kind: 'assignee', actorType: details.assignee_type ?? 'agent', actorId: details.assignee_id ?? details.to }
    }
  }
  const times = events.map(processEventTimestamp).filter(Boolean)
  return {
    actors, quietRuns, allQuietRuns: events.length > 0 && quietRuns.length === events.length, highlight,
    firstAt: times[0] ?? '', lastAt: times[times.length - 1] ?? '', count: events.length,
  }
}
export function sliceActivityStream(events: readonly any[], showOlder = false) {
  const limit = showOlder ? Infinity : ACTIVITY_FILTER_VISIBLE_LIMIT
  return { hiddenOlderCount: Math.max(0, events.length - limit), visibleRows: events.slice(-limit) }
}
