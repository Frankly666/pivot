/* ui-orca-settings-1610 · settings chrome helpers, transcribing Orca's settings-layout recipes.
 * Provenance (read with `git -C /workspace/orca/repo show HEAD:<path>`):
 *   section-layout/SettingsSection.tsx:68-133       (section header / body)
 *   section-layout/SettingsGroup.tsx:8-10,42-79,94-115 (card, inset, body, group header)
 *   section-layout/SettingsSectionStack.tsx:4-9     (section stack)
 *   form-controls/SettingsFormControls.tsx:30-76,89-115 (SettingsRow / SettingsSwitchRow)
 *   form-controls/SettingsNavigationRow.tsx:18-48   (chevron navigation row)
 *   ui/switch.tsx:24-66                           (Switch root + thumb data slots)
 *   ui/button.tsx / ui/label.tsx                  (control recipes)
 * Visual recipes live in styles/orca-settings-modal.css, scoped to [data-orca-settings].
 * Pivot has no Tailwind / radix-ui, so the same data-* markers are emitted with plain elements.
 * The helper names still come from the older Multica settings-layout.tsx port; the recipes
 * they draw are now Orca's own (this tip replaces the Multica css island).
 */
import {
  createContext,
  useContext,
  type ReactNode,
  useId,
} from 'react'
import { AlertCircle, Check, ChevronRight, Laptop, Loader2, UserRound } from 'lucide-react'
import { McSwitch } from '../../ui/multica-primitives'

export type SettingsSaveStatus = 'idle' | 'saving' | 'saved' | 'error'

/** Multica scopes that fit Pivot panes (account / device). Workspace scopes deferred. */
export type SettingsScope = 'account' | 'device'

export const SETTINGS_ANCHOR_ATTR = 'data-settings-anchor'

/** When present (SettingsModal), SettingsTab skips the standalone page title — Orca's
 * SettingsHeader draws the breadcrumb instead (navigation/SettingsHeader.tsx:38-99). */
export const SettingsHeaderContext = createContext<boolean>(false)

const SCOPE_LABEL: Record<SettingsScope, string> = {
  account: '账号',
  device: '本机',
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

/** SettingsSection.tsx: the pane's own title block. Inside SettingsModal's header context
 * the title is drawn by the breadcrumb header, so only description/actions/children render. */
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
      <div className="mc-settings-tab orca-settings-stack">
        {description ? <p className="mc-settings-tab__desc">{description}</p> : null}
        {actions ? <div className="mc-settings-tab__actions mc-settings-tab__actions--inline">{actions}</div> : null}
        {children}
      </div>
    )
  }
  return (
    <div className="mc-settings-tab orca-settings-stack" data-settings-section="pane">
      <header className="mc-settings-tab__head">
        <div className="mc-settings-tab__titles">
          <div className="mc-settings-tab__title-row">
            <h2 className="mc-settings-tab__title" data-settings-section-heading="">{title}</h2>
            {scope ? <SettingsScopeBadge scope={scope} /> : null}
          </div>
          {description ? <p className="mc-settings-tab__desc">{description}</p> : null}
        </div>
        {actions ? <div className="mc-settings-tab__actions">{actions}</div> : null}
      </header>
      <div className="mc-settings-section__body">{children}</div>
    </div>
  )
}

/** SettingsGroup.tsx + SettingsGroupHeader: group title outside the card, card draws its own
 * px-5 inset and its rows draw the hairline rules (data-settings-group-card / -body markers). */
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
      id={anchor}
      data-settings-group=""
      className={['mc-settings-section', className].filter(Boolean).join(' ')}
      aria-labelledby={title ? headingId : undefined}
      {...(anchor ? { [SETTINGS_ANCHOR_ATTR]: anchor } : {})}
    >
      {title || description || action ? (
        <div className="mc-settings-section__head">
          <div className="mc-settings-section__titles">
            {title ? (
              <div className="mc-settings-section__title-row">
                <h3 id={headingId} data-settings-group-heading="" className="mc-settings-section__title">{title}</h3>
                {scope ? <SettingsScopeBadge scope={scope} /> : null}
              </div>
            ) : null}
            {description ? <p data-settings-group-description="" className="mc-settings-section__desc">{description}</p> : null}
          </div>
          {action ? <div className="mc-settings-section__action">{action}</div> : null}
        </div>
      ) : null}
      {children}
    </section>
  )
}

/** SettingsGroup.tsx:42-64 — the card with a body that owns the row dividers. */
export function SettingsCard({
  children,
  className,
}: {
  readonly children: ReactNode
  readonly className?: string
}) {
  return (
    <div data-settings-group-card="" data-slot="card" className={['mc-settings-card', className].filter(Boolean).join(' ')}>
      <div data-settings-group-body="" data-slot="card-content" className="mc-settings-card__content">
        {children}
      </div>
    </div>
  )
}

/** SettingsFormControls.tsx:30-76 — label block + control, with Orca's row marker. */
export function SettingsRow({
  label,
  description,
  children,
  className,
  align = 'center',
  anchor,
}: {
  readonly label: ReactNode
  readonly description?: ReactNode
  readonly children: ReactNode
  readonly className?: string
  readonly align?: 'center' | 'start'
  readonly anchor?: string
}) {
  return (
    <div
      id={anchor}
      data-settings-row=""
      {...(anchor ? { [SETTINGS_ANCHOR_ATTR]: anchor } : {})}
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

/** SettingsSwitchRow (SettingsFormControls.tsx:89-115) on Orca's ui/switch.tsx recipe.
 * McSwitch already emits data-slot="switch" / data-state markers (multica-primitives.tsx:178). */
export function SettingsSwitchRow({
  label,
  description,
  checked,
  onChange,
  ariaLabel,
  disabled,
  anchor,
}: {
  readonly label: ReactNode
  readonly description?: ReactNode
  readonly checked: boolean
  readonly onChange: (checked: boolean) => void
  readonly ariaLabel?: string
  readonly disabled?: boolean
  readonly anchor?: string
}) {
  return (
    <SettingsRow label={label} description={description} anchor={anchor}>
      <McSwitch
        checked={checked}
        disabled={disabled}
        aria-label={ariaLabel ?? (typeof label === 'string' ? label : undefined)}
        onClick={() => onChange(!checked)}
      />
    </SettingsRow>
  )
}

/** SettingsNavigationRow.tsx:18-48 — a chevron row whose ::after hover fill bleeds the
 * card's px-5 inset; used for the screenshot's Workspaces / Editor sub-page rows. */
export function SettingsNavigationRow({
  title,
  description,
  value,
  onClick,
}: {
  readonly title: string
  readonly description?: string
  readonly value?: string
  readonly onClick: () => void
}) {
  return (
    <button
      type="button"
      data-settings-row=""
      data-settings-row-hover=""
      className="orca-settings-nav-row"
      onClick={onClick}
    >
      <span className="mc-settings-row__label">
        <span className="orca-settings-nav-row__title">{title}</span>
        {description ? <span className="orca-settings-nav-row__desc">{description}</span> : null}
      </span>
      <span className="orca-settings-nav-row__value">
        {value ? <span title={value}>{value}</span> : null}
        <ChevronRight aria-hidden="true" />
      </span>
    </button>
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
