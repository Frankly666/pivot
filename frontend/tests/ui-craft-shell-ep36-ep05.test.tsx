import { createElement, Fragment } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { computeRippleDelay, computeRippleNudge } from '../src/registry/useRailDrag'
import { computeVerticalScrollFadeState } from '../src/ui/overflowCraft'
import { shouldAutoCollapseDailySidebar, shouldAutoCollapseWorkPanel } from '../src/features/shell/sidebarAutoCollapse'
import { CraftToastHost } from '../src/ui/CraftToast'
import { DailyHistorySidebar } from '../src/plugins/daily/DailyHistorySidebar'
import { useDailyThreads } from '../src/entities/conversation/useDailyThreads'
import type { KernelTransport } from '../src/lib/transport'
import { fire, mount } from './interactionHarness'

function DailyArchiveHarness({ transport }: { transport: KernelTransport }) {
  const state = useDailyThreads(transport, 't1', vi.fn(), false)
  return createElement(Fragment, null,
    createElement(CraftToastHost),
    createElement(DailyHistorySidebar, {
      threads: state.threads, activeId: 't1', threadsReady: state.threadsReady, error: state.error,
      onReload: state.reload, onSelect: vi.fn(), onNew: vi.fn(), canManage: true,
      onUpdateThread: (threadId, patch) => state.updateThreadMeta(threadId, patch),
    }),
  )
}

describe('UI craft shell expansion', () => {
  it('computes the Ep 005 ripple curve and delay', () => {
    expect(computeRippleNudge(0)).toBe(10)
    expect(computeRippleNudge(2)).toBeCloseTo(4.9)
    expect(computeRippleDelay(0)).toBe(0)
    expect(computeRippleDelay(3)).toBe(72)
  })

  it('auto-collapses the work and Daily sidebars at their thresholds', () => {
    expect(shouldAutoCollapseWorkPanel(1279, true)).toBe(true)
    expect(shouldAutoCollapseWorkPanel(1280, true)).toBe(false)
    expect(shouldAutoCollapseWorkPanel(1479, true, true)).toBe(true)
    expect(shouldAutoCollapseWorkPanel(1479, true, false)).toBe(false)
    expect(shouldAutoCollapseDailySidebar(1099, true)).toBe(true)
    expect(shouldAutoCollapseDailySidebar(1100, true)).toBe(false)
  })

  it('calculates vertical fade bounds and overflow', () => {
    expect(computeVerticalScrollFadeState(0, 300, 300)).toEqual({ canScrollUp: false, canScrollDown: false, overflow: 0 })
    expect(computeVerticalScrollFadeState(12, 300, 600)).toEqual({ canScrollUp: true, canScrollDown: true, overflow: 300 })
    expect(computeVerticalScrollFadeState(300, 300, 600)).toEqual({ canScrollUp: true, canScrollDown: false, overflow: 300 })
  })

  it('emits exactly one archive undo toast via useDailyThreads and restores on undo', async () => {
    const thread = { id: 't1', title: '对话', updated_at: new Date().toISOString() }
    const updateDailyThread = vi.fn(async (_id: string, patch: { archived?: boolean }) => ({ ...thread, archived: !!patch.archived }))
    const transport = {
      threads: vi.fn(async () => [thread]),
      updateDailyThread,
    } as unknown as KernelTransport
    const view = await mount(createElement(DailyArchiveHarness, { transport }))
    try {
      await fire(view.host.querySelector('[aria-label="归档对话"]')!, 'click')
      const toasts = view.host.querySelectorAll('.craft-toast')
      expect(toasts).toHaveLength(1)
      expect(toasts[0].textContent).toContain('已归档对话')
      await fire(view.host.querySelector('.craft-toast__undo')!, 'click')
      expect(updateDailyThread).toHaveBeenNthCalledWith(1, 't1', { archived: true })
      expect(updateDailyThread).toHaveBeenNthCalledWith(2, 't1', { archived: false })
    } finally {
      view.unmount()
    }
  })
})
