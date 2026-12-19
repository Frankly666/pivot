import { afterEach, describe, expect, it, vi } from 'vitest'
import { place, lastStop } from '../src/features/onboarding/Tour'
import { restore } from '../src/features/onboarding/progress'
import { compatible, firstGap, type Facts } from '../src/features/onboarding/Setup'

const facts = (existing = false, verified = false, ready = false) => ({
  existing, ready, nodes: { nodes: { total: Number(ready) } },
  model: { selected: 'workbuddy/hy4std', verified_at: verified ? '2026-12-01' : null },
} as Facts)
afterEach(() => vi.unstubAllGlobals())

describe('首次引导只存位置，真实配置决定就绪状态', () => {
  it('新实例从模型开始，旧实例不强制进入', () => {
    expect(restore('key', facts())).toEqual({ step: 3, stop: 0, paused: false })
    expect(restore('key', facts(true))).toMatchObject({ step: 3, paused: true })
    expect(restore('key', facts(false, true))).toMatchObject({ step: 4, paused: true })
    expect(restore('key', facts(false, true, true))).toMatchObject({ step: 6, paused: true })
    expect(firstGap(facts(false, false, true))).toBe(3)
    const other = facts(true, true, true)
    other.model.selected = 'other/vendor'
    expect(compatible(other)).toBe(false)
  })
  it('暂停和结束保留，拒绝无效位置或不可用的本地存储', () => {
    const getItem = vi.fn()
    vi.stubGlobal('window', { localStorage: { getItem } })
    for (const saved of [{ step: 6, stop: lastStop, paused: true }, { step: 0, stop: 0, paused: false }]) {
      getItem.mockReturnValueOnce(JSON.stringify(saved))
      expect(restore('key', facts())).toEqual(saved)
    }
    for (const invalid of ['{', 'null', '{"step":8,"stop":0,"paused":true}', '{"step":6,"stop":99,"paused":false}']) {
      getItem.mockReturnValueOnce(invalid)
      expect(restore('key', facts()).step).toBe(3)
    }
    getItem.mockImplementation(() => { throw new Error('blocked') })
    expect(restore('key', facts(true)).paused).toBe(true)
  })
})

describe('聚焦气泡', () => {
  for (const [vw, vh] of [[320, 640], [390, 844], [1360, 880], [844, 390]]) {
    it(`${vw} × ${vh} 的边缘控件可见可点`, () => {
      const w = Math.min(342, vw - 24), h = 202
      for (const x of [0, vw / 2 - 20, vw - 40]) {
        for (const y of [0, vh - 44]) {
          const r = { x, y, width: 40, height: 44, top: y, left: x, bottom: y + 44, right: x + 40 } as DOMRect
          const pos = place(r, w, h, vw, vh)
          expect(pos.left).toBeGreaterThanOrEqual(12)
          expect(pos.left + w).toBeLessThanOrEqual(vw - 12)
          expect(pos.top).toBeGreaterThanOrEqual(12)
          expect(pos.top + h).toBeLessThanOrEqual(vh - 12)
          expect(pos.top + h < y || pos.top > r.bottom || pos.left + w < x || pos.left > r.right).toBe(true)
        }
      }
    })
  }
})
