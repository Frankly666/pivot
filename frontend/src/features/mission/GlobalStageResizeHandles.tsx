import { useEffect, useRef, useState } from 'react'
import type { StageWidthPref } from '../../lib/stageWidthPrefs'
import { clampStageWidthPx, resolveStageWidthPx, writeStageWidthPref } from '../../lib/stageWidthPrefs'
import './globalStageResize.css'

type Edge = 'left' | 'right'
export interface GlobalStageResizeHandlesProps {
  readonly stageWidthPref?: StageWidthPref
  readonly viewportWidth?: number
  readonly sidebarWidth?: number
  readonly onChange?: (pref: StageWidthPref) => void
}

export function GlobalStageResizeHandles({ stageWidthPref = { mode: 'standard' }, viewportWidth,
  sidebarWidth = 240, onChange }: GlobalStageResizeHandlesProps) {
  const [desktop, setDesktop] = useState(() => typeof window === 'undefined'
    ? false : window.matchMedia?.('(min-width: 768px)').matches ?? true)
  const rootRef = useRef<HTMLDivElement>(null)
  const frameRef = useRef<{ edge: Edge; startX: number; startWidth: number; pointerId: number } | null>(null)
  const handleRef = useRef<HTMLDivElement | null>(null)
  const listenersRef = useRef<{ move: (event: PointerEvent) => void; finish: (event: PointerEvent) => void } | null>(null)
  const rafRef = useRef<number | null>(null)
  const widthRef = useRef(0)

  useEffect(() => {
    const media = window.matchMedia?.('(min-width: 768px)')
    if (!media) return
    const update = () => setDesktop(media.matches)
    update()
    if (media.addEventListener) media.addEventListener('change', update)
    else media.addListener?.(update)
    return () => {
      if (media.removeEventListener) media.removeEventListener('change', update)
      else media.removeListener?.(update)
    }
  }, [])

  const drawer = () => rootRef.current?.closest<HTMLElement>('[data-right-drawer="global"]') ?? null
  const currentWidth = () => {
    const node = drawer()
    if (!node) return resolveStageWidthPx(stageWidthPref, viewportWidth ?? window.innerWidth, sidebarWidth)
    return Math.round(node.getBoundingClientRect().width || resolveStageWidthPx(stageWidthPref, viewportWidth ?? window.innerWidth, sidebarWidth))
  }
  const applyWidth = (width: number) => {
    const node = drawer()
    if (!node) return
    const next = clampStageWidthPx(width, viewportWidth ?? window.innerWidth, sidebarWidth)
    widthRef.current = next
    node.style.setProperty('--global-stage-width', `${next}px`)
    node.dataset.stageWide = next >= 940 ? 'true' : 'false'
    handleRef.current?.setAttribute('aria-valuenow', String(next))
  }
  const removeListeners = () => {
    const listeners = listenersRef.current
    if (!listeners) return
    window.removeEventListener('pointermove', listeners.move)
    window.removeEventListener('pointerup', listeners.finish)
    window.removeEventListener('pointercancel', listeners.finish)
    listenersRef.current = null
  }
  const finish = (event?: Event) => {
    const frame = frameRef.current
    if (!frame) return
    removeListeners()
    const target = handleRef.current ?? (event?.currentTarget instanceof HTMLElement ? event.currentTarget : null)
    if (target?.hasPointerCapture?.(frame.pointerId)) target.releasePointerCapture(frame.pointerId)
    handleRef.current = null
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
    rafRef.current = null
    frameRef.current = null
    const node = drawer()
    if (!node) return
    node.removeAttribute('data-resizing')
    if (widthRef.current) { const pref = { mode: 'custom' as const, customWidth: widthRef.current }; writeStageWidthPref(pref); onChange?.(pref) }
  }
  const reset = () => {
    const node = drawer()
    if (!node) return
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
    rafRef.current = null
    removeListeners()
    frameRef.current = null
    handleRef.current = null
    node.removeAttribute('data-resizing')
    node.style.setProperty('--global-stage-width', `${resolveStageWidthPx({ mode: 'standard' }, viewportWidth ?? window.innerWidth, sidebarWidth)}px`)
    node.dataset.stageWide = 'false'
    writeStageWidthPref({ mode: 'standard' }); onChange?.({ mode: 'standard' })
  }
  const move = (event: PointerEvent) => {
    const frame = frameRef.current
    if (!frame || event.pointerId !== frame.pointerId) return
    const delta = (event.clientX - frame.startX) * (frame.edge === 'right' ? 2 : -2)
    const next = clampStageWidthPx(frame.startWidth + delta, viewportWidth ?? window.innerWidth, sidebarWidth)
    widthRef.current = next
    if (rafRef.current === null) rafRef.current = requestAnimationFrame(() => { rafRef.current = null; applyWidth(widthRef.current) })
  }
  const start = (edge: Edge, event: React.PointerEvent<HTMLDivElement>) => {
    const node = drawer()
    if (!node) return
    event.preventDefault(); event.currentTarget.setPointerCapture(event.pointerId)
    frameRef.current = { edge, startX: event.clientX, startWidth: currentWidth(), pointerId: event.pointerId }
    handleRef.current = event.currentTarget
    widthRef.current = frameRef.current.startWidth
    node.dataset.resizing = 'true'
    const listeners = { move: (next: PointerEvent) => move(next), finish: (next: PointerEvent) => finish(next) }
    listenersRef.current = listeners
    window.addEventListener('pointermove', listeners.move)
    window.addEventListener('pointerup', listeners.finish, { once: true })
    window.addEventListener('pointercancel', listeners.finish, { once: true })
  }
  useEffect(() => () => {
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
    removeListeners()
    if (handleRef.current && frameRef.current && handleRef.current.hasPointerCapture?.(frameRef.current.pointerId)) handleRef.current.releasePointerCapture(frameRef.current.pointerId)
    handleRef.current = null
    frameRef.current = null
    const node = drawer(); node?.removeAttribute('data-resizing')
  }, [])
  if (!desktop) return null
  const minimum = clampStageWidthPx(560, viewportWidth ?? window.innerWidth, sidebarWidth)
  const maximum = clampStageWidthPx(Number.MAX_SAFE_INTEGER, viewportWidth ?? window.innerWidth, sidebarWidth)
  const value = currentWidth()
  return <div ref={rootRef} className="global-stage-resize" aria-hidden="false">
    {(['left', 'right'] as const).map(edge => <div key={edge} className={`global-stage-resize__edge global-stage-resize__edge--${edge}`}
      role="separator" aria-orientation="vertical" aria-label="拖动调节对话宽度" aria-valuemin={minimum} aria-valuemax={maximum} aria-valuenow={value} aria-valuetext={`${value} 像素`} tabIndex={0}
      data-global-stage-resize={edge} onPointerDown={event => start(edge, event)}
      onDoubleClick={reset} onKeyDown={event => {
        if (event.key === 'Enter' || event.key === 'Home') { event.preventDefault(); reset(); return }
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
        event.preventDefault(); const next = currentWidth() + (event.key === 'ArrowRight' ? 24 : -24); applyWidth(next); event.currentTarget.setAttribute('aria-valuenow', String(currentWidth()))
        const pref = { mode: 'custom' as const, customWidth: widthRef.current }; writeStageWidthPref(pref); onChange?.(pref)
      }}><span className="global-stage-resize__grip" aria-hidden="true" /></div>)}
  </div>
}
