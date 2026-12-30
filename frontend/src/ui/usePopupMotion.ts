import { useCallback, useLayoutEffect, useRef, type RefObject } from 'react'
import { aperture, continuityEase, prefersStill, travelLabel } from './continuity'

const menuEase = { duration: 260, easing: continuityEase }
const running = new WeakMap<HTMLElement,Animation>()
const activeOptions = new WeakMap<HTMLElement, HTMLElement>()
function reveal(panel: HTMLElement, anchor: HTMLElement, search: boolean) {
  if (!panel.animate || prefersStill()) return
  const a = anchor.getBoundingClientRect(), b = panel.getBoundingClientRect()
  if (!a.width || !b.width) return
  const base = panel.style.transform
  const align = b.y < a.y && !search ? 1 : 0
  panel.style.willChange = 'transform, clip-path'
  const opening = panel.animate([aperture(a,b,Math.min(a.height/2,13),base,align),aperture(b,b,14,base)],
    {...menuEase,duration:search ? 280 : 260})
  const clearWillChange = () => { panel.style.removeProperty('will-change') }
  opening.onfinish = clearWillChange
  running.set(panel,opening)
  if (search) {
    const title = anchor.closest('.mission-stage')?.querySelector<HTMLElement>('.mc-page-header__title')
    const lift = title?.animate([{opacity:1,translate:'0 0'},{opacity:0,translate:'0 -24px'}],{duration:200,easing:continuityEase,fill:'both'})
    return () => {
      opening.cancel()
      clearWillChange()
      lift?.cancel()
      if (!prefersStill()) title?.animate([{opacity:0,translate:'0 -24px'},{opacity:1,translate:'0 0'}],{duration:240,easing:continuityEase})
    }
  }
  const items = panel.querySelectorAll<HTMLElement>('[role=option], [role=menuitemradio], .mc-display__foot, .mc-display__action')
  items.forEach((el,i)=>el.animate([{opacity:0,translate:'0 6px'},{opacity:1,translate:'0 0'}],
    {duration:210,delay:28+16*i,fill:'backwards',easing:continuityEase}))
  return () => { opening.cancel(); clearWillChange() }
}

// The real popup unmounts immediately, so keyboard focus never lands on an exiting item.
function fold(panel: HTMLElement, anchor: HTMLElement) {
  if (!panel.animate || prefersStill() || !panel.isConnected || !anchor.isConnected) return
  const a = anchor.getBoundingClientRect(), b = panel.getBoundingClientRect()
  if (!a.width || !b.width || !b.height) return
  const copy = panel.cloneNode(true) as HTMLElement
  copy.inert = true
  copy.setAttribute('aria-hidden','true')
  copy.removeAttribute('id')
  copy.querySelectorAll('[id]').forEach(el=>el.removeAttribute('id'))
  copy.querySelectorAll('input,textarea,button').forEach(el=>el.removeAttribute('autofocus'))
  Object.assign(copy.style,{position:'fixed', inset:'auto', left:b.x+'px',top:b.y+'px',width:b.width+'px',
    height:b.height+'px',margin:'0',transform:'none',pointerEvents:'none',zIndex:'1001',animation:'none'})
  document.body.append(copy)
  // Strict mode may replay a ref without removing the actual popup.
  queueMicrotask(() => { if (panel.isConnected) copy.remove() })
  const exit = copy.animate([aperture(b,b,14),{...aperture(a,b,11,'',b.y<a.y ? 1 : 0),opacity:0.15}],
    {duration:180,easing:continuityEase,fill:'both'})
  exit.oncancel = exit.onfinish = () => copy.remove()
}

export function usePopupRef(anchor: RefObject<HTMLElement | null>, panel?: RefObject<HTMLDivElement | null>) {
  return useCallback((node: HTMLDivElement | null)=>{
    if (panel) panel.current = node
    if (!node || !anchor.current) return
    const trigger = anchor.current
    const end = reveal(node,trigger,false)
    return () => {
      end?.()
      if (panel) panel.current = null
      if (end) fold(node,trigger)
    }
  },[anchor,panel])
}

export function useViewTitle(title: string) {
  const ref = useRef<HTMLElement>(null)
  const previous = useRef(title)
  useLayoutEffect(()=>{
    if (previous.current === title) return
    previous.current = title
    const stage = ref.current?.closest('.mission-stage')
    const target = ref.current?.querySelector<HTMLElement>('.mc-page-header__title > span')
    if (!stage || !target?.animate || prefersStill()) return
    const from = stage.querySelector<HTMLElement>('[aria-current=page] > .mc-row__label')
    const board = stage.querySelector<HTMLElement>('.mission-page > .scroll')
    const content = board?.animate([{opacity:0.62,translate:'16px 0'},{opacity:1,translate:'0 0'}],{duration:300,easing:continuityEase})
    const release = from?.offsetWidth && from.textContent === target.textContent
      ? travelLabel(from,target,300)
      : () => {}
    if (!from?.offsetWidth || from.textContent !== target.textContent) target.animate([{opacity:0,translate:'0 12px'},{opacity:1,translate:'0 0'}],menuEase)
    return () => {content?.cancel();release()}
  },[title])
  return ref
}

export function useSearchSurface(open: boolean, origin?: () => HTMLElement | null) {
  return useCallback((node:HTMLDivElement | null)=>{
    if (!node || !open) return
    const anchor = origin?.() ?? document.querySelector<HTMLElement>('[data-work-search]')
    if (!anchor) return
    const end = reveal(node,anchor,true)
    return () => {
      end?.()
      if (end) fold(node,anchor)
    }
  },[open,origin])
}

export function highlightOption(menu: HTMLElement, target: EventTarget | null) {
  const row = target instanceof Element && target.closest<HTMLElement>('[role=option]')
  if (!row || activeOptions.get(menu) === row) return
  activeOptions.set(menu, row)
  menu.style.setProperty('--item-y', row.offsetTop+'px')
  menu.style.setProperty('--item-height', row.offsetHeight+'px')
}

export function toggleDraft(menu: HTMLDetailsElement) {
  const panel = menu.querySelector<HTMLElement>('div')
  const anchor = menu.querySelector('summary')
  if (!panel || !anchor || prefersStill()) return
  running.get(panel)?.cancel()
  if (menu.open) {
    reveal(panel,anchor,false)
    Array.from(panel.children).forEach((el,i) => el.animate([{opacity:0},{opacity:1}],{...menuEase,duration:220,delay:28+16*i,fill:'backwards'}))
  }
}
