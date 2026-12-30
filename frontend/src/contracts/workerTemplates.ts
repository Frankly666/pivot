import type { Tier } from './capabilities'

export type WorkerTemplateEffort = 'low' | 'medium' | 'high'

export interface WorkerTemplateHandoff {
  readonly review_template: string
  readonly auto_rework_on_findings: boolean
  readonly max_review_rounds: number
}

export interface WorkerTemplateReadiness {
  readonly ready: boolean
  readonly issues: readonly string[]
  readonly missing_capabilities: readonly string[]
  readonly missing_env_keys: readonly string[]
}

export interface WorkerTemplateWrite {
  readonly slug?: string | null
  readonly name: string
  readonly summary?: string
  readonly when_to_use?: string
  readonly instructions: string
  readonly equipment?: readonly string[]
  readonly inherit_global_auto_attach?: boolean
  readonly access_tier?: Tier
  readonly executor?: string | null
  readonly model?: string | null
  readonly effort?: WorkerTemplateEffort | null
  readonly timeout_s?: number | null
  readonly handoff?: WorkerTemplateHandoff | null
  readonly enabled?: boolean
}

export interface WorkerTemplatePatch {
  readonly enabled?: boolean | null
  readonly inherit_global_auto_attach?: boolean | null
}

export interface WorkerTemplateDto extends WorkerTemplateWrite {
  readonly slug: string
  readonly summary: string
  readonly when_to_use: string
  readonly equipment: readonly string[]
  readonly inherit_global_auto_attach: boolean
  readonly access_tier: Tier
  readonly enabled: boolean
  readonly builtin: boolean
  readonly customized: boolean
  readonly updated_at: string | null
  readonly instructions_sha256: string
  readonly readiness: WorkerTemplateReadiness
}

export interface WorkerTemplateDeleteResult {
  readonly slug: string
  readonly deleted: boolean
}
