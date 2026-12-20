/* Shared settings chrome (layout primitives).
 * Provenance: /workspace/multica/packages/views/settings/components/settings-layout.tsx
 * (SettingsScopeBadge, SettingsTab, SettingsSection, SettingsCard, SettingsRow, SettingsSaveState).
 * Structure recipes live here; visual refinement is scoped in settings-shell.css
 * under .p2-settings using the product --p2-* roles only.
 */
import {
  createContext,
  useContext,
  type ReactNode,
  useId,
} from 'react'
import { AlertCircle, Check, Laptop, Loader2, UserRound } from 'lucide-react'

export type SettingsSaveStatus = 'idle' | 'saving' | 'saved' | 'error'

/** Multica scopes that fit Pivot panes (account / device). Workspace scopes deferred. */
export type SettingsScope = 'account' | 'device'

export type SettingsTone = 'neutral' | 'ok' | 'wait' | 'danger'

export const SETTINGS_ANCHOR_ATTR = 'data-settings-anchor'

/** When present (SettingsModal), SettingsTab skips the standalone page title — Multica portals meta into the page header instead. */
export const SettingsHeaderContext = createContext<boolean>(false)

const SCOPE_LABEL: Record<SettingsScope, string> = {
  account: '账号',
  device: '本机',
}

/** Semantic status dot + word used across settings rows. */
export function SettingsStatus({
  tone = 'neutral',
  children,
  className,
}: {
  readonly tone?: SettingsTone
  readonly children: ReactNode
  readonly className?: string
}) {
  return (
    <span
      className={['p2-status', className].filter(Boolean).join(' ')}
      data-tone={tone}
    >
      <i className="p2-status__dot" aria-hidden="true" />
      <span className="p2-status__text">{children}</span>
    </span>
  )
}

export function SettingsScopeBadge({ scope }: { readonly scope: SettingsScope }) {
  const Icon = scope === 'account' ? UserRound : Laptop
  return (
    <span data-slot="settings-scope" className="mc-settings-scope">
      <Icon aria-hidden="true" className="mc-settings-scope__icon" size={12} />
      <span className="mc-settings-scope__label">{SCOPE_LABEL[scope]}</span>
    </span>
  )
}

/** Standalone tab chrome. Inside SettingsModal header context, only description + children render (title/scope live in page header). */
export function SettingsTab({
  title,
  description,
  scope,
  actions,
  children,
}: {
  readonly title: ReactNode
  readonly description?: ReactNode
  readonly scope?: SettingsScope
  readonly actions?: ReactNode
  readonly children: ReactNode
}) {
  const inPageHeader = useContext(SettingsHeaderContext)
  if (inPageHeader) {
    return (
      <div className="mc-settings-tab" data-settings-tab="">
        {description ? <p className="mc-settings-tab__desc">{description}</p> : null}
        {actions ? <div className="mc-settings-tab__actions mc-settings-tab__actions--inline">{actions}</div> : null}
        {children}
      </div>
    )
  }
  return (
    <div className="mc-settings-tab" data-settings-tab="">
      <header className="mc-settings-tab__head">
        <div className="mc-settings-tab__titles">
          <div className="mc-settings-tab__title-row">
            <h2 className="mc-settings-tab__title">{title}</h2>
            {scope ? <SettingsScopeBadge scope={scope} /> : null}
          </div>
          {description ? <p className="mc-settings-tab__desc">{description}</p> : null}
        </div>
        {actions ? <div className="mc-settings-tab__actions">{actions}</div> : null}
      </header>
      {children}
    </div>
  )
}

export function SettingsSection({
  title,
  description,
  scope,
  action,
  anchor,
  children,
  className,
}: {
  readonly title?: ReactNode
  readonly description?: ReactNode
  readonly scope?: SettingsScope
  readonly action?: ReactNode
  readonly anchor?: string
  readonly children: ReactNode
  readonly className?: string
}) {
  const headingId = useId()
  return (
    <section
      className={['mc-settings-section', className].filter(Boolean).join(' ')}
      aria-labelledby={title ? headingId : undefined}
      {...(anchor ? { [SETTINGS_ANCHOR_ATTR]: anchor } : {})}
    >
      {title || description || action ? (
        <div className="mc-settings-section__head">
          <div className="mc-settings-section__titles">
            {title ? (
              <div className="mc-settings-section__title-row">
                <h3 id={headingId} className="mc-settings-section__title">{title}</h3>
                {scope ? <SettingsScopeBadge scope={scope} /> : null}
              </div>
            ) : null}
            {description ? <p className="mc-settings-section__desc">{description}</p> : null}
          </div>
          {action ? <div className="mc-settings-section__action">{action}</div> : null}
        </div>
      ) : null}
      {children}
    </section>
  )
}

export function SettingsCard({
  children,
  className,
}: {
  readonly children: ReactNode
  readonly className?: string
}) {
  return (
    <div data-slot="card" className={['mc-settings-card', className].filter(Boolean).join(' ')}>
      <div data-slot="card-content" className="mc-settings-card__content">
        {children}
      </div>
    </div>
  )
}

export function SettingsRow({
  label,
  description,
  children,
  className,
  align = 'center',
  anchor,
  tone,
}: {
  readonly label: ReactNode
  readonly description?: ReactNode
  readonly children: ReactNode
  readonly className?: string
  readonly align?: 'center' | 'start'
  readonly anchor?: string
  readonly tone?: SettingsTone
}) {
  return (
    <div
      {...(anchor ? { [SETTINGS_ANCHOR_ATTR]: anchor } : {})}
      {...(tone ? { 'data-tone': tone } : {})}
      className={[
        'mc-settings-row',
        align === 'start' ? 'mc-settings-row--start' : '',
        className,
      ].filter(Boolean).join(' ')}
    >
      <div className="mc-settings-row__label">
        <div className="mc-settings-row__label-text">{label}</div>
        {description ? <div className="mc-settings-row__desc">{description}</div> : null}
      </div>
      <div className="mc-settings-row__control">{children}</div>
    </div>
  )
}

export function SettingsSaveState({
  status,
  savingLabel = '保存中…',
  savedLabel = '所有更改已自动保存',
  errorLabel = '保存失败',
}: {
  readonly status: SettingsSaveStatus
  readonly savingLabel?: string
  readonly savedLabel?: string
  readonly errorLabel?: string
}) {
  if (status === 'saving') {
    return (
      <span role="status" className="mc-settings-save">
        <Loader2 className="mc-settings-save__icon mc-settings-save__icon--spin" size={12} aria-hidden="true" />
        {savingLabel}
      </span>
    )
  }
  if (status === 'error') {
    return (
      <span role="status" className="mc-settings-save mc-settings-save--error">
        <AlertCircle className="mc-settings-save__icon" size={12} aria-hidden="true" />
        {errorLabel}
      </span>
    )
  }
  return (
    <span role="status" className="mc-settings-save">
      <Check className="mc-settings-save__icon mc-settings-save__icon--ok" size={12} aria-hidden="true" />
      {savedLabel}
    </span>
  )
}
