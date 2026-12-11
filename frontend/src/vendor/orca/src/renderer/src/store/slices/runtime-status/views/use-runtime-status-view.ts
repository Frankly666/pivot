/* Pivot2 vendor bridge for Orca's runtime-host status view hooks.
 * Orca: src/renderer/src/store/slices/runtime-status/views/use-runtime-status-view.ts
 * Pivot2 has no Electron runtime-host catalog, so status selectors report absence and the
 * joined app-state/status selector runs against the vendor store alone. */
import { useSyncExternalStore } from 'react'
import type { RuntimeEnvironmentStatus } from '../../../../../../shared/remote-runtime/host-status/runtime-host-status'
import { useAppStateView, useAppStateViewActive } from '../../../retained-views/app-state-view'
import type { AppState } from '../../../types'

export {
  useAppStoreWithHostStatuses,
  useAppStateValueWithHostStatuses
} from './use-app-store-with-host-statuses'

export function useRuntimeHostDisconnected(): boolean {
  return false
}

export function useRuntimeStatusByEnvironmentId(): Record<string, RuntimeEnvironmentStatus> {
  return {}
}

export function useRuntimeHostStatusSelector<T>(
  _environmentId: string | null | undefined,
  select: (entry: RuntimeEnvironmentStatus | undefined) => T
): T {
  return select(undefined)
}

export function useRuntimeHostStatusViewSelector<T>(
  _environmentId: string | null | undefined,
  select: (entry: RuntimeEnvironmentStatus | undefined) => T
): T {
  return select(undefined)
}

export function usePairedRuntimeParkingEnvironmentIds(): readonly string[] {
  return []
}

export function subscribeRuntimeHostConnectionState(): () => void {
  return () => {}
}

/** Joined selector's stand-in: no host statuses to publish. */
export function useAppStateValueWithNoStatuses<T>(selector: (state: AppState) => T): T {
  return useAppStateView()(selector)
}

export function useStableExternalStore<T>(getSnapshot: () => T): T {
  const active = useAppStateViewActive()
  return useSyncExternalStore(
    () => () => {},
    getSnapshot,
    active ? getSnapshot : getSnapshot
  )
}
