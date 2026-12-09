/* SA-45 rework · Multica full-page settings (not centered modal).
 * Provenance: packages/views/settings/components/settings-page.tsx
 * ListColumn nav (280) + search h-8 + mobile <select> + content md:px-10 md:py-8.
 * SA-46: executors nav / initialPane jumps to in-shell worker page via onOpenWorker.
 */
import { Suspense, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { Palette, Search, ShieldCheck, Terminal, X } from 'lucide-react'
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

type SearchHit = { readonly id: string; readonly title: string; readonly group: string }

export default function SettingsModal({
  onClose,
  initialPane,
  onPaneChange,
  onOpenWorker,
  ...screenProps
}: ScreenProps & {
  readonly onClose: () => void
  readonly initialPane?: string
  readonly onPaneChange?: (pane: string) => void
  readonly onOpenWorker?: () => void
}) {
  const ordered = useMemo(() => [...SETTINGS_PANES].sort((a, b) => a.order - b.order), [])
  const [activeId, setActiveId] = useState(() => {
    if (initialPane === 'executors' && onOpenWorker) return ordered.find((p) => p.id !== 'executors')?.id ?? ordered[0]?.id ?? ''
    return ordered.find((p) => p.id === initialPane)?.id ?? ordered[0]?.id ?? ''
  })
  const [query, setQuery] = useState('')
  const [activeResult, setActiveResult] = useState(0)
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
  useEffect(() => {
    if (initialPane === 'executors' && onOpenWorker) onOpenWorker()
  }, [initialPane, onOpenWorker])

  const openPane = (id: string) => {
    if (id === 'executors' && onOpenWorker) {
      onOpenWorker()
      return
    }
    setActiveId(id)
  }

  const trapFocus = (event: ReactKeyboardEvent<HTMLElement>) => {
    if (event.key !== 'Tab') return
    const host = event.currentTarget
    const items = Array.from(host.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], [tabindex="0"]'))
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

  const searchIndex: SearchHit[] = useMemo(
    () => groups.flatMap((g) => g.entries.map((e) => ({ id: e.id, title: e.title, group: g.label }))),
    [groups],
  )
  const results = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return [] as SearchHit[]
    return searchIndex.filter((hit) => hit.title.toLowerCase().includes(q) || hit.group.toLowerCase().includes(q) || hit.id.includes(q))
  }, [query, searchIndex])

  useEffect(() => { setActiveResult(0) }, [query])

  const openResult = (position: number) => {
    const hit = results[position]
    if (!hit) return
    openPane(hit.id)
    setQuery('')
  }

  /* Soft follow-up (qa-rework): appearance open keeps 外观 in aria-label. */
  const pageLabel = initialPane === 'appearance' ? '外观' : '设置'

  return (
    <div
      className="settings-page"
      data-mc="settings"
      role="region"
      aria-label={pageLabel}
      onKeyDown={trapFocus}
    >
      <aside className="settings-page__nav" aria-label="设置">
        <div className="settings-page__nav-head">
          <h1>设置</h1>
        </div>

        {/* Multica: mobile <select> nav (md:hidden) */}
        <div className="settings-page__mobile-nav">
          <label className="sr-only" htmlFor="settings-navigation">前往设置页面</label>
          <select
            id="settings-navigation"
            className="settings-page__mobile-select"
            value={current?.id ?? ''}
            onChange={(event) => openPane(event.target.value)}
          >
            {groups.map((group) => (
              <optgroup key={group.id} label={group.label}>
                {group.entries.map((entry) => (
                  <option key={entry.id} value={entry.id}>{entry.title}</option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>

        {/* Multica: desktop search h-8 */}
        <div className="settings-page__search">
          <Search aria-hidden="true" className="settings-page__search-icon" size={16} />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing) return
              if (event.key === 'ArrowDown') {
                event.preventDefault()
                setActiveResult((c) => Math.min(c + 1, Math.max(results.length - 1, 0)))
              } else if (event.key === 'ArrowUp') {
                event.preventDefault()
                setActiveResult((c) => Math.max(c - 1, 0))
              } else if (event.key === 'Enter') {
                event.preventDefault()
                openResult(activeResult)
              } else if (event.key === 'Escape' && query) {
                event.preventDefault()
                setQuery('')
              }
            }}
            placeholder="搜索设置"
            aria-label="搜索设置"
            aria-controls={query ? 'settings-search-results' : undefined}
            className="settings-page__search-input"
          />
          {query ? (
            <button
              type="button"
              className="settings-page__search-clear"
              aria-label="清除搜索"
              onClick={() => setQuery('')}
            >
              <X size={14} aria-hidden="true" />
            </button>
          ) : null}
        </div>

        <nav className="settings-page__nav-scroll" aria-label="设置">
          {query ? (
            <div className="settings-page__search-results">
              <p className="settings-page__search-status" role="status">
                {results.length > 0 ? `${results.length} 条结果` : '无匹配设置'}
              </p>
              <ul id="settings-search-results" role="listbox" aria-label="搜索设置">
                {results.map((hit, position) => (
                  <li key={hit.id}>
                    <button
                      type="button"
                      role="option"
                      aria-selected={position === activeResult}
                      className={`settings-page__search-hit${position === activeResult ? ' is-active' : ''}`}
                      onClick={() => openResult(position)}
                      onMouseMove={() => setActiveResult(position)}
                    >
                      <span className="settings-page__search-hit-title">{hit.title}</span>
                      <span className="settings-page__search-hit-path">{hit.group}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            groups.map((group) => (
              <section key={group.id} className="mc-settings-nav-group" aria-labelledby={`settings-group-${group.id}`}>
                <h2 id={`settings-group-${group.id}`} className="mc-settings-nav-group__title">
                  <span>{group.label}</span>
                </h2>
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
                          onClick={() => openPane(entry.id)}
                        >
                          <Icon size={16} aria-hidden="true" />
                          <span>{entry.title}</span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </section>
            ))
          )}
        </nav>
      </aside>

      <div
        className="settings-page__main"
        style={{ ['--mc-settings-column' as string]: current?.id === 'executors' ? '64rem' : '56rem' }}
      >
        <header className="settings-page__head">
          <div className="settings-page__head-rail">
            <h2 className="settings-page__head-title">
              <ActiveIcon size={16} aria-hidden="true" />
              <span>{current?.title}</span>
            </h2>
            {scope ? (
              <span data-slot="settings-scope" className="mc-settings-scope" data-scope={scope}>
                {scope === 'account' ? '账号' : '本机'}
              </span>
            ) : null}
            <span className="settings-page__head-save">
              <SettingsSaveState status="saved" />
            </span>
          </div>
          <button
            ref={closeRef}
            type="button"
            className="settings-page__close"
            aria-label="关闭"
            onClick={onClose}
          >
            <X size={14} aria-hidden="true" />
          </button>
        </header>

        <div className="settings-page__content">
          <div className="settings-page__content-inner">
            <SettingsHeaderContext.Provider value={true}>
              <Suspense fallback={<p className="card__summary">加载中…</p>}>
                {Pane ? <Pane {...screenProps} /> : null}
              </Suspense>
            </SettingsHeaderContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}
