export const continuityEase = 'cubic-bezier(0.32, 0.72, 0, 1)'
export const continuityTiming = { menuMs: 280, detailDelayMs: 140 } as const
export function prefersStill() {
  return typeof document === 'undefined' || document.hidden || document.documentElement?.dataset?.reducedMotion === 'true'
    || (typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

// Clip an opaque surface from the source bounds, with no non-uniform glyph scaling.
export function aperture(source: DOMRect, target: DOMRect, radius: number, base = '', align = 0) {
  const w = Math.min(source.width, target.width)
  const h = Math.min(source.height, target.height)
  const side = (target.width - w) / 2
  const top = (target.height - h) * align
  const x = source.x + source.width / 2 - target.x - target.width / 2
  const y = source.y - target.y - top
  return {
    transform: `${base} translate3d(${x}px,${y}px,0)`,
    clipPath: `inset(${top}px ${side}px ${target.height - h - top}px ${side}px round ${radius}px)`,
  }
}

// Keep focus, handlers and accessible names on the original elements.
export function travelLabel(source: HTMLElement, target: HTMLElement, duration: number, reverse = false, card?: DOMRect) {
  const a = source.getBoundingClientRect(), b = target.getBoundingClientRect()
  const parent = source.closest('.card')?.getBoundingClientRect()
  if (parent && card) { a.x += card.x-parent.x; a.y += card.y-parent.y }
  if (!a.width || !b.width || !source.textContent || source.textContent.trim() !== target.textContent?.trim()) return () => {}
  const label = document.createElement('span')
  const face = getComputedStyle(target), origin = getComputedStyle(source)
  const ratio = parseFloat(origin.fontSize) / parseFloat(face.fontSize)
  label.textContent = source.textContent
  label.setAttribute('aria-hidden','true')
  const maxW = Math.max(b.width, a.width / ratio)
  const startRight = Math.max(0, maxW - a.width / ratio)
  const endRight = Math.max(0, maxW - b.width)
  const needsClip = Math.abs(startRight - endRight) > 2
  const sameColor = origin.color === face.color
  Object.assign(label.style, {
    position:'fixed', left: b.left + 'px', top: b.top + 'px', pointerEvents:'none', zIndex:'125',
    width: maxW + 'px',
    height:b.height + 'px', lineHeight:b.height + 'px', fontFamily:face.fontFamily, fontSize:face.fontSize,
    fontWeight:face.fontWeight, letterSpacing:face.letterSpacing, whiteSpace:'nowrap', overflow:'hidden',
    textOverflow:'ellipsis', transformOrigin:'left top', color:face.color,
    willChange: needsClip ? 'transform, clip-path' : 'transform', contain: 'layout style paint',
  })
  const line = parseFloat(origin.lineHeight) || b.height * ratio
  const y = a.y + Math.min(a.height, line) / 2 - b.y - b.height * ratio / 2
  const frames: Keyframe[] = [
    {
      transform: `translate3d(${a.left - b.left}px,${y}px,0) scale(${ratio})`,
      ...(needsClip ? { clipPath: `inset(0 ${startRight}px 0 0)` } : {}),
      ...(sameColor ? {} : { color: origin.color }),
    },
    {
      transform: 'translate3d(0,0,0) scale(1)',
      ...(needsClip ? { clipPath: `inset(0 ${endRight}px 0 0)` } : {}),
      ...(sameColor ? {} : { color: face.color }),
    },
  ]
  document.body.append(label)
  const opacity = target.style.opacity
  target.style.opacity = '0'
  const anim = label.animate(reverse ? frames.reverse() : frames, {duration,easing:continuityEase,fill:'both'})
  const cleanup = () => {
    if (!label.isConnected) return
    label.remove()
    target.style.opacity = opacity
  }
  anim.onfinish = cleanup
  return () => { anim.cancel(); cleanup() }
}
