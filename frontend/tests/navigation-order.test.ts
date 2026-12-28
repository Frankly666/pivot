import { describe, expect, it } from 'vitest'
import { move, moveSlot, ordered, PHONE_SLOTS, railOrder, withHidden } from '../src/registry/navigation'

const slots = ['work', 'chat', 'screen:plugins', 'magpie', 'screen:schedules', 'action:feedback', 'settings']
const entries = slots.map(id => ({ id }))
const visible = (ids: string[]) => ordered(entries, ids).map(item => item.id)

describe('synchronized rail order', () => {
  it('uses the first two for phone shortcuts (3 options with More) and keeps More out of the sortable IDs', () => {
    expect(PHONE_SLOTS).toBe(2)
    expect(visible([]).slice(0, PHONE_SLOTS)).toEqual(['work', 'chat'])
    expect(visible([]).slice(PHONE_SLOTS)).toEqual(['screen:plugins', 'magpie', 'screen:schedules', 'action:feedback', 'settings'])
    expect(visible(['more', 'chat', 'chat', 'screen:not-installed'])).toEqual(['chat', 'work', ...slots.slice(2)])
  })

  it('can promote or demote every item without navigation or duplicates', () => {
    for (const [index, item] of slots.entries()) {
      for (let to = 0; to < slots.length; to++) {
        const ids = move(slots, index, to)
        expect(ids[to]).toBe(item)
        expect(ids.filter(id => id !== item)).toEqual(slots.filter(id => id !== item))
        expect(visible(ids)).toEqual(ids)
      }
    }
    expect(move(slots, 0, -1)).toBe(slots)
    expect(move(slots, 4, 7)).toBe(slots)
    expect(move(slots, 2, 2)).toBe(slots)
  })

  it('does not forget temporarily hidden IDs and appends newly visible ones once', () => {
    const saved = ['settings', 'screen:disabled', 'work', 'screen:plugins']
    const ids = move(visible(saved), 2, 0)
    const persisted = withHidden(saved, ids)
    expect(persisted[1]).toEqual('screen:disabled')
    expect(visible(persisted)).toEqual(ids)
    expect(ordered([...entries, { id: 'screen:disabled' }], persisted).map(item => item.id)).toEqual(persisted)
    expect(withHidden(saved, [])).toEqual([])
  })
})

describe('desktop footer and mobile shortcuts', () => {
  const desktop = move(slots, 3, 4)
  const project = (order: string[], mobile: boolean) => railOrder(entries, order, mobile).map(item => item.id)
  it('keeps device defaults until a move explicitly changes either of the two reserved positions', () => {
    for (const mobile of [true, false]) {
      const initial = mobile ? slots : desktop
      const other = mobile ? desktop : slots
      expect(project([], mobile)).toEqual(initial)
      for (const from of initial.keys()) {
        for (const to of initial.keys()) {
          const saved = moveSlot([], initial, from, to)
          const changed = move(initial, from, to)
          expect(project(saved, mobile)).toEqual(changed)
          const touched = changed[3] !== initial[3] || changed[4] !== initial[4]
          expect(project(saved, !mobile)).toEqual(touched ? changed : move(other, from, to))
        }
      }
    }
  })
  it('keeps the split across unrelated successive moves and honors explicit orders, including older clients', () => {
    const first = moveSlot([], desktop, 5, 6)
    const second = moveSlot(first, project(first, true), 1, 0)
    expect(project(second, false)).toEqual(move(move(desktop, 5, 6), 1, 0))
    expect(project(second, true)).toEqual(move(move(slots, 5, 6), 1, 0))
    for (const prior of [slots, desktop]) {
      const next = moveSlot(prior, prior, 5, 6)
      expect(project(next, true)).toEqual(move(prior, 5, 6))
      expect(project(next, false)).toEqual(project(next, true))
    }
    expect(railOrder(entries.filter(item => item.id !== 'screen:schedules'), desktop, false))
      .toEqual(entries.filter(item => item.id !== 'screen:schedules'))
    const absent = [...slots, 'screen:disabled']
    expect(moveSlot(absent, slots, 0, 2)).toEqual(move(absent, 0, 2))
  })
})
