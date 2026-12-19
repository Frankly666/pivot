import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { AppRail, PageHeader } from '../src/features/shell/MulticaChrome'
import { SCREENS } from '../src/registry/screens'
import { countMissionBuckets } from '../src/lib/missionCounts'
import { readFileSync } from 'node:fs'

const palette = readFileSync(new URL('../src/styles/mobile-palette.css', import.meta.url), 'utf8')

/** Contrast budget for opaque token pairs, supplemented by rendered browser
 * checks (which also catch inherited vendor styles, opacity and overlays). */
function lightness(hex: string) {
  const expanded = hex.length === 3 ? [...hex].map(ch => ch + ch).join('') : hex
  return [0.2126, 0.7152, 0.0722].reduce((sum, coefficient, i) => {
    const value = parseInt(expanded.slice(2 * i, 2 * i + 2), 16) / 255
    const linear = value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
    return sum + coefficient * linear
  }, 0)
}

describe('Shared desktop and touch palette and toolbar', () => {
  for (const [i, scheme] of ['light', 'dark'].entries()) {
    it('preserves text, semantic and focus contrast in ' + scheme, () => {
      const block = palette.split(':root')[i + 1] ?? ''
      const tones = new Map(Array.from(block.matchAll(/--p2-([a-z-]+):\s*#([\da-f]+);/gi),
        ([, name, hex]) => [name, lightness(hex)] as const))
      function compare(fg: string, bg: string, minimum: number) {
        const a = tones.get(fg)!
        const b = tones.get(bg)!
        expect((Math.max(a, b) + .05) / (Math.min(a, b) + .05), fg + ' on ' + bg).toBeGreaterThanOrEqual(minimum)
      }
      for (const bg of ['bg', 'surface', 'subtle', 'hover']) {
        for (const fg of ['ink', 'muted', 'accent', 'danger', 'wait', 'ok']) compare(fg, bg, 4.5)
        for (const fg of ['icon', 'ring']) compare(fg, bg, 3)
      }
      compare('on-primary', 'primary', 4.5)
      compare('on-primary', 'ok', 3) // Completed column checkmark.
    })
  }
  it('uses one decorative glyph per destination without duplicating controls or losing their accessible names', () => {
    const rail = renderToStaticMarkup(createElement(AppRail, { mainView: 'daily', chatOpen: true, workspaceScreens: SCREENS }))
    const header = renderToStaticMarkup(createElement(PageHeader, {
      connected: true, paused: false, onlineWorkers: 1, workerTotal: 1,
      counts: countMissionBuckets([]), title: '全部任务',
    }))
    expect(rail.match(/aria-current="page"/g)).toHaveLength(1)
    for (const name of ['工作', '对话', '插件', '定时任务', '反馈问题与建议', '设置', 'Magpie 官方工作台', '工作选项']) {
      expect((rail + header).split('aria-label="' + name + '"')).toHaveLength(2)
    }
    const spaces = rail.split('<button').filter(button => button.includes('data-space='))
    expect(spaces).toHaveLength(4)
    for (const button of spaces) {
      const glyphs = button.split('</button>')[0]?.match(/<svg[^>]*>/g) ?? []
      expect(glyphs).toHaveLength(1)
      expect(glyphs[0]).toContain('mc-rail__glyph')
      expect(glyphs[0]).toContain('viewBox="0 0 24 24"')
      expect(glyphs[0]).toContain('width="18"')
      expect(glyphs[0]).toContain('aria-hidden="true"')
    }
    // The registry must preserve distinct destinations when labels collapse.
    for (const name of ['board', 'conversation', 'extensions', 'schedule', 'preferences']) {
      expect(rail.split('lucide-pivot-' + name)).toHaveLength(2)
    }
    const feedback = rail.split('data-action-id="feedback"')[1]?.split('</button>')[0]
    expect(feedback?.match(/<svg/g)).toHaveLength(1)
    expect(feedback).toContain('lucide-pivot-feedback')
    expect(feedback).not.toContain('mc-wide-glyph')
    expect(header.match(/lucide-ellipsis/g)).toHaveLength(1)
    expect(header).not.toContain('mc-touch-glyph')
  })
})
