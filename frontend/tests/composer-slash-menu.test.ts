import { describe, expect, it } from 'vitest'
import { getSlashOptions } from '../src/features/mission/ComposerSlashMenu'

describe('ComposerSlashMenu filtering', () => {
  it('returns both commands for bare / when packaging and scheduling are enabled', () => {
    const options = getSlashOptions('/', true, true)
    expect(options.map(item => item.id)).toEqual(['skill', 'schedule'])
  })

  it('filters by command prefix and hides once arguments start', () => {
    expect(getSlashOptions('/sk', true, true).map(item => item.id)).toEqual(['skill'])
    expect(getSlashOptions('/定', true, true).map(item => item.id)).toEqual(['schedule'])
    expect(getSlashOptions('/sched', true, true).map(item => item.id)).toEqual(['schedule'])
    expect(getSlashOptions('/skill hello', true, true)).toEqual([])
    expect(getSlashOptions('hello /skill', true, true)).toEqual([])
  })

  it('respects capability flags', () => {
    expect(getSlashOptions('/', true, false).map(item => item.id)).toEqual(['skill'])
    expect(getSlashOptions('/', false, true).map(item => item.id)).toEqual(['schedule'])
    expect(getSlashOptions('/', false, false)).toEqual([])
  })
})
