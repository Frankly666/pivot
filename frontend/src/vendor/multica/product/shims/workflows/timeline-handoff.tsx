// @ts-nocheck
import { CornerDownRight } from 'lucide-react'
/** SA-58: donor ProcessEventRow renders a nested handoff row for
 *  status_changed with details.handoff_to_id. */
export function TimelineHandoff({ details }: any) {
  const name = details?.handoff_to_name ?? details?.handoff_to_id
  if (!name) return null
  return <div className="mt-1 flex flex-wrap items-center gap-1.5 text-caption" data-mc="timeline-handoff">
    <CornerDownRight className="size-3 shrink-0" />
    <span>已交给</span>
    <span className="font-medium text-foreground">{name}</span>
    <span>并开始运行</span>
  </div>
}
