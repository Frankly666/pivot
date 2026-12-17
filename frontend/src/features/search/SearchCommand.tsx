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
import { useEffect, useMemo, useRef } from 'react'
import { Search, X } from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { buildMissionProjection } from '../mission/missionProjection'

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

/** Search rows are the projection's matched tasks (id / goal / plugin / result). */
export function searchRows(items: readonly WorkItemDto[], query: string): readonly WorkItemDto[] {
  const projection = buildMissionProjection(items, 'all', query)
  const rows = [...projection.sections.flatMap((section) => section.items), ...projection.history.completed, ...projection.history.archived]
  const seen = new Set<string>()
  return rows.filter((row) => (seen.has(row.id) ? false : (seen.add(row.id), true)))
}

export function SearchCommand({ open, query, onQueryChange, onClose, items, onOpenDetail, returnFocus, onAfterClose }: SearchCommandProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const selectedResult = useRef(false)
  const rows = useMemo(() => searchRows(items, query), [items, query])

  useEffect(() => {
    if (!open) return
    // Multica PaletteBody: single ESC closes on the capture phase, before dialog handlers.
    const handleEsc = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.isComposing) { event.preventDefault(); event.stopPropagation(); onClose() }
    }
    document.addEventListener('keydown', handleEsc, true)
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : null
    selectedResult.current = false
    const frame = requestAnimationFrame(() => inputRef.current?.focus())
    return () => {
      document.removeEventListener('keydown', handleEsc, true)
      cancelAnimationFrame(frame)
      if (!selectedResult.current && document.activeElement === document.body) {
        const trigger = origin?.getClientRects().length && !origin.closest('[inert]') ? origin : returnFocus?.()
        trigger?.focus({ preventScroll: true })
      }
      onAfterClose?.()
    }
  }, [open, onClose, returnFocus, onAfterClose])

  if (!open) return null
  return (
    <div className="mc-search__overlay" data-mc="search-command" onPointerDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <div className="mc-search" onKeyDown={keepDialogFocus} role="dialog" aria-modal="true" aria-label="搜索">
        <div className="mc-search__frame" data-mc="command-palette">
          <div className="mc-search__input-row">
            <Search size={16} className="mc-search__input-icon" aria-hidden="true" />
            <input
              ref={inputRef}
              className="mc-search__input"
              type="search"
              value={query}
              placeholder="搜索任务…"
              aria-label="搜索任务"
              onChange={(event) => onQueryChange(event.target.value)}
            />
            {query && <button type="button" className="mobile-board-control" aria-label="清空搜索"
              onClick={() => { onQueryChange(''); inputRef.current?.focus() }}><X size={18} /></button>}
            <button type="button" className="mobile-board-control" aria-label="关闭搜索" onClick={onClose}>关闭</button>
            <kbd className="mc-search__esc">esc</kbd>
          </div>
          <div className="mc-search__list" role="listbox" aria-label="搜索结果">
            {rows.length === 0 ? <p className="mc-search__empty">没有匹配的任务</p> : rows.map((row) => (
              <button
                type="button"
                key={row.id}
                role="option"
                aria-selected="false"
                className="mc-search__row"
                data-search-result-id={row.id}
                onClick={() => { selectedResult.current = true; onOpenDetail(row); onClose() }}
              >
                {/* No identifier column: `row.id` is the kernel task id (tsk_…), not a
                 * product number, and is still on the row as data-search-result-id. */}
                <span className="mc-search__row-label">{row.goal}</span>
                {row.plugin ? <span className="mc-search__row-meta">{row.plugin}</span> : null}
              </button>
            ))}
          </div>
          <div className="mc-search__footer"><span>↑↓ 选择 · ↵ 打开 · esc 关闭</span><span>{rows.length} 项任务</span></div>
        </div>
      </div>
    </div>
  )
}
