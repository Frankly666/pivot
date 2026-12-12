/** Full workspace navigation follows Orca SettingsSidebar and SettingsHeader. */
import { Suspense, useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Bot, ChevronDown, Palette, RefreshCw, Search, ShieldCheck, X } from 'lucide-react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { composerModelView, selectedModel } from '../mission/composerModels'
import { friendlyModelLabel } from './ExecutorAgentIcon'
import { SettingsCard, SettingsHeaderContext, SettingsRow, SettingsSection } from './settingsChrome'

const PANE_ICONS: Readonly<Record<string, typeof Palette>> = {
  appearance: Palette,
  executors: Bot,
  safety: ShieldCheck,
}

const NAV_GROUPS: ReadonlyArray<{ readonly id: string; readonly label: string; readonly paneIds: readonly string[] }> = [
  { id: 'personal', label: '个人', paneIds: ['appearance', 'safety'] },
  { id: 'workspace', label: '工作台', paneIds: ['executors'] },
]

type SearchHit = { readonly id: string; readonly title: string; readonly group: string }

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
    <SettingsSection
      title="主脑对话"
      description="负责拆解需求、直接回复与向后台派发任务。"
      anchor="main-brain-model"
      action={
        <button type="button" className="agent-header-btn" aria-label="刷新模型目录" title="刷新模型目录" onClick={() => void update()} disabled={busy}>
          <RefreshCw size={13} className={busy ? 'animate-spin' : undefined} />
          <span>{busy ? '刷新中…' : '刷新目录'}</span>
        </button>
      }
    >
      <SettingsCard>
        <SettingsRow label="主脑模型" description={notice || catalog.notice || '选择后将在下一回合生效。'} anchor="model">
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
              {model && !options.includes(model) ? <option value={model}>{friendlyModelLabel(model) === '自定义模型' ? model : `${friendlyModelLabel(model)} (${model})`}</option> : null}
              {options.map((id) => {
                const label = friendlyModelLabel(id)
                return <option key={id} value={id}>{label === '自定义模型' ? id : `${label} (${id})`}</option>
              })}
            </select>
            <ChevronDown size={15} aria-hidden="true" className="mc-settings-model__chevron" />
          </label>
        </SettingsRow>
      </SettingsCard>
    </SettingsSection>
  )
}

export default function SettingsPage({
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
  const [scrolled, setScrolled] = useState(false)

  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
    setScrolled(false)
  }, [activeId, onPaneChange])
  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing && !(event.target instanceof HTMLSelectElement)) onClose()
    }
    document.addEventListener('keydown', handleKey)
    return () => document.removeEventListener('keydown', handleKey)
  }, [onClose])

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
    const keywords: Record<string, string> = {
      executors: 'agent 节点 思考 并发 超时 主脑 模型 工作机 claude code codex cursor pi',
      appearance: '显示 字体 深色 浅色 主题 颜色',
      safety: '暂停 偏好 记忆',
    }
    return searchIndex.filter((hit) => [hit.title, hit.group, hit.id, keywords[hit.id]].some((part) => part?.toLowerCase().includes(q)))
  }, [query, searchIndex])

  useEffect(() => { setActiveResult(0) }, [query])

  const openResult = (position: number) => {
    const hit = results[position]
    if (!hit) return
    openPane(hit.id)
    setQuery('')
  }

  return (
    <div
      className="settings-page"
      data-mc="settings"
      role="region"
      aria-label="设置"
    >
      <aside className="settings-page__nav" aria-label="设置">
        <div className="settings-page__nav-head">
          <button type="button" className="settings-back" onClick={onClose}>
            <ArrowLeft size={16} />返回工作区
          </button>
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

      <div className="settings-page__main">
        <header className="settings-page__head" data-scrolled={scrolled}>
          <nav aria-label="设置路径" className="prefs-path">
            <span>设置</span><span aria-hidden="true">/</span>
            <span>{groups.find((g) => g.entries.some((e) => e.id === activeId))?.label}</span>
            <span aria-hidden="true">/</span><strong aria-current="page">{current?.title}</strong>
          </nav>
        </header>
        <div key={activeId} className="settings-page__content" onScroll={(e) => setScrolled(e.currentTarget.scrollTop > 1)}>
          <div className="settings-page__content-inner">
            <h1>{current?.title}</h1>
            {current?.id === 'executors' && (
              <p className="settings-page__subtitle">配置主脑模型、后台执行器档案与执行节点接入。</p>
            )}
            <SettingsHeaderContext.Provider value={true}>
              {current?.id === 'executors' && (
                <div className="brain-settings">
                  <MainBrainModelRow view={view} dispatch={dispatch} />
                </div>
              )}
              <Suspense fallback={<p role="status" className="settings-page__loading">加载中…</p>}>
                {Pane && <Pane view={view} dispatch={dispatch} {...screenProps} />}
              </Suspense>
            </SettingsHeaderContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}
