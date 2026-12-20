import type { HTMLAttributes, ReactNode, Ref } from 'react'
import { AlertTriangle, Inbox, LoaderCircle, RefreshCw, WifiOff, type LucideIcon } from 'lucide-react'
import './plugin-page.css'

export type StatusTone = 'neutral' | 'ok' | 'wait' | 'danger' | 'accent'

/** Semantic status dot followed by concise text. */
export function StatusDot({
  tone = 'neutral',
  children,
  className,
  ...rest
}: HTMLAttributes<HTMLSpanElement> & { tone?: StatusTone; 'data-status'?: string }) {
  return (
    <span
      {...rest}
      className={`p2p-status p2p-status--${tone}${className ? ` ${className}` : ''}`}
      data-tone={tone}
    >
      <span className="p2p-status__dot" aria-hidden="true" />
      {children != null && <span className="p2p-status__text">{children}</span>}
    </span>
  )
}

type NoticeTone = 'neutral' | 'ok' | 'wait' | 'danger' | 'accent'

/** Inline page notice for stale data, offline warnings and save receipts. */
export function PageNotice({
  tone = 'neutral',
  icon: Icon,
  action,
  children,
  className,
  ref,
  ...rest
}: HTMLAttributes<HTMLDivElement> & {
  tone?: NoticeTone
  icon?: LucideIcon
  action?: ReactNode
  ref?: Ref<HTMLDivElement>
}) {
  const Glyph = Icon ?? (tone === 'danger' ? AlertTriangle : undefined)
  return (
    <div
      {...rest}
      ref={ref}
      className={`p2p-notice p2p-notice--${tone}${className ? ` ${className}` : ''}`}
    >
      {Glyph && <Glyph className="p2p-notice__icon" size={16} aria-hidden="true" />}
      <div className="p2p-notice__body">{children}</div>
      {action != null && <div className="p2p-notice__action">{action}</div>}
    </div>
  )
}

export type PluginStateVariant = 'loading' | 'empty' | 'error' | 'offline'

/** Shared loading / empty / error / offline block. Offline and error states never
 * render alongside an empty-data claim. */
export function PluginState({
  variant,
  title,
  description,
  icon,
  onRetry,
  retryLabel = '重试',
  action,
  compact,
  className,
  role,
}: {
  variant: PluginStateVariant
  title: ReactNode
  description?: ReactNode
  icon?: LucideIcon
  onRetry?: () => void
  retryLabel?: string
  action?: ReactNode
  compact?: boolean
  className?: string
  role?: 'status' | 'alert'
}) {
  const Icon = icon ?? (variant === 'empty' ? Inbox : variant === 'loading' ? LoaderCircle : variant === 'offline' ? WifiOff : AlertTriangle)
  const computedRole = role ?? (variant === 'error' || variant === 'offline' ? 'alert' : 'status')
  return (
    <div
      className={`p2p-state p2p-state--${variant}${compact ? ' p2p-state--compact' : ''}${className ? ` ${className}` : ''}`}
      role={computedRole}
      aria-live={variant === 'loading' ? 'polite' : undefined}
      aria-busy={variant === 'loading' ? true : undefined}
      data-state-variant={variant}
    >
      <span className="p2p-state__icon" aria-hidden="true">
        <Icon size={16} className={variant === 'loading' ? 'p2p-spin' : undefined} />
      </span>
      <p className="p2p-state__title">{title}</p>
      {description != null && description !== '' && <p className="p2p-state__desc">{description}</p>}
      {(action != null || onRetry) && (
        <div className="p2p-state__actions">
          {onRetry && (
            <button type="button" className="p2p-btn" onClick={onRetry}>
              <RefreshCw size={16} aria-hidden="true" />
              {retryLabel}
            </button>
          )}
          {action}
        </div>
      )}
    </div>
  )
}

/** Page frame shared by plugin, daily, feedback and schedule surfaces. */
export function PluginPage({
  title,
  description,
  icon: Icon,
  actions,
  toolbar,
  children,
  className,
  frameClassName,
  embedded,
  split,
  ...rest
}: HTMLAttributes<HTMLDivElement> & {
  title?: ReactNode
  description?: ReactNode
  icon?: LucideIcon
  actions?: ReactNode
  toolbar?: ReactNode
  frameClassName?: string
  embedded?: boolean
  split?: boolean
}) {
  const classes = [
    'p2p-page',
    embedded && 'p2p-page--embedded',
    split && 'p2p-page--split',
    className,
  ].filter(Boolean).join(' ')
  const hasHeader = !embedded && (title != null || description != null || actions != null)
  return (
    <div {...rest} className={classes} data-plugin-page="">
      {split ? children : (
        <div className={`p2p-page__frame${frameClassName ? ` ${frameClassName}` : ''}`}>
          {hasHeader && (
            <header className="p2p-page__header">
              <div className="p2p-page__heading">
                {Icon && <span className="p2p-page__icon" aria-hidden="true"><Icon size={16} /></span>}
                <div className="p2p-page__heading-text">
                  {title != null && <h1 className="p2p-page__title">{title}</h1>}
                  {description != null && <p className="p2p-page__description">{description}</p>}
                </div>
              </div>
              {actions != null && <div className="p2p-page__actions">{actions}</div>}
            </header>
          )}
          {toolbar != null && <div className="p2p-page__toolbar">{toolbar}</div>}
          <div className="p2p-page__body">{children}</div>
        </div>
      )}
    </div>
  )
}
