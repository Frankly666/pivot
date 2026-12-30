import { flushSync } from 'react-dom'
import { prefersStill } from '../../ui/continuity'
import { captureBoardSnapshot } from './boardSnapshot'
import { emitShatter } from './CardExitParticles'
import { settleAt, type ExitMaterial } from './paperExit'
import './CardExitPhysics.css'

export { CardShatterOverlay, clearActiveShatter } from './CardExitParticles'

export function triggerCardShatter(card: HTMLElement | null, commit: () => void, trigger?: HTMLElement): void {
  if (!card || prefersStill()) { commit(); return }
  if (card.dataset.exitingCard) return
  const rect = card.getBoundingClientRect()
  if (!rect.width || !rect.height) { commit(); return }
  const area = card.closest('.mission-page')?.getBoundingClientRect() ?? new DOMRect(0, 0, innerWidth, innerHeight)
  const requested = card.closest<HTMLElement>('[data-card-exit]')?.dataset.cardExit
  const mode: ExitMaterial = requested === 'burn' || requested === 'peel' || requested === 'plume' ? requested : 'blocks'
  const button = trigger?.getBoundingClientRect()
  const click = button ? { x: button.left + button.width / 2 - rect.left, y: button.top + button.height / 2 - rect.top } : { x: rect.width - 14, y: 14 }
  const siblings = Array.from(card.parentElement?.children ?? []).filter((el): el is HTMLElement =>
    el instanceof HTMLElement && el !== card && el.matches('.card,.board-todo'))
  const siblingRects = siblings.map(el => el.getBoundingClientRect())
  const props = getComputedStyle(card)
  const ink: Record<string, string> = {}
  for (const key of ['edge', 'paper', 'flame', 'plume', 'scorch', 'ember', 'mist']) ink[key] = props.getPropertyValue('--exit-' + key).trim()
  ink.border = props.getPropertyValue('--p2-border').trim()
  ink.shadow = props.getPropertyValue('--p2-scrim').trim()
  let seed = 2166136261
  for (const c of card.dataset.missionCardId ?? card.dataset.todoId ?? String(rect.y)) seed = Math.imul(seed ^ c.charCodeAt(0), 16777619)
  const floor = Math.min(area.bottom - 18, rect.bottom + Math.min(268, area.height * 0.34))
  const block = mode === 'blocks'
  const start = performance.now()
  card.dataset.exitingCard = 'true'
  function remove() {
    const before = siblings.map(el => el.getBoundingClientRect())
    flushSync(commit)
    if (card?.isConnected) {
      emitShatter(null)
      delete card.dataset.exitingCard
      card.style.removeProperty('visibility')
      return
    }
    if (prefersStill()) return
    const after = siblings.map(el => el.getBoundingClientRect())
    for (let i = 0; i < siblings.length; i++) {
      const el = siblings[i]!
      const dx = before[i]!.left - after[i]!.left, dy = before[i]!.top - after[i]!.top
      if (!el.isConnected || Math.abs(dx) + Math.abs(dy) < 1 || !el.animate) continue
      const nudge = Math.min(Math.abs(dy) * 0.04, 4) * Math.sign(dy)
      const keys = block && dy < 0 ? [[dx, dy, 0], [0, -dy * 0.015, 0.52], [0, nudge * 2.2, 0.66], [0, 0, 1]]
        : [[dx, dy, 0], [0, -nudge, 0.72], [0, 0, 1]]
      el.animate(keys.map(([x, y, offset]) => ({ transform: `translate3d(${x}px,${y}px,0)`, offset, easing: 'ease-in-out' })),
        { duration: block ? 550 : 335, delay: Math.min(46, Math.max(0, Math.round(Math.abs(before[i]!.top - rect.top) / rect.height) - 1) * 18), fill: 'backwards' })
    }
  }
  const source = captureBoardSnapshot(card)
  if (!source || !card.isConnected || prefersStill()) { remove(); return }
  const fire = () => {
    if (!card.isConnected || prefersStill()) { remove(); return }
    emitShatter({ area, rect, source, click, mode, seed, floor, ink })
    card.style.visibility = 'hidden'
    if (block) {
      for (let i = 0; i < siblings.length; i++) {
        const delta = siblingRects[i]!.top - rect.top
        const distance = Math.abs(delta) / rect.height
        if (distance > 2.5) continue
        const push = Math.sign(delta) * (distance < 1.4 ? 6 : 3)
        siblings[i]!.animate?.([{ transform: 'translateY(0)' }, { transform: `translateY(${push}px)`, offset: 0.32 },
          { transform: 'translateY(0)' }], { duration: 112, easing: 'ease-out' })
      }
    }
    window.setTimeout(remove, settleAt[mode] - (block ? 70 : 0))
  }
  if (block) {
    card.animate?.([{ filter: 'brightness(1)', transform: 'scale(1)' },
      { filter: 'brightness(1.19)', transform: 'scale(.974)', offset: 0.46 },
      { filter: 'brightness(1)', transform: 'scale(1)' }], { duration: 70 })
  }
  const delay = block ? 70 - (performance.now() - start) : 0
  if (delay > 0) window.setTimeout(fire, delay)
  else fire()
}
