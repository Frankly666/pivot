import { SearchGlyph } from '../../ui/primitives'
import type { MissionFilter } from './missionProjection'

const FILTER_ITEMS: readonly { id: MissionFilter; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'attention', label: '待拍板' },
  { id: 'running', label: '进行中' },
  { id: 'completed', label: '已完成' },
]

export function MissionToolbar({
  filter,
  counts,
  searchQuery,
  onSelectFilter,
  onSearchChange,
}: {
  readonly filter: MissionFilter
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly searchQuery: string
  readonly onSelectFilter: (next: MissionFilter) => void
  readonly onSearchChange: (q: string) => void
}) {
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
              <span>{counts[item.id]}</span>
            </button>
          ))}
        </div>
        <label className="mission-search">
          <SearchGlyph />
          <input
            type="search"
            value={searchQuery}
            placeholder="搜索任务或关键字…"
            onChange={(e) => onSearchChange(e.target.value)}
          />
        </label>
      </div>
    </div>
  )
}
