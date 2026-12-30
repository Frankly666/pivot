import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type WheelEvent as ReactWheelEvent } from 'react'
import { createPortal } from 'react-dom'
import { ChevronLeft, ChevronRight, Download, Maximize2, X, ZoomIn, ZoomOut } from 'lucide-react'
import './imageLightbox.css'

export interface LightboxImage {
  readonly src: string
  readonly title: string
  readonly subtitle?: string
}

const MIN_ZOOM = 1
const MAX_ZOOM = 3.5
const ZOOM_STEP = 0.35

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value))
}

export function ImageLightbox({
  open,
  images,
  initialIndex = 0,
  onClose,
}: {
  readonly open: boolean
  readonly images: readonly LightboxImage[]
  readonly initialIndex?: number
  readonly onClose: () => void
}) {
  const safeInitial = images.length ? clamp(initialIndex, 0, images.length - 1) : 0
  const [index, setIndex] = useState(safeInitial)
  const [zoom, setZoom] = useState(1)
  const [offset, setOffset] = useState<{ x: number; y: number }>({ x: 0, y: 0 })
  const [dragging, setDragging] = useState(false)
  const [dims, setDims] = useState<{ width: number; height: number } | null>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<{ id: number; startX: number; startY: number; originX: number; originY: number } | null>(null)
  const restoreFocusRef = useRef<HTMLElement | null>(null)

  const active = images.length ? images[clamp(index, 0, images.length - 1)] : undefined
  const multi = images.length > 1

  const resetView = useCallback(() => {
    setZoom(1)
    setOffset({ x: 0, y: 0 })
  }, [])

  const applyZoom = useCallback((next: number) => {
    const clamped = clamp(Math.round(next * 100) / 100, MIN_ZOOM, MAX_ZOOM)
    setZoom(clamped)
    if (clamped <= 1) setOffset({ x: 0, y: 0 })
  }, [])

  const stepImage = useCallback((delta: number) => {
    if (images.length < 2) return
    setIndex(prev => (prev + delta + images.length) % images.length)
    resetView()
    setDims(null)
  }, [images.length, resetView])

  useEffect(() => {
    if (!open) return
    setIndex(safeInitial)
    resetView()
    setDims(null)
  }, [open, safeInitial, resetView])

  useEffect(() => {
    if (!open) return
    restoreFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialogRef.current?.focus({ preventScroll: true })
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        onClose()
      } else if (event.key === 'ArrowLeft' && multi) {
        event.preventDefault()
        stepImage(-1)
      } else if (event.key === 'ArrowRight' && multi) {
        event.preventDefault()
        stepImage(1)
      } else if (event.key === '+' || event.key === '=') {
        event.preventDefault()
        applyZoom(zoom + ZOOM_STEP)
      } else if (event.key === '-') {
        event.preventDefault()
        applyZoom(zoom - ZOOM_STEP)
      } else if (event.key === '0') {
        event.preventDefault()
        resetView()
      }
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => {
      window.removeEventListener('keydown', onKeyDown, true)
      restoreFocusRef.current?.focus?.({ preventScroll: true })
      restoreFocusRef.current = null
    }
  }, [open, multi, zoom, onClose, stepImage, applyZoom, resetView])

  if (!open || !active) return null

  const onWheel = (event: ReactWheelEvent<HTMLDivElement>) => {
    event.preventDefault()
    const direction = event.deltaY < 0 ? 1 : -1
    applyZoom(zoom + direction * 0.25)
  }

  const onPointerDown = (event: ReactPointerEvent<HTMLImageElement>) => {
    if (zoom <= 1 || event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    dragRef.current = {
      id: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      originX: offset.x,
      originY: offset.y,
    }
    setDragging(true)
  }

  const onPointerMove = (event: ReactPointerEvent<HTMLImageElement>) => {
    const drag = dragRef.current
    if (!drag || drag.id !== event.pointerId) return
    setOffset({
      x: drag.originX + (event.clientX - drag.startX),
      y: drag.originY + (event.clientY - drag.startY),
    })
  }

  const endDrag = (event: ReactPointerEvent<HTMLImageElement>) => {
    if (!dragRef.current || dragRef.current.id !== event.pointerId) return
    dragRef.current = null
    setDragging(false)
    try {
      event.currentTarget.releasePointerCapture?.(event.pointerId)
    } catch {
      // Ignore release errors when pointer already left.
    }
  }

  const subtitleParts = [
    active.subtitle,
    dims ? `${dims.width} × ${dims.height}` : '',
  ].filter(Boolean)

  const node = (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-label="图片预览"
      tabIndex={-1}
      className="p2-lightbox"
      data-lightbox-open="true"
      onClick={event => { if (event.target === event.currentTarget) onClose() }}
    >
      <header className="p2-lightbox__hud">
        <div className="p2-lightbox__meta">
          <strong className="p2-lightbox__title" title={active.title}>{active.title}</strong>
          <span className="p2-lightbox__sub">
            {multi && <span className="p2-lightbox__counter">{`${clamp(index, 0, images.length - 1) + 1} / ${images.length}`}</span>}
            {subtitleParts.map((part, idx) => <span key={idx}>{part}</span>)}
          </span>
        </div>
        <div className="p2-lightbox__controls">
          <button
            type="button"
            className="p2-lightbox__btn"
            aria-label="缩小"
            title="缩小 (-)"
            disabled={zoom <= MIN_ZOOM}
            onClick={() => applyZoom(zoom - ZOOM_STEP)}
          >
            <ZoomOut size={16} aria-hidden />
          </button>
          <button
            type="button"
            className="p2-lightbox__zoom"
            aria-label="重置缩放"
            title="重置为适应窗口 (0)"
            onClick={resetView}
          >
            {`${Math.round(zoom * 100)}%`}
          </button>
          <button
            type="button"
            className="p2-lightbox__btn"
            aria-label="放大"
            title="放大 (+)"
            disabled={zoom >= MAX_ZOOM}
            onClick={() => applyZoom(zoom + ZOOM_STEP)}
          >
            <ZoomIn size={16} aria-hidden />
          </button>
          <button
            type="button"
            className="p2-lightbox__btn"
            aria-label="适应窗口"
            title="适应窗口 (0)"
            onClick={resetView}
          >
            <Maximize2 size={15} aria-hidden />
          </button>
          <a
            href={active.src}
            download={active.title}
            className="p2-lightbox__btn"
            aria-label="下载图片"
            title="下载图片"
          >
            <Download size={15} aria-hidden />
          </a>
          <span className="p2-lightbox__sep" aria-hidden />
          <button
            type="button"
            className="p2-lightbox__btn"
            aria-label="关闭预览"
            title="关闭 (Esc)"
            onClick={onClose}
          >
            <X size={17} aria-hidden />
          </button>
        </div>
      </header>

      <div
        className="p2-lightbox__stage"
        onWheel={onWheel}
        onClick={event => { if (event.target === event.currentTarget) onClose() }}
      >
        {multi && (
          <button
            type="button"
            className="p2-lightbox__nav p2-lightbox__nav--prev"
            aria-label="上一张"
            onClick={() => stepImage(-1)}
          >
            <ChevronLeft size={22} aria-hidden />
          </button>
        )}
        <img
          src={active.src}
          alt={active.title}
          draggable={false}
          className={`p2-lightbox__img${zoom > 1 ? ' is-zoomed' : ''}${dragging ? ' is-dragging' : ''}`}
          style={{ transform: `translate3d(${offset.x}px, ${offset.y}px, 0) scale(${zoom})` }}
          onLoad={event => {
            const el = event.currentTarget
            if (el.naturalWidth > 0 && el.naturalHeight > 0) {
              setDims({ width: el.naturalWidth, height: el.naturalHeight })
            }
          }}
          onDoubleClick={() => {
            if (zoom > 1) resetView()
            else applyZoom(2.2)
          }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
        />
        {multi && (
          <button
            type="button"
            className="p2-lightbox__nav p2-lightbox__nav--next"
            aria-label="下一张"
            onClick={() => stepImage(1)}
          >
            <ChevronRight size={22} aria-hidden />
          </button>
        )}
      </div>

      {multi && (
        <nav className="p2-lightbox__rail" aria-label="图片缩略图">
          {images.map((item, idx) => (
            <button
              key={`${item.src}-${idx}`}
              type="button"
              className={`p2-lightbox__thumb${idx === clamp(index, 0, images.length - 1) ? ' is-active' : ''}`}
              aria-label={`查看第 ${idx + 1} 张：${item.title}`}
              aria-current={idx === clamp(index, 0, images.length - 1) ? 'true' : undefined}
              onClick={() => { setIndex(idx); resetView(); setDims(null) }}
            >
              <img src={item.src} alt="" />
            </button>
          ))}
        </nav>
      )}
    </div>
  )

  return typeof document !== 'undefined' && document.body && import.meta.env.MODE !== 'test' ? createPortal(node, document.body) : node
}
