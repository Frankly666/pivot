import { readFileSync } from 'node:fs'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { InstallWindowRow } from '../src/features/settings/InstallWindowRow'
import { createInstallWindow, openPivotWindow } from '../src/features/settings/installWindow'

function fakeWindow(secure = true) {
  const display = Object.assign(new EventTarget(), { matches: false })
  const browser = Object.assign(new EventTarget(), {
    matchMedia: () => display,
    isSecureContext: secure,
    navigator: { standalone: false },
    location: new URL('http://intranet:3456/pivot2/?private=value#fragment'),
    open: vi.fn(),
  })
  return { browser, display, store: createInstallWindow(browser as unknown as Window) }
}

function offer(prompt: () => Promise<unknown>) {
  return Object.assign(new Event('beforeinstallprompt', { cancelable: true }), { prompt })
}

describe('Pivot window', () => {
  it('offers a temporary window and browser-specific instructions without a native prompt', () => {
    const html = renderToStaticMarkup(createElement(InstallWindowRow))
    for (const label of ['在独立窗口打开', '安装说明', '添加到程序坞', '添加到主屏幕', 'HTTPS']) {
      expect(html).toContain(label)
    }
    expect(html).not.toContain('>安装 Pivot<')
  })

  it('keeps intranet HTTP temporary and drops all URL parameters, fragments and opener access', () => {
    const { browser, store } = fakeWindow(false)
    browser.dispatchEvent(offer(vi.fn()))
    expect(store.snapshot()).toBe('insecure')
    openPivotWindow(browser as unknown as Window)
    expect(browser.open).toHaveBeenCalledWith('http://intranet:3456/pivot2/', '_blank',
      expect.stringContaining('popup,noopener,noreferrer'))
  })

  it('keeps the early event until a gesture and consumes it once, even if cancelled', async () => {
    const { browser, store } = fakeWindow()
    const prompt = vi.fn(async () => ({ outcome: 'dismissed' }))
    const event = offer(prompt)
    browser.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    expect(store.snapshot()).toBe('ready')
    expect(prompt).not.toHaveBeenCalled()
    await Promise.all([store.install(), store.install()])
    expect(prompt).toHaveBeenCalledOnce()
    expect(store.snapshot()).toBe('dismissed')
    browser.dispatchEvent(offer(async () => { throw new Error('prompt unavailable') }))
    await store.install()
    expect(store.snapshot()).toBe('failed')
  })

  it('distinguishes confirmation from installation and respects appinstalled during a prompt', async () => {
    const { browser, store } = fakeWindow()
    browser.dispatchEvent(Object.assign(offer(async () => {}), {
      userChoice: Promise.resolve({ outcome: 'accepted' }),
    }))
    await store.install()
    expect(store.snapshot()).toBe('accepted')
    browser.dispatchEvent(offer(async () => ({ outcome: 'accepted' })))
    const pending = store.install()
    browser.dispatchEvent(new Event('appinstalled'))
    await pending
    expect(store.snapshot()).toBe('installed')
  })

  it('recognizes both browser and iOS standalone windows', () => {
    const { browser, display, store } = fakeWindow()
    const listener = vi.fn()
    const off = store.subscribe(listener)
    display.matches = true
    display.dispatchEvent(new Event('change'))
    expect(store.snapshot()).toBe('standalone')
    off()
    display.matches = false
    display.dispatchEvent(new Event('change'))
    expect(listener).toHaveBeenCalledOnce()
    browser.navigator.standalone = true
    expect(store.snapshot()).toBe('standalone')
  })

  it('uses the authenticated, packaged assets path and a stable query-free launch URL', () => {
    const index = readFileSync(new URL('../index.html', import.meta.url), 'utf8')
    const manifestLink = index.match(/<link rel="manifest"[^>]*>/)?.[0]
    expect(manifestLink).toContain('crossorigin="use-credentials"')
    expect(manifestLink).toContain('href="/assets/pivot-v1.webmanifest"')
    const base = new URL('../public/assets/', import.meta.url)
    const manifest = JSON.parse(readFileSync(new URL('pivot-v1.webmanifest', base), 'utf8'))
    expect(manifest).toMatchObject({
      id: '/pivot2/', start_url: '/pivot2/', scope: '/pivot2/', display: 'standalone',
    })
    expect(index).toContain('href="/assets/pivot-v1-180.png"')
    for (const size of [180, 192, 512]) {
      const src = `pivot-v1-${size}.png`
      if (size !== 180) expect(manifest.icons).toContainEqual({ src, sizes: `${size}x${size}`, type: 'image/png' })
      const png = readFileSync(new URL(src, base))
      expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([size, size])
    }
  })
})
