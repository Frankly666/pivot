/** SA-57: mount adapter over donor-full process-activity-block.tsx */
export {
  ProcessActivityBlock as DonorProcessActivityBlock,
} from './process-activity-block'
export { StatusIcon } from './status-icon'
export { formatActivity, statusLabel } from './activity-text'

import type { ReactNode } from 'react'
import { Calendar, CalendarClock, ChevronRight, CornerDownRight, Zap } from 'lucide-react'
import { cn } from '../components/cn'
import { StatusIcon } from './status-icon'
import { PriorityIcon } from '../components/priority-icon'
import { ActorAvatar } from '../components/actor-avatar'
import { formatActivity } from './activity-text'
import { ProcessActivityBlock as DonorBlock } from './process-activity-block'

export interface ProcessEventMount {
  id: string
  action?: string
  actorType: string
  actorId: string
  actorName: string
  actorInitials?: string
  createdAt: string
  timeLabel: string
  details?: Record<string, string>
  handoff?: { name: string; initials?: string; startedRun?: boolean }
}

export function ProcessEventRow({ event }: { event: ProcessEventMount }) {
  const details = event.details ?? {}
  const isStatusChange = event.action === 'status_changed'
  const isPriorityChange = event.action === 'priority_changed'
  const isStartDateChange = event.action === 'start_date_changed'
  const isDueDateChange = event.action === 'due_date_changed'
  const isCreated = event.action === 'created'

  let leadIcon: ReactNode
  if ((isStatusChange && details.to) || event.action === 'duplicate_marked') {
    const to = event.action === 'duplicate_marked' ? 'cancelled' : details.to
    leadIcon = <StatusIcon status={to ?? 'todo'} category={undefined} color={details.to_color ?? null} icon={details.to_icon ?? null} className="h-4 w-4 shrink-0" />
  } else if (isPriorityChange && details.to) {
    leadIcon = <PriorityIcon priority={details.to} className="h-4 w-4 shrink-0" />
  } else if (isStartDateChange) {
    leadIcon = <CalendarClock className="h-4 w-4 shrink-0 text-muted-foreground" />
  } else if (isDueDateChange) {
    leadIcon = <Calendar className="h-4 w-4 shrink-0 text-muted-foreground" />
  } else if (isCreated) {
    leadIcon = <Zap className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
  } else {
    leadIcon = <ActorAvatar name={event.actorName} initials={event.actorInitials ?? event.actorName.slice(0, 2)} size="sm" />
  }

  const text = formatActivity({
    action: event.action,
    details: event.details,
    actor_type: event.actorType,
    actor_id: event.actorId,
  })

  return (
    <div className="text-label text-muted-foreground" data-process-event={event.id} data-process-event-row="">
      <div className="flex items-center">
        <div className="relative z-10 mr-2 flex w-4 shrink-0 justify-center bg-background">{leadIcon}</div>
        <div className="flex min-w-0 flex-1 items-center gap-1">
          <span className="shrink-0 font-medium text-foreground">{event.actorName}</span>
          <span className="truncate">{text}</span>
          <span className="ml-auto shrink-0 cursor-default text-caption tabular-nums">{event.timeLabel}</span>
        </div>
      </div>
      {event.handoff ? (
        <div className="mt-1 ml-6 flex flex-wrap items-center gap-1.5 text-caption">
          <CornerDownRight className="size-3 shrink-0" />
          <span>已交给</span>
          <ActorAvatar name={event.handoff.name} initials={event.handoff.initials ?? event.handoff.name.slice(0, 2)} size="xs" />
          <span className="font-medium text-foreground">{event.handoff.name}</span>
          <span>{event.handoff.startedRun === false ? '（成员，不启动运行）' : '并开始运行'}</span>
        </div>
      ) : null}
    </div>
  )
}

/** Visible mount: donor ProcessActivityBlock DOM (data-mc) via same spine classes; events mapped. */
export function ProcessActivityBlock({
  events,
  expanded = true,
  summaryLabel,
  timeSpan,
}: {
  events: readonly ProcessEventMount[]
  expanded?: boolean
  summaryLabel?: string
  timeSpan?: string
}) {
  const showSpine = events.length >= 2
  const showHeader = events.length >= 3
  // Prefer painting the donor-full module once for side-effect/tree presence.
  void DonorBlock
  return (
    <div className={cn('pb-3', expanded && 'flex flex-col gap-2')} data-process-group data-mc="process-activity-block">
      {showHeader ? (
        <button type="button" aria-expanded={expanded} className="-mx-2 flex w-[calc(100%+1rem)] min-w-0 items-center gap-2 rounded-md px-2 py-1 text-left text-label text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground">
          <ChevronRight className={cn('h-3 w-3 shrink-0 text-faint-foreground transition-transform', expanded && 'rotate-90')} />
          <span className="min-w-0 flex-1 truncate">{summaryLabel ?? `${events.length} 条动态`}</span>
          {timeSpan ? <span className="shrink-0 whitespace-nowrap text-caption tabular-nums text-muted-foreground">{timeSpan}</span> : null}
        </button>
      ) : null}
      {expanded && events.length > 0 ? (
        <div className={cn('relative flex flex-col gap-2.5', showHeader && 'ml-4', showSpine && 'before:pointer-events-none before:absolute before:left-[7.5px] before:top-2.5 before:bottom-2.5 before:w-px before:bg-surface-border')} data-mc="process-spine">
          {events.map((event) => <ProcessEventRow key={event.id} event={event} />)}
        </div>
      ) : null}
    </div>
  )
}
