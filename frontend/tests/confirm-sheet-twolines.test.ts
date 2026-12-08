/** VERDICT-REWORK narrow FAIL: confirm sheet must not split 待批准 mid-label. */
import { describe, expect, it } from 'vitest'
import { twoLines } from '../src/features/mission/CardSheet'

describe('CardSheet.twoLines short status labels', () => {
  it('keeps 待批准 on one line', () => {
    expect(twoLines('待批准')).toEqual(['待批准'])
  })
  it('keeps other 3–4 char captions intact', () => {
    expect(twoLines('待验收')).toEqual(['待验收'])
    expect(twoLines('已失败')).toEqual(['已失败'])
    expect(twoLines('确认批准')).toEqual(['确认批准'])
  })
  it('still splits longer captions at a safe boundary', () => {
    const lines = twoLines('确认后将继续推进这项任务。操作完成后不可自动撤回。')
    expect(lines.length).toBe(2)
    expect(lines[0]!.length).toBeGreaterThan(1)
    expect(lines[1]!.length).toBeGreaterThan(1)
  })
})
