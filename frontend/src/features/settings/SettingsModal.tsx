import { useContext } from 'react'
import { AccessContext } from '../onboarding/access'
import { isCloud, isIntranetHttp, isRestrictedCloud } from '../../lib/cloud'
import { CloudSetup } from './CloudSetup'
import { IntranetAgentHub } from './IntranetAgentHub'
/** Full workspace navigation follows Orca SettingsSidebar and SettingsHeader. */
import { Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ChevronRight, Loader2, RefreshCw, Search, SlidersHorizontal, X } from 'lucide-react'
import './phone-settings.css'
import './selection-controls.css'
import './settings-shell.css'
import { AppearanceSelect } from './appearanceControls'
import { buildModelOptions } from './modelOptionGroups'
import { preloadSettingsPane } from '../../registry/plugins'
import { useSettingsPanes } from '../../registry/settings'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import type { ScreenProps } from '../../registry/types'
import { composerModelView, selectedModel } from '../mission/composerModels'
import { friendlyModelLabel } from './ExecutorAgentIcon'
import { SettingsHeaderContext } from './settingsChrome'
import { ReleaseStatus } from './ReleaseStatus'
import { ReleaseUpdate } from './ReleaseUpdate'
import { useBodyFlag } from '../../ui/surfaceState'

const NAV_GROUPS = [{ id: 'personal', label: '个人' }, { id: 'workspace', label: '工作台' }]

type SearchHit = { readonly id: string; readonly title: string; readonly group: string }

type RequestState =
  | { phase: 'refreshing' }
  | { phase: 'saving' | 'saved'; model: string }
  | { phase: 'failed'; model?: string; message: string }

function modelLabel(id: string) {
  const friendly = friendlyModelLabel(id)
  return friendly === '自定义模型' || friendly === id ? id : `${friendly} · ${id}`
}

function MainBrainModelRow({ view, dispatch }: Pick<ScreenProps, 'view' | 'dispatch'>) {
  const model = selectedModel('main', view.settings, view.preferences)
  const catalog = composerModelView(view.settings)
  const options = useMemo(() => buildModelOptions(catalog.models.map(({ id }) => id)), [catalog.models])
  const [request, setRequest] = useState<RequestState | null>(null)
  const inFlight = useRef(false)
  const statusId = useId()
  const busy = request?.phase === 'refreshing' || request?.phase === 'saving'
  const canSave = (id: string) => id !== model && options.some((entry) => entry.value === id)

  async function update(id?: string) {
    if (inFlight.current || (id && !canSave(id))) return
    inFlight.current = true
    setRequest(id ? { phase: 'saving', model: id } : { phase: 'refreshing' })
    try {
      if (id) await dispatch.saveModel(id)
      else await dispatch.refreshModels()
      setRequest(id ? { phase: 'saved', model: id } : null)
    } catch (error) {
      setRequest({
        phase: 'failed', model: id,
        message: error instanceof Error ? error.message : '请稍后重试。',
      })
    } finally { inFlight.current = false }
  }

  const retryModel = request?.phase === 'failed' && request.model && canSave(request.model)
    ? request.model : undefined
  const failed = request?.phase === 'failed'
  const notice = request?.phase === 'saving' ? '正在保存主脑模型…'
    : request?.phase === 'refreshing' ? '正在刷新模型目录…'
    : failed ? `${request.model ? '保存' : '刷新'}失败：${request.message}`
    : request?.phase === 'saved' && request.model === model ? '已保存，下一轮对话生效。'
    : catalog.state === 'unverified' && view.settings ? '模型目录尚未验证，请先刷新目录。'
    : catalog.notice ?? (model && !options.some(entry => entry.value === model)
      ? '已保存的模型不在当前目录中，请重新选择。' : '选择后自动保存，下一轮对话生效。')

  return (
    <section className="brain-card" data-settings-anchor="main-brain-model"
      data-mc="main-brain-model" data-busy={busy || undefined} aria-label="主脑对话"
      aria-busy={busy || undefined}>
      <div className="brain-card__heading">
        <div className="brain-card__title">
          <h2>主脑模型</h2>
          <p>负责日常对话与任务分派。</p>
        </div>
        <button type="button" aria-label="刷新模型目录" aria-disabled={busy}
          className="agent-header-btn" disabled={busy} onClick={() => void update()}>
          {request?.phase === 'refreshing'
            ? <Loader2 size={16} aria-hidden="true" className="animate-spin" />
            : <RefreshCw size={16} aria-hidden="true" />}
          {request?.phase === 'refreshing' ? '刷新中…' : '刷新目录'}
        </button>
      </div>
      <div className="brain-card__control" data-settings-anchor="model">
        <AppearanceSelect ariaLabel="主脑模型" describedBy={statusId} value={model} searchable searchPlaceholder="搜索模型…"
          placeholder={model ? modelLabel(model) : '未选择模型'} disabled={!options.length} busy={busy}
          options={options} minMenuWidth={310} onChange={(value) => void update(value)} />
        <div className="brain-card__feedback">
          <span id={statusId} className="p2-field-feedback" data-tone={failed ? 'danger' : request?.phase === 'saved' ? 'ok' : 'neutral'}
            role={failed ? 'alert' : 'status'}>
            <i className="p2-status__dot" aria-hidden="true" />
            {notice}
          </span>
          {failed && <button type="button" onClick={() => void update(retryModel)}
            title={retryModel ? modelLabel(retryModel) : undefined}>
            {retryModel ? '重试保存' : '重试刷新'}
          </button>}
        </div>
      </div>
    </section>
  )
}

