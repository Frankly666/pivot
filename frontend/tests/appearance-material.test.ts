import { afterEach, describe, expect, it, vi } from 'vitest'

async function boot(values: Record<string, string> = {}, blocked = false) {
  const data = new Map(Object.entries(values))
  const storage = {
    getItem(key: string) {
      if (blocked) throw new Error('Storage unavailable')
      return data.get(key) ?? null
    },
    setItem(key: string, value: string) {
      if (blocked) throw new Error('Storage unavailable')
      data.set(key, value)
    },
  }
  let dark = true
  const media = new EventTarget()
  const target = new EventTarget()
  const html = { dataset: {} as DOMStringMap, style: { colorScheme: '' }, classList: { toggle: vi.fn() } }
  vi.stubGlobal('window', Object.assign(target, {
    localStorage: storage,
    matchMedia: () => Object.assign(media, { matches: dark }),
  }))
  const themeColor = { setAttribute: vi.fn() }
  vi.stubGlobal('document', {
    documentElement: html,
    querySelector: (selector: string) => selector === 'meta[name=theme-color]' ? themeColor : null,
  })
  const app = await import('../src/lib/appearance')
  const prefs = await import('../src/lib/prefs')
  app.watchAppearance()
  prefs.paintTheme(prefs.loadTheme())
  return {
    app, prefs, data, html, themeColor,
    sync(key: string | null) {
      target.dispatchEvent(Object.assign(new Event('storage'), { key, storageArea: storage }))
    },
    system(value: boolean) {
      dark = value
      media.dispatchEvent(new Event('change'))
    },
  }
}
afterEach(() => { vi.unstubAllGlobals(); vi.resetModules() })

describe('material preferences', () => {
  it.each(['light-paper', 'light-pure', 'light-frost', 'light'])('keeps %s independent of material and mode', async theme => {
    const { app, html, data, system, themeColor } = await boot({ 'pivot2.theme': theme })
    expect(html.dataset).toMatchObject({ material: 'A', theme })
    expect(data.size).toBe(1)
    app.setDisplayOption('material', 'C')
    system(false)
    expect(html.style.colorScheme).toBe('light')
    expect(themeColor.setAttribute).toHaveBeenLastCalledWith('content', '#fafafa')
    app.setAppearanceMode('dark')
    expect(themeColor.setAttribute).toHaveBeenLastCalledWith('content', '#111111')
    system(false)
    expect(html.style.colorScheme).toBe('dark')
    expect(Object.fromEntries(data)).toEqual({ 'pivot2.theme': theme, 'pivot2.material': 'C', 'pivot2.appearanceMode': 'dark' })
  })

  it('tracks other tabs and recovers defaults on invalid, removed and cleared keys without rewriting them', async () => {
    const { app, html, data, sync } = await boot({ 'pivot2.material': 'unknown', 'pivot2.theme': 'custom' })
    expect(html.dataset.material).toBe('A')
    expect(data.get('pivot2.theme')).toBe('custom')
    expect(data.get('pivot2.material')).toBe('unknown')
    data.set('pivot2.material', 'B')
    sync('pivot2.material')
    expect(html.dataset.material).toBe('B')
    data.delete('pivot2.material')
    sync('pivot2.material')
    expect(html.dataset.material).toBe('A')
    app.setDisplayOption('highContrast', true)
    app.setDisplayOption('reduceMotion', true)
    app.setDisplayOption('density', 'compact')
    app.setAppearanceMode('light')
    expect(html.dataset).toMatchObject({ contrast: 'high', density: 'compact', reducedMotion: 'true' })
    data.clear()
    sync(null)
    expect(html.dataset).toMatchObject({ contrast: 'normal', density: 'default', reducedMotion: 'false' })
    expect(app.getAppearanceMode()).toBe('system')
    expect(data.size).toBe(0)
  })

  it('still applies changes when storage is disabled', async () => {
    const { app, html, data } = await boot({}, true)
    expect(html.style.colorScheme).toBe('dark')
    app.setDisplayOption('material', 'B')
    app.setAppearanceMode('light')
    expect(html.dataset.material).toBe('B')
    expect(html.style.colorScheme).toBe('light')
    expect(data.size).toBe(0)
  })
})
