import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ChevronRight, Search, X } from 'lucide-react'
import { CraftSelect } from '../../ui/CraftSelect'
import type { SettingsEntry } from '../../registry/plugins'
import { preloadSettingsPane } from '../../registry/plugins'
import { settingsGroups, type SearchHit } from './settingsModalMeta'
import { useVerticalScrollFade, VerticalScrollCue } from '../../ui/overflowCraft'

export function SettingsModalTabs({ ordered, activeId, onClose, onOpenPane }: {
  readonly ordered: readonly SettingsEntry[]
  readonly activeId: string
  readonly onClose: () => void
  readonly onOpenPane: (id: string) => void
}) {
  const groups = useMemo(() => settingsGroups(ordered), [ordered])
  const [query, setQuery] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [activeResult, setActiveResult] = useState(0)
  const searchInput = useRef<HTMLInputElement>(null)
  const searchToggle = useRef<HTMLButtonElement>(null)
  const navRef = useRef<HTMLElement>(null)
  const searchIndex: SearchHit[] = useMemo(() => groups.flatMap(g => g.entries.map(e => ({ id: e.id, title: e.title, group: g.label }))), [groups])
  const results = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return [] as SearchHit[]
    return searchIndex.filter(hit => [hit.title, hit.group, hit.id, ordered.find(p => p.id === hit.id)?.keywords].some(part => part?.toLowerCase().includes(q)))
  }, [query, searchIndex, ordered])
  const navFade = useVerticalScrollFade(navRef, [groups.length, query, results.length])
  useEffect(() => { setActiveResult(0) }, [query])
  useEffect(() => { if (query) document.getElementById(`settings-hit-${activeResult}`)?.scrollIntoView({ block: 'nearest' }) }, [activeResult, query])
  function closeSearch() {
    setSearchOpen(false)
    setQuery('')
    searchToggle.current?.focus({ preventScroll: true })
  }
  function openResult(position: number) {
    const hit = results[position]
    if (!hit) return
    onOpenPane(hit.id)
    setQuery('')
  }
  return (
    <aside className="settings-page__nav p2-settings__nav" aria-label="设置" data-search-open={searchOpen}>
      <div className="settings-page__nav-head p2-settings__nav-head">
        <button type="button" className="settings-back p2-settings__back" aria-label="返回工作区" onClick={onClose}><ArrowLeft size={16} aria-hidden="true" /><span>返回工作区</span></button>
      </div>
      <div className="settings-page__mobile-nav p2-settings__mobile-nav">
        <label className="sr-only" htmlFor="settings-navigation">前往设置页面</label>
        <CraftSelect id="settings-navigation" className="settings-page__mobile-select" ariaLabel="前往设置页面" value={activeId} options={groups.flatMap(group => group.entries.map(entry => ({ value: entry.id, label: entry.title, group: group.label })))} onChange={onOpenPane} />
      </div>
      <button className="phone-settings-search" type="button" ref={searchToggle} aria-label={searchOpen ? '收起设置搜索' : '展开设置搜索'} aria-controls="settings-search" aria-expanded={searchOpen} onClick={() => {
        if (searchOpen) closeSearch()
        else { setSearchOpen(true); requestAnimationFrame(() => searchInput.current?.focus()) }
      }}>{searchOpen ? <X size={16} /> : <Search size={16} />}</button>
      <div className="p2-settings__search-wrap"><div className="settings-page__search p2-settings__search" id="settings-search">
        <Search aria-hidden="true" className="settings-page__search-icon" size={16} />
        <input ref={searchInput} type="search" value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => {
          if (event.nativeEvent.isComposing) return
          if (event.key === 'ArrowDown') { event.preventDefault(); setActiveResult(c => Math.min(c + 1, Math.max(results.length - 1, 0))) }
          else if (event.key === 'ArrowUp') { event.preventDefault(); setActiveResult(c => Math.max(c - 1, 0)) }
          else if (event.key === 'Enter') { event.preventDefault(); openResult(activeResult) }
          else if (event.key === 'Escape' && !query && searchOpen) { event.preventDefault(); closeSearch() }
          else if (event.key === 'Escape' && query) { event.preventDefault(); setQuery('') }
        }} placeholder="搜索设置" aria-label="搜索设置" role="combobox" aria-autocomplete="list" aria-expanded={Boolean(query)} aria-activedescendant={results[activeResult] ? `settings-hit-${activeResult}` : undefined} aria-controls={query ? 'settings-search-results' : undefined} className="settings-page__search-input" />
        {query ? <button type="button" className="settings-page__search-clear" aria-label="清除搜索" onClick={() => setQuery('')}><X size={16} aria-hidden="true" /></button> : null}
      </div></div>
      <nav ref={navFade.ref} className="settings-page__nav-scroll p2-settings__nav-scroll p2-scroll-fade-v" aria-label="设置" {...navFade.dataAttrs}>
        {query ? <div className="settings-page__search-results p2-settings__results">
          <p className="settings-page__search-status" role="status">{results.length > 0 ? `${results.length} 条结果` : '无匹配设置'}</p>
          {results.length > 0 ? <ul id="settings-search-results" role="listbox" aria-label="搜索设置">{results.map((hit, position) => <li role="none" key={hit.id}>
            <button type="button" role="option" id={`settings-hit-${position}`} tabIndex={-1} aria-selected={position === activeResult} className={`settings-page__search-hit${position === activeResult ? ' is-active' : ''}`} onClick={() => openResult(position)} onMouseMove={() => setActiveResult(position)}>
              <span className="settings-page__search-hit-title">{hit.title}</span><span className="settings-page__search-hit-path">{hit.group}</span><ChevronRight size={14} aria-hidden="true" className="p2-settings__hit-arrow" />
            </button>
          </li>)}</ul> : <div className="p2-settings__no-results"><p>没有找到与「{query.trim()}」匹配的设置。</p><button type="button" onClick={() => setQuery('')}>清除搜索</button></div>}
        </div> : groups.map(group => <section key={group.id} className="mc-settings-nav-group" aria-labelledby={`settings-group-${group.id}`}>
          <h2 id={`settings-group-${group.id}`} className="mc-settings-nav-group__title"><span>{group.label}</span></h2>
          <ul className="mc-settings-nav-group__list">{group.entries.map(entry => {
            const Icon = entry.icon
            const active = entry.id === activeId
            return <li key={entry.id}><button type="button" className={`settings-nav-item${active ? ' is-active' : ''}`} aria-current={active ? 'page' : undefined} onPointerEnter={() => preloadSettingsPane(entry.id)} onFocus={() => preloadSettingsPane(entry.id)} onClick={() => onOpenPane(entry.id)}><Icon size={16} aria-hidden="true" /><span>{entry.title}</span></button></li>
          })}</ul>
        </section>)}
      </nav>
      <VerticalScrollCue {...navFade} className="p2-settings__scroll-cue" />
    </aside>
  )
}
