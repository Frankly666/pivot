/* Pivot2 vendor bridge for Orca's joined app-state/host-status selector.
 * Orca: src/renderer/src/store/slices/runtime-status/views/use-app-store-with-host-statuses.ts
 * No host statuses exist here: the selector receives an empty status map over the vendor store. */
import { useCallback, useRef, useSyncExternalStore } from 'react'
import { useAppStateView, useAppStateViewActive } from '../../../retained-views/app-state-view'
import type { AppState } from '../../../types'
import type { RuntimeStatuses } from './runtime-status-owner'

type HostStatusesSelector<T> = (state: AppState, statuses: RuntimeStatuses) => T
const EMPTY_STATUSES = {} as RuntimeStatuses
const subscribeNothing = (): (() => void) => () => {}

export function useAppStoreWithHostStatuses<T>(
  selector: HostStatusesSelector<T>,
  equality: (a: T, b: T) => boolean = Object.is
): T {
  return useViewWithHostStatuses(useAppStateView(), useAppStateViewActive(), selector, equality)
}

export function useAppStateValueWithHostStatuses<T>(
  selector: HostStatusesSelector<T>,
  equality: (a: T, b: T) => boolean = Object.is
): T {
  return useViewWithHostStatuses(useAppStateView(), useAppStateViewActive(), selector, equality)
}

function useViewWithHostStatuses<T>(
  view: ReturnType<typeof useAppStateView>,
  live: boolean,
  selector: HostStatusesSelector<T>,
  equality: (a: T, b: T) => boolean
): T {
  const selection = useRef<{ value: T } | null>(null)
  const getSnapshot = useCallback((): T => {
    const next = selector(view.getState(), EMPTY_STATUSES)
    const cached = selection.current
    if (!cached) {
      selection.current = { value: next }
      return next
    }
    if (!equality(cached.value, next)) cached.value = next
    return cached.value
  }, [view, selector, equality])
  return useSyncExternalStore(
    live ? subscribeNothing : subscribeNothing,
    getSnapshot,
    getSnapshot
  )
}
