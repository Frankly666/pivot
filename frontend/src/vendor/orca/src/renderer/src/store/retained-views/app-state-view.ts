/* Pivot2 vendor bridge for Orca's retained app-state view.
 * Orca: src/renderer/src/store/retained-views/app-state-view.ts
 * No retained views exist in Pivot2, so the hook always reads the vendor store above. */
import { createContext, useContext, useMemo, useSyncExternalStore } from 'react'
import type { StoreApi, UseBoundStore } from 'zustand'
import { useAppStore } from '../index'
import type { AppState } from '../types'

export type AppStateView = UseBoundStore<
  Pick<StoreApi<AppState>, 'getState' | 'getInitialState' | 'subscribe'>
>
export const AppStateViewContext = createContext<AppStateView | null>(null)

export function useAppStateView(): AppStateView {
  return useContext(AppStateViewContext) ?? useAppStore
}

export function useAppStateValue<T>(selector: (state: AppState) => T): T {
  return useAppStateView()(selector)
}

export function useAppStateViewActive(): boolean {
  return useAppStateView() === useAppStore
}

const subscribeNothing = (): (() => void) => () => {}

export function useAppViewExternalStore<T>(
  subscribe: (listener: () => void) => () => void,
  getSnapshot: () => T,
  getServerSnapshot: () => T = getSnapshot
): T {
  const store = useAppStateView()
  const active = store === useAppStore
  const frozen = useMemo(() => {
    if (active) return null
    const snapshot = getSnapshot()
    return () => snapshot
  }, [store])
  return useSyncExternalStore(
    active ? subscribe : subscribeNothing,
    frozen ?? getSnapshot,
    frozen ?? getServerSnapshot
  )
}
