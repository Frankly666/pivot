import { useEffect, useRef, type RefObject } from 'react'
import { SearchGlyph } from '../../ui/primitives'
import type { MissionFilter } from './missionProjection'

const FILTER_ITEMS: readonly { id: MissionFilter; label: string }[] = [
  { id: 'all', label: '全部活跃' },
  { id: 'attention', label: '待你拍板' },
  { id: 'running', label: '进行中' },
  { id: 'completed', label: '最近完成' },
]

export function MissionToolbar({
  filter,
  counts,
  searchQuery,
  onSelectFilter,
  onSearchChange,
  scratchpadControl: onToggleScratchpad,
  scratchpadOpen,
  scratchpadToggleRef,
}: {
  readonly filter: MissionFilter
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly searchQuery: string
  readonly onSelectFilter: (next: MissionFilter) => void
  readonly onSearchChange: (q: string) => void
  readonly scratchpadControl: () => void
  readonly scratchpadOpen: boolean
  readonly scratchpadToggleRef: RefObject<HTMLButtonElement | null>
}) {
  const searchRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('[aria-modal="true"]')) return
        event.preventDefault()
        searchRef.current?.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [])
  return (
    <div className="mission-toolbar-shell">
      <div className="mission-toolbar">
        <div className="mission-filters" role="tablist" aria-label="按状态筛选">
          {FILTER_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={filter === item.id}
              className={`mission-filter-pill ${filter === item.id ? 'is-active' : ''}`}
              onClick={() => onSelectFilter(item.id)}
            >
              <span>{item.label}</span>
              <span className="mission-filter-pill__count">{counts[item.id]}</span>
            </button>
          ))}
        </div>
        <div className="mission-toolbar__right">
          <label className="mission-search">
            <SearchGlyph />
            <input
              ref={searchRef}
              type="search"
              value={searchQuery}
              placeholder="搜索任务或关键字… (⌘K)"
              aria-label="搜索任务"
              onChange={(e) => onSearchChange(e.target.value)}
            />
          </label>
          <button ref={scratchpadToggleRef} type="button" className={`mission-scratchpad-toggle ${scratchpadOpen ? 'is-active' : ''}`} aria-label="打开便签" aria-expanded={scratchpadOpen} onClick={onToggleScratchpad}>
            <span aria-hidden="true">✎</span><span>便签</span>
          </button>
        </div>
      </div>
    </div>
  )
}
