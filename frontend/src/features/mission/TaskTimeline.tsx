/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__TaskTimeline.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:164 (data-act="pick-copy")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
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
