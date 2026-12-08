/** SA-38 rework module 1 · card-shell height and Multica 8px stack gap. */
import { describe, expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'

const missionCss = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const designSystem = readFileSync(new URL('../src/styles/design-system.css', import.meta.url), 'utf8')
const layoutTokens = readFileSync(new URL('../src/styles/layout-tokens.css', import.meta.url), 'utf8')

describe('SA-38 rework · vendor board-card stack rhythm', () => {
  it('uses the vendor 8px card gap (--space-xs, 0.5rem)', () => {
    expect(layoutTokens).toContain('--pivot-card-stack-gap: 8px;')
    expect(layoutTokens).not.toContain('--pivot-card-stack-gap: 12px;')
  })

  it('has no 162px U1 host slot: host height = visible underlay height', () => {
    const hostRule = missionCss.match(/\.card__host \{[^}]*\}/)?.[0] ?? ''
    expect(hostRule).not.toMatch(/min-height:\s*162px/)
    expect(missionCss).not.toMatch(/min-height:\s*162px/)
    expect(designSystem).toMatch(/\.card__host \{[^}]*min-height: 0/)
  })

  it('keeps the column list gap bound to the stack-gap token', () => {
    expect(missionCss).toMatch(/\.col__list \{[^}]*gap: var\(--pivot-card-stack-gap\)/)
  })
})
