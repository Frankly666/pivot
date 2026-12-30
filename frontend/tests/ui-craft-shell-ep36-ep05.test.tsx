import { act, createElement, Fragment } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { computeRippleDelay, computeRippleNudge, useRailDrag } from '../src/registry/useRailDrag'
import { computeVerticalScrollFadeState } from '../src/ui/overflowCraft'
import { shouldAutoCollapseDailySidebar, shouldAutoCollapseWorkPanel } from '../src/features/shell/sidebarAutoCollapse'
import { CraftToastHost } from '../src/ui/CraftToast'
import { DailyHistorySidebar } from '../src/plugins/daily/DailyHistorySidebar'
import { useDailyThreads } from '../src/entities/conversation/useDailyThreads'
import type { KernelTransport } from '../src/lib/transport'
import { fire, mount, type FakeEvent } from './interactionHarness'

function RailDragHarness({ onCommit, longPressMs = 240, onRef }: {
  onCommit: (from: number, to: number) => void
  longPressMs?: number
  onRef?: (api: { suppressClick: { current: boolean } }) => void
}) {
  const drag = useRailDrag(onCommit, { longPressMs, moveThresholdPx: 6 })
  onRef?.({ suppressClick: drag.suppressClick })
  return createElement('div', { 'data-order-list': '' },
    [0, 1, 2].map(index => createElement('button', {
      key: index,
      type: 'button',
      'data-order-slot': String(index),
      ...drag.position(index),
      ...drag.handle(index),
    }, `Item ${index}`)),
  )
}

function stubListRects(list: { scrollTop?: number; getBoundingClientRect?: () => unknown; querySelectorAll: (sel: string) => unknown[] }) {
  Object.assign(list, {
    scrollTop: 0,
    getBoundingClientRect: () => ({ top: 0, bottom: 160, left: 0, right: 56, width: 56, height: 160 }),
  })
  list.querySelectorAll('[data-order-slot]').forEach((slot, index) => {
    const top = index * 44
    Object.assign(slot as object, {
      closest: (selector: string) => (selector === '[data-order-list]' ? list : null),
      getBoundingClientRect: () => ({ top, bottom: top + 40, left: 0, right: 56, width: 56, height: 40 }),
      setPointerCapture: vi.fn(),
      style: { transform: '', removeProperty: vi.fn() },
    })
  })
  Object.assign(list, {
    classList: { contains: () => false },
  })
}

const ptr = (init: Record<string, unknown>) => init as Partial<FakeEvent>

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

  it('keeps quick clicks clean, lifts on long-press without drop line, and commits on drag', async () => {
    const onCommit = vi.fn()
    let api!: { suppressClick: { current: boolean } }
    const view = await mount(createElement(RailDragHarness, { onCommit, longPressMs: 60, onRef: next => { api = next } }), { settle: false })
    try {
      const list = view.host.querySelector('[data-order-list]')!
      stubListRects(list)
      const first = list.querySelector('[data-order-slot="0"]')!

      // 1. Quick click (< longPressMs, < 6px): no lift, no drop line, suppressClick stays false
      await act(async () => { first.dispatch('pointerdown', ptr({ button: 0, isPrimary: true, pointerId: 1, clientX: 20, clientY: 20 })) })
      expect(first.getAttribute('data-lifted')).toBeNull()
      expect(list.querySelector('[data-rail-drop-line]')).toBeNull()
      await act(async () => { first.dispatch('pointerup', ptr({ pointerId: 1, clientX: 21, clientY: 22 })) })
      expect(api.suppressClick.current).toBe(false)
      expect(onCommit).not.toHaveBeenCalled()

      // 2. Stationary long-press: lifts & suppresses click, but keeps drop line hidden until slot changes
      await act(async () => { first.dispatch('pointerdown', ptr({ button: 0, isPrimary: true, pointerId: 2, clientX: 20, clientY: 20 })) })
      expect(first.getAttribute('data-lifted')).toBeNull()
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 90)) })
      expect(first.getAttribute('data-lifted')).toBeTruthy()
      expect(api.suppressClick.current).toBe(true)
      expect(list.querySelector('[data-rail-drop-line]')).toBeNull()
      await act(async () => { first.dispatch('pointerup', ptr({ pointerId: 2, clientX: 20, clientY: 20 })) })
      expect(first.getAttribute('data-lifted')).toBeNull()
      expect(onCommit).not.toHaveBeenCalled()

      // 3. Drag >= 6px to slot 2: lifts, paints drop line, commits reorder on release
      await act(async () => { first.dispatch('pointerdown', ptr({ button: 0, isPrimary: true, pointerId: 3, clientX: 20, clientY: 20 })) })
      await act(async () => { first.dispatch('pointermove', ptr({ pointerId: 3, clientX: 20, clientY: 110 })) })
      expect(first.getAttribute('data-lifted')).toBeTruthy()
      expect(list.querySelector('[data-rail-drop-line]')).toBeTruthy()
      await act(async () => { first.dispatch('pointerup', ptr({ pointerId: 3, clientX: 20, clientY: 110 })) })
      expect(onCommit).toHaveBeenCalledWith(0, 2)
    } finally {
      view.unmount()
    }
  })
})
