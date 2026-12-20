import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import type { ConsoleDto } from '../src/contracts/api'
import MainSurface from '../src/features/shell/MainSurface'
import { hasNativeMagpie } from '../src/lib/cloud'
import { INITIAL_STATE } from '../src/lib/store'
import { TransportError } from '../src/lib/transport'

const CLOUD = 'meta[name="pivot-cloud"][content="1"]'
const INTRANET = 'meta[name="pivot-intranet-http"][content="1"]'
const NATIVE = 'meta[name="pivot-native-magpie"][content="/magpie/"]'
const SANDBOX = 'allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox'

function stubMeta(...selectors: string[]) {
  const present = new Set(selectors)
  vi.stubGlobal('document', {
    querySelector: (selector: string) => present.has(selector) ? {} : null,
  })
}

function props(onVerifyWorkbench: () => Promise<ConsoleDto> = vi.fn(async () => {
  throw new Error('native intranet embed must not read the workbench API')
})) {
  return {
    mainView: 'magpie' as const,
    onVerifyWorkbench,
    view: INITIAL_STATE,
    dispatch: {} as never,
    theme: 'light-frost' as const,
    settingsPane: '',
    onSettingsPaneChange: () => undefined,
    onClose: () => undefined,
    openWorkbench: () => undefined,
    runCardAction: async () => undefined,
    mission: {} as never,
    shellChrome: {} as never,
  }
}

afterEach(() => vi.unstubAllGlobals())

it('embeds the fixed same-origin Magpie page only with the exact native marker', () => {
  stubMeta(CLOUD, INTRANET, NATIVE)
  const html = renderToStaticMarkup(createElement(MainSurface, props()))
  expect(html).toContain('src="/magpie/"')
  expect(html).toContain('title="Magpie 官方工作台"')
  expect(html).toContain(`sandbox="${SANDBOX}"`)
  expect(html).not.toContain('cloud-setup')
})

it('requires both the cloud marker and the exact native meta value', () => {
  stubMeta(NATIVE)
  expect(hasNativeMagpie()).toBe(false)
  stubMeta(CLOUD)
  expect(hasNativeMagpie()).toBe(false)
  stubMeta(CLOUD, NATIVE)
  expect(hasNativeMagpie()).toBe(true)
})

it('keeps CloudSetup for intranet cloud instances without the native marker', () => {
  stubMeta(CLOUD, INTRANET)
  const html = renderToStaticMarkup(createElement(MainSurface, props()))
  expect(html).toContain('aria-label="Magpie 云端连接"')
  expect(html).not.toContain('src="/magpie/"')
})

it('keeps the existing local iframe flow when the cloud marker is absent', () => {
  stubMeta()
  const html = renderToStaticMarkup(createElement(MainSurface, props()))
  expect(html).toContain('title="Magpie 官方工作台"')
  expect(html).toContain('正在读取')
  expect(html).not.toContain('aria-label="Magpie 云端连接"')
})

it('mounts the fixed native iframe without calling the workbench API', async () => {
  const { mount, document } = await import('./interactionHarness')
  const original = document.querySelector
  const present = new Set([CLOUD, INTRANET, NATIVE])
  document.querySelector = ((selector: string) =>
    present.has(selector) ? document.createElement('meta') : null) as typeof document.querySelector
  const onVerifyWorkbench = vi.fn(async () => {
    throw new Error('native intranet embed must not read the workbench API')
  })
  try {
    const { host, unmount } = await mount(createElement(MainSurface, props(onVerifyWorkbench)), { settle: false })
    const iframe = host.querySelector('iframe')
    expect(iframe?.getAttribute('src')).toBe('/magpie/')
    expect(iframe?.getAttribute('title')).toBe('Magpie 官方工作台')
    expect(iframe?.getAttribute('sandbox')).toBe(SANDBOX)
    expect(onVerifyWorkbench).not.toHaveBeenCalled()
    unmount()
  } finally {
    document.querySelector = original
  }
})

it('surfaces authentication failures instead of masking them as embed errors', async () => {
  stubMeta()
  const { mount } = await import('./interactionHarness')
  const onVerifyWorkbench = vi.fn(async () => {
    throw new TransportError('当前浏览器尚未登录本机工作台，请运行 ./pivot login 完成登录。', 403)
  })
  const { host, unmount } = await mount(createElement(MainSurface, props(onVerifyWorkbench)))
  expect(host.textContent).toContain('未登录')
  expect(host.textContent).toContain('当前浏览器尚未登录本机工作台')
  expect(host.textContent).not.toContain('无法读取工作台配置')
  unmount()
})

it('follows the resolved appearance mode reactively for MagpieNativePage and WorkbenchModal', async () => {
  const { mount, document } = await import('./interactionHarness')
  const { getAppearanceMode, setAppearanceMode } = await import('../src/lib/appearance')
  const { WorkbenchModal } = await import('../src/features/workbench/WorkbenchModal')
  const { act } = await import('react')
  const html = document.documentElement as unknown as { classList?: { toggle: (name: string, force?: boolean) => void } }
  const previousClassList = html.classList
  html.classList = { toggle: vi.fn() }
  const previousMode = getAppearanceMode()
  try {
    setAppearanceMode('dark')
    const verifyWithQuery = vi.fn(async () => ({
      state: 'ready' as const,
      embed_url: 'http://127.0.0.1:4321/magpie?embed=1',
      open_url: null,
      message: '',
    }))
    const native = await mount(createElement(MainSurface, props(verifyWithQuery)))
    expect(native.host.querySelector('iframe')?.getAttribute('src')).toBe('http://127.0.0.1:4321/magpie?embed=1&theme=dark')
    await act(async () => { setAppearanceMode('light') })
    expect(native.host.querySelector('iframe')?.getAttribute('src')).toBe('http://127.0.0.1:4321/magpie?embed=1&theme=light')
    native.unmount()

    setAppearanceMode('dark')
    const verifyPlain = vi.fn(async () => ({
      state: 'ready' as const,
      embed_url: 'http://127.0.0.1:4321/magpie',
      open_url: null,
      message: '',
    }))
    const modal = await mount(createElement(WorkbenchModal, {
      view: INITIAL_STATE,
      dispatch: {} as never,
      theme: 'light-frost' as const,
      onVerify: verifyPlain,
      onClose: () => undefined,
      onOpenModelSettings: () => undefined,
    }))
    expect(modal.host.querySelector('iframe')?.getAttribute('src')).toBe('http://127.0.0.1:4321/magpie?theme=dark')
    await act(async () => { setAppearanceMode('light') })
    expect(modal.host.querySelector('iframe')?.getAttribute('src')).toBe('http://127.0.0.1:4321/magpie?theme=light')
    modal.unmount()
  } finally {
    setAppearanceMode(previousMode)
    if (previousClassList) html.classList = previousClassList
    else delete html.classList
  }
})
