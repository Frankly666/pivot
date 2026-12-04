/** Progress timeline: the ledger events of one task, oldest first, heartbeats dropped. */

import { useMemo, useState } from 'react'
import type { TaskEventDto } from '../../contracts/api'
import { actorLabel, eventLabel, formatClock, isHeartbeatEvent, sortEvents } from '../../lib/labels'
import { InlineMarkdown } from '../../lib/markdown'

export const TIMELINE_COLLAPSED = 8

export function visibleEvents(events: readonly TaskEventDto[]): TaskEventDto[] {
  return sortEvents(events).filter((event) => !isHeartbeatEvent(event.kind))
}

export function TaskTimeline({ events }: { readonly events: readonly TaskEventDto[] }) {
  const steps = useMemo(() => visibleEvents(events), [events])
  const [expanded, setExpanded] = useState(false)
  const hidden = Math.max(0, steps.length - TIMELINE_COLLAPSED)
  // Expanded shows the whole list; collapsed shows the most recent steps, still in time order.
  const shown = expanded ? steps : steps.slice(hidden)
  if (steps.length === 0) {
    return <p className="timeline__empty" data-task-timeline="empty">还没有执行步骤。</p>
  }
  return (
    <div className="timeline" data-task-timeline={expanded ? 'expanded' : 'collapsed'}>
      <ol className="timeline__list">
        {shown.map((event) => {
          const actor = actorLabel(event.actor)
          const time = formatClock(event.occurred_at)
          return (
            <li key={event.id} className="timeline__step" data-event-kind={event.kind}>
              <span className="timeline__kind">{eventLabel(event.kind)}</span>
              <span className="timeline__summary"><InlineMarkdown text={event.summary} /></span>
              {actor ? <span className="timeline__actor">{actor}</span> : null}
              {time ? <time className="timeline__time" dateTime={event.occurred_at}>{time}</time> : null}
            </li>
          )
        })}
      </ol>
      {hidden > 0 ? (
        <button type="button" className="pivot-btn timeline__toggle" aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
          {expanded ? '收起' : `展开全部 ${steps.length} 条`}
        </button>
      ) : null}
    </div>
  )
}
