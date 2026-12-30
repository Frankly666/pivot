import { useEffect, useRef, useState, type PointerEvent } from 'react'

interface Gesture {
  pointer: number
  from: number
  x: number
  y: number
  top: number
  container: HTMLElement
  centers: number[]
  target: number
  offset: number
}

export function computeRippleNudge(distance: number): number {
  return 10 * Math.pow(0.7, Math.max(0, Math.floor(distance)))
}

export function computeRippleDelay(distance: number): number {
  return 24 * Math.max(0, Math.floor(distance))
}

/** The hit slots stay fixed while the items animate. Mutate the real order only on release. */
export function useRailDrag(commit: (from: number, to: number) => void) {
  const pointer = useRef<Gesture | null>(null)
  const [drag, setDrag] = useState<Gesture | null>(null)
  const suppressClick = useRef(false)
  function clearDropLine() {
    pointer.current?.container.querySelector<HTMLElement>('[data-rail-drop-line]')?.remove()
  }
  function paintDropLine(state: Gesture) {
    const box = state.container.getBoundingClientRect()
    let line = state.container.querySelector<HTMLElement>('[data-rail-drop-line]')
    if (!line) {
      line = document.createElement('span')
      line.className = 'nav-order-drop-line'
      line.dataset.railDropLine = 'true'
      line.setAttribute('aria-hidden', 'true')
      state.container.appendChild(line)
    }
    line.style.top = `${state.centers[state.target]! - box.top}px`
    line.style.left = state.container.classList.contains('nav-order-list') ? '7px' : '4px'
    line.style.width = state.container.classList.contains('nav-order-list') ? 'calc(100% - 14px)' : 'calc(100% - 8px)'
  }
  function cancel() {
    clearDropLine()
    pointer.current = null
    setDrag(null)
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (pointer.current && e.key === 'Escape') {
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
    }
  }, [])

  function handle(from: number) {
    return {
      onPointerDown(e: PointerEvent<HTMLButtonElement>) {
        if (e.button !== 0 || !e.isPrimary) return
        suppressClick.current = false
        const container = e.currentTarget.closest<HTMLElement>('[data-order-list]')!
        const centers = Array.from(container.querySelectorAll<HTMLElement>('[data-order-slot]'), node => {
          const rect = node.getBoundingClientRect()
          return rect.top + rect.height / 2
        })
        pointer.current = { pointer: e.pointerId, from, x: e.clientX, y: e.clientY,
          top: container.scrollTop, centers, container, offset: 0, target: from }
        e.currentTarget.setPointerCapture(e.pointerId)
        setDrag({ ...pointer.current })
        paintDropLine(pointer.current)
      },
      onPointerMove(e: PointerEvent<HTMLButtonElement>) {
        const state = pointer.current
        if (!state || e.pointerId !== state.pointer) return
        if (!suppressClick.current && Math.hypot(e.clientY - state.y, e.clientX - state.x) < 6) return
        suppressClick.current = true
        const { container, centers } = state
        const box = container.getBoundingClientRect()
        if (e.clientY < box.top + 18) container.scrollTop -= 8
        if (e.clientY > box.bottom - 18) container.scrollTop += 8
        const y = e.clientY + container.scrollTop - state.top
        state.offset = y - state.y
        state.target = centers.reduce((best, center, i) =>
          Math.abs(center - y) < Math.abs(centers[best]! - y) ? i : best, from)
        paintDropLine(state)
        setDrag({ ...state })
      },
      onPointerUp(e: PointerEvent<HTMLButtonElement>) {
        const state = pointer.current
        if (!state || state.pointer !== e.pointerId) return
        cancel()
        const box = state.container.getBoundingClientRect()
        if (suppressClick.current && state.target !== from &&
          e.clientX >= box.left && e.clientX <= box.right && e.clientY >= box.top && e.clientY <= box.bottom) {
          commit(from, state.target)
        }
      },
      onPointerCancel: cancel,
      onLostPointerCapture: cancel,
    }
  }

  function position(index: number) {
    if (!drag) return {}
    const { from, target, centers } = drag
    const slot = index > from && index <= target ? index - 1 : index < from && index >= target ? index + 1 : index
    const delta = index === from ? drag.offset : centers[slot]! - centers[index]!
    const distance = Math.max(0, Math.abs(index - target) - 1)
    const direction = index < target ? -1 : 1
    const nudge = index === from || index === target ? 0 : direction * computeRippleNudge(distance)
    return {
      'data-lifted': index === from || undefined,
      style: {
        transform: 'translateY(' + (delta + nudge) + 'px)',
        transitionDelay: `${computeRippleDelay(distance)}ms`,
      },
    }
  }
  return { active: !!drag, handle, position, suppressClick }
}
