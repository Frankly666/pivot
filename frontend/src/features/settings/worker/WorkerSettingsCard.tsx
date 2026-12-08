/** Multica SettingsCard / SettingsRow chrome (settings/components/settings-layout.tsx). */
import type { ReactNode } from 'react'

export function WorkerSettingsCard({ children, className }: {
  readonly children: ReactNode
  readonly className?: string
}) {
  return (
    <div className={`worker-card worker-settings-card${className ? ` ${className}` : ''}`}>
      <div className="worker-card__body">{children}</div>
    </div>
  )
}

export function WorkerSettingsRow({
  label, description, children, className,
}: {
  readonly label: ReactNode
  readonly description?: ReactNode
  readonly children: ReactNode
  readonly className?: string
}) {
  return (
    <div className={`worker-row worker-settings-row${className ? ` ${className}` : ''}`}>
      <div className="worker-row__label">
        <div className="worker-row__label-title">{label}</div>
        {description ? <div className="worker-row__label-desc">{description}</div> : null}
      </div>
      <div className="worker-row__control">{children}</div>
    </div>
  )
}
