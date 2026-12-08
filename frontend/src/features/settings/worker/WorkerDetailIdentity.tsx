/** Multica ObjectIdentity chrome (layout/object-page.tsx) for worker detail head. */
import type { ReactNode } from 'react'
import ExecutorAgentIcon from '../ExecutorAgentIcon'

interface Props {
  readonly executorClass: string
  readonly title: string
  readonly description: ReactNode
  readonly trailing?: ReactNode
  readonly enableControl?: ReactNode
}

export default function WorkerDetailIdentity({
  executorClass, title, description, trailing, enableControl,
}: Props) {
  return (
    <header className="worker-identity settings-exec-layout__detail-head">
      <div className="worker-identity__mark" aria-hidden={false}>
        <ExecutorAgentIcon executorClass={executorClass} size={40} className="worker-icon" />
      </div>
      <div className="worker-identity__body settings-row__label">
        <div className="worker-identity__title-row">
          <b className="worker-identity__title">{title}</b>
          {trailing}
        </div>
        <span className="worker-identity__meta">{description}</span>
      </div>
      {enableControl}
    </header>
  )
}
