/** SA-23 · board-subbar: read-only count capsules (left) + search (right), wall-aligned.
 * Not the old content-area toolbar (.tools / aria-label="内容区工具").
 */
import { useEffect, useRef } from 'react'
import { Search } from 'lucide-react'
import type { MissionFilter } from '../../lib/missionCounts'
import { endedColumnCount } from '../../lib/missionCounts'

export interface BoardSubbarProps {
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly searchQuery: string
  readonly onSearchChange: (query: string) => void
}

export function BoardSubbar({ counts, searchQuery, onSearchChange }: BoardSubbarProps) {
  const searchRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        if ((document as Document).querySelector?.('[aria-modal="true"]')) return
        event.preventDefault()
        searchRef.current?.focus()
      }
      if (event.key === 'Escape' && document.activeElement === searchRef.current) {
        onSearchChange('')
        searchRef.current?.blur()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onSearchChange])

  const capsules: readonly { readonly id: string; readonly label: string; readonly count: number }[] = [
    { id: 'all', label: '全部', count: counts.all },
    { id: 'attention', label: '待你处理', count: counts.attention },
    { id: 'running', label: '进行中', count: counts.running },
    { id: 'archived', label: '已归档', count: endedColumnCount(counts.completed, counts.archived) },
  ]

  return (
    <div className="board-subbar" data-board-subbar>
      <div className="board-subbar__filters" aria-label="任务计数">
        {capsules.map((capsule) => (
          <span key={capsule.id} className="board-subbar__filter" data-filter={capsule.id}>
            <span>{capsule.label}</span>
            <span className="board-subbar__filter-count">{capsule.count}</span>
          </span>
        ))}
      </div>
      <label className="board-subbar__search">
        <Search size={14} aria-hidden="true" />
        <input
          ref={searchRef}
          type="search"
          value={searchQuery}
          placeholder="搜索任务…"
          aria-label="搜索任务"
          onChange={(event) => onSearchChange(event.target.value)}
        />
        <kbd className="board-subbar__search-kbd">⌘K</kbd>
      </label>
    </div>
  )
}
