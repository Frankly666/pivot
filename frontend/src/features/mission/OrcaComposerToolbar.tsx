import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { Ellipsis } from 'lucide-react'
import { translate } from '../../shared/orca/i18n'

export type ComposerControl = {
  readonly id: string
  readonly content: React.ReactNode
  readonly priority?: number
}

/** Responsive toolbar that hides low-priority controls into the More menu. */
export function OrcaComposerToolbar({ left, right, primary }: {
  readonly left: readonly ComposerControl[]
  readonly right: readonly ComposerControl[]
  readonly primary: React.ReactNode
}) {
  const root = useRef<HTMLDivElement>(null)
  const primaryRef = useRef<HTMLDivElement>(null)
  const moreRef = useRef<HTMLDivElement>(null)
  const [layout, setLayout] = useState<{ compact: boolean; hidden: string[]; terminal: boolean }>({ compact: false, hidden: [], terminal: false })
  const [open, setOpen] = useState(false)
  const controls = [...left, ...right]
  const measureRef = useRef<() => void>(() => {})
  const lastMeasureRef = useRef<{ sig: string; available: number; open: boolean } | null>(null)
  const measure = useCallback(() => {
    const bar = root.current
    const available = bar?.clientWidth
    if (!bar || !available) return
    const sig = controls.map(item => item.id + ':' + item.priority).join('|')
    const prev = lastMeasureRef.current
    if (prev && prev.sig === sig && prev.available === available && prev.open === open) return
    lastMeasureRef.current = { sig, available, open }
    const nodes = Array.from(bar.querySelectorAll<HTMLElement>('[data-composer-control]'))
    const widths = new Map<string, number>()
    const gap = (element: Element | null): number => element ? Number.parseFloat(getComputedStyle(element).columnGap) || 0 : 0
    const leftGap = gap(bar.firstElementChild)
    const rightGap = gap(bar.lastElementChild)
    const groupGap = gap(bar)
    const primaryWidth = primaryRef.current?.getBoundingClientRect().width ?? 0
    const moreWidth = moreRef.current?.getBoundingClientRect().width ?? 0
    for (const node of nodes) widths.set(node.dataset.composerControl!, node.getBoundingClientRect().width)
    const required = (hidden: string[]): number => {
      const shown = (items: readonly ComposerControl[]) => items.filter((item) => !hidden.includes(item.id))
      const leading = shown(left), trailing = shown(right)
      const more = hidden.length > 0 || open
      return [...leading, ...trailing].reduce((sum, item) => sum + (widths.get(item.id) ?? 0), 0) + primaryWidth + (more ? moreWidth : 0) +
        Math.max(0, leading.length + Number(more) - 1) * leftGap + trailing.length * rightGap + (leading.length > 0 || more ? groupGap : 0)
    }
    let next: typeof layout = { compact: false, hidden: [], terminal: false }
    if (!open && required(next.hidden) <= available) {
      bar.dataset.terminal = 'false'
      bar.dataset.compact = 'false'
    } else {
      bar.dataset.compact = 'true'
      next = { compact: true, hidden: [], terminal: false }
      if (required(next.hidden) > available) {
        const candidates = controls.filter((item) => item.priority !== undefined).sort((a, b) => a.priority! - b.priority!)
        for (const item of candidates) {
          if (required(next.hidden) <= available) break
          next.hidden.push(item.id)
        }
        next.terminal = required(next.hidden) > available
        const atomicWidth = Math.max(primaryWidth, moreWidth, ...controls.filter((item) => !next.hidden.includes(item.id)).map((item) => widths.get(item.id) ?? 0))
        const host = bar.closest<HTMLElement>('[data-composer-field]')
        if (host) host.style.setProperty('--composer-atomic-width', `${atomicWidth}px`)
      }
      bar.dataset.terminal = String(next.terminal)
    }
    setLayout((previous) => previous.compact === next.compact && previous.hidden.join() === next.hidden.join() && previous.terminal === next.terminal ? previous : next)
  }, [controls, left, right, open])
  measureRef.current = measure
  const signature = controls.map(item => item.id + ':' + item.priority).join('|')
  useLayoutEffect(() => {
    if (import.meta.env.MODE === 'test') { measureRef.current(); return }
    const frame = requestAnimationFrame(() => measureRef.current())
    return () => cancelAnimationFrame(frame)
  }, [signature, open])
  useLayoutEffect(() => {
    const bar = root.current
    if (!bar) return
    let raf = 0
    let needObserve = false
    const scheduleMeasure = () => {
      if (raf) return
      raf = requestAnimationFrame(() => { raf = 0; if (needObserve) { needObserve = false; reobserve() }; measureRef.current() })
    }
    const resize = new ResizeObserver(scheduleMeasure)
    const reobserve = () => {
      resize.disconnect(); resize.observe(bar)
      const host = typeof bar.closest === 'function' ? bar.closest('[data-composer-field]') : null
      if (host) resize.observe(host)
      for (const node of bar.querySelectorAll<HTMLElement>('[data-composer-control]')) resize.observe(node)
      if (primaryRef.current) resize.observe(primaryRef.current)
      if (moreRef.current) resize.observe(moreRef.current)
    }
    const observe = () => { needObserve = true; scheduleMeasure() }
    const mutations = new MutationObserver((records) => { if (records.some(record => record.type === 'childList')) needObserve = true; lastMeasureRef.current = null; scheduleMeasure() })
    mutations.observe(bar, { childList: true, attributes: true, attributeFilter: ['aria-expanded'] })
    document.fonts?.addEventListener('loadingdone', observe)
    reobserve()
    return () => { if (raf) cancelAnimationFrame(raf); resize.disconnect(); mutations.disconnect(); document.fonts?.removeEventListener('loadingdone', observe) }
  }, [])
  const renderControl = (item: ComposerControl): React.ReactNode => {
    const hidden = layout.hidden.includes(item.id)
    return <div key={item.id} data-composer-control={item.id} aria-hidden={hidden || undefined} inert={hidden || undefined}
      className={`inline-flex w-max shrink-0 ${hidden ? 'pointer-events-none invisible absolute' : ''}`}>{item.content}</div>
  }
  const more = layout.hidden.length > 0 || open
  return <div ref={root} data-composer-toolbar="" data-compact={layout.compact} data-terminal={layout.terminal}
    className="group/toolbar flex w-full items-center justify-between gap-2 text-chat-foreground-faint data-[terminal=true]:flex-wrap data-[terminal=true]:justify-end data-[terminal=true]:[&_[data-composer-primary-label]]:hidden data-[terminal=true]:[&_[data-composer-primary-icon]]:block data-[terminal=false]:[&_[data-composer-primary-icon]]:hidden data-[compact=true]:[&_[data-composer-label]]:invisible data-[compact=true]:[&_[data-composer-label]]:absolute data-[compact=true]:[&_[data-composer-label]]:w-max data-[compact=true]:[&_[data-composer-compact-icon]]:block data-[compact=false]:[&_[data-composer-compact-icon]]:hidden">
    <div className="flex shrink-0 items-center gap-0.5 group-data-[terminal=true]/toolbar:contents">
      {left.map(renderControl)}
      <div ref={moreRef} inert={!more || undefined} aria-hidden={!more || undefined} className={more ? 'inline-flex shrink-0' : 'pointer-events-none invisible absolute'}>
        <button type="button" aria-label={translate('components.native-chat.composer.moreControls', 'More chat controls')} aria-expanded={open}
          onClick={() => setOpen(value => !value)} className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-accent-foreground"><Ellipsis aria-hidden className="size-4" /></button>
      </div>
      {open && layout.hidden.length > 0 && <div role="menu" className="absolute bottom-full left-0 z-30 mb-2 flex w-72 flex-col gap-2 rounded-md border border-border bg-popover p-2 text-popover-foreground shadow-floating">
        {controls.filter(item => layout.hidden.includes(item.id)).map(item => <div key={item.id} className="flex items-center">{item.content}</div>)}
      </div>}
    </div>
    <div data-composer-trailing="" className="ml-auto flex shrink-0 items-center gap-1.5 group-data-[terminal=true]/toolbar:contents">
      {right.map(renderControl)}
      <div ref={primaryRef} data-composer-primary="" className="inline-flex shrink-0">{primary}</div>
    </div>
  </div>
}
