/** M1–M5 in-task dialogue motion: CSS and Motion rhythm tokens and reduced-motion rules.
 */
import { describe, expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { MOTION_DUR, MOTION_EASE, dialogueMotion, dialogueTransition } from '../src/features/mission/boardMotion'

const css = readFileSync(new URL('../src/styles/dialogue-motion.css', import.meta.url), 'utf8')
const boardCss = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')

describe('M1 · back-to-bottom button motion and style', () => {
  it('renders a 40px round button with AnimatePresence opacity + y(4→0) at slow 240ms, no hover scale-110', () => {
    expect(dialogueMotion.bottomButton).toEqual({ initial: { opacity: 0, y: 4 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: 4 } })
    expect(dialogueTransition('bottomButton', false)).toEqual({ duration: MOTION_DUR.slow, ease: MOTION_EASE })
    expect(dialogueTransition('bottomButton', true)).toEqual({ duration: 0 })
    expect(css).toContain('width: 40px;\n  height: 40px;')
    expect(css).toMatch(/\.timeline-back-to-bottom \{[^}]*border-radius: 999px/)
    expect(css).not.toContain('scale(1.1')
    expect(css).not.toContain('scale-110')
  })
})

describe('M2 · tool card chevron / height / one-shot auto-expand', () => {
  it('rotates the chevron 90° with dur-med and animates content height', () => {
    expect(css).toContain('transition: transform var(--dur-med) var(--ease-out)')
    expect(css).toContain("transform: rotate(90deg)")
    expect(dialogueTransition('content', false)).toEqual({ duration: MOTION_DUR.slow, ease: MOTION_EASE })
    expect(dialogueTransition('content', true)).toEqual({ duration: 0 })
  })
})

describe('M3 · one round send slot (send / sending / queued), no abort control', () => {
  it('cross-fades the icon in one circle, fast 120ms, scale 0.9→1 without overshoot', () => {
    expect(dialogueMotion.slotIcon).toEqual({ initial: { opacity: 0, scale: 0.9 }, animate: { opacity: 1, scale: 1 }, exit: { opacity: 0, scale: 0.9 } })
    expect(dialogueTransition('slotIcon', false)).toEqual({ duration: MOTION_DUR.fast, ease: MOTION_EASE })
    expect(css).toContain('grid-area: 1 / 1')
    expect(MOTION_EASE).toEqual([0.2, 0.8, 0.2, 1])
  })
  it('introduces no abort control or forbidden wording anywhere in the product source', () => {
    const sources = [css, main, boardCss]
    for (const word of ['T3', 'Orca', 'Stop', '停止', '中断']) {
      for (const source of sources) expect(source).not.toContain(word)
    }
    for (const source of sources) expect(source).not.toContain('spring')
  })
})

describe('M4 · running strip above the composer, opacity-only breath', () => {
  it('breathes only opacity at ~1.6s and is disabled under reduced motion', () => {
    expect(css).toContain('animation: dialogue-live-breathe 1.6s ease-in-out infinite alternate')
    expect(css).toContain('@keyframes dialogue-live-breathe { from { opacity: 0.4; } to { opacity: 1; } }')
    expect(css).not.toMatch(/dialogue-live-breathe[^}]*transform/)
    expect(css).toContain('@media (prefers-reduced-motion: reduce)')
    expect(css).toContain('.mission-running-strip__live i, .worker-strip__live i, .tool-activity-card__live i { animation: none; opacity: 1; }')
    expect(dialogueTransition('strip', false)).toEqual({ duration: MOTION_DUR.med, ease: MOTION_EASE })
    expect(dialogueTransition('strip', true)).toEqual({ duration: 0 })
  })
})

describe('M5 · first-load event skeleton with shimmer', () => {
  it('alternates left/right bubbles and uses Pivot tokens, static under reduced motion', () => {
    expect(css).toContain('animation: dialogue-skeleton-shimmer 1.6s linear infinite')
    expect(css).toContain('background-size: 200% 100%')
    expect(css).toContain('var(--canvas)')
    expect(css).toContain('var(--hairline)')
    expect(css).toContain('var(--surface-inset)')
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[^}]*animation: none; background: var\(--surface-inset\)/)
  })
  it('is additive: imported after board-motion.css and keeps the board rhythm untouched', () => {
    expect(main.indexOf('dialogue-motion.css')).toBeGreaterThan(main.indexOf('board-motion.css'))
    expect(main.indexOf('board-motion.css')).toBeGreaterThan(main.indexOf('mission.css'))
    expect(css).not.toContain('grid-template-columns')
    expect(css).not.toContain('656')
    expect(css).not.toContain('--dur-fast:')
    expect(css).toContain('var(--dur-med) var(--ease-out)')
  })
})
