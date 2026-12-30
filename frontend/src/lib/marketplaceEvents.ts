export interface CapabilitiesRefresh {
  readonly capabilities?: boolean
  readonly plugins?: boolean
}

type Listener = (detail: CapabilitiesRefresh) => void
const listeners = new Set<Listener>()

export function emitCapabilitiesRefresh(detail: CapabilitiesRefresh): void {
  for (const listener of listeners) listener(detail)
}

export function onCapabilitiesRefresh(listener: Listener): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
