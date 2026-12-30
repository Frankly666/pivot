import { useEffect, useRef, useState, type MouseEvent, type RefObject } from 'react'
import { Archive, ArchiveRestore, ChevronRight, MoreHorizontal, Pin, Search, SquarePen, X } from 'lucide-react'
import type { Thread, ThreadMetaPatch } from '../../contracts/daily'
import { OverflowText, useVerticalScrollFade, VerticalScrollCue } from '../../ui/overflowCraft'
import { pushStatusToast } from '../../ui/CraftToast'
import { CraftSkeleton } from '../../ui/CraftSkeleton'
import { triggerOptimisticShake } from '../../ui/waitingMotion'
import { PluginState } from '../shared/PluginPage'
import { groupDailyThreads } from './DailyTurnView'
import { DailyThreadMenu, type ThreadMenuAnchor } from './DailyThreadMenu'

const THREAD_BATCH = 32

function pad2(value: number): string { return String(value).padStart(2, '0') }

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
  readonly canManage?: boolean
  readonly onUpdateThread?: (threadId: string, patch: ThreadMetaPatch) => void | Promise<void>
  readonly onDeleteThread?: (threadId: string) => void
}

export function DailyHistorySidebar({
  threads, activeId, threadsReady, error, onReload, onSelect, onNew, scrollRef, onClose,
  canManage, onUpdateThread, onDeleteThread,
}: DailyHistorySidebarProps) {
  const [threadCount, setThreadCount] = useState(THREAD_BATCH)
  const [searchOpen, setSearchOpen] = useState(false)
  const [threadQuery, setThreadQuery] = useState('')
  const [archivedOpen, setArchivedOpen] = useState(false)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [menu, setMenu] = useState<{ thread: Thread; anchor: ThreadMenuAnchor; focusEl?: HTMLElement | null } | null>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const searchBtnRef = useRef<HTMLButtonElement>(null)
  const renameInputRef = useRef<HTMLInputElement>(null)
  const fallbackScrollRef = useRef<HTMLDivElement>(null); const rowRefs = useRef(new Map<string, HTMLDivElement>())
  const pendingRef = useRef(new Map<string, ThreadMetaPatch>()); const previousThreadsRef = useRef('')
  const manageable = Boolean(canManage ?? (onUpdateThread || onDeleteThread)); const showSearch = searchOpen || threadQuery.length > 0

  useEffect(() => { if (searchOpen) searchInputRef.current?.focus({ preventScroll: true }) }, [searchOpen])
  useEffect(() => {
    if (renamingId && renameInputRef.current) {
      renameInputRef.current.focus({ preventScroll: true })
      renameInputRef.current.select?.()
    }
  }, [renamingId])
  useEffect(() => {
    const signature = threads.map(thread => `${thread.id}:${thread.archived ? 'a' : ''}:${thread.pinned ? 'p' : ''}`).join('|')
    if (previousThreadsRef.current && previousThreadsRef.current !== signature) {
      const byId = new Map(threads.map(thread => [thread.id, thread]))
      pendingRef.current.forEach((patch, threadId) => {
        const current = byId.get(threadId)
        const matches = current && (patch.archived === undefined || current.archived === patch.archived) && (patch.pinned === undefined || current.pinned === patch.pinned)
        if (matches) pendingRef.current.delete(threadId)
        else { triggerOptimisticShake(rowRefs.current.get(threadId) ?? null); pendingRef.current.delete(threadId) }
      })
    }
    previousThreadsRef.current = signature
  }, [threads])

  const normalizedQuery = threadQuery.trim().toLowerCase()
  const filteredThreads = normalizedQuery ? threads.filter(t => t.title.toLowerCase().includes(normalizedQuery)) : threads; const activeTotal = threads.filter(t => !t.archived).length
  const pinnedThreads = filteredThreads.filter(t => !t.archived && t.pinned); const regularPool = filteredThreads.filter(t => !t.archived && !t.pinned)
  const selected = regularPool.find(t => t.id === activeId)
  const shownRegular = regularPool.slice(0, threadCount)
  if (!normalizedQuery && selected && !shownRegular.includes(selected)) shownRegular.push(selected)
  const hiddenThreads = regularPool.length - shownRegular.length
  const archivedThreads = filteredThreads.filter(t => t.archived)
  const showArchivedItems = archivedOpen || normalizedQuery.length > 0; const nowMs = Date.now()
  const scrollFade = useVerticalScrollFade(scrollRef ?? fallbackScrollRef, [threads.length, threadCount, normalizedQuery])

  const closeSearch = () => { setThreadQuery(''); setSearchOpen(false); searchBtnRef.current?.focus({ preventScroll: true }) }
  const startRename = (thread: Thread) => { setRenamingId(thread.id); setRenameDraft(thread.title) }
  const commitRename = (thread: Thread) => {
    const clean = renameDraft.trim()
    setRenamingId(null)
    if (clean && clean !== thread.title) updateThread(thread, { title: clean })
  }
  const openContextMenu = (event: MouseEvent<HTMLElement>, thread: Thread) => {
    if (!manageable) return
    event.preventDefault()
    setMenu({ thread, anchor: { left: event.clientX, right: event.clientX, top: event.clientY, bottom: event.clientY, width: 0, height: 0 }, focusEl: null })
  }
  const openButtonMenu = (event: MouseEvent<HTMLButtonElement>, thread: Thread) => {
    event.stopPropagation()
    const btn = event.currentTarget
    const rect = btn.getBoundingClientRect()
    setMenu({ thread, anchor: { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, width: rect.width, height: rect.height }, focusEl: btn })
  }

  const updateThread = (thread: Thread, patch: ThreadMetaPatch) => {
    if (!onUpdateThread) return
    pendingRef.current.set(thread.id, patch)
    try {
      const result = onUpdateThread(thread.id, patch)
      if (result && typeof (result as Promise<void>).then === 'function') {
        void (result as Promise<void>).catch(cause => {
          triggerOptimisticShake(rowRefs.current.get(thread.id) ?? null); pushStatusToast(cause instanceof Error ? cause.message : '操作失败，请重试', 'danger', 3200)
          pendingRef.current.delete(thread.id)
        })
      }
    } catch (cause) {
      triggerOptimisticShake(rowRefs.current.get(thread.id) ?? null); pushStatusToast(cause instanceof Error ? cause.message : '操作失败，请重试', 'danger', 3200)
      pendingRef.current.delete(thread.id)
    }
  }

  const renderRow = (t: Thread) => {
    const stamp = formatThreadTime(t.updated_at, nowMs)
    const isActive = t.id === activeId
    const isMenuOpen = menu?.thread.id === t.id
    if (renamingId === t.id) {
      return (
        <div key={t.id} className="daily-thread-row" data-renaming="true">
          <input
            ref={renameInputRef}
            type="text"
            className="daily-thread-rename"
            aria-label="重命名对话"
            maxLength={80}
            value={renameDraft}
            onChange={event => setRenameDraft(event.target.value)}
            onBlur={() => commitRename(t)}
            onKeyDown={event => {
              if (event.key === 'Enter') { event.preventDefault(); commitRename(t) }
              else if (event.key === 'Escape') { event.preventDefault(); setRenamingId(null) }
            }}
          />
        </div>
      )
    }
    return (
      <div
        key={t.id}
        ref={node => { if (node) rowRefs.current.set(t.id, node); else rowRefs.current.delete(t.id) }}
        className="daily-thread-row"
        data-active={isActive ? 'true' : undefined}
        data-menu-open={isMenuOpen ? 'true' : undefined}
        data-archived={t.archived ? 'true' : undefined}
        data-thread-id={t.id}
        onContextMenu={event => openContextMenu(event, t)}
      >
        <button
          type="button"
          className="daily-thread"
          data-time={stamp || undefined}
          aria-current={isActive ? 'page' : undefined}
          onClick={() => onSelect(t.id)}
        >
          {t.pinned && <Pin size={11} strokeWidth={1.8} className="daily-thread__pin" aria-hidden />}
          <OverflowText text={t.title} groupId="daily-threads" />
        </button>
        {manageable && (
          <div className="daily-thread__actions">
            {onUpdateThread && (
              <button
                type="button"
                className="daily-thread__action"
                aria-label={t.archived ? '取消归档' : '归档对话'}
                title={t.archived ? '取消归档' : '归档对话'}
                onClick={event => { event.stopPropagation(); updateThread(t, { archived: !t.archived }) }}
              >
                {t.archived ? <ArchiveRestore size={13} strokeWidth={1.7} aria-hidden /> : <Archive size={13} strokeWidth={1.7} aria-hidden />}
              </button>
            )}
            <button
              type="button"
              className="daily-thread__action"
              aria-label="更多操作"
              aria-haspopup="menu"
              aria-expanded={isMenuOpen}
              title="更多操作"
              onClick={event => openButtonMenu(event, t)}
            >
              <MoreHorizontal size={13} strokeWidth={1.8} aria-hidden />
            </button>
          </div>
        )}
      </div>
    )
  }

  return (
    <aside className="daily-history" aria-label="历史对话">
      <div className="daily-history__top">
        <div className="daily-history__head">
          <h2>对话{activeTotal > 0 && <span className="daily-history__count">{activeTotal}</span>}</h2>
          <div className="daily-history__head-actions">
            {threads.length > 0 && (
              <button ref={searchBtnRef} type="button" className="daily-history__icon-btn" aria-label="搜索对话"
                aria-expanded={showSearch} aria-pressed={showSearch} title="搜索对话"
                onClick={() => { if (showSearch) closeSearch(); else setSearchOpen(true) }}>
                <Search size={14} strokeWidth={1.7} aria-hidden />
              </button>
            )}
            {onClose && (
              <button type="button" className="daily-history__icon-btn daily-dismiss" aria-label="关闭历史对话" onClick={onClose}>
                <X size={15} strokeWidth={1.75} aria-hidden />
              </button>
            )}
          </div>
        </div>
        <button type="button" className="p2p-btn p2p-btn--ghost daily-new" onClick={onNew}>
          <SquarePen size={14} strokeWidth={1.7} aria-hidden /><span>新建对话</span>
        </button>
        {showSearch && (
          <label className="daily-search" aria-label="搜索历史对话">
            <Search size={13} aria-hidden />
            <input ref={searchInputRef} type="text" value={threadQuery} onChange={event => setThreadQuery(event.target.value)}
              onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); closeSearch() } }}
              placeholder="搜索对话…" />
            {threadQuery && (
              <button type="button" className="daily-search__clear" aria-label="清除搜索"
                onClick={() => { setThreadQuery(''); searchInputRef.current?.focus({ preventScroll: true }) }}>
                <X size={12} aria-hidden />
              </button>
            )}
          </label>
        )}
      </div>
      <div ref={scrollFade.ref} className="daily-history__scroll p2-scroll-fade-v" {...scrollFade.dataAttrs}>
        {error && <PluginState variant="error" compact title="历史对话读取失败" description="请检查连接后重试。" onRetry={onReload} retryLabel="重试" />}
        {!error && !threadsReady && <CraftSkeleton variant="rows" loading={!error && !threadsReady} count={5} />}
        {!error && threadsReady && !threads.length && <PluginState variant="empty" compact title="还没有历史对话" description="开始提问后，对话会保存在这里。" />}
        {!error && threadsReady && threads.length > 0 && !filteredThreads.length && (
          <PluginState variant="empty" presentation="text" className="daily-history__empty" title="未找到匹配的对话" />
        )}
        {!error && threadsReady && pinnedThreads.length > 0 && (
          <div className="daily-history__group" data-group-label="已置顶" role="group" aria-label="已置顶">
            <h3>已置顶</h3>{pinnedThreads.map(renderRow)}
          </div>
        )}
        {!error && threadsReady && groupDailyThreads(shownRegular, nowMs).map(group => (
          <div key={group.label} className="daily-history__group" data-group-label={group.label} role="group" aria-label={group.label}>
            <h3>{group.label}</h3>{group.items.map(renderRow)}
          </div>
        ))}
        {!error && threadsReady && hiddenThreads > 0 && (
          <button type="button" className="p2p-btn p2p-btn--ghost daily-more" data-older-threads
            onClick={() => setThreadCount(count => count + THREAD_BATCH)}>查看更多对话（还有 {hiddenThreads} 条）</button>
        )}
        {!error && threadsReady && archivedThreads.length > 0 && (
          <div className="daily-archived" data-archived-section="">
            <button type="button" className="daily-archived__toggle" aria-expanded={showArchivedItems}
              onClick={() => setArchivedOpen(v => !v)}>
              <Archive size={12} strokeWidth={1.7} aria-hidden />
              <span>已归档</span>
              <span className="daily-history__count">{archivedThreads.length}</span>
              <ChevronRight size={13} aria-hidden className={`daily-archived__caret${showArchivedItems ? ' is-open' : ''}`} />
            </button>
            {showArchivedItems && <div className="daily-archived__list">{archivedThreads.map(renderRow)}</div>}
          </div>
        )}
      </div>
      <VerticalScrollCue {...scrollFade} className="daily-history__scroll-cue" />
      {menu && (
        <DailyThreadMenu
          thread={menu.thread}
          anchor={menu.anchor}
          restoreFocusEl={menu.focusEl}
          onClose={() => setMenu(null)}
          onRename={() => startRename(menu.thread)}
          onTogglePin={() => updateThread(menu.thread, { pinned: !menu.thread.pinned })}
          onToggleArchive={() => updateThread(menu.thread, { archived: !menu.thread.archived })}
          onDelete={() => onDeleteThread?.(menu.thread.id)}
        />
      )}
    </aside>
  )
}
