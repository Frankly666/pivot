import { createElement, type ReactNode } from 'react'
import { describe, expect, it } from 'vitest'
import { LazySurface } from '../src/ui/LazySurface'
import { mount } from './interactionHarness'

function BrokenSurface(): ReactNode {
  throw new Error('dynamic chunk unavailable')
}

describe('lazy surface recovery', () => {
  it('turns a failed dynamic page into an actionable local error state', async () => {
    const { host, unmount } = await mount(createElement(LazySurface, { label: '插件', children: createElement(BrokenSurface) }), { settle: false })
    try {
      expect(host.querySelector('[data-surface-load-error]')).toBeTruthy()
      expect(host.textContent).toContain('插件暂时无法打开')
      expect(host.querySelector('button')?.textContent).toContain('重新加载')
    } finally {
      unmount()
    }
  })
})
