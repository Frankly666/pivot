import { useEffect } from 'react'

/** Safari moves the visual viewport when an editor opens. Keep all sheets,
 * including document.body portals, on the same visible rectangle. Native pinch
 * zoom must still pan the normal layout; never resize the app to the zoom. */
export function useMobileViewport() {
  useEffect(() => {
    const viewport = window.visualViewport
    if (!viewport) return
    const media = window.matchMedia('(max-width: 900px)')
    const root = document.documentElement
    const body = document.body
    const reset = () => {
      root.style.removeProperty('--pivot-viewport-height')
      root.style.removeProperty('--pivot-viewport-top')
    }
    const sync = () => {
      if (!media.matches) { reset(); return }
      if (Math.abs(viewport.scale - 1) > 0.01 || viewport.height <= 0) return
      root.style.setProperty('--pivot-viewport-height', viewport.height + 'px')
      root.style.setProperty('--pivot-viewport-top', Math.max(0, viewport.offsetTop) + 'px')
    }
    const isTextField = (el: EventTarget | null) =>
      el instanceof HTMLElement && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.isContentEditable)
    const onFocusIn = (e: FocusEvent) => {
      if (isTextField(e.target) && body?.dataset) body.dataset.inputFocused = 'true'
    }
    const onFocusOut = () => {
      if (body?.dataset && !isTextField(document.activeElement)) delete body.dataset.inputFocused
    }
    sync()
    media.addEventListener('change', sync)
    viewport.addEventListener('resize', sync)
    viewport.addEventListener('scroll', sync)
    window.addEventListener('resize', sync)
    document.addEventListener('focusin', onFocusIn, true)
    document.addEventListener('focusout', onFocusOut, true)
    return () => {
      media.removeEventListener('change', sync)
      viewport.removeEventListener('resize', sync)
      viewport.removeEventListener('scroll', sync)
      window.removeEventListener('resize', sync)
      document.removeEventListener('focusin', onFocusIn, true)
      document.removeEventListener('focusout', onFocusOut, true)
      if (body?.dataset) delete body.dataset.inputFocused
      reset()
    }
  }, [])
}
