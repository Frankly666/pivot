import { useLayoutEffect, useState } from 'react'
import './historyWindow.css'

const PAGE_SIZE = 32

interface HistoryOptions<T> {
  scope: string
  id: (row: T) => string
  initial?: number
  follow?: boolean
  restoreStart?: number
  target?: string | null
}

/** Page the final display rows, after sorting, grouping and filtering. Pin the
 * first row by identity while reading so an append cannot evict a visible row. */
export function useHistoryWindow<T>(rows: readonly T[], {
  scope, id, initial = PAGE_SIZE, follow = false, restoreStart, target,
}: HistoryOptions<T>) {
  const recent = Math.max(0, rows.length - initial)
  const [page, setPage] = useState<{ scope: string; first?: string; expanded: boolean }>({ scope, expanded: false })
  const current = page.scope === scope ? page : undefined
  const expanded = current?.expanded ?? false
  const pinned = !follow || expanded
  const first = pinned && current?.first !== undefined ? rows.findIndex(row => id(row) === current.first) : -1
  const fallback = pinned && !current?.first && restoreStart != null ? Math.min(restoreStart, recent) : recent
  let start = first < 0 ? fallback : Math.min(first, recent)
  if (target && start) {
    const index = rows.findIndex(row => id(row) === target)
    if (index >= 0) start = Math.min(start, index)
  }
  const firstId = pinned && rows.length >= initial ? id(rows[start]!) : undefined
  useLayoutEffect(() => {
    if (current?.first !== firstId || !current) setPage({ scope, first: firstId, expanded: expanded && !!firstId })
  }, [current, firstId, expanded, scope])

  const count = Math.min(PAGE_SIZE, start)
  function older() {
    if (count) setPage({ scope, first: id(rows[start - count]!), expanded: true })
  }
  function reset() { setPage({ scope, expanded: false }) }

  return { shown: start ? rows.slice(start) : rows, start, count, older, reset, expanded }
}

export function EarlierRows({ history, noun, children, onOlder }: {
  history: { start: number; count: number; older: () => void }
  noun: string
  children?: React.ReactNode
  onOlder?: () => void
}) {
  if (!history.count) return null
  return (
    <button type="button" className="history-earlier" data-history-earlier={noun} onClick={() => {
      onOlder?.()
      history.older()
    }}>
      {children ?? `查看更早的 ${history.count} 条${noun}`}
      {history.start > history.count && <span>共 {history.start} 条未显示</span>}
    </button>
  )
}