export default function SettingsPage({
  view,
  dispatch,
  onClose,
  initialPane,
  onPaneChange,
  onOpenMagpie,
  ...screenProps
}: ScreenProps & {
  readonly onClose: () => void
  readonly initialPane?: string
  readonly onPaneChange?: (pane: string) => void
  readonly onOpenMagpie?: () => void
}) {
  const onboarding = useContext(AccessContext)
  useBodyFlag('settingsMounted', true, 'html')
  const ordered = useSettingsPanes()
  const [activeId, setActiveId] = useState(() => ordered.find((p) => p.id === initialPane)?.id ?? ordered[0]?.id ?? '')
  const [query, setQuery] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true })
  }, [])
  const searchInput = useRef<HTMLInputElement>(null)
  const searchToggle = useRef<HTMLButtonElement>(null)
  function closeSearch() {
    setSearchOpen(false)
    setQuery('')
    searchToggle.current?.focus({ preventScroll: true })
  }
  const [activeResult, setActiveResult] = useState(0)
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane
  const [scrolled, setScrolled] = useState(false)

  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
    setScrolled(false)
  }, [activeId, onPaneChange])
  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      // While the native update dialog is open it owns Escape, even when its active button has just disappeared.
      if (event.key === 'Escape' && document.querySelector('dialog.pivot-update-panel:modal')) return
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing && !(event.target instanceof HTMLSelectElement)) onClose()
    }
    document.addEventListener('keydown', handleKey)
    return () => document.removeEventListener('keydown', handleKey)
  }, [onClose])

  const openPane = (id: string) => {
    setActiveId(id)
    if (searchOpen) closeSearch()
  }

  const groups = NAV_GROUPS.map((group) => ({
    ...group,
    entries: ordered.filter(p => p.group === group.id),
  })).filter((g) => g.entries.length > 0)

  const searchIndex: SearchHit[] = useMemo(
    () => groups.flatMap((g) => g.entries.map((e) => ({ id: e.id, title: e.title, group: g.label }))),
    [groups],
  )
  const results = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return [] as SearchHit[]
    return searchIndex.filter((hit) => [hit.title, hit.group, hit.id, ordered.find(p => p.id === hit.id)?.keywords].some((part) => part?.toLowerCase().includes(q)))
  }, [query, searchIndex, ordered])

  useEffect(() => { setActiveResult(0) }, [query])

  useEffect(() => {
    if (query) document.getElementById(`settings-hit-${activeResult}`)?.scrollIntoView({ block: 'nearest' })
  }, [activeResult, query])

  const openResult = (position: number) => {
    const hit = results[position]
    if (!hit) return
    openPane(hit.id)
    setQuery('')
  }

  const currentGroup = groups.find((g) => g.entries.some((e) => e.id === activeId))?.label

  return (
    <div
      className="settings-page p2-settings"
      data-mc="settings"
      data-pane={current?.id}
      role="region"
      aria-label="设置"
    >
      <aside className="settings-page__nav p2-settings__nav" aria-label="设置" data-search-open={searchOpen}>
        <div className="settings-page__nav-head p2-settings__nav-head">
          <button type="button" className="settings-back p2-settings__back" aria-label="返回工作区" onClick={onClose}>
            <ArrowLeft size={16} aria-hidden="true" />
            <span>返回工作区</span>
          </button>
        </div>

        {/* Multica: mobile <select> nav (md:hidden) */}
        <div className="settings-page__mobile-nav p2-settings__mobile-nav">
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
        <button className="phone-settings-search" type="button" ref={searchToggle}
          aria-label={searchOpen ? '收起设置搜索' : '展开设置搜索'}
          aria-controls="settings-search" aria-expanded={searchOpen}
          onClick={() => {
            if (searchOpen) closeSearch()
            else {
              setSearchOpen(true)
              requestAnimationFrame(() => searchInput.current?.focus())
            }
          }}>
          {searchOpen ? <X size={16} /> : <Search size={16} />}
        </button>
        <div className="p2-settings__search-wrap">
          <div className="settings-page__search p2-settings__search" id="settings-search">
            <Search aria-hidden="true" className="settings-page__search-icon" size={16} />
            <input
              ref={searchInput}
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
                } else if (event.key === 'Escape' && !query && searchOpen) {
                  event.preventDefault()
                  closeSearch()
                } else if (event.key === 'Escape' && query) {
                  event.preventDefault()
                  setQuery('')
                }
              }}
              placeholder="搜索设置"
              aria-label="搜索设置"
              role="combobox" aria-autocomplete="list" aria-expanded={Boolean(query)}
              aria-activedescendant={results[activeResult] ? `settings-hit-${activeResult}` : undefined}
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
                <X size={16} aria-hidden="true" />
              </button>
            ) : null}
          </div>
        </div>

        <nav className="settings-page__nav-scroll p2-settings__nav-scroll" aria-label="设置">
          {query ? (
            <div className="settings-page__search-results p2-settings__results">
              <p className="settings-page__search-status" role="status">
                {results.length > 0 ? `${results.length} 条结果` : '无匹配设置'}
              </p>
              {results.length > 0 ? (
                <ul id="settings-search-results" role="listbox" aria-label="搜索设置">
                  {results.map((hit, position) => (
                    <li role="none" key={hit.id}>
                      <button
                        type="button"
                        role="option" id={`settings-hit-${position}`} tabIndex={-1}
                        aria-selected={position === activeResult}
                        className={`settings-page__search-hit${position === activeResult ? ' is-active' : ''}`}
                        onClick={() => openResult(position)}
                        onMouseMove={() => setActiveResult(position)}
                      >
                        <span className="settings-page__search-hit-title">{hit.title}</span>
                        <span className="settings-page__search-hit-path">{hit.group}</span>
                        <ChevronRight size={14} aria-hidden="true" className="p2-settings__hit-arrow" />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="p2-settings__no-results">
                  <p>没有找到与「{query.trim()}」匹配的设置。</p>
                  <button type="button" onClick={() => setQuery('')}>清除搜索</button>
                </div>
              )}
            </div>
          ) : (
            groups.map((group) => (
              <section key={group.id} className="mc-settings-nav-group" aria-labelledby={`settings-group-${group.id}`}>
                <h2 id={`settings-group-${group.id}`} className="mc-settings-nav-group__title">
                  <span>{group.label}</span>
                </h2>
                <ul className="mc-settings-nav-group__list">
                  {group.entries.map((entry) => {
                    const Icon = entry.icon
                    const active = entry.id === current?.id
                    return (
                      <li key={entry.id}>
                        <button
                          type="button"
                          className={`settings-nav-item${active ? ' is-active' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          onPointerEnter={() => preloadSettingsPane(entry.id)}
                          onFocus={() => preloadSettingsPane(entry.id)}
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

      <div className="settings-page__main p2-settings__main">
        <header data-guide="version" className="settings-page__head p2-settings__head" data-scrolled={scrolled}>
          <nav aria-label="设置路径" className="prefs-path p2-settings__crumb">
            <span>设置</span><span aria-hidden="true">/</span>
            <span>{currentGroup}</span>
            <span aria-hidden="true">/</span><strong aria-current="page">{current?.title}</strong>
          </nav>
          <div className="p2-settings__head-actions">
            {!isRestrictedCloud() && screenProps.mission?.onOpenDailyConfig && (
              <button
                type="button"
                className="p2-settings__quick-config"
                onClick={() => screenProps.mission?.onOpenDailyConfig?.(undefined, 'codex')}
              >
                <SlidersHorizontal size={13} aria-hidden="true" />
                一键配置
              </button>
            )}
            {(!isCloud() || isIntranetHttp()) && <ReleaseStatus />}
            {isIntranetHttp() && <ReleaseUpdate settings />}
          </div>
        </header>
        <div key={activeId} className="settings-page__content p2-settings__content" onScroll={(e) => setScrolled(e.currentTarget.scrollTop > 1)}>
          <div className="settings-page__content-inner p2-settings__content-inner">
            <div className="p2-settings__page-head">
              <div>
                <h1 tabIndex={-1} ref={heading}>{current?.title}</h1>
                {current?.id === 'executors' && !isCloud() && (
                  <p className="settings-page__subtitle">选择对话模型，管理可用工具与已连接设备。</p>
                )}
                {current?.id === 'executors' && isIntranetHttp() && (
                  <p className="settings-page__subtitle">选择主脑模型，管理官方 Agent 与本机/远程执行环境。</p>
                )}
              </div>
              {onboarding?.paused && current?.id === 'appearance' &&
                <button className="pv-reminder" onClick={onboarding.guide}>继续首次使用引导 →</button>}
            </div>
            <SettingsHeaderContext.Provider value={true}>
              {current?.id === 'executors' && !isCloud() && (
                <div className="brain-settings">
                  <MainBrainModelRow view={view} dispatch={dispatch} />
                </div>
              )}
              <Suspense fallback={<SurfacePlaceholder variant="settings-pane" label="加载中…" />}>
                {current?.id === 'executors' && isCloud()
                  ? (isIntranetHttp()
                    ? <IntranetAgentHub view={view} dispatch={dispatch} onOpenMagpie={onOpenMagpie} onOpenDailyConfig={screenProps.mission?.onOpenDailyConfig} />
                    : <CloudSetup dispatch={dispatch} />)
                  : Pane && <Pane view={view} dispatch={dispatch} {...screenProps} />}
              </Suspense>
            </SettingsHeaderContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}
