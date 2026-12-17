import { expect, it } from 'vitest'
import { columnScrollTarget, focusedColumnDelta } from '../src/features/mission/columnScrollTarget'

it('keeps the first column and moves the third and fourth to slot two', () => {
  expect([8, 308, 608, 908].map(left => columnScrollTarget(left, 288, 8, 308, 631)))
    .toEqual([0, 0, 300, 600])
})
it('fits the selection in front of a narrow overlay without scrolling past it', () => {
  expect(columnScrollTarget(608, 288, 8, 308, 480)).toBe(424)
  expect(columnScrollTarget(608, 288, 8, 308, 210)).toBe(600)
})
it('reveals tracks clipped on either side of the task dock without shifting already visible tracks', () => {
  expect(focusedColumnDelta(120, 350, 100, 500)).toBe(0)
  expect(focusedColumnDelta(75, 305, 100, 500)).toBe(-25)
  expect(focusedColumnDelta(350, 580, 100, 500)).toBe(80)
})
