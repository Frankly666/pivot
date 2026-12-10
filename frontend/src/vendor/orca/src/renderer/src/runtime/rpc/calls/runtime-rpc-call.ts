/* Pivot2 vendor bridge for Orca's runtime RPC call entry point.
 * Orca: src/renderer/src/runtime/rpc/calls/runtime-rpc-call.ts
 * Pivot2 has no Electron runtime / paired host RPC. Calls reject instead of inventing a result.
 * The vendored agents settings UI keeps its own local display structure; writes are a documented gap. */
import { createRuntimeRpcAbortError } from './abortable-runtime-environment-call'
import { RuntimeRpcCallError } from './runtime-rpc-result'
import type { RuntimeClientTarget } from '../../../../../shared/remote-runtime/host-catalog/runtime-client-target'
import type { RuntimeStatus } from '../../../../../shared/remote-runtime/session-graph/runtime-session-contracts'
import type {
  RuntimeRpcResponse,
  RuntimeRpcSuccess
} from '../../../../../shared/remote-runtime/rpc/runtime-rpc-envelope'

type RuntimeRpcCallOptions = {
  timeoutMs?: number
  suppressFeatureInteraction?: boolean
  reuseRecentCompatibilityFailure?: boolean
  skipCompatibilityCheck?: boolean
  signal?: AbortSignal
  abortableLocal?: boolean
  admissionSignal?: AbortSignal
  expectedEnvironmentPairingRevision?: number
  expectedEnvironmentRuntimeId?: string
  beforeSend?: () => void
  paramsForStatus?: (status: RuntimeStatus | null) => unknown
  background?: boolean
  wake?: boolean
  orchestrationRequestId?: string
}

const UNAVAILABLE = 'Orca Electron runtime RPC unavailable in Pivot2'

export async function callRuntimeRpc<TResult>(
  _target: RuntimeClientTarget,
  _method: string,
  _params?: unknown,
  options: RuntimeRpcCallOptions = {}
): Promise<TResult> {
  if (options.signal?.aborted || options.admissionSignal?.aborted) {
    throw createRuntimeRpcAbortError()
  }
  throw new RuntimeRpcCallError(
    { id: '', ok: false, error: { code: 'unavailable', message: UNAVAILABLE } } as RuntimeRpcResponse<TResult>,
    { kind: 'local' }
  )
}

export async function callRuntimeRpcResponse<TResult>(
  _target: RuntimeClientTarget,
  _method: string,
  _params?: unknown,
  options: RuntimeRpcCallOptions = {}
): Promise<RuntimeRpcSuccess<TResult>> {
  if (options.signal?.aborted || options.admissionSignal?.aborted) {
    throw createRuntimeRpcAbortError()
  }
  options.beforeSend?.()
  throw new RuntimeRpcCallError(
    { id: '', ok: false, error: { code: 'unavailable', message: UNAVAILABLE } } as RuntimeRpcResponse<TResult>,
    { kind: 'local' }
  )
}
