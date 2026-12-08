/* SA-45 · Multica settings dialog chrome.
 * Provenance: packages/views/settings/components/settings-page.tsx
 * (ListColumn nav + PageHeader + content column) adapted into Pivot modal shell.
 * Functional panes still come from SETTINGS_PANES registry — no invented tabs.
 */
import { Suspense, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { Palette, ShieldCheck, Terminal, X } from 'lucide-react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { SettingsHeaderContext, SettingsSaveState, type SettingsScope } from './settingsChrome'

const PANE_ICONS: Readonly<Record<string, typeof Palette>> = {
  appearance: Palette,
  executors: Terminal,
  safety: ShieldCheck,
}

const PANE_SCOPE: Readonly<Record<string, SettingsScope>> = {
  appearance: 'device',
  executors: 'device',
  safety: 'account',
}

/** Multica-style nav groups — map registry panes only. */
const NAV_GROUPS: ReadonlyArray<{ readonly id: string; readonly label: string; readonly paneIds: readonly string[] }> = [
  { id: 'personal', label: '个人', paneIds: ['appearance', 'safety'] },
  { id: 'workspace', label: '工作台', paneIds: ['executors'] },
]

export default function SettingsModal({
  onClose,
  initialPane,
  onPaneChange,
  ...screenProps
}: ScreenProps & { readonly onClose: () => void; readonly initialPane?: string; readonly onPaneChange?: (pane: string) => void }) {
  const ordered = useMemo(() => [...SETTINGS_PANES].sort((a, b) => a.order - b.order), [])
  const [activeId, setActiveId] = useState(() => ordered.find((p) => p.id === initialPane)?.id ?? ordered[0]?.id ?? '')
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane
  const closeRef = useRef<HTMLButtonElement>(null)
  const ActiveIcon = PANE_ICONS[current?.id ?? ''] ?? Palette
  const scope = current ? PANE_SCOPE[current.id] : undefined

  useEffect(() => {
    closeRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])
  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
  }, [activeId, onPaneChange])

  const trapFocus = (event: ReactKeyboardEvent<HTMLElement>) => {
    if (event.key !== 'Tab') return
    const host = event.currentTarget
    const items = Array.from(host.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]'))
    if (!items.length) return
    const first = items[0]; const last = items[items.length - 1]
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }

  const groups = NAV_GROUPS.map((group) => ({
    ...group,
    entries: group.paneIds
      .map((id) => ordered.find((p) => p.id === id))
      .filter((p): p is NonNullable<typeof p> => Boolean(p)),
  })).filter((g) => g.entries.length > 0)

  /* Soft follow-up (qa-rework): appearance open keeps 外观 in aria-label. */
  const dialogLabel = initialPane === 'appearance' ? '外观' : '设置'

  return (
    <div className="pivot-modal-backdrop" onClick={onClose}>
      <section
        className="settings-dialog"
        data-mc="settings"
        role="dialog"
        onKeyDown={trapFocus}
        aria-modal="true"
        aria-label={dialogLabel}
        onClick={(event) => event.stopPropagation()}
      >
        <nav className="settings-dialog__nav" aria-label="设置">
          <div className="settings-dialog__nav-head">
            <h2>设置</h2>
          </div>
          <div className="settings-dialog__nav-scroll">
            {groups.map((group) => (
              <section key={group.id} className="mc-settings-nav-group" aria-labelledby={`settings-group-${group.id}`}>
                <h3 id={`settings-group-${group.id}`} className="mc-settings-nav-group__title">
                  <span>{group.label}</span>
                </h3>
                <ul className="mc-settings-nav-group__list">
                  {group.entries.map((entry) => {
                    const Icon = PANE_ICONS[entry.id] ?? Palette
                    const active = entry.id === current?.id
                    return (
                      <li key={entry.id}>
                        <button
                          type="button"
                          className={`settings-nav-item${active ? ' is-active' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          onClick={() => setActiveId(entry.id)}
                        >
                          <Icon size={16} aria-hidden="true" />
                          <span>{entry.title}</span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </section>
            ))}
          </div>
        </nav>

        <div className="settings-dialog__main">
          <header className="settings-dialog__head">
            <div className="settings-dialog__head-rail">
              <h2 className="settings-dialog__head-title">
                <ActiveIcon size={16} aria-hidden="true" />
                <span>{current?.title}</span>
              </h2>
              {scope ? (
                <span data-slot="settings-scope" className="mc-settings-scope" data-scope={scope}>
                  {scope === 'account' ? '账号' : '本机'}
                </span>
              ) : null}
            </div>
            <button
              ref={closeRef}
              type="button"
              className="settings-dialog__close"
              aria-label="关闭"
              onClick={onClose}
            >
              <X size={14} aria-hidden="true" />
            </button>
          </header>

          <div className="settings-dialog__content">
            <div className="settings-dialog__content-inner" style={{ ['--mc-settings-column' as string]: current?.id === 'executors' ? '64rem' : '56rem' }}>
              <SettingsHeaderContext.Provider value={true}>
                <Suspense fallback={<p className="card__summary">加载中…</p>}>
                  {Pane ? <Pane {...screenProps} /> : null}
                </Suspense>
              </SettingsHeaderContext.Provider>
            </div>
          </div>

          <footer className="settings-dialog__foot">
            <SettingsSaveState status="saved" />
            <button type="button" className="pivot-btn" onClick={() => setActiveId(ordered[0]?.id ?? '')}>
              恢复默认设置
            </button>
          </footer>
        </div>
      </section>
    </div>
  )
}
