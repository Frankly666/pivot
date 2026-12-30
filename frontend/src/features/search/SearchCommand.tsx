/* SA-42 · D rework: Multica ⌘K command palette, re-copied (shape only) from
 * /workspace/multica/packages/views/search/search-command.tsx:
 *   SearchCommand → Dialog open={open} → DialogContent top-[20%] translate-y-0
 *   overflow-hidden rounded-xl! p-0 sm:max-w-[640px]! showCloseButton={false}
 *   PaletteFrame → CommandPrimitive (flex size-full flex-col rounded-xl)
 *     input row: flex items-center gap-2 border-b px-4 py-3 + SearchIcon size-4
 *       + CommandPrimitive.Input (autoFocus, transparent, text-body) + ESC keycaps
 *     CommandPrimitive.List: max-h-[min(440px,55vh)] overflow-y-auto py-1
 *   PaletteBody: single ESC closes on the capture phase.
 * Pivot's kernel supplies the model: the existing searchQuery/onSearchChange contract
 * (buildMissionProjection filtering still keys off it) plus the mission projection's
 * rows. No Tailwind/shadcn/cmdk stack: the vendor recipes are plain CSS in
 * multica-shell.css using the existing --ds-* tokens.
 */
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { ChevronRight, Search, SearchX, X } from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { buildMissionProjection } from '../mission/missionProjection'
import { useSearchSurface } from '../../ui/usePopupMotion'
import { useResultMotion } from './useResultMotion'
import { useBodyFlag } from '../../ui/surfaceState'
import './SearchCommand.css'

export interface SearchCommandProps {
  readonly open: boolean
  readonly query: string
  readonly onQueryChange: (query: string) => void
  readonly onClose: () => void
  readonly items: readonly WorkItemDto[]
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly returnFocus?: () => HTMLElement | null
  readonly onAfterClose?: () => void
}

export interface SearchGroup {
  readonly key: string
  readonly title: string
  readonly items: readonly WorkItemDto[]
}

/** Search rows are the projection's matched tasks grouped by board status. */
export function searchGroups(items: readonly WorkItemDto[], query: string): readonly SearchGroup[] {
  const projection = buildMissionProjection(items, 'all', query)
  const seen = new Set<string>()
  return projection.sections
    .filter((section) => section.id !== 'todo')
    .map((section) => ({
      key: section.id,
      title: section.title,
      items: section.items.filter((row) => (seen.has(row.id) ? false : (seen.add(row.id), true))),
    }))
    .filter((group) => group.items.length > 0)
}

/** Flat matched rows, preserving group order. */
export function searchRows(items: readonly WorkItemDto[], query: string): readonly WorkItemDto[] {
  return searchGroups(items, query).flatMap((group) => group.items)
}

function isImeEvent(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229
}

