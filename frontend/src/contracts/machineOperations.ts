import type { WorkerNodeDto } from './api'

/** Supported operation intents. The backend remains the authority for whether
 * an intent is installed and executable on the selected worker. */
export type MachineOperationKind = 'install' | 'configure' | 'check-deploy' | 'logs' | 'update'

export interface MachineOperationRequest {
  readonly operation: MachineOperationKind
  readonly worker_id: string
  readonly environment: string
  readonly request_id: string
  readonly confirmed: true
}

export interface MachineOperationResult {
  readonly operation_id?: string
  readonly status: 'accepted' | 'running' | 'succeeded' | 'failed' | 'unavailable'
  readonly summary: string
  readonly logs?: readonly string[]
}

export interface MachineOperationContext {
  readonly workers: readonly WorkerNodeDto[]
  readonly execute?: (request: MachineOperationRequest) => Promise<MachineOperationResult>
}

