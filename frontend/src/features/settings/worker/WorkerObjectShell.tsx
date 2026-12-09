/** Multica ObjectPage shell: BreadcrumbHeader + ResizablePanelGroup + PanelRight (object-page.tsx). */
import { useCallback, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { ChevronRight, PanelRight } from 'lucide-react'

interface Props {
  readonly leaf: ReactNode
  readonly onBack: () => void
  readonly backLabel?: string
  readonly actions?: ReactNode
  readonly panel: ReactNode
  readonly children: ReactNode
  readonly 'aria-label'?: string
}

const SIDEBAR_DEFAULT = 300
const SIDEBAR_MIN = 260
const SIDEBAR_MAX = 420

/**
 * Desktop ObjectPage layout from Multica `object-page.tsx`:
 * header (breadcrumb + PanelRight) then ResizablePanelGroup
 * (content | handle | sidebar). Sidebar collapses via PanelRight.
 */
export default function WorkerObjectShell({
  leaf, onBack, backLabel = 'worker', actions, panel, children, 'aria-label': ariaLabel,
}: Props) {
  const [open, setOpen] = useState(true)
  const [sidebarWidth, setSidebarWidth] = useState(SIDEBAR_DEFAULT)
  const dragRef = useRef<{ startX: number; startW: number } | null>(null)

  const toggle = useCallback(() => setOpen((v) => !v), [])

  const onHandlePointerDown = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const target = event.currentTarget
    target.setPointerCapture(event.pointerId)
    dragRef.current = { startX: event.clientX, startW: sidebarWidth }
    target.setAttribute('data-separator', 'active')
  }, [sidebarWidth])

  const onHandlePointerMove = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (!drag) return
    const next = Math.min(SIDEBAR_MAX, Math.max(SIDEBAR_MIN, drag.startW + (drag.startX - event.clientX)))
    setSidebarWidth(next)
  }, [])

  const onHandlePointerUp = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    dragRef.current = null
    event.currentTarget.removeAttribute('data-separator')
    try { event.currentTarget.releasePointerCapture(event.pointerId) } catch { /* ignore */ }
  }, [])

  return (
    <div
      className="worker-object-page settings-exec-layout__detail"
      data-mc="object-page"
      data-type="worker"
      aria-label={ariaLabel}
    >
      <div className="worker-breadcrumb">
        <button type="button" className="worker-breadcrumb__link" onClick={onBack}>{backLabel}</button>
        <ChevronRight className="worker-breadcrumb__chevron" aria-hidden="true" />
        <span className="worker-breadcrumb__leaf">{leaf}</span>
        <div className="worker-breadcrumb__actions">
          {actions}
          <button
            type="button"
            className={`worker-icon-btn${open ? ' is-on' : ''}`}
            aria-label="切换属性栏"
            aria-pressed={open}
            data-mc="panel-right"
            onClick={toggle}
          >
            <PanelRight size={16} aria-hidden="true" />
          </button>
        </div>
      </div>

      <div
        className="worker-resizable"
        data-slot="resizable-panel-group"
        data-panel-group=""
        data-orientation="horizontal"
      >
        <div
          className="worker-resizable__content"
          data-slot="resizable-panel"
          data-panel=""
          id="content"
        >
          <div className="worker-object-page__body worker-page-body">{children}</div>
        </div>

        {open ? (
          <>
            <div
              className="worker-resizable__handle"
              data-slot="resizable-handle"
              data-separator=""
              role="separator"
              aria-orientation="vertical"
              aria-label="调整属性栏宽度"
              onPointerDown={onHandlePointerDown}
              onPointerMove={onHandlePointerMove}
              onPointerUp={onHandlePointerUp}
              onPointerCancel={onHandlePointerUp}
            />
            <aside
              className="worker-resizable__sidebar"
              data-slot="resizable-panel"
              data-panel=""
              data-right-sidebar=""
              id="sidebar"
              style={{ width: sidebarWidth, minWidth: SIDEBAR_MIN, maxWidth: SIDEBAR_MAX }}
            >
              {panel}
            </aside>
          </>
        ) : null}
      </div>
    </div>
  )
}
