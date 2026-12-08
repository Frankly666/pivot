/** Multica ObjectIdentity (layout/object-page.tsx): mark 48 + icon size-5; h1 title. */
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
    <div className="worker-identity settings-exec-layout__detail-head">
      <div className="worker-identity__mark">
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
