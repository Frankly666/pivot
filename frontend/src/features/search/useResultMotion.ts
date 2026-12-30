import { useLayoutEffect, useRef, type RefObject } from 'react'
import { continuityEase, prefersStill } from '../../ui/continuity'

// Read the outgoing order before the query changes. Capture just the visible results.
export function useResultMotion(list: RefObject<HTMLDivElement | null>, query:string, open:boolean) {
  const before = useRef(new Map<string,{y:number; node:HTMLElement}>())
  const ref = useRef(query)
  const rows = () => list.current?.querySelectorAll<HTMLElement>('[data-search-result-id]') ?? []
  const capture = () => {
    const container = list.current
    before.current.clear()
    if (!container || prefersStill()) return
    const box = container.getBoundingClientRect()
    for (const node of rows()) {
      const b = node.getBoundingClientRect()
      if (b.bottom > box.top && b.top < box.bottom) before.current.set(node.dataset.searchResultId!,{y:b.y-box.top,node})
    }
  }
  useLayoutEffect(()=>{
    const old = before.current
    const container = list.current
    if (!open || !container || prefersStill()) { old.clear();return }
    if (ref.current === query) return
    ref.current = query
    const entries = Array.from(rows())
    for (const node of entries) node.getAnimations?.().filter(a=>a.id==='result-move').forEach(a=>a.cancel())
    const box = container.getBoundingClientRect()
    const rects = entries.map(node=>node.getBoundingClientRect())
    entries.forEach((node,i)=>{
      const id = node.dataset.searchResultId!
      const y = rects[i].y - box.top
      const prior = old.get(id)
      old.delete(id)
      if (y>box.height || y<-rects[i].height) return
      const dy = prior ? prior.y-y : Math.min(120,box.height-y+16)
      if (Math.abs(dy)<1) return
      node.animate([{translate:`0 ${dy}px`, opacity:prior ? 1 : 0},{translate:'0 0',opacity:1}],
        {id:'result-move',duration:420,easing:continuityEase})
    })
    for (const {node,y} of old.values()) {
      if (node.isConnected) continue
      const copy = node.cloneNode(true) as HTMLElement
      copy.removeAttribute('id')
      copy.removeAttribute('data-search-result-id')
      copy.setAttribute('aria-hidden','true')
      copy.inert = true
      Object.assign(copy.style,{position:'absolute',top:y+container.scrollTop+'px',left:'6px',width:'calc(100% - 12px)',pointerEvents:'none'})
      container.append(copy)
      const fade = copy.animate([{opacity:0.82},{opacity:0,translate:'0 -10px'}],{duration:122,easing:'ease-out',fill:'both'})
      fade.onfinish = fade.oncancel = () => copy.remove()
    }
    old.clear()
  },[query,open,list])
  return capture
}
