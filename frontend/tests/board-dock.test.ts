import { describe, expect, it } from 'vitest'
import { dockTiming, mix, reflowRows, taskDrawerWidth, type Slot } from '../src/features/mission/dockGeometry'

function grid(count: number, columns: number): Slot[] {
  return Array.from({ length: count }, (_, i) => ({
    x: (i % columns) / columns,
    y: Math.floor(i / columns) * 170,
    width: .98 / columns,
    height: 155 - (i % 2) * 12,
  }))
}

describe('filtered board drawer', () => {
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
