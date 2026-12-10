/** Multica ObjectIdentity + ObjectIconMark (layout/object-page.tsx).
 * SA-84 #4: `flex items-center gap-3` › `shrink-0` media (size-12 rounded-xl border bg-muted/50,
 * icon size-5) › `min-w-0 flex-1` body › `flex min-w-0 items-center gap-2` title row (h1
 * `min-w-0 truncate text-title font-semibold` + trailing) › description `mt-0.5 line-clamp-2
 * text-body text-muted-foreground`. The mark is the real LobeHub component, decorative here —
 * the h1 beside it already names the worker. */
import type { ReactNode } from 'react'
import ExecutorAgentIcon from '../ExecutorAgentIcon'

interface Props {
  readonly executorClass: string
  readonly title: string
  readonly description?: ReactNode
  readonly trailing?: ReactNode
}

export default function WorkerDetailIdentity({
  executorClass, title, description, trailing,
}: Props) {
  return (
    <div className="worker-identity settings-exec-layout__detail-head" data-mc="object-identity">
      <div className="worker-identity__mark" data-mc="object-icon-mark">
        <ExecutorAgentIcon executorClass={executorClass} size={20} className="worker-mark-20" />
      </div>
      <div className="worker-identity__body">
        <div className="worker-identity__title-row">
          <h1 className="worker-identity__title">{title}</h1>
          {trailing}
        </div>
        {description ? <p className="worker-identity__meta">{description}</p> : null}
      </div>
    </div>
  )
}
