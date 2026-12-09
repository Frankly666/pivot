/** Multica SettingsCard / SettingsRow + VisibilityBadge ports. */
import type { ReactNode } from 'react'
import { Globe, Lock } from 'lucide-react'

export function WorkerSettingsCard({ children, className }: {
  readonly children: ReactNode
  readonly className?: string
}) {
  return (
    <div className={`worker-settings-card${className ? ` ${className}` : ''}`}>
      <div className="worker-settings-card__body">{children}</div>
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
    <div className={`worker-settings-row${className ? ` ${className}` : ''}`}>
      <div className="worker-settings-row__label">
        <div className="worker-settings-row__title">{label}</div>
        {description ? <div className="worker-settings-row__desc">{description}</div> : null}
      </div>
      <div className="worker-settings-row__control">{children}</div>
    </div>
  )
}

/** Multica VisibilityBadge — text + icon, not a filled pill. */
export function WorkerVisibilityBadge({
  label, locked = false,
}: {
  readonly label: string
  readonly locked?: boolean
}) {
  const Icon = locked ? Lock : Globe
  return (
    <span className="worker-visibility">
      <Icon aria-hidden="true" />
      <span>{label}</span>
    </span>
  )
}
