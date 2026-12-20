/** SA-38 rework module 2 · peek header/sheet Multica vendor copy + kernel text forwarding. */
import { describe, expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'

const designSystem = readFileSync(new URL('../src/styles/design-system.css', import.meta.url), 'utf8')
const stageSource = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')

describe('SA-38 rework · one vendor h-12 header', () => {
  it('uses vendor 4/8px gaps and drops overflow-x / empty spacer / homemade divider', () => {
    const actions = designSystem.match(/\.mission-peek__actions \{[^}]*\}/)?.[0] ?? ''
    expect(actions).toContain('gap: 4px;')
    expect(actions).not.toContain('gap: 6px')
    expect(actions).not.toContain('overflow-x')
    expect(designSystem).toContain('.mission-peek .mission-modal-bar { gap: 8px; min-height: 48px;')
    expect(designSystem).not.toContain(".mission-peek__actions::after")
    expect(designSystem).toContain('.mission-peek__action-alt::after')
  })
})

describe('SA-38 rework · peek CardSheet copied from vendor SheetContent', () => {
  it('uses the 320px right sheet, rounded-xl floating panel, h-12 header and sticky footer', () => {
    const sheet = designSystem.match(/\.mission-peek__sheet \{[^}]*\}/)?.[0] ?? ''
    expect(sheet).toContain('width: 320px;')
    expect(sheet).toContain('border-radius: var(--ds-radius-xl)')
    expect(sheet).toContain('var(--ds-floating-shadow)')
    expect(sheet).not.toContain('bottom: 96px')
    expect(designSystem).not.toMatch(/\.mission-peek__sheet \.card-sheet \{[^}]*height: 156px/)
    expect(designSystem).toContain('.mission-peek__sheet .card-sheet__head { flex: none; margin: 0; border-bottom: 1px solid var(--ds-border); }')
    expect(designSystem).toContain('.mission-peek__sheet .card-sheet__footer { position: sticky; bottom: 0;')
  })

  it('forwards the typed sheet followup text', () => {
    expect(stageSource).toMatch(/execute\(\{ action, context, commandId: '', text \}\)/)
  })
})
