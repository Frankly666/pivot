import { useEffect, useRef, useState, type PointerEvent } from 'react'

interface Gesture {
  pointer: number
  from: number
  x: number
  y: number
  top: number
  box: DOMRect
  container: HTMLElement
  el: HTMLElement
  centers: number[]
  target: number
  offset: number
  engaged: boolean
  longPressTimer: number | null
  rafId: number
}

interface ActiveDrag {
  from: number
  target: number
  centers: number[]
}

export interface RailDragOptions {
  longPressMs?: number
  moveThresholdPx?: number
}

export function computeRippleNudge(distance: number): number {
  return 10 * Math.pow(0.7, Math.max(0, Math.floor(distance)))
}

export function computeRippleDelay(distance: number): number {
  return 24 * Math.max(0, Math.floor(distance))
}

/** Hit slots stay fixed while items animate; drag engages only on long-press or drag move. */
export function useRailDrag(commit: (from: number, to: number) => void, options?: RailDragOptions) {
  const longPressMs = options?.longPressMs ?? 240
  const moveThresholdPx = options?.moveThresholdPx ?? 6
  const pointer = useRef<Gesture | null>(null)
  const [drag, setDrag] = useState<ActiveDrag | null>(null)
  const suppressClick = useRef(false)

  function clearDropLine(container?: HTMLElement | null) {
    const line = (container ?? pointer.current?.container)?.querySelector<HTMLElement>('[data-rail-drop-line]')
    if (!line) return
    if (typeof line.remove === 'function') line.remove()
    else line.parentNode?.removeChild(line)
  }

  function paintDropLine(state: Gesture) {
    const box = state.container.getBoundingClientRect()
    let line = state.container.querySelector<HTMLElement>('[data-rail-drop-line]')
    if (!line) {
      line = document.createElement('span')
      line.setAttribute('class', 'nav-order-drop-line')
      line.setAttribute('data-rail-drop-line', 'true')
      line.setAttribute('aria-hidden', 'true')
      state.container.appendChild(line)
    }
    const isList = state.container.classList.contains('nav-order-list')
    line.style.top = `${state.centers[state.target]! - box.top}px`
    line.style.left = isList ? '7px' : '4px'
    line.style.width = isList ? 'calc(100% - 14px)' : 'calc(100% - 8px)'
  }

  function applyLiftTransform(state: Gesture) {
    state.el.style.transform = `translate3d(0, ${state.offset}px, 0) scale(1.04)`
  }

  function cancel() {
    const state = pointer.current
    if (state) {
      if (state.longPressTimer !== null) {
        window.clearTimeout(state.longPressTimer)
        state.longPressTimer = null
      }
      if (state.rafId) {
        if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(state.rafId)
        state.rafId = 0
      }
      state.el.style.removeProperty?.('transform')
      state.container.removeAttribute('data-rail-dragging')
      clearDropLine(state.container)
    }
    pointer.current = null
    setDrag(null)
  }

  function engage(state: Gesture) {
    if (pointer.current !== state || state.engaged) return
    if (state.longPressTimer !== null) {
      window.clearTimeout(state.longPressTimer)
      state.longPressTimer = null
    }
    state.engaged = true
    suppressClick.current = true
    try {
      state.el.setPointerCapture?.(state.pointer)
    } catch {
      // Ignore synthetic pointer events without an active capture target.
    }
    state.container.setAttribute('data-rail-dragging', 'true')
    applyLiftTransform(state)
    setDrag({ from: state.from, target: state.target, centers: state.centers })
  }

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (pointer.current?.engaged && e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        suppressClick.current = true
        cancel()
      }
    }
    window.addEventListener('keydown', key, true)
    window.addEventListener('blur', cancel)
    window.addEventListener('resize', cancel)
    return () => {
      window.removeEventListener('keydown', key, true)
      window.removeEventListener('blur', cancel)
      window.removeEventListener('resize', cancel)
      cancel()
    }
  }, [])

  function handle(from: number) {
    return {
      onPointerDown(e: PointerEvent<HTMLElement>) {
        if (e.button !== 0 || !e.isPrimary) return
        cancel()
        suppressClick.current = false
        const container = e.currentTarget.closest<HTMLElement>('[data-order-list]')
        if (!container) return
        const box = container.getBoundingClientRect()
        const centers = Array.from(container.querySelectorAll<HTMLElement>('[data-order-slot]'), node => {
          const rect = node.getBoundingClientRect()
          return rect.top + rect.height / 2
        })
        const state: Gesture = {
          pointer: e.pointerId,
          from,
          x: e.clientX,
          y: e.clientY,
          top: container.scrollTop,
          box,
          centers,
          container,
          el: e.currentTarget,
          offset: 0,
          target: from,
          engaged: false,
          longPressTimer: null,
          rafId: 0,
        }
        state.longPressTimer = window.setTimeout(() => engage(state), longPressMs)
        pointer.current = state
      },
      onPointerMove(e: PointerEvent<HTMLElement>) {
        const state = pointer.current
        if (!state || e.pointerId !== state.pointer) return
        if (!state.engaged) {
          if (Math.hypot(e.clientY - state.y, e.clientX - state.x) < moveThresholdPx) return
          engage(state)
        }
        const { container, centers, box } = state
        if (e.clientY < box.top + 18) container.scrollTop -= 8
        if (e.clientY > box.bottom - 18) container.scrollTop += 8
        const y = e.clientY + container.scrollTop - state.top
        state.offset = y - state.y
        if (typeof requestAnimationFrame === 'function') {
          if (!state.rafId) {
            state.rafId = requestAnimationFrame(() => {
              state.rafId = 0
              if (pointer.current === state && state.engaged) applyLiftTransform(state)
            })
          }
        } else {
          applyLiftTransform(state)
        }
        const nextTarget = centers.reduce((best, center, i) =>
          Math.abs(center - y) < Math.abs(centers[best]! - y) ? i : best, state.from)
        if (nextTarget !== state.target) {
          state.target = nextTarget
          if (nextTarget !== state.from) paintDropLine(state)
          else clearDropLine(container)
          setDrag({ from: state.from, target: nextTarget, centers: state.centers })
        }
      },
      onPointerUp(e: PointerEvent<HTMLElement>) {
        const state = pointer.current
        if (!state || state.pointer !== e.pointerId) return
        const wasEngaged = state.engaged
        const target = state.target
        const box = state.container.getBoundingClientRect()
        cancel()
        if (wasEngaged && target !== from &&
          e.clientX >= box.left && e.clientX <= box.right && e.clientY >= box.top && e.clientY <= box.bottom) {
          commit(from, target)
        }
      },
      onPointerCancel: cancel,
      onLostPointerCapture: cancel,
    }
  }

  function position(index: number) {
    if (!drag) return {}
    if (index === drag.from) return { 'data-lifted': true as const }
    const { from, target, centers } = drag
    const slot = index > from && index <= target ? index - 1 : index < from && index >= target ? index + 1 : index
    const delta = centers[slot]! - centers[index]!
    const distance = Math.max(0, Math.abs(index - target) - 1)
    const direction = index < target ? -1 : 1
    const nudge = index === target ? 0 : direction * computeRippleNudge(distance)
    return {
      style: {
        transform: `translate3d(0, ${delta + nudge}px, 0)`,
        transitionDelay: `${computeRippleDelay(distance)}ms`,
      },
    }
  }

  return { active: !!drag, handle, position, suppressClick }
}
