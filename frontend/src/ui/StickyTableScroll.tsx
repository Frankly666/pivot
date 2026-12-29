import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { clampThumbSize } from './OverlayScrollbar'
import './overlayScrollbar.css'

/**
 * Episode 032 · Wide table horizontal scrollbar that stays sticky at the bottom
 * of the viewport with an opaque solid fill and 2px canvas halo so content never bleeds through.
 */
export function StickyTableScroll({ children, className }: { children: ReactNode; className?: string }) {
  const viewportRef = useRef<HTMLDivElement | null>(null)
  const trackRef = useRef<HTMLDivElement | null>(null)
  const dragRef = useRef<{ startX: number; startScroll: number } | null>(null)
  const [bar, setBar] = useState({ show: false, thumbW: 0, thumbLeft: 0, trackW: 0 })

  useEffect(() => {
    const vp = viewportRef.current
    if (!vp) return
    const sync = () => {
      const show = vp.scrollWidth > vp.clientWidth + 2
      if (!show) {
        setBar({ show: false, thumbW: 0, thumbLeft: 0, trackW: 0 })
        return
      }
      const trackW = trackRef.current?.clientWidth || vp.clientWidth
      const thumbW = clampThumbSize(trackW, vp.clientWidth, vp.scrollWidth)
      const maxScroll = Math.max(1, vp.scrollWidth - vp.clientWidth)
      const progress = Math.max(0, Math.min(1, vp.scrollLeft / maxScroll))
      setBar({ show: true, thumbW, thumbLeft: progress * Math.max(0, trackW - thumbW), trackW })
    }
    sync()
    vp.addEventListener?.('scroll', sync, { passive: true })
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(sync) : null
    ro?.observe(vp)
    if (vp.firstElementChild) ro?.observe(vp.firstElementChild)
    return () => {
      vp.removeEventListener?.('scroll', sync)
      ro?.disconnect()
    }
  }, [])

  const onDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    const vp = viewportRef.current
    if (!vp || !bar.show) return
    event.preventDefault()
    dragRef.current = { startX: event.clientX, startScroll: vp.scrollLeft }
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }

  const onMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    const vp = viewportRef.current
    if (!drag || !vp) return
    const travel = Math.max(1, bar.trackW - bar.thumbW)
    const maxScroll = Math.max(0, vp.scrollWidth - vp.clientWidth)
    vp.scrollLeft = drag.startScroll + ((event.clientX - drag.startX) / travel) * maxScroll
  }

  const onUp = () => {
    dragRef.current = null
  }

  const onTrackDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    const vp = viewportRef.current
    const track = trackRef.current
    if (!vp || !track || event.target !== track || !bar.show) return
    const rect = track.getBoundingClientRect()
    const travel = Math.max(1, bar.trackW - bar.thumbW)
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left - bar.thumbW / 2) / travel))
    vp.scrollLeft = ratio * Math.max(0, vp.scrollWidth - vp.clientWidth)
  }

  return (
    <div className={`p2-sticky-table${className ? ` ${className}` : ''}`} data-sticky-table="">
      <div ref={viewportRef} className="p2-sticky-table__viewport">{children}</div>
      {bar.show && (
        <div className="p2-sticky-table__bar" aria-hidden="true">
          <div ref={trackRef} className="p2-sticky-table__track" onPointerDown={onTrackDown}>
            <div
              className="p2-sticky-table__thumb"
              style={{ width: `${bar.thumbW}px`, left: `${bar.thumbLeft}px` }}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={onUp}
              onPointerCancel={onUp}
            />
          </div>
        </div>
      )}
    </div>
  )
}
