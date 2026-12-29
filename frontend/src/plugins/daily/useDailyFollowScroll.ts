import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { tabState } from '../../lib/prefs'

/** Orca-grade follow-bottom scroll controller for Daily chat:
 * sticks to the end during streaming/resizes when already near bottom,
 * yields immediately on user wheel/touch/pointer/key/disclosure toggle,
 * and remembers tab-local reading offsets for history browsing. */
export function useDailyFollowScroll({
  id,
  ready,
  hasTranscript,
  historyStart,
  stream,
  activeStatusKey,
  rowCount,
  pendingCount,
  recoveredCount,
  rows,
}: {
  readonly id: string
  readonly ready: boolean
  readonly hasTranscript: boolean
  readonly historyStart: number
  readonly stream: string
  readonly activeStatusKey: string
  readonly rowCount: number
  readonly pendingCount: number
  readonly recoveredCount: number
  readonly rows: unknown
}) {
  const position = 'pivot.daily.scroll.' + id
  const scrollerRef = useRef<HTMLDivElement>(null)
  const columnRef = useRef<HTMLDivElement>(null)
  const restored = useRef(false)
  const followRef = useRef(!tabState.getItem(position))
  const jumpingRef = useRef(false)
  const [reading, setReading] = useState(() => !!tabState.getItem(position))
  const [restoreStart, clearStart] = useState(() => {
    const start = Number(tabState.getItem(position + '.start') ?? -1)
    return Number.isSafeInteger(start) && start >= 0 ? start : undefined
  })

  const rememberPosition = useCallback((top: number, start: number) => {
    followRef.current = false
    setReading(true)
    tabState.setItem(position, String(top))
    tabState.setItem(position + '.start', String(start))
  }, [position])

  const forgetPosition = useCallback(() => {
    followRef.current = true
    setReading(false)
    clearStart(undefined)
    tabState.removeItem(position)
    tabState.removeItem(position + '.start')
  }, [position])

  const onScroll = useCallback(() => {
    const el = scrollerRef.current
    if (!el || !el.clientHeight) return
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight
    if (jumpingRef.current && distance > 2) return
    jumpingRef.current = false
    if (distance < 52) {
      forgetPosition()
    } else {
      rememberPosition(el.scrollTop, historyStart)
    }
  }, [forgetPosition, rememberPosition, historyStart])

  useLayoutEffect(() => {
    const el = scrollerRef.current
    if (!el || !ready || !hasTranscript) return
    const saved = tabState.getItem(position)
    if (followRef.current && !jumpingRef.current) {
      el.scrollTop = el.scrollHeight
    } else if (!restored.current && saved) {
      el.scrollTop = Number(saved)
    }
    restored.current = true
  }, [position, ready, hasTranscript, rows, stream, activeStatusKey, rowCount, pendingCount, recoveredCount])

  useLayoutEffect(() => {
    const el = scrollerRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const resize = new ResizeObserver(() => {
      if (followRef.current && !jumpingRef.current) el.scrollTop = el.scrollHeight
      else onScroll()
    })
    resize.observe(el)
    if (columnRef.current) resize.observe(columnRef.current)
    const interrupt = () => {
      jumpingRef.current = false
      const distance = el.scrollHeight - el.scrollTop - el.clientHeight
      if (distance >= 52) onScroll()
    }
    const onDisclosureClick = (event: MouseEvent) => {
      if ((event.target as Element | null)?.closest?.('[aria-expanded="false"]')) {
        jumpingRef.current = false
        followRef.current = false
        requestAnimationFrame(onScroll)
      }
    }
    const events = ['wheel', 'touchstart', 'pointerdown', 'keydown', 'scrollend'] as const
    events.forEach(name => el.addEventListener(name, interrupt, { passive: true }))
    el.addEventListener('click', onDisclosureClick, true)
    return () => {
      resize.disconnect()
      events.forEach(name => el.removeEventListener(name, interrupt))
      el.removeEventListener('click', onDisclosureClick, true)
    }
  }, [hasTranscript, onScroll])

  const jumpToLatest = useCallback((resetHistory: () => void) => {
    const el = scrollerRef.current
    forgetPosition()
    resetHistory()
    if (!el) return
    const reduced = document.documentElement.dataset.reducedMotion === 'true'
      || window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const smooth = 'onscrollend' in el && !reduced
    jumpingRef.current = smooth
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'instant' })
    } else {
      el.scrollTop = el.scrollHeight
    }
  }, [forgetPosition])

  return { scrollerRef, columnRef, reading, restoreStart, rememberPosition, onScroll, jumpToLatest }
}
