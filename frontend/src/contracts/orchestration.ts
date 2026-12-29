/** One-click orchestration & routing contracts for /api/v1/user/executors/*. */

export interface AutoConfigureAgentDto {
  readonly id: string
  readonly label: string
  readonly model: string
  readonly fallback_model: string
  readonly allowed_access: readonly string[]
  readonly online_version: string | null
  readonly hosts: readonly string[]
}

export interface AutoConfigureUnavailableDto {
  readonly id: string
  readonly label: string
  readonly reason: string
}

export interface OrchestrationRoutingDto {
  readonly default_executor: string | null
  readonly priority: readonly string[]
}

export interface AutoConfigureResultDto {
  readonly ok: boolean
  readonly main_model: string | null
  readonly verified_model_count: number
  readonly healed_count: number
  readonly ready_agents: readonly AutoConfigureAgentDto[]
  readonly needs_auth_agents?: readonly AutoConfigureUnavailableDto[]
  readonly unavailable_agents: readonly AutoConfigureUnavailableDto[]
  readonly online_hosts: readonly string[]
  readonly routing: OrchestrationRoutingDto
  readonly summary: string
}
