import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { SurfacePlaceholder } from '../src/ui/SurfacePlaceholder'
import { PluginState } from '../src/plugins/shared/PluginPage'
import { preloadSettingsPane, preloadView } from '../src/registry/plugins'

describe('SurfacePlaceholder', () => {
  it('renders monochrome layout-matched skeleton variants with status labels', () => {
    for (const variant of ['board', 'list', 'chat', 'settings', 'settings-pane', 'embed', 'compact'] as const) {
      const html = renderToStaticMarkup(createElement(SurfacePlaceholder, { variant, label: `正在加载 ${variant}` }))
      expect(html).toContain(`data-surface-placeholder="${variant}"`)
      expect(html).toContain('role="status"')
      expect(html).toContain(`正在加载 ${variant}`)
      expect(html).toContain('p2-skel--delayed')
    }
    const immediate = renderToStaticMarkup(createElement(SurfacePlaceholder, { variant: 'embed', label: '正在读取', immediate: true, overlay: true }))
    expect(immediate).toContain('p2-skel--immediate')
    expect(immediate).toContain('p2-skel--overlay')
  })

  it('renders inline and pill compact placeholders without full-page wrappers', () => {
    const inline = renderToStaticMarkup(createElement(SurfacePlaceholder, { variant: 'inline', label: '读取模型…' }))
    expect(inline).toContain('p2-skel--inline')
    expect(inline).toContain('读取模型…')
    const pill = renderToStaticMarkup(createElement(SurfacePlaceholder, { variant: 'pill', label: '正在打开计划…' }))
    expect(pill).toContain('p2-skel--pill')
    expect(pill).toContain('正在打开计划…')
  })

  it('renders skeleton rows inside PluginState loading variant', () => {
    const html = renderToStaticMarkup(createElement(PluginState, { variant: 'loading', compact: true, title: '正在读取插件目录…' }))
    expect(html).toContain('data-state-variant="loading"')
    expect(html).toContain('p2-skel__rows')
    expect(html).toContain('正在读取插件目录…')
    expect(html).toContain('aria-busy="true"')
  })

  it('handles unknown preload keys safely', () => {
    expect(() => preloadView('missing')).not.toThrow()
    expect(() => preloadSettingsPane('missing')).not.toThrow()
  })
})
