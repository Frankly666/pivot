/* ui-orca-settings-1610 · Settings dialog body, transcribed from Orca's settings sources.
 *
 * Read with `git -C /workspace/orca/repo show HEAD:<path>`; the screenshot's left rail and
 * right settings rows were located at:
 *   navigation/SettingsSidebar.tsx:213-219 (navItemClassName), 234-265 (sidebar + back +
 *     search field), 299-352 (group headings + nav buttons + badges)
 *   navigation/SettingsSidebarSearch.tsx:29-111 (search field, shortcut kbd, clear button),
 *     127-231 (ranked results list, no-results text)
 *   navigation/SettingsHeader.tsx:24-115 (48px breadcrumb header, scroll hairline, close X)
 *   page/settings-page-renderer.tsx:90-190 (settings-view-shell, sidebar + card column,
 *     breadcrumb/hostPicker, scroll element, 784px centred content column)
 *   section-layout/SettingsGroup.tsx:42-79,94-115 (card + group header)
 *   section-layout/SettingsSection.tsx:68-133 / SettingsSectionStack.tsx:4-9
 *   form-controls/SettingsFormControls.tsx:30-76,89-115 (rows / switch rows)
 *   form-controls/SettingsNavigationRow.tsx:18-48 (chevron rows)
 *   general/GeneralPane.tsx:157-289 (the screenshot's Tabs / Workspaces / Confirmations /
 *     Editor groups), general/GeneralConfirmationsSection.tsx:64-82 (switch rows)
 *   navigation/settings-navigation-foundations.ts:16-55 (nav group definitions)
 *   ui/select.tsx:45-72, ui/switch.tsx:7-12, assets/main.css:332-415,3800-3835
 *
 * The dialog chrome (scrim + centred floating McDialogContent, backdrop click closes) stays
 * MainSurface's job. This file renders only the Orca settings-view-shell INSIDE the dialog.
 * `executors` (worker) is a normal pane: selecting it swaps only the right content area, and
 * the dialog's width is one fixed value from orca-settings-modal.css for every pane.
 */
import { Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ChevronDown, Palette, Search, Settings2, ShieldCheck, Terminal, X } from 'lucide-react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { composerModelView, selectedModel } from '../mission/composerModels'
import GeneralPane from './GeneralPane'
import { SettingsCard, SettingsHeaderContext, SettingsRow, SettingsSection, SettingsSaveState, type SettingsScope, SettingsScopeBadge } from './settingsChrome'

const PANE_ICONS: Readonly<Record<string, typeof Palette>> = {
  general: Settings2,
  appearance: Palette,
  executors: Terminal,
  safety: ShieldCheck,
}

const PANE_SCOPE: Readonly<Record<string, SettingsScope>> = {
  general: 'device',
  appearance: 'device',
  executors: 'device',
  safety: 'account',
}

/** SettingsSidebar.tsx:306-352 maps generalGroups (settings-navigation-foundations.ts:16-55)
 * into uppercase group headings + nav rows. Registry panes only; badges follow lines 343-346. */
const NAV_GROUPS: ReadonlyArray<{
  readonly id: string
  readonly label: string
  readonly paneIds: readonly string[]
}> = [
  { id: 'setup', label: '初始设置', paneIds: ['safety'] },
  { id: 'interface', label: '界面', paneIds: ['general', 'appearance'] },
  { id: 'workflows', label: '工作流程', paneIds: ['executors'] },
]

const NAV_BADGES: Readonly<Record<string, string>> = { safety: '可选' }

/** The screenshot's 通用 pane is a settings page of its own (settings-page-renderer.tsx
 * renders GeneralPane for `activeSectionId === 'general'`), not a registry screen: it has no
 * kernel ScreenProps and only ever swaps the right content area of this dialog. */
const GENERAL_PANE_ID = 'general'

type SearchHit = { readonly id: string; readonly title: string; readonly group: string; readonly icon: typeof Palette }

/** User 14:20 · the main-brain model select lives IN settings, as a settings row.
 * Kernel wiring unchanged: `settings.model` is the saved value, `composerModelView` lists only
 * verified catalog ids (the saved model stays in the list when the catalog is unverified), and
 * `dispatch.saveModel` saves on change. The control is Orca's ui/select.tsx SelectTrigger recipe
 * (28px in Settings per main.css:3818-3822; w-[180px]-class control per
 * appearance/RecentTabOrderControl.tsx:37), drawn by orca-settings-modal.css. */