export function SearchCommand({ open, query, onQueryChange, onClose, items, onOpenDetail, returnFocus, onAfterClose }: SearchCommandProps) {
  useBodyFlag('modalOpen', open)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const paletteRef = useSearchSurface(open,returnFocus)
  const capture = useResultMotion(listRef,query,open)
  const selectedResult = useRef(false)
  const initialQuery = useRef(query)
  const queryRef = useRef(query)
  const onQueryChangeRef = useRef(onQueryChange)
  queryRef.current = query
  onQueryChangeRef.current = onQueryChange
  const baseId = useId().replace(/[^a-zA-Z0-9_-]/g, '')
  const listId = `mc-search-list-${baseId}`
  const groups = useMemo(() => searchGroups(items, query), [items, query])
  const rows = useMemo(() => groups.flatMap((group) => group.items), [groups])
  const [activeIndex, setActiveIndex] = useState(0)
  const active = rows.length === 0 ? -1 : Math.min(Math.max(activeIndex, 0), rows.length - 1)
  const activeRow = active >= 0 ? rows[active] : undefined
  const optionId = (index: number) => `${listId}-option-${index}`

  useEffect(() => {
    if (!open) return
    selectedResult.current = false
    initialQuery.current = queryRef.current
    setActiveIndex(0)
    // Single ESC closes on the capture phase, before dialog handlers; ignore IME.
    const handleEsc = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || isImeEvent(event)) return
      event.preventDefault()
      event.stopPropagation()
      if (!selectedResult.current && queryRef.current !== initialQuery.current) {
        onQueryChangeRef.current(initialQuery.current)
      }
      onClose()
    }
    document.addEventListener('keydown', handleEsc, true)
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const frame = requestAnimationFrame(() => inputRef.current?.focus({ preventScroll: true }))
    return () => {
      document.removeEventListener('keydown', handleEsc, true)
      cancelAnimationFrame(frame)
      const activeElement = document.activeElement
      if (!selectedResult.current && (!activeElement || activeElement === document.body)) {
        const trigger = origin?.getClientRects().length && !origin.closest('[inert]') ? origin : returnFocus?.()
        trigger?.focus({ preventScroll: true })
      }
      onAfterClose?.()
    }
  }, [open, onClose, returnFocus, onAfterClose])

  useEffect(() => {
    if (!open || active < 0) return
    const option = listRef.current?.querySelector<HTMLElement>(`[data-search-index="${active}"]`)
    if (option && typeof option.scrollIntoView === 'function') option.scrollIntoView({ block: 'nearest' })
  }, [open, active])

  if (!open) return null

  const choose = (row: WorkItemDto) => {
    selectedResult.current = true
    onOpenDetail(row)
    onClose()
  }

  const clearQuery = () => {
    capture()
    onQueryChange('')
    setActiveIndex(0)
    inputRef.current?.focus({ preventScroll: true })
  }

  const moveActive = (next: number) => {
    if (rows.length === 0) return
    setActiveIndex((next + rows.length) % rows.length)
  }

  const onInputKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (isImeEvent(event.nativeEvent) || event.altKey || event.ctrlKey || event.metaKey) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      moveActive(active + 1)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      moveActive(active <= 0 ? rows.length - 1 : active - 1)
    } else if (event.key === 'Enter' && active >= 0) {
      event.preventDefault()
      choose(rows[active]!)
    }
  }

  let cursor = 0
  const renderedGroups = groups.map((group) => {
    const start = cursor
    cursor += group.items.length
    return { group, start }
  })

  return (
    <div className="mc-search__overlay" data-mc="search-command" onPointerDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <div ref={paletteRef} className="mc-search" data-search-palette="" onKeyDown={keepDialogFocus} role="dialog" aria-modal="true" aria-label="搜索">
        <div className="mc-search__frame" data-mc="command-palette">
          <div className="mc-search__input-row">
            <Search size={16} className="mc-search__input-icon" aria-hidden="true" />
            <input
              ref={inputRef}
              className="mc-search__input"
              data-search-input=""
              type="search"
              value={query}
              placeholder="搜索任务…"
              aria-label="搜索任务"
              role="combobox"
              aria-expanded={rows.length > 0}
              aria-controls={rows.length > 0 ? listId : undefined}
              aria-autocomplete="list"
              aria-activedescendant={activeRow ? optionId(active) : undefined}
              onChange={(event) => { capture(); onQueryChange(event.target.value); setActiveIndex(0) }}
              onKeyDown={onInputKeyDown}
            />
            {query && <button type="button" className="mc-search__icon-button" aria-label="清空搜索"
              onClick={clearQuery}><X size={16} aria-hidden="true" /></button>}
            <button type="button" className="mc-search__close" aria-label="关闭搜索" onClick={onClose}>关闭</button>
            <kbd className="mc-search__esc" aria-hidden="true">esc</kbd>
          </div>
          {rows.length === 0 ? (
            <div className="mc-search__empty">
              <SearchX size={20} aria-hidden="true" />
              <p className="mc-search__empty-title">没有匹配的任务</p>
              <p className="mc-search__empty-hint">{query.trim() ? '换个关键词，或清空搜索查看全部任务。' : '暂无任务，派发后会出现在这里。'}</p>
              {query && <button type="button" className="mc-search__empty-action" onClick={clearQuery}>清空并查看全部</button>}
            </div>
          ) : (
            <div ref={listRef} id={listId} className="mc-search__list" role="listbox" aria-label="搜索结果">
              {renderedGroups.map(({ group, start }) => (
                <div key={group.key} className="mc-search__group" role="group" aria-labelledby={`${listId}-group-${group.key}`}>
                  <div className="mc-search__group-head" id={`${listId}-group-${group.key}`}>
                    <span>{group.title}</span>
                    <span className="mc-search__group-count">{group.items.length}</span>
                  </div>
                  {group.items.map((row, index) => {
                    const flatIndex = start + index
                    const selected = flatIndex === active
                    return (
                      <button
                        type="button"
                        key={row.id}
                        id={optionId(flatIndex)}
                        role="option"
                        tabIndex={-1}
                        aria-selected={selected}
                        className="mc-search__row"
                        data-search-result-id={row.id}
                        data-search-index={flatIndex}
                        data-search-result-state={row.state}
                        onMouseMove={() => { if (!selected) setActiveIndex(flatIndex) }}
                        onClick={() => choose(row)}
                      >
                        {/* No identifier column: `row.id` is the kernel task id (tsk_…), not a
                         * product number, and is still on the row as data-search-result-id. */}
                        <span className="mc-search__row-dot" aria-hidden="true" />
                        <span className="mc-search__row-label">{row.goal}</span>
                        {row.plugin ? <span className="mc-search__row-meta">{row.plugin}</span> : null}
                        <ChevronRight size={14} className="mc-search__row-enter" aria-hidden="true" />
                      </button>
                    )
                  })}
                </div>
              ))}
            </div>
          )}
          <div className="mc-search__footer">
            <span className="mc-search__hint" aria-hidden="true">↑↓ 选择 · ↵ 打开 · esc 关闭</span>
            <span className="mc-search__count" role="status" aria-live="polite" aria-atomic="true">
              {rows.length > 0 ? `共 ${rows.length} 项任务` : '没有匹配的任务'}
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}
