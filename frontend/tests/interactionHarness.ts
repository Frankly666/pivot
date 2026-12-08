/**
 * React 19 client harness for interaction tests (Vitest runs in Node without jsdom).
 * The fake DOM double is installed here before react-dom/client is dynamically imported.
 * `mount` renders an element and returns a live host; `fire` dispatches a native-style event
 * through the same bubble path React uses, wrapped in `act` so state updates are flushed.
 */
import { act, createElement, type ReactElement } from 'react'
import type { FakeNode } from './fakeDom'
import { document, installFakeDom, type FakeEvent } from './fakeDom'

installFakeDom()
// Motion's JS animation clock needs a frame driver; Node has no requestAnimationFrame.
// The fake DOM has no real layout, so projection snapshots are zero boxes.
if (typeof globalThis.requestAnimationFrame === 'undefined') {
  Object.assign(globalThis, {
    requestAnimationFrame: (callback: FrameRequestCallback) => setTimeout(() => callback(performance.now()), 16) as unknown as number,
    cancelAnimationFrame: (id: number) => clearTimeout(id),
  })
}
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { createRoot } = await import('react-dom/client')
// Load the lazily-fetched layout feature once so interaction tests don't race its import.
const { preloadFeatures } = await import('motion/react')
await preloadFeatures()

export { document, setCoarsePointer } from './fakeDom'


/** Document-level capture event (outside press / Esc) wrapped in act so React flushes. */
export async function fireDocument(type: string, target: FakeNode, init: Partial<FakeEvent> = {}): Promise<FakeEvent> {
  let event: FakeEvent | null = null
  await act(async () => { event = document.dispatchDocument(type, { ...init, target }) })
  return event!
}
export type { FakeEvent }

export async function mount(element: ReactElement, options: { readonly settle?: boolean } = {}): Promise<{ host: FakeNode; rerender: (next: ReactElement) => Promise<void>; unmount: () => void }> {
  const host = document.body.appendChild(document.createElement('div'))
  const root = createRoot(host as unknown as Element)
  await act(async () => { root.render(element) })
  return {
    host,
    rerender: async (next: ReactElement) => {
      await act(async () => { root.render(next) })
      // Exit / layout animations finish on Motion's frame clock, so let them settle;
      // callers that assert on in-flight presence can opt out.
      if (options.settle !== false) await new Promise((resolve) => setTimeout(resolve, 240))
    },
    unmount: () => act(() => root.unmount()),
  }
}

export async function fire(node: FakeNode, type: string, init: Partial<FakeEvent> = {}): Promise<FakeEvent> {
  let event: FakeEvent | null = null
  await act(async () => { event = node.dispatch(type, init) })
  // Motion's JS animations need wall-clock frames to reach their exit callbacks.
  await new Promise((resolve) => setTimeout(resolve, 240))
  return event!
}

/**
 * Simulate a user typing into a controlled field: set the value through the prototype
 * setter so React's value tracker still sees a change, then dispatch `input`.
 */
export async function type(node: FakeNode, value: string): Promise<FakeEvent> {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), 'value')!.set!
  setter.call(node, value)
  return fire(node, 'input')
}

export const el = createElement
