import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const css = readFileSync(new URL('../src/styles/materials.css', import.meta.url), 'utf8')

// Check the authored palette. Browser checks are still needed for opacity,
// blending, focus, portal inheritance and styles contributed by other sheets.
function literals(selector: string) {
  const block = css.split(selector + ' {')[1]?.split('}')[0] ?? ''
  return Object.fromEntries([...block.matchAll(/--p2-([\w-]+):\s*#([0-9a-f]{3,6});/gi)]
    .map(([, key, value]) => [key, value]))
}

function luminance(hex: string) {
  const full = hex.length === 3 ? [...hex].map(x => x + x).join('') : hex
  const [r, g, b] = [0, 2, 4].map(offset => {
    const n = parseInt(full.slice(offset, offset + 2), 16) / 255
    return n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4
  })
  return r * 0.2126 + g * 0.7152 + b * 0.0722
}

describe('material text contrast', () => {
  for (const mode of ['', '.dark']) {
    for (const material of ['A', 'B', 'C']) {
      it(`${mode || 'light'} / ${material} keeps primary controls and reading surfaces legible`, () => {
        const palette: Record<string, string> = {}
        for (const variant of mode ? ['', mode] : ['']) {
          Object.assign(palette, literals(`:root${variant}[data-material]`))
          if (material !== 'A') Object.assign(palette, literals(`:root${variant}[data-material="${material}"]`))
        }
        function check(fg: string, bg: string) {
          const a = luminance(palette[fg])
          const b = luminance(palette[bg])
          expect((Math.max(a,b) + 0.05) / (Math.min(a,b) + 0.05), fg + ' on ' + bg).toBeGreaterThanOrEqual(4.5)
        }
        for (const bg of ['bg', 'surface', 'lane']) {
          for (const fg of ['ink', 'muted', 'accent', 'ok', 'wait', 'danger']) check(fg, bg)
        }
        check('on-primary', 'primary')
        check('accent', 'selected')
      })
    }
  }
})
