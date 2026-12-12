/* Settings dialog body · Multica settings-page layout (left nav + right content).
 * Provenance: packages/views/settings/components/settings-page.tsx
 * ListColumn nav (280) + search h-8 + mobile <select> + content md:px-10 md:py-8.
 * The dialog chrome (scrim + centered floating content, backdrop click closes) is MainSurface's
 * job, using the McDialogOverlay / McDialogContent primitives; this file only renders the inside.
 * worker embed: the `executors` nav entry is a normal pane — it only switches the right
 * content area to the embedded ExecutorsPane; it never leaves settings.
 */
import { Suspense, useEffect, useMemo, useState } from 'react'
import { ChevronDown, Palette, Search, ShieldCheck, Terminal, X } from 'lucide-react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { composerModelView, selectedModel } from '../mission/composerModels'
import { SettingsCard, SettingsHeaderContext, SettingsRow, SettingsSection, type SettingsScope } from './settingsChrome'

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

/** User 14:20 · the main-brain model select moved out of the page header into settings.
 * Same kernel wiring as the header's one: `settings.model` is the saved value,
 * `composerModelView` lists only verified catalog ids (the saved model stays in the
 * list when the catalog is not verified), and `dispatch.saveModel` saves on change —
 * no new kernel hook and no change to the save endpoint.
 * The control is the donor select.tsx SelectTrigger (size=sm) recipe as a native
 * <select> — the same data-slot="select-trigger" already used by AppearanceSelect,
 * whose recipe lives in settings-multica.css. Nothing new is styled here. */
function MainBrainModelRow({ view, dispatch }: Pick<ScreenProps, 'view' | 'dispatch'>) {
  const model = selectedModel('main', view.settings, view.preferences)
  const catalog = composerModelView(view.settings)
  const options = catalog.models.map((entry) => entry.id)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  async function update(id?: string) {
    setBusy(true)
    setNotice('')
    try {
      if (id) await dispatch.saveModel(id)
      else await dispatch.refreshModels()
      if (id) setNotice('已保存，将在下一回合生效')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '请求失败，请重试')
    } finally { setBusy(false) }
  }
  return (
    <SettingsRow label="主脑模型" description={notice || catalog.notice || '选择后将在下一回合生效。'} anchor="model">
      <button type="button" className="pivot-refresh" onClick={() => void update()} disabled={busy}>
        {busy ? '处理中…' : '刷新目录'}
      </button>
      <label className="mc-settings-model" data-mc="main-brain-model">
        <select
          data-slot="select-trigger"
          data-size="sm"
          className="w-48"
          aria-label="主脑模型"
          title="主脑模型（下一条消息生效）"
          value={model}
          disabled={busy || !options.length}
          onChange={(event) => { if (event.target.value) void update(event.target.value) }}
        >
          {!model ? <option value="">未选择模型</option> : null}
          {model && !options.includes(model) ? <option value={model}>{model}</option> : null}
          {options.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
        <ChevronDown size={16} aria-hidden="true" className="mc-settings-model__chevron" />
      </label>
    </SettingsRow>
  )
}

export default function SettingsModal({
  view,
  dispatch,
  onClose,
  initialPane,
  onPaneChange,
  ...screenProps
}: ScreenProps & {
  readonly onClose: () => void
  readonly initialPane?: string
  readonly onPaneChange?: (pane: string) => void
}) {
  const ordered = useMemo(() => [...SETTINGS_PANES].sort((a, b) => a.order - b.order), [])
  const [activeId, setActiveId] = useState(() => ordered.find((p) => p.id === initialPane)?.id ?? ordered[0]?.id ?? '')
  const [query, setQuery] = useState('')
  const [activeResult, setActiveResult] = useState(0)
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane
  const ActiveIcon = PANE_ICONS[current?.id ?? ''] ?? Palette
  const scope = current ? PANE_SCOPE[current.id] : undefined

  /* This file only renders the dialog's contents: the dialog itself (scrim, backdrop click, close)
   * is MainSurface's. No focus trap and no focus stealing on open here — the settings-page layout
   * keeps `role="region"`, and the visible X button in the head is the close control. */
  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
  }, [activeId, onPaneChange])

  /* User 14:20 · the dialog's width is FIXED and no longer mirrors the active pane's
   * --settings-column: clicking worker used to switch --mc-settings-dialog-column from
   * 56rem to 64rem and visibly widen the whole dialog. Multica's settings-page.tsx:590
   * still varies --settings-column between 56rem and 64rem (active.wide), but in Multica
   * that column is centred inside a page whose nav is --sidebar-width; the page/dialog
   * width does not change. Keep the pane's column exactly as it is, and let
   * settings-multica.css size the dialog from the fixed nav + 64rem column + md:px-10
   * insets — the same ratio for every pane, worker included. */

  /* Every nav entry — `executors` (worker) included — is a pane of this page: clicking it only swaps the
   * right content area, so the left nav and the page itself stay put. */
  const openPane = (id: string) => {
    setActiveId(id)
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
          </div>
          <button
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
                {Pane ? <Pane view={view} dispatch={dispatch} {...screenProps} /> : null}
              </Suspense>
              {current?.id === 'executors' && <SettingsSection title="对话" anchor="main-brain-model">
                <SettingsCard><MainBrainModelRow view={view} dispatch={dispatch} /></SettingsCard>
              </SettingsSection>}
            </SettingsHeaderContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}
