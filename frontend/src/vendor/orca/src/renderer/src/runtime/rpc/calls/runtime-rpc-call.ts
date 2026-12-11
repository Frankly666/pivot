/* Pivot2 vendor bridge for Orca's runtime RPC call entry point.
 * Orca: src/renderer/src/runtime/rpc/calls/runtime-rpc-call.ts
 *
 * Orca routes 'settings.mutateAgentLaunch' through the Electron runtime client to the main
 * process's client settings store. Pivot2 has no paired host or runtime client, so ONLY the
 * local host method the agents settings pane uses is answered here, by the same pure Orca
 * mutation helper applied to the browser-persisted settings. Everything else still refuses. */
import { createRuntimeRpcAbortError } from './abortable-runtime-environment-call'
import { RuntimeRpcCallError } from './runtime-rpc-result'
import type { RuntimeClientTarget } from '../../../../../shared/remote-runtime/host-catalog/runtime-client-target'
import type { RuntimeStatus } from '../../../../../shared/remote-runtime/session-graph/runtime-session-contracts'
import type {
  RuntimeRpcFailure,
  RuntimeRpcResponse,
  RuntimeRpcSuccess
} from '../../../../../shared/remote-runtime/rpc/runtime-rpc-envelope'
import type { AgentLaunchSettingsMutation } from '../../../../../shared/agent-launch/choices/agent-launch-settings'
import { persistLocalAgentLaunchMutation } from '@/store/local-agent-launch-mutation'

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

function failure<TResult>(message = UNAVAILABLE): RuntimeRpcFailure & RuntimeRpcResponse<TResult> {
  return { id: '', ok: false, error: { code: 'unavailable', message } }
}

function assertNotAborted(options: RuntimeRpcCallOptions): void {
  if (options.signal?.aborted || options.admissionSignal?.aborted) {
    throw createRuntimeRpcAbortError()
  }
}

function isLocalTarget(target: RuntimeClientTarget): boolean {
  return !target || (target as { kind?: string }).kind === 'local'
}

/** The local host answers two methods; the permission override notice uses 'settings.get'. */
async function localRpcResult<TResult>(method: string, params: unknown): Promise<TResult> {
  if (method === 'settings.get') {
    return {} as TResult
  }
  if (method === 'settings.mutateAgentLaunch' && params && typeof params === 'object') {
    return {
      settings: persistLocalAgentLaunchMutation(params as AgentLaunchSettingsMutation),
    } as TResult
  }
  throw new RuntimeRpcCallError(failure<TResult>(), { kind: 'local' })
}

export async function callRuntimeRpc<TResult>(
  target: RuntimeClientTarget,
  method: string,
  params?: unknown,
  options: RuntimeRpcCallOptions = {}
): Promise<TResult> {
  assertNotAborted(options)
  options.beforeSend?.()
  if (isLocalTarget(target)) {
    return localRpcResult<TResult>(method, params)
  }
  throw new RuntimeRpcCallError(failure<TResult>(), target)
}

export async function callRuntimeRpcResponse<TResult>(
  target: RuntimeClientTarget,
  method: string,
  params?: unknown,
  options: RuntimeRpcCallOptions = {}
): Promise<RuntimeRpcSuccess<TResult>> {
  assertNotAborted(options)
  options.beforeSend?.()
  if (!isLocalTarget(target)) {
    throw new RuntimeRpcCallError(failure<TResult>(), target)
  }
  const result = await localRpcResult<TResult>(method, params)
  return { id: '', ok: true, result, _meta: { runtimeId: 'local' } }
}
