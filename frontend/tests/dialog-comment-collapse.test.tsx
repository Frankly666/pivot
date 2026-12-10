/**
 * Step3 dialog rework · the comment-collapse stub must notify React.
 *
 * Donor: packages/core/issues/stores/comment-collapse-store.ts is a zustand
 * `create()` store, so `toggle` re-renders subscribers. Pivot's stub
 * (stubs/core/issues/stores.ts) is a plain Map + useSyncExternalStore.
 *
 * These tests mount a component that reads the store the way comment-card.tsx
 * :1394-1413 does — same hook calls, same `userToggledOpenRef` gate — then
 * toggle it and assert the DOM actually changes: collapsed → the body is
 * gone, expanded → it is back, and the one-shot reveal runs on the expand
 * only.
 *
 * The store is module-level (the donor's is persisted), so each test uses its
 * own comment id instead of resetting it.
 */
import { describe, expect, it, vi } from 'vitest'
import { createElement, useLayoutEffect, useRef, useCallback } from 'react'
import { act } from 'react'
import { mount } from './interactionHarness'

/** Spy the reveal so we can assert it ran without a real WAAPI element. */
const reveal = vi.hoisted(() => vi.fn((_element: unknown, _duration: number, _translate?: number) => ({ cancel() {} })))
vi.mock('../src/vendor/multica/product/shims/use-run-comment-motion', () => ({
  revealElement: reveal,
  useRunCommentMotion: () => ({ current: null }),
}))

const { useCommentCollapseStore } = await import('../src/vendor/multica/stubs/core/issues/stores')

const ISSUE = 'issue-a'
/** Every toggle identity a render saw, to assert it is stable across renders. */
const seenToggles: unknown[] = []

function Probe({ commentId }: { readonly commentId: string }) {
  const isCollapsed = useCommentCollapseStore((s: any) => s.isCollapsed(ISSUE, commentId))
  const toggleCollapse = useCommentCollapseStore((s: any) => s.toggle)
  seenToggles.push(toggleCollapse)
  const open = !isCollapsed
  const bodyRevealRef = useRef<HTMLDivElement>(null)
  const userToggledOpenRef = useRef(false)
  const handleToggle = useCallback(() => {
    userToggledOpenRef.current = true
    toggleCollapse(ISSUE, commentId)
  }, [toggleCollapse, commentId])
  useLayoutEffect(() => {
    if (!userToggledOpenRef.current) return
    userToggledOpenRef.current = false
    if (!open) return
    const anim = reveal(bodyRevealRef.current, 150, -3)
    return () => { anim?.cancel() }
  }, [open])
  return createElement(
    'div',
    null,
    createElement('button', { type: 'button', 'aria-expanded': String(open), onClick: handleToggle }, 'toggle'),
    open ? createElement('div', { ref: bodyRevealRef, id: 'body' }, '正文') : null,
  )
}

const text = (host: any): string => host.textContent ?? ''
const button = (host: any) => host.querySelectorAll('button')[0]
const click = (node: any) => act(async () => { node.dispatch('click', {}) })

describe('useCommentCollapseStore notifies React', () => {
  it('starts expanded, with no reveal on first mount', async () => {
    reveal.mockClear()
    const { host, unmount } = await mount(createElement(Probe, { commentId: 'c-mount' }))
    expect(text(host)).toContain('正文')
    expect(button(host).getAttribute('aria-expanded')).toBe('true')
    expect(reveal).not.toHaveBeenCalled()
    await unmount()
  })

  it('collapsing removes the body and does NOT reveal', async () => {
    reveal.mockClear()
    const { host, unmount } = await mount(createElement(Probe, { commentId: 'c-collapse' }))
    await click(button(host))
    expect(text(host)).not.toContain('正文')
    expect(host.querySelectorAll('[id="body"]')).toHaveLength(0)
    expect(button(host).getAttribute('aria-expanded')).toBe('false')
    expect(reveal).not.toHaveBeenCalled()
    await unmount()
  })

  it('expanding brings the body back and reveals it once', async () => {
    reveal.mockClear()
    const { host, unmount } = await mount(createElement(Probe, { commentId: 'c-expand' }))
    const toggle = button(host)

    await click(toggle)
    expect(text(host)).not.toContain('正文')
    expect(reveal).not.toHaveBeenCalled()

    await click(toggle)
    expect(text(host)).toContain('正文')
    expect(button(host).getAttribute('aria-expanded')).toBe('true')
    expect(reveal).toHaveBeenCalledTimes(1)
    // the element the reveal was handed is the mounted body node
    expect(reveal.mock.calls[0]![0]).toBe(host.querySelectorAll('[id="body"]')[0])
    await unmount()
  })

  it('collapsed state is keyed by issue + comment', async () => {
    const { host, rerender, unmount } = await mount(createElement(Probe, { commentId: 'c-key-1' }))
    await click(button(host))
    expect(text(host)).not.toContain('正文')

    // A different comment id in the same issue is unaffected.
    await rerender(createElement(Probe, { commentId: 'c-key-2' }))
    expect(text(host)).toContain('正文')
    expect(button(host).getAttribute('aria-expanded')).toBe('true')
    await unmount()
  })

  it('toggle keeps a stable identity across renders', async () => {
    seenToggles.length = 0
    const { host, unmount } = await mount(createElement(Probe, { commentId: 'c-identity' }))
    const toggle = button(host)
    await click(toggle)
    await click(toggle)
    expect(seenToggles.length).toBeGreaterThan(2)
    expect(new Set(seenToggles).size).toBe(1)
    await unmount()
  })
})
