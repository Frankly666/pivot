import { describe, expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { dockTiming, mix, reflowRows, taskDrawerWidth, type Slot } from '../src/features/mission/dockGeometry'
import { revealAnchorIndex, revealScrollLeft } from '../src/features/mission/columnScrollTarget'

const boardCss = readFileSync(new URL('../src/features/mission/desktopBoard.css', import.meta.url), 'utf8')
const dockCss = readFileSync(new URL('../src/features/mission/boardDock.css', import.meta.url), 'utf8')
const paletteCss = readFileSync(new URL('../src/styles/desktop-palette.css', import.meta.url), 'utf8')
const materialsCss = readFileSync(new URL('../src/styles/materials.css', import.meta.url), 'utf8')
const workspaceCss = readFileSync(new URL('../src/styles/workspace.css', import.meta.url), 'utf8')
const mobileShellCss = readFileSync(new URL('../src/styles/mobile-shell.css', import.meta.url), 'utf8')
const mobileBoardCss = readFileSync(new URL('../src/styles/mobile-board.css', import.meta.url), 'utf8')

function grid(count: number, columns: number): Slot[] {
  return Array.from({ length: count }, (_, i) => ({
    x: (i % columns) / columns,
    y: Math.floor(i / columns) * 170,
    width: .98 / columns,
    height: 155 - (i % 2) * 12,
  }))
}

describe('filtered board drawer', () => {
  it('skips an empty leading lane when aligning a selected middle task', () => {
    expect(revealAnchorIndex([false, false, true, true])).toBe(2)
    expect(revealAnchorIndex([false, true, true, true])).toBe(1)
    expect(revealAnchorIndex([true, false, true])).toBe(0)
    expect(revealAnchorIndex([false, false, false])).toBe(0)
  })

  it('keeps filtered single-view cards at board-card proportions instead of stretching sparse rows', () => {
    expect(dockCss).toContain('repeat(auto-fill, minmax(min(100%, var(--board-cell, 242px)), 1fr))')
    expect(dockCss).not.toContain('repeat(auto-fit,')
  })

  it('scrolls a selected fourth lane into the visible board slot after docking', () => {
    const columns = [0, 1, 2, 3].map(index => ({ offsetLeft: index * 294, offsetWidth: 282 }))
    // The first two lanes are empty. The completed lane is the first populated
    // lane, so it should be placed at the board's leading edge when selected.
    expect(revealScrollLeft(columns, [false, false, false, true], 3, 594)).toBe(882)
    // With attention populated, completed follows it in the second slot. The
    // empty local lane must not remain the anchor for this calculation.
    expect(revealScrollLeft(columns, [false, false, true, true], 3, 594)).toBe(588)
  })

  it('keeps the four-lane board and a single visible row on the simple timing', () => {
    expect(reflowRows([], [], 10).wrap).toBe(false)
    expect(reflowRows(grid(2, 2), grid(2, 2), 10).wrap).toBe(false)
    const step = dockTiming(.4, false, false)
    expect(step.slide).toBe(step.across)
    expect(step.slide).toBe(step.settle)
  })

  it('moves the third card down before crossing under the first two', () => {
    const rows = reflowRows(grid(3, 3), grid(3, 2), 10)
    expect(rows.bridge).toEqual([0, 0, 165])
    expect(rows.settle).toBe(false)
    const step = dockTiming(.36, rows.wrap, rows.settle)
    expect(step.down).toBe(1)
    expect(step.across).toBe(0)
  })

  it.each([[3, 2], [4, 2], [5, 2], [3, 1], [2, 1]])('keeps %i → %i columns separated in both directions', (from, to) => {
    const full = grid(13, from), split = grid(13, to)
    const rows = reflowRows(full, split, 10)
    const sample = (at: number) => {
      const t = dockTiming(at, rows.wrap, rows.settle)
      return full.map((a, i) => {
        const b = split[i]
        return {
          x: mix(a.x, b.x, t.across), width: mix(a.width, b.width, t.across),
          y: mix(mix(a.y, rows.bridge[i], t.down), b.y, t.settle),
          height: a.height,
        }
      })
    }
    expect(sample(0)).toEqual(full)
    for (let frame = 0; frame <= 100; frame++) {
      const boxes = sample(frame / 100)
      for (const [i, a] of boxes.entries()) {
        expect(a.x + a.width).toBeLessThanOrEqual(1)
        expect(boxes.slice(i + 1).some(b => b.y < a.y + a.height && b.x < a.x + a.width)).toBe(false)
      }
    }
    sample(1).forEach((card, i) => {
      expect(card.x).toBeCloseTo(split[i].x)
      expect(card.y).toBeCloseTo(split[i].y)
    })
  })
})

describe('left expansion of the same task drawer', () => {
  const at1440 = { base: 554, available: 1168, track: 274, gap: 12, leftPad: 18, rightPad: 18 }
  it('leaves the chat at the original size, lends one exact track, and fills for terminal / diff', () => {
    expect(taskDrawerWidth({ ...at1440, span: 'none' })).toEqual({ span: 'none', extra: 0 })
    expect(taskDrawerWidth({ ...at1440, span: 'column' })).toEqual({ span: 'column', extra: 286 })
    expect(taskDrawerWidth({ ...at1440, span: 'workspace' })).toEqual({ span: 'workspace', extra: 614 })
  })
  it('remains bounded and does not leave a truncated lane on narrower work areas', () => {
    expect(taskDrawerWidth({ ...at1440, span: 'column', base: 478, available: 856, track: 202, gap: 8 }))
      .toEqual({ span: 'workspace', extra: 378 })
    expect(taskDrawerWidth({ ...at1440, span: 'workspace', available: 200 })).toEqual({ span: 'none', extra: 0 })
  })
})

describe('D29 desktop board alignment, lane layers and rail width', () => {
  it('left-aligns only the all-tasks board while preserving margins, flex tracks, dock sizing and scroll', () => {
    expect(boardCss).toMatch(/\.board\[data-mission-filter=all\]\s*\{[^}]*justify-content:\s*flex-start;/)
    expect(boardCss).not.toContain('safe center')
    expect(boardCss).toContain('--desktop-board-padding: 18px;')
    expect(boardCss).toContain('--desktop-board-padding: 12px;')
    expect(boardCss).toContain('--desktop-board-lane-max: 320px;')
    expect(boardCss).toContain('flex: 1 1 0; min-width: 0; max-width: var(--desktop-board-lane-max);')
    expect(boardCss).toContain('width: calc(100% - var(--task-board-dock-width, 0px) - 8px);')
    expect(boardCss).toContain('scroll-padding-inline: var(--desktop-board-padding);')
    expect(boardCss).toContain("content: ''; flex: none; width: var(--peek-follow-gap, 16px);")
    expect(workspaceCss).toContain('.pivot-workspace .board { overflow-x: auto; overscroll-behavior-x: contain; }')
  })

  it('keeps ordinary lanes on the material lane token without a dark canvas override', () => {
    expect(boardCss).toContain('--lane-fill: var(--p2-lane, var(--p2-subtle));')
    expect(boardCss).not.toMatch(/--lane-fill:\s*var\(--p2-bg\)/)
    expect(boardCss).not.toContain(':root.dark')
    expect(boardCss).not.toContain('!important')
    expect(boardCss).toContain(
      '.board .col-wrap:not(.is-dragging, .is-drop-slot) > .col { background: var(--lane-fill); }',
    )
    expect(paletteCss).not.toMatch(/\.board \.col-wrap:not\([^)]*\)\s*>\s*\.col\s*\{\s*background:\s*transparent/)
    expect(mobileBoardCss).toContain('--lane-fill: color-mix(in srgb, var(--p2-subtle) 72%, var(--p2-surface));')
    expect(mobileBoardCss).toContain('background: var(--lane-fill);')
  })

  it('keeps dark and light canvas, lane and card tokens visibly distinct', () => {
    const token = (block: string, name: string) => {
      const hex = block.match(new RegExp(name + ':\\s*#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})'))?.[1]?.toLowerCase()
      return hex?.length === 3 ? [...hex].map(char => char + char).join('') : hex
    }
    const lightA = materialsCss.slice(
      materialsCss.indexOf(':root[data-material] {'), materialsCss.indexOf(':root.dark[data-material] {'),
    )
    const darkA = materialsCss.slice(
      materialsCss.indexOf(':root.dark[data-material] {'),
    )
    for (const block of [lightA, darkA]) {
      const bg = token(block, '--p2-bg')
      const lane = token(block, '--p2-lane')
      const surface = token(block, '--p2-surface')
      expect(new Set([bg, lane, surface]).size).toBe(3)
    }
  })

  it('uses the compact desktop rail and keeps 44px targets for touch', () => {
    expect(workspaceCss).not.toContain('--mc-rail-w:64px')
    expect(workspaceCss).toMatch(/@media \(min-width: 768px\)\s*\{[^}]*\.sa41-shell\s*\{[^}]*--mc-rail-w:\s*40px/)
    expect(workspaceCss).toContain('width:36px; height:36px')
    expect(workspaceCss).toMatch(/@media [^{]*any-pointer: coarse[^{]*\{[^}]*--mc-rail-w:\s*48px/)
    const navigation = readFileSync(new URL('../src/registry/navigation.css', import.meta.url), 'utf8')
    expect(navigation).toContain('button > svg { width: 15px; height: 15px; }')
    expect(navigation).toContain('border: 4px solid transparent')
    expect(navigation).toContain('background: var(--p2-rail-selected) padding-box')
    expect(workspaceCss).toContain(
      '.sa41-shell .mc-rail :is(.mc-rail__space, .mc-rail__icon) { width:44px; height:44px }',
    )
    expect(workspaceCss).not.toMatch(/\.sa41-shell \.mc-rail__space\s*\{[^}]*width:\s*52px/)
    expect(mobileShellCss).toContain('width: 100%;')
    expect(mobileShellCss).toContain('height: calc(64px + env(safe-area-inset-bottom));')
  })
})
