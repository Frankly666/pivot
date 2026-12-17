/** A change of column count can send a card from the right of one row to
 * the left of the next. Temporarily split rows at *either* layout's row
 * boundaries, so adjacent cards never fly through each other. */
export interface Slot {
  x: number
  y: number
  width: number
  height: number
}

const ease = (n: number) => {
  const t = Math.min(1, Math.max(0, n))
  return t * t * (3 - 2 * t)
}
export const mix = (a: number, b: number, t: number) => a + (b - a) * t

export function reflowRows(full: Slot[], split: Slot[], gap: number) {
  let top = 0, bottom = 0
  const bridge = full.map((card, i) => {
    if (i && (card.y !== full[i - 1].y || split[i].y !== split[i - 1].y)) top = bottom + gap
    bottom = Math.max(bottom, top + card.height, top + split[i].height)
    return top
  })
  const wrap = full.some((a, i) => i > 0 && (a.y === full[i - 1].y) !== (split[i].y === split[i - 1].y))
  const settle = wrap && full.some((a, i) => i > 0 && a.y !== full[i - 1].y && split[i].y === split[i - 1].y)
  return { bridge, bottom, wrap, settle }
}

export function dockTiming(t: number, wrap: boolean, settle: boolean) {
  const slide = ease(t)
  if (!wrap) return { slide, across: slide, down: 0, settle: slide }
  // First give the wrapping card its row; only then glide it sideways.
  // The common 3 → 2 case has no additional settling rows.
  return {
    slide: .1 * ease(t / .45) + .9 * ease((t - .22) / .78),
    across: ease((t - .36) / (settle ? .32 : .64)),
    down: ease(t / .36),
    settle: settle ? ease((t - .68) / .32) : ease((t - .36) / .64),
  }
}


export type DrawerSpan = 'none' | 'column' | 'workspace'

// The extents are content-box measurements of the actual work area, not
// viewport breakpoints. Keep one whole board track when there is room for it.
export function taskDrawerWidth({
  span, base, available, track, gap, leftPad, rightPad,
}: {
  span: DrawerSpan; base: number; available: number; track: number; gap: number
  leftPad: number; rightPad: number
}): { span: DrawerSpan; extra: number } {
  const room = Math.max(0, available - base)
  if (span === 'none' || room === 0) return { span: 'none', extra: 0 }
  const one = track + gap
  if (span === 'column' && track > 0 && room - one >= track + leftPad + rightPad) {
    return { span, extra: one }
  }
  return { span: 'workspace', extra: room }
}
