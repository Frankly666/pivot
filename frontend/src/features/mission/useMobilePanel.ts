import { useCallback, useEffect, useRef, useState } from 'react'

/** A drawer, not another copy of WorkPanel: dispatch retries, draft, and tree
 * expansion survive every close and every portrait/landscape transition. */
export function useMobilePanel() {
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLElement | null>(null)
  const show = useCallback(() => {
    opener.current = document.querySelector<HTMLElement>('button[aria-controls="work-panel"]')
    setOpen(true)
  }, [])
  const dismiss = useCallback(() => {
    setOpen(false)
    const trigger = opener.current
    opener.current = null
    if (trigger) requestAnimationFrame(() => trigger.focus({ preventScroll: true }))
  }, [])
  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.isComposing && !event.defaultPrevented) { event.preventDefault(); dismiss() }
    }
    const media = window.matchMedia('(max-width: 900px)')
    const sync = () => { if (!media.matches) dismiss() }
    sync()
    media.addEventListener('change', sync)
    document.addEventListener('keydown', onKey)
    return () => {
      media.removeEventListener('change', sync)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, dismiss])
  // The next drawer owns focus; the ordinary dismiss path would steal it back.
  const handOff = useCallback(() => {
    setOpen(false)
    opener.current = null
  }, [])
  return { open, show, dismiss, handOff }
}
