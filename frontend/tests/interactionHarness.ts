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
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { createRoot } = await import('react-dom/client')

export { document, setCoarsePointer } from './fakeDom'
export type { FakeEvent }

export async function mount(element: ReactElement): Promise<{ host: FakeNode; rerender: (next: ReactElement) => Promise<void>; unmount: () => void }> {
  const host = document.body.appendChild(document.createElement('div'))
  const root = createRoot(host as unknown as Element)
  await act(async () => { root.render(element) })
  return {
    host,
    rerender: async (next: ReactElement) => { await act(async () => { root.render(next) }) },
    unmount: () => act(() => root.unmount()),
  }
}

export async function fire(node: FakeNode, type: string, init: Partial<FakeEvent> = {}): Promise<FakeEvent> {
  let event: FakeEvent | null = null
  await act(async () => { event = node.dispatch(type, init) })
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
