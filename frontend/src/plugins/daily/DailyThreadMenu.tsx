import { createPortal } from 'react-dom'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Archive, ArchiveRestore, Pencil, Pin, PinOff, Trash2 } from 'lucide-react'
import type { Thread } from '../../contracts/daily'
import { computeFloatingPosition, listenOutsideScrollDismiss } from '../../ui/floatingCollision'

export interface ThreadMenuAnchor {
  readonly left: number
  readonly right: number
  readonly top: number
  readonly bottom: number
  readonly width: number
  readonly height: number
}

export interface DailyThreadMenuProps {
  readonly thread: Thread
  readonly anchor: ThreadMenuAnchor
  readonly restoreFocusEl?: HTMLElement | null
  readonly onClose: () => void
  readonly onRename: () => void
  readonly onTogglePin: () => void
  readonly onToggleArchive: () => void
  readonly onDelete: () => void
}

export function DailyThreadMenu({
  thread,
  anchor,
  restoreFocusEl,
  onClose,
  onRename,
  onTogglePin,
  onToggleArchive,
  onDelete,
}: DailyThreadMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [placement, setPlacement] = useState<{ left: number; top: number; originX: string; originY: string } | null>(null)

  useLayoutEffect(() => {
    const placed = computeFloatingPosition({
      trigger: anchor,
      floating: { width: 172, height: 176 },
      viewport: { width: window.innerWidth, height: window.innerHeight },
      placement: 'bottom-start',
      inset: 12,
      gap: 6,
    })
    setPlacement({ left: placed.left, top: placed.top, originX: placed.originX, originY: placed.originY })
  }, [anchor])

  useEffect(() => {
    const onPointer = (event: Event) => {
      if (!menuRef.current?.contains(event.target as Node)) onClose()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        onClose()
        restoreFocusEl?.focus({ preventScroll: true })
      }
    }
    const stopScroll = listenOutsideScrollDismiss(menuRef.current, onClose, restoreFocusEl ?? null)
    document.addEventListener('pointerdown', onPointer, true)
    document.addEventListener('keydown', onKey, true)
    return () => {
      stopScroll()
      document.removeEventListener('pointerdown', onPointer, true)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [onClose, restoreFocusEl])

  const menu = (
    <div
      ref={menuRef}
      className="daily-thread-menu"
      role="menu"
      aria-label={`操作对话：${thread.title}`}
      data-daily-thread-menu={thread.id}
      style={{
        position: 'fixed',
        left: placement?.left ?? anchor.left,
        top: placement?.top ?? anchor.bottom,
        transformOrigin: placement ? `${placement.originX} ${placement.originY}` : 'top left',
      }}
    >
      <button type="button" role="menuitem" className="daily-thread-menu__item" onClick={() => { onClose(); onRename() }}>
        <Pencil size={13} strokeWidth={1.7} aria-hidden />
        <span>重命名</span>
      </button>
      {!thread.archived && (
        <button type="button" role="menuitem" className="daily-thread-menu__item" onClick={() => { onClose(); onTogglePin() }}>
          {thread.pinned ? <PinOff size={13} strokeWidth={1.7} aria-hidden /> : <Pin size={13} strokeWidth={1.7} aria-hidden />}
          <span>{thread.pinned ? '取消置顶' : '置顶对话'}</span>
        </button>
      )}
      <button type="button" role="menuitem" className="daily-thread-menu__item" onClick={() => { onClose(); onToggleArchive() }}>
        {thread.archived ? <ArchiveRestore size={13} strokeWidth={1.7} aria-hidden /> : <Archive size={13} strokeWidth={1.7} aria-hidden />}
        <span>{thread.archived ? '取消归档' : '归档对话'}</span>
      </button>
      <div className="daily-thread-menu__sep" role="separator" />
      <button
        type="button"
        role="menuitem"
        className={`daily-thread-menu__item is-danger${confirmDelete ? ' is-confirm' : ''}`}
        data-confirm-delete={confirmDelete ? 'true' : undefined}
        onClick={() => {
          if (!confirmDelete) { setConfirmDelete(true); return }
          onClose()
          onDelete()
        }}
      >
        <Trash2 size={13} strokeWidth={1.7} aria-hidden />
        <span>{confirmDelete ? '确认删除？' : '删除对话'}</span>
      </button>
    </div>
  )

  return typeof document !== 'undefined' && document.body && import.meta.env.MODE !== 'test'
    ? createPortal(menu, document.body)
    : menu
}