function MainBrainModelRow({ view, dispatch }: Pick<ScreenProps, 'view' | 'dispatch'>) {
  const model = selectedModel('main', view.settings, view.preferences)
  const options = composerModelView(view.settings).models.map((entry) => entry.id)
  return (
    <SettingsRow label="主脑模型" description="下一回合生效；仅可选已验证目录中的模型。" anchor="model">
      <label className="mc-settings-model" data-mc="main-brain-model">
        <select
          data-slot="select-trigger"
          data-size="default"
          aria-label="主脑模型"
          title="主脑模型（下一条消息生效）"
          value={model}
          disabled={options.length === 0}
          onChange={(event) => { if (event.target.value) void dispatch.saveModel(event.target.value) }}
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
  const [activeId, setActiveId] = useState(() => ordered.find((p) => p.id === initialPane)?.id ?? GENERAL_PANE_ID)
  const [query, setQuery] = useState('')
  const [activeResult, setActiveResult] = useState(0)
  /** SettingsHeader.tsx:103-116 — its hairline appears once the pane scroller moves. */
  const [scrolled, setScrolled] = useState(false)
  const [navScrolled, setNavScrolled] = useState(false)
  const searchRef = useRef<HTMLInputElement>(null)
  const navScrollRef = useRef<HTMLElement>(null)
  const isGeneral = activeId === GENERAL_PANE_ID
  const current = ordered.find((p) => p.id === activeId)
  const Pane = current?.pane
  const scope = current ? PANE_SCOPE[current.id] : undefined
  const rootPane = GENERAL_PANE_ID

  /* This file only renders the dialog's contents: the scrim, backdrop click, focus and close are
   * MainSurface's. No focus trap or focus stealing here. */
  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
  }, [activeId, onPaneChange])

  /* User 14:20 · the dialog's width is FIXED for every pane. Orca's sidebar is w-[280px]
   * (SettingsSidebar.tsx:237) and its content column is max-w-[784px] with px-8
   * (settings-page-renderer.tsx:188-190); orca-settings-modal.css sizes the dialog from that
   * exact sum. There is no per-pane --settings-column / --mc-settings-dialog-column here, so
   * clicking worker cannot widen the dialog. */

  /** Every nav entry — `executors` (worker) included — is a pane of this page: clicking it only
   * swaps the right content area, so the left nav and the dialog itself stay put
   * (settings-page-renderer.tsx:100-115 → actions.scrollToSection). */
  const openPane = (id: string) => {
    setActiveId(id)
    setScrolled(false)
  }

  const groups = NAV_GROUPS.map((group) => ({
    ...group,
    entries: group.paneIds
      .map((id): { readonly id: string; readonly title: string; readonly icon?: typeof Palette } =>
        id === GENERAL_PANE_ID
          ? { id, title: '通用', icon: PANE_ICONS[id] }
          : (ordered.find((p) => p.id === id) ?? { id, title: id })),
  })).filter((g) => g.entries.length > 0)

  const searchIndex: SearchHit[] = useMemo(
    () => groups.flatMap((g) => g.entries.map((e) => ({
      id: e.id, title: e.title, group: g.label, icon: e.icon ?? PANE_ICONS[e.id] ?? Palette,
    }))),
    [groups],
  )
  /** SettingsSidebar.tsx:105-110 ranks the deferred query then slices to a result limit. */
  const results = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return [] as SearchHit[]
    return searchIndex.filter((hit) => hit.title.toLowerCase().includes(q) || hit.group.toLowerCase().includes(q) || hit.id.includes(q))
  }, [query, searchIndex])

  const isSearching = query.trim() !== ''
  useEffect(() => { setActiveResult(0) }, [query])

  const changeQuery = (value: string) => {
    setQuery(value)
    setActiveResult(0)
  }

  /** pickResult (SettingsSidebar.tsx:149-153) opens the result and reveals its section;
   * the query is cleared so the normal nav list comes back (SettingsSidebar.tsx:267-282). */
  const openResult = (position: number) => {
    const hit = results[position]
    if (!hit) return
    openPane(hit.id)
    changeQuery('')
  }

  /** SettingsSidebar.tsx:158-183 — first result is highlighted until the user moves or picks;
   * Escape clears the search instead of closing Settings; arrows wrap; Enter opens. */
  const onSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape' && query !== '') {
      event.preventDefault()
      changeQuery('')
      return
    }
    const count = results.length
    if (!count) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setActiveResult((c) => (c + (event.key === 'ArrowDown' ? 1 : -1) + count) % count)
      return
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      openResult(activeResult)
    }
  }

  /* Soft follow-up (qa-rework): appearance open keeps 外观 in aria-label. */
  const pageLabel = initialPane === 'appearance' ? '外观' : '设置'

  return (
    <div
      className="settings-page settings-view-shell"
      data-orca-settings=""
      data-mc="settings"
      role="region"
      aria-label={pageLabel}
    >
      <aside data-settings-sidebar="" className="settings-page__nav" aria-label="设置">
        {/* SettingsSidebar.tsx:240-253 — 48px head rail with the Back-to-app row. Orca's
         * onBack closes the settings page; in Pivot's dialog that is onClose → back to board. */}
        <div className="settings-page__nav-head">
          <button type="button" className="settings-page__back" onClick={onClose}>
            <ArrowLeft aria-hidden="true" />
            <span>返回应用</span>
          </button>
        </div>

        {/* Multica: mobile <select> nav (md:hidden) — kept for narrow viewports. */}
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

        {/* SettingsSearchField (SettingsSidebarSearch.tsx:45-109): framed input, leading glass,
         * the search shortcut combo when empty and a clear button once there is a query. */}
        <div className={`settings-page__search${navScrolled ? ' is-scrolled' : ''}`}>
          <Search aria-hidden="true" className="settings-page__search-icon" size={16} />
          <input
            ref={searchRef}
            type="search"
            value={query}
            onChange={(event) => changeQuery(event.target.value)}
            onKeyDown={onSearchKeyDown}
            placeholder="搜索设置"
            aria-label="搜索设置"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={isSearching && results.length > 0}
            aria-controls={isSearching && results.length > 0 ? 'settings-search-results' : undefined}
            aria-activedescendant={isSearching && results.length > 0 ? `settings-search-option-${activeResult}` : undefined}
            className="settings-page__search-input"
          />
          {!query ? (
            <span className="settings-page__shortcut" aria-hidden="true"><kbd>⌘</kbd><kbd>F</kbd></span>
          ) : (
            <button
              type="button"
              className="settings-page__search-clear"
              aria-label="清除搜索"
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                changeQuery('')
                searchRef.current?.focus()
              }}
            >
              <X aria-hidden="true" />
            </button>
          )}
        </div>

        {isSearching ? (
          /* SettingsSearchResultsList (SettingsSidebarSearch.tsx:127-231) */
          <div
            className="settings-page__search-results"
            onScroll={(event) => setNavScrolled(event.currentTarget.scrollTop > 0)}
          >
            <p className="settings-page__search-status" role="status">
              {results.length > 0 ? `${results.length} 条结果` : `无匹配设置`}
            </p>
            {results.length > 0 ? (
              <ul id="settings-search-results" role="listbox" aria-label="搜索设置">
                {results.map((hit, position) => {
                  const Icon = hit.icon
                  const active = position === activeResult
                  return (
                    <li key={hit.id}>
                      <button
                        type="button"
                        id={`settings-search-option-${position}`}
                        role="option"
                        tabIndex={-1}
                        aria-selected={active}
                        data-current={active ? 'true' : undefined}
                        className={`settings-page__search-hit${active ? ' is-active' : ''}`}
                        onMouseDown={(event) => event.preventDefault()}
                        onClick={() => openResult(position)}
                        onMouseMove={() => setActiveResult(position)}
                      >
                        <Icon aria-hidden="true" />
                        <span>
                          <span className="settings-page__search-hit-title">{hit.title}</span>
                          <span className="settings-page__search-hit-path">{hit.group}</span>
                        </span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            ) : null}
            {results.length === 0 ? (
              <p role="status" className="settings-page__search-status">无设置匹配“{query.trim()}”</p>
            ) : null}
          </div>
        ) : (
          /* SettingsSidebar.tsx:299-352 — grouped nav, hidden while searching so typing never
           * re-renders every project row. */
          <nav
            ref={navScrollRef}
            className="settings-page__nav-scroll"
            aria-label="设置"
            onScroll={(event) => setNavScrolled(event.currentTarget.scrollTop > 0)}
          >
            <div className="settings-page__nav-groups">
              {groups.map((group) => (
                <section key={group.id} className="mc-settings-nav-group" aria-labelledby={`settings-group-${group.id}`}>
                  <h2 id={`settings-group-${group.id}`} className="mc-settings-nav-group__title">
                    <span>{group.label}</span>
                  </h2>
                  <ul className="mc-settings-nav-group__list">
                    {group.entries.map((entry) => {
                      const Icon = entry.icon ?? PANE_ICONS[entry.id] ?? Palette
                      const active = entry.id === activeId
                      return (
                        <li key={entry.id}>
                          <button
                            type="button"
                            className={`settings-nav-item${active ? ' is-active' : ''}`}
                            aria-current={active ? 'page' : undefined}
                            data-current={active ? 'true' : undefined}
                            onClick={() => openPane(entry.id)}
                          >
                            <Icon aria-hidden="true" />
                            <span>{entry.title}</span>
                            {NAV_BADGES[entry.id] ? (
                              <span className="settings-page__nav-badge">{NAV_BADGES[entry.id]}</span>
                            ) : null}
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                </section>
              ))}
            </div>
          </nav>
        )}
      </aside>

      <div data-settings-card="" className="settings-page__main">
        {/* SettingsHeader (navigation/SettingsHeader.tsx:38-99): 48px breadcrumb rail whose
         * hairline appears only when the content has scrolled. onRoot returns to the top-level
         * Settings overview (here: the first registry pane). */}
        <header className={`settings-page__head${scrolled ? ' is-scrolled' : ''}`}>
          <div className="settings-page__head-rail" aria-label="设置面包屑">
            {current?.id !== rootPane ? (
              <button type="button" className="settings-page__crumb" onClick={() => openPane(rootPane)}>设置</button>
            ) : (
              <span className="settings-page__crumb" style={{ cursor: 'default' }}>设置</span>
            )}
            <span aria-hidden="true" className="settings-page__crumb-sep">/</span>
            <span aria-current="page" className="settings-page__head-title">{isGeneral ? '通用' : current?.title}</span>
          </div>
          <div className="settings-page__head-spacer">
            {/* SettingsHeader's hostPicker slot; Pivot shows the pane scope + save state there. */}
            {scope ? <SettingsScopeBadge scope={scope} /> : null}
          </div>
          <span className="settings-page__head-save"><SettingsSaveState status="saved" /></span>
          <button
            type="button"
            className="settings-page__close"
            aria-label="关闭"
            onClick={onClose}
          >
            <X aria-hidden="true" />
          </button>
        </header>

        {/* settings-page-renderer.tsx:176-191 — the pane scroller owns its own scrollbar gutter;
         * the centred 784px column draws the section stack (SettingsSectionStack.tsx:9). */}
        <div
          className="settings-page__content"
          onScroll={(event) => setScrolled(event.currentTarget.scrollTop > 0)}
        >
          <div className="settings-page__content-inner">
            <SettingsHeaderContext.Provider value={true}>
              <div className="orca-settings-stack">
                {/* The main-brain model select is a settings row now, not a header select, and
                 * it is the last group of EVERY pane's section stack — 通用 included. */}
                {isGeneral ? (
                  <GeneralPane onOpenPane={(pane) => openPane(pane)}>
                    <SettingsSection title="主脑模型" anchor="main-brain-model">
                      <SettingsCard><MainBrainModelRow view={view} dispatch={dispatch} /></SettingsCard>
                    </SettingsSection>
                  </GeneralPane>
                ) : (
                  <>
                    <Suspense fallback={<p className="mc-settings-row__desc">加载中…</p>}>
                      {Pane ? <Pane view={view} dispatch={dispatch} {...screenProps} /> : null}
                    </Suspense>
                    <SettingsSection title="主脑模型" anchor="main-brain-model">
                      <SettingsCard><MainBrainModelRow view={view} dispatch={dispatch} /></SettingsCard>
                    </SettingsSection>
                  </>
                )}
              </div>
            </SettingsHeaderContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}
