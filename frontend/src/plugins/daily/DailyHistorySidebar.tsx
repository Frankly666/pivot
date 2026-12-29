import { useEffect, useRef, useState, type RefObject } from 'react'
import { Search, SquarePen, X } from 'lucide-react'
import type { Thread } from '../../contracts/daily'
import { OverflowText } from '../../ui/overflowCraft'
import { PluginState } from '../shared/PluginPage'
import { groupDailyThreads } from './DailyTurnView'

const THREAD_BATCH = 32

function pad2(value: number): string {
  return String(value).padStart(2, '0')
}

export function formatThreadTime(updatedAt: string, nowMs = Date.now()): string {
  const stamp = Date.parse(updatedAt)
  if (!Number.isFinite(stamp)) return ''
  const date = new Date(stamp)
  const now = new Date(nowMs)
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const startYesterday = startToday - 86_400_000
  if (stamp >= startYesterday) return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
  if (date.getFullYear() === now.getFullYear()) return `${pad2(date.getMonth() + 1)}/${pad2(date.getDate())}`
  return `${String(date.getFullYear()).slice(-2)}/${pad2(date.getMonth() + 1)}/${pad2(date.getDate())}`
}

export interface DailyHistorySidebarProps {
  readonly threads: readonly Thread[]
  readonly activeId: string
  readonly threadsReady: boolean
  readonly error: boolean
  readonly onReload: () => void
  readonly onSelect: (threadId: string) => void
  readonly onNew: () => void
  readonly scrollRef?: RefObject<HTMLDivElement | null>
  readonly onClose?: () => void
}

export function DailyHistorySidebar({
  threads,
  activeId,
  threadsReady,
  error,
  onReload,
  onSelect,
  onNew,
  scrollRef,
  onClose,
}: DailyHistorySidebarProps) {
  const [threadCount, setThreadCount] = useState(THREAD_BATCH)
  const [searchOpen, setSearchOpen] = useState(false)
  const [threadQuery, setThreadQuery] = useState('')
  const searchInputRef = useRef<HTMLInputElement>(null)
  const searchBtnRef = useRef<HTMLButtonElement>(null)

  const showSearch = searchOpen || threadQuery.length > 0
  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus({ preventScroll: true })
  }, [searchOpen])

  const selected = threads.find(t => t.id === activeId)
  const normalizedQuery = threadQuery.trim().toLowerCase()
  const filteredThreads = normalizedQuery
    ? threads.filter(t => t.title.toLowerCase().includes(normalizedQuery))
    : threads
  const shownThreads = filteredThreads.slice(0, threadCount)
  if (!normalizedQuery && selected && !shownThreads.includes(selected)) shownThreads.push(selected)
  const hiddenThreads = filteredThreads.length - shownThreads.length
  const nowMs = Date.now()

  const closeSearch = () => {
    setThreadQuery('')
    setSearchOpen(false)
    searchBtnRef.current?.focus({ preventScroll: true })
  }

  return (
    <aside className="daily-history" aria-label="历史对话">
      <div className="daily-history__top">
        <div className="daily-history__head">
          <h2>
            对话
            {threads.length > 0 && <span className="daily-history__count">{threads.length}</span>}
          </h2>
          <div className="daily-history__head-actions">
            {threads.length > 0 && (
              <button
                ref={searchBtnRef}
                type="button"
                className="daily-history__icon-btn"
                aria-label="搜索对话"
                aria-expanded={showSearch}
                aria-pressed={showSearch}
                title="搜索对话"
                onClick={() => {
                  if (showSearch) closeSearch()
                  else setSearchOpen(true)
                }}
              >
                <Search size={14} strokeWidth={1.7} aria-hidden />
              </button>
            )}
            {onClose && (
              <button
                type="button"
                className="daily-history__icon-btn daily-dismiss"
                aria-label="关闭历史对话"
                onClick={onClose}
              >
                <X size={15} strokeWidth={1.75} aria-hidden />
              </button>
            )}
          </div>
        </div>
        <button type="button" className="p2p-btn p2p-btn--ghost daily-new" onClick={onNew}>
          <SquarePen size={14} strokeWidth={1.7} aria-hidden />
          <span>新建对话</span>
        </button>
        {showSearch && (
          <label className="daily-search" aria-label="搜索历史对话">
            <Search size={13} aria-hidden />
            <input
              ref={searchInputRef}
              type="text"
              value={threadQuery}
              onChange={event => setThreadQuery(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Escape') {
                  event.preventDefault()
                  closeSearch()
                }
              }}
              placeholder="搜索对话…"
            />
            {threadQuery && (
              <button
                type="button"
                className="daily-search__clear"
                aria-label="清除搜索"
                onClick={() => {
                  setThreadQuery('')
                  searchInputRef.current?.focus({ preventScroll: true })
                }}
              >
                <X size={12} aria-hidden />
              </button>
            )}
          </label>
        )}
      </div>

      <div ref={scrollRef} className="daily-history__scroll">
        {error && (
          <PluginState
            variant="error"
            compact
            title="历史对话读取失败"
            description="请检查连接后重试。"
            onRetry={onReload}
            retryLabel="重试"
          />
        )}
        {!error && !threadsReady && <PluginState variant="loading" compact title="正在读取历史对话…" />}
        {!error && threadsReady && !threads.length && (
          <PluginState
            variant="empty"
            compact
            title="还没有历史对话"
            description="开始提问后，对话会保存在这里。"
          />
        )}
        {!error && threadsReady && threads.length > 0 && !filteredThreads.length && (
          <PluginState
            variant="empty"
            presentation="text"
            className="daily-history__empty"
            title="未找到匹配的对话"
          />
        )}
        {!error && threadsReady && groupDailyThreads(shownThreads, nowMs).map(group => (
          <div key={group.label} className="daily-history__group" data-group-label={group.label} role="group" aria-label={group.label}>
            <h3>{group.label}</h3>
            {group.items.map(t => {
              const stamp = formatThreadTime(t.updated_at, nowMs)
              return (
                <button
                  type="button"
                  className="daily-thread"
                  key={t.id}
                  data-time={stamp || undefined}
                  aria-current={t.id === activeId ? 'page' : undefined}
                  onClick={() => onSelect(t.id)}
                >
                  <OverflowText text={t.title} groupId="daily-threads" />
                </button>
              )
            })}
          </div>
        ))}
        {!error && threadsReady && hiddenThreads > 0 && (
          <button
            type="button"
            className="p2p-btn p2p-btn--ghost daily-more"
            data-older-threads
            onClick={() => setThreadCount(count => count + THREAD_BATCH)}
          >
            查看更多对话（还有 {hiddenThreads} 条）
          </button>
        )}
      </div>
    </aside>
  )
}
