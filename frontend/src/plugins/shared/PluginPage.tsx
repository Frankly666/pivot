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
export type PluginStatePresentation = 'wireframe' | 'icon' | 'mini' | 'text'

/** Shared loading / empty / error / offline block. Offline and error states never
 * render alongside an empty-data claim. */
export function PluginState({
  variant,
  presentation = 'icon',
  title,
  description,
  icon,
  onRetry,
  retryLabel = '重试',
  action,
  secondaryAction,
  compact,
  className,
  role,
}: {
  variant: PluginStateVariant
  presentation?: PluginStatePresentation
  title: ReactNode
  description?: ReactNode
  icon?: LucideIcon
  onRetry?: () => void
  retryLabel?: string
  action?: ReactNode
  secondaryAction?: ReactNode
  compact?: boolean
  className?: string
  role?: 'status' | 'alert'
}) {
  const Icon = icon ?? (variant === 'empty' ? Inbox : variant === 'loading' ? LoaderCircle : variant === 'offline' ? WifiOff : AlertTriangle)
  const computedRole = role ?? (variant === 'error' || variant === 'offline' ? 'alert' : 'status')
  if (variant === 'loading') {
    const barWidths = compact ? ['68%', '84%', '52%'] : ['34%', '26%', '32%', '24%']
    return (
      <div
        className={`p2p-state p2p-state--loading${compact ? ' p2p-state--compact' : ''}${className ? ` ${className}` : ''}`}
        role={computedRole}
        aria-live="polite"
        aria-busy={true}
        data-state-variant="loading"
      >
        <div className="p2-skel__rows is-compact p2p-state__skel" aria-hidden="true">
          {barWidths.map((width, index) => (
            <div className="p2-skel__row" key={index}>
              {!compact && <span className="p2-skel__bar p2-skel__row-icon" />}
              <div className="p2-skel__row-body">
                <span className="p2-skel__bar" style={{ width, height: compact ? '10px' : '12px' }} />
                {!compact && <span className="p2-skel__bar is-muted" style={{ width: index % 2 === 0 ? '54%' : '42%', height: '8px' }} />}
              </div>
            </div>
          ))}
        </div>
        <div className="p2p-state__loading-label">
          <span className="p2-skel__spinner" aria-hidden="true" />
          <span className="p2p-state__title">{title}</span>
        </div>
        {description != null && description !== '' && <p className="p2p-state__desc">{description}</p>}
      </div>
    )
  }
  if (presentation === 'text') {
    return (
      <p
        className={`p2p-state-text${className ? ` ${className}` : ''}`}
        role={computedRole}
        data-state-variant={variant}
        data-state-presentation="text"
      >
        {title}
      </p>
    )
  }
  const effectiveActions = action != null || secondaryAction != null || onRetry
  return (
    <div
      className={`p2p-state p2p-state--${variant} p2p-state--${presentation}${compact ? ' p2p-state--compact' : ''}${className ? ` ${className}` : ''}`}
      role={computedRole}
      data-state-variant={variant}
      data-state-presentation={presentation}
    >
      {presentation === 'wireframe' ? (
        <div className="p2p-state__wireframe" aria-hidden="true">
          <div className="p2p-state__wire-row"><span className="p2p-state__wire-dot" /><span className="p2p-state__wire-bar is-wide" /></div>
          <div className="p2p-state__wire-row"><span className="p2p-state__wire-dot" /><span className="p2p-state__wire-bar" /></div>
          <div className="p2p-state__wire-row"><span className="p2p-state__wire-dot" /><span className="p2p-state__wire-bar is-short" /></div>
        </div>
      ) : (
        <span className="p2p-state__icon" aria-hidden="true">
          <Icon size={presentation === 'mini' ? 14 : 16} />
        </span>
      )}
      {presentation === 'mini' ? (
        <>
          <span className="p2p-state__title">{title}</span>
          {effectiveActions && (
            <span className="p2p-state__actions">
              {onRetry && <button type="button" className="p2p-btn p2p-btn--ghost" onClick={onRetry}>{retryLabel}</button>}
              {action}
            </span>
          )}
        </>
      ) : (
        <>
          <p className="p2p-state__title">{title}</p>
          {description != null && description !== '' && <p className="p2p-state__desc">{description}</p>}
          {effectiveActions && (
            <div className="p2p-state__actions">
              {onRetry && (
                <button type="button" className="p2p-btn p2p-btn--primary" onClick={onRetry}>
                  <RefreshCw size={16} aria-hidden="true" />
                  {retryLabel}
                </button>
              )}
              {action}
              {secondaryAction}
            </div>
          )}
        </>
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
