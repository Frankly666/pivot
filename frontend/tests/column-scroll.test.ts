import { expect, it } from 'vitest'
import { columnScrollTarget } from '../src/features/mission/columnScrollTarget'

it('keeps the first column and moves the third and fourth to slot two', () => {
  expect([8, 308, 608, 908].map(left => columnScrollTarget(left, 288, 8, 308, 631)))
    .toEqual([0, 0, 300, 600])
})
it('fits the selection in front of a narrow overlay without scrolling past it', () => {
  expect(columnScrollTarget(608, 288, 8, 308, 480)).toBe(424)
  expect(columnScrollTarget(608, 288, 8, 308, 210)).toBe(600)
})
